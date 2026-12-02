#!/usr/bin/env python3
"""Species-6 enemy handler tests (ROM 0x2285).

Covers:
  * dispatch: species 6 reaches its own handler (0x2285), not the species-5
    fallback (anti-fallback assertion);
  * first-entry init (0x233F): body_h 0x10, VX +-0x0140 (1.25 px/f), script
    0xD2CC, anim mode 7;
  * continuous arc/bounce: hop vy 0xFD00, gravity 0x30, 1,1,1,2 dx pattern,
    the 6-frame stuck counter switching to the 0xFB00 hop;
  * group-spawn delay band (0xD000, 0x2326): values 1/5/9/13 and the
    decrement path;
  * player contact, bullet -> shrink, shrink -> eyeball lifecycle;
  * 16x16 geometry and per-round VRAM placement: round 2 pixel-exact against
    the evidence crop, round 24 pixel-exact against the native emulator
    framebuffer, and round 2 vs round 24 placement isolation (the shared
    species-6 artwork resolves at different VRAM numbers per round);
  * species 8 still remaps to 7, species 3/5 dispatch unchanged.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species_6.py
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


def make_sp6(wx=80.0, wy=120.0, dir_=1, rng=None, spawn_rec=0, spawn_batch=1):
    Enemy.reset_delay_band()
    e = Enemy(4, 4, 12, variant=0, species=6, rng=rng or FixedRng(1))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir_
    e.round = 1
    e._spawn_rec = spawn_rec
    e._spawn_batch = spawn_batch
    return e


def make_round_level(round_no):
    """Level(round_no) with its dice blocks stamped (the emulator collision map)."""
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)
    return lv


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


def find_species6_frame(round_no, frame_name):
    """(pats, sat_x, sat_y, pal, ppm_path) for a species-6 object, or None."""
    d = '/tmp/sp/g_r%d' % round_no
    binp = os.path.join(d, frame_name + '.bin')
    ppmp = os.path.join(d, frame_name + '.ppm')
    if not (os.path.exists(binp) and os.path.exists(ppmp)):
        return None
    vram, cram, ram = load_dump(binp)
    for slot in range(4, 12):
        b = OBJ_TABLE + OBJ_STRIDE * slot
        if ram8(ram, b + 0) != 6 or ram8(ram, b + 0x11) != 6:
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
    """Species 6 must reach its own handler and run the 0x233F init."""
    if C.SPECIES_HANDLERS.get(6) != 'species6':
        fail('species 6 not in SPECIES_HANDLERS (dispatch would fall back to 5)')
        return
    if C.SPECIES_HANDLERS.get(6) == C.SPECIES_HANDLERS.get(5):
        fail('species 6 and 5 share a handler')
        return
    ok('dispatch: species 6 -> %s (distinct from species 5 -> %s)'
       % (C.SPECIES_HANDLERS[6], C.SPECIES_HANDLERS[5]))
    # anti-fallback: the method must exist and differ from the species-5 body
    fn6 = getattr(Enemy, '_update_species6', None)
    fn5 = getattr(Enemy, '_update_species5', None)
    if fn6 is None:
        fail('Enemy._update_species6 missing')
        return
    if fn6 is fn5:
        fail('species 6 dispatches to the species-5 body')
        return
    ok('anti-fallback: Enemy._update_species6 is a distinct method')

    lv = make_flat_level()
    e = make_sp6()
    e.update(lv)                               # first frame = init
    if e._vx_8_8 != C.SPECIES6_VX_8_8 or e.body_h != C.SPECIES6_BODY_H:
        fail('species 6 init: vx=0x%04X body_h=0x%02X (expected 0x0140/0x10)'
             % (e._vx_8_8, e.body_h))
    else:
        ok('species 6 init: VX=+-0x0140, body_h=0x10 (ROM 0x233F/0x2355)')
    # direction selects the sign of the stored VX: the engine keeps the
    # magnitude and applies dir, so both dir=1 and dir=-1 give 0x0140.
    e2 = make_sp6(dir_=-1)
    e2.update(lv)
    if e2._vx_8_8 != C.SPECIES6_VX_8_8 or e2.dir != -1:
        fail('species 6 init dir=-1: vx=0x%04X dir=%d'
             % (e2._vx_8_8, e2.dir))
    else:
        ok('species 6 init dir=-1: VX=0x0140 magnitude, dir=-1 (ROM 0x235E/0x2362)')


def test_species_remap_and_other_species():
    if C.SPECIES_REMAP.get(8) != 7:
        fail('species 8 must remap to 7 (ROM 0x07B0), not 6')
    else:
        ok('species 8 -> 7 remap unchanged (ROM 0x07B0)')
    if C.SPECIES_HANDLERS.get(3) != 'species3' or \
            C.SPECIES_HANDLERS.get(5) != 'species5':
        fail('species 3/5 dispatch changed')
    else:
        ok('species 3/5 dispatch unchanged')
    e8 = Enemy(4, 4, 12, species=8)
    if e8.species != 7:
        fail('Enemy(species=8) latched %d, expected 7' % e8.species)
    else:
        ok('Enemy(species=8) still latches species 7')


def test_geometry():
    e6 = Enemy(4, 0, 0, species=6)
    e5 = Enemy(4, 0, 0, species=5)
    if e6.rect[3] != 16 or e6.sprite_rows != 2:
        fail('species 6 must be 16x16 (rect h=%d rows=%d)'
             % (e6.rect[3], e6.sprite_rows))
    else:
        ok('species 6 hit box / sprite block 16x16')
    if e5.rect[3] != 24 or e5.sprite_rows != 3:
        fail('species 5 must stay 16x24')
    else:
        ok('species 5 hit box / sprite block 16x24 (unchanged)')


# ---------------------------------------------------------------------------
# 2. continuous arc/bounce behaviour
# ---------------------------------------------------------------------------
def test_arc_and_hop():
    """The 0x22C0 hop sets vy 0xFD00 and the arc rises/falls under 0x30 gravity."""
    lv = make_flat_level()
    e = make_sp6()
    e.update(lv)                               # init frame
    e.update(lv)                               # first hop
    if not e.airborne or (e._vy_acc & 0xFFFF) != (C.SPECIES6_HOP_VY_8_8 & 0xFFFF):
        fail('first hop: airborne=%s vy=0x%04X (expected vy=0x%04X)'
             % (e.airborne, e._vy_acc & 0xFFFF, C.SPECIES6_HOP_VY_8_8 & 0xFFFF))
        return
    ok('first hop: airborne, vy=0xFD00 (-3.0 px/f, ROM 0x22E2)')
    # gravity: vy += 0x30 per frame, rise then fall
    vy = e._vy_acc & 0xFFFF
    min_y = e.wy
    max_y = e.wy
    for _ in range(40):
        e.update(lv)
        min_y = min(min_y, e.wy)
        max_y = max(max_y, e.wy)
    if (e._vy_acc & 0xFFFF) == vy:
        fail('arc: vy never changed under gravity')
        return
    if max_y - min_y < 8:
        fail('arc: only %d px of vertical travel (not an arc)' % (max_y - min_y))
        return
    ok('arc: %d px peak-to-trough under 0x30 gravity (ROM l1ef4h)' % (max_y - min_y))


def test_dx_pattern():
    """VX 0x0140 must reproduce the 1,1,1,2 dx pattern (1.25 px/f)."""
    lv = make_flat_level()
    e = make_sp6(wx=80.0, wy=120.0)
    xs = []
    for _ in range(20):
        e.update(lv)
        xs.append(int(e.wx))
    deltas = [xs[i + 1] - xs[i] for i in range(len(xs) - 1)]
    # the exact phase may start anywhere; require the multiset over 4 frames
    window = deltas[2:14]
    if sorted(set(window)) != [1, 2] or window.count(2) * 4 != len(window):
        fail('dx pattern %s is not the ROM 1,1,1,2 (1.25 px/f)' % window)
        return
    ok('dx pattern %s = 1,1,1,2 (VX 0x0140 = 1.25 px/f)' % window)


def test_stuck_counter_big_hop():
    """The 0x22C0 stuck counter switches the hop vy to 0xFB00 after 6 frames."""
    lv = make_flat_level()
    e = make_sp6(wx=80.0, wy=120.0)
    e.update(lv)                               # init
    # Force the grounded path repeatedly with Y unchanged: freeze the
    # position between updates so y0 == _ground_y every frame.
    e._ground_y = int(e.wy)
    e._hop_counter = 0
    e.airborne = False
    e.flags1 |= 0x40
    seen_big = False
    for _ in range(8):
        e.wy = float(e._ground_y)
        e.airborne = False
        e._species6_hop()
        if (e._vy_acc & 0xFFFF) == (C.SPECIES6_HOP_VY_STUCK_8_8 & 0xFFFF):
            seen_big = True
            break
    if not seen_big:
        fail('stuck counter never reached the 0xFB00 big hop')
    else:
        ok('stuck counter: 6 unchanged-Y frames -> hop vy 0xFB00 (ROM 0x22D1/0x22D9)')


def test_wall_bounce():
    """A solid leading-edge cell flips the direction (0x22F4-0x2304).

    The engine stores VX as a magnitude and applies ``dir`` for the sign, so
    the ROM's ``neg vx`` at 0x2311 is the ``dir`` flip here; the magnitude
    stays 0x0140.
    """
    pygame.init()
    lv = make_flat_level()
    # wall at column 20, rows 0..19 (y 0..159)
    for r in range(20):
        lv.map[r][20] = 0x83
    e = make_sp6(wx=100.0, wy=120.0, dir_=1)
    e.update(lv)                               # init
    e.update(lv)                               # hop
    d0 = e.dir
    vx0 = e._vx_8_8
    flipped = False
    for _ in range(80):
        e.update(lv)
        if e.dir != d0:
            flipped = True
            break
    if not flipped:
        fail('wall bounce: direction never flipped at a solid leading edge')
    elif e._vx_8_8 != vx0:
        fail('wall bounce: VX magnitude changed 0x%04X -> 0x%04X'
             % (vx0 & 0xFFFF, e._vx_8_8 & 0xFFFF))
    elif e.pose != (1 if e.dir > 0 else 0):
        fail('wall bounce: pose %d does not match dir %d' % (e.pose, e.dir))
    else:
        ok('wall bounce: dir flips, VX magnitude stays 0x0140, pose follows '
           '(ROM 0x22F8/0x22FF/0x2311)')


# ---------------------------------------------------------------------------
# 2b. frame-exact replay of a real round-2 trace
# ---------------------------------------------------------------------------
def test_round2_trace():
    """Replay evidence/species6_trace.json (round 2, slot 4, f487..f720).

    The trace starts on the pre-init frame (VX still 0x0100, vy the emerge
    leftover 0x0150); the engine's first update produces f488.  EVERY frame to
    the end (f720) must match X, Y, the 8.8 vy and the signed vx (the engine
    keeps |vx| in _vx_8_8 and the sign in dir, so vx = _vx_8_8 * dir).  This
    now covers the five mid-air direction flips (f596/617/638/667/668) that the
    old test stopped before, which exercise l1ef4h's rising-bounce branch
    (l1fcc/l1fef) that the shared flight model used to skip.
    """
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'species6_trace.json')))
    trace = ev['frames']
    lv = make_round_level(2)
    e = Enemy(4, 4, 5, variant=0, species=6)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx = float(trace[0]['x'])
    e.wy = float(trace[0]['y'])
    e.round = 2
    e._vy_acc = trace[0]['vy']
    bad = 0
    checked = 0
    flips = 0
    prev_sign = -1 if trace[0]['vx'] & 0x8000 else 1
    for i in range(1, len(trace)):
        e.update(lv)
        t = trace[i]
        sign = -1 if t['vx'] & 0x8000 else 1
        if sign != prev_sign and (t['f17'] & 0x80):
            flips += 1
        prev_sign = sign
        got = (int(e.wx), int(e.wy), (e._vx_8_8 * e.dir) & 0xFFFF,
               e._vy_acc & 0xFFFF)
        exp = (t['x'], t['y'], t['vx'], t['vy'])
        checked += 1
        if got != exp:
            bad += 1
            if bad <= 5:
                fail('round-2 trace f%d: engine %s != ROM %s'
                     % (t['frame'], got, exp))
    if not bad:
        ok('round-2 trace: %d frames X/Y/signed-VX/vy exact (f487..f720, '
           'past the first flip)' % checked)
    else:
        fail('round-2 trace: %d/%d frames differ' % (bad, checked))
    if flips < 5:
        fail('round-2 trace only covered %d mid-air direction flips (want 5)'
             % flips)
    else:
        ok('round-2 trace covers %d mid-air direction flips (l1fef bounce)'
           % flips)
    # Terrain contacts: species 6 stays airborne almost the whole trace
    # (232/234 frames), so its terrain contacts are the mid-air ledge bounces
    # (the 5 direction flips above) plus the single grounded->airborne hop
    # launch at f489.  Make sure the replay covered the launch transition.
    launches = 0
    for i in range(1, len(trace)):
        if not (trace[i - 1]['f17'] & 0x80) and (trace[i]['f17'] & 0x80):
            launches += 1
    if launches < 1:
        fail('round-2 trace never covered a grounded->airborne hop launch')
    else:
        ok('round-2 trace covers %d hop launch(es) + %d mid-air ledge '
           'bounces (terrain contacts)' % (launches, flips))


# ---------------------------------------------------------------------------
# 3. group-spawn delay band (0xD000 / 0x2326)
# ---------------------------------------------------------------------------
def test_delay_band_init():
    """0x2326 writes 1,5,9,13 into the 0xD000 band for a batch."""
    Enemy.reset_delay_band()
    e = make_sp6(spawn_rec=2, spawn_batch=4)
    e.active = True
    e.state = Enemy.ALIVE
    e._shot_species6(1)
    base = 2 * 4 + 4 - 1
    band = [Enemy.DELAY_BAND[base - i] for i in range(4)]
    if band != [1, 5, 9, 13]:
        fail('delay band init %s != [1, 5, 9, 13] (ROM 0x2334/0x2338)' % band)
        return
    ok('delay band init: 1,5,9,13 at 0xD000+rec*4+batch-1 (ROM 0x2326)')


def test_delay_band_stagger():
    """A non-zero band byte is decremented; the hop only starts at zero."""
    lv = make_flat_level()
    Enemy.reset_delay_band()
    e = make_sp6(spawn_rec=0, spawn_batch=1)
    e.update(lv)                               # init
    Enemy.DELAY_BAND[0] = 3                    # 3-frame stagger
    e.airborne = False
    e._ground_y = 0                            # force the "Y changed" path
    hops = []
    for _ in range(6):
        e.update(lv)
        hops.append(e.airborne)
    # the band must have been consumed and the enemy must be hopping
    if Enemy.DELAY_BAND[0] != 0:
        fail('delay band not consumed (still %d)' % Enemy.DELAY_BAND[0])
    elif not any(hops):
        fail('delay band stagger never started the hop')
    else:
        ok('delay band stagger: byte decremented to 0 then hop begins (0x231A)')


# ---------------------------------------------------------------------------
# 4. combat / lifecycle
# ---------------------------------------------------------------------------
def test_player_contact_and_bullet():
    """A live species-6 monster is lethal and a shot shrinks it on hit 1."""
    e = make_sp6()
    if not e.is_lethal():
        fail('species 6 must be lethal while ALIVE')
    else:
        ok('species 6 is lethal while ALIVE (player contact)')
    if not e.on_shot(1):
        fail('species 6 must accept a shot while ALIVE')
        return
    if e.state != Enemy.DYING:
        fail('species 6 shot -> state %d (expected DYING)' % e.state)
    else:
        ok('shot 1 -> DYING (shared shrink, ROM 0x233C -> 0x1D69)')


def test_species6_lifecycle():
    """Shrink -> collect and shrink -> eyeball still work for species 6."""
    pygame.init()
    lv = make_round_level(2)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    die.species = 6
    m = DiceMonster(die, dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 8 * C.TILE, 15 * C.TILE - 20
    m.update(lv)                               # species-6 init frame
    m.on_shot(1)
    if m.state not in (Enemy.SHRUNK, Enemy.DYING):
        fail('species-6 dice monster did not shrink on the first shot '
             '(state=%d)' % m.state)
        return
    if not m.can_collect():
        fail('shrinking species-6 monster must be collectible')
    else:
        ok('species-6 dice monster: shot -> DYING, collectible')
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES + 3 * C.SHRINK_LIFE_PHASE_FRAMES + 5):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('species-6 monster did not become an eyeball (state=%d)' % m.state)
    else:
        ok('species-6 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
# 5. per-round art
# ---------------------------------------------------------------------------
def test_art_round2_evidence():
    """Round-2 species 6 (0x38/0x3A/0x3C/0x3E) matches the evidence crop."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    info = ev['species']['6']
    crop = pygame.image.load(os.path.join(BASE, info['crop_png']))
    pal = [tuple(c) for c in info['sprite_palette_rgb']]
    pats = tuple(int(p, 16) for p in info['patterns'])
    surf = atlas.enemy_block(2, pats, pal)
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
        fail('round-2 species-6 art: %d/%d mismatches vs evidence' % (bad, opaque))
    else:
        ok('round-2 species-6 art: %d opaque px pixel-exact vs evidence' % opaque)


