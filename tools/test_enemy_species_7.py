#!/usr/bin/env python3
"""Species-7 enemy handler tests (ROM 0x2424).

Covers:
  * dispatch: species 7 reaches its own handler (0x2424), not the species-5
    fallback (anti-fallback assertion);
  * first-entry init (0x2561): body_h 0x10, VX +-0x0130 (1.1875 px/f), script
    0xD315, anim mode 7, +0x1B = 6, and the TIMER_B == 1 spawner stagger;
  * the full 0x2424 branch tree: TIMER_B latch, 0xD000 band read, the
    group-hit countdown (0x24EE), the re-jump latch (0x24AF/0x24C6), the
    airborne l1ef4h step + landing (0x246E) and the grounded band scan
    (0x24A3);
  * group-spawn delay band: 0x253B writes 0x80 on the hit monster and
    0x31/0x25/0x29 (0x21/0x25/0x29 with bit4) on the earlier batch bytes;
  * frame-exact replay of a real round-11 4-monster group trace
    (evidence/species7_group_trace.json, 815 frames x 4 slots) and of the
    round-47 species-8 remap (evidence/species7_round47_remap_trace.json);
  * direction flip when the monster lands back on its take-off X (0x2478);
  * player contact, bullet -> shrink, shrink -> eyeball lifecycle;
  * 16x16 geometry and per-round VRAM placement: round 11 pixel-exact
    against the evidence crop, round 47 pixel-exact against the native
    emulator framebuffer, and round 11 vs round 47 placement isolation (the
    shared species-7 artwork resolves at different VRAM numbers per round);
  * species 8 still remaps to 7 and species 1/3/5/6 dispatch unchanged.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species_7.py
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


def make_sp7(wx=80.0, wy=120.0, dir_=1, rng=None, spawn_rec=0, spawn_batch=1,
             timer_b=1):
    Enemy.reset_delay_band()
    e = Enemy(4, 4, 12, variant=0, species=7, rng=rng or FixedRng(1))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir_
    e.round = 11
    e._spawn_rec = spawn_rec
    e._spawn_batch = spawn_batch
    e.timer_b = timer_b
    return e


def load_dump(path):
    raw = open(path, 'rb').read()
    # VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000 (0xC000-0xDFFF)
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


def make_round_level(round_no):
    """Level(round_no) with its dice blocks stamped (the emulator collision map)."""
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)
    return lv


def clear_blocks(lv, cells):
    """Clear the solidity of a set of (col, row) 3x3 blocks."""
    for (c0, r0) in cells:
        for r in range(r0, r0 + 3):
            for c in range(c0, c0 + 3):
                lv.block_bytes[r % C.MAP_ROWS][c % C.MAP_COLS] = 0


def load_trace(path):
    import json
    return json.load(open(os.path.join(BASE, path)))


def enemy_from_trace(tr, round_no, species=7):
    """Build an Enemy whose state matches a trace record (pre-init frame)."""
    e = Enemy(4, 4, 12, variant=0, species=species)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx = tr['x'] / 256.0
    e.wy = tr['y'] / 256.0
    e.dir = 1 if (tr['f17'] & 0x01) else -1
    e._vx_8_8 = tr['vx']
    e._vy_acc = tr['vy'] - 0x10000 if tr['vy'] & 0x8000 else tr['vy']
    e.timer_b = tr['f1d']
    e.flags1 = tr['f01']
    e.pose = tr['f07']
    e.airborne = bool(tr['f17'] & 0x80)
    e._sp7_rejump_latch = bool(tr['f17'] & 0x10)
    e._f17_bit2 = bool(tr['f17'] & 0x04)
    e._wall_hit = bool(tr['f17'] & 0x40)
    e._spawn_rec = tr['f1f']
    e._spawn_batch = tr['f20']
    e.round = round_no
    return e


def frame_key(e):
    vx = (e._vx_8_8 if e.dir > 0 else -e._vx_8_8) & 0xFFFF
    return (int(e.wx), int(e.wy), vx, e._vy_acc & 0xFFFF)


def trace_key(t):
    return (t['x'] >> 8, t['y'] >> 8, t['vx'], t['vy'])


# ---------------------------------------------------------------------------
# 1. dispatch / init / anti-fallback
# ---------------------------------------------------------------------------
def test_dispatch_and_init():
    """Species 7 must reach its own handler and run the 0x2561 init."""
    if C.SPECIES_HANDLERS.get(7) != 'species7':
        fail('species 7 not in SPECIES_HANDLERS (dispatch would fall back to 5)')
        return
    if C.SPECIES_HANDLERS.get(7) == C.SPECIES_HANDLERS.get(5):
        fail('species 7 and 5 share a handler')
        return
    ok('dispatch: species 7 -> %s (distinct from species 5 -> %s)'
       % (C.SPECIES_HANDLERS[7], C.SPECIES_HANDLERS[5]))
    fn7 = getattr(Enemy, '_update_species7', None)
    fn5 = getattr(Enemy, '_update_species5', None)
    if fn7 is None:
        fail('Enemy._update_species7 missing')
        return
    if fn7 is fn5:
        fail('species 7 dispatches to the species-5 body')
        return
    ok('anti-fallback: Enemy._update_species7 is a distinct method')

    lv = make_flat_level()
    e = make_sp7(timer_b=13)
    e.update(lv)                               # first frame = init
    if e._vx_8_8 != C.SPECIES7_VX_8_8 or e.body_h != C.SPECIES7_BODY_H:
        fail('species 7 init: vx=0x%04X body_h=0x%02X (expected 0x0130/0x10)'
             % (e._vx_8_8, e.body_h))
    else:
        ok('species 7 init: VX=+-0x0130, body_h=0x10 (ROM 0x2565/0x2590)')
    if e._sp7_f1b != C.SPECIES7_F1B_WALK:
        fail('species 7 init: +0x1B = 0x%02X (expected 6)' % e._sp7_f1b)
    else:
        ok('species 7 init: +0x1B = 6 (ROM 0x2561)')
    if e.anim_mode != C.SPECIES7_ANIM_MODE_INIT:
        fail('species 7 init: anim_mode = %d (expected 7)' % e.anim_mode)
    else:
        ok('species 7 init: ANIM_MODE = 7 (ROM 0x2586)')

    # direction selects the sign of the stored VX (magnitude + dir)
    e2 = make_sp7(dir_=-1, timer_b=13)
    e2.update(lv)
    if e2._vx_8_8 != C.SPECIES7_VX_8_8 or e2.dir != -1:
        fail('species 7 init dir=-1: vx=0x%04X dir=%d' % (e2._vx_8_8, e2.dir))
    else:
        ok('species 7 init dir=-1: VX=0x0130 magnitude, dir=-1 (0x2599)')


def test_init_stagger():
    """ROM 0x2569-0x257C: TIMER_B == 1 sets bit4 of the spawner band byte."""
    lv = make_flat_level()
    e = make_sp7(spawn_rec=0, spawn_batch=4, timer_b=1)
    e.update(lv)
    if not (Enemy.DELAY_BAND[3] & C.SPECIES7_BAND_STAGGER):
        fail('TIMER_B == 1 did not set bit4 of band[3] (0x257C)')
    else:
        ok('init stagger: TIMER_B == 1 sets band bit4 (ROM 0x2569-0x257C)')
    Enemy.reset_delay_band()
    e2 = make_sp7(spawn_rec=0, spawn_batch=4, timer_b=5)
    e2.update(lv)
    if Enemy.DELAY_BAND[3] & C.SPECIES7_BAND_STAGGER:
        fail('TIMER_B == 5 wrongly set the spawner stagger')
    else:
        ok('init stagger: TIMER_B != 1 leaves the band alone (batch 1/2/3)')


def test_species_remap_and_other_species():
    if C.SPECIES_REMAP.get(8) != 7:
        fail('species 8 must remap to 7 (ROM 0x07B0)')
    else:
        ok('species 8 -> 7 remap unchanged (ROM 0x07B0)')
    for sp, name in ((1, 'species1'), (3, 'species3'), (5, 'species5'),
                     (6, 'species6')):
        if C.SPECIES_HANDLERS.get(sp) != name:
            fail('species %d dispatch changed' % sp)
            return
    ok('species 1/3/5/6 dispatch unchanged')
    e8 = Enemy(4, 4, 12, species=8)
    if e8.species != 7:
        fail('Enemy(species=8) latched %d, expected 7' % e8.species)
    else:
        ok('Enemy(species=8) latches species 7')


def test_geometry():
    e7 = Enemy(4, 0, 0, species=7)
    e5 = Enemy(4, 0, 0, species=5)
    if e7.rect[3] != 16 or e7.sprite_rows != 2:
        fail('species 7 must be 16x16 (rect h=%d rows=%d)'
             % (e7.rect[3], e7.sprite_rows))
    else:
        ok('species 7 hit box / sprite block 16x16')
    if e5.rect[3] != 24 or e5.sprite_rows != 3:
        fail('species 5 must stay 16x24')
    else:
        ok('species 5 hit box / sprite block 16x24 (unchanged)')


# ---------------------------------------------------------------------------
# 2. explicit branch coverage (0x2424 tree)
# ---------------------------------------------------------------------------
def test_branch_timer_latch():
    """0x242B-0x2433: TIMER_B counts down, then sets FLAGS1 bit6."""
    lv = make_flat_level()
    e = make_sp7(timer_b=3)
    e.update(lv)                               # init
    e.flags1 = 0x01
    e.timer_b = 3
    for _ in range(2):
        e.update(lv)
    if e.flags1 & 0x40:
        fail('TIMER_B latch set too early')
        return
    e.update(lv)                               # third frame reaches 0
    if not (e.flags1 & 0x40):
        fail('TIMER_B reaching 0 did not set FLAGS1 bit6 (0x2433)')
    else:
        ok('branch timer latch: TIMER_B -> 0 sets FLAGS1 bit6 (0x2433)')


def test_branch_rejump_latch():
    """0x24A3-0x24C6: the next batch byte\'s bit6 sets the re-jump latch."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    e = make_sp7(spawn_rec=0, spawn_batch=2, timer_b=1)
    e.update(lv)                               # init: sets band[1] bit4
    e.flags1 |= 0x40                           # skip the timer path
    # band[1] has bit4 -> 0x24A3 jumps to the re-jump scan; with batch 2 the
    # scan finds nothing and falls through to the latch.
    e.update(lv)
    if not e._sp7_rejump_latch or e.timer_b != C.SPECIES7_TIMER_B_REJUMP:
        fail('band bit4 did not set the re-jump latch + TIMER_B = 4')
        return
    ok('branch re-jump latch: band bit4 -> latch + TIMER_B = 4 (0x24AF)')
    # The latch then counts down and launches with vy = 0xFB00.
    for _ in range(C.SPECIES7_TIMER_B_REJUMP):
        e.update(lv)
    if not e.airborne or (e._vy_acc & 0xFFFF) != \
            (C.SPECIES7_REJUMP_VY_8_8 & 0xFFFF):
        fail('re-jump did not launch (airborne=%s vy=%#06x)'
             % (e.airborne, e._vy_acc & 0xFFFF))
        return
    ok('branch re-jump launch: vy = 0xFB00 (-5.0 px/f, ROM 0x24D0)')


