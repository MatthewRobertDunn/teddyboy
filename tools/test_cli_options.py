#!/usr/bin/env python3
"""Headless checks for the two CLI cheats: --level N and --infinite-lives.

Covered:
  * argparse defaults, --help listing, valid bounds (1 and ROUNDS_MAX) and
    rejected values (0, negative, > ROUNDS_MAX, non-numeric) with a useful
    argparse error;
  * main() wiring: the cheats reach run()'s opts, the existing
    --scale/--crt/--fullscreen/--mute/--windowed flags still behave, saved
    options.json values still apply, and the cheats are never persisted;
  * App boot with --level N: the intro card runs its normal CARD_DURATION
    flow, play.enter() loads the level for state.round, and the real HUD /
    intro card draw the requested round (pixel check) - including high and
    wrapped-cycle rounds (51, ROUNDS_MAX);
  * no flags: title boot, round 1, exactly the old behaviour;
  * --infinite-lives: a REAL enemy-contact death, repeated deaths and a
    time-up never decrement the counter and never reach game over, while the
    death animation, restart flow, scoring, extra lives, round progression
    and the round-limit game over stay untouched (no invulnerability);
  * normal mode still decrements and still game-overs at the last life.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_cli_options.py
"""
import io
import json
import os
import shutil
import sys
import tempfile
from contextlib import redirect_stderr

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import config  # noqa: E402
import game.constants as C  # noqa: E402
import main as game  # noqa: E402
from game import atlas  # noqa: E402
from game.audio import Audio  # noqa: E402
from input import Input  # noqa: E402

FAILS = []


def check(cond, msg):
    if cond:
        print('OK  ' + msg)
    else:
        print('FAIL ' + msg)
        FAILS.append(msg)


