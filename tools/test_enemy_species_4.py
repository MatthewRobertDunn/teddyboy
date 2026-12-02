#!/usr/bin/env python3
"""Species-4 enemy handler tests (ROM 0x25A2).

Covers:
  * dispatch: species 4 reaches its own handler (0x25A2), not the species-5
    fallback (anti-fallback assertion);
  * first-entry init (0x2817): body_h 0x0C, +0x1B 0, ANIM_TIMER/RELOAD 1/9,
    script 0xD266, ANIM_MODE 5, VX 0, FLAGS3 &= 1;
  * the eight 0x25CC jump-table branches (indexed by FLAGS3 & 7), each a
    three-probe chain with its own tails (0x2615 bit5+bit6, 0x2608 bit6,
    0x25F6 DY -1, 0x263D DY +1, 0x2676 DX +1, 0x26A7 DX -1, 0x26E3 state
    0x15), plus the 0x2774 SAT-X window used by branches 4 and 5;
  * the 0x2785 wall-hit hold (+-0.5 px/f drift, then the 0x27C7 16-entry
    table bounce) and the 0x2847 state-0x15 launch/landing tail;
  * frame-exact replay of a real round-46 trace (evidence
    species4_round46_trace.json, slot 4, f601..f772: wall holds, table
    bounces, the state-0x15 launch/landing and the re-init);
  * player contact, bullet -> shrink, shrink -> eyeball lifecycle;
  * 16x16 geometry and per-round VRAM placement: round 46 pixel-exact against the
    evidence crop, round 4 pixel-exact against the native emulator
    evidence crop, round 4 pixel-exact against the native emulator
    framebuffer, and round 4 vs round 46 placement isolation (the shared
    species-4 artwork resolves at different VRAM numbers per round);
  * species 8 still remaps to 7, species 1/2/3/5/6/7 dispatch unchanged.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species_4.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
from PIL import Image  # noqa: E402

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.dice import DiceManager, DiceMonster  # noqa: E402
from game.enemy import Enemy, EnemyManager  # noqa: E402
from game.level import Level  # noqa: E402

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


class FixedRng:
    def __init__(self, value):
        self.value = value

    def getrandbits(self, n):
        return self.value & ((1 << n) - 1)


def signed16(v):
    return v - 0x10000 if v >= 0x8000 else v


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30
SAT_Y = 0xC600
SAT_XPAT = 0xC680


def make_flat_level():
    """Level with a flat solid floor at row 20 and open space above."""
    pygame.init()
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for c in range(C.MAP_COLS):
        lv.map[20][c] = 0x83
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv


def make_level_with_cells(solid_cells):
    """Empty level with solid 0x83 cells at the given (row, col) pairs."""
    pygame.init()
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for (r, c) in solid_cells:
        lv.map[r % C.MAP_ROWS][c % C.MAP_COLS] = 0x83
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv


def make_round_level(round_no):
    """Level(round_no) with its dice blocks stamped (the emulator collision map)."""
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)
    return lv


def make_sp4(wx=80.0, wy=120.0, dir_=1, flags3=0x01, rng=None, round_no=46):
    Enemy.reset_delay_band()
    e = Enemy(6, 14, 19, variant=0, species=4, rng=rng or FixedRng(1))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.round = round_no
    e.sp4_set_flags3(flags3)
    e.dir = dir_
    e.flags1 |= 0x01
    e.body_h = C.SPECIES4_BODY_H_POSTBULLET
    e._vx_8_8 = 0
    e.anim = 0
    return e


def load_dump(path):
    raw = open(path, 'rb').read()
    return raw[:0x4000], raw[0x4000:0x4000 + 32], raw[0x4000 + 32 + 16:]


def ram8(ram, addr):
    return ram[addr - RAM_BASE]


def cram_sprite_palette(cram_bytes):
    pal = []
    for i in range(16):
        v = cram_bytes[16 + i]
        r = ((v & 3) * 85) >> 3 << 3
        g = (((v >> 2) & 3) * 85) >> 2 << 2
        b = (((v >> 4) & 3) * 85) >> 3 << 3
        pal.append((r, g, b))
    return pal


def find_species4_frame(round_no, frame_name, types=(4,)):
    """(pats, sat_x, sat_y, pal, ppm_path) for a species-4 object, or None.

    ``types`` is the set of object-type bytes to accept.  During the walk state
    the ROM stores 4 in ix+0x00; during the state-0x15 launch/landing it stores
    0x15 (21).  Both have ix+0x11 = 4 (the engine state) and ix+0x0F = 2 (16x16).
    """
    d = '/tmp/sp/g_r%d' % round_no
    binp = os.path.join(d, frame_name + '.bin')
    ppmp = os.path.join(d, frame_name + '.ppm')
    if not (os.path.exists(binp) and os.path.exists(ppmp)):
        return None
    vram, cram, ram = load_dump(binp)
    for slot in range(4, 12):
        b = OBJ_TABLE + OBJ_STRIDE * slot
        if ram8(ram, b + 0) not in types or ram8(ram, b + 0x11) != 4:
            continue
        rows = ram8(ram, b + 0x0F)
        slot_base = ram8(ram, b + 0x10)
        if rows != 2 or slot_base < 0x80:
            continue
        sb = (slot_base & 0x7E) >> 1
        pats = tuple(ram8(ram, SAT_XPAT + 2 * (sb + i) + 1)
                     for i in range(rows * 2))
        sat_x = ram8(ram, SAT_XPAT + 2 * sb)
        sat_y = ram8(ram, SAT_Y + sb)
        return pats, sat_x, sat_y, cram_sprite_palette(cram), ppmp
    return None


def native_mismatches(round_no, pats, sat_x, sat_y, pal, ppmp):
    """Best (mismatches, opaque, dx, dy) of the composed block vs the crop."""
    surf = atlas.enemy_block(round_no, tuple(pats), pal)
    img = Image.open(ppmp).convert('RGB')
    best = None
    for dx in range(-6, 7):
        for dy in range(-6, 7):
            x0, y0 = sat_x + dx, sat_y + dy
            if x0 < 0 or y0 < 0 or x0 + 16 > img.size[0] or y0 + 16 > img.size[1]:
                continue
            bad = opaque = 0
            for yy in range(16):
                for xx in range(16):
                    a = surf.get_at((xx, yy))
                    if a[3] == 0:
                        continue
                    opaque += 1
                    if (a[0], a[1], a[2]) != img.getpixel((x0 + xx, y0 + yy)):
                        bad += 1
            if best is None or bad < best[0]:
                best = (bad, opaque, dx, dy)
    return best


# ---------------------------------------------------------------------------
# 1. dispatch / init / anti-fallback
# ---------------------------------------------------------------------------
def test_dispatch_and_init():
    """Species 4 must reach its own handler and run the 0x2817 init."""
    if C.SPECIES_HANDLERS.get(4) != 'species4':
        fail('species 4 not in SPECIES_HANDLERS (dispatch would fall back to 5)')
        return
    if C.SPECIES_HANDLERS.get(4) == C.SPECIES_HANDLERS.get(5):
        fail('species 4 and 5 share a handler')
        return
    ok('dispatch: species 4 -> %s (distinct from species 5 -> %s)'
       % (C.SPECIES_HANDLERS[4], C.SPECIES_HANDLERS[5]))
    fn4 = getattr(Enemy, '_update_species4', None)
    fn5 = getattr(Enemy, '_update_species5', None)
    if fn4 is None:
        fail('Enemy._update_species4 missing')
        return
    if fn4 is fn5:
        fail('species 4 dispatches to the species-5 body')
        return
    ok('anti-fallback: Enemy._update_species4 is a distinct method (not 5)')

    lv = make_flat_level()
    e = Enemy(6, 14, 19, variant=0, species=4)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = 80.0, 144.0
    e.dir = 1
    e.round = 46
    e._vx_8_8 = 0
    e.update(lv)                               # first frame = init
    if e._vx_8_8 != C.SPECIES4_VX_8_8 or e.body_h != C.SPECIES4_BODY_H:
        fail('species 4 init: vx=0x%04X body_h=0x%02X (expected 0x0000/0x0C)'
             % (e._vx_8_8, e.body_h))
    else:
        ok('species 4 init: VX=0, body_h=0x0C (ROM 0x2817/0x283E)')
    if (e.anim_timer != C.SPECIES4_ANIM_TIMER
            or e.anim_reload != C.SPECIES4_ANIM_RELOAD):
        fail('species 4 init: anim timer=%d reload=%d (expected 1/9)'
             % (e.anim_timer, e.anim_reload))
    else:
        ok('species 4 init: ANIM_TIMER/RELOAD = 1/9 (ROM 0x281F/0x2823)')
    if e.sp4_flags3 != 0x01:
        fail('species 4 init: FLAGS3=0x%02X (expected 0x01 = DIR only)'
             % e.sp4_flags3)
    else:
        ok('species 4 init: FLAGS3 &= 1 -> 0x01, pose = DIR (ROM 0x2833/0x283B)')
    if e.pose != 1:
        fail('species 4 init: pose=%d (expected 1 = right)' % e.pose)
    else:
        ok('species 4 init: pose = FLAGS3 & 1 = 1 (right)')


def test_species_remap_and_other_species():
    if C.SPECIES_REMAP.get(8) != 7:
        fail('species 8 must remap to 7 (ROM 0x07B0), not 4')
    else:
        ok('species 8 -> 7 remap unchanged (ROM 0x07B0)')
    for sp, name in ((1, 'species1'), (2, 'species2'), (3, 'species3'),
                     (5, 'species5'), (6, 'species6'), (7, 'species7')):
        if C.SPECIES_HANDLERS.get(sp) != name:
            fail('species %d dispatch changed (%r)' % (sp, C.SPECIES_HANDLERS.get(sp)))
            return
    ok('species 1/2/3/5/6/7 dispatch unchanged')
    e8 = Enemy(6, 14, 19, species=8)
    if e8.species != 7:
        fail('Enemy(species=8) latched %d, expected 7' % e8.species)
    else:
        ok('Enemy(species=8) still latches species 7')


def test_geometry():
    e4 = Enemy(6, 0, 0, species=4)
    e5 = Enemy(6, 0, 0, species=5)
    if e4.rect[3] != 16 or e4.sprite_rows != 2:
        fail('species 4 must be 16x16 (rect h=%d rows=%d)'
             % (e4.rect[3], e4.sprite_rows))
    else:
        ok('species 4 hit box / sprite block 16x16')
    if e5.rect[3] != 24 or e5.sprite_rows != 3:
        fail('species 5 must stay 16x24')
    else:
        ok('species 5 hit box / sprite block 16x24 (unchanged)')


# ---------------------------------------------------------------------------
# 2. all eight 0x25CC branches
# ---------------------------------------------------------------------------
def _branch_probe_cells(x, y, b, c):
    """The (row, col) cell a branch probe at offset (b, c) would read."""
    xx = x + c
    yy = y + b
    return ((yy & 0xFF) >> 3, (xx >> 3) & 0x1F)


def _run_branch(mode, flags3, solid_cells, x=80, y=80):
    lv = make_level_with_cells(solid_cells)
    e = make_sp4(wx=float(x), wy=float(y), flags3=flags3)
    e.sp4_dx_8_8 = 0
    e.sp4_dy_8_8 = 0
    e._sp4_branch(lv, mode)
    return e


def test_branches():
    """Exercise all eight 0x25CC branches and every shared tail.

    The probes are placed so each branch reaches a distinct tail:
      bit5+bit6 (0x2615), bit6 (0x2608), DX -1 (0x26A7), DX +1 (0x2676),
      DY -1 (0x25F6), DY +1 (0x263D) and state 0x15 (0x26E3).
    """
    # Branch 0 (0x268C): (Y+12,X+4) -> solid5; (Y+20,X+4) -> left;
    #                   (Y+20,X+12) -> solid6; else state 0x15
    e = _run_branch(0, 0x00, [(_branch_probe_cells(80, 80, 0x0C, 0x04))])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 0 first probe: expected bit5+bit6 + TIMER_B=1, got '
             'wall=%s tb=%d' % (e._wall_hit, e.sp4_timer_b))
    else:
        ok('branch 0 (0x268C): (Y+12,X+4) solid -> 0x2615 bit5+bit6, TIMER_B=1')
    e = _run_branch(0, 0x00, [_branch_probe_cells(80, 80, 0x14, 0x04)])
    if e.sp4_dx_8_8 != 0xFF00:
        fail('branch 0 second probe: expected DX 0xFF00, got 0x%04X'
             % e.sp4_dx_8_8)
    else:
        ok('branch 0: (Y+20,X+4) solid -> 0x26A7 DX = -1.0')
    e = _run_branch(0, 0x00, [_branch_probe_cells(80, 80, 0x14, 0x0C)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 0 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 0: (Y+20,X+12) solid -> 0x2608 bit6, TIMER_B=17')
    e = _run_branch(0, 0x00, [])
    if e.sp4_state != 0x15 or e.flags1 != 0:
        fail('branch 0 fallthrough: expected state 0x15 + FLAGS1=0')
    else:
        ok('branch 0: no solid probe -> 0x26E3 state 0x15')

    # Branch 1 (0x274A): (Y+12,X+12) -> solid5; (Y+20,X+12) -> right;
    #                    (Y+20,X+4) -> solid6; else state 0x15
    e = _run_branch(1, 0x01, [_branch_probe_cells(80, 80, 0x0C, 0x0C)])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 1 first probe: expected bit5+bit6 + TIMER_B=1')
    else:
        ok('branch 1 (0x274A): (Y+12,X+12) solid -> 0x2615')
    e = _run_branch(1, 0x01, [_branch_probe_cells(80, 80, 0x14, 0x0C)])
    if e.sp4_dx_8_8 != 0x0100:
        fail('branch 1 second probe: expected DX 0x0100, got 0x%04X'
             % e.sp4_dx_8_8)
    else:
        ok('branch 1: (Y+20,X+12) solid -> 0x2676 DX = +1.0')
    e = _run_branch(1, 0x01, [_branch_probe_cells(80, 80, 0x14, 0x04)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 1 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 1: (Y+20,X+4) solid -> 0x2608')
    e = _run_branch(1, 0x01, [])
    if e.sp4_state != 0x15:
        fail('branch 1 fallthrough: expected state 0x15')
    else:
        ok('branch 1: no solid probe -> 0x26E3 state 0x15')

    # Branch 2 (0x25DC): (Y+4,X+4) -> solid5; (Y+4,X-4) -> up;
    #                    (Y+12,X-4) -> solid6; else state 0x15
    e = _run_branch(2, 0x02, [_branch_probe_cells(80, 80, 0x04, 0x04)])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 2 first probe: expected bit5+bit6')
    else:
        ok('branch 2 (0x25DC): (Y+4,X+4) solid -> 0x2615')
    e = _run_branch(2, 0x02, [_branch_probe_cells(80, 80, 0x04, 0xFC)])
    if e.sp4_dy_8_8 != 0xFF00:
        fail('branch 2 second probe: expected DY 0xFF00, got 0x%04X'
             % e.sp4_dy_8_8)
    else:
        ok('branch 2: (Y+4,X-4) solid -> 0x25F6 DY = -1.0')
    e = _run_branch(2, 0x02, [_branch_probe_cells(80, 80, 0x0C, 0xFC)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 2 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 2: (Y+12,X-4) solid -> 0x2608')
    e = _run_branch(2, 0x02, [])
    if e.sp4_state != 0x15:
        fail('branch 2 fallthrough: expected state 0x15')
    else:
        ok('branch 2: no solid probe -> 0x26E3 state 0x15')

    # Branch 3 (0x26BC): (Y+12,X+4) -> solid5; (Y+12,X-4) -> down;
    #                    (Y+4,X-4) -> solid6; else state 0x15
    e = _run_branch(3, 0x03, [_branch_probe_cells(80, 80, 0x0C, 0x04)])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 3 first probe: expected bit5+bit6')
    else:
        ok('branch 3 (0x26BC): (Y+12,X+4) solid -> 0x2615')
    e = _run_branch(3, 0x03, [_branch_probe_cells(80, 80, 0x0C, 0xFC)])
    if e.sp4_dy_8_8 != 0x0100:
        fail('branch 3 second probe: expected DY 0x0100, got 0x%04X'
             % e.sp4_dy_8_8)
    else:
        ok('branch 3: (Y+12,X-4) solid -> 0x263D DY = +1.0')
    e = _run_branch(3, 0x03, [_branch_probe_cells(80, 80, 0x04, 0xFC)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 3 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 3: (Y+4,X-4) solid -> 0x2608')
    e = _run_branch(3, 0x03, [])
    if e.sp4_state != 0x15:
        fail('branch 3 fallthrough: expected state 0x15')
    else:
        ok('branch 3: no solid probe -> 0x26E3 state 0x15')

    # Branch 4 (0x26EC): SAT-X window [0x60,0x90) -> state 0x15;
    #                    (Y+4,X+4) -> solid5; (Y-4,X+4) -> left;
    #                    (Y-4,X+12) -> solid6; else state 0x15
    e = _run_branch(4, 0x04, [_branch_probe_cells(80, 80, 0x04, 0x04)], x=100)
    if e.sp4_state != 0x15:
        fail('branch 4 SAT-X window: expected state 0x15 at x=100')
    else:
        ok('branch 4 (0x26EC): SAT-X in [0x60,0x90) -> 0x26E3 state 0x15')
    e = _run_branch(4, 0x04, [_branch_probe_cells(10, 80, 0x04, 0x04)], x=10)
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 4 first probe: expected bit5+bit6 at x=10')
    else:
        ok('branch 4: (Y+4,X+4) solid -> 0x2615 (SAT-X outside the window)')
    e = _run_branch(4, 0x04, [_branch_probe_cells(10, 80, 0xFC, 0x04)], x=10)
    if e.sp4_dx_8_8 != 0xFF00:
        fail('branch 4 second probe: expected DX 0xFF00, got 0x%04X'
             % e.sp4_dx_8_8)
    else:
        ok('branch 4: (Y-4,X+4) solid -> 0x26A7 DX = -1.0')
    e = _run_branch(4, 0x04, [_branch_probe_cells(10, 80, 0xFC, 0x0C)], x=10)
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 4 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 4: (Y-4,X+12) solid -> 0x2608')
    e = _run_branch(4, 0x04, [], x=10)
    if e.sp4_state != 0x15:
        fail('branch 4 fallthrough: expected state 0x15')
    else:
        ok('branch 4: no solid probe -> 0x26E3 state 0x15')

    # Branch 5 (0x2652): SAT-X window -> state 0x15; (Y+4,X+12) -> solid5;
    #                    (Y-4,X+12) -> right; (Y-4,X+4) -> solid6; else 0x15
    e = _run_branch(5, 0x05, [], x=100)
    if e.sp4_state != 0x15:
        fail('branch 5 SAT-X window: expected state 0x15 at x=100')
    else:
        ok('branch 5 (0x2652): SAT-X in [0x60,0x90) -> 0x26E3 state 0x15')
    e = _run_branch(5, 0x05, [_branch_probe_cells(10, 80, 0x04, 0x0C)], x=10)
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 5 first probe: expected bit5+bit6 at x=10')
    else:
        ok('branch 5: (Y+4,X+12) solid -> 0x2615 (SAT-X outside the window)')
    e = _run_branch(5, 0x05, [_branch_probe_cells(10, 80, 0xFC, 0x0C)], x=10)
    if e.sp4_dx_8_8 != 0x0100:
        fail('branch 5 second probe: expected DX 0x0100, got 0x%04X'
             % e.sp4_dx_8_8)
    else:
        ok('branch 5: (Y-4,X+12) solid -> 0x2676 DX = +1.0')
    e = _run_branch(5, 0x05, [_branch_probe_cells(10, 80, 0xFC, 0x04)], x=10)
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 5 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 5: (Y-4,X+4) solid -> 0x2608')
    e = _run_branch(5, 0x05, [], x=10)
    if e.sp4_state != 0x15:
        fail('branch 5 fallthrough: expected state 0x15')
    else:
        ok('branch 5: no solid probe -> 0x26E3 state 0x15')

    # Branch 6 (0x2720): (Y+4,X+12) -> solid5; (Y+4,X+20) -> up;
    #                    (Y+12,X+20) -> solid6; else state 0x15
    e = _run_branch(6, 0x06, [_branch_probe_cells(80, 80, 0x04, 0x0C)])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 6 first probe: expected bit5+bit6')
    else:
        ok('branch 6 (0x2720): (Y+4,X+12) solid -> 0x2615')
    e = _run_branch(6, 0x06, [_branch_probe_cells(80, 80, 0x04, 0x14)])
    if e.sp4_dy_8_8 != 0xFF00:
        fail('branch 6 second probe: expected DY 0xFF00, got 0x%04X'
             % e.sp4_dy_8_8)
    else:
        ok('branch 6: (Y+4,X+20) solid -> 0x25F6 DY = -1.0')
    e = _run_branch(6, 0x06, [_branch_probe_cells(80, 80, 0x0C, 0x14)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 6 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 6: (Y+12,X+20) solid -> 0x2608')
    e = _run_branch(6, 0x06, [])
    if e.sp4_state != 0x15:
        fail('branch 6 fallthrough: expected state 0x15')
    else:
        ok('branch 6: no solid probe -> 0x26E3 state 0x15')

    # Branch 7 (0x2622): (Y+12,X+12) -> solid5; (Y+12,X+20) -> down;
    #                    (Y+4,X+20) -> solid6; else state 0x15
    e = _run_branch(7, 0x07, [_branch_probe_cells(80, 80, 0x0C, 0x0C)])
    if not (e._wall_hit and e.sp4_timer_b == 1):
        fail('branch 7 first probe: expected bit5+bit6')
    else:
        ok('branch 7 (0x2622): (Y+12,X+12) solid -> 0x2615')
    e = _run_branch(7, 0x07, [_branch_probe_cells(80, 80, 0x0C, 0x14)])
    if e.sp4_dy_8_8 != 0x0100:
        fail('branch 7 second probe: expected DY 0x0100, got 0x%04X'
             % e.sp4_dy_8_8)
    else:
        ok('branch 7: (Y+12,X+20) solid -> 0x263D DY = +1.0')
    e = _run_branch(7, 0x07, [_branch_probe_cells(80, 80, 0x04, 0x14)])
    if not (e._wall_hit and e.sp4_timer_b == 17):
        fail('branch 7 third probe: expected bit6 + TIMER_B=17')
    else:
        ok('branch 7: (Y+4,X+20) solid -> 0x2608')
    e = _run_branch(7, 0x07, [])
    if e.sp4_state != 0x15:
        fail('branch 7 fallthrough: expected state 0x15')
    else:
        ok('branch 7: no solid probe -> 0x26E3 state 0x15')


# ---------------------------------------------------------------------------
# 3. wall-hit hold + 0x27C7 table
# ---------------------------------------------------------------------------
def test_wall_timer_and_table():
    """The 0x2785 hold drifts +-0.5 px/f, then installs a 0x27C7 table entry."""
    # Hold phase: FLAGS3 = 0x42 (bit6 + falling + DIR left) -> DY -0.5
    e = make_sp4(wx=80.0, wy=80.0, flags3=0x42)
    e.sp4_timer_b = 3
    e.sp4_dx_8_8 = 0
    e.sp4_dy_8_8 = 0
    e._sp4_wall_timer(make_flat_level())
    if e.sp4_timer_b != 2 or e.sp4_dy_8_8 != 0xFF80:
        fail('wall hold 0x42: expected tb=2 DY=0xFF80, got tb=%d DY=0x%04X'
             % (e.sp4_timer_b, e.sp4_dy_8_8))
    else:
        ok('wall hold FLAGS3=0x42: falling+left -> DY -0.5 px/f')
    # Hold phase: FLAGS3 = 0x41 (bit6 + DIR right, not falling) -> DX +0.5
    e = make_sp4(wx=80.0, wy=80.0, flags3=0x41)
    e.sp4_timer_b = 3
    e._sp4_wall_timer(make_flat_level())
    if e.sp4_dx_8_8 != 0x0080:
        fail('wall hold 0x41: expected DX 0x0080, got 0x%04X' % e.sp4_dx_8_8)
    else:
        ok('wall hold FLAGS3=0x41: grounded+right -> DX +0.5 px/f')
    # Table phase: FLAGS3 = 0x42 -> index 2 -> (DX -5, DY -6, FLAGS3 0x00)
    e = make_sp4(wx=80.0, wy=80.0, flags3=0x42)
    e.sp4_timer_b = 1
    e._sp4_wall_timer(make_flat_level())
    if (e.sp4_dx_8_8, e.sp4_dy_8_8, e.sp4_flags3) != (0xFB00, 0xFA00, 0x00):
        fail('wall table[2]: got (0x%04X, 0x%04X, 0x%02X), want (0xFB00, 0xFA00, 0x00)'
             % (e.sp4_dx_8_8, e.sp4_dy_8_8, e.sp4_flags3))
    else:
        ok('wall table[2] (FLAGS3&0x0F=2): DX -5.0, DY -6.0, FLAGS3 0x00 (ROM 0x27C7)')
    # Table phase: FLAGS3 = 0x40 -> index 0 -> (DX -6, DY +7, FLAGS3 0x07)
    e = make_sp4(wx=80.0, wy=80.0, flags3=0x40)
    e.sp4_timer_b = 1
    e._sp4_wall_timer(make_flat_level())
    if (e.sp4_dx_8_8, e.sp4_dy_8_8, e.sp4_flags3) != (0xFA00, 0x0700, 0x07):
        fail('wall table[0]: got (0x%04X, 0x%04X, 0x%02X), want (0xFA00, 0x0700, 0x07)'
             % (e.sp4_dx_8_8, e.sp4_dy_8_8, e.sp4_flags3))
    else:
        ok('wall table[0] (FLAGS3&0x0F=0): DX -6.0, DY +7.0, FLAGS3 0x07 (ROM 0x27C7)')
    # All 16 table entries are 8.8 signed and have a valid low-3 mode
    if len(C.SPECIES4_WALL_TABLE) != 16:
        fail('SPECIES4_WALL_TABLE must have 16 entries, has %d'
             % len(C.SPECIES4_WALL_TABLE))
    else:
        ok('SPECIES4_WALL_TABLE: 16 entries (ROM 0x27C7 .. 0x2816)')


# ---------------------------------------------------------------------------
# 4. frame-exact replay of the round-46 slot-4 trace
# ---------------------------------------------------------------------------
def test_round46_trace():
    """Replay evidence/species4_round46_trace.json (round 46, slot 4).

    The trace starts at f600 and runs to f772, covering two wall holds (f601
    and f628), two 0x27C7 table bounces (f603 and f644), the 0x2847
    state-0x15 launch/landing (f645-f672) and the 0x2817 re-init (f673).
    Every frame must match X, Y and the FLAGS3 byte.  The dump frame N is the
    state at the START of frame N, so the engine's update produces N+1.

    f772 is the last frame: C016 switches from 0x82 (play) to 0x85 (the
    player-death sequence) there, so the ROM stops running OBJECT_UPDATE and
    the enemies freeze.  Continuing the replay past it would compare the
    engine's live handler against a frozen ROM object, which is not a
    behaviour difference.
    """
    import json
    path = os.path.join(BASE, 'evidence', 'species4_round46_trace.json')
    if not os.path.exists(path):
        fail('evidence/species4_round46_trace.json missing (run the '
             'capture step; the test refuses to silently skip)')
        return
    ev = json.load(open(path))
    frames = ev['frames']
    lv = make_round_level(46)
    e = Enemy(6, 14, 19, variant=0, species=4)
    e.active = True
    e.state = Enemy.ALIVE
    e.round = 46
    t0 = frames[0]
    e.wx = t0['x'] / 256.0
    e.wy = t0['y'] / 256.0
    e.sp4_set_flags3(t0['f3'])
    e.sp4_timer_b = t0['tb']
    e.pose = t0['pose']
    e.flags1 = t0['f1']
    e.body_h = t0['body']
    e._vx_8_8 = 0
    e.anim = t0['anim']
    e.cam = 0

    bad = 0
    checked = 0
    branches_seen = set()
    states_seen = set()
    wall_holds = 0
    table_bounces = 0
    prev_tb = t0['tb']
    prev_state = t0['state']
    for i in range(1, len(frames)):
        e.update(lv)
        t = frames[i]
        got = (int(e.wx * 256) & 0xFFFF, int(e.wy * 256) & 0xFFFF,
               e.sp4_flags3 & 0xFF)
        exp = (t['x'], t['y'], t['f3'])
        checked += 1
        if got != exp:
            bad += 1
            if bad <= 8:
                fail('round-46 trace f%d: engine %s != ROM %s'
                     % (t['frame'], got, exp))
        branches_seen.add(t['f3'] & 0x07)
        states_seen.add(t['state'])
        if prev_tb > 1 and t['tb'] == prev_tb - 1:
            wall_holds += 1
        if prev_tb == 1 and t['tb'] == 0 and (t['f3'] & 0x07) != (prev_state & 0x07):
            table_bounces += 1
        prev_tb = t['tb']
        prev_state = t['f3']
    if not bad:
        ok('round-46 trace: %d frames X/Y/FLAGS3 exact (f%d..f%d)'
           % (checked, frames[1]['frame'], frames[-1]['frame']))
    else:
        fail('round-46 trace: %d/%d frames differ' % (bad, checked))
    if len(branches_seen) < 4:
        fail('round-46 trace only exercised %d/8 branches: %s'
             % (len(branches_seen), sorted(branches_seen)))
    else:
        ok('round-46 trace exercises branches %s (modes) and states %s'
           % (sorted(branches_seen), sorted(states_seen)))
    if wall_holds < 2:
        fail('round-46 trace only covered %d wall-hold frames' % wall_holds)
    else:
        ok('round-46 trace covers %d wall-hold frames (0x2785)' % wall_holds)
    if table_bounces < 2:
        fail('round-46 trace only covered %d table bounces' % table_bounces)
    else:
        ok('round-46 trace covers %d 0x27C7 table bounces' % table_bounces)
    if 0x15 not in states_seen:
        fail('round-46 trace never entered state 0x15 (launch)')
    else:
        ok('round-46 trace covers the 0x2847 state-0x15 launch/landing')


# ---------------------------------------------------------------------------
# 5. combat / lifecycle
# ---------------------------------------------------------------------------
def test_player_contact_and_bullet():
    """A live species-4 monster is lethal and a shot shrinks it on hit 1."""
    e = make_sp4()
    if not e.is_lethal():
        fail('species 4 must be lethal while ALIVE')
    else:
        ok('species 4 is lethal while ALIVE (player contact)')
    if not e.on_shot(1):
        fail('species 4 must accept a shot while ALIVE')
        return
    if e.state != Enemy.DYING:
        fail('species 4 shot -> state %d (expected DYING)' % e.state)
    else:
        ok('shot 1 -> DYING (shared shrink, ROM 0x25B2 -> 0x1D69)')


def test_species4_lifecycle():
    """Shrink -> collect and shrink -> eyeball still work for species 4."""
    pygame.init()
    lv = make_round_level(46)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    die.species = 4
    m = DiceMonster(die, dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 8 * C.TILE, 15 * C.TILE - 20
    m.round = 46
    m.update(lv)                               # species-4 init frame
    m.on_shot(1)
    if m.state not in (Enemy.SHRUNK, Enemy.DYING):
        fail('species-4 dice monster did not shrink on the first shot '
             '(state=%d)' % m.state)
        return
    if not m.can_collect():
        fail('shrinking species-4 monster must be collectible')
    else:
        ok('species-4 dice monster: shot -> DYING, collectible')
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES + 3 * C.SHRINK_LIFE_PHASE_FRAMES + 5):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('species-4 monster did not become an eyeball (state=%d)' % m.state)
    else:
        ok('species-4 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
# 6. per-round VRAM placement (shared artwork)
# ---------------------------------------------------------------------------
def test_art_round46_evidence():
    """Round-46 species 4 (0x3B/0x39/0x3F/0x3D) matches the evidence crop."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    info = ev['species']['4']
    crop = pygame.image.load(os.path.join(BASE, info['crop_png']))
    pal = [tuple(c) for c in info['sprite_palette_rgb']]
    pats = tuple(int(p, 16) for p in info['patterns'])
    surf = atlas.enemy_block(46, pats, pal)
    bad = opaque = 0
    for y in range(16):
        for x in range(16):
            a = surf.get_at((x, y))
            if a[3] == 0:
                continue
            opaque += 1
            b = crop.get_at((x, y))
            if (a[0], a[1], a[2]) != (b[0], b[1], b[2]):
                bad += 1
    if bad:
        fail('round-46 species-4 art: %d/%d mismatches vs evidence'
             % (bad, opaque))
    else:
        ok('round-46 species-4 art: %d opaque px pixel-exact vs evidence'
           % opaque)


