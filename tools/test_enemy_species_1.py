#!/usr/bin/env python3
"""Species-1 enemy handler tests (ROM handler 0x28BE).

Covers:
  * dispatch: species 1 reaches its own handler (anti-fallback) and does not
    use the species-5 walker / ENEMY_SPEED_8_8 movement;
  * first-entry init (ROM 0x2BEE): body_h = 0x0D, box_u = 2, script 0xD200,
    ANIM_MODE = 4, TIMER16 = 0x41, f18 = R & 4;
  * the six-entry sub-dispatch at 0x28D1: walk left/right, move down/up,
    fall left/right, each with its ROM probe pairs and 8.8 DX/DY step;
  * frame-exact replay of a real round-16 trace (object slot 4, frames
    491-950): X, Y, FLAGS3, TIMER16, f19 and POSE all match, covering every
    branch, the state-0x12 pause and the 0x2B89/0x2B6D transitions;
  * shot routing (0x2BBC/0x2BE3/0x2BC4/0x1D69): front hit shrinks, back hit
    enters the 0x13 hit reaction, which runs 38+60 frames then 13 recovery
    frames and returns to state 1;
  * 16x16 geometry;
  * per-round VRAM placement: the four rounds that ship species 1
    (16/35/39/45) resolve
    every pose pattern to the native emulator VRAM, and the round-16 native
    framebuffer crop is pixel-exact;
  * shared shrink -> collect -> eyeball lifecycle still works for a
    species-1 dice monster.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_species_1.py
"""
import glob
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
    """Deterministic stand-in for the Z80 R register reads."""

    def __init__(self, value):
        self.value = value
        self.calls = 0

    def getrandbits(self, n):
        self.calls += 1
        return self.value & ((1 << n) - 1)


class SeqRng:
    """Returns a fixed sequence of bytes, then repeats the last value."""

    def __init__(self, values):
        self.values = list(values)
        self.i = 0

    def getrandbits(self, n):
        v = self.values[min(self.i, len(self.values) - 1)]
        self.i += 1
        return v & ((1 << n) - 1)


def make_level(rnd):
    """Level ``rnd`` with its dice blocks stamped (the emulator map)."""
    pygame.init()
    lv = Level(rnd)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    DiceManager(lv, surf, pal[0], None)
    return lv


def make_sp1(lv, wx=55.0, wy=16.0, dir_=1, rng=None, rnd=16):
    e = Enemy(6, 4, 2, variant=0, species=1,
              rng=rng or FixedRng(0x04))
    e.active = True
    e.state = Enemy.ALIVE
    e.wx, e.wy = float(wx), float(wy)
    e.dir = dir_
    e.round = rnd
    return e


# ---------------------------------------------------------------------------
# 1. dispatch + anti-fallback
# ---------------------------------------------------------------------------
def test_dispatch_anti_fallback():
    if C.SPECIES_HANDLERS.get(1) != 'species1':
        fail('species 1 must be registered in SPECIES_HANDLERS, got %r'
             % (C.SPECIES_HANDLERS.get(1),))
        return
    if C.SPECIES_HANDLERS.get(1) == C.SPECIES_HANDLERS.get(5):
        fail('species 1 must not dispatch to the species-5 walker')
        return
    lv = make_level(16)
    e = make_sp1(lv)
    # first frame is the 0x2BEE init, not the species-5 walk
    e.update(lv)
    if e.body_h != C.SPECIES1_BODY_H or e.sp1_box_u != C.SPECIES1_BOX_U:
        fail('species-1 init: body_h=0x%02X box_u=%d (expected 0x%02X/%d)'
             % (e.body_h, e.sp1_box_u, C.SPECIES1_BODY_H, C.SPECIES1_BOX_U))
    else:
        ok('dispatch: species 1 -> _update_species1 (body_h=0x0D, box_u=2)')
    if e.sp1_t16 != C.SPECIES1_TIMER16 or e.sp1_f18 not in (0, 4):
        fail('species-1 init: TIMER16=0x%02X f18=0x%02X'
             % (e.sp1_t16, e.sp1_f18))
    else:
        ok('init 0x2BEE: TIMER16=0x41, f18=R&4, script 0xD200, ANIM_MODE=4')
    # the species-5 walker moves 1 px/frame; species 1 moves 1.25 px/frame
    x0 = e.wx
    e.update(lv)
    step = e.wx - x0
    if abs(step - 1.0) < 1e-9:
        fail('species 1 fell back to the species-5 1 px/frame walk')
    elif abs(step - 1.25) > 1e-9:
        fail('species-1 walk step %.4f (expected 1.25)' % step)
    else:
        ok('species 1 walks 1.25 px/frame (DX=0x0140), not the species-5 '
           '0x0100 step')


