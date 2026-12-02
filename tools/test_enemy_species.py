#!/usr/bin/env python3
"""Enemy species foundation + species-3 pilot tests.

Covers:
  * post-emerge dispatch by species (ROM OBJECT_JUMPTABLE 0x1945) reaches a
    distinct handler for species 3 (0x2198) vs species 5 (0x2020);
  * species-3 init (0x2250): VX +-0x0080, body height 0x10, anim 0x12;
  * frame-exact species-3 jump arc replayed from a real round-11 trace
    (/tmp/sp/g_r11, object slot 8, frames 526-646);
  * landing turn / re-jump (l2060h) with controlled RNG;
  * species-3 hit reaction (0x221C): 8 shots -> shrink, 0x224C pose table,
    40-frame TIMER_B and reset on expiry;
  * species-3 terrain probe (0x21ED) holds still on solid ground;
  * 16x16 species-3 vs 16x24 species-5 hit box / draw geometry;
  * species 8 -> 7 remap (ROM 0x07B0) and invalid type 15 has no behaviour;
  * per-round enemy bank placement: round-11 species 3 and round-27 species 5
    composed blocks match evidence/enemy_sprite_frames.json pixel-for-pixel;
    the species ARTWORK is one and the same in every round (shared pixels),
    while the same numeric pattern numbers resolve to different descriptor
    chunks per round (the numeric VRAM layout the ROM/native SAT needs);
  * the shared shrink/eyeball lifecycle still works for a species-3 monster.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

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
    """Deterministic stand-in for the Z80 R register read at ROM l2064h."""

    def __init__(self, value):
        self.value = value
        self.calls = 0

    def getrandbits(self, n):
        self.calls += 1
        return self.value & ((1 << n) - 1)


# ---------------------------------------------------------------------------
# Real round-11 species-3 trace (object slot 8, frames 526..646).
# /tmp/sp/g_r11 dumps: VRAM 0x4000 | CRAM 0x20 | regs 0x10 | RAM 0x2000;
# object 8 at file offset 0x4230 + 0x30*8.  Each entry = (X, Y, vy 8.8).
# The species-3 monster is at (33, 96) walking left; it ledge-hops b=5 twice
# then falls down a long shaft (vy capped at 0x04D0 by the 0x1F12 store rule).
# ---------------------------------------------------------------------------
SP3_TRACE = [
    (33, 96, 0x0150), (33, 96, 0xFE10), (32, 94, 0xFE40), (32, 92, 0xFE70),
    (31, 91, 0xFEA0), (31, 90, 0xFED0), (30, 89, 0xFF00), (30, 88, 0xFF30),
    (29, 87, 0xFF60), (29, 87, 0xFF90), (28, 87, 0xFFC0), (28, 86, 0xFFF0),
    (27, 87, 0x0020), (27, 87, 0x0050), (26, 87, 0x0080), (26, 88, 0x00B0),
    (25, 89, 0x00E0), (25, 90, 0x0110), (24, 91, 0x0140), (24, 93, 0x0170),
    (23, 94, 0x01A0), (23, 96, 0x01D0), (22, 98, 0x0200), (22, 100, 0x0230),
    (21, 102, 0x0260), (21, 102, 0xFE10), (21, 101, 0xFE40), (20, 99, 0xFE70),
    (20, 98, 0xFEA0), (19, 96, 0xFED0), (19, 95, 0xFF00), (18, 95, 0xFF30),
    (18, 94, 0xFF60), (17, 94, 0xFF90), (17, 93, 0xFFC0), (16, 93, 0xFFF0),
    (16, 93, 0x0020), (15, 94, 0x0050), (15, 94, 0x0080), (14, 95, 0x00B0),
    (14, 96, 0x00E0), (13, 97, 0x0110), (13, 98, 0x0140), (12, 100, 0x0170),
    (12, 101, 0x01A0), (11, 103, 0x01D0), (11, 105, 0x0200), (10, 107, 0x0230),
    (10, 110, 0x0260), (9, 112, 0x0290), (9, 115, 0x02C0), (8, 118, 0x02F0),
    (8, 118, 0x0320), (8, 118, 0xFE10), (7, 116, 0xFE40), (7, 114, 0xFE70),
    (6, 113, 0xFEA0), (6, 112, 0xFED0), (5, 111, 0xFF00), (5, 110, 0xFF30),
    (4, 109, 0xFF60), (4, 109, 0xFF90), (3, 109, 0xFFC0), (3, 109, 0xFFF0),
    (2, 109, 0x0020), (2, 109, 0x0050), (1, 110, 0x0080), (1, 110, 0x00B0),
    (0, 111, 0x00E0), (0, 112, 0x0110), (255, 114, 0x0140), (255, 115, 0x0170),
    (254, 117, 0x01A0), (254, 118, 0x01D0), (253, 120, 0x0200), (253, 123, 0x0230),
    (252, 125, 0x0260), (252, 128, 0x0290), (251, 130, 0x02C0), (251, 133, 0x02F0),
    (250, 136, 0x0320), (250, 140, 0x0350), (249, 143, 0x0380), (249, 147, 0x03B0),
    (248, 151, 0x03E0), (248, 155, 0x0410), (247, 159, 0x0440), (247, 163, 0x0470),
    (246, 168, 0x04A0), (246, 173, 0x04D0), (245, 178, 0x04D0), (245, 183, 0x04D0),
    (244, 188, 0x04D0), (244, 193, 0x04D0), (244, 198, 0x04D0), (243, 203, 0x04D0),
    (243, 208, 0x04D0), (242, 213, 0x04D0), (242, 218, 0x04D0), (241, 223, 0x04D0),
    (241, 4, 0x04D0), (240, 9, 0x04D0), (240, 14, 0x04D0), (239, 19, 0x04D0),
    (239, 24, 0x04D0), (238, 29, 0x04D0), (238, 34, 0x04D0), (237, 39, 0x04D0),
    (237, 44, 0x04D0), (236, 49, 0x04D0), (236, 54, 0x04D0), (235, 59, 0x04D0),
    (235, 64, 0x04D0), (234, 69, 0x04D0), (234, 74, 0x04D0), (233, 79, 0x04D0),
    (233, 84, 0x04D0), (232, 89, 0x04D0), (232, 94, 0x04D0), (231, 99, 0x04D0),
    (231, 102, 0x04D0),
]


def make_round11_level():
    """Level(11) with its dice blocks stamped (the emulator's collision map)."""
    pygame.init()
    lv = Level(11)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)      # stamps level.block_bytes
    return lv