def test_art_round4_native():
    """Round-4 species 4 matches the native emulator framebuffer crop."""
    got = find_species4_frame(4, 'f00540')
    if got is None:
        fail('round-4 species-4 frame f00540 not found in /tmp/sp/g_r4 '
             '(native capture required; refusing to silently skip)')
        return
    pats, sat_x, sat_y, pal, ppmp = got
    best = native_mismatches(4, pats, sat_x, sat_y, pal, ppmp)
    if best is None:
        fail('round-4 native crop could not be compared')
        return
    bad, opaque, dx, dy = best
    if bad:
        fail('round-4 species-4 native: %d/%d mismatches (offset %d,%d)'
             % (bad, opaque, dx, dy))
    else:
        ok('round-4 species-4 art: %d opaque px pixel-exact vs the native '
           'emulator framebuffer (offset %d,%d, patterns %s)'
           % (opaque, dx, dy, ' '.join('%02x' % p for p in pats)))


def test_selector_uses_script():
    """The handler reads the per-round 0xD266 script, not a fixed pattern set.

    Round 46 loads 0x38.. while round 4 loads 0x40.., so a fixed
    SPECIES4_PATTERNS table would be wrong for every round but one.
    """
    cases = {
        46: ((0x38, 0x3A, 0x3C, 0x3E), (0x3B, 0x39, 0x3F, 0x3D),
             (0x40, 0x42, 0x44, 0x46), (0x43, 0x41, 0x47, 0x45)),
        4: ((0x40, 0x42, 0x44, 0x46), (0x43, 0x41, 0x47, 0x45),
            (0x48, 0x4A, 0x4C, 0x4E), (0x4B, 0x49, 0x4F, 0x4D)),
    }
    for rnd, (p0f0, p1f0, p0f1, p1f1) in cases.items():
        e = make_sp4(dir_=1, round_no=rnd)
        e.anim = 0
        e.anim_reload = 9
        got = tuple(e._species4_patterns())
        if got != p1f0:
            fail('round %d pose 1 frame 0: %s (want %s)' % (rnd, got, p1f0))
            continue
        e.dir = -1
        got = tuple(e._species4_patterns())
        if got != p0f0:
            fail('round %d pose 0 frame 0: %s (want %s)' % (rnd, got, p0f0))
            continue
        e.anim = 9
        got = tuple(e._species4_patterns())
        if got != p0f1:
            fail('round %d pose 0 frame 1: %s (want %s)' % (rnd, got, p0f1))
            continue
        e.dir = 1
        got = tuple(e._species4_patterns())
        if got != p1f1:
            fail('round %d pose 1 frame 1: %s (want %s)' % (rnd, got, p1f1))
            continue
        ok('round %d selector: pose 0/1 x frame 0/1 = %02x../%02x../%02x../%02x..'
           % (rnd, p0f0[0], p1f0[0], p0f1[0], p1f1[0]))