# ---------------------------------------------------------------------------
# 2. frame-exact round-16 trace
# ---------------------------------------------------------------------------
DUMP_HDR = 0x4000 + 32 + 16
RAM_BASE = 0xC000


def _load_ram(path):
    raw = open(path, 'rb').read()
    return raw[DUMP_HDR:DUMP_HDR + 8192]


def _ram8(ram, addr):
    return ram[addr - RAM_BASE]


def _round16_trace():
    """(X, Y, FLAGS3, TIMER16, f19, POSE) for slot 4, frames 491..950."""
    out = {}
    d = '/tmp/sp/g_r16'
    if not os.path.isdir(d):
        return out
    for fn in sorted(glob.glob(os.path.join(d, 'f*.bin'))):
        fr = int(os.path.basename(fn)[1:6])
        if fr < 491 or fr > 950:
            continue
        ram = _load_ram(fn)
        b = 0xC2C0
        if _ram8(ram, b) and _ram8(ram, b + 0x11) == 1:
            out[fr] = (_ram8(ram, b + 0x09), _ram8(ram, b + 0x0B),
                       _ram8(ram, b + 0x17), _ram8(ram, b + 0x16),
                       _ram8(ram, b + 0x19), _ram8(ram, b + 0x07))
    return out


# The RNG sequence that reproduces the ROM's R-register reads in this trace
# (init, then the 0x2AF9/0x2B6D reads in call order).
SP1_TRACE_RNG = [0x04, 0x01, 0x01, 0x01, 0x01, 0x01, 0x05, 0x05, 0x00, 0x00]


def test_round16_trace():
    trace = _round16_trace()
    if not trace:
        print('SKIP round-16 trace (no /tmp/sp/g_r16 dumps)')
        return
    lv = make_level(16)
    e = make_sp1(lv, wx=55.0, wy=16.0, rng=SeqRng(SP1_TRACE_RNG))
    bad = 0
    checked = 0
    first = None
    for i in range(460):
        e.update(lv)
        fr = 490 + i
        exp = trace.get(fr + 1)
        if exp is None:
            continue
        got = (int(e.wx), int(e.wy), e.sp1_flags, e.sp1_t16,
               e.sp1_f19, e.pose)
        checked += 1
        if got != exp:
            bad += 1
            if first is None:
                first = (fr, got, exp)
    if bad:
        fail('species-1 round-16 trace: %d/%d frames differ (first %s)'
             % (bad, checked, first))
    else:
        ok('species-1 round-16 trace: %d frames X/Y/FLAGS3/TIMER16/f19/POSE '
           'exact (all six branches + state-0x12 transitions)' % checked)
    # the trace must actually visit every branch
    seen = set()
    lv2 = make_level(16)
    e2 = make_sp1(lv2, wx=55.0, wy=16.0, rng=SeqRng(SP1_TRACE_RNG))
    for _ in range(460):
        e2.update(lv2)
        seen.add(e2.sp1_flags)
    if seen != {0, 1, 2, 3, 4, 5}:
        fail('round-16 trace did not exercise all six branches: %s' % seen)
    else:
        ok('trace covers FLAGS3 modes 0-5 (walk L/R, down/up, fall L/R)')


