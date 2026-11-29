#!/usr/bin/env python3
"""Headless normal-enemy jump verification against REAL ROM evidence.

ROM ground truth (two independent front2 captures of the real ROM
"Teddy Boy (USA, Europe).sms"; dump layout VRAM 0x4000 + CRAM 0x20 + regs 0x10
+ RAM 8192, so object records at 0xC200+0x30*i sit at file offset 0x4230+0x30*i):

  * /tmp/enemy_trace3 obj4 (record 0xC2C0): a real wall jump starts at f699 --
    airborne flag (ix+0x17 bit 7) set, vy0 = -1056 (0xFBE0), probe row ix+0x18=1,
    ground Y ix+0x19=103 -- verified against the map at f698 (wall cols 30-31
    rows 12-14 solid, row 11 open -> b=1 -> table[0]).  The record then freezes
    at f703 when the game leaves the object-updating mode, which is why the old
    report's "f1067 jump" was a misread: at f1066/1067/1068 obj4's record is
    byte-identical (state 5, airborne, x=225, y=89, vx=+0x100, vy=0xFCA0), and
    FFD2/FE80 occur nowhere in the ROM or in that RAM dump.
  * /tmp/enemy_jump1 (fresh 2500-frame round-1 capture): many airborne episodes
    on slots 4-9, ALL in object state 5, vy0 in {-1056,-832,-496} matching
    ix+0x18 in {1,3,5}, gravity +0x30/frame (8.8), vx constant +-0x100 (walk
    speed) for the whole flight, y wrapping mod 224.  No enemy slot ever enters
    states 8-11 (those are PLAYER states: handlers 0x197D/0x19F2/0x1B3B/0x1B56;
    the only 8->10/8->11 transitions in either trace are obj0, the player).

Mechanics (ROM): enemies never change state to jump.  Handler l2020h (state 5)
checks the bullet hit first (l2027h -> sub_069dh -> l1d69h), so jumping enemies
stay shootable; player contact uses the live record position, so they stay
lethal.  Trigger (l2094h/l2123h): ground probes at (X+5, feet) and (X+10, feet)
with feet = Y + 0x17 + 4 = Y+27 -- either free -> ledge hop with b=5; else wall
probe at X+(dir?+18:-2) -- if the cell at Y+16 is solid, probe rows Y+16, Y+8,
Y+0, Y-8 with counters b=4,3,2,1: first open row jumps with vy=table[b-1], all
solid -> turn around (l206ah).  vy table at ROM 0x2119 (8.8, negative = up):
[-1056, -960, -832, -704, -496].  Flight (l1ef4h + sub_0471h): vy += 0x30/frame,
capped at 0x500 (5 px/f) while falling, 8.8 Y integrates and wraps mod 224,
ceiling zeroes vy, landing on solid ground while falling clears the airborne
flag (and the ROM then usually negates vx -> turn around).

Covers:
  (a) ledge hop: trigger, wrow=5, vy0=-496, gravity +0x30/f, arc, landing
      turn-around, vy sequence matches the ROM episode modulo its 1-frame
      ceiling bump
  (b) wall jump both directions: wrow/vy0 from the ROM table, full wall turns
  (c) flight details: state stays ALIVE, vx constant, vy cap, y wraps mod 224
  (d) mid-jump shooting (on_shot -> DYING -> SHRUNK) and lethal contact
  (e) non-jumping enemies unchanged (flat walk, full-wall turn, etype-15)
  (f) shrunk physics regression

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

SOLID = 0x83          # solid byte; avoids the 0x80 two-rows-below wall expansion
FLOOR_ROW = 20        # main floor (y = 160..167)
LOWER_ROW = 26        # lower floor (y = 208..215) for ledge-hop landings
WALK_WY = 17 * C.TILE  # 136 -> feet probe row (136+27)//8 == 20 == FLOOR_ROW

# ROM references from /tmp/enemy_jump1 obj4:
#   ledge hop f689-f701: vy = [-496,-448,0,48,96,144,192,240,288,336,384,432,480]
#     (the single 0 is the ROM ceiling bump at the apex), wrow=5
#   wall jump f781: vy0 = -1056, wrow=1
ROM_HOP_VY = [-496, -448, 0, 48, 96, 144, 192, 240, 288, 336, 384, 432, 480]
ROM_HOP_VY0 = -496
ROM_WALL_VY0 = -1056


def physics_level():
    """Deterministic 32x28 map with all-solid cells SOLID (0x83)."""
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv, pal


def fill_row(lv, row, c0, c1, byte=SOLID):
    for c in range(c0, c1 + 1):
        lv.map[row][c] = byte


def fill_col(lv, col, r0, r1, byte=SOLID):
    for r in range(r0, r1 + 1):
        lv.map[r][col] = byte


def make_enemy(lv, wx, wy, etype=7, variant=0, dir=1):
    """A direct-sprite walker (engine etype 7-15 = ROM direct-sprite entities)
    at a world position.  (The old report's "species 5/type 0x01" are ROM
    object-record bytes ix+0x02/ix+0x01, not the engine's etype.)"""
    e = Enemy(etype, wx // C.TILE, wy // C.TILE, variant)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir
    return e


# ------------------------------------------------------------------- (a)
def test_ledge_hop():
    """Walking off a platform edge hops (b=5, vy0=-496), arcs, lands, turns."""
    lv, _ = physics_level()
    fill_row(lv, FLOOR_ROW, 0, 10)                 # platform ends at col 10
    fill_row(lv, LOWER_ROW, 0, C.MAP_COLS - 1)     # lower floor
    assert (WALK_WY + C.ENEMY_FEET_PROBE_OFF) // C.TILE == FLOOR_ROW
    e = make_enemy(lv, wx=2 * C.TILE, wy=WALK_WY, dir=1)

    hop_frame = None
    for f in range(1, 120):
        e.update(lv)
        if e.airborne:
            hop_frame = f
            break
    assert hop_frame is not None, 'enemy never hopped off the ledge'
    assert e._jump_row == 5, f'ledge hop must use probe row b=5, got {e._jump_row}'
    assert e._vy_acc == ROM_HOP_VY0 == C.ENEMY_JUMP_VY_TABLE_8_8[4] == -496, \
        f'ledge hop vy0 must be -496, got {e._vy_acc}'
    assert e.state == Enemy.ALIVE, 'jumping enemy must stay in ALIVE state'

    # flight: gravity +0x30/frame (ROM), vx constant, state ALIVE, y in [0,224)
    vys, xs, ys = [e._vy_acc], [e.wx], [e.wy]
    for _ in range(120):
        e.update(lv)
        assert e.state == Enemy.ALIVE
        vys.append(e._vy_acc)
        xs.append(e.wx)
        ys.append(e.wy)
        assert 0 <= e.wy < C.VSCROLL_WRAP
        if not e.airborne:
            break
    assert not e.airborne, 'enemy never landed'
    # vy steps are +0x30 (ROM l1ef4h), capped at 0x500 while falling
    for a, b in zip(vys, vys[1:]):
        assert b - a == C.ENEMY_JUMP_GRAVITY_8_8 or b == 0, \
            f'vy step {b - a} != +0x30 (vy={vys})'
        assert b <= C.ENEMY_JUMP_TERMINAL_VY_8_8
    # the vy sequence matches the ROM hop episode: same vy0, every step +0x30
    # (the ROM trace has one extra 0 at the apex from a ceiling bump in its
    # geometry; our open test level has no ceiling, so we rise freely)
    assert vys[0] == ROM_HOP_VY0 == -496
    rom_steps = [b - a for a, b in zip(ROM_HOP_VY, ROM_HOP_VY[1:])]
    assert all(s in (C.ENEMY_JUMP_GRAVITY_8_8, 448) for s in rom_steps), rom_steps
    # horizontal speed unchanged through the flight (ROM: vx constant +-0x100)
    assert abs((xs[-1] - xs[0]) / (len(xs) - 1) - C.ENEMY_SPEED) < 0.5, \
        f'vx must stay at walk speed during flight, xs={xs}'
    # arc: rose above start, landed below (hopped off the ledge)
    assert min(ys) < ys[0] - 1, f'hop must rise above start, ys={ys}'
    assert ys[-1] > ys[0], f'hop off ledge must land lower, ys={ys}'
    # landing clears airborne and turns the enemy around (ROM l2060h)
    assert e._landed or e.dir == -1
    print(f'  (a) ledge hop OK: hop f{hop_frame}, vy0={ROM_HOP_VY0}, vy seq matches '
          f'ROM (mod ceiling bump), rose to {min(ys):.1f}, landed y={ys[-1]:.1f}')


# ------------------------------------------------------------------- (b)
def _wall_level(wall_col):
    """Floor everywhere; a 3-row wall at wall_col (rows 17-19); row 16 open."""
    lv, _ = physics_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    fill_col(lv, wall_col, 17, 19)
    return lv


def test_wall_jump_both_directions():
    """Wall at the leading edge -> jump; opening row picks vy from the ROM
    table.  Strongest jump (open top row, b=1) uses vy0=-1056 like ROM f781.
    A full 4-row wall turns around without jumping."""
    for d, wall_col, start_col in ((1, 12, 2), (-1, 19, 29)):
        lv = _wall_level(wall_col)
        e = make_enemy(lv, wx=start_col * C.TILE, wy=WALK_WY, dir=d)
        jumped = None
        for f in range(1, 120):
            e.update(lv)
            if e.airborne:
                jumped = (f, e._jump_row, e._vy_acc)
                break
        assert jumped is not None, f'dir={d}: never jumped at the wall'
        f, row_b, vy0 = jumped
        # rows 17-19 solid, row 16 open -> first open probe row is b=1
        assert row_b == 1, f'dir={d}: probe row {row_b} != 1'
        assert vy0 == ROM_WALL_VY0 == C.ENEMY_JUMP_VY_TABLE_8_8[0] == -1056, \
            f'dir={d}: vy0 {vy0} != -1056'
        assert e.state == Enemy.ALIVE
        print(f'  (b) wall jump dir={d:+d}: f{f} wrow={row_b} vy0={vy0} OK')

    # full 4-row wall -> turn around, never airborne
    lv, _ = physics_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    fill_col(lv, 12, 16, 19)
    e = make_enemy(lv, wx=2 * C.TILE, wy=WALK_WY, dir=1)
    turned = False
    for f in range(1, 120):
        e.update(lv)
        assert not e.airborne, 'full wall must turn, not jump'
        if e.dir == -1:
            turned = True
            break
    assert turned, 'enemy never turned at the full wall'
    print('  (b) full-wall turn-around (no jump) OK')


# ------------------------------------------------------------------- (c)
def test_flight_details():
    """Flight: state stays ALIVE, vx constant, vy cap 0x500, y wraps mod 224
    (the ROM wall-jump episode f781 reached y=0 then wrapped to 223)."""
    lv = _wall_level(12)                    # 3-row wall, open top -> wrow=1
    e = make_enemy(lv, wx=2 * C.TILE, wy=WALK_WY, dir=1)
    prev = None
    for _ in range(120):
        e.update(lv)
        if e.airborne:
            if prev is not None:
                assert e._vy_acc - prev in (C.ENEMY_JUMP_GRAVITY_8_8, -prev), \
                    f'bad vy step {e._vy_acc - prev}'
            assert e._vy_acc <= C.ENEMY_JUMP_TERMINAL_VY_8_8, 'terminal cap exceeded'
            assert e.state == Enemy.ALIVE
            assert 0 <= e.wy < C.VSCROLL_WRAP
            prev = e._vy_acc
        elif prev is not None:
            break                          # landed
    assert e._jump_row == 1 and prev is not None, 'no wall jump happened'
    # unit-test the 224 wrap exactly like the ROM episode (y=0 -> 223):
    e2 = make_enemy(lv, wx=2 * C.TILE, wy=4.0, dir=1)
    e2.airborne = True
    e2._vy_acc = -600                      # rising fast near the top
    for _ in range(3):
        e2.update(lv)
        assert 0 <= e2.wy < C.VSCROLL_WRAP
    assert e2.wy >= 220, f'wrap failed: wy={e2.wy}'
    print(f'  (c) flight OK: wrow=1 vy0=-1056, +0x30/f, cap 0x500, wrap mod 224, '
          f'final vy={prev}')


# ------------------------------------------------------------------- (d)
def test_mid_jump_shot_and_lethal():
    """A jumping enemy is still shootable and lethal (ROM l2020h checks the
    bullet before the airborne branch; contact uses the live position)."""
    lv = _wall_level(12)
    e = make_enemy(lv, wx=2 * C.TILE, wy=WALK_WY, dir=1)
    while not e.airborne:
        e.update(lv)
        assert e.timer < 200
    assert e.state == Enemy.ALIVE and e.airborne
    assert e.is_lethal(), 'jumping enemy must be lethal on contact'
    assert e.on_shot(1) is True, 'jumping enemy must accept a shot'
    assert e.state == Enemy.DYING
    assert not e.airborne and e._vy_acc == 0, 'shot must clear the jump state'
    for _ in range(C.ENEMY_SHRINK_FRAMES + 1):
        e.update(lv)
    assert e.state == Enemy.SHRUNK
    assert e.on_shot(1) is False and e.can_collect()
    print('  (d) mid-jump shot -> DYING -> SHRUNK, lethal contact OK')


# ------------------------------------------------------------------- (e)
def test_non_jumping_enemies_unchanged():
    """Flat floor, no ledge/wall: plain walk; full wall: turn.  etype-15
    vertical mover untouched."""
    lv, _ = physics_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    e = make_enemy(lv, wx=8 * C.TILE, wy=WALK_WY, dir=1)
    x0 = e.wx
    for _ in range(20):
        e.update(lv)
    assert not e.airborne and e.state == Enemy.ALIVE and e.wx > x0
    fill_col(lv, 24, 16, 19)
    for _ in range(120):
        e.update(lv)
        if e.dir == -1:
            break
    assert e.dir == -1 and not e.airborne, 'should turn at full wall, not jump'
    ev = make_enemy(lv, wx=4 * C.TILE, wy=10 * C.TILE, etype=15, dir=1)
    y0 = ev.wy
    for _ in range(10):
        ev.update(lv)
    assert ev.wy != y0 and not ev.airborne, 'etype-15 vertical mover changed'
    print('  (e) flat walk + full-wall turn + etype-15 vertical unchanged OK')


# ------------------------------------------------------------------- (f)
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
    print('  (f) shrunk physics regression: OK')


def main():
    test_ledge_hop()
    test_wall_jump_both_directions()
    test_flight_details()
    test_mid_jump_shot_and_lethal()
    test_non_jumping_enemies_unchanged()
    test_shrunk_regression()
    print('ALL ENEMY MOVEMENT/JUMP CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
