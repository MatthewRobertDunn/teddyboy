#!/usr/bin/env python3
"""Vertical landing oscillation tests for the Teddy Boy SMS remake.

Reproduces the Y-axis oscillation that occurred when landing within certain
world-Y ranges (vscroll >= 144, i.e. feet world-Y >= 32 after wrap) and
verifies the fix in ``Player._snap_to_row``.

The bug: ``_snap_to_row`` applied ``& 0xF8`` to the *raw* vscroll+112 before
the mod-224 wrap.  When vscroll+112 >= 256 the mask could round to a
*different tile row* than the wrapped value, so after landing the feet jumped
to the row above.  If that row was empty the grounded support check failed on
the next frame, the player fell, landed again at the same vscroll, and the
cycle repeated — visible as a grounded/falling oscillation.

Root cause evidence (ROM sub_0630h / sub_0646h): the ROM's collision cell
lookup computes ``row = ((vscroll + offset) mod 224) >> 3`` — the mod-224
happens *before* any masking, so the tile row is always preserved.  The
snap-to-row helper must do the same.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_vertical_landing.py
"""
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
import game.constants as C  # noqa: E402


class FakeInput:
    def __init__(self, held=()):
        self._h = set(held)

    def down(self, name):
        return name in self._h

    def pressed(self, name):
        return False


def main():
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    surf = lv.build_surface(pal[0])
    for t, c, r in lv.block_entities():
        lv.draw_block(surf, t, c, r, pal[0])

    fails = []

    # --------------------------------------------------------------- test 1
    # _snap_to_row must preserve the feet tile row for every vscroll 0..223.
    # The old formula changed the row for vscroll >= 144.
    for vscroll in range(C.VSCROLL_WRAP):
        p = Player()
        p.vscroll = vscroll
        feet_before = (vscroll + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF) % C.VSCROLL_WRAP
        tile_before = feet_before // C.TILE
        p._snap_to_row()
        feet_after = (p.vscroll + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF) % C.VSCROLL_WRAP
        tile_after = feet_after // C.TILE
        if tile_before != tile_after:
            fails.append(f'snap_row_change: vscroll={vscroll} tile {tile_before}->{tile_after}')
    if not fails:
        print('OK  snap preserves tile row for all 224 vscroll values')
    else:
        print(f'FAIL snap row changes: {len(fails)} cases, first {fails[0]}')

    # --------------------------------------------------------------- test 2
    # Specific landing positions on level 1 that oscillated before the fix.
    # vscroll=152: feet land on row 5 (solid 0x83 platform), old snap moved
    # them to row 1 (empty) -> support check failed -> fall -> re-land -> ...
    oscillation_cases = []
    for vscroll in range(C.VSCROLL_WRAP):
        p = Player()
        p.vscroll = vscroll
        p.state = Player.STATE_FALL
        p.fsub = 1
        p.vacc = 0x0500
        # landing frame
        if p.cell_solid(lv, 0, 0x70):
            p.state = Player.STATE_GROUNDED
            p._snap_to_row()
            # next frame support check
            if not p.cell_solid(lv, 0, 0x70):
                oscillation_cases.append(vscroll)
    if oscillation_cases:
        fails.append(f'oscillation at vscroll={oscillation_cases}')
    else:
        print('OK  no oscillation at any of 224 landing vscroll values')

    # --------------------------------------------------------------- test 3
    # Level-1 row directly above the start player (row 15, empty).
    # Player starts at vscroll=16, feet at row 16 (solid platform).
    # A jump that lands with vscroll in the wrap-affected range must not
    # oscillate.  We test the specific vscroll=152 case from the user report.
    p = Player()
    p.vscroll = 152
    p.state = Player.STATE_FALL
    p.fsub = 1
    p.vacc = 0x0500
    if not p.cell_solid(lv, 0, 0x70):
        fails.append('vscroll=152: feet not solid (unexpected)')
    else:
        p.state = Player.STATE_GROUNDED
        p._snap_to_row()
        if not p.cell_solid(lv, 0, 0x70):
            fails.append('vscroll=152: after snap feet not solid (oscillation)')
        else:
            print('OK  vscroll=152 landing stays grounded (row 5 platform)')

    # --------------------------------------------------------------- test 4
    # Wrap-seam landings: vscroll near 223/0 boundary.
    for vscroll in [220, 221, 222, 223, 0, 1, 2, 3]:
        p = Player()
        p.vscroll = vscroll
        p.state = Player.STATE_FALL
        p.fsub = 1
        p.vacc = 0x0500
        if p.cell_solid(lv, 0, 0x70):
            p.state = Player.STATE_GROUNDED
            p._snap_to_row()
            if not p.cell_solid(lv, 0, 0x70):
                fails.append(f'wrap seam vscroll={vscroll}: oscillation')
    if not any('wrap seam' in f for f in fails):
        print('OK  wrap-seam landings (vscroll 220-3) stable')

    # --------------------------------------------------------------- test 5
    # Normal jump trajectory must remain ROM-faithful: the canonical arc
    # from vscroll=16 must still land at vscroll=16 with state 8.
    p = Player()
    p.jump(FakeInput())
    p.update_vertical(lv, FakeInput(), 0)   # trigger frame
    for _ in range(48):
        p.update_vertical(lv, FakeInput(), 0)
    if p.state != Player.STATE_GROUNDED:
        fails.append(f'jump arc: state={p.state} (expected 8)')
    if p.vscroll != 16:
        fails.append(f'jump arc: vscroll={p.vscroll} (expected 16)')
    if not fails:
        print('OK  canonical jump arc lands at vscroll=16, state 8 (48 frames)')

    # --------------------------------------------------------------- result
    if fails:
        print(f'\n{len(fails)} FAILURES:')
        for f in fails:
            print(f'  - {f}')
        return 1
    print('\nAll vertical landing tests passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())