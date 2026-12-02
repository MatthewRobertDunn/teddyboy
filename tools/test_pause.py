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
  * A seeded P-less replay stays byte-identical to the explicit golden
    baseline (verification/replay_baseline.json, with provenance), and a
    pause/resume episode inside the same seeded replay is byte-exact
    against that very run (the runtime half of the pause proof).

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


# --------------------------------------------------- replay baselines
# Explicit golden baseline: a provenance-carrying file, not an inline
# constant, so an intentional gameplay change must be attributed and the
# file deliberately updated (new digest + reason) - never re-blessed.
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_REPLAY_BASELINE_PATH = os.path.join(_ROOT, 'verification',
                                     'replay_baseline.json')

_REPLAY_CACHE = {}


def _load_replay_baseline():
    import json
    with open(_REPLAY_BASELINE_PATH) as f:
        return json.load(f)


def _seeded_replay(frames, script, seed):
    """Run tools/replay.run seeded + headlessly; (trace, trace.json bytes).

    Memoised per (frames, seed, script) so the digest test and the
    pause-episode test below compare against one identical golden run.
    """
    key = (frames, seed, tuple(tuple(e) for e in script))
    if key not in _REPLAY_CACHE:
        import shutil
        from tools import replay as replay_mod
        tmp = tempfile.mkdtemp(prefix='teddyboy-pause-baseline-')
        try:
            trace_path = os.path.join(tmp, 'trace.json')
            trace = replay_mod.run(
                frames, tmp, [tuple(e) for e in script],
                shot_every=0, trace_out=trace_path, seed=seed)
            with open(trace_path, 'rb') as f:
                blob = f.read()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        _REPLAY_CACHE[key] = (trace, blob)
    return _REPLAY_CACHE[key]


def test_unpaused_baseline_replay_digest():
    """A P-less seeded replay is byte-identical to the golden baseline.

    The harness seeds the global RNG (enemy AI + particles draw from the
    ``random`` module) via ``replay.run(seed=...)``, so the 600-frame
    trace is fully deterministic and byte-comparable across commits.

    The expected digest lives in ``verification/replay_baseline.json``
    (single source of truth) together with its provenance: it was
    re-captured at public master 2dc671d after the digest moved from
    ``db29a8b3...`` (captured @ c4e54ea when the pause feature landed)
    to ``ed3fd2d3...``.  Per-commit replay digests (evidence table in
    the file) show the move comes solely from the intentional
    native-ROM contact-window fixes 9ced695/6747e7c (sub_066B kill
    window, sub_06FD collect window, merged by 184091e): the player's
    seeded death registers two frames later and that shift cascades
    through the death/respawn cycle.  Every pause commit (596390d,
    a10a37c, cf4b430) reproduces the old hash exactly, and the other
    ROM fixes (4fbb290, 1b0d395) are trace-neutral for this script - so
    the change is gameplay, never pause handling.  A new mismatch is a
    deliberate-change tripwire: attribute it the same way, re-capture
    with the documented command, and update the file with provenance.
    """
    import hashlib
    from collections import Counter
    base = _load_replay_baseline()
    trace, blob = _seeded_replay(base['frames'], base['script'], base['seed'])
    digest = hashlib.sha256(blob).hexdigest()
    scenes = dict(Counter(r['scene'] for r in trace))
    assert 'pause' not in scenes, 'P-less replay entered the pause scene'
    assert scenes == base['scene_histogram'], \
        'P-less replay scene histogram changed: %s != golden %s' % (
            scenes, base['scene_histogram'])
    assert digest == base['trace_sha256'], (
        'unpaused replay digest changed: %s != golden %s (captured @ %s)'
        '\nthe golden baseline %s is a deliberate-change tripwire:\n'
        'attribute the difference (see the file\'s provenance block), '
        're-capture with the documented command only for an explained '
        'intentional ROM change, and update the file with provenance '
        '(scenes=%s)' % (digest, base['trace_sha256'],
                         base['captured_at_commit'],
                         _REPLAY_BASELINE_PATH, scenes))
    print('  OK P-less replay matches golden baseline @ %s '
          '(%d frames, sha256=%s)' % (base['captured_at_commit'],
                                      base['frames'], digest[:16]))


# The same-tree pause episode: two one-frame P presses (scripted windows
# are [from, to) and pressed() fires on the first frame of a window).
# P is pressed mid-play on trace frame 300 and again on frame 302, so
# trace frames 300-301 record the pause scene, frame 302 records the
# resumed-but-frozen play scene, and the simulation advances again from
# frame 303 (the golden timeline's play spans trace frames 159..599).
_PAUSE_EPISODE_WINDOWS = ((301, 302, 'pause'), (303, 304, 'pause'))
_PAUSE_TRACE_FRAMES = (300, 301)
_PAUSE_RESUME_TRACE_FRAME = 302