def make_sp3(wx=33.0, wy=96.0, dir_=-1, rng=None):
    e = Enemy(4, 4, 12, variant=1, species=3, rng=rng or FixedRng(1))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir_
    e.round = 11
    return e


# ---------------------------------------------------------------------------
# 1. dispatch: distinct handlers, species-8 remap, invalid types
# ---------------------------------------------------------------------------
def test_dispatch_distinct_handlers():
    """Species 3 and 5 must reach different handler code with different
    per-species init (ROM OBJECT_JUMPTABLE 0x1945 / init 0x2250 vs 0x2155)."""
    lv = make_round11_level()
    e3 = make_sp3()
    e5 = Enemy(4, 4, 12, variant=1, species=5, rng=FixedRng(1))
    e5.active = True
    e5.state = Enemy.ALIVE
    e5.wx, e5.wy = 33.0, 96.0
    e5.round = 11
    # run the first (init) frame
    e3.update(lv)
    e5.update(lv)
    if e3._vx_8_8 != C.SPECIES3_VX_8_8 or e3.body_h != C.SPECIES3_BODY_H:
        fail('species 3 init: vx=0x%04X body_h=0x%02X (expected 0x0080/0x10)'
             % (e3._vx_8_8, e3.body_h))
    else:
        ok('species 3 init: VX=+-0x0080, body_h=0x10 (ROM 0x2250/0x2273)')
    if e5._vx_8_8 != C.ENEMY_SPEED_8_8 or e5.body_h != C.ENEMY_BODY_H_PX:
        fail('species 5 init: vx=0x%04X body_h=0x%02X (expected 0x0100/0x17)'
             % (e5._vx_8_8, e5.body_h))
    else:
        ok('species 5 init: VX=+-0x0100, body_h=0x17 (unchanged exact path)')
    if C.SPECIES_HANDLERS.get(3) == C.SPECIES_HANDLERS.get(5):
        fail('species 3 and 5 dispatch to the same handler')
    else:
        ok('dispatch table: species 3 -> %s, species 5 -> %s'
           % (C.SPECIES_HANDLERS.get(3), C.SPECIES_HANDLERS.get(5)))


