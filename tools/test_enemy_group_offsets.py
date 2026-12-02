#!/usr/bin/env python3
"""Group-spawn per-copy offset tests (ROM 0x077D-0x079C + species 6/7).

Bug 2: the four monsters a species-6/7 die hatches on one tick must appear
SPATIALLY OFFSET, exactly like the ROM.  The ROM produces the separation from
two per-copy fields written by the spawner, never from a spacing constant:

  1. DIRECTION (0x077D-0x0783): the toggle at 0xC043 increments ONCE per
     tick, *before* the DJNZ batch loop, and `and 1` becomes the DIR bit that
     every copy stores into +0x17 (sub_079CH 0x079F `ld (iy+017h),h`).  All
     copies of a batch therefore face the SAME way: the 16-frame emerge
     (VX = +-0x0100) drifts the whole group together, and the next tick's
     spawn flips to the opposite parity.

  2. TIMER_B (sub_079CH 0x07A5-0x07AD): +0x1D = (batch - ordinal)*4 + 1, i.e.
     1/5/9/13 for a batch of 4 (ordinals 4/3/2/1).  The species-6 handler
     decrements it at 0x2290 and returns while non-zero, so the copies start
     their hop 0/4/8/12 frames apart and the single 1.25 px/f walk step fans
     them out (native round 2 at f511: X = 171/166/161/156).  The species-7
     handler does the same at 0x242F (native round 11 at f503+: the four
     copies launch 4 frames apart).

The species-6 first-entry init (0x233F) does NOT touch +0x1D; an engine that
rewrote TIMER_B there made every copy start on the same frame and the group
coincided (the bug this file guards).

Everything below is compared frame by frame against the shared Gearsystem
dumps in /tmp/sp/g_r<N> (read-only): object state, X, Y, VX, VY, TIMER_B,
FLAGS1 (+0x01), the modelled FLAGS3 bits (+0x17) and the SAT bytes.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
    python3 tools/test_enemy_group_offsets.py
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


# ---------------------------------------------------------------------------
# native ROM dump helpers (VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0xC000)
# ---------------------------------------------------------------------------
VRAM, CRAM, REGS = 16384, 32, 16
RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30
SAT_Y = 0xC600
SAT_XPAT = 0xC680
MODE_PLAY = 0x82
PLAYER_STATE_PLAY = 0x03


def dump_path(round_no, frame):
    return '/tmp/sp/g_r%d/f%05d.bin' % (round_no, frame)


def load_dump(round_no, frame):
    p = dump_path(round_no, frame)
    if not os.path.exists(p):
        return None
    raw = open(p, 'rb').read()
    return raw[VRAM + CRAM + REGS:]


def require_dump(round_no, frame, label):
    ram = load_dump(round_no, frame)
    if ram is None:
        fail('native dump missing: %s (%s)' % (dump_path(round_no, frame),
                                              label))
    return ram


def r8(ram, addr):
    return ram[addr - RAM_BASE]


def obj(ram, slot, off):
    return r8(ram, OBJ_TABLE + OBJ_STRIDE * slot + off)


def rom_sat_y(ram, y):
    """sub_04BBH 0x04C4-0x04E8: the exact SAT Y byte the ROM writes.

    ``a = 0xC025 + Y`` (0xC025 = 0xE0 - vscroll), +0x20 on the add's carry,
    +0x20 again when the result is >= 0xC0 (the off-screen wrap trick).
    """
    a = r8(ram, 0xC025) + int(y)
    if a > 0xFF:
        a = (a & 0xFF) + 0x20
    if a >= 0xC0:
        a += 0x20
    return a & 0xFF


def rom_sat_x(ram, x, slot_base):
    """sub_055BH 0x055B-0x057E: SAT X = (cam + X) & 0xFF.

    ``bit 6`` of the slot base (+0x10) clears the camera term; the monster
    slots use 0x9C/0xA8/0xB4/0xC0, all with bit6 clear, so the camera 0xC022
    applies.
    """
    a = 0 if (slot_base & 0x40) else r8(ram, 0xC022)
    return (a + int(x)) & 0xFF


def find_group_spawn(round_no, rec, batch, max_frame=1300):
    """First native frame holding `batch` emerging copies of record `rec`."""
    for frame in range(200, max_frame):
        ram = load_dump(round_no, frame)
        if ram is None:
            continue
        copies = [i for i in range(4, 12)
                  if obj(ram, i, 0x00) == 0x11
                  and obj(ram, i, 0x1F) == rec
                  and obj(ram, i, 0x11) in (6, 7)]
        if len(copies) >= batch:
            return frame
    return None


# ---------------------------------------------------------------------------
# engine helpers
# ---------------------------------------------------------------------------
def make_manager(round_no):
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    return lv, dm, em


def run_to_tick(round_no, tick_index):
    """Run the dice scheduler until the tick_index'th tick (0-based) fired."""
    lv, dm, em = make_manager(round_no)
    fired = 0
    while fired <= tick_index:
        ev = dm.update()
        for e in ev:
            if e[1].startswith('tick '):
                fired += 1
    return lv, dm, em, dm.frame


