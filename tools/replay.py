#!/usr/bin/env python3
"""Headless replay runner: SDL_VIDEODRIVER=dummy + a scripted input file.

Runs the real game loop (title -> intro card -> play) for N frames with an
emulator-style input script ("from to button" lines; a = SMS button 1 = jump,
b = button 2 = shoot, start/left/right/up/down) and saves PNG frames + a
per-frame state trace.

Usage:
  python3 tools/replay.py FRAMES OUTDIR [scriptfile] [--shot N] [--trace]
  python3 tools/replay.py --help

Compare against the emulator with tools/compare_emu.py (tilemap + entity
positions rather than pixels, because particles/shake are a modern addition).
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402


def parse_script(path):
    """Read an emulator-style script: lines of "from to button".

    Malformed lines are a hard error (they used to be skipped silently, which
    made a typo'd script look like "no input").
    """
    out = []
    if path and os.path.exists(path):
        with open(path) as f:
            for lineno, line in enumerate(f, 1):
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                p = line.split()
                if len(p) != 3:
                    raise SystemExit('%s:%d: malformed script line %r '
                                     '(expected "from to button")'
                                     % (path, lineno, line))
                try:
                    a, b = int(p[0]), int(p[1])
                except ValueError:
                    raise SystemExit('%s:%d: malformed frame numbers in %r'
                                     % (path, lineno, line))
                out.append((a, b, p[2]))
    return out


def run(frames, outdir, script, shot_every=60, trace_out=None,
         start_immediately=True, seed=None):
    """Drive the real App loop headlessly, dumping frames + a state trace.

    ``seed`` pins the global RNG (enemy AI + particles draw from the
    ``random`` module) so a replay is byte-for-byte reproducible and can be
    compared across commits."""
    import main as game
    import config
    import game.constants as C

    if seed is not None:
        import random
        random.seed(seed)

    if start_immediately and not any(b == 'start' for (_, _, b) in script):
        # auto-start like a player would: start on the title, start on the card
        script = list(script) + [(30, 34, 'start'), (200, 204, 'start')]
    script.sort()

    pygame.init()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    from input import Input
    from game.audio import Audio

    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    inp = Input(scripted=script)

    os.makedirs(outdir, exist_ok=True)
    trace = []
    n = 0
    try:
        while n < frames:
            inp.update()
            if inp.quit_event:
                break
            nxt = app.scene.update(inp)
            if nxt and nxt in app.scenes:
                app.set_scene(nxt)
            app.scene.draw(screen)
            scene_name = app.scene.name
            rec = {'frame': n, 'scene': scene_name}
            if scene_name == 'play':
                ps = app.scene
                rec.update({'cam': int(ps.cam),
                            'vscroll': int(ps.player.vscroll),
                            'vvel': round(ps.player.vy(), 3),
                            'player_x': ps.player.x,
                            'player_y': int(ps.player.y),
                            'player_state': ps.player.state,
                            'lives': int(app.state.lives),
                            'round': int(app.state.round),
                            'score': int(app.state.score),
                            'enemies': [[int(e.type),
                                         int(e.screen_pos(ps.cam)[0]),
                                         int(e.screen_pos(ps.cam)[1]),
                                         int(e.state)]
                                        for e in ps.enemies.enemies]})
            trace.append(rec)
            if shot_every and n % shot_every == 0:
                pygame.image.save(screen,
                                  os.path.join(outdir, 'f%05d.png' % n))
            n += 1
    finally:
        pygame.quit()
    if trace_out:
        with open(trace_out, 'w') as f:
            json.dump(trace, f, default=str)
    return trace


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='replay.py',
        description='Headless replay of the real game loop with a scripted '
                    'input file (SDL_VIDEODRIVER=dummy).')
    ap.add_argument('frames', nargs='?', type=int, default=600,
                    help='number of frames to run (default 600)')
    ap.add_argument('outdir', nargs='?', default='/tmp/replay',
                    help='output directory for PNG frames (default /tmp/replay)')
    ap.add_argument('script', nargs='?', default=None,
                    help='input script file: lines of "from to button"')
    ap.add_argument('--shot', type=int, default=60, metavar='N',
                    help='save a PNG every N frames, 0 = none (default 60)')
    ap.add_argument('--trace', action='store_true',
                    help='write trace.json (per-frame state) into OUTDIR')
    ap.add_argument('--seed', type=int, default=None, metavar='N',
                    help='pin the RNG seed for a byte-reproducible replay '
                         '(default: unseeded)')
    args = ap.parse_args(argv)
    script = parse_script(args.script) if args.script else []
    trace_out = os.path.join(args.outdir, 'trace.json') if args.trace else None
    if trace_out:
        os.makedirs(args.outdir, exist_ok=True)
    trace = run(args.frames, args.outdir, script, args.shot, trace_out,
                seed=args.seed)
    scenes = {}
    for r in trace:
        scenes[r['scene']] = scenes.get(r['scene'], 0) + 1
    print('frames: %d  scene histogram: %s' % (len(trace), scenes))
    if trace_out:
        print('trace -> %s' % trace_out)


if __name__ == '__main__':
    main()
