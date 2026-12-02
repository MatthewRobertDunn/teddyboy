#!/usr/bin/env python3
"""Species-2 enemy handler tests (ROM 0x2367).

Covers:
  * dispatch: species 2 reaches its own handler (0x2367), not the species-5
    fallback (anti-fallback assertion);
  * first-entry init (0x23e8): body_h 0x10, probe cols A=1/B=14, ceiling
    row 0, ANIM_TIMER/RELOAD 9, script 0xD2D7, ANIM_MODE 5, VX +-0x0200
    (2.0 px/f);
  * continuous arc/bounce: the 4-entry hop table at 0x23b5 selected by R&6
    (0xFE00/0xFD00/0xFC00/0xFB00 = -2..-5 px/f), gravity 0x30, dx +-2;
  * wall bounce: bit6 -> FLAGS1 bit5 + TIMER_B=10 -> after 10 frames flip
    dir, pose = dir, ANIM_TIMER = 1 (0x23ac..0x23e7);
  * ceiling bounce: species 2 clears FLAGS3 bit2 so a rising ceiling probe
    genuinely bounces (vy = -vy);
  * frame-exact replay of a real round-6 trace (evidence/species2_trace.json,
    slot 4, f490..f700: one 10-frame wall bounce + 5 hops with the exact
    R&6 sequence);
  * player contact, bullet -> shrink, shrink -> eyeball lifecycle;
  * 16x16 geometry and per-round VRAM placement: round 6 pixel-exact against
    the evidence crop, round 10 pixel-exact against the native emulator
    framebuffer, and round 6 vs round 10 placement isolation (the shared
    species-2 artwork resolves at different VRAM numbers per round);
  * species 8 still remaps to 7, species 3/5/6 dispatch unchanged.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species_2.py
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


class SeqRng:
    """Deterministic R&6 sequence for the hop table at 0x23b5."""

    def __init__(self, values):
        self.values = list(values)
        self.idx = 0

    def getrandbits(self, n):
        v = self.values[self.idx % len(self.values)]
        self.idx += 1
        return v & ((1 << n) - 1)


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


def make_round_level(round_no):
    """Level(round_no) with its dice blocks stamped (the emulator collision map)."""
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)
    return lv


def make_sp2(wx=80.0, wy=120.0, dir_=1, rng=None, round_no=6):
    Enemy.reset_delay_band()
    e = Enemy(6, 16, 6, variant=0, species=2, rng=rng or FixedRng(1))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir_
    e.round = round_no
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


def find_species2_frame(round_no, frame_name):
    """(pats, sat_x, sat_y, pal, ppm_path) for a species-2 object, or None."""
    d = '/tmp/sp/g_r%d' % round_no
    binp = os.path.join(d, frame_name + '.bin')
    ppmp = os.path.join(d, frame_name + '.ppm')
    if not (os.path.exists(binp) and os.path.exists(ppmp)):
        return None
    vram, cram, ram = load_dump(binp)
    for slot in range(4, 12):
        b = OBJ_TABLE + OBJ_STRIDE * slot
        if ram8(ram, b + 0) != 2 or ram8(ram, b + 0x11) != 2:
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
    """Species 2 must reach its own handler and run the 0x23e8 init."""
    if C.SPECIES_HANDLERS.get(2) != 'species2':
        fail('species 2 not in SPECIES_HANDLERS (dispatch would fall back to 5)')
        return
    if C.SPECIES_HANDLERS.get(2) == C.SPECIES_HANDLERS.get(5):
        fail('species 2 and 5 share a handler')
        return
    ok('dispatch: species 2 -> %s (distinct from species 5 -> %s)'
       % (C.SPECIES_HANDLERS[2], C.SPECIES_HANDLERS[5]))
    fn2 = getattr(Enemy, '_update_species2', None)
    fn5 = getattr(Enemy, '_update_species5', None)
    fn6 = getattr(Enemy, '_update_species6', None)
    if fn2 is None:
        fail('Enemy._update_species2 missing')
        return
    if fn2 is fn5:
        fail('species 2 dispatches to the species-5 body')
        return
    if fn2 is fn6:
        fail('species 2 dispatches to the species-6 body')
        return
    ok('anti-fallback: Enemy._update_species2 is a distinct method (not 5, not 6)')

    lv = make_flat_level()
    e = make_sp2()
    e.update(lv)                               # first frame = init
    if e._vx_8_8 != C.SPECIES2_VX_8_8 or e.body_h != C.SPECIES2_BODY_H:
        fail('species 2 init: vx=0x%04X body_h=0x%02X (expected 0x0200/0x10)'
             % (e._vx_8_8, e.body_h))
    else:
        ok('species 2 init: VX=+-0x0200, body_h=0x10 (ROM 0x23e8/0x2412)')
    if (e._probe_col_a != C.SPECIES2_PROBE_COL_A
            or e._probe_col_b != C.SPECIES2_PROBE_COL_B
            or e._probe_ceil_off != C.SPECIES2_PROBE_CEIL_OFF):
        fail('species 2 init: probe cols A=%d B=%d ceil=%d (expected 1/14/0)'
             % (e._probe_col_a, e._probe_col_b, e._probe_ceil_off))
    else:
        ok('species 2 init: probe cols A=1 B=14 ceil=0 (ROM 0x23ec/0x23f0/0x23f4)')
    if (e.anim_timer != C.SPECIES2_ANIM_TIMER
            or e.anim_reload != C.SPECIES2_ANIM_RELOAD):
        fail('species 2 init: anim timer=%d reload=%d (expected 9/9)'
             % (e.anim_timer, e.anim_reload))
    else:
        ok('species 2 init: ANIM_TIMER/RELOAD = 9 (ROM 0x23f8/0x23fc)')
    # direction selects the sign of the stored VX
    e2 = make_sp2(dir_=-1)
    e2.update(lv)
    if e2._vx_8_8 != C.SPECIES2_VX_8_8 or e2.dir != -1:
        fail('species 2 init dir=-1: vx=0x%04X dir=%d'
             % (e2._vx_8_8, e2.dir))
    else:
        ok('species 2 init dir=-1: VX=0x0200 magnitude, dir=-1 (ROM 0x241b)')


def test_species_remap_and_other_species():
    if C.SPECIES_REMAP.get(8) != 7:
        fail('species 8 must remap to 7 (ROM 0x07B0), not 2')
    else:
        ok('species 8 -> 7 remap unchanged (ROM 0x07B0)')
    for sp, name in ((1, 'species1'), (3, 'species3'),
                     (5, 'species5'), (6, 'species6')):
        if C.SPECIES_HANDLERS.get(sp) != name:
            fail('species %d dispatch changed (%r)' % (sp, C.SPECIES_HANDLERS.get(sp)))
            return
    ok('species 1/3/5/6 dispatch unchanged')
    # Species 4 now has its own handler (feat-enemy-species-04).  Keep the
    # anti-fallback spirit: it must NOT alias the species-5 walker.
    if C.SPECIES_HANDLERS.get(4) in (None, C.SPECIES_HANDLERS.get(5)):
        fail('species 4 has no distinct handler (falls back to species 5)')
    else:
        ok('species 4 has its own handler (%r), not the species-5 fallback'
           % C.SPECIES_HANDLERS.get(4))
    e8 = Enemy(6, 16, 6, species=8)
    if e8.species != 7:
        fail('Enemy(species=8) latched %d, expected 7' % e8.species)
    else:
        ok('Enemy(species=8) still latches species 7')


def test_geometry():
    e2 = Enemy(6, 0, 0, species=2)
    e5 = Enemy(6, 0, 0, species=5)
    if e2.rect[3] != 16 or e2.sprite_rows != 2:
        fail('species 2 must be 16x16 (rect h=%d rows=%d)'
             % (e2.rect[3], e2.sprite_rows))
    else:
        ok('species 2 hit box / sprite block 16x16')
    if e5.rect[3] != 24 or e5.sprite_rows != 3:
        fail('species 5 must stay 16x24')
    else:
        ok('species 5 hit box / sprite block 16x24 (unchanged)')


def test_distinct_from_species6():
    """Species 2 and 6 are different handlers with different constants."""
    if C.SPECIES2_VX_8_8 == C.SPECIES6_VX_8_8:
        fail('species 2 VX 0x%04X == species 6 VX 0x%04X'
             % (C.SPECIES2_VX_8_8, C.SPECIES6_VX_8_8))
    else:
        ok('species 2 VX 0x%04X (2.0 px/f) != species 6 VX 0x%04X (1.25 px/f)'
           % (C.SPECIES2_VX_8_8, C.SPECIES6_VX_8_8))
    if tuple(C.SPECIES2_HOP_VY_TABLE_8_8) == (C.SPECIES6_HOP_VY_8_8,
                                              C.SPECIES6_HOP_VY_STUCK_8_8):
        fail('species 2 hop table aliases the species-6 hop values')
    else:
        ok('species 2 hop table %s distinct from species 6 %s'
           % (tuple(hex(v & 0xFFFF) for v in C.SPECIES2_HOP_VY_TABLE_8_8),
              (hex(C.SPECIES6_HOP_VY_8_8 & 0xFFFF),
               hex(C.SPECIES6_HOP_VY_STUCK_8_8 & 0xFFFF))))
    if C.SPECIES2_PROBE_COL_A == C.ENEMY_PROBE_COL_A:
        fail('species 2 probe col A aliases the species-5 default')
    else:
        ok('species 2 probe offsets (A=1, B=14, ceil=0) differ from the '
           'species-5 defaults (A=5, B=10, ceil=9)')
    if C.SPECIES2_WALL_BOUNCE_TIMER != 10:
        fail('species 2 wall-bounce timer %d != 10'
             % C.SPECIES2_WALL_BOUNCE_TIMER)
    else:
        ok('species 2 wall-bounce timer = 10 frames (ROM 0x23b0)')


# ---------------------------------------------------------------------------
# 2. hop table / wall bounce / ceiling bounce
# ---------------------------------------------------------------------------
def test_hop_table():
    """Every R&6 index maps to the ROM vy at 0x23b5."""
    expect = {0: 0xFE00, 2: 0xFD00, 4: 0xFC00, 6: 0xFB00}
    for mask, vy in expect.items():
        e = make_sp2(wx=80.0, wy=120.0, rng=FixedRng(mask))
        e.update(make_flat_level())            # init
        e._species2_hop()
        got = e._vy_acc & 0xFFFF
        if got != vy:
            fail('hop table R&6=0x%02X -> vy 0x%04X (expected 0x%04X)'
                 % (mask, got, vy))
            return
    ok('hop table: R&6 = 0/2/4/6 -> 0xFE00/0xFD00/0xFC00/0xFB00 '
       '(-2..-5 px/f, ROM 0x23b5)')


def test_hop_gravity_and_dx():
    """A hop rises/falls under 0x30 gravity and the walk step is exactly +-2 px."""
    lv = make_flat_level()
    e = make_sp2(wx=80.0, wy=120.0, rng=FixedRng(0))
    e.update(lv)                               # init
    e.update(lv)                               # first hop
    if not e.airborne or (e._vy_acc & 0xFFFF) != (C.SPECIES2_HOP_VY_TABLE_8_8[0] & 0xFFFF):
        fail('first hop: airborne=%s vy=0x%04X (expected 0xFE00)'
             % (e.airborne, e._vy_acc & 0xFFFF))
        return
    ok('first hop: airborne, vy=0xFE00 (-2.0 px/f, ROM 0x23b5)')
    min_y = max_y = e.wy
    for _ in range(40):
        e.update(lv)
        min_y = min(min_y, e.wy)
        max_y = max(max_y, e.wy)
    if max_y - min_y < 8:
        fail('arc: only %d px of vertical travel (not an arc)' % (max_y - min_y))
        return
    ok('arc: %d px peak-to-trough under 0x30 gravity (ROM l1ef4h)' % (max_y - min_y))
    # dx: VX 0x0200 means exactly 2 px every frame
    e2 = make_sp2(wx=80.0, wy=120.0, rng=FixedRng(0))
    e2.update(lv)
    xs = []
    for _ in range(10):
        e2.update(lv)
        xs.append(int(e2.wx))
    deltas = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    if any(d not in (-2, 2) for d in deltas):
        fail('dx pattern %s is not the ROM +-2 (VX 0x0200)' % deltas)
    else:
        ok('dx pattern %s = +-2 px/frame (VX 0x0200 = 2.0 px/f)' % deltas)


def test_wall_bounce_timer():
    """A solid leading edge starts the 10-frame bounce and flips the direction."""
    pygame.init()
    lv = make_flat_level()
    # wall at column 20, rows 0..19 (y 0..159)
    for r in range(20):
        lv.map[r][20] = 0x83
    e = make_sp2(wx=100.0, wy=120.0, dir_=1, rng=FixedRng(0))
    e.update(lv)                               # init
    e.update(lv)                               # first hop
    # Force a wall hit and run the bounce init directly (ROM 0x23ac)
    e._wall_hit = True
    e._species2_wall_bounce_init()
    if not (e.flags1 & 0x20) or e.timer_b != 10:
        fail('wall-bounce init: flags1=0x%02X timer_b=%d (expected bit5 + 10)'
             % (e.flags1, e.timer_b))
        return
    ok('wall-bounce init: FLAGS1 bit5 set, TIMER_B = 10 (ROM 0x23ac/0x23b0)')
    d0 = e.dir
    vx0 = e._vx_8_8
    x0 = e.wx
    held = 0
    for _ in range(9):
        e.update(lv)
        if e.wx == x0 and (e.flags1 & 0x20):
            held += 1
    if held != 9:
        fail('wall-bounce timer held still for %d/9 frames' % held)
    else:
        ok('wall-bounce timer: enemy holds still for the 9 remaining frames')
    e.update(lv)                               # 10th frame: flip + move
    if e.dir == d0:
        fail('wall-bounce end: direction never flipped')
        return
    if e._vx_8_8 != vx0:
        fail('wall-bounce end: VX magnitude changed 0x%04X -> 0x%04X'
             % (vx0 & 0xFFFF, e._vx_8_8 & 0xFFFF))
        return
    if e.pose != (1 if e.dir > 0 else 0):
        fail('wall-bounce end: pose %d does not match dir %d' % (e.pose, e.dir))
        return
    if e.anim_timer != 1:
        fail('wall-bounce end: ANIM_TIMER %d != 1' % e.anim_timer)
        return
    ok('wall-bounce end: dir flips, |VX| stays 0x0200, pose = dir, '
       'ANIM_TIMER = 1 (ROM 0x23c1..0x23e7)')


def test_ceiling_bounce():
    """Species 2 clears FLAGS3 bit2 so a rising ceiling probe bounces (vy=-vy)."""
    pygame.init()
    lv = make_flat_level()
    # ceiling at row 10 (y=80) above the enemy
    for c in range(C.MAP_COLS):
        lv.map[10][c] = 0x83
    e = make_sp2(wx=80.0, wy=96.0, rng=FixedRng(0))
    e.update(lv)                               # init
    e.update(lv)                               # first hop -> clears bit2
    if e._f17_bit2:
        fail('species 2 still has FLAGS3 bit2 set (ceiling bounce suppressed)')
        return
    ok('species 2 clears FLAGS3 bit2 (ceiling bounce active, ROM 0x23a3)')
    # put it INSIDE the ceiling row (y=84 -> row 10) with an upward velocity;
    # the species-2 ceiling probe is at Y+0 (ix+0x21 = 1), so row 10 is hit.
    e.wy = 84.0
    e._vy_acc = -0x0100                        # -1 px/f rising
    e.airborne = True
    e.update(lv)
    if e._vy_acc <= 0:
        fail('ceiling bounce: vy 0x%04X is still rising (expected positive)'
             % (e._vy_acc & 0xFFFF))
    else:
        ok('ceiling bounce: rising vy 0x%04X -> falling 0x%04X (ROM 0x1fef)'
           % (0xFF00, e._vy_acc & 0xFFFF))


# ---------------------------------------------------------------------------
# 2b. frame-exact replay of a real round-6 trace
# ---------------------------------------------------------------------------
def test_round6_trace():
    """Replay evidence/species2_trace.json (round 6, slot 4, f490..f700).

    The trace starts mid-arc; the engine's first update produces f491.
    EVERY frame must match X, Y, the 8.8 vy and the signed vx.  The trace
    contains one complete wall bounce (hit f493, clear f504) and 5 hops
    (f514/557/591/648/696) whose table index comes from the Z80 R register;
    the exact R&6 sequence is supplied so the replay is deterministic.
    """
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'species2_trace.json')))
    trace = ev['frames']
    lv = make_round_level(6)
    e = Enemy(6, 16, 6, variant=0, species=2,
              rng=SeqRng(ev['hop_rmask']))
    e.active = True
    e.state = Enemy.ALIVE
    t0 = trace[0]
    e.wx = t0['x'] / 256.0
    e.wy = t0['y'] / 256.0
    e.round = 6
    e._vx_8_8 = abs(signed16(t0['vx']))
    e.dir = 1 if signed16(t0['vx']) > 0 else -1
    e._vy_acc = signed16(t0['vy'])
    e._species2_initialised = True
    e.flags1 |= 0x01
    e.body_h = C.SPECIES2_BODY_H
    e._probe_col_a = C.SPECIES2_PROBE_COL_A
    e._probe_col_b = C.SPECIES2_PROBE_COL_B
    e._probe_ceil_off = C.SPECIES2_PROBE_CEIL_OFF
    e.airborne = bool(t0['f17'] & 0x80)
    e._wall_hit = bool(t0['f17'] & 0x40)
    e.pose = t0['pose']

    bad = 0
    checked = 0
    for i in range(1, len(trace)):
        e.update(lv)
        t = trace[i]
        got = (int(e.wx * 256) & 0xFFFF, int(e.wy * 256) & 0xFFFF,
               (e._vx_8_8 * e.dir) & 0xFFFF, e._vy_acc & 0xFFFF)
        exp = (t['x'], t['y'], t['vx'], t['vy'])
        checked += 1
        if got != exp:
            bad += 1
            if bad <= 5:
                fail('round-6 trace f%d: engine %s != ROM %s'
                     % (t['frame'], got, exp))
    if not bad:
        ok('round-6 trace: %d frames X/Y/signed-VX/vy exact (f490..f700)'
           % checked)
    else:
        fail('round-6 trace: %d/%d frames differ' % (bad, checked))
    # explicit branch coverage
    hops = ev['hop_frames']
    walls = ev['wall_hit_frames']
    if len(hops) < 5 or len(walls) < 3:
        fail('round-6 trace coverage: %d hops / %d wall hits (want >=5/>=3)'
             % (len(hops), len(walls)))
    else:
        ok('round-6 trace covers %d hops (all 4 table values) and %d wall hits'
           % (len(hops), len(walls)))
    # all four hop vy values must actually appear
    seen = set()
    for i in range(1, len(trace)):
        prev = trace[i - 1]['vy']
        cur = trace[i]['vy']
        if prev < 0x8000 and cur >= 0xF800:
            seen.add(cur)
    if len(seen) < 4:
        fail('round-6 trace only exercised %d/4 hop vy values: %s'
             % (len(seen), sorted(hex(v) for v in seen)))
    else:
        ok('round-6 trace exercises all 4 hop vy values: %s'
           % sorted(hex(v) for v in seen))


# ---------------------------------------------------------------------------
# 3. combat / lifecycle
# ---------------------------------------------------------------------------
def test_player_contact_and_bullet():
    """A live species-2 monster is lethal and a shot shrinks it on hit 1."""
    e = make_sp2()
    if not e.is_lethal():
        fail('species 2 must be lethal while ALIVE')
    else:
        ok('species 2 is lethal while ALIVE (player contact)')
    if not e.on_shot(1):
        fail('species 2 must accept a shot while ALIVE')
        return
    if e.state != Enemy.DYING:
        fail('species 2 shot -> state %d (expected DYING)' % e.state)
    else:
        ok('shot 1 -> DYING (shared shrink, ROM 0x2373 -> 0x1D69)')


def test_species2_lifecycle():
    """Shrink -> collect and shrink -> eyeball still work for species 2."""
    pygame.init()
    lv = make_round_level(6)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    die.species = 2
    m = DiceMonster(die, dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 8 * C.TILE, 15 * C.TILE - 20
    m.round = 6
    m.update(lv)                               # species-2 init frame
    m.on_shot(1)
    if m.state not in (Enemy.SHRUNK, Enemy.DYING):
        fail('species-2 dice monster did not shrink on the first shot '
             '(state=%d)' % m.state)
        return
    if not m.can_collect():
        fail('shrinking species-2 monster must be collectible')
    else:
        ok('species-2 dice monster: shot -> DYING, collectible')
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES + 3 * C.SHRINK_LIFE_PHASE_FRAMES + 5):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('species-2 monster did not become an eyeball (state=%d)' % m.state)
    else:
        ok('species-2 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
# 4. per-round art
# ---------------------------------------------------------------------------
def test_art_round6_evidence():
    """Round-6 species 2 (0x43/0x41/0x47/0x45) matches the evidence crop."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    info = ev['species']['2']
    crop = pygame.image.load(os.path.join(BASE, info['crop_png']))
    pal = [tuple(c) for c in info['sprite_palette_rgb']]
    pats = tuple(int(p, 16) for p in info['patterns'])
    surf = atlas.enemy_block(6, pats, pal)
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
        fail('round-6 species-2 art: %d/%d mismatches vs evidence'
             % (bad, opaque))
    else:
        ok('round-6 species-2 art: %d opaque px pixel-exact vs evidence'
           % opaque)