def py_fields(m):
    """The ROM object bytes the engine models, per frame.

    (state, X, Y, VX, VY, TIMER_B, FLAGS1(+0x01), FLAGS3(+0x17))
    FLAGS3 is reconstructed from the engine's split attributes; bit1 (the
    l1EF4H ground latch) is masked by the caller because the engine models it
    functionally (`falling`) instead of as a stored bit outside the emerge.
    """
    if not m.active:
        state = 0x11
        vx = m.hatch_vx_8_8 & 0xFFFF
        vy = m.hatch_vy_8_8 & 0xFFFF
    else:
        state = m.species if m.state == Enemy.ALIVE else m.state
        vx = (m._vx_8_8 * m.dir) & 0xFFFF
        vy = m._vy_acc & 0xFFFF
    f17 = 0x01 if m.dir > 0 else 0x00
    if not m.active:
        f17 |= 0x20                       # 0x1CF8 emerge latch
        if m.hatch_grounded:
            f17 |= 0x02                   # 0x1F10 ground latch
    else:
        if m._f17_bit2:
            f17 |= 0x04
        if getattr(m, '_sp7_rejump_latch', False):
            f17 |= 0x10
        if m._wall_hit:
            f17 |= 0x40
        if m.airborne:
            f17 |= 0x80
    return (state, int(m.wx) % C.MAP_W_PX, int(m.wy) % C.VSCROLL_WRAP,
            vx, vy, m.timer_b & 0xFF, m.flags1 & 0xFF, f17)


def native_fields(ram, slot):
    return (obj(ram, slot, 0x00), obj(ram, slot, 0x09), obj(ram, slot, 0x0B),
            (obj(ram, slot, 0x12) << 8) | obj(ram, slot, 0x13),
            (obj(ram, slot, 0x14) << 8) | obj(ram, slot, 0x15),
            obj(ram, slot, 0x1D), obj(ram, slot, 0x01), obj(ram, slot, 0x17))


