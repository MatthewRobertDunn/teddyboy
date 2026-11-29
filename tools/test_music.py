#!/usr/bin/env python3
"""Headless music-lifecycle test (SDL dummy drivers, recorded mixer).

Drives the REAL app loop (`main.run`, the code path `python3 main.py` takes)
with a recording pygame.mixer.music / Sound backend and asserts which song is
requested, when, and with which loop count:

 1. initial startup: the FIRST audio events of the app are
    `music.load(music_title.ogg)` + `music.play(loops=-1)` -- the title song
    is requested by TitleScene.enter() before the first frame, exactly where
    the ROM requests it (0x95 written at ROM 0x0826 while its title state
    sets up; observed live at emulator frame 80 of a cold boot).
 2. title -> intro: the round song `music_game.ogg` (ROM 0x81, fired at
    round setup 0x0E9D, streaming through the intro card AND gameplay) is
    requested at the intro card, looping (-1).
 3. intro -> play: the gameplay music is NOT reloaded/restarted (0x81 keeps
    streaming) and the round-start jingle 0x89 (round_start_1.ogg) fires
    without stopping the song.
 4. muted mode: no file is ever loaded or played, no crash.
 5. missing file = silence: a song with no file on disk logs one line and
    never reaches the mixer (no synth fallback).
 6. mute/unmute lifecycle: unmuting resumes the last requested song.

usage: python3 tools/test_music.py
"""
import os
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
os.environ['HOME'] = tempfile.mkdtemp(prefix='tb_music_home_')   # hermetic

import pygame                                                    # noqa: E402

# ---------------------------------------------------------------- recording
EVENTS = []
REAL_MUSIC = pygame.mixer.music
REAL_SOUND = pygame.mixer.Sound


class RecMusic:
    """Recording stand-in that still talks to the real SDL dummy mixer."""

    def load(self, path):
        EVENTS.append(('music.load', os.path.basename(str(path))))
        return REAL_MUSIC.load(path)

    def play(self, loops=0, *a, **k):
        EVENTS.append(('music.play', loops))
        return REAL_MUSIC.play(loops, *a, **k)

    def stop(self):
        EVENTS.append(('music.stop',))
        return REAL_MUSIC.stop()

    def unload(self):
        EVENTS.append(('music.unload',))
        return REAL_MUSIC.unload()

    def get_busy(self):
        return REAL_MUSIC.get_busy()


class RecSound:
    def __init__(self, path):
        self.path = str(path)
        self.real = REAL_SOUND(path)

    def play(self, *a, **k):
        EVENTS.append(('sound.play', os.path.basename(self.path)))
        return self.real.play(*a, **k)

    def stop(self):
        return self.real.stop()


pygame.mixer.music = RecMusic()
pygame.mixer.Sound = lambda path: RecSound(path)

import main as game                                              # noqa: E402

_REAL_SET_SCENE = game.App.set_scene


def _rec_set_scene(self, name):
    EVENTS.append(('scene', name))
    return _REAL_SET_SCENE(self, name)


game.App.set_scene = _rec_set_scene

fails = []


def check(cond, msg):
    print(('OK   ' if cond else 'FAIL ') + msg)
    if not cond:
        fails.append(msg)


def filter_events(kind):
    return [e for e in EVENTS if e[0] == kind]


def run_loop(opts, scripted, frames):
    EVENTS.clear()
    return game.run(dict(opts), headless=True, max_frames=frames,
                    scripted=scripted)