def test_species8_remap_and_invalid_types():
    if C.SPECIES_REMAP.get(8) != 7:
        fail('species 8 must remap to 7 (ROM 0x07B0)')
    else:
        ok('species 8 -> 7 remap (ROM 0x07B0)')
    e = Enemy(4, 4, 12, variant=0, species=8)
    if e.species != 7:
        fail('Enemy(species=8) latched species %d, expected 7' % e.species)
    else:
        ok('Enemy(species=8) latches species 7')
    # every species 1..7 is implemented: species 1 runs its own handler, it is
    # no longer rewritten to the species-5 walker.
    e1 = Enemy(4, 4, 12, variant=0, species=1)
    e1.active = True
    e1.state = Enemy.ALIVE
    e1.round = 1
    lv = make_round11_level()
    e1.update(lv)                           # species-1 init frame
    if e1.species != 1 or not e1._species1_initialised:
        fail('species 1 must run its own handler (species=%d init=%s)'
             % (e1.species, e1._species1_initialised))
    else:
        ok('species 1 runs its own handler (no species-5 fallback)')
    # an invalid species raises instead of silently walking as species 5
    try:
        Enemy(4, 4, 12, variant=0, species=9)
    except ValueError:
        ok('invalid species 9 raises (no silent species-5 fallback)')
    else:
        fail('invalid species 9 silently constructed an enemy')
    # invalid entity type 15 has no vertical-mover behaviour
    lv2 = Level(1)
    mgr = EnemyManager(lv2)
    if mgr.enemies:
        fail('EnemyManager must not spawn from dice-block entities')
    else:
        ok('no direct-spawn entity types (types 7-15 invalid, ROM 0x0CEE)')


# ---------------------------------------------------------------------------
# 2. species-3 frame-exact jump arc (round 11 real trace)
# ---------------------------------------------------------------------------
def test_sp3_round11_trace():
    """Replay the round-11 species-3 trace frame-for-frame.

    The first entry is the init frame (its vy is the emerge handler's leftover
    0x0150, which the engine does not model); every later frame must match
    X, Y and the 8.8 vy exactly.  FixedRng(1) makes the f550 landing NOT turn,
    matching the ROM (the f646 landing does turn, so the trace stops before
    it).
    """
    lv = make_round11_level()
    e = make_sp3(rng=FixedRng(1))
    bad = 0
    checked = 0
    for i, (x, y, vy) in enumerate(SP3_TRACE):
        if i == 0:
            e.update(lv)                    # init frame: no movement
            continue
        e.update(lv)
        checked += 1
        got = (int(e.wx), int(e.wy), e._vy_acc & 0xFFFF)
        if got != (x, y, vy):
            bad += 1
            if bad <= 4:
                fail('sp3 trace frame %d: engine %s != ROM %s'
                     % (i, got, (x, y, vy)))
    if not bad:
        ok('species 3 round-11 trace: %d frames X/Y/vy exact (ledge hop b=5, '
           'gravity 0x30, vy capped at 0x04D0)' % checked)
    # the first jump must be the b=5 ledge hop with vy0 = -496
    if e._jump_row != 5:
        fail('species 3 jump counter: expected b=5, got %d' % e._jump_row)


def test_sp3_landing_turn():
    """ROM l2060h: the landing turn is 1 in 4 (R&3 == 0); otherwise the walk
    trigger fires a new jump on the following frame."""
    lv = make_round11_level()
    # turn: dir flips, no movement on the turn frame
    e = make_sp3(rng=FixedRng(0))
    for _ in range(len(SP3_TRACE) - 1):
        e.update(lv)
    # run to the f550 landing (index 24 in the trace)
    while not e._landed:
        e.update(lv)
    x0, y0, d0 = e.wx, e.wy, e.dir
    e.update(lv)                            # landing handler frame
    if e.dir == d0 or (e.wx, e.wy) != (x0, y0):
        fail('landing turn: dir=%+d pos=(%s,%s) expected flip and no move'
             % (e.dir, e.wx, e.wy))
    else:
        ok('species 3 landing turn (R&3==0): flips direction, no move')


