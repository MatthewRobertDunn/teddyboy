#!/usr/bin/env python3
"""Headless replay runner: SDL_VIDEODRIVER=dummy + a scripted input file.

Runs the real game loop (title -> intro card -> play) for N frames with an
emulator-style input script ("from to button" lines; a=A/fire, b=B, start,
right/left) and saves PNG frames + a per-frame state trace.

Usage:
  python3 tools/replay.py FRAMES OUTDIR [scriptfile] [--shot N] [--trace]

Compare against the emulator with tools/compare_emu.py (tilemap + entity
positions rather than pixels, because particles/shake are a modern addition).
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402


def parse_script(path):
    out = []
    if path and os.path.exists(path):
        with open(path) as f:
            for line in f:
                p = line.split()
                if len(p) >= 3:
                    out.append((int(p[0]), int(p[1]), p[2]))
    return out


def run(frames, outdir, script, shot_every=60, trace_out=None,
        start_immediately=True):
    """Drive the real App loop headlessly, dumping frames + a state trace."""
    import main as game
    import config
    import game.constants as C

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
    saved_opts = game.save_options
    game.save_options = lambda o: None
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
        game.save_options = saved_opts
        pygame.quit()
    if trace_out:
        with open(trace_out, 'w') as f:
            json.dump(trace, f, default=str)
    return trace


def main():
    frames = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    outdir = sys.argv[2] if len(sys.argv) > 2 else '/tmp/replay'
    script = parse_script(sys.argv[3]) if len(sys.argv) > 3 else []
    shot_every = 60
    if '--shot' in sys.argv:
        shot_every = int(sys.argv[sys.argv.index('--shot') + 1])
    trace_out = os.path.join(outdir, 'trace.json') if '--trace' in sys.argv \
        else None
    if trace_out:
        os.makedirs(outdir, exist_ok=True)
    trace = run(frames, outdir, script, shot_every, trace_out)
    scenes = {}
    for r in trace:
        scenes[r['scene']] = scenes.get(r['scene'], 0) + 1
    print('frames: %d  scene histogram: %s' % (len(trace), scenes))
    if trace_out:
        print('trace -> %s' % trace_out)


if __name__ == '__main__':
    main()