def main():
    opts = dict(scale=2, crt=False, fullscreen=False, mute=False)

    # ---- 0. REGRESSION: cold start vs title re-entry ---------------------
    # The app is constructed exactly the way main.run() does it.
    EVENTS.clear()
    pygame.init()
    app = game.App(dict(opts), headless=True)
    from game.audio import Audio
    app.audio = Audio()
    app.audio.muted = bool(opts.get('mute'))
    app.build_scenes()
    # frame 0 - before a single update()/draw(): the title track must be
    # loaded, looping and actually playing on the mixer
    check(app.scene is app.scenes['title'], 'cold start: boot scene is title')
    cold = [e for e in EVENTS if e[0] != 'scene']
    check(cold == [('music.load', 'music_title.ogg'), ('music.play', -1)],
          'cold start at frame 0: only music_title.ogg requested, started '
          'looping (%r)' % (cold,))
    check(REAL_MUSIC.get_busy(),
          'cold start at frame 0: mixer reports the title song playing')
    # ... and the same app must still behave correctly on title re-entry
    app.set_scene('play')                       # gameplay music starts
    app.set_scene('gameover')                   # gameover.enter stops it
    check(('music.stop',) in EVENTS, 'game over: music stopped')

    class PressStart:
        def pressed(self, name):
            return name == 'start'

        def down(self, name):
            return False

    nxt = app.scenes['gameover'].update(PressStart())
    check(nxt == 'title', 'gameover routes back to title (got %r)' % (nxt,))
    app.set_scene(nxt)
    check(EVENTS.count(('music.load', 'music_title.ogg')) == 2,
          'title re-entry: title song re-requested after play/game over')
    check(REAL_MUSIC.get_busy(),
          'title re-entry: title song playing again')
    del app

    # ---- 1. cold boot: title song requested before the first frame -------
    run_loop(opts, [(5, 9, 'start')], 200)
    audio = [e for e in EVENTS if e[0] != 'scene']
    check(audio[:2] == [('music.load', 'music_title.ogg'),
                        ('music.play', -1)],
          'startup: first mixer calls are music_title.ogg + play(loops=-1) '
          '(got %r)' % (audio[:2],))
    # ... and it happens before any scene transition (i.e. at app startup,
    # not on a re-entry after game over)
    first_scene_change = EVENTS.index(('scene', 'intro'))
    check(EVENTS.index(('music.load', 'music_title.ogg')) < first_scene_change,
          'startup: title music requested before the first scene change')

    # ---- 2. title -> intro: round song starts at the card ----------------
    idx_title = EVENTS.index(('music.load', 'music_title.ogg'))
    try:
        idx_intro = EVENTS.index(('scene', 'intro'))
    except ValueError:
        idx_intro = -1
    check(idx_intro > 0, 'title -> intro transition happened')
    seg = EVENTS[idx_intro:idx_intro + 4]
    check(('music.load', 'music_game.ogg') in seg and
          ('music.play', -1) in seg,
          'intro card: gameplay music requested + looping (got %r)' % (seg,))

    # ---- 3. intro -> play: no restart, jingle layered --------------------
    idx_game = EVENTS.index(('music.load', 'music_game.ogg'))
    tail = EVENTS[idx_game:]
    check(tail.count(('music.load', 'music_game.ogg')) == 1,
          'intro -> play: gameplay song loaded exactly once (no restart at '
          'play entry)')
    check(('sound.play', 'round_start_1.ogg') in tail,
          'round-start jingle (round_start_1.ogg) fired at the card end')
    check(('music.stop',) not in tail,
          'no music.stop after the round song starts (jingle must not kill '
          'the music)')
    check(('scene', 'play') in EVENTS, 'reached the play scene')

    # ---- 4. muted mode: no audio traffic, no crash -----------------------
    EVENTS.clear()
    frames = run_loop(dict(opts, mute=True), [(5, 9, 'start')], 200)
    touched = [e for e in EVENTS if e[0] in
               ('music.load', 'music.play', 'sound.play')]
    check(frames == 200 and not touched,
          'muted mode: %d frames ran, no music/SFX file touched (%d events)'
          % (frames, len(touched)))

    # ---- 5. missing file = silence (no fallback, no crash) ---------------
    from game import audio as audio_mod
    import io
    import contextlib
    EVENTS.clear()
    saved_dir = audio_mod._AUDIO_DIR
    audio_mod._AUDIO_DIR = os.path.join(tempfile.mkdtemp(), 'nope')
    try:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            a = audio_mod.Audio()
            a.play_song('title')                 # song file missing
            a.play_song('gameplay')              # as well
            a.play_round_start(3)                # and the jingle
        log = buf.getvalue()
        touched = [e for e in EVENTS if e[0] in
                   ('music.load', 'music.play', 'sound.play')]
        check(not touched,
              'missing files: nothing loaded or played (%d events)'
              % len(touched))
        check(a._current is None, 'missing files: no song marked current')
        check('missing file' in log and log.count('audio: skipping') == 3,
              'missing files: exactly one warning line per missing sound')
        a.play_song('title')                     # still missing
        check(a._current is None, 'missing files: still silent on retry')
    finally:
        audio_mod._AUDIO_DIR = saved_dir

    # ---- 6. mute/unmute lifecycle ---------------------------------------
    EVENTS.clear()
    a = audio_mod.Audio()
    a.muted = True
    a.play_song('title')            # requested while muted -> nothing yet
    check(('music.load', 'music_title.ogg') not in EVENTS,
          'play_song while muted does not touch the mixer')
    a.toggle_mute()                 # unmute
    check(EVENTS[:2] == [('music.load', 'music_title.ogg'),
                         ('music.play', -1)],
          'unmute resumes the last requested song (%r)' % (EVENTS[:2],))
    n_before = len([e for e in EVENTS if e[0] == 'music.load'])
    a.play_song('title')            # still the same song -> no reload
    check(len([e for e in EVENTS if e[0] == 'music.load']) == n_before,
          'play_song is idempotent for the song already playing')
    a.toggle_mute()                 # mute again
    check(('music.stop',) in EVENTS and ('music.unload',) in EVENTS,
          'mute stops the music')

    # ---- 7. play_round_start(stop=False) keeps the song playing ----------
    EVENTS.clear()
    a = audio_mod.Audio()
    a.play_song('gameplay')
    a.play_round_start(2, stop=False)   # ROM layers 0x89 over 0x81
    check(('sound.play', 'round_start_2.ogg') in EVENTS and
          ('music.stop',) not in EVENTS,
          'play_round_start(stop=False) plays round variant 2 without '
          'stopping the song')
    EVENTS.clear()
    a.play_round_start(14)              # wraps to variant 2 (12 variants)
    check(('sound.play', 'round_start_2.ogg') in EVENTS and
          ('music.stop',) in EVENTS,
          'play_round_start default stops music (variant wraps 1..12)')

    # ---- 8. a second cold boot is identical (deterministic startup) ------
    run_loop(opts, [], 30)
    boot = [e for e in EVENTS if e[0] != 'scene']
    check(boot[:2] == [('music.load', 'music_title.ogg'),
                       ('music.play', -1)],
          'unattended boot also starts the title song immediately')

    print()
    if fails:
        print('%d CHECK(S) FAILED' % len(fails))
        return 1
    print('ALL MUSIC LIFECYCLE CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