# ---------------------------------------------------------------------------
# 3. species-3 hit reaction (0x221C): 8 shots -> shrink
# ---------------------------------------------------------------------------
def test_sp3_hit_reaction():
    lv = make_round11_level()
    e = make_sp3()
    e.update(lv)                            # init
    # first shot: sets the hit reaction, pose from the 0x224C table
    if not e.on_shot(1):
        fail('species 3 must accept a shot while ALIVE')
        return
    if not (e.flags1 & 0x08) or e.state != Enemy.ALIVE:
        fail('first shot: flags1=0x%02X state=%d (expected hit reaction, '
             'still ALIVE)' % (e.flags1, e.state))
    if e.pose != C.SPECIES3_HIT_POSES[0] or e.timer_b != C.SPECIES3_HIT_TIMER_B:
        fail('first shot: pose=%d timer_b=%d (expected %d/%d)'
             % (e.pose, e.timer_b, C.SPECIES3_HIT_POSES[0],
                C.SPECIES3_HIT_TIMER_B))
    else:
        ok('shot 1: hit reaction, pose %d, TIMER_B %d (ROM 0x221C/0x223F)'
           % (e.pose, e.timer_b))
    # the hit frame itself does not move
    x0, y0 = e.wx, e.wy
    e.update(lv)
    if (e.wx, e.wy) != (x0, y0):
        fail('the shot frame must not move the monster')
    # 7 more shots -> shrink on the 8th
    for n in range(2, C.SPECIES3_HIT_SHRINK_AT + 1):
        e.update(lv)
        e.on_shot(1)
    if e.state not in (Enemy.DYING, Enemy.SHRUNK):
        fail('8th shot must shrink species 3 (state=%d)' % e.state)
    else:
        ok('8 shots -> shrink (ROM 0x222C/0x222E TIMER16 == 8 -> 0x1D69)')
    # the pose table cycles 2,3,4,4 for hits 1..7
    e2 = make_sp3()
    e2.update(lv)
    poses = []
    for n in range(1, C.SPECIES3_HIT_SHRINK_AT):
        e2.update(lv)
        e2.on_shot(1)
        poses.append(e2.pose)
    if poses != [2, 2, 3, 3, 4, 4, 4]:
        fail('hit pose table mismatch: %s (expected 2,2,3,3,4,4,4)' % poses)
    else:
        ok('hit pose table 0x224C: %s' % poses)


def test_sp3_hit_reaction_expiry():
    """TIMER_B (40) expires -> hit reaction ends, TIMER16 resets (0x21D0)."""
    lv = make_round11_level()
    e = make_sp3()
    e.update(lv)                            # init
    e.on_shot(1)
    e.update(lv)                            # skip the shot frame
    # let the 40-frame TIMER_B run out (the monster is on open ground here)
    for _ in range(C.SPECIES3_HIT_TIMER_B + 2):
        e.update(lv)
        if not (e.flags1 & 0x08):
            break
    if e.flags1 & 0x08:
        fail('hit reaction did not expire after TIMER_B frames')
    elif e.hit_count != 0:
        fail('TIMER16 not reset on expiry (hit_count=%d)' % e.hit_count)
    else:
        ok('hit reaction expires after TIMER_B=40 frames, TIMER16 resets '
           '(ROM 0x21CC/0x21D0)')


def test_sp3_probe_holds_on_ground():
    """0x21ED first probe (Y+0x12, X+4) solid -> the monster holds still."""
    pygame.init()
    lv = Level(1)
    # flat floor at row 15 (y 120..127); the probe row Y+0x12 = 138 -> row 17
    for c in range(C.MAP_COLS):
        lv.map[17][c] = 0x83
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    e = make_sp3(wx=64.0, wy=120.0, dir_=1)
    e.update(lv)                            # init
    e.on_shot(1)                            # enter the hit reaction
    e.update(lv)                            # shot frame (no move)
    x0, y0 = e.wx, e.wy
    e.update(lv)                            # hit-reaction hold: probe solid
    if (e.wx, e.wy) != (x0, y0) or e.airborne:
        fail('species 3 must hold still when the ground probe is solid '
             '(pos %s,%s -> %s,%s air=%s)'
             % (x0, y0, e.wx, e.wy, e.airborne))
    else:
        ok('species 3 hit-reaction probe (0x21FC): solid ground -> holds still')


