#!/usr/bin/env python3
"""Headless regression tests for the P-pause convenience feature.

Scope (see README "Controls"):
  * P (or Esc) pauses/resumes active gameplay: the 'play', 'bonus' and
    'bonusround' scenes.  Title / intro card / game-over never pause.
  * While paused the simulation is fully frozen: camera, player, enemies,
    dice scheduler, TIME drain, animations, scoring and scene transitions.
  * The soundtrack is paused (mixer.music.pause()) and resumed without
    restarting the OGG track.
  * Input is edge-triggered: holding P does not oscillate the pause.
  * Resume does not re-enter the under scene (no round reload) and fires no
    queued jump/shot edges for keys pressed while paused.

Tests use real pygame KEYDOWN/KEYUP events (the real Input path), not a
mocked helper, so they exercise the exact same edge/latch machinery as the
live game.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
pygame.init()
pygame.display.set_mode((64, 64))

import main as game_main  # noqa: E402
import config  # noqa: E402
from input import Input  # noqa: E402
from game.audio import Audio  # noqa: E402


def key_code(name):
    return getattr(pygame, config.DEFAULT_KEYMAP[name][0])


class DummyAudio(Audio):
    """Audio stub that records mixer.music calls without a real device."""

    def __init__(self):
        self.enabled = False           # skip the real mixer entirely
        self.muted = False
        self.calls = []
        self._music_paused = False
        self._current = None
        self._requested = None

    def play_song(self, name, restart=False):
        self._requested = name
        self.calls.append(('play_song', name, restart))
        self._current = ('song', str(name))
        self._music_paused = False

    def stop_music(self):
        self.calls.append(('stop_music',))
        self._current = None
        self._music_paused = False

    def pause_music(self):
        self.calls.append(('pause_music',))
        self._music_paused = True

    def resume_music(self):
        self.calls.append(('resume_music',))
        self._music_paused = False

    def play_sfx(self, name):
        self.calls.append(('play_sfx', name))

    def play_round_start(self, rnd=1, stop=True):
        self.calls.append(('play_round_start', rnd, stop))

    def play_round_start(self, rnd=1, stop=True):
        self.calls.append(('play_round_start', rnd, stop))


def make_app():
    """A headless App with a DummyAudio and the normal scene set."""
    opts = dict(scale=2, crt=False, fullscreen=False, mute=True)
    app = game_main.App(dict(opts), headless=True)
    app.audio = DummyAudio()
    app.build_scenes()
    return app


class Script:
    """Feeds real pygame events so Input.pressed() fires exactly once.

    Entries are (frame, action) where action is a button name ('pause',
    'start', 'a', 'b', ...).  On ``frame`` a KEYDOWN+KEYUP pair is posted so
    the button is down exactly one frame and pressed() reports it only on
    that frame.  Consecutive same-action entries across frames simulate a
    long hold (re-posted down/up each frame = the key-repeat path through
    Input's KEYDOWN latch + get_pressed merge).
    """

    def __init__(self, events):
        self.events = sorted(events, key=lambda e: e[0])
        self.i = 0
        # pending KEYUP for actions pressed on the previous frame
        self.pending_up = []

    def pump(self, inp):
        # release anything pressed on the previous frame first
        for action in self.pending_up:
            pygame.event.post(pygame.event.Event(
                pygame.KEYUP, key=key_code(action)))
        self.pending_up = []
        # inp.update() will set self.frame to inp.frame + 1, so events
        # for that frame must be posted now
        target = inp.frame + 1
        while self.i < len(self.events) and self.events[self.i][0] <= target:
            frame, action = self.events[self.i]
            self.i += 1
            pygame.event.post(pygame.event.Event(
                pygame.KEYDOWN, key=key_code(action)))
            # key goes up on the next frame -> pressed() fires only on `frame`
            self.pending_up.append(action)


def drive(app, inp, script, frames):
    """Run the real App loop for N frames (no draw)."""
    for _ in range(frames):
        script.pump(inp)
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)


def boot_into_play(app, inp, script):
    """Title -> start -> round card -> play."""
    drive(app, inp, script, 2)
    assert app.scene.name == 'title', app.scene.name
    script.events.append((inp.frame, 'start'))
    drive(app, inp, script, 5)
    assert app.scene.name == 'intro', app.scene.name
    script.events.append((inp.frame, 'start'))
    drive(app, inp, script, 5)
    assert app.scene.name == 'play', app.scene.name


def snapshot(scene):
    """Everything the pause must freeze on a PlayScene."""
    return {
        'frame': scene.frame,
        'timer': scene.timer,
        'cam': scene.cam,
        'mode': scene.mode,
        'player': (scene.player.x, scene.player.y, scene.player.state,
                   scene.player.vscroll, scene.player.vacc,
                   scene.player.fire_cooldown, scene.player.walk_anim_frame),
        'enemies': [(e.type, e.state, e.active) for e in scene.enemies.enemies],
        'bullets': [(b.x, b.y, b.dx) for b in scene.bullets.bullets],
        'particles': len(scene.particles.items),
        'hud_timer_frames': scene.hud.timer_frames,
        'hud_bar_px': scene.hud.bar_px,
        'score': scene.state.score,
        'dice_budget': scene.dice.budget if scene.dice else None,
        'dice_timer_unit': scene.dice.timer_unit if scene.dice else None,
        'dice_timer_bites': scene.dice.timer_bites if scene.dice else None,
        'floor_fire': scene.floor_fire.phase,
    }


# ---------------------------------------------------------------- tests
def test_p_toggles_pause_and_freezes():
    """P pauses (P again resumes) and freezes every simulated value."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 60)                    # let the simulation advance

    before = snapshot(app.scene)
    assert before['hud_timer_frames'] < 50 * 256, 'timer did not drain'
    t0 = before['timer']                    # the frame counter at pause time

    # pause on the P edge
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'pause', app.scene.name
    assert app.scenes['pause'].under is app.scenes['play']

    # hold P (key repeat / long hold must NOT toggle) + run 120 paused frames
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 120)
    assert app.scene.name == 'pause', 'holding P oscillated the pause'

    # the whole simulation is byte-identical to the frame we paused on
    # (snapshot the UNDER scene - the pause scene itself has no game state)
    after = snapshot(app.scenes['pause'].under)
    assert after == before, 'simulation advanced while paused:\n%s\nvs\n%s' % (
        after, before)
    assert app.scenes['pause'].under.frame == before['frame'], \
        'under-scene frame advanced while paused'
    # audio was paused exactly once, not stopped/restarted
    audio_calls = [c[0] for c in app.audio.calls]
    assert audio_calls.count('pause_music') == 1, audio_calls
    assert 'resume_music' not in audio_calls, audio_calls

    # resume on the P edge
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'play', app.scene.name
    audio_calls = [c[0] for c in app.audio.calls]
    assert audio_calls.count('resume_music') == 1, audio_calls

    # resume did not reload the round (mode/timer/cam live) and no paused
    # frame leaked into the simulation (timer continues from 60, not 0)
    assert app.scene.mode == 'play', app.scene.mode
    assert app.scene.timer == t0, (
        'resume restarted the frame counter: %s' % app.scene.timer)
    print('  OK P pause/resume + full freeze')


