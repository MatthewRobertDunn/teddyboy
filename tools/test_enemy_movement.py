#!/usr/bin/env python3
"""Normal-enemy jump: frame-exact replay of real ROM episodes + trigger rules.

ROM ground truth (two independent front2 captures of the real ROM
"Teddy Boy (USA, Europe).sms"; dump = VRAM 0x4000 + CRAM 0x20 + regs 0x10 +
RAM 8192, so RAM 0xC200+0x30*i = file offset 0x4230+0x30*i):

  * object records live at RAM 0xC200 + 0x30*i, stride 0x30; objects 4-11 are
    the round-1 walkers (state 5, ix+0x11 = 5).  Fields used here: ix+0x08/0x09
    X 8.8, ix+0x0a/0x0b Y 8.8, ix+0x12/0x13 vx (8.8 big-endian pair),
    ix+0x14/0x15 vy (8.8 big-endian), ix+0x17 flags (bit0 dir, bit1 falling,
    bit2 no ceiling bounce, bit4 re-jump, bit6 wall hit, bit7 airborne),
    ix+0x18 trigger counter b, ix+0x19 Y at take-off, ix+0x1c = 0x17 height.
  * the ROM's collision map is its working copy at RAM 0xC800 (row*32+col,
    solid = bit 7) -- sub_0646h builds the address from (Y+b, X+c) exactly that
    way, so the maps below ARE the ROM's collision map of the recorded frame.
  * /tmp/enemy_jump1 has 208 airborne episodes on 8 walkers; /tmp/enemy_trace3
    repeats the same physics (its object update freezes at f704 when the game
    leaves the play mode, which is why the old "f1067 jump" report misread it).

Replayed episodes below (all in /tmp/enemy_jump1, engine output compared to the
ROM record frame by frame -- X, Y, vy and the airborne flag):
  A  obj4 f689-f701  ledge hop, b=5 (vy0 = -496): the apex frame f691 has
     vy = 0 and does not move (body-row probe), the landing f701 moves exactly
     1 px (the l1f6dh snap clamp) instead of 1.875.
  B  obj4 f1042-f1074 wall jump, b=1 (vy0 = -1056): the wall probe freezes X on
     f1043, f1051-f1054, f1062-f1064; the apex f1062 is again a vy=0 frame; the
     landing f1074 is a 1 px snap.
  C  obj5 f1057-f1076 + f1077-f1095: repeated jumps in a wall well.  The f1076
     landing has a wall hit but int(Y)=166 != int(take-off Y)=167, so bit4
     stays clear (ROM ix+0x17 = 0x46) and f1077 is an ordinary trigger with the
     same b=3.  The f1095 landing DOES match the take-off Y (167) -> bit4
     (0x16) -> f1096 re-jumps with the same b=3 and no movement (0x84).

ROM frames whose record did not advance at all (the ROM's main loop skipped the
object update: f1047, f1058, f1067, f1070 here) are dropped from the expected
sequences -- the engine steps once per advancing ROM frame.

Mechanics implemented (see game/constants.py for the annotated addresses):
trigger l2094h/l20d3h/l2123h, flight l1ef4h (gravity, vy store, pre-integration
probes, snap clamp, airborne wall probe), landing handler l2060h (1-in-4 turn
from `ld a,r; and 3`, else the bit4 re-jump).

Covers: the three replayed episodes, both trigger classes in both directions
for every counter b, the full-wall turn, the landing-turn RNG (always/never/
seeded distribution), the apex bump and the y wrap, mid-jump shooting and
lethal contact, non-jumping types (etype 15), the shrunk-physics regression, a
real round-1 EnemyManager trajectory check and a real PlayScene run.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_movement.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import random  # noqa: E402

import pygame  # noqa: E402

import game.constants as C  # noqa: E402
from game.enemy import Enemy, EnemyManager  # noqa: E402
from game.dice import DiceMonster  # noqa: E402
from game.level import Level  # noqa: E402

SOLID = 0x83          # solid byte; avoids the 0x80 two-rows-below expansion
FLOOR_ROW = 20        # main floor (y = 160..167)

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# ---------------------------------------------------------------------------
# ROM data: collision maps (RAM 0xC800 of /tmp/enemy_jump1) and episodes
# ---------------------------------------------------------------------------
MAP_A = [                      # /tmp/enemy_jump1 f689 (episode A)
    '#.......########################',
    '................................',
    '................................',
    '................................',
    '..#####.......###...............',
    '..............###...............',
    '....##........###...............',
    '....##..........................',
    '#################.......########',
    '................................',
    '....................##..........',
    '....................##..........',
    '#.................#####.......##',
    '#.............................##',
    '#.............................##',
    '................................',
    '#.......########################',
    '................................',
    '................................',
    '................................',
    '..#####.......###...............',
    '..............###...............',
    '....##........###...............',
    '....##..........................',
    '#################.......########',
    '#.............................##',
    '#...................##........##',
    '#...................##........##',
]
MAP_B = [                      # /tmp/enemy_jump1 f1042 (= f1057, episodes B/C)
    '#.......########################',
    '................................',
    '................................',
    '................................',
    '..#####........##...............',
    '...............##...............',
    '...............##...............',
    '................................',
    '#################.......########',
    '................................',
    '................................',
    '................................',
    '#.................#####.......##',
    '#.............................##',
    '#.............................##',
    '................................',
    '#.......########################',
    '................................',
    '................................',
    '................................',
    '..#####.......###...............',
    '..............###...............',
    '....##........###...............',
    '....##..........................',
    '#################.......########',
    '#.............................##',
    '#...................##........##',
    '#...................##........##',
]

# (x, y, vy, airborne) per advancing ROM frame, starting at the trigger frame
EP_HOP = dict(
    f0=689, x=47.0, y=32.0, dir=1, b=5,
    seq=[
        (47.0, 32.0, -1.9375, True),
        (48.0, 30.25, -1.75, True),
        (49.0, 30.25, 0.0, True),
        (50.0, 30.4375, 0.1875, True),
        (51.0, 30.8125, 0.375, True),
        (52.0, 31.375, 0.5625, True),
        (53.0, 32.125, 0.75, True),
        (54.0, 33.0625, 0.9375, True),
        (55.0, 34.1875, 1.125, True),
        (56.0, 35.5, 1.3125, True),
        (57.0, 37.0, 1.5, True),
        (58.0, 38.6875, 1.6875, True),
        (59.0, 39.6875, 1.875, False),
    ])
EP_WALL = dict(
    f0=1042, x=94.0, y=167.9375, dir=1, b=1,
    seq=[
        (94.0, 167.9375, -4.125, True),
        (94.0, 164.0, -3.9375, True),
        (95.0, 160.25, -3.75, True),
        (96.0, 156.6875, -3.5625, True),
        (97.0, 153.3125, -3.375, True),
        (98.0, 150.125, -3.1875, True),
        (99.0, 147.125, -3.0, True),
        (100.0, 144.3125, -2.8125, True),
        (100.0, 141.6875, -2.625, True),
        (100.0, 139.25, -2.4375, True),
        (100.0, 137.0, -2.25, True),
        (100.0, 134.9375, -2.0625, True),
        (101.0, 133.0625, -1.875, True),
        (102.0, 131.375, -1.6875, True),
        (103.0, 129.875, -1.5, True),
        (104.0, 128.5625, -1.3125, True),
        (105.0, 127.4375, -1.125, True),
        (106.0, 126.5, -0.9375, True),
        (106.0, 126.5, 0.0, True),
        (106.0, 126.6875, 0.1875, True),
        (106.0, 127.0625, 0.375, True),
        (107.0, 127.625, 0.5625, True),
        (108.0, 128.375, 0.75, True),
        (109.0, 129.3125, 0.9375, True),
        (110.0, 130.4375, 1.125, True),
        (111.0, 131.75, 1.3125, True),
        (112.0, 133.25, 1.5, True),
        (113.0, 134.9375, 1.6875, True),
        (114.0, 135.9375, 1.875, False),
    ])
EP_BOUNCE = dict(
    f0=1057, x=49.0, y=167.75, dir=-1, b=3,
    seq=[
        (49.0, 167.75, -3.25, True),
        (49.0, 164.6875, -3.0625, True),
        (48.0, 161.8125, -2.875, True),
        (47.0, 159.125, -2.6875, True),
        (46.0, 156.625, -2.5, True),
        (46.0, 156.625, 0.0, True),
        (46.0, 156.8125, 0.1875, True),
        (46.0, 157.1875, 0.375, True),
        (46.0, 157.75, 0.5625, True),
        (46.0, 158.5, 0.75, True),
        (46.0, 159.4375, 0.9375, True),
        (45.0, 160.5625, 1.125, True),
        (44.0, 161.875, 1.3125, True),
        (44.0, 163.375, 1.5, True),
        (44.0, 165.0625, 1.6875, True),
        (44.0, 166.9375, 1.875, True),
        (44.0, 167.9375, 2.0625, False),
    ])
EP_BOUNCE2 = dict(
    f0=1077, x=44.0, y=167.9375, dir=-1, b=3,
    seq=[
        (44.0, 167.9375, -3.25, True),
        (44.0, 164.875, -3.0625, True),
        (44.0, 162.0, -2.875, True),
        (44.0, 159.3125, -2.6875, True),
        (44.0, 156.8125, -2.5, True),
        (44.0, 156.8125, 0.0, True),
        (44.0, 157.0, 0.1875, True),
        (44.0, 157.375, 0.375, True),
        (44.0, 157.9375, 0.5625, True),
        (44.0, 158.6875, 0.75, True),
        (44.0, 159.625, 0.9375, True),
        (44.0, 160.75, 1.125, True),
        (44.0, 162.0625, 1.3125, True),
        (44.0, 163.5625, 1.5, True),
        (44.0, 165.25, 1.6875, True),
        (44.0, 167.125, 1.875, True),
        (44.0, 167.125, 2.0625, False),
    ])


class FixedRng:
    """Deterministic stand-in for the Z80 R register read at ROM l2064h."""

    def __init__(self, value):
        self.value = value
        self.calls = 0

    def getrandbits(self, n):
        self.calls += 1
        return self.value & ((1 << n) - 1)


def level_from(rows, solid=SOLID):
    """A Level whose solidity map is exactly *rows* ('#' solid).

    The ROM bytes are re-encoded as SOLID/0 so Level.solid's own 0x80
    wall-expansion cannot add cells the ROM's bit-7 test does not have.
    """
    pygame.init()
    lv = Level(1)
    lv.map = [[solid if ch == '#' else 0 for ch in row] for row in rows]
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv


def blank_level():
    return level_from(['.' * C.MAP_COLS for _ in range(C.MAP_ROWS)])


def fill_row(lv, row, c0, c1, byte=SOLID):
    for c in range(c0, c1 + 1):
        lv.map[row % C.MAP_ROWS][c % C.MAP_COLS] = byte


def fill_col(lv, col, r0, r1, byte=SOLID):
    for r in range(r0, r1 + 1):
        lv.map[r % C.MAP_ROWS][col % C.MAP_COLS] = byte


def make_enemy(wx, wy, etype=7, variant=0, dir=1, rng=None):
    """A direct-sprite walker (engine etype 7-15) at a world position.

    Every monster carries an explicit species (ROM +0x11); the legacy
    direct-sprite fixtures are species-5 walkers.
    """
    e = Enemy(etype, wx // C.TILE, wy // C.TILE, variant, rng=rng, species=5)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir
    return e


def replay(ep, rows, rng, label, walls=None):
    """Step the engine once per advancing ROM frame and compare every frame.

    The engine is put in the state the ROM record has one frame BEFORE the
    take-off and has to produce the jump itself (trigger + flight + landing).
    Returns (enemy, mismatch_count).
    """
    lv = level_from(rows)
    e = make_enemy(ep['x'], ep['y'], dir=ep['dir'], rng=rng)
    bad = 0
    for i, (x, y, vy, air) in enumerate(ep['seq']):
        e.update(lv)
        if walls is not None:
            walls.append(e._wall_hit)
        got = (e.wx, round(e.wy, 4), round(e._vy_acc / 256.0, 4), e.airborne)
        if (abs(got[0] - x) > 1e-9 or abs(got[1] - y) > 1e-9
                or abs(got[2] - vy) > 1e-9 or got[3] != air):
            bad += 1
            if bad <= 3:
                fail('%s f%d: engine %s != ROM %s'
                     % (label, ep['f0'] + i, got, (x, y, vy, air)))
        if i == 0:
            if not e.airborne or e._jump_row != ep['b']:
                fail('%s: trigger must be b=%d, got air=%s row=%d'
                     % (label, ep['b'], e.airborne, e._jump_row))
    return e, bad


# ---------------------------------------------------------------------------
# 1. the three replayed ROM episodes
# ---------------------------------------------------------------------------
def test_rom_episode_hop():
    e, bad = replay(EP_HOP, MAP_A, FixedRng(3), 'hop')
    if bad:
        return
    seq = EP_HOP['seq']
    # apex: the ROM's vy is exactly 0 on f691 and the frame does not move
    if seq[2][2] != 0.0 or seq[2][1] != seq[1][1]:
        fail('ROM hop apex is not the expected vy=0 frame')
    # landed: airborne clear, landed flag set, the impact vy stays in the
    # record (ROM ix+0x14/0x15 = 0x01E0 on f701 -- only the movement is zeroed)
    if e.airborne or not e._landed or e._vy_acc != 0x01E0:
        fail('hop must end landed with vy=0x01E0 kept (air=%s landed=%s vy=%d)'
             % (e.airborne, e._landed, e._vy_acc))
    # the landing frame moved exactly 1 px: the l1f6dh snap clamp, not 1.875
    if abs((seq[-1][1] - seq[-2][1]) - 1.0) > 1e-9:
        fail('ROM hop landing is not the 1 px snap')
    ok('hop b=5 f689-f701 replayed frame-exact (vy0=-496, vy=0 apex, '
       '1 px snap landing)')


def test_rom_episode_wall_jump():
    walls = []
    e, bad = replay(EP_WALL, MAP_B, FixedRng(3), 'wall', walls=walls)
    if bad:
        return
    seq = EP_WALL['seq']
    # X is frozen exactly on the frames the engine's airborne wall probe hits
    # (ROM ix+0x17 bit6), i.e. the horizontal collision rows agree too
    frozen = [i for i in range(1, len(seq)) if seq[i][0] == seq[i - 1][0]]
    hit = [i for i, w in enumerate(walls) if w]
    if frozen != hit:
        fail('wall-blocked frames %s != engine wall hits %s' % (frozen, hit))
    if len(hit) != 8:
        fail('expected 8 wall-blocked frames in the ROM episode, got %d'
             % len(hit))
    # the apex is the body-row probe frame: vy forced to 0, no movement
    if seq[18][2] != 0.0 or seq[18][1] != seq[17][1]:
        fail('ROM wall-jump apex is not the expected vy=0 frame')
    # landing: 1 px snap, airborne cleared
    if abs((seq[-1][1] - seq[-2][1]) - 1.0) > 1e-9 or seq[-1][3]:
        fail('ROM wall-jump landing is not the 1 px snap')
    ok('wall jump b=1 f1042-f1074 replayed frame-exact (vy0=-1056, X frozen on '
       'wall-hit frames, vy=0 apex, 1 px snap landing)')


def test_rom_episode_bounce():
    """Repeated episodes in a wall well: f1057 lands WITHOUT bit4 (the landing
    Y integer differs from the take-off Y), f1095 lands WITH it."""
    e, bad = replay(EP_BOUNCE, MAP_B, FixedRng(3), 'bounce')
    if bad:
        return
    # f1076: wall hit but int(Y)=166 != int(take-off Y)=167 -> no bit4
    # (ROM ix+0x17 = 0x46: bit6 set, bit4 clear)
    if not e._landed or e._bounce or not e._wall_hit:
        fail('f1076 must land with a wall hit but no bit4 (landed=%s bounce=%s '
             'wall=%s)' % (e._landed, e._bounce, e._wall_hit))
    # the next frame is an ordinary trigger from the walk probe: same b=3
    e.update(level_from(MAP_B))
    first = EP_BOUNCE2['seq'][0]
    got = (e.wx, round(e.wy, 4), round(e._vy_acc / 256.0, 4), e.airborne)
    if got != first or e._jump_row != 3:
        fail('repeat jump: engine %s != ROM %s (b=%d)'
             % (got, first, e._jump_row))
        return
    ok('repeat episode f1077 re-triggered with the same b=3, arc continues')
    lv = level_from(MAP_B)
    bad = 0
    for i, (x, y, vy, air) in enumerate(EP_BOUNCE2['seq'][1:], start=1):
        e.update(lv)
        got = (e.wx, round(e.wy, 4), round(e._vy_acc / 256.0, 4), e.airborne)
        if (abs(got[0] - x) > 1e-9 or abs(got[1] - y) > 1e-9
                or abs(got[2] - vy) > 1e-9 or got[3] != air):
            bad += 1
            if bad <= 3:
                fail('bounce repeat f%d: engine %s != ROM %s'
                     % (EP_BOUNCE2['f0'] + i, got, (x, y, vy, air)))
    if bad:
        return
    ok('episode f1077-f1095 replayed frame-exact (same b=3, identical arc)')
    # f1095: the landing Y integer EQUALS the take-off Y -> bit4 -> the very
    # next frame re-jumps with the same counter and does not move (ROM f1096)
    if not (e._landed and e._bounce and e._wall_hit):
        fail('f1095 must land on the take-off Y with a wall hit -> bit4 '
             '(landed=%s bounce=%s wall=%s)'
             % (e._landed, e._bounce, e._wall_hit))
        return
    x0, y0 = e.wx, e.wy
    e.update(lv)
    if not e.airborne or e._jump_row != 3 or (e.wx, e.wy) != (x0, y0):
        fail('bit4 re-jump: air=%s b=%d pos=(%s,%s) expected (44, 167.125)'
             % (e.airborne, e._jump_row, e.wx, e.wy))
    else:
        ok('bit4 bounce: f1095 lands on the take-off Y -> f1096 re-jumps with '
           'the same b=3, no movement (ROM f17 0x46 -> 0x16 -> 0x84)')


# ---------------------------------------------------------------------------
# 2. trigger classes and directions (every counter b, both directions)
# ---------------------------------------------------------------------------
def test_trigger_ledge_hop():
    """Both b=5 classes: no ground under the body, and nothing solid ahead."""
    # (a) the lookahead class: body still supported, leading edge over the void
    lv = blank_level()
    fill_row(lv, FLOOR_ROW, 0, 5)
    e = make_enemy(2 * C.TILE, 135, dir=1, rng=FixedRng(3))
    while not e.airborne and e.timer < 60:
        e.update(lv)
    if not e.airborne or e._jump_row != 5 or e._vy_acc != -496:
        fail('lookahead ledge hop: air=%s b=%s vy=%s'
             % (e.airborne, e._jump_row, e._vy_acc))
    else:
        ok('ledge hop (nothing ahead) -> b=5, vy0=-496 at x=%d' % e.wx)
    # (b) the no-ground class: the floor ends under the body itself
    lv = blank_level()
    fill_row(lv, FLOOR_ROW, 0, 3)
    e = make_enemy(2 * C.TILE, 135, dir=1, rng=FixedRng(3))
    e.wx = 4 * C.TILE - 2                     # body already over the edge
    e.update(lv)
    if not e.airborne or e._jump_row != 5:
        fail('no-ground ledge hop: air=%s b=%s' % (e.airborne, e._jump_row))
    else:
        ok('ledge hop (no ground under the body) -> b=5')


def test_trigger_wall_rows():
    """l20d3h + l2123h: the first open row above the wall picks b and vy."""
    # wy=135 -> down rows 18/19/20, up rows 18/17/16/15 (Y+16,+8,+0,-8)
    cases = [
        (19, 4, -704),        # step below the body row -> first probe open
        (18, 3, -832),
        (17, 2, -960),
        (16, 1, -1056),
    ]
    for d in (1, -1):
        for top, b, vy0 in cases:
            lv = blank_level()
            fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
            wx = 8 * C.TILE
            wall_col = (wx + (18 if d > 0 else -2)) // C.TILE
            fill_col(lv, wall_col, top, FLOOR_ROW - 1)
            e = make_enemy(wx, 135, dir=d, rng=FixedRng(3))
            jumped = None
            for _ in range(80):
                e.update(lv)
                if e.airborne:
                    jumped = (e._jump_row, e._vy_acc)
                    break
            if jumped != (b, vy0):
                fail('wall rows %d..%d dir=%+d: expected b=%d vy=%d, got %s'
                     % (top, FLOOR_ROW - 1, d, b, vy0, jumped))
    if not any('wall rows' in f for f in fails):
        ok('wall jump rows -> b=4,3,2,1 with vy0 = -704,-832,-960,-1056, '
           'both directions')


def test_trigger_full_wall_turns():
    """All four upward rows solid -> l206ah turn, never airborne."""
    for d in (1, -1):
        lv = blank_level()
        fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
        wx = 8 * C.TILE
        wall_col = (wx + (18 if d > 0 else -2)) // C.TILE
        fill_col(lv, wall_col, 15, FLOOR_ROW - 1)
        e = make_enemy(wx, 135, dir=d, rng=FixedRng(3))
        turned = False
        for _ in range(80):
            e.update(lv)
            if e.airborne:
                fail('full wall dir=%+d must turn, not jump' % d)
                break
            if e.dir == -d:
                turned = True
                break
        if not turned:
            fail('full wall dir=%+d: enemy never turned' % d)
    # the turn frame still steps: the ROM sets the movement pointer at l209a
    # before the wall probe (l2123h -> l206ah), so x advances 1 px that frame
    lv = blank_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    e = make_enemy(8 * C.TILE, 135, dir=1, rng=FixedRng(3))
    fill_col(lv, int(e.wx + 18) // C.TILE, 15, FLOOR_ROW - 1)
    x0 = e.wx
    for _ in range(80):
        e.update(lv)
        if e.dir == -1:
            break
    if e.wx != x0 + 1:
        fail('full-wall turn frame must still step 1 px, x %s -> %s'
             % (x0, e.wx))
    else:
        ok('full wall -> turn (no jump), and the turn frame steps 1 px')


# ---------------------------------------------------------------------------
# 3. the landing decision (ROM l2060h) and its RNG
# ---------------------------------------------------------------------------
def _landed_enemy(rng, dir=1):
    """An enemy one frame after landing: _landed set, mid-jump state gone."""
    e = make_enemy(8 * C.TILE, 135, dir=dir, rng=rng)
    e._landed = True
    return e


def test_landing_turn_controlled():
    lv = blank_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    # (R & 3) == 0 -> turn: direction flips, no movement that frame (ROM f702)
    e = _landed_enemy(FixedRng(0))
    x0 = e.wx
    e.update(lv)
    if e.dir != -1 or e.wx != x0:
        fail('landing turn: dir=%+d x=%s (expected -1, %s)'
             % (e.dir, e.wx, x0))
    else:
        ok('landing turn on (R&3)==0: flips direction, no move that frame')
    # (R & 3) != 0 -> no turn, the frame falls through to the walk (ROM l208bh)
    for v in (1, 2, 3):
        e = _landed_enemy(FixedRng(v))
        x0 = e.wx
        e.update(lv)
        if e.dir != 1 or e.wx != x0 + 1:
            fail('no-turn (R&3)==%d: dir=%+d x=%s (expected +1, %s)'
                 % (v, e.dir, e.wx, x0 + 1))
    ok('no turn for (R&3) in 1..3: keeps direction and walks on')
    # the decision is 1 in 4 -- seeded distribution over 1000 landings
    rng = random.Random(20240531)
    turns = sum(1 for _ in range(1000) if _landed_enemy(rng)._landing_turn())
    if not 200 <= turns <= 300:
        fail('landing turn rate %d/1000 is not ~1/4' % turns)
    else:
        ok('seeded landing-turn distribution %d/1000 = %.1f%% (ROM 1 in 4)'
           % (turns, turns / 10.0))


def test_landing_turn_real_episode():
    """The ROM turned on f702, one frame after the f701 landing: same here."""
    lv = level_from(MAP_A)
    e = make_enemy(EP_HOP['x'], EP_HOP['y'], dir=EP_HOP['dir'], rng=FixedRng(0))
    for _ in range(len(EP_HOP['seq']) - 1):
        e.update(lv)                       # f689 .. f700
    e.update(lv)                           # f701: landing
    if e.airborne or not e._landed or e.dir != 1:
        fail('hop must land on f701 without turning yet '
             '(air=%s landed=%s dir=%+d)' % (e.airborne, e._landed, e.dir))
        return
    x0, y0 = e.wx, e.wy
    e.update(lv)                           # f702: the ROM turns here
    if e.dir != -1 or (e.wx, e.wy) != (x0, y0):
        fail('f702 turn: dir=%+d pos=(%s,%s) expected -1 (%s,%s)'
             % (e.dir, e.wx, e.wy, x0, y0))
    else:
        ok('real episode: landing f701, turn f702 (1-in-4 draw = 0), '
           'no movement on the turn frame')
    # and with a non-turning draw the enemy walks on instead
    e2 = make_enemy(EP_HOP['x'], EP_HOP['y'], dir=EP_HOP['dir'],
                    rng=FixedRng(1))
    for _ in range(len(EP_HOP['seq']) - 1):
        e2.update(lv)
    e2.update(lv)                          # landing
    e2.update(lv)                          # f702: no turn
    if e2.dir != 1 or e2.wx == x0:
        fail('non-turning landing must keep walking (dir=%+d x=%s)'
             % (e2.dir, e2.wx))
    else:
        ok('real episode: same landing with a non-turning draw keeps walking')


# ---------------------------------------------------------------------------
# 4. apex / ceiling and the vertical wrap
# ---------------------------------------------------------------------------
def test_apex_and_wrap():
    """The apex frame really is vy=0 + no movement (body-row probe at Y+9)."""
    # Open sky, no probe hit: the vy=0 frame is pure 8.8 sampling.  b=2
    # starts at -960 = -20*0x30, so the accumulator lands on exactly 0 and the
    # object does not move that frame; b=3 (-832 = -17.33*0x30) steps from -16
    # straight to +32 and never has a 0 frame.
    lv = blank_level()
    e = make_enemy(8 * C.TILE, 100, dir=1, rng=FixedRng(3))
    e._start_jump(2)
    vys, ys = [], []
    for _ in range(45):
        ys.append(e.wy)
        e.update(lv)
        vys.append(e._vy_acc)
        if not e.airborne:
            break
    if 0 not in vys:
        fail('open-air b=2 arc must hit vy=0 exactly: %s' % vys)
    else:
        i = vys.index(0)
        if abs(ys[i + 1] - ys[i]) > 1e-9:
            fail('the vy=0 frame must not move (%s -> %s)' % (ys[i], ys[i + 1]))
        ok('open-air b=2: vy hits exactly 0 at step %d and that frame does '
           'not move (8.8 sampling, no extra rule)' % (i + 1))
    lv = blank_level()
    e = make_enemy(8 * C.TILE, 100, dir=1, rng=FixedRng(3))
    e._start_jump(3)
    vys = []
    for _ in range(20):
        e.update(lv)
        vys.append(e._vy_acc)
    if 0 in vys or -16 not in vys or 32 not in vys:
        fail('open-air b=3 must skip 0 (-16 -> +32): %s' % vys)
    else:
        ok('open-air b=3 skips vy=0 (-16 -> +32): the apex "bump" is only the '
           'fixed-point sampling phase')
    # ceiling directly above: the body row Y+9 is solid -> vy zeroed
    lv = blank_level()
    fill_row(lv, 11, 0, C.MAP_COLS - 1)    # y 88..95
    e = make_enemy(8 * C.TILE, 100, dir=1, rng=FixedRng(3))
    e._start_jump(1)
    bumped = None
    for i in range(40):
        y_before = e.wy
        e.update(lv)
        if e._vy_acc == 0:
            bumped = (i, y_before, e.wy)
            break
    if bumped is None:
        fail('ceiling: body-row probe never zeroed vy')
    elif bumped[1] != bumped[2]:
        fail('ceiling: the vy=0 frame must not move (moved %s -> %s)'
             % (bumped[1], bumped[2]))
    else:
        ok('ceiling: body row Y+9 solid -> vy=0 and no movement that frame')
    # y wraps mod 224
    lv = blank_level()
    e = make_enemy(8 * C.TILE, 4, dir=1, rng=FixedRng(3))
    e._start_jump(1)
    for _ in range(6):
        e.update(lv)
        if not (0 <= e.wy < C.VSCROLL_WRAP):
            fail('y left the 224 torus: %s' % e.wy)
            break
    else:
        ok('y wraps mod 224 during flight (y=%s)' % round(e.wy, 2))


# ---------------------------------------------------------------------------
# 5. mid-jump shooting / lethal contact
# ---------------------------------------------------------------------------
def test_mid_jump_shot_and_lethal():
    lv = blank_level()
    fill_row(lv, FLOOR_ROW, 0, C.MAP_COLS - 1)
    e = make_enemy(8 * C.TILE, 135, dir=1, rng=FixedRng(3))
    e._start_jump(5)
    e.update(lv)
    e.update(lv)
    if not (e.airborne and e.state == Enemy.ALIVE and e.is_lethal()):
        fail('a jumping enemy must stay ALIVE and lethal')
    if not e.on_shot(1) or e.state != Enemy.DYING:
        fail('a jumping enemy must accept a shot')
    if e.airborne or e._vy_acc or e._landed or e._bounce or e._wall_hit:
        fail('shot must clear the whole jump state')
    for _ in range(C.ENEMY_SHRINK_FRAMES + 1):
        e.update(lv)
    if e.state != Enemy.SHRUNK or not e.can_collect() or e.on_shot(1):
        fail('shot enemy must end SHRUNK/collectible/immune')
    else:
        ok('mid-jump shot -> DYING -> SHRUNK, lethal contact kept')


# ---------------------------------------------------------------------------
# 6. non-jumping types and the shrunk regression
# ---------------------------------------------------------------------------
def test_invalid_types_do_not_spawn():
    """Types 7-15 are invalid shipped data, not direct-sprite enemies.

    The ROM's ENTITY_TYPE_TABLE (0x0CEE) has 7 entries; types >= 7 read past
    its end into code.  EnemyManager must not invent a direct enemy for them,
    and the old etype-15 "vertical mover" placeholder is gone: a direct-sprite
    fixture built with etype 15 is an explicit species-5 walker.
    """
    lv = Level(1)                      # round 1: four type-4 dice blocks
    mgr = EnemyManager(lv)
    if mgr.enemies:
        fail('EnemyManager must not direct-spawn from dice-block entities '
             '(got %d)' % len(mgr.enemies))
    else:
        ok('EnemyManager direct-spawns nothing from the level entity list')
    # a hand-built invalid type has no special vertical behaviour
    lv2 = blank_level()
    fill_row(lv2, FLOOR_ROW, 0, C.MAP_COLS - 1)
    e = make_enemy(4 * C.TILE, 135, etype=15, dir=1, rng=FixedRng(3))
    if e.species != 5:
        fail('the etype-15 fixture should be an explicit species-5 walker, '
             'got %d' % e.species)
    x0 = e.wx
    for _ in range(40):
        e.update(lv2)
    if e.wx != x0 + 40:
        fail('etype 15 should walk like species 5 (x %s -> %s)'
             % (x0, e.wx))
    else:
        ok('etype 15 has no vertical-mover behaviour (species-5 walker)')
    # a plain walker on flat ground with the ROM's landing phase just walks
    e = make_enemy(2 * C.TILE, 135, dir=1, rng=FixedRng(3))
    x0 = e.wx
    for _ in range(40):
        e.update(lv2)
    if e.airborne or e.wx != x0 + 40:
        fail('flat-ground walk broken (air=%s x %s -> %s)'
             % (e.airborne, x0, e.wx))
    else:
        ok('flat ground: 1 px/frame walk, no jump')


def test_shrunk_regression():
    import subprocess
    env = dict(os.environ, SDL_VIDEODRIVER='dummy', SDL_AUDIODRIVER='dummy')
    r = subprocess.run(
        [sys.executable, os.path.join(BASE, 'tools', 'test_enemy_physics.py'),
         '--no-suites'],
        capture_output=True, text=True, env=env, cwd=BASE, timeout=300)
    if r.returncode != 0:
        fail('shrunk physics regression: exit %d\n%s' % (r.returncode,
                                                         r.stdout[-400:]))
    else:
        ok('shrunk-enemy physics regression (test_enemy_physics) passes')


# ---------------------------------------------------------------------------
# 7. real round-1 manager + play scene trajectories
# ---------------------------------------------------------------------------
def test_round1_manager_trajectories():
    """The real round-1 DiceManager monsters: every frame obeys the flight rules.

    The level entity list only holds dice blocks, so the monsters are the
    DiceManager's hatched species-5 walkers (the existing exact path).
    """
    from game import atlas
    from game.dice import DiceManager
    rng = random.Random(4242)
    lv = Level(1)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    mgr = EnemyManager(lv, rng=rng)
    dm = DiceManager(lv, surf, pal[0], mgr)
    # hatch the round-1 monsters directly (the scheduler normally does this)
    for die in dm.dice:
        m = DiceMonster(die, dm, variant=dm.spawns)
        dm.spawns += 1
        mgr.enemies.append(m)
        m.active = True
        m.state = Enemy.ALIVE
    frames = 900
    jumps = landings = 0
    bad = 0
    prev = {}
    for _ in range(frames):
        mgr.update(lv)
        for e in mgr.enemies:
            p = prev.get(id(e))
            if p is not None:
                air, pair = e.airborne, p[0]
                if air and not pair:
                    jumps += 1
                    if e._jump_row not in (1, 2, 3, 4, 5):
                        bad += 1
                    if e._vy_acc != C.ENEMY_JUMP_VY_TABLE_8_8[e._jump_row - 1]:
                        bad += 1
                if pair and not air:
                    landings += 1
                if pair and air:
                    dv = e._vy_acc - p[1]
                    if dv not in (C.ENEMY_JUMP_GRAVITY_8_8, -p[1], 0):
                        bad += 1
            if not (0 <= e.wy < C.VSCROLL_WRAP and 0 <= e.wx < C.MAP_W_PX):
                bad += 1
            if e.state != Enemy.ALIVE:
                bad += 1
            prev[id(e)] = (e.airborne, e._vy_acc, e.wx, e.wy)
    if bad:
        fail('round-1 manager: %d trajectory violations' % bad)
    if not jumps or not landings:
        fail('round-1 manager: no jump/landing in %d frames (j=%d l=%d)'
             % (frames, jumps, landings))
    else:
        ok('round-1 EnemyManager: %d jumps / %d landings in %d frames, all '
           'vy steps +0x30, positions in range' % (jumps, landings, frames))


def test_play_scene_trajectories():
    """Drive the real play scene; the enemies must jump and stay in bounds."""
    import main as game
    from game.audio import Audio
    from input import Input
    from scenes.play import PlayScene
    pygame.init()
    app = game.App(dict(scale=1, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    app.state.round = 1
    app.set_scene('intro')
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    inp = Input(scripted=[(0, 4, 'start')])
    for _ in range(200):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == 'play':
            break
    ps = app.scenes['play']
    if not isinstance(ps, PlayScene):
        fail('play scene not reached')
        return
    ps.player.invuln = 10 ** 6                 # keep the round alive
    bad = 0
    jumps = 0
    prev = {}
    for _ in range(600):
        ps.update(inp)
        for e in ps.enemies.enemies:
            p = prev.get(id(e))
            if p is not None and e.airborne and not p:
                jumps += 1
            if not (0 <= e.wy < C.VSCROLL_WRAP and 0 <= e.wx < C.MAP_W_PX):
                bad += 1
            prev[id(e)] = e.airborne
    if bad:
        fail('play scene: %d enemies left the playfield' % bad)
    elif not jumps:
        fail('play scene: no enemy jumped in 600 frames')
    else:
        ok('play scene: %d enemy jumps in 600 frames, positions in range'
           % jumps)


# ---------------------------------------------------------------------------
def main():
    print('--- normal-enemy jump (ROM state 5, l2020h/l2094h/l1ef4h) ---')
    test_rom_episode_hop()
    test_rom_episode_wall_jump()
    test_rom_episode_bounce()
    test_trigger_ledge_hop()
    test_trigger_wall_rows()
    test_trigger_full_wall_turns()
    test_landing_turn_controlled()
    test_landing_turn_real_episode()
    test_apex_and_wrap()
    test_mid_jump_shot_and_lethal()
    test_invalid_types_do_not_spawn()
    test_shrunk_regression()
    test_round1_manager_trajectories()
    test_play_scene_trajectories()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL ENEMY MOVEMENT/JUMP CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