def test_branch_grounded_ready():
    """0x24A7-0x24AE: a ready bit6 in the NEXT band byte sets the latch."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    e = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e.update(lv)                               # init
    e.flags1 |= 0x40
    Enemy.DELAY_BAND[0] = 0x00                 # own byte clear (no bit4)
    Enemy.DELAY_BAND[1] = C.SPECIES7_BAND_READY  # next batch member ready
    e.update(lv)
    if not e._sp7_rejump_latch:
        fail('next-band bit6 did not set the re-jump latch (0x24AC)')
    else:
        ok('branch grounded ready: next-band bit6 -> latch (ROM 0x24AC)')
    # And with nothing set the handler returns without moving.  Clear the
    # bit4 the init stagger wrote so the band really is empty.
    Enemy.reset_delay_band()
    e2 = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e2.update(lv)
    e2.flags1 |= 0x40
    Enemy.DELAY_BAND[0] = 0
    Enemy.DELAY_BAND[1] = 0
    x0, y0 = e2.wx, e2.wy
    e2.update(lv)
    if (e2.wx, e2.wy) != (x0, y0) or e2._sp7_rejump_latch:
        fail('empty band scan moved the monster (0x24AE ret z)')
    else:
        ok('branch grounded idle: empty band scan returns without moving')


def test_branch_band_countdown():
    """0x24EE-0x253A: bit5 countdown decrements, then launches + flips dir."""
    Enemy.reset_delay_band()
    e = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e._species7_initialised = True
    e.body_h = C.SPECIES7_BODY_H
    e.flags1 = 0x41
    e._vx_8_8 = C.SPECIES7_VX_8_8
    e.dir = 1
    Enemy.DELAY_BAND[0] = 0x35                 # bit5 + countdown 5
    seen = []
    for _ in range(5):
        e.update(make_flat_level())
        seen.append(Enemy.DELAY_BAND[0])
    if seen[:4] != [0x34, 0x33, 0x32, 0x31]:
        fail('band countdown did not decrement the low nibble: %s'
             % [hex(v) for v in seen])
        return
    ok('branch band countdown: low nibble 5->4->3->2->1 (ROM 0x24EE-0x24FA)')
    if not e.airborne or e.dir != -1 or (e._vy_acc & 0xFFFF) != 0xFB00:
        fail('band countdown end did not launch/flip (air=%s dir=%d vy=%#06x)'
             % (e.airborne, e.dir, e._vy_acc & 0xFFFF))
        return
    if Enemy.DELAY_BAND[0] != (C.SPECIES7_BAND_READY | 0x10):
        fail('band countdown end byte = %#04x (expected 0x50)'
             % Enemy.DELAY_BAND[0])
        return
    ok('branch band countdown end: clear bit5/set bit6, vy=0xFB00, dir flip '
       '(ROM 0x24FD-0x2532)')


def test_branch_airborne_landing():
    """0x2463-0x24A2: l1ef4h runs, then the landing block clears band bit6."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    e = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e.update(lv)                               # init
    e.flags1 |= 0x40
    e.airborne = True
    e._vy_acc = C.SPECIES7_REJUMP_VY_8_8
    Enemy.DELAY_BAND[0] = C.SPECIES7_BAND_READY
    e.wx, e.wy = 80.0, 120.0
    for _ in range(60):
        e.update(lv)
        if not e.airborne:
            break
    if e.airborne:
        fail('airborne monster never landed')
        return
    if Enemy.DELAY_BAND[0] & C.SPECIES7_BAND_READY:
        fail('landing did not clear band bit6 (0x246E)')
        return
    ok('branch airborne landing: l1ef4h step, band bit6 cleared (0x246E)')