def test_sp3_hit_pose_cadence_native():
    """The hit-pose art cadence, frame by frame, against the native capture.

    evidence/species3_hit_cadence.json was recorded by
    tools/capture_species3_hit.py: a live round-11 species-3 monster poked
    into the 0x221C hit state (FLAGS1 0x09, TIMER16 1..7, TIMER_B 0x28) and
    dumped every frame.  0x221C sets ANIM_TIMER (+5) = 5 and ANIM_RELOAD (+6)
    = 1, and sub_057F only rewrites the sprite pattern when the timer
    expires, so the hit pose's block appears on the 5th frame with frame
    index +1 (the script's increment dispatch 0x05D6) and then alternates
    every frame, while the previous block stays on screen for four frames.

    Hit k is reached in the engine by firing k shots inside one TIMER_B
    window (the ROM's TIMER16 accumulates per shot and resets on expiry).
    """
    import json
    path = os.path.join(BASE, 'evidence', 'species3_hit_cadence.json')
    if not os.path.exists(path):
        fail('evidence/species3_hit_cadence.json missing')
        return
    ev = json.load(open(path))
    lv = make_round11_level()
    problems = []
    for hit in range(1, C.SPECIES3_HIT_SHRINK_AT):
        rec = ev.get(str(hit))
        if rec is None:
            problems.append('hit %d: no native record' % hit)
            continue
        want_pose = rec['pose']
        e = make_sp3()
        e.update(lv)                           # init
        for _ in range(hit - 1):               # TIMER16 1..k-1
            e.update(lv)
            e.on_shot(1)
        while e.anim_frame != rec['frames'][0]['anim_frame']:
            e.update(lv)                       # pin the script frame index
        art_before = tuple(e._species3_patterns())
        if not e.on_shot(1):
            problems.append('hit %d: on_shot refused' % hit)
            continue
        if e.pose != want_pose:
            problems.append('hit %d: pose %d != native %d'
                            % (hit, e.pose, want_pose))
            continue
        first_hit_art = None
        for i, nat in enumerate(rec['frames'][:-1]):
            e.update(lv)                       # the native record is post-update
            if e.pose != want_pose:
                problems.append('hit %d frame %d: pose %d != native %d'
                                % (hit, i, e.pose, want_pose))
                break
            got = tuple(e._species3_patterns())
            if i < 4:
                # ANIM_TIMER 5 -> 1: no reload yet, the previous block stays
                if got != art_before:
                    problems.append('hit %d frame %d: art changed before the '
                                    'first reload (%s)'
                                    % (hit, i, ['0x%02X' % p for p in got]))
                    break
                continue
            if first_hit_art is None:
                first_hit_art = got
            want = tuple(nat['sat_patterns'])
            if got != want:
                problems.append('hit %d frame %d: SAT %s != native %s'
                                % (hit, i, ['0x%02X' % p for p in got],
                                   ['0x%02X' % p for p in want]))
                break
        if problems:
            break
        # expiry frame (TIMER_B -> 0, 0x21CC): the handler reloads
        # ANIM_TIMER/ANIM_RELOAD to 0x12 BEFORE sub_057F decrements, so that
        # frame does not reload the pattern and the art stays.
        e.update(lv)                           # the last hold frame: reload
        art_after_reload = tuple(e._species3_patterns())
        e.update(lv)                           # TIMER_B -> 0
        if e.flags1 & 0x08 or tuple(e._species3_patterns()) != art_after_reload \
                or e.anim_timer != 0x11:
            problems.append('hit %d: expiry frame changed the art '
                            '(flags1=0x%02X art=%s timer=%02X)'
                            % (hit, e.flags1,
                               ['0x%02X' % p for p in e._species3_patterns()],
                               e.anim_timer))
    if problems:
        fail('%s' % '; '.join(problems[:5]))
        return
    ok('species-3 hit-pose cadence = native capture for hits 1..7: the '
       'previous block stays for 4 frames (ANIM_TIMER 5 -> 1), the hit pose '
       'appears on the 5th with frame index +1 and alternates every frame '
       '(ANIM_RELOAD 1, script increment mode 0x05D6), and the TIMER_B expiry '
       'frame does not reload')