def test_art_round10_native():
    """Round-10 species 2 matches the native emulator framebuffer crop."""
    got = find_species2_frame(10, 'f00600')
    if got is None:
        fail('round-10 species-2 frame f00600 not found in /tmp/sp/g_r10')
        return
    pats, sat_x, sat_y, pal, ppmp = got
    best = native_mismatches(10, pats, sat_x, sat_y, pal, ppmp)
    if best is None:
        fail('round-10 native crop could not be compared')
        return
    bad, opaque, dx, dy = best
    if bad:
        fail('round-10 species-2 native: %d/%d mismatches (offset %d,%d)'
             % (bad, opaque, dx, dy))
    else:
        ok('round-10 species-2 art: %d opaque px pixel-exact vs the native '
           'emulator framebuffer (offset %d,%d, patterns %s)'
           % (opaque, dx, dy, ' '.join('%02x' % p for p in pats)))


def test_selector_uses_script():
    """The handler reads the per-round 0xD2D7 script, not a fixed pattern set.

    Round 6 loads 0x38../0x3b.. while round 10 loads 0xc6../0xc9.., so a
    fixed SPECIES2_PATTERNS table would be wrong for every round but 6.
    """
    cases = {
        6: ((0x38, 0x3A, 0x3C, 0x3E), (0x3B, 0x39, 0x3F, 0x3D)),
        10: ((0xC6, 0xC8, 0xCA, 0xCC), (0xC9, 0xC7, 0xCD, 0xCB)),
        3: ((0x50, 0x52, 0x54, 0x56), (0x53, 0x51, 0x57, 0x55)),
        24: ((0x88, 0x8A, 0x8C, 0x8E), (0x8B, 0x89, 0x8F, 0x8D)),
    }
    for rnd, (left, right) in cases.items():
        e = make_sp2(dir_=-1, round_no=rnd)
        e.anim = 0
        got_l = tuple(e._species2_patterns())
        e.dir = 1
        got_r = tuple(e._species2_patterns())
        if got_l != left or got_r != right:
            fail('round %d selector: left=%s right=%s (want %s / %s)'
                 % (rnd, got_l, got_r, left, right))
        else:
            ok('round %d selector: left 0x%02x.. / right 0x%02x.. (0xD2D7 script)'
               % (rnd, left[0], right[0]))


