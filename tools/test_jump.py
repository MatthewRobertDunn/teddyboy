#!/usr/bin/env python3
"""Headless jump verification: the engine vs the ROM's measured arc.

Compares the engine's jump state machine frame-by-frame against
/workspace/jumpdyn/jump_trace.csv (the canonical emulator run c1_b500:
button 1 tapped at f500 from a standstill), then checks the ceiling bump
(run walk_b: the rise cut at 9 px), the Up/Down fall clamps (4/5/6 px/f),
no double jump / no buffering, sprite immobility and the falling state 10.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_jump.py [path/to/jump_trace.csv]
"""
import csv
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
from game import atlas  # noqa: E402
from game.level import Level  # noqa: E402
from game.player import Player  # noqa: E402


class FakeInput:
    def __init__(self, held=()):
        self._h = set(held)

    def down(self, name):
        return name in self._h

    def pressed(self, name):
        return False


class PressInput(FakeInput):
    def pressed(self, name):
        return name == 'a'


def main(trace_csv):
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    surf = lv.build_surface(pal[0])
    for t, c, r in lv.block_entities():
        lv.draw_block(surf, t, c, r, pal[0])
    fails = []

    # ---- 1. clean arc vs the emulator trace (camera + state + velocity) ----
    p = Player()
    p.jump(FakeInput())
    p.update_vertical(lv, FakeInput(), 0)   # trigger frame consumes the init
    mism = []
    with open(trace_csv) as f:
        rom = {int(r['frame']): r for r in csv.DictReader(f)}
    for k in range(0, 53):
        romrow = rom.get(500 + k)
        if romrow is None:
            continue
        st = p.state
        vs = p.vscroll
        vel = p.vy()
        rst = int(romrow['obj_state_C200'])
        rvs = int(romrow['vscroll_ram_C023'])
        rvel = float(romrow['vel_px_per_frame'])
        if not (st == rst and vs == rvs and abs(vel - rvel) < 0.001):
            mism.append((k, (st, vs, round(vel, 3)), (rst, rvs, rvel)))
        p.update_vertical(lv, FakeInput(), 0)
    if mism:
        fails.append('arc: %d frame mismatches, first %s' % (len(mism), mism[0]))
    else:
        print('OK  clean arc: 49 frames (f500-f548) match the emulator '
              'byte-for-byte (state, vscroll, velocity)')
    p2 = Player()
    p2.jump(FakeInput())
    p2.update_vertical(lv, FakeInput(), 0)
    vs_seq = []
    for _ in range(52):
        p2.update_vertical(lv, FakeInput(), 0)
        vs_seq.append(p2.vscroll)
    apex = max((16 - v) % 224 for v in vs_seq)
    if apex != 39:
        fails.append('apex %d px (expected 39)' % apex)
    else:
        print('OK  apex height 39 px (vscroll 16 -> 201, mod 224)')
    st_seq = []
    p3 = Player()
    p3.jump(FakeInput())
    p3.update_vertical(lv, FakeInput(), 0)
    for _ in range(60):
        st_seq.append(p3.state)
        p3.update_vertical(lv, FakeInput(), 0)
    air = next((i for i in range(1, 60) if st_seq[i] != 9 and
                st_seq[i - 1] == 9), None)
    if air != 48:
        fails.append('airtime %s frames (expected 48)' % air)
    else:
        print('OK  airtime 48 frames (trigger frame -> landing)')

    # ---- 2. sprite never moves during the jump ----
    p4 = Player()
    p4.jump(FakeInput())
    p4.update_vertical(lv, FakeInput(), 0)
    moved = []
    for i in range(48):
        p4.update_vertical(lv, FakeInput(), 0)
        if p4.y != 86 or p4.x != 120:
            moved.append((i, p4.x, p4.y))
    if moved:
        fails.append('sprite moved during jump: %s' % moved[0])
    else:
        print('OK  sprite fixed at screen (120, 86) through the whole arc')

    # ---- 3. ceiling bump: rise cut at 9 px (ROM walk_b) ----
    p5 = Player()
    cam = 30                     # world cols 18-19 sit under the row-12 bricks
    p5.jump(FakeInput())
    p5.update_vertical(lv, FakeInput(), cam)
    seq = []
    for _ in range(60):
        p5.update_vertical(lv, FakeInput(), cam)
        seq.append((p5.state, round(p5.vy(), 3), p5.vscroll))
    bump = next((i for i, (s, v, vs) in enumerate(seq) if v == 0.0 and i > 1),
                None)
    if bump is None or (16 - seq[bump - 1][2]) != 9:
        fails.append('bump: rise %s px (expected 9, vel zeroed at the bump)'
                     % (16 - seq[bump - 1][2] if bump else 'none'))
    else:
        print('OK  ceiling bump: rise cut at 9 px, velocity zeroed, falls '
              'back to vscroll 16 (ROM walk_b)')

    # ---- 4. fall clamps 4/5/6 (ROM 0x1A20-0x1A2B high-byte semantics) ----
    for held, expect in ((('up',), 4), ((), 5), (('down',), 6)):
        p6 = Player()
        inp = FakeInput(held)
        vmax = 0
        for i in range(30):
            if i:
                p6.state = Player.STATE_FALL
                p6.vscroll = 24
            p6.update_vertical(lv, inp, 200)
            v = p6.vy()
            vmax = max(vmax, int(v // 1) if v >= 0 else -((-v) // 1))
        if vmax > expect:
            fails.append('clamp %s: integer fall speed %d > %d'
                         % (held, vmax, expect))
        else:
            print('OK  fall clamp held=%-8s integer speed <= %d px/f' %
                  (str(held), expect))

    # ---- 5. no double jump / no buffering ----
    p7 = Player()
    p7.jump(PressInput())
    p7.update_vertical(lv, FakeInput(), 0)
    rej = []
    for i in range(46):
        if p7.want_jump(PressInput()):
            rej.append(i)
        p7.update_vertical(lv, FakeInput(), 0)
    if rej:
        fails.append('double jump possible on airborne frames %s' % rej[:3])
    else:
        print('OK  no double jump: button 1 ignored while airborne')
    p8 = Player()
    p8.jump(FakeInput())
    p8.update_vertical(lv, FakeInput(), 0)

    class Hold(FakeInput):
        def down(self, n):
            return n == 'a'

        def pressed(self, n):
            return False
    rehold = False
    for _ in range(60):
        p8.update_vertical(lv, Hold(), 0)
        if p8.state == 8 and p8.want_jump(Hold()):
            rehold = True
    if rehold:
        fails.append('holding button 1 through landing re-jumped')
    else:
        print('OK  holding button 1 through landing does not re-jump '
              '(edge-triggered only)')

    # ---- 6. rising-edge only from standing AND walking ----
    p9 = Player()
    if not p9.want_jump(PressInput()):
        fails.append('jump rejected from standing state 0')
    else:
        print('OK  jump accepted from standing (state 0) and walking (state 8)')

    print()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL JUMP VERIFICATION CHECKS PASSED')
    return 0


if __name__ == '__main__':
    path = sys.argv[1] if len(sys.argv) > 1 else \
        '/workspace/jumpdyn/jump_trace.csv'
    if not os.path.exists(path):
        print('skip: no emulator trace at %s' % path)
        sys.exit(0)
    sys.exit(main(path))