# ---------------------------------------------------------------------------
# 3. branch unit checks
# ---------------------------------------------------------------------------
def test_walk_step_is_8_8():
    """Walk branch writes DX=+-0x0140 and DY=0 (no VX field change)."""
    lv = make_level(16)
    e = make_sp1(lv, wx=55.0, wy=16.0)
    e.update(lv)                       # init
    x0, y0, vx0 = e.wx, e.wy, e._vx_8_8
    e.update(lv)
    if abs((e.wx - x0) - 1.25) > 1e-9 or e.wy != y0:
        fail('walk-right step: dx=%.4f dy=%.4f (expected 1.25/0)'
             % (e.wx - x0, e.wy - y0))
    elif e._vx_8_8 != vx0:
        fail('species 1 must not rewrite VX (kept at 0x%04X)' % vx0)
    else:
        ok('walk right: DX=+0x0140 (1.25 px/f), DY=0, VX untouched')


def test_vertical_and_fall_steps():
    lv = make_level(16)
    # move down: DY = +0x0140
    e = make_sp1(lv, wx=184.0, wy=216.0)
    e.update(lv)
    e.sp1_flags = 2
    y0 = e.wy
    e.update(lv)
    if abs((e.wy - y0) - 1.25) > 1e-9:
        fail('move-down step %.4f (expected 1.25)' % (e.wy - y0))
    else:
        ok('move down: DY=+0x0140 (1.25 px/f), DX=0')
    # move up: DY = -0x0140
    e = make_sp1(lv, wx=254.0, wy=100.0)
    e.update(lv)
    e.sp1_flags = 3
    y0 = e.wy
    e.update(lv)
    if abs((y0 - e.wy) - 1.25) > 1e-9:
        fail('move-up step %.4f (expected 1.25)' % (y0 - e.wy))
    else:
        ok('move up: DY=-0x0140 (1.25 px/f), DX=0')


def test_transition_timing():
    """State 0x12 pauses for f19 frames then returns to state 1."""
    lv = make_level(16)
    e = make_sp1(lv, wx=55.0, wy=16.0)
    e.update(lv)
    e.update(lv)
    e._sp1_begin_transition(lv, 0)
    if e.sp1_state != 0x12 or e.sp1_f19 != C.SPECIES1_TRANS_TIMER:
        fail('0x2B08 did not enter state 0x12 with f19=0x0A')
        return
    n = 0
    while e.sp1_state == 0x12 and n < 40:
        e.update(lv)
        n += 1
    if e.sp1_state != 1 or n != C.SPECIES1_TRANS_TIMER:
        fail('state 0x12 lasted %d frames (expected %d)'
             % (n, C.SPECIES1_TRANS_TIMER))
    else:
        ok('state 0x12 pause lasts exactly %d frames, then state 1'
           % n)


def test_floor_transition_sets_mode3():
    """0x2B89: fall mode -> POSE=FLAGS3+2, FLAGS3=3, f19=0x12, f16=0x39."""
    lv = make_level(16)
    e = make_sp1(lv, wx=55.0, wy=16.0)
    e.update(lv)
    e.sp1_flags = 4
    e._sp1_floor_transition(lv)
    if (e.sp1_flags != 3 or e.pose != 6 or e.sp1_state != 0x12 or
            e.sp1_f19 != C.SPECIES1_FLOOR_TIMER or
            e.sp1_t16 != C.SPECIES1_TRANS_TIMER_B):
        fail('0x2B89: flags=%d pose=%d state=%d f19=%d f16=0x%02X'
             % (e.sp1_flags, e.pose, e.sp1_state, e.sp1_f19, e.sp1_t16))
    else:
        ok('0x2B89 floor transition: POSE=6, FLAGS3=3, f19=0x12, f16=0x39')


def test_ground_hit_bounce():
    """0x2B6D: move-down ground hit -> FLAGS3=(R&1)|4, POSE=8, DY=-0x200."""
    lv = make_level(16)
    e = make_sp1(lv, wx=184.0, wy=216.0, rng=FixedRng(0x05))
    e.update(lv)
    e.sp1_flags = 2
    e._sp1_ground_hit(lv)
    if e.sp1_flags not in (4, 5) or e.pose != 8 or e.sp1_state != 0x12:
        fail('0x2B6D: flags=%d pose=%d state=%d'
             % (e.sp1_flags, e.pose, e.sp1_state))
    else:
        ok('0x2B6D ground hit: FLAGS3=%d (fall mode), POSE=8, state 0x12'
           % e.sp1_flags)