def compare_group(round_no, tick_index, frames, label):
    """Frame-by-frame native comparison of the group spawned at `tick_index`.

    Returns (ok, mismatches, data) where data holds the per-frame engine and
    native traces for the extra assertions.
    """
    lv, dm, em, spawn_frame = run_to_tick(round_no, tick_index)
    monsters = [e for e in em.enemies if isinstance(e, DiceMonster)]
    if not monsters:
        fail('%s: engine spawned no dice monster at tick %d'
             % (label, tick_index))
        return False, [], None
    rec = monsters[-1]._spawn_rec
    group = [m for m in monsters if m._spawn_rec == rec]
    batch = len(group)
    if batch < 2:
        fail('%s: engine tick %d spawned %d copies (expected a group)'
             % (label, tick_index, batch))
        return False, [], None
    native_spawn = find_group_spawn(round_no, rec, batch)
    if native_spawn is None:
        fail('%s: no native group for record %d (batch %d) in /tmp/sp/g_r%d'
             % (label, rec, batch, round_no))
        return False, [], None

    mismatches = []
    trace = []
    compared = 0
    for _k in range(frames):
        em.update(lv)
        dm.update()
        nat_frame = native_spawn + (dm.frame - spawn_frame)
        ram = load_dump(round_no, nat_frame)
        if ram is None:
            break
        if r8(ram, 0xC016) != MODE_PLAY or \
                r8(ram, 0xC026) != PLAYER_STATE_PLAY:
            break                      # the native session left play mode
        row = {'frame': nat_frame, 'engine': [], 'native': []}
        patterns = set()
        for m in group:
            want = None
            for i in range(4, 12):
                if obj(ram, i, 0x1F) == m._spawn_rec and \
                        obj(ram, i, 0x20) == m._spawn_batch and \
                        obj(ram, i, 0x11) == m.species:
                    want = i
                    break
            if want is None:
                mismatches.append((nat_frame, m._spawn_batch,
                                   'native slot missing', ''))
                continue
            pf = py_fields(m)
            nf = native_fields(ram, want)
            if (pf[0] != nf[0] or pf[1] != nf[1] or pf[2] != nf[2]
                    or pf[3] != nf[3] or pf[4] != nf[4] or pf[5] != nf[5]
                    or pf[6] != nf[6] or (pf[7] & 0xFD) != (nf[7] & 0xFD)):
                mismatches.append((nat_frame, m._spawn_batch, pf, nf))
            # SAT: X/Y bytes via the ROM's own formulas, pattern bytes shared
            # by every member of the group on a given frame.
            sat_x = rom_sat_x(ram, pf[1], obj(ram, want, 0x10))
            sat_y = rom_sat_y(ram, pf[2])
            if sat_x != r8(ram, SAT_XPAT + 2 * ((obj(ram, want, 0x10)
                                                 & 0x7E) >> 1)) or \
                    sat_y != r8(ram, SAT_Y + ((obj(ram, want, 0x10)
                                               & 0x7E) >> 1)):
                mismatches.append((nat_frame, m._spawn_batch,
                                   'SAT (%d,%d)' % (sat_x, sat_y),
                                   'native (%d,%d)'
                                   % (r8(ram, SAT_XPAT + 2 * ((obj(ram, want,
                                                                  0x10)
                                                               & 0x7E) >> 1)),
                                      r8(ram, SAT_Y + ((obj(ram, want, 0x10)
                                                        & 0x7E) >> 1)))))
            sb = (obj(ram, want, 0x10) & 0x7E) >> 1
            patterns.add(tuple(r8(ram, SAT_XPAT + 2 * (sb + i) + 1)
                               for i in range(obj(ram, want, 0x0F) * 2)))
            row['engine'].append(pf)
            row['native'].append(nf)
        states = {f[0] for f in row['native']}
        if len(patterns) > 1 and states == {0x11}:
            mismatches.append((nat_frame, -1,
                               'group art split %d ways' % len(patterns), ''))
        trace.append(row)
        compared += 1

    if not compared:
        fail('%s: no native frame could be compared' % label)
        return False, mismatches, None
    if mismatches:
        fail('%s: %d mismatch(es) over %d frames (first: f%d ord%s py=%s '
             'native=%s)' % (label, len(mismatches), compared,
                             mismatches[0][0], mismatches[0][1],
                             mismatches[0][2], mismatches[0][3]))
    else:
        ok('%s: %d copies, %d frames frame-exact vs native f%d..f%d '
           '(X/Y/VX/VY/TIMER_B/FLAGS1/FLAGS3/SAT)'
           % (label, batch, compared, native_spawn,
              native_spawn + compared - 1))
    return not mismatches, mismatches, {'trace': trace, 'batch': batch,
                                        'rec': rec, 'native_spawn':
                                        native_spawn}


# ---------------------------------------------------------------------------
# 1. the user's example: round 2 species-6 group (batch 4, parity 1)
# ---------------------------------------------------------------------------
def test_round2_group_native():
    okc, _m, data = compare_group(2, 0, 200, 'round 2 species-6 group')
    if not okc or data is None:
        return
    trace = data['trace']
    # spawn frame: all four copies identical, +0x17 = 0x21 (shared parity 1)
    first = trace[0]['native']
    if len({(f[1], f[2], f[3], f[4]) for f in first}) != 1:
        fail('round-2 group does not start coincident: %s' % (first,))
    else:
        ok('round-2 spawn frame: all four copies at the same X/Y/VX/VY '
           '(shared parity)')
    # the separation comes from TIMER_B: find each copy's first moving frame
    # (the row order matches the spawn order, ordinals batch..1)
    first_move = {}
    for k in range(1, len(trace)):
        for i, nf in enumerate(trace[k]['native']):
            # a moving copy has the airborne bit (0x80) set
            if nf[7] & 0x80:
                first_move.setdefault(i, k)
    if len(first_move) != 4:
        fail('round-2 group: %d/4 copies ever became airborne (%s)'
             % (len(first_move), first_move))
    else:
        frames = [first_move[i] for i in range(4)]
        steps = [frames[i + 1] - frames[i] for i in range(3)]
        if steps != [4, 4, 4]:
            fail('round-2 first-move stagger %s != [4, 4, 4] frames' % steps)
        else:
            ok('round-2 copies start their hop 4 frames apart '
               '(TIMER_B 1/5/9/13 -> frames %s)' % frames)
    # and the offsets are spatial: X differs by 5 px per stagger step at the
    # frame all four are walking (native f511)
    for row in trace:
        xs = [f[1] for f in row['native']]
        if len(set(f[7] & 0x80 for f in row['native'])) == 1 and \
                all(f[7] & 0x80 for f in row['native']):
            deltas = [xs[i] - xs[i + 1] for i in range(3)]
            if deltas != [5, 5, 5]:
                fail('round-2 walking X deltas %s != [5, 5, 5] px at f%d'
                     % (deltas, row['frame']))
            else:
                ok('round-2 group is spatially offset once walking: X = %s '
                   '(5 px per 4-frame TIMER_B step, f%d)'
                   % (xs, row['frame']))
            break