# ---------------------------------------------------------------------------
# 4. geometry: 16x16 vs 16x24
# ---------------------------------------------------------------------------
def test_geometry():
    e3 = Enemy(4, 0, 0, species=3)
    e5 = Enemy(4, 0, 0, species=5)
    if e3.rect[3] != 16 or e3.sprite_rows != 2:
        fail('species 3 must be 16x16 (rect h=%d rows=%d)'
             % (e3.rect[3], e3.sprite_rows))
    else:
        ok('species 3 hit box / sprite block 16x16')
    if e5.rect[3] != 24 or e5.sprite_rows != 3:
        fail('species 5 must stay 16x24 (rect h=%d rows=%d)'
             % (e5.rect[3], e5.sprite_rows))
    else:
        ok('species 5 hit box / sprite block 16x24 (unchanged)')


# ---------------------------------------------------------------------------
# 5. per-round enemy art
# ---------------------------------------------------------------------------
def _evidence_grid(sp, patterns, height):
    """(16 x height) pixel-index grid from evidence/enemy_sprite_frames.json."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    blobs = ev['species'][sp]['pattern_blobs']
    grid = [['0'] * 16 for _ in range(height)]
    for i, pb in enumerate(blobs):
        col, row = i % 2, i // 2
        for y, line in enumerate(pb['pixels']):
            for x, ch in enumerate(line):
                grid[row * 8 + y][col * 8 + x] = ch
    return grid


def _surface_indices(surf, pal):
    """Read a surface back as 4bpp palette indices (unique-palette input)."""
    out = []
    for y in range(surf.get_height()):
        row = []
        for x in range(surf.get_width()):
            c = surf.get_at((x, y))
            if c[3] == 0:
                row.append('0')
            else:
                row.append('%x' % (c[0] // 16))
        out.append(row)
    return out


def _native_crop_mismatches(sp, rnd, pats):
    """Compose the block with the recorded sprite palette and compare every
    opaque pixel to the emulator framebuffer crop (the evidence crop already
    bakes in the per-frame RAM/framebuffer sampling offset)."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    info = ev['species'][sp]
    crop = pygame.image.load(os.path.join(BASE, info['crop_png']))
    pal = [tuple(c) for c in info['sprite_palette_rgb']]
    surf = atlas.enemy_block(rnd, pats, pal)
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
    return opaque, bad


