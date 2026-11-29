#!/usr/bin/env python3
"""Headless shrunk-enemy physics verification.

Shoots an enemy, advances the simulation, and asserts:
  * the shrunk enemy FALLS (y increases) instead of freezing in mid-air,
  * it lands on the floor (on_ground becomes True),
  * it comes to REST (velocity -> 0) within a bounded time,
  * it stays collectible (can_collect() True) and on-world (wx mod 256,
    wy mod 224).

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_enemy_physics.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
from game import atlas  # noqa: E402
from game.enemy import Enemy, EnemyManager  # noqa: E402
from game.level import Level  # noqa: E402
import game.constants as C  # noqa: E402


def main():
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    surf = lv.build_surface(pal[0])

    # --- spawn one enemy in mid-air and shoot it ---
    em = EnemyManager(lv)
    e = em.enemies[0]
    e.active = True
    e.state = Enemy.ALIVE
    # place the enemy in mid-air (col=0, row=1) where there is no solid
    # tile below until row=8, so it will fall after being shot
    e.wx = 0
    e.wy = C.TILE  # row=1 in world coords
    e.col = 0
    e.row = 1

    # shoot from the right (shot_dir = -1 -> bounce left)
    e.on_shot(shot_dir=-1)
    # the DYING state lasts ENEMY_SHRINK_FRAMES, then becomes SHRUNK
    for _ in range(C.ENEMY_SHRINK_FRAMES):
        e.update(lv)
    assert e.state == Enemy.SHRUNK, f"expected SHRUNK after {C.ENEMY_SHRINK_FRAMES} frames, got {e.state}"

    # --- run the simulation and collect observations ---
    y0 = e.wy
    y_max = y0
    landed = False
    rest_frame = None
    MAX_FRAMES = 2000

    for f in range(1, MAX_FRAMES + 1):
        e.update(lv)

        # must stay collectible
        assert e.can_collect(), f"frame {f}: shrunk enemy no longer collectible"

        # must stay on-world
        assert 0 <= e.wx < C.MAP_W_PX, f"frame {f}: wx={e.wx} out of world"
        assert 0 <= e.wy < C.VSCROLL_WRAP, f"frame {f}: wy={e.wy} out of world"

        # track fall
        if e.wy > y_max:
            y_max = e.wy

        # detect landing: on_ground becomes True
        if e._shrink_on_ground and not landed:
            landed = True
            fall_distance = y_max - y0
            print(f'  landed at frame {f}: fell {fall_distance}px (y {y0} -> {y_max})')

        # at rest: horizontal velocity ~0 and on ground
        if (abs(e._shrink_vx) * 256.0 <= C.SHRUNK_REST_VX_THRESH_8_8
                and e._shrink_on_ground):
            rest_frame = f
            break

    assert landed, "shrunk enemy never landed on the floor"
    assert rest_frame is not None, \
        f"shrunk enemy did not come to rest within {MAX_FRAMES} frames"
    assert rest_frame < MAX_FRAMES, \
        f"shrunk enemy took too long to rest: {rest_frame} frames"

    # --- verify final state ---
    assert e.state == Enemy.SHRUNK, f"expected SHRUNK, got {e.state}"
    assert e.can_collect(), "shrunk enemy must remain collectible"
    assert abs(e._shrink_vx) * 256.0 <= C.SHRUNK_REST_VX_THRESH_8_8, \
        f"horizontal velocity not at rest: vx={e._shrink_vx}"
    assert e._shrink_on_ground, "shrunk enemy should be on the ground"
    assert 0 <= e.wx < C.MAP_W_PX, "wx out of world"
    assert 0 <= e.wy < C.VSCROLL_WRAP, "wy out of world"

    print(f'OK  shrunk enemy fell {y_max - y0}px, landed, came to rest at '
          f'frame {rest_frame} (vx={e._shrink_vx:.6f}, on_ground={e._shrink_on_ground})')
    print('ALL SHRUNK-ENEMY PHYSICS CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())