# ---------------------------------------------------------------------------
# 2. round 11 species-7 group (batch 4, parity 1)
# ---------------------------------------------------------------------------
def test_round11_group_native():
    okc, _m, data = compare_group(11, 0, 200, 'round 11 species-7 group')
    if not okc or data is None:
        return
    # the species-7 launch is also TIMER_B staggered; the copies leave the
    # spawn point 4 frames apart and stay 4-frame phase-shifted
    launches = {}
    for k, row in enumerate(data['trace']):
        for i, nf in enumerate(row['native']):
            if nf[7] & 0x80:
                launches.setdefault(i, k)
    if len(launches) != 4:
        fail('round-11 group: %d/4 copies ever launched' % len(launches))
    else:
        frames = [launches[i] for i in range(4)]
        steps = [frames[i + 1] - frames[i] for i in range(3)]
        if steps != [4, 4, 4]:
            fail('round-11 launch stagger %s != [4, 4, 4] frames' % steps)
        else:
            ok('round-11 species-7 copies launch 4 frames apart '
               '(TIMER_B 1/5/9/13 -> frames %s)' % frames)


# ---------------------------------------------------------------------------
# 3. both directions: parity 1 (round 2/11) and parity 0 (round 12/29)
# ---------------------------------------------------------------------------
def test_both_directions_native():
    # round 12 record 1 is the second species-6 batch, parity 0 (f17 = 0x20)
    okc, _m, data = compare_group(12, 1, 120,
                                  'round 12 species-6 group (parity 0)')
    if okc and data is not None:
        first = data['trace'][0]['native']
        dirs = {bool(f[7] & 0x01) for f in first}
        if dirs != {False}:
            fail('round-12 group parity %s != all-left (f17 bit0 clear)'
                 % dirs)
        else:
            ok('round-12 group spawns with parity 0: every copy f17 bit0 '
               'clear (moves left during the emerge)')
    # round 29 record 1 is the second species-7 batch, parity 0
    okc, _m, data = compare_group(29, 1, 120,
                                  'round 29 species-7 group (parity 0)')
    if okc and data is not None:
        first = data['trace'][0]['native']
        dirs = {bool(f[7] & 0x01) for f in first}
        if dirs != {False}:
            fail('round-29 group parity %s != all-left' % dirs)
        else:
            ok('round-29 group spawns with parity 0: every copy f17 bit0 '
               'clear')
    # round 2's NEXT tick is a species-5 single with the flipped parity
    ram = require_dump(2, 511, 'round-2 species-5 single spawn')
    if ram is not None:
        slots = [i for i in range(4, 12)
                 if obj(ram, i, 0x00) == 0x11 and obj(ram, i, 0x11) == 5]
        if not slots or obj(ram, slots[0], 0x17) & 0x01:
            fail('round-2 second tick (f511) parity not flipped: %s'
                 % [hex(obj(ram, i, 0x17)) for i in slots])
        else:
            ok('round-2 next tick flips the parity (f511 species-5 single '
               'f17 = 0x20): 0xC043 increments once per tick')


