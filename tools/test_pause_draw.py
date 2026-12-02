#!/usr/bin/env python3
"""Headless regression: the pause overlay actually DRAWS (master cdde685).

Public master cdde685 shipped the P-pause overlay reachable through the real
input path, but its very first PauseScene.draw() crashed before a single
paused frame was ever shown:

    scenes/pause.py:30  atlas.text(surf, 'PAUSE', 112, 88, bg)
    game/atlas.py:393   text -> glyph -> _surface -> pal[i]
    IndexError: tuple index out of range

Root cause: PauseScene.draw passed ONE RGB tuple, bg = (248, 252, 248), as
atlas.text()'s 4th argument.  Every other caller passes one of the two
16-entry CRAM palettes (the (bg, spr) pair from app.palette() /
atlas.gameplay_palette()); with color=None glyph() resolves the font art's
CRAM ink index (0..15) through that sequence, so a 3-long tuple survives
only until the art uses index 4 (the title-screen ink) -> IndexError.

Fix: the overlay inks its font through a REAL palette - app.palette
('gameplay') - with an explicit recolour, color=C.PAUSE_INK (CRAM index 1 =
white, the same mechanism the bonus tally uses with color=BONUS_TALLY_INK).
glyph()/text() semantics are unchanged for every existing caller.

tools/test_pause.py only ever called update(), so it never saw this: these
regressions drive the REAL path - real pygame KEYDOWN/KEYUP events, the real
App scene machine and app.scene.draw(screen) EVERY frame (the call that
crashed on master).

Checks (all through real draws, not update-only):
  1. play: P pauses, the paused frame draws (the cdde685 crash), 'PAUSE' ink
     is white and lives only inside the two label boxes, the under scene is
     frozen (state snapshot + byte-identical screen across 30 paused
     draws), resume P redraws the live play scene and the overlay is gone.
  2. bonus tally (round-clear screen): same pause/draw/freeze/resume cycle.
  3. bonusround (dice-bonus play screen): same pause/draw/freeze/resume.
  4. M during pause + P resume: mute/unmute keeps the track loaded, every
     paused frame still draws, and the resume frame is undimmed again.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_pause_draw.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
pygame.init()
pygame.display.set_mode((64, 64))

import config  # noqa: E402
from input import Input  # noqa: E402
import test_pause as tp  # noqa: E402  (shared real-event driving helpers)

W, H = config.NATIVE_W, config.NATIVE_H

# The overlay's two text rows in pixels (scenes/pause.py): 'PAUSE' at
# (112, 88) and 'P/ESC RESUME   M MUTE' at (48, 108), 8 px per glyph.  The
# boxes are the measured ink bounds plus a safe margin.
PAUSE_BOX = (104, 160, 84, 100)      # x0, x1, y0, y1 - the 'PAUSE' word
SUBLABEL_BOX = (40, 232, 104, 120)   # the help line

# The overlay dims the frozen frame with black alpha 140 (scenes/pause.py):
# the brightest possible under-scene pixel (255,255,255) dims to
# sum 255 * 3 * 116 / 255 = 345.  The overlay ink is pure white (sum 765),
# so any pixel above 500 must belong to the overlay text.
DIM_CEILING = 345
INK_FLOOR = 500
WHITE = (255, 255, 255)


def key_code(name):
    """The 'pause'/'mute'/'start' pygame keycode (config.DEFAULT_KEYMAP)."""
    return getattr(pygame, config.DEFAULT_KEYMAP[name][0])


class Runner:
    """The real App loop WITH the draw call the old pause tests skipped.

    Per frame: pump the queued real pygame events, inp.update() (the real
    Input path), app.scene.update(inp), app.set_scene() on a transition,
    then app.scene.draw(screen) - exactly the main.run() order.
    """

    def __init__(self, app):
        self.app = app
        self.inp = Input()
        self.queue = []                  # (frame, 'down'|'up', action)
        self.screen = pygame.Surface((W, H))
        self.pause_draws = 0
        self._count_pause_draws()

    def _count_pause_draws(self):
        """Count every PauseScene.draw so the tests can prove the overlay
        drew EVERY paused frame (and none after the resume)."""
        scene = self.app.scenes['pause']
        real = scene.draw

        def counted(surf):
            self.pause_draws += 1
            return real(surf)
        scene.draw = counted

    def press(self, frame, action):
        """A real KEYDOWN on `frame` + the matching KEYUP one frame later:
        the button is down exactly one frame and pressed() edges once."""
        self.queue.append((frame, 'down', action))
        self.queue.append((frame + 1, 'up', action))

    def run_to(self, limit):
        app, inp = self.app, self.inp
        while inp.frame < limit:
            for item in [q for q in self.queue if q[0] == inp.frame + 1]:
                kind = pygame.KEYDOWN if item[1] == 'down' else pygame.KEYUP
                pygame.event.post(pygame.event.Event(
                    kind, key=key_code(item[2])))
            for item in list(self.queue):
                if item[0] <= inp.frame:
                    self.queue.remove(item)
            inp.update()
            nxt = app.scene.update(inp)
            if nxt and nxt in app.scenes:
                app.set_scene(nxt)
            app.scene.draw(self.screen)   # <- the call that crashed on master
        return inp.frame


def boot_play(r):
    """Real START presses: title -> round card -> play, drawn every frame."""
    r.press(2, 'start')
    r.press(6, 'start')
    r.run_to(12)
    assert r.app.scene.name == 'play', r.app.scene.name


def ink_pixels(screen, box=(0, W, 0, H)):
    """Every pixel above the dim ceiling inside `box` as (x, y, (r, g, b))."""
    x0, x1, y0, y1 = box
    out = []
    for y in range(y0, y1):
        for x in range(x0, x1):
            rgb = screen.get_at((x, y))[:3]
            if sum(rgb) > INK_FLOOR:
                out.append((x, y, rgb))
    return out


def outside_boxes(pixels):
    """Ink pixels that leaked outside the two overlay label boxes."""
    return [p for p in pixels
            if not (PAUSE_BOX[0] <= p[0] < PAUSE_BOX[1]
                    and PAUSE_BOX[2] <= p[1] < PAUSE_BOX[3])
            and not (SUBLABEL_BOX[0] <= p[0] < SUBLABEL_BOX[1]
                     and SUBLABEL_BOX[2] <= p[1] < SUBLABEL_BOX[3])]


def assert_overlay_ink(screen):
    """The overlay labels are drawn: white ink in both boxes, nothing else
    bright anywhere on the dimmed frame (the crash drew no ink at all)."""
    whole = ink_pixels(screen)
    label = ink_pixels(screen, PAUSE_BOX)
    sublabel = ink_pixels(screen, SUBLABEL_BOX)
    leaked = outside_boxes(whole)
    assert len(label) >= 100, \
        'PAUSE label ink missing on the paused frame (%d px)' % len(label)
    assert len(sublabel) >= 300, \
        'help-line ink missing on the paused frame (%d px)' % len(sublabel)
    assert not leaked, \
        'bright pixels outside the overlay labels (%d, first %s)' % (
            len(leaked), leaked[:3])
    assert {p[2] for p in whole} == {WHITE}, \
        'overlay ink is not pure white: %s' % sorted({p[2] for p in whole})[:3]


def frame_bytes(screen):
    return pygame.image.tobytes(screen, 'RGB')


def assert_resume_frame(r, pause_draws_before):
    """After P resume the app draws the live under scene again: the dim
    overlay is gone (the paused frame cannot exceed the dim ceiling, the
    resumed one can - cyan tally ink 425, play white 765) and no new
    PauseScene.draw ran."""
    assert r.app.scene.name != 'pause', r.app.scene.name
    r.run_to(r.inp.frame + 5)
    peak = max(sum(r.screen.get_at((x, y))[:3])
               for y in range(H) for x in range(W))
    assert peak > DIM_CEILING, \
        'resume left the screen dimmed (peak pixel sum %d <= %d)' % (
            peak, DIM_CEILING)
    assert r.pause_draws == pause_draws_before, \
        'PauseScene.draw ran %d extra time(s) after the resume' % (
            r.pause_draws - pause_draws_before)


# ---------------------------------------------------------------- tests
def test_play_pause_overlay_draws_and_freezes():
    """P pauses through real events; the overlay draws and the play scene
    freezes (the cdde685 crash happened on the very first paused frame)."""
    app = tp.make_app()
    r = Runner(app)
    boot_play(r)
    r.run_to(r.inp.frame + 60)              # the simulation advances
    before = tp.snapshot(app.scene)         # every simulated value
    assert before['hud_timer_frames'] < 50 * 256, 'timer did not drain'
    t0 = before['timer']

    f0 = r.inp.frame
    r.press(f0 + 1, 'pause')                # a real K_p KEYDOWN/KEYUP pair
    r.run_to(f0 + 2)                        # <- IndexError on master cdde685
    assert app.scene.name == 'pause', app.scene.name
    assert app.scenes['pause'].under is app.scenes['play']
    assert r.pause_draws == 2, 'the paused frame was not drawn every frame'
    assert_overlay_ink(r.screen)
    paused_bytes = frame_bytes(r.screen)    # the first drawn paused frame

    r.run_to(f0 + 40)                       # 30 more paused frames, all drawn
    assert app.scene.name == 'pause', 'P edge oscillated the pause'
    assert r.pause_draws == 40, \
        'paused frames drawn: %d != 40' % r.pause_draws
    assert frame_bytes(r.screen) == paused_bytes, \
        'the paused frame changed while paused (animation leak)'
    after = tp.snapshot(app.scenes['pause'].under)
    assert after == before, 'simulation advanced while paused'

    r.press(r.inp.frame + 1, 'pause')       # resume on the P edge
    r.run_to(r.inp.frame + 2)
    assert_resume_frame(r, 40)
    # the play scene specifically: the undimmed frame is full of bright
    # pixels (HUD text, sprites) far outside the two overlay label boxes
    whole = ink_pixels(r.screen)
    assert len(outside_boxes(whole)) > 1000, \
        'resume left the play screen dimmed (%d ink px outside)' % (
            len(outside_boxes(whole)))
    assert app.scene is app.scenes['play'], 'resume re-entered the scene'
    assert t0 < app.scene.timer <= t0 + 10, \
        'resume did not continue the frozen frame counter'
    calls = [c[0] for c in app.audio.calls]
    assert calls.count('pause_music') == 1, calls
    assert calls.count('resume_music') == 1, calls
    assert 'stop_music' not in calls, calls
    print('  OK play: paused frame draws, ink white, frozen, resumes drawn')


def test_bonus_tally_overlay_draws_and_freezes():
    """The round-clear bonus tally pauses and its overlay draws too."""
    from game.scoring import BonusTally
    app = tp.make_app()
    r = Runner(app)
    app.state.round = 4
    app.state.bonus = BonusTally()
    app.state.bonus.time = 10
    app.state.bonus.enemies = 2
    app.set_scene('bonus')
    assert app.scene.name == 'bonus'
    r.run_to(r.inp.frame + 25)              # tally rows revealed, drawn
    wait0, shown0 = app.scene.wait, app.scene.shown

    f0 = r.inp.frame
    r.press(f0 + 1, 'pause')
    r.run_to(f0 + 2)                        # <- IndexError on master cdde685
    assert app.scene.name == 'pause'
    assert app.scenes['pause'].under is app.scenes['bonus']
    assert_overlay_ink(r.screen)

    r.run_to(f0 + 40)                       # 30 more paused frames, all drawn
    under = app.scenes['pause'].under
    assert (under.wait, under.shown) == (wait0, shown0), \
        'bonus tally advanced while paused'
    assert r.pause_draws == 40, \
        'paused frames drawn: %d != 40' % r.pause_draws
    r.press(r.inp.frame + 1, 'pause')
    r.run_to(r.inp.frame + 2)
    assert_resume_frame(r, 40)
    assert app.scene is under, 'resume re-entered the tally scene'
    # the tally continues from the frozen values instead of re-running
    # enter() (which would reset wait to 180)
    assert wait0 - 8 <= app.scene.wait < wait0, \
        'resume re-ran the tally state (wait %s)' % app.scene.wait
    assert shown0 <= app.scene.shown <= shown0 + 1, \
        'resume jumped the tally rows (shown %s)' % app.scene.shown
    print('  OK bonus tally: paused frame draws, frozen, resumes drawn')


def test_bonusround_overlay_draws_and_freezes():
    """The dice-bonus play screen pauses and its overlay draws too."""
    app = tp.make_app()
    r = Runner(app)
    app.state.round = 2
    app.state.dice_bonus = True
    app.state.bonus = None
    app.set_scene('bonusround')
    assert app.scene.name == 'bonusround'
    r.run_to(r.inp.frame + 30)              # the bonus round plays, drawn
    scene = app.scene
    cam0, fis0 = scene.cam, scene.frame_in_scene

    f0 = r.inp.frame
    r.press(f0 + 1, 'pause')
    r.run_to(f0 + 2)                        # <- IndexError on master cdde685
    assert app.scene.name == 'pause'
    assert app.scenes['pause'].under is app.scenes['bonusround']
    assert_overlay_ink(r.screen)

    r.run_to(f0 + 40)                       # 30 more paused frames, all drawn
    under = app.scenes['pause'].under
    assert (under.cam, under.frame_in_scene) == (cam0, fis0), \
        'bonus round advanced while paused'
    assert r.pause_draws == 40, \
        'paused frames drawn: %d != 40' % r.pause_draws

    r.press(r.inp.frame + 1, 'pause')
    r.run_to(r.inp.frame + 2)
    assert_resume_frame(r, 40)
    assert app.scene is scene, 'resume re-entered the bonus round scene'
    # the bonus round continues from the frozen values instead of re-running
    # enter() (which would restart the camera and frame_in_scene at 0)
    assert app.scene.cam == cam0, \
        'resume moved the bonus round camera (%s)' % app.scene.cam
    assert fis0 < app.scene.frame_in_scene <= fis0 + 8, \
        'resume re-ran the bonus round state (frame_in_scene %s)' % (
            app.scene.frame_in_scene,)
    print('  OK bonusround: paused frame draws, frozen, resumes drawn')


def test_mute_during_pause_and_resume_draws():
    """M mutes/unmutes while paused (track never dropped) and every frame
    still draws; P then resumes into a correctly drawn play frame."""
    app = tp.make_app()
    r = Runner(app)
    boot_play(r)
    r.run_to(r.inp.frame + 30)
    f0 = r.inp.frame

    r.press(f0 + 1, 'pause')
    r.run_to(f0 + 2)                        # <- IndexError on master cdde685
    assert app.scene.name == 'pause'
    songs_before = [c for c in app.audio.calls if c[0] == 'play_song']

    r.press(r.inp.frame + 1, 'mute')        # a real K_m while paused
    r.run_to(r.inp.frame + 2)
    assert app.audio.muted, 'M did not mute during pause'
    r.run_to(r.inp.frame + 5)               # still paused, still drawn
    assert app.scene.name == 'pause'
    assert_overlay_ink(r.screen)

    r.press(r.inp.frame + 1, 'mute')        # M again -> unmute
    r.run_to(r.inp.frame + 2)
    assert not app.audio.muted, 'M did not unmute during pause'
    r.run_to(r.inp.frame + 5)
    assert app.scene.name == 'pause'
    assert_overlay_ink(r.screen)

    r.press(r.inp.frame + 1, 'pause')       # P resumes
    r.run_to(r.inp.frame + 2)
    assert_resume_frame(r, r.pause_draws)
    calls = [c[0] for c in app.audio.calls]
    assert calls.count('pause_music') == 1, calls
    assert calls.count('resume_music') == 1, calls
    assert 'stop_music' not in calls, 'mute during pause stopped the track'
    play_songs = [c for c in app.audio.calls if c[0] == 'play_song']
    assert play_songs == songs_before, \
        'mute/resume restarted the song: %s -> %s' % (songs_before, play_songs)
    print('  OK M during pause: track kept, overlay draws, P resumes drawn')


def main():
    tests = [
        test_play_pause_overlay_draws_and_freezes,
        test_bonus_tally_overlay_draws_and_freezes,
        test_bonusround_overlay_draws_and_freezes,
        test_mute_during_pause_and_resume_draws,
    ]
    for t in tests:
        t()
    print('\nALL PAUSE-DRAW TESTS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