def test_art_round24_native():
    """Round-24 species 6 matches the native emulator framebuffer crop."""
    got = find_species6_frame(24, 'f00510')
    if got is None:
        fail('round-24 species-6 frame f00510 not found in /tmp/sp/g_r24')
        return
    pats, sat_x, sat_y, pal, ppmp = got
    best = native_mismatches(24, pats, sat_x, sat_y, pal, ppmp)
    if best is None:
        fail('round-24 native crop could not be compared')
        return
    bad, opaque, dx, dy = best
    if bad:
        fail('round-24 species-6 native: %d/%d mismatches (offset %d,%d)'
             % (bad, opaque, dx, dy))
    else:
        ok('round-24 species-6 art: %d opaque px pixel-exact vs the native '
           'emulator framebuffer (offset %d,%d)' % (opaque, dx, dy))


def test_selector_uses_script():
    """The handler reads the per-round 0xD2CC script, not a fixed pattern set.

    Round 2 loads 0x38../0x3b.. while round 24 loads 0x98../0x9b.., and the
    transient rounds 16/27/35 load 0xc6../0xbe../0x50...  All are decoded from
    the native RAM script (ROM 0x1572 descriptor part 2), so a fixed
    ``SPECIES6_PATTERNS`` table would be wrong for every round but 2.
    """
    # Facing: the ROM pose byte IS the DIR bit (0x23C5/0x23CF) and script
    # pose 1 is the mirrored right-facing set.  Native /tmp/sp/g_r2 slots 4/5,
    # 3248 species-6 frames: every frame with FLAGS3 bit0 set moves +1.25
    # px/frame and holds 0x3B/0x39/0x3F/0x3D in the SAT; every frame with it
    # clear moves left and holds 0x38/0x3A/0x3C/0x3E.
    cases = {
        2: ((0x3B, 0x39, 0x3F, 0x3D), (0x38, 0x3A, 0x3C, 0x3E)),
        24: ((0x9B, 0x99, 0x9F, 0x9D), (0x98, 0x9A, 0x9C, 0x9E)),
        16: ((0xC9, 0xC7, 0xCD, 0xCB), (0xC6, 0xC8, 0xCA, 0xCC)),
        27: ((0x53, 0x51, 0x57, 0x55), (0x50, 0x52, 0x54, 0x56)),
        35: ((0xC1, 0xBF, 0xC5, 0xC3), (0xBE, 0xC0, 0xC2, 0xC4)),
    }
    for rnd, (right, left) in cases.items():
        e = make_sp6(dir_=1)
        e.round = rnd
        got_r = tuple(e._species6_patterns())
        e.dir = -1
        got_l = tuple(e._species6_patterns())
        if got_r != right or got_l != left:
            fail('round %d selector: right=%s left=%s (want %s / %s)'
                 % (rnd, got_r, got_l, right, left))
        else:
            ok('round %d selector: right 0x%02x.. / left 0x%02x.. (script)'
               % (rnd, right[0], left[0]))