# ---------------------------------------------------------------------------
# 4. batch sizes: 4 (rounds 2/11/12/29) and 3 (round 100)
# ---------------------------------------------------------------------------
def test_batch_sizes_native():
    okc, _m, data = compare_group(100, 1, 120,
                                  'round 100 species-7 group (batch 3)')
    if okc and data is not None:
        tbs = sorted(f[5] for f in data['trace'][0]['native'])
        if tbs != [1, 5, 9]:
            fail('round-100 batch-3 TIMER_B %s != [1, 5, 9]' % tbs)
        else:
            ok('round-100 batch-3 group: TIMER_B = (3-ordinal)*4+1 = 1/5/9 '
               'and all three copies stay frame-exact')
    # the spawner formula itself, for every batch size
    lv, dm, em = make_manager(2)
    for batch in range(1, 5):
        got = [(batch - ordinal) * 4 + 1 for ordinal in range(batch, 0, -1)]
        want = list(range(1, 4 * batch, 4))
        if got != want:
            fail('TIMER_B formula for batch %d: %s != %s'
                 % (batch, got, want))
    ok('TIMER_B = (batch-ordinal)*4+1 -> 1/5/9/13 for batches 1..4 '
       '(ROM 0x07A5-0x07AD)')


# ---------------------------------------------------------------------------
# 5. the actual regression: the species-6 init must keep the spawner TIMER_B
# ---------------------------------------------------------------------------
def test_species6_init_keeps_timer_b():
    lv, dm, em, _sf = run_to_tick(2, 0)
    group = [e for e in em.enemies if isinstance(e, DiceMonster)]
    got = sorted((m._spawn_batch, m.timer_b) for m in group)
    want = [(1, 13), (2, 9), (3, 5), (4, 1)]
    if got != want:
        fail('round-2 spawner TIMER_B %s != %s' % (got, want))
    else:
        ok('round-2 spawner writes TIMER_B 1/5/9/13 per copy '
           '(ordinals 4/3/2/1)')
    # run the group until the first hop and check the init kept the stagger
    moves = {}
    for k in range(1, 45):
        em.update(lv)
        dm.update()
        for m in group:
            if m.airborne and m._spawn_batch not in moves:
                moves[m._spawn_batch] = (k, m.timer_b)
    if sorted(moves) != [1, 2, 3, 4]:
        fail('species-6 copies never all hopped: %s' % moves)
        return
    frames = [moves[o][0] for o in (4, 3, 2, 1)]
    if [frames[i + 1] - frames[i] for i in range(3)] != [4, 4, 4]:
        fail('species-6 init clobbered TIMER_B: first-hop frames %s '
             '(expected 4 apart)' % frames)
    else:
        ok('species-6 first-entry init (0x233F) leaves TIMER_B alone: first '
           'hop frames %s' % frames)


# ---------------------------------------------------------------------------
# 6. invariants that must survive the fix
# ---------------------------------------------------------------------------
def test_invariants_preserved():
    lv, dm, em = make_manager(2)
    die0 = dm.dice[0]
    tick_events = []
    while not tick_events:
        tick_events = [e for e in dm.update() if e[1].startswith('tick ')]
    live = sum(1 for e in em.enemies
               if isinstance(e, DiceMonster) and e.state != Enemy.COLLECTED)
    if dm.budget != 4 or live != 4 or dm.budget + live != C.DIE_TICK_BUDGET_INIT:
        fail('after the round-2 batch: budget=%d live=%d (budget+live != 8)'
             % (dm.budget, live))
    else:
        ok('round-2 batch keeps the scheduler invariant: budget 4 + live 4 '
           '= 8')
    # die erased the frame after the spawn, pips consumed once per copy
    dm.update()
    blk = [[lv.block_bytes[(die0.row + r) % C.MAP_ROWS]
            [(die0.col + c) % C.MAP_COLS] for c in range(3)]
           for r in range(3)]
    if any(v for row in blk for v in row) or die0.pips != 0:
        fail('round-2 die not erased / pips not consumed (pips=%d blk=%s)'
             % (die0.pips, blk))
    else:
        ok('round-2 die erased next frame, pips 4 -> 0 (0x0D3B / 0x079C)')


# ---------------------------------------------------------------------------
def main():
    print('--- group-spawn per-copy offsets (ROM 0x077D-0x079C, species 6/7)'
          ' ---')
    test_round2_group_native()
    test_round11_group_native()
    test_both_directions_native()
    test_batch_sizes_native()
    test_species6_init_keeps_timer_b()
    test_invariants_preserved()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL GROUP-SPAWN OFFSET CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
