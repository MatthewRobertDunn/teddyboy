#!/usr/bin/env python3
"""Native-arc regression: replay the emulator's own runs through the engine.

The engine's vertical probe model is checked byte-for-byte against the
per-frame RAM dumps in /workspace/jumpdyn/runs (Gearsystem libretro, the
authoritative native traces - see /workspace/jumpdyn/answer.md):

  c1_b500  stand-still jump tap at f500   (jump_trace.csv, canonical 48 f arc)
  c4_left  standing jump at f460 with LEFT held from f460 (drift + fall-
           through + landing on the row-24 band at vscroll 80)
  walk_b   jump at f460 while walking RIGHT; the rise is cut at 9 px by the
           row-12 bricks (ceiling bump, velocity zeroed at f464)

For each run the engine replays the same input from the same spawn
(vscroll 16, cam = the run's f-start camera byte 0xC024) and must match
obj_state_C200, vscroll_ram_C023 and the 8.8 velocity C214:C215 on every
frame.  The horizontal camera is only compared when the run's walk phase
is reproduced (the drift tests in test_jump_arc.py cover the cadence).

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_native_arcs.py
"""
import os
import re
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

from game.level import Level  # noqa: E402
from game.player import Player  # noqa: E402
import game.constants as C  # noqa: E402

RUNS = '/workspace/jumpdyn/runs'
VRAM, CRAM, REGS, RAM = 16384, 32, 16, 8192
HDR = VRAM + CRAM + REGS

fails = []


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


def ok(msg):
    print('OK  ' + msg)


class In:
    def __init__(self, held=()):
        self._h = set(held)

    def down(self, name):
        return name in self._h

    def pressed(self, name):
        return False


def native_rows(run, lo, hi):
    d = os.path.join(RUNS, run)
    fs = sorted(int(re.match(r'f(\d+)\.bin$', f).group(1))
                for f in os.listdir(d) if re.match(r'f\d+\.bin$', f))
    out = []
    for f in fs:
        if f < lo or f > hi:
            continue
        raw = open(os.path.join(d, 'f%05d.bin' % f), 'rb').read()
        r = raw[HDR:HDR + RAM]
        g = lambda a: r[a - 0xC000]
        st = g(0xC200)
        vhi, vlo = g(0xC214), g(0xC215)
        vel = (vhi * 256 + vlo - 65536) / 256 if vhi >= 128 else (vhi * 256 + vlo) / 256
        out.append((f, st, round(vel, 3), g(0xC023), g(0xC024)))
    return out


def replay(run, lo, hi, held, cam0):
    """Replay *run* frames [lo, hi] in the engine and compare to the dumps."""
    nat = native_rows(run, lo, hi)
    lv = Level(1)
    p = Player()
    p.state = p.STATE_GROUNDED
    p.vscroll = 16
    cam = cam0 % C.MAP_W_PX
    inp = In(held)
    p.jump(inp)                       # the press frame (ROM 0x1834)
    mism = []
    landed = None
    for i, (f, nst, nvel, nvs, ncam) in enumerate(nat):
        # per-frame order as in scenes/play.py: walk handler, then the
        # vertical update (the trigger frame consumes jsub with no advance)
        c0 = cam
        d = p.walk_input(lv, inp, c0, vscroll=p.vscroll)
        cam = (cam + d) % C.MAP_W_PX
        p.update_vertical(lv, inp, c0)
        est, evs, evel = p.state, p.vscroll, round(p.vy(), 3)
        if nst == 9:
            # airborne arc: state, vscroll and velocity must match exactly
            if not (nst == est and nvs == evs and abs(nvel - evel) < 0.001):
                mism.append((f, (est, evel, evs), (nst, nvel, nvs)))
        else:
            # the first non-airborne frame is the landing: the vscroll must
            # match (the engine's state-8 covers the ROM's 8/0 standing
            # sub-states and the 8->10 ledge transition, which are the
            # grounded state machine, not the vertical probe model)
            landed = (f, evs, nvs)
            break
    return len(nat), mism, landed


def load_native_map(lv, run, frame):
    """Stamp a run's RAM map (0xC800..0xCB7F, which already contains the
    entity/dice block bytes) into *lv* so the replay sees the same solid
    cells as the emulator."""
    raw = open(os.path.join(RUNS, run, 'f%05d.bin' % frame), 'rb').read()
    mp = raw[HDR + 0x800:HDR + 0x800 + 28 * 32]
    lv.map = [[mp[r * 32 + c] for c in range(32)] for r in range(28)]
    lv.block_bytes = [[mp[r * 32 + c] for c in range(32)] for r in range(28)]
    lv.eff = [row[:] for row in lv.map]