def test_art_rounds_differ():
    """Per-round VRAM placement: the same numbers, different descriptor chunks.

    The species-2 ARTWORK is shared (round 6 and round 10 render identical
    pixels from their own script numbers); what differs is the numeric VRAM
    layout, so the same pattern numbers point at different chunks per round.
    """
    pal = [(i * 16, 0, 0) for i in range(16)]
    pats = tuple(atlas.species2_poses(6)[1][0])
    s6 = atlas.enemy_block(6, pats, pal)
    s10 = atlas.enemy_block(10, pats, pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if s6.get_at((x, y)) != s10.get_at((x, y)))
    if diff == 0:
        fail('round 6 and round 10 resolve pattern 0x%02x.. to the same chunk '
             '(per-round placement not wired)' % pats[0])
    else:
        ok('per-round bank placement: pattern numbers 0x%02x.. resolve to '
           'different chunks in round 6 vs round 10 (%d px differ)' % (pats[0], diff))
    # the artwork itself is shared: round 10's own script numbers render the
    # same pixels as round 6's
    pats10 = tuple(atlas.species2_poses(10)[1][0])
    diff_shared = sum(1 for y in range(16) for x in range(16)
                      if s6.get_at((x, y)) !=
                      atlas.enemy_block(10, pats10, pal).get_at((x, y)))
    if diff_shared:
        fail('species-2 artwork differs between round 6 and round 10')
    else:
        ok('species-2 artwork is round-invariant: round 6 0x%02x.. and round '
           '10 0x%02x.. render identical pixels' % (pats[0], pats10[0]))
    # round-10 native patterns resolve to a distinct block
    s10b = atlas.enemy_block(10, (0xD1, 0xCF, 0xD5, 0xD3), pal)
    diff2 = sum(1 for y in range(16) for x in range(16)
                if s10.get_at((x, y)) != s10b.get_at((x, y)))
    if diff2 == 0:
        fail('round-10 patterns 0xc6.. and 0xd1.. resolve to the same art')
    else:
        ok('round-10 script patterns 0xd1/0xcf/0xd5/0xd3 are a distinct block')


def test_draw_uses_round_bank():
    """The species-2 draw path uses the per-round bank, not the static atlas."""
    pygame.init()
    pal = atlas.gameplay_palette(0)[1]
    e = make_sp2()
    e.round = 6
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    ref = atlas.enemy_block(6, tuple(e._species2_patterns()), pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-2 draw does not match the round-6 bank (%d px)' % bad)
    else:
        ok('species-2 draw uses the per-round bank (round 6, 16x16)')


# ---------------------------------------------------------------------------
def main():
    print('--- enemy species 2 (ROM 0x2367) ---')
    test_dispatch_and_init()
    test_species_remap_and_other_species()
    test_geometry()
    test_distinct_from_species6()
    test_hop_table()
    test_hop_gravity_and_dx()
    test_wall_bounce_timer()
    test_ceiling_bounce()
    test_round6_trace()
    test_player_contact_and_bullet()
    test_species2_lifecycle()
    test_art_round6_evidence()
    test_art_round10_native()
    test_selector_uses_script()
    test_art_rounds_differ()
    test_draw_uses_round_bank()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL SPECIES-2 CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