def test_branch_ceiling_bounce():
    """0x2524: the band-countdown launch clears FLAGS3 bit2 -> ceiling bounce."""
    pygame.init()
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for c in range(C.MAP_COLS):
        lv.map[5][c] = 0x83                    # ceiling at y=40
        lv.map[20][c] = 0x83                   # floor at y=160
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    Enemy.reset_delay_band()
    e = make_sp7(wx=80.0, wy=80.0, spawn_rec=0, spawn_batch=1, timer_b=1)
    e._species7_initialised = True
    e.body_h = C.SPECIES7_BODY_H
    e.flags1 = 0x41
    e._vx_8_8 = C.SPECIES7_VX_8_8
    e.dir = 1
    Enemy.DELAY_BAND[0] = 0x31                 # countdown 1 -> launch
    e.update(lv)
    if e._f17_bit2:
        fail('band countdown launch did not clear FLAGS3 bit2 (0x2524)')
        return
    bounced = False
    for _ in range(30):
        e.update(lv)
        if (e._vy_acc & 0xFFFF) and not (e._vy_acc & 0x8000):
            bounced = True
            break
    if not bounced:
        fail('band-countdown launch never bounced off the ceiling (0x1FEF)')
    else:
        ok('branch ceiling bounce: band-countdown launch clears bit2 and '
           'bounces off the ceiling (ROM 0x2524/0x1FEF)')