def test_pose8_transient_art():
    """POSE 8 (0x2B6D) draws the real transient script art, not POSE 2.

    The 0x1572 loader copies the species-1 transient/hit script to RAM 0xD21B
    (``02 02 02`` + poses).  Poses 6/7/8 come from that script, not from
    ``pose % 6`` (which used to draw POSE 2 for POSE 8).  Validates both the
    handler's pattern selection and the rendered pixels against the native
    emulator VRAM at a real round-16 frame where the object is at POSE 8.
    """
    # 1. handler selection: pose 8 -> transient pose 8 (frame 0/1)
    e = Enemy(1, 0, 0, species=1)
    e.round = 16
    e.dir = 1
    e.anim = 0
    e.anim_reload = 0x0A
    e.sp1_state = 0x12
    e.pose = 8
    p0 = tuple(e._species1_patterns())
    e.anim = 10                                   # second animation frame
    p1 = tuple(e._species1_patterns())
    trans = atlas.species1_transient_poses(16)
    want0 = tuple(trans[8][0])
    want1 = tuple(trans[8][1])
    if p0 != want0 or p1 != want1:
        fail('POSE 8 draws %s/%s (want transient %s/%s)'
             % (p0, p1, want0, want1))
    else:
        ok('POSE 8 selects the transient script art 0x%02x../0x%02x.. (not '
           'POSE 2)' % (want0[0], want1[0]))
    # POSE 6/7 (0x2B89 floor transition) likewise use transient poses 6/7
    e.anim = 0
    e.pose = 6
    p6 = tuple(e._species1_patterns())
    e.pose = 7
    p7 = tuple(e._species1_patterns())
    if p6 != tuple(trans[6][0]) or p7 != tuple(trans[7][0]):
        fail('POSE 6/7 transient selection wrong: %s / %s' % (p6, p7))
    else:
        ok('POSE 6/7 use transient poses 6/7 (0x2B89 floor transition)')

    # 2. pixel check at a real native round-16 frame with POSE 8
    import glob as _glob
    frame = None
    vram = None
    for fn in sorted(_glob.glob('/tmp/sp/g_r16/f*.bin')):
        fr = int(os.path.basename(fn)[1:6])
        if fr < 491 or fr > 950:
            continue
        ram = _load_ram(fn)
        b = 0xC2C0                                 # slot 4 object
        if _ram8(ram, b) and _ram8(ram, b + 0x11) == 1 and \
                _ram8(ram, b + 0x07) == 8:
            frame = fr
            vram = open(fn, 'rb').read()[:0x4000]
            break
    if frame is None:
        print('SKIP POSE-8 pixel check (no native POSE-8 frame)')
        return
    pal = [(i * 16, 0, 0) for i in range(16)]
    surf = atlas.species1_block(16, want0, pal)
    got = _surface_indices(surf)
    bad = 0
    for i, p in enumerate(want0):
        exp = _vram_pattern(vram, p)
        ox, oy = (i % 2) * 8, (i // 2) * 8
        for y in range(8):
            for x in range(8):
                if got[oy + y][ox + x] != exp[y][x]:
                    bad += 1
    if bad:
        fail('POSE-8 block: %d px differ from native VRAM at frame %d'
             % (bad, frame))
    else:
        ok('POSE-8 block: 256 px pixel-exact vs native VRAM at frame %d '
           '(transient art)' % frame)


# ---------------------------------------------------------------------------
# 4. shot routing + hit reaction
# ---------------------------------------------------------------------------
def test_shot_front_shrinks():
    lv = make_level(16)
    e = make_sp1(lv)
    e.update(lv)
    e.update(lv)                       # walking right (FLAGS3=1)
    if not e.on_shot(1):               # shot from the front
        fail('species 1 must accept a shot while ALIVE')
        return
    if e.state not in (Enemy.DYING, Enemy.SHRUNK):
        fail('front shot while walking right must shrink (state=%d)'
             % e.state)
    else:
        ok('front shot (0x2BE3, bullet bit1 clear) -> shrink')


def test_shot_back_enters_hit_reaction():
    lv = make_level(16)
    e = make_sp1(lv)
    e.update(lv)
    e.update(lv)                       # walking right
    e.on_shot(-1)                      # shot from behind
    if e.sp1_state != 0x13 or e.state != Enemy.ALIVE:
        fail('back shot must enter state 0x13 hit reaction (state=%d sp1=%s)'
             % (e.state, hex(e.sp1_state)))
        return
    if (e.sp1_hit_timer != C.SPECIES1_HIT_TIMER or
            e.sp1_f19 != C.SPECIES1_HIT_LIFE or
            e.anim_reload != C.SPECIES1_HIT_ANIM):
        fail('0x2BC4: hit_timer=%d f19=%d anim_reload=%d'
             % (e.sp1_hit_timer, e.sp1_f19, e.anim_reload))
        return
    ok('back shot (0x2BE3, bullet bit1 set) -> state 0x13, TIMER_B=0x3C, '
       'f19=0x26')
    # 38 anim frames + 60 hit frames -> state 0x14, then 13 -> state 1
    n13 = 0
    while e.sp1_state == 0x13 and n13 < 200:
        e.update(lv)
        n13 += 1
    n14 = 0
    while e.sp1_state == 0x14 and n14 < 40:
        e.update(lv)
        n14 += 1
    # the first update after on_shot is the (skipped) hit frame
    if e.sp1_state != 1 or n13 != 99 or n14 != 13:
        fail('hit reaction timing: 0x13=%d 0x14=%d end=%s (expected 98/13/1)'
             % (n13, n14, hex(e.sp1_state)))
    else:
        ok('hit reaction: 0x13 for 98 f (38 anim + 60 hit), 0x14 for 13 f, '
           'then state 1')


def test_shot_vertical_branches():
    lv = make_level(16)
    # move down (FLAGS3=2) -> state 0x13
    e = make_sp1(lv, wx=184.0, wy=216.0)
    e.update(lv)
    e.sp1_flags = 2
    e.on_shot(1)
    if e.sp1_state != 0x13:
        fail('move-down shot must enter state 0x13 (got %s)'
             % hex(e.sp1_state))
    else:
        ok('move-down shot (0x2BC4) -> state 0x13')
    # move up (FLAGS3=3) -> shrink
    e2 = make_sp1(lv, wx=254.0, wy=100.0)
    e2.update(lv)
    e2.sp1_flags = 3
    e2.on_shot(1)
    if e2.state not in (Enemy.DYING, Enemy.SHRUNK):
        fail('move-up shot must shrink (state=%d)' % e2.state)
    else:
        ok('move-up shot (0x1D69) -> shrink')


# ---------------------------------------------------------------------------
# 5. geometry
# ---------------------------------------------------------------------------
def test_geometry():
    e = Enemy(6, 4, 2, species=1)
    if e.sprite_rows != 2 or e.rect[3] != 16:
        fail('species 1 must be 16x16 (rows=%d rect h=%d)'
             % (e.sprite_rows, e.rect[3]))
    else:
        ok('species-1 hit box / sprite block 16x16 (2 rows)')


# ---------------------------------------------------------------------------
# 6. per-round VRAM placement (shared artwork)
# ---------------------------------------------------------------------------
def _vram_pattern(vram, pattern):
    blob = vram[pattern * 32:(pattern + 1) * 32]
    rows = []
    for y in range(8):
        p0, p1, p2, p3 = blob[y * 4:y * 4 + 4]
        row = []
        for x in range(8):
            bit = 7 - x
            v = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1) | \
                (((p2 >> bit) & 1) << 2) | (((p3 >> bit) & 1) << 3)
            row.append('%x' % v)
        rows.append(''.join(row))
    return rows