def _trace_fields(rec):
    """Canonical JSON of a trace record without the global frame index
    (it shifts with the pause window), so comparisons are byte-exact."""
    import json
    return json.dumps({k: v for k, v in rec.items() if k != 'frame'},
                      sort_keys=True)


def test_pause_episode_replay_is_byte_exact_after_resume():
    """Pause+resume leaves the seeded simulation byte-exact.

    Same-current-tree comparison against the golden P-less run (no
    gameplay toggle - the episode presses the real P key through the
    scripted-input path): the identical seeded replay is run again with
    a two-frame pause episode, then
      * everything before the pause is identical to the P-less run,
      * the resume frame is the frozen pre-pause simulation state, and
      * EVERY post-resume frame - every traced field (scene, cam,
        vscroll, vvel, player x/y/state, lives, round, score, enemies) -
        is byte-identical to the P-less run shifted by the pause window.
    This is the runtime proof that pause handling cannot explain a
    baseline digest change.
    """
    base = _load_replay_baseline()
    golden, _ = _seeded_replay(base['frames'], base['script'], base['seed'])
    episode, _ = _seeded_replay(
        base['frames'],
        [tuple(e) for e in base['script']] + list(_PAUSE_EPISODE_WINDOWS),
        base['seed'])
    frames = base['frames']
    assert len(golden) == len(episode) == frames

    pause_frames = [i for i, r in enumerate(episode)
                    if r['scene'] == 'pause']
    assert pause_frames == list(_PAUSE_TRACE_FRAMES), (
        'pause episode landed on trace frames %s, expected %s (the '
        'golden timeline changed - move the episode windows)' % (
            pause_frames, list(_PAUSE_TRACE_FRAMES)))
    resume = _PAUSE_RESUME_TRACE_FRAME
    assert episode[resume]['scene'] == 'play', episode[resume]['scene']

    # before the pause the two runs are identical (frame index included)
    pre = _PAUSE_TRACE_FRAMES[0]
    assert episode[:pre] == golden[:pre], \
        'the pause episode perturbed frames before the pause'

    # the play scene does not advance on trace frames [pre, resume]
    # (pause entry + paused frames + frozen resume frame), so the
    # P-less run is `shift` simulated frames ahead from here on
    shift = resume - pre + 1
    assert shift == 3 and resume + shift <= frames

    # the pause froze the simulation: the resumed play record still
    # holds exactly the state the P-less run had `shift` frames earlier
    assert _trace_fields(episode[resume]) == \
        _trace_fields(golden[resume - shift]), \
        'resume frame is not the frozen pre-pause state'

    # every post-resume frame matches the P-less run shifted by the
    # pause window - byte-exact over every traced field
    for i in range(resume, frames):
        assert _trace_fields(episode[i]) == \
            _trace_fields(golden[i - shift]), (
                'post-resume trace frame %d diverged from the P-less '
                'replay (shifted by %d): %s vs %s' % (
                    i, shift, episode[i], golden[i - shift]))
    print('  OK pause/resume episode is byte-exact: trace frames %d-%d '
          'froze, all %d post-resume frames match the P-less run '
          'shifted by %d' % (pre, resume, frames - resume, shift))


class RecMusic:
    """Recording stand-in for pygame.mixer.music (real calls recorded)."""

    def __init__(self):
        self.calls = []

    def load(self, path):
        self.calls.append(('load', os.path.basename(str(path))))

    def play(self, loops=0, *a, **k):
        self.calls.append(('play', loops))

    def stop(self):
        self.calls.append(('stop',))

    def unload(self):
        self.calls.append(('unload',))

    def pause(self):
        self.calls.append(('pause',))

    def unpause(self):
        self.calls.append(('unpause',))

    def set_volume(self, v):
        self.calls.append(('set_volume', v))

    def get_busy(self):
        return True