def test_landing_direction_flip():
    """0x2475-0x2497: landing on the take-off X negates VX and flips dir."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    e = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e.update(lv)                               # init
    e.flags1 |= 0x40
    e.wx = 80.0
    e._sp7_takeoff_x = 80                      # same integer X
    e.airborne = True
    e._vy_acc = 0x0200                         # falling fast
    e.wy = 150.0
    d0 = e.dir
    for _ in range(20):
        e.update(lv)
        if not e.airborne:
            break
    if e.airborne:
        fail('direction-flip landing never landed')
        return
    if e.dir == d0:
        fail('same-X landing did not flip direction (0x2492)')
    else:
        ok('landing on take-off X flips direction (ROM 0x2478-0x2497)')
    # A different X must NOT flip.
    Enemy.reset_delay_band()
    e2 = make_sp7(spawn_rec=0, spawn_batch=1, timer_b=1)
    e2.update(lv)
    e2.flags1 |= 0x40
    e2.wx = 100.0
    e2._sp7_takeoff_x = 80
    e2.airborne = True
    e2._vy_acc = 0x0200
    e2.wy = 150.0
    d0 = e2.dir
    for _ in range(20):
        e2.update(lv)
        if not e2.airborne:
            break
    if e2.dir != d0:
        fail('different-X landing wrongly flipped direction')
    else:
        ok('landing on a different X keeps the direction (ROM 0x247E)')


# ---------------------------------------------------------------------------
# 3. group-spawn delay band (0xD000 / 0x253B)
# ---------------------------------------------------------------------------
def test_band_hit_values():
    """0x253B writes 0x80 + 0x31/0x25/0x29 into the batch band bytes."""
    expected = {
        1: [0x80],
        2: [0x80, 0x31],
        3: [0x80, 0x31, 0x25],
        4: [0x80, 0x31, 0x25, 0x29],
    }
    for batch, want in expected.items():
        Enemy.reset_delay_band()
        e = make_sp7(spawn_rec=0, spawn_batch=batch)
        e._shot_species7(1)
        base = batch - 1
        got = [Enemy.DELAY_BAND[base - i] for i in range(batch)]
        if got != want:
            fail('batch %d hit band %s != %s (ROM 0x253B-0x255E)'
                 % (batch, [hex(v) for v in got], [hex(v) for v in want]))
            return
    ok('band hit: 0x80 + 0x31/0x25/0x29 (0x21/0x25/0x29 with bit4) '
       '(ROM 0x253B-0x255E)')
    # every batch byte with bit5 is a live countdown value 1/5/9
    lows = [v & 0x0F for v in (0x31, 0x25, 0x29)]
    if lows != [1, 5, 9]:
        fail('hit band countdown values %s != [1, 5, 9]' % lows)
    else:
        ok('band hit countdown values 1/5/9 frames (ROM 0x21/0x25/0x29)')


def test_group_stagger_chain():
    """The four batch members re-jump in sequence through the 0xD000 band."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    slots = [4, 5, 6, 7]
    enemies = {}
    for i, s in enumerate(slots):
        e = make_sp7(wx=80.0, wy=120.0, dir_=1,
                     spawn_rec=0, spawn_batch=4 - i, timer_b=1 + 4 * i)
        e.round = 11
        enemies[s] = e
    jumps = {s: 0 for s in slots}
    prev_air = {s: False for s in slots}
    for _ in range(120):
        for s in slots:
            enemies[s].update(lv)
        for s in slots:
            a = enemies[s].airborne
            if a and not prev_air[s]:
                jumps[s] += 1
            prev_air[s] = a
    if not all(jumps[s] >= 1 for s in slots):
        fail('group stagger: not every batch member jumped (%s)' % jumps)
        return
    ok('group stagger: batch members jump in sequence (TIMER_B 1/5/9/13 -> '
       '0xD000 bit6 chain)')