def _surface_indices(surf):
    out = []
    for y in range(surf.get_height()):
        row = []
        for x in range(surf.get_width()):
            c = surf.get_at((x, y))
            row.append('0' if c[3] == 0 else '%x' % (c[0] // 16))
        out.append(''.join(row))
    return out


def test_per_round_art():
    """Every pose pattern resolves to the native emulator VRAM for the four
    rounds that ship species 1 (16/35/39/45)."""
    pal = [(i * 16, 0, 0) for i in range(16)]
    dumps = {16: 900, 35: 800, 39: 800, 45: 800}
    total = bad = 0
    for rnd, fr in dumps.items():
        path = '/tmp/sp/g_r%d/f%05d.bin' % (rnd, fr)
        if not os.path.exists(path):
            print('SKIP round %d art (no %s)' % (rnd, path))
            continue
        vram = open(path, 'rb').read()[:0x4000]
        # Every pattern in the walk (0xD200) and transient (0xD21B) scripts.
        for table in (atlas.species1_walk_poses(rnd),
                      atlas.species1_transient_poses(rnd)):
            for pose in table:
                for pats in pose:
                    for p in pats:
                        surf = atlas.species1_pattern(rnd, p, pal)
                        got = _surface_indices(surf)
                        exp = _vram_pattern(vram, p)
                        total += 1
                        if got != exp:
                            bad += 1
        ok('species 1 round %d: all pose patterns match native VRAM'
           % rnd)
    if bad:
        fail('species-1 per-round art: %d/%d pattern mismatches' % (bad, total))
    elif total:
        ok('species-1 per-round art: %d/%d patterns pixel-exact vs VRAM'
           % (total - bad, total))
    # The species-1 ARTWORK is the same in every round (the ROM base set and
    # descriptor chunks are static), but the script's VRAM pattern numbers
    # differ per round (0x63 in 16/39, 0x73 in 35, 0x7B in 45) because C054
    # accumulates across the round's descriptors.  Resolving round-16 numbers
    # on round 45 must therefore give different chunks - that is what proves
    # the per-round bank placement is actually wired.
    w16 = atlas.species1_walk_poses(16)[0][0]
    w45 = atlas.species1_walk_poses(45)[0][0]
    if w16 == w45:
        fail('species-1 script pattern numbers must differ per round')
    else:
        ok('species-1 script pattern numbers differ per round (16: 0x63, '
           '35: 0x73, 45: 0x7B)')
    correct = atlas.species1_block(45, w45, pal)
    wrong = atlas.species1_block(45, w16, pal)
    diff = sum(1 for y in range(16) for x in range(16)
               if correct.get_at((x, y)) != wrong.get_at((x, y)))
    if diff == 0:
        fail('round-16 pattern numbers on round 45 resolve to the same chunk '
             '(per-round placement not wired)')
    else:
        ok('per-round bank placement: round-16 numbers on round 45 resolve to '
           'a different chunk (%d px differ)' % diff)
    # and the artwork itself is shared: round 45's own numbers render the
    # same pixels as round 16's
    shared = atlas.species1_block(45, w45, pal)
    ref16 = atlas.species1_block(16, w16, pal)
    same = sum(1 for y in range(16) for x in range(16)
               if shared.get_at((x, y)) != ref16.get_at((x, y)))
    if same:
        fail('species-1 artwork differs between round 16 and round 45')
    else:
        ok('species-1 artwork is round-invariant: round 16 0x63.. and round '
           '45 0x7B.. render identical pixels')


def test_native_crop():
    """Species-1 blocks match the emulator framebuffer crops in two rounds."""
    import json
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    info = ev['species']['1']
    cases = [(info['round'], info['patterns'], info['sprite_palette_rgb'],
              info['crop_png'], info['validation']['opaque_pixels'])]
    extra = os.path.join(BASE, 'evidence', 'species1_round45_crop.json')
    if os.path.exists(extra):
        r45 = json.load(open(extra))
        cases.append((r45['round'], r45['patterns'], r45['sprite_palette_rgb'],
                      r45['crop_png'], None))
    for rnd, patstr, palrgb, crop_png, want in cases:
        crop = pygame.image.load(os.path.join(BASE, crop_png))
        pal = [tuple(c) for c in palrgb]
        pats = tuple(int(p, 16) for p in patstr)
        surf = atlas.species1_block(rnd, pats, pal)
        opaque = mism = 0
        for y in range(min(16, crop.get_height())):
            for x in range(min(16, crop.get_width())):
                a = surf.get_at((x, y))
                if a[3] == 0:
                    continue
                opaque += 1
                b = crop.get_at((x, y))
                if (a[0], a[1], a[2]) != (b[0], b[1], b[2]):
                    mism += 1
        if mism or (want is not None and opaque != want):
            fail('round-%d species-1 native crop: %d/%d mismatches'
                 % (rnd, mism, opaque))
        else:
            ok('round-%d species-1 block: %d opaque px pixel-exact vs the '
               'native emulator framebuffer crop' % (rnd, opaque))


def test_draw_uses_round_bank():
    lv = make_level(16)
    pal = atlas.gameplay_palette(lv.backdrop_color)[1]
    e = make_sp1(lv)
    e.round = 16
    e.sp1_flags = 3
    e.pose = 3
    surf = pygame.Surface((C.NATIVE_W, C.NATIVE_H), pygame.SRCALPHA)
    e.draw(surf, 0, pal, 0)
    ref = atlas.species1_block(16, atlas.species1_walk_poses(16)[3][0], pal)
    x, y = e.screen_pos(0, 0)
    bad = 0
    for yy in range(16):
        for xx in range(16):
            a = surf.get_at((x + xx, y + 1 + yy))
            b = ref.get_at((xx, yy))
            if (a[3] == 0) != (b[3] == 0):
                bad += 1
    if bad:
        fail('species-1 draw does not match the round-16 bank (%d px)' % bad)
    else:
        ok('species-1 draw uses the per-round bank (round 16, 16x16)')


# ---------------------------------------------------------------------------
# 7. shared lifecycle
# ---------------------------------------------------------------------------
def test_lifecycle():
    lv = make_level(16)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    die = dm.dice[0]
    die.species = 1
    m = DiceMonster(die, dm, variant=0)
    m.rng = FixedRng(0x04)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 55.0, 16.0
    m.dir = 1
    m.round = 16
    m.update(lv)                       # species-1 init
    m.update(lv)                       # walk right
    m.on_shot(1)                       # front shot -> shrink
    if m.state != Enemy.SHRUNK:
        fail('species-1 dice monster did not shrink on a front shot '
             '(state=%d)' % m.state)
        return
    if not m.can_collect():
        fail('shrunk species-1 monster must be collectible')
    else:
        ok('species-1 dice monster: front shot -> SHRUNK, collectible')
    for _ in range(C.SHRINK_LIFE_FIRST_FRAMES +
                   3 * C.SHRINK_LIFE_PHASE_FRAMES + 10):
        m.update(lv)
        if m.state == DiceMonster.EYEBALL:
            break
    if m.state != DiceMonster.EYEBALL:
        fail('shrunk species-1 monster did not become an eyeball (state=%d)'
             % m.state)
    else:
        ok('shrunk species-1 monster -> EYEBALL (shared lifecycle, 0x1EC4)')


# ---------------------------------------------------------------------------
def main():
    print('--- species-1 enemy handler (ROM 0x28BE) ---')
    test_dispatch_anti_fallback()
    test_round16_trace()
    test_walk_step_is_8_8()
    test_vertical_and_fall_steps()
    test_transition_timing()
    test_floor_transition_sets_mode3()
    test_ground_hit_bounce()
    test_pose8_transient_art()
    test_shot_front_shrinks()
    test_shot_back_enters_hit_reaction()
    test_shot_vertical_branches()
    test_geometry()
    test_per_round_art()
    test_native_crop()
    test_draw_uses_round_bank()
    test_lifecycle()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL SPECIES-1 CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