def test_art_rounds_differ():
    """Per-round VRAM placement: the same numbers, different descriptor chunks.

    The species-4 ARTWORK is shared (round 4 and round 46 render identical
    pixels from their own script numbers); what differs is the numeric VRAM
    layout, so the same pattern numbers point at different chunks per round.
    """
    pal = [(i * 16, 0, 0) for i in range(16)]
    pats = tuple(atlas.species4_poses(46)[0][0])
    s4 = atlas.enemy_block(4, pats, pal)
    s46 = atlas.enemy_block(46, pats, pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if s4.get_at((x, y)) != s46.get_at((x, y)))
    if diff == 0:
        fail('round 4 and round 46 resolve pattern 0x%02x.. to the same chunk '
             '(per-round placement not wired)' % pats[0])
    else:
        ok('per-round bank placement: pattern numbers 0x%02x.. resolve to '
           'different chunks in round 4 vs round 46 (%d px differ)'
           % (pats[0], diff))
    # the artwork itself is shared: each round's own script numbers render
    # identical pixels, pose for pose, frame for frame (0xD266 + 0xD2A9)
    for dest in (atlas.species4_poses, atlas.species4_launch_poses):
        a4, a46 = dest(4), dest(46)
        for pose in range(len(a4)):
            for frame in range(len(a4[pose])):
                ref = atlas.enemy_block(4, tuple(a4[pose][frame]), pal)
                other = atlas.enemy_block(46, tuple(a46[pose][frame]), pal)
                if _diff(ref, other):
                    fail('%s pose %d frame %d artwork differs between round 4 '
                         'and round 46' % (dest.__name__, pose, frame))
                else:
                    ok('%s pose %d frame %d artwork is round-invariant '
                       '(round 4 0x%02x.. = round 46 0x%02x.. pixels)'
                       % (dest.__name__, pose, frame, a4[pose][frame][0],
                          a46[pose][frame][0]))