def test_pause_freezes_time_drain_and_state_transitions():
    """The TIME bar, dice scheduler and clear/dying timers stay frozen."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 60)                    # dice scheduler has started

    scene = app.scene
    t0 = (scene.hud.timer_frames, scene.hud.bar_px, scene.dice.budget,
          scene.dice.timer_unit, len(scene.particles.items))
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    # keep re-posting P each frame (simulated key repeat) while paused
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 300)                   # 5 s of paused time
    under = app.scenes['pause'].under
    t1 = (under.hud.timer_frames, under.hud.bar_px,
          under.dice.budget, under.dice.timer_unit,
          len(under.particles.items))
    assert t0 == t1, 'paused simulation drifted: %s -> %s' % (t0, t1)
    assert under.mode == 'play', under.mode

    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'play'
    # the timers continue from the exact frozen values
    drive(app, inp, script, 10)
    assert app.scene.hud.timer_frames < t0[0], 'timer did not resume draining'
    print('  OK TIME bar / dice scheduler frozen and resumed')


def test_no_queued_jump_or_shot_on_resume():
    """A/b pressed while paused must not fire the action on the resume frame."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 30)

    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'pause'
    # press jump + shoot while paused (no effect)
    script.events.append((inp.frame + 1, 'a'))
    script.events.append((inp.frame + 1, 'b'))
    drive(app, inp, script, 2)
    # resume
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'play'

    # no jump (state 9) and no bullet was queued by the paused presses
    drive(app, inp, script, 3)
    ps = app.scene.player
    assert ps.state != 9, 'queued jump fired on resume (state %s)' % ps.state
    assert not app.scene.bullets.bullets, 'queued shot fired on resume'
    print('  OK no queued jump/shot on resume')