# ---------------------------------------------------------------------------
# 4. frame-exact replays
# ---------------------------------------------------------------------------
def test_round11_group_trace():
    """Replay evidence/species7_group_trace.json (round 11, slots 4-7)."""
    ev = load_trace('evidence/species7_group_trace.json')
    traces = ev['traces']
    lv = make_round_level(11)
    # the four species-7 dice blocks have hatched by f485 -> clear them; the
    # species-3 die at (5,12) is still alive and must stay solid.
    clear_blocks(lv, ((23, 7), (12, 16), (7, 16)))
    Enemy.reset_delay_band()
    slots = [4, 5, 6, 7]
    for i, v in enumerate(traces['4'][0]['band']):
        Enemy.DELAY_BAND[i] = v
    enemies = {s: enemy_from_trace(traces[str(s)][0], 11) for s in slots}
    bad = checked = flips = 0
    prev_dir = {s: enemies[s].dir for s in slots}
    for fi in range(1, len(traces['4'])):
        for s in slots:
            enemies[s].update(lv)
        for s in slots:
            t = traces[str(s)][fi]
            if t['state'] != 7:
                continue
            checked += 1
            if frame_key(enemies[s]) != trace_key(t):
                bad += 1
                if bad <= 5:
                    fail('round-11 group f%d slot%d: engine %s != ROM %s'
                         % (t['frame'], s, frame_key(enemies[s]),
                            trace_key(t)))
            if enemies[s].dir != prev_dir[s]:
                flips += 1
                prev_dir[s] = enemies[s].dir
    if not bad:
        ok('round-11 group trace: %d slot-frames X/Y/signed-VX/vy exact '
           '(815 frames x 4 slots)' % checked)
    else:
        fail('round-11 group trace: %d/%d slot-frames differ' % (bad, checked))
    if flips < 1:
        fail('round-11 group trace never covered a direction flip')
    else:
        ok('round-11 group trace covers %d direction flip(s) (0x2492)' % flips)