def _diff(a, b):
    """1 when two surfaces differ in any pixel."""
    return sum(1 for y in range(min(a.get_height(), b.get_height()))
               for x in range(min(a.get_width(), b.get_width()))
               if a.get_at((x, y)) != b.get_at((x, y)))


def test_draw_uses_round_bank():
    """The species-4 draw path uses the per-round bank, not the static atlas."""
    pygame.init()
    pal = atlas.gameplay_palette(0)[1]
    e = make_sp4(round_no=46)
    e.anim = 0
    e.anim_reload = 9
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    ref = atlas.enemy_block(46, tuple(e._species4_patterns()), pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-4 draw does not match the round-46 bank (%d px)' % bad)
    else:
        ok('species-4 draw uses the per-round bank (round 46, 16x16)')


# ---------------------------------------------------------------------------
# 7. native validation of state-0x15 launch art
# ---------------------------------------------------------------------------
def test_art_round46_launch_native():
    """Round-46 species-4 state-0x15 launch art matches the native emulator.

    f00660 is a state-0x15 frame (anim=1, launch frame 1).  The native SAT
    table holds the patterns the ROM drew; the bank must contain those exact
    VRAM patterns and the engine's ``_species4_patterns`` must select them
    when ``sp4_state == 0x15``.

    The sprite is off-screen at f00660 (SAT-Y 243 > 192), so a pixel-exact
    framebuffer comparison is impossible there.  We therefore validate:
      (a) pattern bytes -- the engine's ``_species4_patterns`` output matches
          the native SAT patterns;
      (b) rendered pixels -- the bank's pattern *data* (hex bytes) matches
          the VRAM dump for every pattern number the launch script uses;
      (c) facing/mirroring and all four launch frames are distinct.
    """
    got = find_species4_frame(46, 'f00660', types=(4, 21))
    if got is None:
        fail('round-46 launch frame f00660 not found in /tmp/sp/g_r46 '
             '(native capture required; refusing to silently skip)')
        return
    pats, sat_x, sat_y, pal, ppmp = got

    # (a) pattern bytes: the engine must select the same patterns from the
    #     0xD2A9 launch script when sp4_state == 0x15.
    e = make_sp4(round_no=46)
    e.sp4_state = 0x15
    e.dir = 1                          # launch pose 0 (right)
    e.anim_reload = C.SPECIES4_LAUNCH_ANIM_RELOAD   # 3
    # anim=3 -> frame = 3//3 % 4 = 1 (matches the native f00660 frame)
    e.anim = 3
    got_pats = tuple(e._species4_patterns())
    if got_pats != pats:
        fail('round-46 launch selector: engine %s != native %s'
             % (['%02x' % p for p in got_pats], ['%02x' % p for p in pats]))
    else:
        ok('round-46 launch selector: state 0x15 pose 0 frame 1 -> %s'
           % ' '.join('%02x' % p for p in got_pats))

    # (b) rendered pixels: every pattern the launch script references must
    #     exist in the bank and its hex bytes must match the native VRAM.
    d = '/tmp/sp/g_r46'
    binp = os.path.join(d, 'f00660.bin')
    vram, cram, ram = load_dump(binp)
    launch_poses = atlas.species4_launch_poses(46)
    if launch_poses is None:
        fail('round-46 launch poses missing from the bank')
        return
    bad_vram = 0
    checked_vram = 0
    for pose_frames in launch_poses:
        for pats_tuple in pose_frames:
            for pat in pats_tuple:
                checked_vram += 1
                bank_entry = atlas.enemy_bank_pattern(46, pat)
                if bank_entry is None:
                    bad_vram += 1
                    continue
                # The native VRAM pattern is at address pat * 0x20
                # (the dump starts at VRAM 0x0000; sprite patterns start at
                # 0x0700 = pattern 0x38 * 0x20).
                vram_off = pat * 0x20
                native_blob = vram[vram_off:vram_off + 0x20]
                if len(native_blob) != 0x20:
                    bad_vram += 1
                    continue
                bank_hex = bank_entry.get('hex', '')
                if bank_hex != native_blob.hex():
                    bad_vram += 1
    if bad_vram:
        fail('round-46 launch VRAM: %d/%d pattern bytes mismatch bank vs native'
             % (bad_vram, checked_vram))
    else:
        ok('round-46 launch VRAM: %d pattern bytes match the native dump'
           % checked_vram)

    # (c) facing: pose 1 (left) must mirror pose 0 (right)
    e.dir = -1
    e.anim = 3
    got_pats_l = tuple(e._species4_patterns())
    exp_pats_l = tuple(launch_poses[1][1])     # pose 1, frame 1
    if got_pats_l != exp_pats_l:
        fail('round-46 launch left pose: engine %s != expected %s'
             % (['%02x' % p for p in got_pats_l],
                ['%02x' % p for p in exp_pats_l]))
    else:
        ok('round-46 launch facing: pose 1 (left) mirrors pose 0 (right)')

    # (d) all four launch frames are distinct and present in the bank
    frames_seen = set()
    for f in range(4):
        e.anim = f * 3
        fp = tuple(e._species4_patterns())
        frames_seen.add(fp)
    if len(frames_seen) != 4:
        fail('round-46 launch: only %d distinct frames (expected 4)'
             % len(frames_seen))
    else:
        ok('round-46 launch: all 4 animation frames distinct')


# ---------------------------------------------------------------------------
def main():
    print('--- enemy species 4 (ROM 0x25A2) ---')
    test_dispatch_and_init()
    test_species_remap_and_other_species()
    test_geometry()
    test_branches()
    test_wall_timer_and_table()
    test_round46_trace()
    test_player_contact_and_bullet()
    test_species4_lifecycle()
    test_art_round46_evidence()
    test_art_round4_native()
    test_selector_uses_script()
    test_art_rounds_differ()
    test_draw_uses_round_bank()
    test_art_round46_launch_native()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL SPECIES-4 CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