def replay_walk_jump(run, trig, held, span=60):
    """Replay one jump from *run* starting at the trigger frame *trig* with
    *held* held, using the native RAM map, and compare state, vscroll,
    velocity AND camera - the airborne 3-row wall block (l1aa6h) shows up as
    a camera stall that a 2-row probe would not produce.  Returns
    (n_frames, mismatches)."""
    d = os.path.join(RUNS, run)
    fs = sorted(int(re.match(r'f(\d+)\.bin$', f).group(1))
                for f in os.listdir(d) if re.match(r'f\d+\.bin$', f))
    D = {}
    for f in fs:
        if trig - 1 <= f <= trig + span:
            raw = open(os.path.join(d, 'f%05d.bin' % f), 'rb').read()
            r = raw[HDR:HDR + RAM]
            vhi, vlo = r[0x214], r[0x215]
            vel = ((vhi * 256 + vlo - 65536) / 256 if vhi >= 128
                   else (vhi * 256 + vlo) / 256)
            D[f] = (r[0x200], round(vel, 3), r[0x23], r[0x24], r[0x213])
    lv = Level(1)
    load_native_map(lv, run, trig - 1)
    p = Player()
    p.state = p.STATE_GROUNDED
    p.vscroll = D[trig - 1][2]
    p.walk_frac = D[trig - 1][4]
    cam = D[trig - 1][3] % C.MAP_W_PX
    inp = In(held)
    p.jump(inp)                       # the press frame
    mism = []
    n = 0
    for f in range(trig, trig + span + 1):
        if f not in D:
            continue
        n += 1
        nst, nvel, nvs, ncam, _ = D[f]
        c0 = cam
        dstep = p.walk_input(lv, inp, c0, vscroll=p.vscroll)
        cam = (cam + dstep) % C.MAP_W_PX
        p.update_vertical(lv, inp, c0)
        if not (nst == p.state and nvs == p.vscroll
                and abs(nvel - p.vy()) < 0.001 and ncam == cam):
            mism.append((f, (p.state, round(p.vy(), 3), p.vscroll, cam),
                         (nst, nvel, nvs, ncam)))
        if nst != 9:                  # stop at the landing frame
            break
    return n, mism


def main():
    pygame.init()
    # c1_b500: canonical standing jump, press at f500, cam 0, no direction
    n, mism, land = replay('c1_b500', 500, 560, (), 0)
    if mism or not land or land[1] != land[2]:
        fail('c1_b500: %d mismatches, first %s, landing eng vscroll %s rom %s'
             % (len(mism), mism[0] if mism else None,
                land[1] if land else None, land[2] if land else None))
    else:
        ok('c1_b500: airborne arc matches the emulator byte-for-byte '
           '(state, vscroll, velocity), lands at f%d vscroll %d '
           '(48 f arc, apex 39 px)' % (land[0], land[2]))

    # c4_left: standing jump with LEFT held from the press, cam 255 at f460
    n, mism, land = replay('c4_left', 460, 515, ('left',), 255)
    if mism or not land or land[1] != land[2]:
        fail('c4_left: %d mismatches, first %s, landing eng vscroll %s rom %s'
             % (len(mism), mism[0] if mism else None,
                land[1] if land else None, land[2] if land else None))
    else:
        ok('c4_left: airborne arc matches byte-for-byte (state, vscroll, '
           'velocity), lands at f%d vscroll %d (drift + fall-through)'
           % (land[0], land[2]))

    # walk_b: jump while walking RIGHT, cam 27 at f460; the rise is cut at
    # 9 px by the row-12 bricks (ceiling bump, velocity zeroed at f464)
    n, mism, land = replay('walk_b', 460, 500, ('right',), 27)
    if mism or not land or land[1] != land[2]:
        fail('walk_b: %d mismatches, first %s, landing eng vscroll %s rom %s'
             % (len(mism), mism[0] if mism else None,
                land[1] if land else None, land[2] if land else None))
    else:
        ok('walk_b: airborne arc matches byte-for-byte - ceiling bump cuts '
           'the rise at 9 px (vscroll 16 -> 7), velocity zeroed, lands at '
           'f%d vscroll %d' % (land[0], land[2]))

    # sweep_b_walk: RIGHT held the whole time, jump taps every 6 f.  The
    # first jump (trigger f446, cam 8) drifts right into the dice block at
    # col 20: the native cam stalls at 30 from f474 while the 2-row probe
    # rows are clear - only the 3rd row (r+2, l1aa6h `ld b,003h`) is solid.
    # Replay with the native RAM map and compare the camera too.
    n, mism = replay_walk_jump('sweep_b_walk', 446, ('right',))
    if mism:
        fail('sweep_b_walk f446 jump: %d/%d mismatches, first f%d eng%s '
             'rom%s' % (len(mism), n, mism[0][0], mism[0][1], mism[0][2]))
    else:
        ok('sweep_b_walk f446 jump: %d frames match byte-for-byte including '
           'the CAMERA - the airborne 3-row block (l1aa6h) stalls the drift '
           'at cam 30 exactly like the emulator' % n)

    # the same, approaching from the LEFT (c4_left f460): the drift is
    # never wall-blocked, but the camera must still match frame-by-frame
    n, mism = replay_walk_jump('c4_left', 460, ('left',), span=48)
    if mism:
        fail('c4_left f460 jump (cam compare): %d/%d mismatches, first f%d '
             'eng%s rom%s' % (len(mism), n, mism[0][0], mism[0][1], mism[0][2]))
    else:
        ok('c4_left f460 jump: %d frames match byte-for-byte including the '
           'camera (left wall approach during ascent/fall)' % n)

    if fails:
        print('\n%d FAILURES' % len(fails))
        sys.exit(1)
    print('\nALL NATIVE-ARC REGRESSION CHECKS PASSED')


if __name__ == '__main__':
    main()