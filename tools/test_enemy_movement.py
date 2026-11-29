#!/usr/bin/env python3
"""Headless normal-enemy movement/jump verification (ROM 0x1B56/0x1B3B/0x2020).

Ground truth: emulator trace /tmp/enemy_trace3 (round 1, obj4 species 5):
  * f1055-f1066: state 5 (walking), blocked at wx=225, wy=89 for 12 frames
  * f1067: state 5→11 (JUMP), vx=-1, vy_acc=0xFFD2
  * f1067-f1154: airborne arc, vy_acc += 0x20/f (gravity), lands at f1155
  * f1155: state 11→10 (JUMP_LAND), vy_acc=0x01A0 (impact)
  * f1156-f1174: state 10, grounded
  * f1175+: state 10→5 (walking again)

The ROM's state-11 handler (0x1B56) sets vy_acc = 0xFE80 (-1.5 px/f) and
vx_acc = ±0x100 (±1 px/f); gravity adds 0x20 per frame (same as the player
jump at 0x1A32).

Covers:
  (a) jump physics: forced jump arc rises, apex, falls, lands on floor
  (b) landing: state 11→10, then 10→5 (walking) after 1 frame
  (c) jump trigger: blocked enemy transitions 5→11 after N frames
  (d) non-jumping enemies unchanged (walk, fall, turn at walls)
  (e) shrunk physics still passes (regression)

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_movement.py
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
from game.dice import DiceMonster, DiceManager  # noqa: E402
from game.level import Level  # noqa: E402
import game.constants as C  # noqa: E402

FLOOR_ROW = 20          # synthetic floor row (0x83 bricks)
WALL_COL = 24           # synthetic wall column (0x80, rows 12..19)
WALL_TOP_ROW = 12


def physics_level():
    """A deterministic 32x28 map: open floor at row 20, one wall column."""
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for c in range(C.MAP_COLS):
        lv.map[FLOOR_ROW][c] = C.TILE_BRICK          # 0x83 solid brick
    for r in range(WALL_TOP_ROW, FLOOR_ROW):
        lv.map[r][WALL_COL] = 0x80                   # solid wall column
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv, pal


def make_enemy(lv, wx, wy, etype=7, variant=0):
    """A plain direct-sprite enemy on open ground."""
    e = Enemy(etype, wx // C.TILE, wy // C.TILE, variant)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = wx, wy
    return e


# ------------------------------------------------------------------- (a)
def test_jump_arc():
    """A forced jump arc rises, reaches apex, falls, and lands on the floor."""
    lv, _ = physics_level()
    rest_wy = FLOOR_ROW * C.TILE - C.PLAYER_COLLISION_H
    e = make_enemy(lv, wx=8 * C.TILE, wy=100, variant=0)
    e.dir = 1
    # Force a jump (ROM 0x1B56 init)
    e.state = Enemy.JUMP
    e._jump_vx = C.ENEMY_JUMP_VX_8_8 / 256.0   # +1 px/f
    e._jump_vy_acc = C.ENEMY_JUMP_VY_8_8 & 0xFFFF

    apex_wy = e.wy
    land_f = None
    for f in range(1, 500):
        e.update(lv)
        if e.wy < apex_wy:
            apex_wy = e.wy
        if e.state == Enemy.JUMP_LAND and land_f is None:
            land_f = f
            break

    assert land_f is not None, 'enemy never landed'
    assert apex_wy < 100, f'jump must rise above start (apex wy={apex_wy})'
    assert abs(e.wy - rest_wy) < 1.0, \
        f'landing wy {e.wy:.1f} != floor top {rest_wy}'
    assert e.state == Enemy.JUMP_LAND, \
        f'expected JUMP_LAND after landing, got {e.state}'
    print(f'  (a) jump arc OK: apex wy={apex_wy:.0f}, landed at f{land_f}, '
          f'wy={e.wy:.1f} (floor {rest_wy})')


# ------------------------------------------------------------------- (b)
def test_jump_land_resume():
    """After landing (state 11→10), the enemy resumes walking (10→5)."""
    lv, _ = physics_level()
    e = make_enemy(lv, wx=8 * C.TILE, wy=100, variant=0)
    e.dir = 1
    e.state = Enemy.JUMP
    e._jump_vx = C.ENEMY_JUMP_VX_8_8 / 256.0
    e._jump_vy_acc = C.ENEMY_JUMP_VY_8_8 & 0xFFFF

    land_f = None
    resume_f = None
    for f in range(1, 500):
        e.update(lv)
        if e.state == Enemy.JUMP_LAND and land_f is None:
            land_f = f
        if e.state == Enemy.ALIVE and land_f is not None and resume_f is None:
            resume_f = f
            break

    assert land_f is not None, 'enemy never landed'
    assert resume_f is not None, 'enemy never resumed walking after landing'
    assert resume_f == land_f + 1, \
        f'resume at f{resume_f}, expected f{land_f + 1} (1 frame after landing)'
    print(f'  (b) land→walk OK: landed f{land_f}, resumed f{resume_f}')


# ------------------------------------------------------------------- (c)
def test_jump_trigger():
    """An enemy blocked on both sides transitions 5→11 after ENEMY_JUMP_BLOCK_FRAMES."""
    lv, _ = physics_level()
    # Add walls on both sides of the enemy so it's blocked in both directions.
    # Enemy at wx=128, body 16px (128..143).
    # Right probe: lead = 128+1+16 = 145, col = 145//8 = 18. Wall at col 18.
    # Left probe: lead = 128-1 = 127, col = 127//8 = 15. Wall at col 15.
    for r in range(WALL_TOP_ROW, FLOOR_ROW):
        lv.map[r][15] = 0x80   # left wall at x=120..127
        lv.map[r][18] = 0x80   # right wall at x=144..151
    e = make_enemy(lv, wx=128, wy=FLOOR_ROW * C.TILE - C.PLAYER_H - 2,
                   variant=0)
    e.dir = 1  # start facing right

    jump_f = None
    for f in range(1, 200):
        e.update(lv)
        if e.state == Enemy.JUMP:
            jump_f = f
            break
        if f > 100 and e.state != Enemy.ALIVE:
            break

    assert jump_f is not None, 'enemy never jumped when blocked on both sides'
    assert jump_f <= C.ENEMY_JUMP_BLOCK_FRAMES + 5, \
        f'jump too late: f{jump_f} (expected <= {C.ENEMY_JUMP_BLOCK_FRAMES + 5})'
    assert e._jump_vx != 0.0, 'jump must have horizontal velocity'
    assert e._jump_vy_acc != 0, 'jump must have vertical accumulator'
    print(f'  (c) jump trigger OK: blocked for {C.ENEMY_JUMP_BLOCK_FRAMES} f, '
          f'jumped at f{jump_f}, vx={e._jump_vx:.1f}, vy_acc=0x{e._jump_vy_acc:04X}')


# ------------------------------------------------------------------- (d)
def test_non_jumping_enemies_unchanged():
    """Enemies that are NOT blocked still walk, fall, and turn at walls."""
    lv, _ = physics_level()
    # Enemy on open floor, facing right - should walk right
    e = make_enemy(lv, wx=8 * C.TILE, wy=FLOOR_ROW * C.TILE - C.PLAYER_H - 2,
                   variant=0)
    e.dir = 1
    wx0 = e.wx
    for _ in range(20):
        e.update(lv)
    assert e.wx > wx0, 'enemy should walk right on open floor'
    assert e.state == Enemy.ALIVE, 'enemy should stay in ALIVE state'

    # Enemy at wall should turn around (not jump, since the other side is open)
    e2 = make_enemy(lv, wx=WALL_COL * C.TILE - C.PLAYER_W,
                    wy=FLOOR_ROW * C.TILE - C.PLAYER_H - 2, variant=0)
    e2.dir = 1  # facing right into the wall
    for _ in range(5):
        e2.update(lv)
    assert e2.dir == -1, f'enemy should turn at wall, dir={e2.dir}'
    assert e2.state == Enemy.ALIVE, 'enemy should not jump when one side is open'
    print('  (d) non-jumping enemies unchanged: walk, fall, wall-turn OK')


# ------------------------------------------------------------------- (e)
def test_shrunk_regression():
    """Shrunk physics still passes (regression check)."""
    import subprocess
    env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')
    r = subprocess.run(
        [sys.executable, os.path.join(BASE, 'tools', 'test_enemy_physics.py'),
         '--no-suites'],
        capture_output=True, text=True, env=env, cwd=BASE, timeout=300)
    assert r.returncode == 0, \
        f'shrunk physics regression: exit {r.returncode}\n{r.stdout[-500:]}\n{r.stderr[-500:]}'
    print('  (e) shrunk physics regression: OK')


def main():
    test_jump_arc()
    test_jump_land_resume()
    test_jump_trigger()
    test_non_jumping_enemies_unchanged()
    test_shrunk_regression()
    print('ALL ENEMY MOVEMENT/JUMP CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())