# ------------------------------------------------------------------- helpers
def build(extra=None, scripted=None):
    """A headless App exactly like tools/replay.py builds one."""
    pygame.init()
    opts = dict(scale=2, crt=False, fullscreen=False, mute=True)
    opts.update(extra or {})
    app = game.App(opts, headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    return app, screen, Input(scripted=list(scripted or []))


def step(app, screen, inp, log=None):
    """One frame of the real loop (update -> scene switch -> draw)."""
    inp.update()
    nxt = app.scene.update(inp)
    if nxt and nxt in app.scenes:
        app.set_scene(nxt)
    app.scene.draw(screen)
    if log is not None:
        log.append(app.scene.name)
    return app.scene.name


def run_until(app, screen, inp, name, limit=400, log=None):
    for _ in range(limit):
        if step(app, screen, inp, log) == name:
            return True
    return False


def count_to_play(app, screen, inp, limit=400):
    for i in range(limit):
        if step(app, screen, inp) == 'play':
            return i + 1
    return None


def play_frames(app, screen, inp, cond, limit, log=None):
    """Run play frames until cond() is true.  Returns (frames, ok).

    Stops early (ok=False) if the scene leaves 'play' - a death or a clear
    that we did not ask for makes the test meaningless.
    """
    ps = app.scenes['play']
    for i in range(limit):
        if step(app, screen, inp, log) != 'play':
            return i, False
        if cond(ps):
            return i + 1, True
    return limit, False


def text_surface(s, pal, bg):
    surf = pygame.Surface((max(1, 8 * len(s)), 8), pygame.SRCALPHA)
    surf.fill(tuple(bg) + (255,))
    atlas.text(surf, s, 0, 0, pal)
    return surf


def crop(surf, x, y, w, h):
    out = pygame.Surface((w, h), pygame.SRCALPHA)
    out.blit(surf, (0, 0), (x, y, w, h))
    return out


def _pixels(surf):
    tobytes = getattr(pygame.image, 'tobytes', None) or pygame.image.tostring
    return tobytes(surf, 'RGBA')


def same(a, b):
    return a.get_size() == b.get_size() and _pixels(a) == _pixels(b)


def hud_draws_round(app, n):
    """(draws n, differs from another round) - the real HUD's ROUND digits."""
    ps = app.scenes['play']
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    surf.fill((0, 0, 0, 255))
    ps.hud.draw(surf, ps.pal)
    txt = '%02d' % n
    got = crop(surf, 176, 2, 8 * len(txt), 8)
    other = '%02d' % (2 if n == 1 else 1)
    return (same(got, text_surface(txt, ps.pal[0], (0, 0, 0))),
            not same(got, text_surface(other, ps.pal[0], (0, 0, 0))))


def intro_card_draws_round(app, n):
    """(draws n, differs from another round) - the real round-card digits."""
    intro = app.scenes['intro']
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    intro.draw(surf)
    bg = app.palette('round_intro')[0]
    txt = '%d' % n
    got = crop(surf, 136, 24, 8 * len(txt), 8)
    other = '%d' % (2 if n == 1 else 1)
    return (same(got, text_surface(txt, bg, bg[0])),
            not same(got, text_surface(other, bg, bg[0])))


# ------------------------------------------------------------- 1. argparse
def test_argparse():
    ap = game.build_arg_parser()
    d = ap.parse_args([])
    check(d.level is None and d.infinite_lives is False,
          'defaults: no --level, --infinite-lives off')
    check(d.scale is None and d.crt is None and d.fullscreen is None
          and d.windowed is False and d.mute is False,
          'defaults: presentation flags unset (saved options.json applies)')

    h = ap.format_help()
    check('--level' in h and '--infinite-lives' in h,
          '--help documents both cheats')
    check(all(f in h for f in ('--scale', '--crt', '--fullscreen',
                               '--windowed', '--mute')),
          '--help still documents the existing options')

    a = ap.parse_args(['--level', '1', '--infinite-lives'])
    check(a.level == 1 and a.infinite_lives is True,
          '--level 1 accepted (lowest round)')
    a = ap.parse_args(['--level', str(C.ROUNDS_MAX)])
    check(a.level == C.ROUNDS_MAX,
          '--level %d accepted (ROUNDS_MAX)' % C.ROUNDS_MAX)
    a = ap.parse_args(['--level=7'])
    check(a.level == 7, '--level=7 (equals form) accepted')

    for bad in ('0', '-1', str(C.ROUNDS_MAX + 1), 'abc', '1.5', ''):
        err = io.StringIO()
        code = None
        try:
            with redirect_stderr(err):
                ap.parse_args(['--level', bad])
        except SystemExit as e:
            code = e.code
        text = err.getvalue()
        check(code == 2 and '--level' in text and
              ('1-%d' % C.ROUNDS_MAX) in text,
              '--level %r rejected by argparse naming the 1-%d range'
              % (bad, C.ROUNDS_MAX))


# ------------------------------------------------------ 2. main() wiring
def test_main_wiring():
    tmp = tempfile.mkdtemp(prefix='teddyboy-cli-')
    old_dir = config.USER_DIR
    old_run = game.run
    captured = {}

    def fake_run(opts=None, **kw):
        captured['opts'] = opts
        return 0

    config.USER_DIR = tmp
    game.run = fake_run
    try:
        game.save_options({'scale': 5, 'crt': True, 'fullscreen': False,
                           'mute': False})
        game.main([])
        opts = captured.get('opts') or {}
        check(opts.get('scale') == 5 and opts.get('crt') is True,
              'main(): saved options.json still applies when no flag is given')
        check(opts.get('level') is None and opts.get('infinite_lives') is False,
              'main(): both cheats default to off')

        captured.clear()
        game.main(['--level', '9', '--infinite-lives', '--scale', '3',
                   '--crt', '--mute'])
        opts = captured.get('opts') or {}
        check(opts.get('level') == 9 and opts.get('infinite_lives') is True,
              'main(): --level 9 --infinite-lives reach run()')
        check(opts.get('scale') == 3 and opts.get('crt') is True
              and opts.get('mute') is True,
              'main(): --scale/--crt/--mute still override the saved options')

        captured.clear()
        game.main(['-f', '--windowed'])
        check((captured.get('opts') or {}).get('fullscreen') is False,
              'main(): --windowed wins over -f/--fullscreen')
        captured.clear()
        game.main(['-f'])
        check((captured.get('opts') or {}).get('fullscreen') is True,
              'main(): -f/--fullscreen still works')

        captured.clear()
        err = io.StringIO()
        code = None
        try:
            with redirect_stderr(err):
                game.main(['--level', str(C.ROUNDS_MAX + 1)])
        except SystemExit as e:
            code = e.code
        check(code == 2 and not captured,
              'main(): an invalid --level exits 2 without starting the game')

        # the cheats never become the next launch's defaults
        captured.clear()
        game.main(['--level', '12', '--infinite-lives'])
        with open(os.path.join(tmp, 'options.json')) as f:
            saved = json.load(f)
        check('level' not in saved and 'infinite_lives' not in saved,
              'save_options() drops the cheat keys (options.json stays clean)')
        check(saved.get('scale') == 3 or saved.get('scale') is not None,
              'save_options() still writes the presentation options')
        opts = game.load_options()
        check('level' not in opts and 'infinite_lives' not in opts,
              'load_options() never resurrects a cheat')
        with open(os.path.join(tmp, 'options.json'), 'w') as f:
            json.dump({'scale': 5, 'level': 12, 'infinite_lives': True}, f)
        opts = game.load_options()
        check(opts['scale'] == 5 and 'level' not in opts
              and 'infinite_lives' not in opts,
              'stale cheat keys in options.json are ignored')
    finally:
        game.run = old_run
        config.USER_DIR = old_dir
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------- 3. default boot (round 1)
def test_default_boot():
    app, screen, inp = build(scripted=[(1, 2, 'start')])
    check(app.scene.name == 'title', 'no flags: boots the title screen')
    check(app.state.round == 1, 'no flags: round 1')
    check(app.state.infinite_lives is False, 'no flags: infinite lives off')
    check(app.start_level is None, 'no flags: no start level')
    check(run_until(app, screen, inp, 'play', limit=400),
          'no flags: title -> round card -> play')
    ps = app.scenes['play']
    check(app.state.round == 1 and ps.level.index == 1,
          'no flags: round 1 loaded in play')
    check(hud_draws_round(app, 1) == (True, True),
          'no flags: the HUD draws ROUND 01')


# -------------------------------------------------------- 4. --level N boot
def test_level_boot():
    for n in (7, 51, C.ROUNDS_MAX):
        app, screen, inp = build({'level': n})   # no input: the card times out
        check(app.scene.name == 'intro',
              '--level %d: boots straight into the round card' % n)
        check(app.state.round == n,
              '--level %d: state.round armed before the card' % n)
        draws, distinct = intro_card_draws_round(app, n)
        check(draws and distinct,
              '--level %d: the round card draws ROUND %d' % (n, n))
        frames = count_to_play(app, screen, inp, limit=400)
        check(frames is not None and frames >= C.CARD_DURATION,
              '--level %d: the normal %d-frame card ran before play (%s f)'
              % (n, C.CARD_DURATION, frames))
        ps = app.scenes['play']
        check(app.scene.name == 'play' and ps.mode == 'play',
              '--level %d: play.enter() loaded the round' % n)
        check(app.state.round == n and ps.level.index == n,
              '--level %d: PlayScene loaded level index %d' % (n, n))
        check(ps.hud.p1.round == n,
              '--level %d: HUD bound to round %d' % (n, n))
        draws, distinct = hud_draws_round(app, n)
        check(draws and distinct,
              '--level %d: the real HUD draws ROUND %d' % (n, n))
        check(app.state.lives == C.LIVES_START and app.state.score == 0,
              '--level %d: lives/score start at the normal values' % n)
        check(ps.hud.time_fraction > 0.9,
              '--level %d: the round got a fresh TIME bar' % n)

    # a wrapped-cycle round (51-100 reuse the 1-50 data) still loads
    app, screen, inp = build({'level': 51})
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    from game.level import Level
    check(ps.level.index == 51 and ps.level.map == Level(1).map,
          '--level 51: wrapped-cycle data loaded as round 51')


# ------------------------------------------------- 5. --infinite-lives death
def test_infinite_lives():
    app, screen, inp = build({'infinite_lives': True},
                             scripted=[(1, 2, 'start')])
    check(app.state.infinite_lives is True,
          '--infinite-lives: the state flag is set')
    check(run_until(app, screen, inp, 'play', limit=400),
          '--infinite-lives: reaches play')
    ps = app.scenes['play']
    lives0 = app.state.lives
    check(lives0 == C.LIVES_START,
          '--infinite-lives: starts with %d lives' % lives0)

    # --- a REAL enemy contact must still kill (no invulnerability) --------
    log = []
    frames, died = play_frames(app, screen, inp, lambda s: s.mode == 'dying',
                               1200, log)
    check(died and ps.player.state == ps.player.STATE_HURT,
          '--infinite-lives: a real enemy contact still kills (%d f)' % frames)
    check('gameover' not in log, '--infinite-lives: no game over on death')
    reached = run_until(app, screen, inp, 'intro', limit=400, log=log)
    check(reached, '--infinite-lives: the death animation ends in the round card')
    check(app.state.lives == lives0,
          '--infinite-lives: the death cost no life (%d -> %d)'
          % (lives0, app.state.lives))
    check(app.state.game_over is False and 'gameover' not in log,
          '--infinite-lives: the run did not end')

    # --- repeated deaths (same _die() entry point the contact uses) -------
    for i in range(2, 5):
        check(run_until(app, screen, inp, 'play', limit=400, log=log),
              '--infinite-lives: back in play for death %d' % i)
        ps = app.scenes['play']
        ps._die()
        check(ps.mode == 'dying',
              '--infinite-lives: death %d starts the normal dying animation' % i)
        ok = run_until(app, screen, inp, 'intro', limit=400, log=log)
        check(ok and app.state.lives == lives0,
              '--infinite-lives: death %d leaves %d lives, round card follows'
              % (i, lives0))
    check('gameover' not in log,
          '--infinite-lives: 4 deaths, never a game over')

    # --- even the last life survives --------------------------------------
    app.state.lives = 1
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    ps._die()
    ok = run_until(app, screen, inp, 'intro', limit=400, log=log)
    check(ok and app.state.lives == 1 and app.state.game_over is False,
          '--infinite-lives: at 1 life the run still restarts with 1 life')

    # --- time-up ----------------------------------------------------------
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    ps.hud.bar_px = 0                    # the TIME bar is empty
    step(app, screen, inp)
    check(ps.mode == 'timeup', '--infinite-lives: the TIME bar runs out')
    ok = run_until(app, screen, inp, 'intro', limit=200, log=log)
    check(ok and app.state.lives == 1,
          '--infinite-lives: time-up keeps the same lives and restarts the card')
    check('gameover' not in log, '--infinite-lives: no game over on time-up')


# ------------------------------------ 6. scoring / progression not touched
def test_flag_is_only_about_lives():
    app, screen, inp = build({'infinite_lives': True},
                             scripted=[(1, 2, 'start')])
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']

    app.state.score = 0
    gained, extra = app.state.add_score(C.ENEMY_SHOOT_SCORE)
    check(gained == C.ENEMY_SHOOT_SCORE and app.state.score == gained
          and extra == 0,
          '--infinite-lives: scoring is unchanged')
    lives_before = app.state.lives
    app.state.scorer.extra_life_guard = False
    gained, extra = app.state.add_score(40000)
    check(extra == 1 and app.state.lives == lives_before + 1,
          '--infinite-lives: the ROM extra-life award still works')

    # round clear still advances the round (flag must not freeze progression)
    app.state.round = 3
    app.state.dice_bonus = False
    app.state.bonus = None
    ps.mode = 'clearing'
    ps.timer = 0
    ok = run_until(app, screen, inp, 'intro', limit=C.CLEARING_FRAMES + 60)
    check(ok and app.state.round == 4,
          '--infinite-lives: a round clear still advances 3 -> 4')

    # the round-limit game over is a round rule, not a life rule: untouched
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    app.state.round = C.ROUNDS_MAX
    app.state.dice_bonus = False
    ps.mode = 'clearing'
    ps.timer = 0
    ok = run_until(app, screen, inp, 'gameover',
                   limit=C.CLEARING_FRAMES + 60)
    check(ok and app.state.game_over is True,
          '--infinite-lives: the round-limit game over is NOT suppressed')


# ---------------------------------------------------- 7. normal mode intact
def test_normal_mode():
    app, screen, inp = build(scripted=[(1, 2, 'start')])
    check(app.state.infinite_lives is False, 'normal mode: flag off')
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    lives0 = app.state.lives
    ps._die()
    check(ps.mode == 'dying', 'normal mode: death enters the dying animation')
    ok = run_until(app, screen, inp, 'intro', limit=400)
    check(ok and app.state.lives == lives0 - 1,
          'normal mode: a death still costs one life (%d -> %d)'
          % (lives0, app.state.lives))

    # last life -> game over
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    app.state.lives = 1
    app.state.game_over = False
    ps._die()
    ok = run_until(app, screen, inp, 'gameover', limit=400)
    check(ok, 'normal mode: the last life still ends in game over')
    check(app.state.lives == 0 and app.state.game_over is True,
          'normal mode: lives 1 -> 0 and game_over set')

    # time-up in normal mode costs a life too
    app, screen, inp = build(scripted=[(1, 2, 'start')])
    run_until(app, screen, inp, 'play', limit=400)
    ps = app.scenes['play']
    lives0 = app.state.lives
    ps.hud.bar_px = 0
    step(app, screen, inp)
    check(ps.mode == 'timeup', 'normal mode: the TIME bar runs out')
    ok = run_until(app, screen, inp, 'intro', limit=200)
    check(ok and app.state.lives == lives0 - 1,
          'normal mode: a time-up still costs one life (%d -> %d)'
          % (lives0, app.state.lives))


# ------------------------------------------- 8. the real run() loop, headless
def test_headless_run_smoke():
    """End-to-end: the real run() loop boots with both cheats, runs the card
    and the play scene, and still leaves options.json free of cheat keys."""
    tmp = tempfile.mkdtemp(prefix='teddyboy-run-')
    old_dir = config.USER_DIR
    config.USER_DIR = tmp
    try:
        opts = game.load_options()
        opts.update({'level': 5, 'infinite_lives': True, 'mute': True})
        frames = game.run(opts, headless=True, max_frames=220)
        check(frames == 220,
              'run(): headless boot with --level 5 --infinite-lives ran 220 '
              'frames (card -> play)')
        with open(os.path.join(tmp, 'options.json')) as f:
            saved = json.load(f)
        check('level' not in saved and 'infinite_lives' not in saved,
              'run(): neither cheat leaks into the saved options')
    finally:
        config.USER_DIR = old_dir
        shutil.rmtree(tmp, ignore_errors=True)
        pygame.init()


def main():
    test_argparse()
    test_main_wiring()
    test_default_boot()
    test_level_boot()
    test_infinite_lives()
    test_flag_is_only_about_lives()
    test_normal_mode()
    test_headless_run_smoke()
    print()
    if FAILS:
        print('%d FAILURE(S):' % len(FAILS))
        for f in FAILS:
            print('  - ' + f)
        return 1
    print('All CLI option tests passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