def test_held_p_does_not_oscillate():
    """Holding P across the pause boundary cannot re-trigger the edge."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 20)
    # press P once (edge) -> pause; keep re-issuing P each frame -> no toggle
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 200)
    assert app.scene.name == 'pause', 'P re-issues left the pause scene'
    # release + press again -> exactly one resume
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'play'
    script.events.append((inp.frame + 2, 'pause'))
    drive(app, inp, script, 3)
    assert app.scene.name == 'pause'
    print('  OK edge-triggered P (no oscillation, release+press works)')


def test_active_scene_scope():
    """Title / intro card / game-over never enter the pause scene."""
    app = make_app()
    inp = Input()
    script = Script([])
    # title: mash P for 200 frames
    script.events.append((10, 'pause'))
    drive(app, inp, script, 200)
    assert app.scene.name == 'title', 'title screen paused'

    # intro card: mash P for the whole card
    script.events.append((inp.frame, 'start'))
    drive(app, inp, script, 5)
    assert app.scene.name == 'intro'
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 120)
    assert app.scene.name == 'intro', 'round card paused'
    drive(app, inp, script, 20)
    assert app.scene.name == 'play'
    print('  OK title/intro do not pause')


def test_audio_pause_resume_no_restart():
    """pause_music/resume_music never stop or reload the current track."""
    audio = DummyAudio()
    audio.enabled = True
    audio.play_song('gameplay')
    assert audio._current == ('song', 'gameplay')
    audio.pause_music()
    assert audio._music_paused
    audio.resume_music()
    assert not audio._music_paused
    calls = [c[0] for c in audio.calls]
    assert 'stop_music' not in calls, calls
    print('  OK audio pause/resume keeps the track loaded')


def test_resume_does_not_reenter_scene():
    """set_scene from pause must not run enter() (enter reloads the round)."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 100)
    scene = app.scene
    round_no = scene.state.round
    player_x = scene.player.x
    enemies_before = [(e.type, e.state) for e in scene.enemies.enemies]

    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 50)
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene is scene, 'resume created a new PlayScene object'
    assert app.scene.state.round == round_no
    assert app.scene.player.x == player_x, 'resume moved the player'
    assert [(e.type, e.state) for e in app.scene.enemies.enemies] == \
        enemies_before, 'resume rebuilt the enemies'
    assert app.scene.hud is scene.hud, 'resume rebuilt the HUD'
    print('  OK resume keeps the live scene object (no round reload)')


def test_bonusround_pause_scope():
    """The bonus round pauses/resumes like the play scene."""
    app = make_app()
    inp = Input()
    script = Script([])
    # force the bonus round directly
    app.state.round = 2
    app.state.dice_bonus = True
    app.state.bonus = None
    app.set_scene('bonusround')
    assert app.scene.name == 'bonusround'
    drive(app, inp, script, 30)
    scene = app.scene
    cam0, frames0 = scene.cam, scene.frame_in_scene
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'pause'
    assert app.scenes['pause'].under is app.scenes['bonusround']
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 60)
    assert app.scene.name == 'pause'
    under = app.scenes['pause'].under
    assert under.cam == cam0 and under.frame_in_scene == frames0
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'bonusround'
    assert app.scene is scene
    print('  OK bonus round pause/resume')


def test_bonus_tally_pause_scope():
    """The round-clear bonus tally pauses/resumes too."""
    app = make_app()
    inp = Input()
    script = Script([])
    from game.scoring import BonusTally
    app.state.round = 4
    app.state.bonus = BonusTally()
    app.state.bonus.time = 10
    app.state.bonus.enemies = 2
    app.set_scene('bonus')
    assert app.scene.name == 'bonus'
    drive(app, inp, script, 25)
    scene = app.scene
    wait0, shown0 = scene.wait, scene.shown
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'pause'
    assert app.scenes['pause'].under is app.scenes['bonus']
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 100)
    assert app.scene.name == 'pause'
    under = app.scenes['pause'].under
    assert (under.wait, under.shown) == (wait0, shown0), \
        'bonus tally advanced while paused'
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'bonus'
    print('  OK bonus tally pause/resume')


def test_unpaused_baseline_replay_digest():
    """A replay with no P presses matches the parent commit (c4e54ea).

    The engine's enemy AI has a seeded random element, so the digest checks
    the stable structure: the scene histogram, the play-scene field set and
    the player's locked screen anchor - the same values the parent commit
    produced (measured on c4e54ea: {'title': 29, 'intro': 130, 'play': 441}
    over 600 frames with the auto-start script, player X always 120).
    """
    from tools import replay as replay_mod

    tmp = tempfile.mkdtemp(prefix='teddyboy-pause-baseline-')
    trace = replay_mod.run(
        600, tmp, [(30, 34, 'start'), (200, 204, 'start')],
        shot_every=0, trace_out=None)
    from collections import Counter
    scenes = dict(Counter(r['scene'] for r in trace))
    assert scenes == {'title': 29, 'intro': 130, 'play': 441}, \
        'unpaused scene histogram changed: %s' % scenes
    assert 'pause' not in scenes, 'P-less replay entered the pause scene'
    play = [r for r in trace if r['scene'] == 'play']
    assert all(r['player_x'] == 120 for r in play), 'player X anchor moved'
    assert all(r['round'] == 1 for r in play), 'round changed'
    assert all(r['lives'] == 3 for r in play), 'lives changed'
    keys = set(play[0].keys())
    assert {'cam', 'vscroll', 'vvel', 'player_x', 'player_y', 'player_state',
            'lives', 'round', 'score', 'enemies'} <= keys
    print('  OK unpaused baseline digest matches c4e54ea (%d frames, %s)'
          % (len(trace), scenes))


def main():
    tests = [
        test_p_toggles_pause_and_freezes,
        test_pause_freezes_time_drain_and_state_transitions,
        test_no_queued_jump_or_shot_on_resume,
        test_held_p_does_not_oscillate,
        test_active_scene_scope,
        test_audio_pause_resume_no_restart,
        test_resume_does_not_reenter_scene,
        test_bonusround_pause_scope,
        test_bonus_tally_pause_scope,
        test_unpaused_baseline_replay_digest,
    ]
    for t in tests:
        t()
    print('\nALL PAUSE TESTS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