def test_art_rounds_differ():
    """Per-round VRAM placement: the same numbers, different descriptor chunks.

    The species-6 ARTWORK is shared (round 2 and round 24 render identical
    pixels from their own script numbers); what differs is the numeric VRAM
    layout, so the same pattern numbers point at different chunks per round.
    """
    pal = [(i * 16, 0, 0) for i in range(16)]
    pats = tuple(atlas.species6_poses(2)[0][0])
    s2 = atlas.enemy_block(2, pats, pal)
    s24 = atlas.enemy_block(24, pats, pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if s2.get_at((x, y)) != s24.get_at((x, y)))
    if diff == 0:
        fail('round 2 and round 24 resolve pattern 0x%02x.. to the same chunk '
             '(per-round placement not wired)' % pats[0])
    else:
        ok('per-round bank placement: pattern numbers 0x%02x.. resolve to '
           'different chunks in round 2 vs round 24 (%d px differ)'
           % (pats[0], diff))
    # the artwork itself is shared: round 24's own script numbers render the
    # same pixels as round 2's
    pats24 = tuple(atlas.species6_poses(24)[0][0])
    diff_shared = sum(1 for y in range(16) for x in range(16)
                      if s2.get_at((x, y)) !=
                      atlas.enemy_block(24, pats24, pal).get_at((x, y)))
    if diff_shared:
        fail('species-6 artwork differs between round 2 and round 24')
    else:
        ok('species-6 artwork is round-invariant: round 2 0x%02x.. and round '
           '24 0x%02x.. render identical pixels' % (pats[0], pats24[0]))
    # round 24 native patterns are 0x9b/0x99/0x9f/0x9d, not the round-2 set;
    # both must resolve through the bank.
    s24b = atlas.enemy_block(24, (0x9B, 0x99, 0x9F, 0x9D), pal)
    diff2 = sum(1 for y in range(16) for x in range(16)
                if s24.get_at((x, y)) != s24b.get_at((x, y)))
    if diff2 == 0:
        fail('round 24 patterns 0x38.. and 0x9b.. resolve to the same art')
    else:
        ok('round-24 script patterns 0x9b/0x99/0x9f/0x9d are a distinct block')


def test_draw_uses_round_bank():
    """The species-6 draw path uses the per-round bank, not the static atlas."""
    pygame.init()
    pal = atlas.gameplay_palette(0)[1]
    e = make_sp6(dir_=1)          # facing right -> script pose 1 (0x3b..)
    e.round = 2
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    ref = atlas.enemy_block(2, tuple(atlas.species6_poses(2)[1][0]), pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-6 draw does not match the round-2 bank (%d px)' % bad)
    else:
        ok('species-6 draw uses the per-round bank (round 2, 16x16)')


# ---------------------------------------------------------------------------
def main():
    print('--- enemy species 6 (ROM 0x2285) ---')
    test_dispatch_and_init()
    test_species_remap_and_other_species()
    test_geometry()
    test_arc_and_hop()
    test_dx_pattern()
    test_stuck_counter_big_hop()
    test_wall_bounce()
    test_round2_trace()
    test_delay_band_init()
    test_delay_band_stagger()
    test_player_contact_and_bullet()
    test_species6_lifecycle()
    test_art_round2_evidence()
    test_art_round24_native()
    test_selector_uses_script()
    test_art_rounds_differ()
    test_draw_uses_round_bank()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL SPECIES-6 CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