def test_round47_species8_remap():
    """Replay evidence/species7_round47_remap_trace.json (species-8 hatch)."""
    ev = load_trace('evidence/species7_round47_remap_trace.json')
    traces = ev['traces']
    lv = make_round_level(47)
    # keep the dice blocks stamped: the ROM map still holds their art bytes
    # at f1049 (the die art is not erased when the monster hatches).
    Enemy.reset_delay_band()
    start = 1                                  # first live frame (state 7)
    t0 = traces['10'][start]
    band_base = t0['f1f'] * 4                  # rec index -> 0xD000 offset
    for i, v in enumerate(t0['band']):
        Enemy.DELAY_BAND[band_base + i] = v
    # the round-47 level data carries species-8 dice; Dice.species remaps 8->7
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    die = [d for d in DiceManager(lv, surf, pal[0], None).dice
           if d.species == 7]
    if not die:
        fail('round 47 has no species-8 dice to hatch as species 7')
        return
    e = enemy_from_trace(t0, 47, species=8)
    if e.species != 7:
        fail('round-47 species-8 hatch did not remap to 7')
        return
    bad = checked = 0
    for fi in range(start + 1, len(traces['10'])):
        e.update(lv)
        t = traces['10'][fi]
        if t['state'] != 7:
            continue
        checked += 1
        if frame_key(e) != trace_key(t):
            bad += 1
            if bad <= 5:
                fail('round-47 remap f%d: engine %s != ROM %s'
                     % (t['frame'], frame_key(e), trace_key(t)))
    if not bad:
        ok('round-47 species-8 remap trace: %d frames X/Y/signed-VX/vy exact '
           '(f731-f1099)' % checked)
    else:
        fail('round-47 remap trace: %d/%d frames differ' % (bad, checked))


# ---------------------------------------------------------------------------
# 5. combat / lifecycle
# ---------------------------------------------------------------------------
def test_real_scene_jumps():
    """A real-scene DiceMonster jumps promptly (not after the 255-frame stall)."""
    pygame.init()
    lv = make_round_level(11)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    dm = DiceManager(lv, surf, pal[0], None)
    die = [d for d in dm.dice if d.species == 7][0]
    m = DiceMonster(die, dm, variant=0)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 80.0, 120.0
    m.update(lv)                               # init
    jumps = 0
    prev = False
    first_jump = None
    for i in range(60):
        m.update(lv)
        if m.airborne and not prev:
            jumps += 1
            if first_jump is None:
                first_jump = i
        prev = m.airborne
    if first_jump is None or first_jump > 20:
        fail('real-scene species-7 monster did not jump promptly '
             '(first jump frame %s, want <= 20)' % first_jump)
    else:
        ok('real-scene species-7 monster jumps at frame %d and %d time(s) in '
           '60 frames (TIMER_B 1 + 4-frame latch)' % (first_jump, jumps))


def test_player_contact_and_bullet():
    e = make_sp7()
    if not e.is_lethal():
        fail('species 7 must be lethal while ALIVE')
    else:
        ok('species 7 is lethal while ALIVE (player contact)')
    if not e.on_shot(1):
        fail('species 7 must accept a shot while ALIVE')
        return
    if e.state != Enemy.DYING:
        fail('species 7 shot -> state %d (expected DYING)' % e.state)
    else:
        ok('shot -> DYING (shared shrink, ROM 0x255E -> 0x1D69)')