def test_audio_pause_mute_unmute_resume_keeps_track():
    """pause -> M -> M -> resume must not stop/restart the OGG track.

    Uses the REAL Audio class with a recording pygame.mixer.music stub so
    the actual call sequence is asserted: after pause+M+M the track is
    still loaded (no stop/unload), and resume just unpauses it.
    """
    import game.audio as audio_mod
    a = audio_mod.Audio()
    a.enabled = True                       # exercise the real call path
    rec = RecMusic()
    real_music = pygame.mixer.music
    pygame.mixer.music = rec
    try:
        a.play_song('gameplay')
        assert rec.calls[:2] == [('load', 'music_game.ogg'), ('play', -1)], \
            rec.calls
        rec.calls.clear()

        a.pause_music()                    # P pressed
        assert ('pause',) in rec.calls, rec.calls
        assert a._music_paused
        rec.calls.clear()

        a.toggle_mute()                    # M pressed while paused
        assert a.muted
        assert ('stop',) not in rec.calls and ('unload',) not in rec.calls, \
            'mute during pause stopped/unloaded the track: %r' % rec.calls
        assert ('set_volume', 0.0) in rec.calls, rec.calls
        assert a._current == ('song', 'gameplay'), 'track was dropped'
        rec.calls.clear()

        a.toggle_mute()                    # M pressed again (unmute)
        assert not a.muted
        assert ('stop',) not in rec.calls and ('unload',) not in rec.calls, \
            'unmute during pause restarted the track: %r' % rec.calls
        assert ('set_volume', 1.0) in rec.calls, rec.calls
        assert a._current == ('song', 'gameplay'), 'track was dropped'
        rec.calls.clear()

        a.resume_music()                   # P pressed again
        assert ('unpause',) in rec.calls, rec.calls
        assert ('stop',) not in rec.calls and ('unload',) not in rec.calls, \
            'resume stopped/unloaded the track: %r' % rec.calls
        assert not a._music_paused
        # the OGG was loaded exactly once for the whole cycle
        assert ('load', 'music_game.ogg') not in rec.calls, \
            'track was reloaded: %r' % rec.calls
    finally:
        pygame.mixer.music = real_music
    print('  OK pause -> M -> M -> resume keeps the track loaded (no restart)')


def test_audio_pause_mute_resume_via_scenes():
    """End-to-end: P pause in play, M, M, P resume -> music never restarts."""
    app = make_app()
    inp = Input()
    script = Script([])
    boot_into_play(app, inp, script)
    drive(app, inp, script, 30)

    # swap the dummy audio for a recording one that mimics the real API
    rec_audio = DummyAudio()
    rec_audio.enabled = True
    rec_audio.play_song('gameplay')
    # wrap its calls with a recorder
    calls = []
    orig = {n: getattr(rec_audio, n) for n in
            ('play_song', 'stop_music', 'pause_music', 'resume_music')}

    def wrap(name):
        def f(*a, **k):
            calls.append((name,) + a)
            return orig[name](*a, **k)
        return f
    for n in orig:
        setattr(rec_audio, n, wrap(n))
    app.audio = rec_audio

    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'pause'
    assert ('pause_music',) in calls, calls

    script.events.append((inp.frame + 1, 'mute'))
    drive(app, inp, script, 1)
    assert rec_audio.muted
    assert ('stop_music',) not in calls, \
        'mute during pause called stop_music: %r' % calls
    assert rec_audio._current == ('song', 'gameplay'), 'track dropped on mute'

    drive(app, inp, script, 1)          # release frame (M up)
    script.events.append((inp.frame + 1, 'mute'))
    drive(app, inp, script, 1)
    assert not rec_audio.muted
    assert ('stop_music',) not in calls, calls
    assert rec_audio._current == ('song', 'gameplay'), 'track dropped on unmute'

    drive(app, inp, script, 1)          # release frame (M up)
    script.events.append((inp.frame + 1, 'pause'))
    drive(app, inp, script, 1)
    assert app.scene.name == 'play'
    assert ('resume_music',) in calls, calls
    assert ('stop_music',) not in calls, calls
    loads = [c for c in calls if c[0] == 'play_song']
    assert not loads, 'track restarted during pause/mute/resume: %r' % loads
    print('  OK scene-level pause -> M -> M -> resume keeps one track load')


def main():
    tests = [
        test_p_toggles_pause_and_freezes,
        test_pause_freezes_time_drain_and_state_transitions,
        test_no_queued_jump_or_shot_on_resume,
        test_held_p_does_not_oscillate,
        test_active_scene_scope,
        test_audio_pause_resume_no_restart,
        test_audio_pause_mute_unmute_resume_keeps_track,
        test_audio_pause_mute_resume_via_scenes,
        test_resume_does_not_reenter_scene,
        test_bonusround_pause_scope,
        test_bonus_tally_pause_scope,
        test_unpaused_baseline_replay_digest,
        test_pause_episode_replay_is_byte_exact_after_resume,
    ]
    for t in tests:
        t()
    print('\nALL PAUSE TESTS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