def test_per_round_art():
    """Round-11 species 3 and round-27 species 5 match the recorded frames."""
    pal = [(i * 16, 0, 0) for i in range(16)]     # unique palette for readback
    cases = [
        ('3', 11, C.SPECIES3_PATTERNS[(0, 0)], 16),
        ('5', 27, C.SPECIES5_PATTERNS_A, 24),
    ]
    for sp, rnd, pats, height in cases:
        surf = atlas.enemy_block(rnd, pats, pal)
        got = _surface_indices(surf, pal)
        exp = _evidence_grid(sp, pats, height)
        bad = sum(1 for y in range(height) for x in range(16)
                  if got[y][x] != exp[y][x])
        if bad:
            fail('species %s round %d art: %d pixel mismatches vs evidence'
                 % (sp, rnd, bad))
        else:
            ok('species %s round %d art: %dx%d pixel-exact vs evidence'
               % (sp, rnd, 16, height))
        # direct native framebuffer comparison
        opaque, native_bad = _native_crop_mismatches(sp, rnd, pats)
        if native_bad:
            fail('species %s round %d: %d/%d native framebuffer mismatches'
                 % (sp, rnd, native_bad, opaque))
        else:
            ok('species %s round %d: %d opaque px pixel-exact vs the native '
               'emulator framebuffer crop' % (sp, rnd, opaque))
    # per-round placement: the same pattern numbers point at different
    # descriptor chunks in round 11 and round 10 (the species-3 artwork
    # itself is shared - each round's own script numbers render identical
    # pixels, see test_enemy_banks.py).
    s11 = atlas.enemy_block(11, C.SPECIES3_PATTERNS[(0, 0)], pal)
    s10 = atlas.enemy_block(10, C.SPECIES3_PATTERNS[(0, 0)], pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if s11.get_at((x, y)) != s10.get_at((x, y)))
    if diff == 0:
        fail('round 11 and round 10 resolve pattern 0x%02x.. to the same '
             'chunk (per-round placement not wired)'
             % C.SPECIES3_PATTERNS[(0, 0)][0])
    else:
        ok('per-round bank placement: pattern numbers 0x%02x.. resolve to '
           'different chunks in round 11 vs round 10 (%d px differ)'
           % (C.SPECIES3_PATTERNS[(0, 0)][0], diff))
    # rounds 51..100 wrap to 1..50 exactly like the loader
    s51 = atlas.enemy_block(51, C.SPECIES3_PATTERNS[(0, 0)], pal)
    s1 = atlas.enemy_block(1, C.SPECIES3_PATTERNS[(0, 0)], pal)
    if s51.get_at((0, 0)) != s1.get_at((0, 0)) or \
            atlas.enemy_bank_pattern(51, 0x48) != atlas.enemy_bank_pattern(1, 0x48):
        fail('round 51 must wrap to round 1 (ROM loader cp 0x33/sub 0x32)')
    else:
        ok('round 51 wraps to round 1 (ROM loader wrap rule)')


def test_sp3_draw_uses_round_bank():
    """The species-3 draw path must use the per-round bank, not the static
    atlas, and produce the right 16x16 surface."""
    pygame.init()
    pal = atlas.gameplay_palette(0)[1]
    e = make_sp3()
    e.round = 11
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    # the drawn block is the species-3 pattern set at round 11; compare a few
    # opaque pixels to the atlas.enemy_block surface
    ref = atlas.enemy_block(11, C.SPECIES3_PATTERNS[(0, 0)], pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species 3 draw does not match the round-11 bank (%d px)' % bad)
    else:
        ok('species 3 draw uses the per-round bank (round 11, 16x16)')


# ---------------------------------------------------------------------------
# 6. shared lifecycle: a species-3 monster still shrinks -> eyeball
# ---------------------------------------------------------------------------
def test_sp3_lifecycle():
    pygame.init()
    lv = make_round11_level()
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    # force species 3 on the die so the hatch promotes a species-3 monster
    die.species = 3
    m = DiceMonster(die, dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 8 * C.TILE, 15 * C.TILE - 20
    m.update(lv)                            # species-3 init frame (0x2250)
    # 8 shots -> shrink (DiceMonster SHRUNK path)
    for _ in range(C.SPECIES3_HIT_SHRINK_AT):
        m.on_shot(1)
        m.update(lv)
    if m.state != Enemy.SHRUNK:
        fail('species-3 dice monster did not shrink after 8 shots (state=%d)'
             % m.state)
        return
    if not m.can_collect():
        fail('shrunk species-3 monster must be collectible')
    else:
        ok('species-3 dice monster: 8 shots -> SHRUNK, collectible')
    # let the full shrink lifetime expire -> eyeball (120 + 3*240 frames)
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES + 3 * C.SHRINK_LIFE_PHASE_FRAMES + 5):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('shrunk species-3 monster did not become an eyeball (state=%d)'
             % m.state)
    else:
        ok('shrunk species-3 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
def main():
    print('--- enemy species foundation + species-3 pilot ---')
    test_dispatch_distinct_handlers()
    test_species8_remap_and_invalid_types()
    test_sp3_round11_trace()
    test_sp3_landing_turn()
    test_sp3_hit_reaction()
    test_sp3_hit_reaction_expiry()
    test_sp3_hit_pose_cadence_native()
    test_sp3_probe_holds_on_ground()
    test_geometry()
    test_per_round_art()
    test_sp3_draw_uses_round_bank()
    test_sp3_lifecycle()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL ENEMY SPECIES CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