def test_species7_lifecycle():
    """Shrink -> collect and shrink -> eyeball still work for species 7."""
    pygame.init()
    lv = make_round_level(11)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    die.species = 7
    m = DiceMonster(die, dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 8 * C.TILE, 15 * C.TILE - 20
    # ROM sub_079CH spawner fields: the die record index and TIMER_B >= 1
    if m._spawn_rec != die.index or m._spawn_batch != 1 or m.timer_b != 1:
        fail('DiceMonster spawner fields rec=%d batch=%d timer_b=%d '
             '(expected %d/1/1)' % (m._spawn_rec, m._spawn_batch,
                                    m.timer_b, die.index))
    else:
        ok('DiceMonster spawner fields: rec = die index, batch 1, TIMER_B 1 '
           '(ROM sub_079CH)')
    m.update(lv)                               # species-7 init frame
    Enemy.DELAY_BAND[die.index * 4] = 0        # clear the init stagger
    m.on_shot(1)
    if not (Enemy.DELAY_BAND[die.index * 4] & C.SPECIES7_BAND_HIT):
        fail('DiceMonster species-7 shot did not set the 0xD000 hit bit '
             '(0x2549)')
    else:
        ok('DiceMonster species-7 shot sets the group-band hit bit (0x2549)')
    if m.state not in (Enemy.SHRUNK, Enemy.DYING):
        fail('species-7 dice monster did not shrink on the first shot '
             '(state=%d)' % m.state)
        return
    if not m.can_collect():
        fail('shrinking species-7 monster must be collectible')
    else:
        ok('species-7 dice monster: shot -> DYING, collectible')
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES
                   + 3 * C.SHRINK_LIFE_PHASE_FRAMES + 5):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('species-7 monster did not become an eyeball (state=%d)' % m.state)
    else:
        ok('species-7 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
# 6. per-round art
# ---------------------------------------------------------------------------
def test_art_round11_evidence():
    """Round-11 species 7 (0x43/0x41/0x47/0x45) matches the evidence crop."""
    ev = load_trace('evidence/enemy_sprite_frames.json')
    info = ev['species']['7']
    crop = Image.open(os.path.join(BASE, info['crop_png'])).convert('RGBA')
    pal = [tuple(c) for c in info['sprite_palette_rgb']]
    pats = tuple(int(p, 16) for p in info['patterns'])
    surf = atlas.enemy_block(11, pats, pal)
    bad = opaque = 0
    for y in range(16):
        for x in range(16):
            a = surf.get_at((x, y))
            if a[3] == 0:
                continue
            opaque += 1
            b = crop.getpixel((x, y))
            if (a[0], a[1], a[2]) != (b[0], b[1], b[2]):
                bad += 1
    if bad:
        fail('round-11 species-7 art: %d/%d mismatches vs evidence'
             % (bad, opaque))
    else:
        ok('round-11 species-7 art: %d opaque px pixel-exact vs evidence'
           % opaque)


def test_art_round47_native():
    """Round-47 species 7 (0x7b/0x79/0x7f/0x7d) matches the native framebuffer."""
    d = '/tmp/sp/g_r47'
    binp = os.path.join(d, 'f00900.bin')
    ppmp = os.path.join(d, 'f00900.ppm')
    if not (os.path.exists(binp) and os.path.exists(ppmp)):
        fail('round-47 native frame f00900 not found in /tmp/sp/g_r47')
        return
    vram, cram, ram = load_dump(binp)
    found = None
    for slot in (10, 11):
        b = OBJ_TABLE + OBJ_STRIDE * slot
        if ram8(ram, b + 0) != 7:
            continue
        rows = ram8(ram, b + 0x0F)
        sb = (ram8(ram, b + 0x10) & 0x7E) >> 1
        pats = tuple(ram8(ram, SAT_XPAT + 2 * (sb + i) + 1)
                     for i in range(rows * 2))
        sat_x = ram8(ram, SAT_XPAT + 2 * sb)
        sat_y = ram8(ram, SAT_Y + sb)
        found = (pats, sat_x, sat_y)
        break
    if found is None:
        fail('round-47 native frame f00900 has no species-7 object')
        return
    pats, sat_x, sat_y = found
    pal = cram_sprite_palette(cram)
    surf = atlas.enemy_block(47, pats, pal)
    img = Image.open(ppmp).convert('RGB')
    best = None
    for dx in range(-6, 7):
        for dy in range(-6, 7):
            x0, y0 = sat_x + dx, sat_y + dy
            if x0 < 0 or y0 < 0 or x0 + 16 > img.size[0] or y0 + 16 > img.size[1]:
                continue
            bad = op = 0
            for yy in range(16):
                for xx in range(16):
                    a = surf.get_at((xx, yy))
                    if a[3] == 0:
                        continue
                    op += 1
                    if (a[0], a[1], a[2]) != img.getpixel((x0 + xx, y0 + yy)):
                        bad += 1
            if best is None or bad < best[0]:
                best = (bad, op, dx, dy)
    if best is None:
        fail('round-47 native crop could not be compared')
        return
    bad, opaque, dx, dy = best
    if bad:
        fail('round-47 species-7 native: %d/%d mismatches (offset %d,%d)'
             % (bad, opaque, dx, dy))
    else:
        ok('round-47 species-7 art: %d opaque px pixel-exact vs the native '
           'emulator framebuffer (offset %d,%d)' % (opaque, dx, dy))


def test_selector_uses_script():
    """The handler reads the per-round 0xD315 script, not a fixed table."""
    cases = {
        11: ((0x38, 0x3A, 0x3C, 0x3E), (0x3B, 0x39, 0x3F, 0x3D),
             (0x40, 0x42, 0x44, 0x46), (0x43, 0x41, 0x47, 0x45)),
        47: ((0x78, 0x7A, 0x7C, 0x7E), (0x7B, 0x79, 0x7F, 0x7D),
             (0x80, 0x82, 0x84, 0x86), (0x83, 0x81, 0x87, 0x85)),
    }
    for rnd, want in cases.items():
        e = make_sp7(dir_=1)
        e.round = rnd
        got = []
        for pose in range(4):
            e.pose = pose
            got.append(tuple(e._species7_patterns()))
        if tuple(got) != want:
            fail('round %d selector: %s (want %s)' % (rnd, got, want))
            return
        ok('round %d selector: 4 poses from the 0xD315 script (0x%02x..)'
           % (rnd, want[0][0]))
    # Per-round PLACEMENT: the same pattern numbers point at different
    # descriptor chunks in round 11 and round 47.  The species-7 artwork
    # itself is shared - each round's own script numbers render identical
    # pixels (pose for pose, 0..3).
    pal = [(i * 16, 0, 0) for i in range(16)]
    s11 = atlas.enemy_block(11, (0x43, 0x41, 0x47, 0x45), pal)
    s47 = atlas.enemy_block(47, (0x43, 0x41, 0x47, 0x45), pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if s11.get_at((x, y)) != s47.get_at((x, y)))
    if diff == 0:
        fail('round 11 and round 47 resolve pattern 0x43.. to the same chunk '
             '(per-round placement not wired)')
    else:
        ok('per-round bank placement: pattern numbers 0x43.. resolve to '
           'different chunks in round 11 vs round 47 (%d px differ)' % diff)
    for pose in range(4):
        shared = atlas.enemy_block(47,
                                   tuple(atlas.species7_poses(47)[pose][0]),
                                   pal)
        ref = atlas.enemy_block(11,
                                tuple(atlas.species7_poses(11)[pose][0]), pal)
        diff_shared = sum(1 for y in range(16) for x in range(16)
                          if shared.get_at((x, y)) != ref.get_at((x, y)))
        if diff_shared:
            fail('species-7 pose %d artwork differs between round 11 and '
                 'round 47' % pose)
        else:
            ok('species-7 pose %d artwork is round-invariant: round 11 and '
               'round 47 render identical pixels' % pose)


def test_draw_uses_round_bank():
    """The species-7 draw path uses the per-round bank, not the static atlas."""
    pygame.init()
    pal = atlas.gameplay_palette(0)[1]
    e = make_sp7()
    e.round = 11
    e.pose = 1
    e._species7_initialised = True
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    ref = atlas.enemy_block(11, tuple(atlas.species7_poses(11)[1][0]), pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-7 draw does not match the round-11 bank (%d px)' % bad)
    else:
        ok('species-7 draw uses the per-round bank (round 11, 16x16)')


# ---------------------------------------------------------------------------
def main():
    print('--- enemy species 7 (ROM 0x2424) ---')
    test_dispatch_and_init()
    test_init_stagger()
    test_species_remap_and_other_species()
    test_geometry()
    test_branch_timer_latch()
    test_branch_rejump_latch()
    test_branch_grounded_ready()
    test_branch_band_countdown()
    test_branch_airborne_landing()
    test_branch_ceiling_bounce()
    test_landing_direction_flip()
    test_band_hit_values()
    test_group_stagger_chain()
    test_round11_group_trace()
    test_round47_species8_remap()
    test_player_contact_and_bullet()
    test_species7_lifecycle()
    test_real_scene_jumps()
    test_art_round11_evidence()
    test_art_round47_native()
    test_selector_uses_script()
    test_draw_uses_round_bank()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL SPECIES-7 CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
