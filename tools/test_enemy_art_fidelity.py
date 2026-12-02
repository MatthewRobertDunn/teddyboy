#!/usr/bin/env python3
"""Enemy artwork/dispatch fidelity audit (ROM banks, scripts, emerge/shrink).

Covers the fixes that removed the remaining stale/fallback art paths:

  * species 5 draws its real 16x24 six-pattern script (0xD328) in every round
    it appears in.  The ARTWORK is one and the same in all of them: rounds
    1/6/17/27/38 render pixel-identical blocks, only the numeric VRAM
    placement differs - round 1/27 place it at 0x38../0x3B.., round 6 at
    0x48../0x4B.., round 17 at 0x70../0x73.., because C054 accumulates across
    the round's descriptors.  Validated against the native emulator
    framebuffer crops (evidence/enemy_sprite_frames.json, /tmp/sp/g_r27 +
    /tmp/sp/g_r6), not just the atlas;
  * species 5 facing/pose mapping (pose 1 = mirrored/right, pose 0 = left) and
    the 10-frame ANIM_RELOAD cadence measured on /tmp/sp/g_r1 f00483+;
  * the l2155h walker init (0x2155): ANIM_RELOAD = 0x0A, Y -= 8 on a real
    hatch, and the 8x8 egg tile (descriptor 0x2016) during the 16-frame
    emerge (ROM 0x1D0E);
  * the shared emerge/shrink art is per-species (descriptor 0x2016, pose =
    species-1): SHRINK_PATTERNS, native-checked for species 5 (0x14 in
    /tmp/sp/g_r1 f00466+ and /workspace/dice/dyn/shoot2 f01312+);
  * dispatch has no unimplemented-species fallback: every species 1..7 has a
    handler, an invalid species raises instead of walking as 5, and species 8
    still remaps to 7 (ROM 0x07B0);
  * the per-round enemy bank is authoritative: atlas.enemy_pattern raises for
    a pattern a round does not load instead of silently drawing the round-1
    static atlas.

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_art_fidelity.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import json  # noqa: E402

import pygame  # noqa: E402

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.enemy import Enemy  # noqa: E402
from game.level import Level  # noqa: E402

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


def evidence():
    return json.load(open(os.path.join(BASE, 'evidence',
                                       'enemy_sprite_frames.json')))


def _unique_pal():
    return [(i * 16, 0, 0) for i in range(16)]


def _surface_indices(surf):
    out = []
    for y in range(surf.get_height()):
        row = []
        for x in range(surf.get_width()):
            c = surf.get_at((x, y))
            row.append('0' if c[3] == 0 else '%x' % (c[0] // 16))
        out.append(row)
    return out


def _evidence_grid(rec):
    """(16 x 8*rows) pixel-index grid from one evidence record."""
    rows = rec['rows']
    grid = [['0'] * 16 for _ in range(rows * 8)]
    for i, pb in enumerate(rec['pattern_blobs']):
        col, row = i % 2, i // 2
        for y, line in enumerate(pb['pixels']):
            for x, ch in enumerate(line):
                grid[row * 8 + y][col * 8 + x] = ch
    return grid


def _native_crop_check(rec, round_no, pats, label):
    """Compose the block with the recorded palette and compare every opaque
    pixel to the emulator framebuffer crop (the crop already bakes in the
    per-frame RAM/framebuffer sampling offset)."""
    crop_path = os.path.join(BASE, rec['crop_png'])
    if not os.path.exists(crop_path):
        fail('%s: evidence crop %s missing' % (label, crop_path))
        return
    crop = pygame.image.load(crop_path)
    pal = [tuple(c) for c in rec['sprite_palette_rgb']]
    surf = atlas.enemy_block(round_no, pats, pal)
    w, h = surf.get_size()
    cw, ch = crop.get_size()
    bad = opaque = 0
    for y in range(min(h, ch)):
        for x in range(min(w, cw)):
            a = surf.get_at((x, y))
            if a[3] == 0:
                continue
            opaque += 1
            b = crop.get_at((x, y))
            if (a[0], a[1], a[2]) != (b[0], b[1], b[2]):
                bad += 1
    if bad:
        fail('%s: %d/%d opaque px differ from the native framebuffer crop'
             % (label, bad, opaque))
    else:
        ok('%s: %d opaque px pixel-exact vs the native emulator crop'
           % (label, opaque))


# ---------------------------------------------------------------------------
# 1. species 5 art: one artwork, per-round VRAM placement + native pixels
# ---------------------------------------------------------------------------
def test_species5_per_round_art():
    ev = evidence()
    pal = _unique_pal()

    # Round 1/27 art (the same script pattern numbers).
    r1 = ev['species']['5']
    for rnd in (1, 27):
        pats = tuple(int(p, 16) for p in r1['patterns'])
        got = _surface_indices(atlas.enemy_block(rnd, pats, pal))
        exp = _evidence_grid(r1)
        bad = sum(1 for y in range(24) for x in range(16)
                  if got[y][x] != exp[y][x])
        if bad:
            fail('species 5 round %d art: %d pixel mismatches vs evidence'
                 % (rnd, bad))
        else:
            ok('species 5 round %d: 16x24 pixel-exact vs evidence (0x3B..)'
               % rnd)
    # round 27's script equals round 1 (same pattern numbers -> same art)
    s27 = atlas.species5_poses(27)
    s1 = atlas.species5_poses(1)
    if s27 != s1:
        fail('round 27 species-5 script %r != round 1 %r' % (s27, s1))
    else:
        ok('round 27 species-5 script equals round 1 (both 0x38../0x3B..)')

    # Later-round placement: round 6 loads the SAME artwork at different
    # VRAM numbers (C054 accumulates across its descriptors).
    for key, label in (('5_r6_right', 'right/pose1'), ('5_r6_left', 'left/pose0')):
        rec = ev['species'][key]
        pats = tuple(int(p, 16) for p in rec['patterns'])
        got = _surface_indices(atlas.enemy_block(rec['round'], pats, pal))
        exp = _evidence_grid(rec)
        bad = sum(1 for y in range(24) for x in range(16)
                  if got[y][x] != exp[y][x])
        if bad:
            fail('species 5 round 6 %s: %d pixel mismatches vs evidence'
                 % (label, bad))
        else:
            ok('species 5 round 6 %s: 16x24 pixel-exact vs evidence (%s)'
               % (label, ' '.join('0x%02X' % p for p in pats)))
        _native_crop_check(rec, rec['round'], pats,
                           'species 5 round 6 %s' % label)

    # The round-1 crop (recorded on round 27, same art) is also native-exact.
    _native_crop_check(r1, 27, tuple(int(p, 16) for p in r1['patterns']),
                       'species 5 round 27 (=round-1 art)')

    # The artwork is SHARED: round 6's 0x48.. block renders pixel-identical
    # to round 1's 0x38.. block (pose 0 frame 0).
    if _surface_indices(atlas.enemy_block(6, (0x48, 0x4A, 0x4C, 0x4E,
                                              0x50, 0x52), pal)) != \
            _surface_indices(atlas.enemy_block(1, tuple(s1[0][0]), pal)):
        fail('species-5 round 6 art differs from round 1 (shared artwork '
             'broken)')
    else:
        ok('species-5 artwork is round-invariant: round 6 0x48.. renders the '
           'same pixels as round 1 0x38..')

    # Bank isolation: the same VRAM NUMBERS resolve to different descriptor
    # chunks per round (round 6's 0x48.. is species-5 art, round 16's 0x48..
    # is a different species' chunk) - that is placement, not different
    # species artwork.
    p = (0x48, 0x4A, 0x4C, 0x4E, 0x50, 0x52)
    if _surface_indices(atlas.enemy_block(6, p, pal)) == \
            _surface_indices(atlas.enemy_block(16, p, pal)):
        fail('rounds 6 and 16 resolve pattern 0x48.. to the same chunk '
             '(per-round placement not wired)')
    else:
        ok('per-round bank isolation: pattern numbers 0x48.. resolve to '
           'different descriptor chunks in round 6 vs round 16')

    # The static round-1 atlas must NOT be used for the round-6 numbers.
    bank6 = atlas.enemy_bank_pattern(6, 0x48)
    if bank6 is None:
        fail('round 6 bank is missing 0x48')
    else:
        ok('round 6 bank supplies 0x48 from the ROM descriptor stream')


# ---------------------------------------------------------------------------
# 1b. round-1 native SAT pattern evidence (no framebuffer PPM needed)
# ---------------------------------------------------------------------------
def _sat_patterns(round_no, frame_no, slot, count=6):
    """SAT pattern numbers of one object's block from a native dump.

    Dump layout: VRAM 0x4000 | CRAM 32 | regs 16 | RAM 0x2000.  The SAT
    shadow lives at RAM 0xC600 (Y) / 0xC680 (X, pattern); object records at
    0xC200 + 0x30*slot.  ``count`` is the block's tile count (6 for the 2x3
    species 5, 4 for the 2x2 species 1-4/6/7).  Returns None when absent.
    """
    path = '/tmp/sp/g_r%d/f%05d.bin' % (round_no, frame_no)
    if not os.path.exists(path):
        return None
    raw = open(path, 'rb').read()
    ram = raw[0x4030:]
    b = 0x200 + 0x30 * slot
    slot_base = ram[b + 0x10]
    if slot_base < 0x80:
        return None
    base = (slot_base & 0x7E) >> 1
    return tuple(ram[0x680 + 2 * (base + i) + 1] for i in range(count))


def test_round1_native_sat_patterns():
    """Round-1 species-5 SAT patterns match the 0xD328 script frames."""
    got0 = _sat_patterns(1, 483, 4)     # pose 1 frame 0 (right-facing)
    got1 = _sat_patterns(1, 493, 4)     # pose 1 frame 1
    got_left = _sat_patterns(1, 503, 4)  # pose 0 frame 0 (turned left)
    if got0 is None:
        fail('round-1 native dump /tmp/sp/g_r1/f00483.bin is missing')
        return
    s1 = atlas.species5_poses(1)
    if got0 != tuple(s1[1][0]) or got1 != tuple(s1[1][1]):
        fail('round-1 SAT pose-1 frames %s/%s != script %s/%s'
             % (got0, got1, tuple(s1[1][0]), tuple(s1[1][1])))
    else:
        ok('round-1 native SAT f00483/f00493 = 0xD328 pose 1 frames 0/1 '
           '(0x3B../0x47..)')
    if got_left != tuple(s1[0][0]):
        fail('round-1 SAT turned-left f00503 %s != script pose 0 %s'
             % (got_left, tuple(s1[0][0])))
    else:
        ok('round-1 native SAT f00503 = 0xD328 pose 0 (left-facing 0x38..)')


# ---------------------------------------------------------------------------
# 1c. species 3: per-round numeric scripts, one shared artwork
# ---------------------------------------------------------------------------
def test_species3_per_round_art():
    # Round 17 re-uses the 0x48.. numbers round 11 uses; round 10 places the
    # species-3 script at 0x9E.. instead.  That is the per-round numeric
    # layout (C054 accumulation), NOT different artwork.
    s10 = atlas.species3_poses(10)
    s17 = atlas.species3_poses(17)
    if s10 is None or s17 is None:
        fail('species-3 script 0xD2EA missing for round 10/17')
        return
    if tuple(s10[1][0]) == tuple(s17[1][0]):
        fail('round 10 and 17 species-3 scripts resolve to the same pattern '
             'numbers (numeric layouts should differ)')
    else:
        ok('species-3 numeric script layout is per-round: round 10 %s vs '
           'round 17 %s'
           % (['0x%02X' % p for p in s10[1][0]],
              ['0x%02X' % p for p in s17[1][0]]))
    # ... and the artwork behind those numbers is pixel-identical.
    pal = _unique_pal()
    a = _surface_indices(atlas.enemy_block(10, tuple(s10[1][0]), pal))
    b = _surface_indices(atlas.enemy_block(17, tuple(s17[1][0]), pal))
    if a != b:
        fail('species-3 round 10 and round 17 walk art differ in pixels')
    else:
        ok('species-3 artwork is round-invariant: round 10 0x9E.. and round '
           '17 0x48.. render identical pixels')
    # the walk mapping matches the native SAT: dir right -> script pose 1
    got = _sat_patterns(17, 648, 8, count=4)   # right-facing species-3
    if got is None:
        fail('round-17 native dump /tmp/sp/g_r17/f00648.bin missing')
    elif got != tuple(s17[1][0]):
        fail('round-17 species-3 right-facing SAT %s != script pose 1 %s'
             % (got, tuple(s17[1][0])))
    else:
        ok('round-17 native SAT f00648 = species-3 script pose 1 (right)')
    # end-to-end: round 10 draws the 0x9E../0xA1.. block (no static fallback,
    # no crash) -- the old table would have raised/looked wrong here.
    e = Enemy(4, 0, 0, species=3, rng=_FixedRng(1))
    e.round = 10
    e.active = True
    e.state = Enemy.ALIVE
    e.dir = 1
    e.anim = 0
    e.anim_reload = C.SPECIES3_ANIM_TIMER
    e._species3_initialised = True
    # the draw uses the pose/frame of the last pattern reload (ROM sub_057F):
    # a walking monster with the reload already applied shows script pose 1
    e.pose = 1
    e.anim_frame = 0
    e._anim_pose = 1
    e.anim_timer = C.SPECIES3_ANIM_TIMER
    e.wx, e.wy = 8.0, 24.0
    surf = pygame.Surface((256, 192), pygame.SRCALPHA)
    e.draw(surf, 0, _unique_pal(), 0)
    want = atlas.enemy_block(10, tuple(s10[1][0]), _unique_pal())
    bad = 0
    for y in range(16):
        for x in range(16):
            a = surf.get_at((8 + x, 25 + y))
            b = want.get_at((x, y))
            if a[:3] != b[:3] or (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-3 round-10 draw: %d px differ from the round-10 bank'
             % bad)
    else:
        ok('species-3 round-10 draw uses the round-10 bank block (0x9E../0xA1..)')


# ---------------------------------------------------------------------------
# 2. species 5 facing + frame cadence
# ---------------------------------------------------------------------------
def test_species5_facing_and_anim():
    e = Enemy(4, 0, 0, species=5, rng=_FixedRng(1))
    e.round = 6
    # facing: pose 1 = right-facing (mirrored), pose 0 = left-facing (raw)
    e.dir = 1
    e.anim = 0
    e.anim_reload = C.SPECIES5_ANIM_RELOAD
    right0 = e._species5_patterns()
    e.dir = -1
    left0 = e._species5_patterns()
    if right0 != (0x4B, 0x49, 0x4F, 0x4D, 0x53, 0x51):
        fail('species 5 right pose = %s (want 0x4B..)' % (right0,))
    elif left0 != (0x48, 0x4A, 0x4C, 0x4E, 0x50, 0x52):
        fail('species 5 left pose = %s (want 0x48..)' % (left0,))
    else:
        ok('species 5 facing: right=0x4B../left=0x48.. in round 6')
    # frame flips every ANIM_RELOAD (0x0A) frames, not 8
    e.dir = 1
    seq = []
    for anim in (0, 9, 10, 19, 20):
        e.anim = anim
        seq.append(e._species5_patterns()[0])
    if seq != [0x4B, 0x4B, 0x57, 0x57, 0x4B]:
        fail('species 5 frame cadence %s (want flip at 10/20)' % seq)
    else:
        ok('species 5 frame flips every ANIM_RELOAD=0x0A frames '
           '(native f00483->f00493)')


class _FixedRng:
    def __init__(self, value):
        self.value = value

    def getrandbits(self, n):
        return self.value & ((1 << n) - 1)


# ---------------------------------------------------------------------------
# 3. emerge egg + hatch init (shared lifecycle artwork)
# ---------------------------------------------------------------------------
def _flat_level():
    pygame.init()
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for c in range(C.MAP_COLS):
        lv.map[20][c] = C.TILE_BRICK
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    return lv


def test_emerge_egg_and_init():
    lv = _flat_level()
    e = Enemy(4, 3, 5, variant=0, species=5, rng=_FixedRng(1))
    e.round = 1
    e.wx, e.wy = 32.0, 40.0
    # egg while emerging: 8x8 descriptor 0x2016 pose species-1 = 0x14
    if e._egg_pattern() != 0x14:
        fail('species-5 egg pattern = 0x%02X (want 0x14)' % e._egg_pattern())
    else:
        ok('species-5 egg/shrink tile = 0x14 (ROM descriptor 0x2016 pose 4)')
    surf = pygame.Surface((256, 192), pygame.SRCALPHA)
    e.draw(surf, 0, _unique_pal(), 0)
    if e.active:
        fail('the enemy hatched on frame 1')
    # 16-frame countdown, then the walker init (Y -= 8, ANIM_RELOAD 0x0A)
    for _ in range(C.ENEMY_HATCH_DELAY):
        e.update(lv)
    if not e.active:
        fail('enemy did not hatch after %d frames' % C.ENEMY_HATCH_DELAY)
    elif round(e.wy, 4) != 40.0:
        fail('hatch frame Y moved to %r (egg still drawn, want 40)' % e.wy)
    else:
        ok('hatch after exactly 16 frames (ROM 0x1D0E); hatch frame Y=40')
    e.update(lv)                       # first walker frame: init
    if not e._species5_initialised or e.anim_reload != C.SPECIES5_ANIM_RELOAD:
        fail('walker init: initialised=%s anim_reload=%r (want 0x0A)'
             % (e._species5_initialised, e.anim_reload))
    elif round(e.wy, 4) != 32.0:
        fail('walker init Y = %r (want 32, spawn 40 - 8)' % e.wy)
    else:
        ok('walker init: ANIM_RELOAD=0x0A, Y 40 -> 32 (ROM l2155h)')
    # the egg art is per species (descriptor 0x2016 pose = species-1)
    want = {1: 0x11, 2: 0x0F, 3: 0x10, 4: 0x12, 5: 0x14, 6: 0x0E, 7: 0x13}
    bad = [sp for sp, pat in want.items()
           if Enemy(4, 0, 0, species=sp)._egg_pattern() != pat]
    if bad:
        fail('egg/shrink pose table wrong for species %s' % bad)
    else:
        ok('egg/shrink descriptor 0x2016: species 1..7 -> 0x11 0F 10 12 14 0E 13')


# ---------------------------------------------------------------------------
# 4. shrink art is per species (native 0x14 for species 5)
# ---------------------------------------------------------------------------
def test_shrink_art_per_species():
    if C.SHRINK_PATTERNS != (0x11, 0x0F, 0x10, 0x12, 0x14, 0x0E, 0x13):
        fail('SHRINK_PATTERNS = %r' % (C.SHRINK_PATTERNS,))
    else:
        ok('SHRINK_PATTERNS matches ROM descriptor 0x2016')
    # every tile exists in the atlas (resolved by VRAM number)
    bad = [p for p in C.SHRINK_PATTERNS
           if atlas.sprite_pattern(p, _unique_pal()).get_at((0, 0))[3] != 0
           and atlas.sprite_pattern(p, _unique_pal()) is None]
    if bad:
        fail('missing shrink art for patterns %s' % bad)
    else:
        ok('all seven shrink/egg tiles resolve from assets/sprite_patterns.json')
    # species 5 draws 0x14, species 1 draws 0x11 (the old code always drew 0x14)
    s5 = atlas.sprite_pattern(0x14, _unique_pal())
    s1 = atlas.sprite_pattern(0x11, _unique_pal())
    if _surface_indices(s5) == _surface_indices(s1):
        fail('shrink tiles 0x14 and 0x11 are identical (cannot be per-species)')
    else:
        ok('shrink tiles 0x14 (species 5) and 0x11 (species 1) differ')


# ---------------------------------------------------------------------------
# 5. dispatch: no fallback, invalid raises, 8 -> 7
# ---------------------------------------------------------------------------
def test_dispatch_no_fallback():
    if set(C.SPECIES_HANDLERS) != set(range(1, 8)):
        fail('SPECIES_HANDLERS keys = %r' % sorted(C.SPECIES_HANDLERS))
    else:
        ok('every species 1..7 has a dispatch handler')
    if hasattr(C, 'SPECIES_FALLBACK'):
        fail('stale SPECIES_FALLBACK constant is still defined')
    else:
        ok('stale SPECIES_FALLBACK constant removed')
    # species 8 remaps to 7 (ROM 0x07B0)
    if Enemy(4, 0, 0, species=8).species != 7:
        fail('species 8 did not remap to 7')
    else:
        ok('species 8 -> 7 remap preserved (ROM 0x07B0)')
    # invalid species raise instead of silently walking as 5
    for bad in (None, 0, 9, 255):
        try:
            Enemy(4, 0, 0, species=bad)
        except ValueError:
            continue
        fail('Enemy(species=%r) did not raise' % (bad,))
        return
    ok('invalid species (None/0/9/255) raise instead of walking as 5')
    # the dispatcher raises rather than falling back to species 5
    e = Enemy(4, 0, 0, species=5)
    e.active = True
    e.species = 5
    e.SPECIES_HANDLERS = {}
    try:
        e._update_alive(_flat_level())
    except RuntimeError:
        ok('missing handler raises RuntimeError (no species-5 fallback)')
    else:
        fail('missing handler silently used a fallback')
    e.SPECIES_HANDLERS = C.SPECIES_HANDLERS


# ---------------------------------------------------------------------------
# 6. per-round bank is authoritative (no silent static-atlas fallback)
# ---------------------------------------------------------------------------
def test_bank_authoritative():
    try:
        atlas.enemy_pattern(None, 0x3B, _unique_pal())
    except ValueError:
        ok('atlas.enemy_pattern(None, ..) raises (no round context)')
    else:
        fail('atlas.enemy_pattern(None, ..) silently used the static atlas')
    # a pattern the round does not load raises (round 1 has no 0x70..)
    try:
        atlas.enemy_pattern(1, 0x70, _unique_pal())
    except KeyError:
        ok('atlas.enemy_pattern(round 1, 0x70) raises (not in that bank)')
    else:
        fail('atlas.enemy_pattern silently substituted the static atlas')
    # every script pattern of every species in every shipped round resolves
    missing = 0
    checked = 0
    for rnd in range(1, 51):
        for dest in atlas.enemy_bank().get(str(rnd), {}).get('scripts', {}):
            sc = atlas.enemy_script(rnd, int(dest, 16))
            for pose in sc['poses']:
                for frame in pose:
                    for p in frame:
                        checked += 1
                        if atlas.enemy_bank_pattern(rnd, p) is None:
                            missing += 1
    if missing:
        fail('%d/%d script patterns missing from their round bank'
             % (missing, checked))
    else:
        ok('all %d enemy script patterns resolve from their round bank'
           % checked)


# ---------------------------------------------------------------------------
# 7. species 5 draw path uses the bank (end to end through Enemy.draw)
# ---------------------------------------------------------------------------
def test_species5_draw_path():
    pal = _unique_pal()
    lv = _flat_level()
    e = Enemy(4, 3, 5, species=5, rng=_FixedRng(1))
    e.round = 6
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = 40.0, 100.0
    e.dir = 1
    e.anim = 0
    e.anim_reload = C.SPECIES5_ANIM_RELOAD
    e._species5_initialised = True     # hatched walker (egg is gone)
    e.hatch_timer = 0
    surf = pygame.Surface((256, 192), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    drawn = [[surf.get_at((x, y)) for x in range(40, 56)]
             for y in range(101, 125)]
    want = atlas.enemy_block(6, (0x4B, 0x49, 0x4F, 0x4D, 0x53, 0x51), pal)
    bad = 0
    for y in range(24):
        for x in range(16):
            a = drawn[y][x]
            b = want.get_at((x, y))
            if a[:3] != b[:3] or (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-5 Enemy.draw: %d px differ from the round-6 bank block'
             % bad)
    else:
        ok('species-5 Enemy.draw paints the round-6 bank block (16x24)')


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------
def main():
    pygame.init()
    pygame.display.set_mode((1, 1))
    test_species5_per_round_art()
    test_round1_native_sat_patterns()
    test_species3_per_round_art()
    test_species5_facing_and_anim()
    test_emerge_egg_and_init()
    test_shrink_art_per_species()
    test_dispatch_no_fallback()
    test_bank_authoritative()
    test_species5_draw_path()
    print()
    if fails:
        print('%d FAILURE(S)' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL ENEMY ART-FIDELITY CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
