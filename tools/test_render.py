"""Pixel-exact render + collision tests for the disappearing-wall fix.

Verifies that the engine's level surface matches the emulator reference
frame f00500.bin byte-for-byte in all wall/platform/decoration pixels
(only animating dice-face pixels may differ), and that the collision
map treats the two rows below every 0x80 as solid.
"""
import os
import sys
import json

# Allow running from repo root:  python3 tools/test_render.py
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pygame  # noqa: E402
pygame.init()
pygame.display.set_mode((256, 192))

from game import atlas  # noqa: E402
import game.constants as C  # noqa: E402
from game.level import Level  # noqa: E402

# Reference frame from the emulator oracle (/tmp/r3/f00500.bin):
# round 1, vscroll=16, hscroll=0.  The RAM map array at dump offset 0x800
# is the 28x32 nametable the ROM builds via RLE 0x0B77 -> expansion 0x0BB1
# -> decoration 0x0C62 -> copy 0x0E68.
REF_FRAME = '/tmp/r3/f00500.bin'

# Expected nametable tiles for the wall block at map row 4, cols 14-16
# (straight from VRAM 0x3800 of f00500.bin, see spec §2):
#   row 3: 02 03 03 01   (white top face)
#   row 4: 06 80 80 80   (side face + wall top tiles)
#   row 5: 06 81 81 81
#   row 6: 04 82 82 82
#   row 7: 03 03 03 01   (white top face of platform at row 8)
EXPECTED_NT = {
    (13, 3): 0x02, (14, 3): 0x03, (15, 3): 0x03, (16, 3): 0x01,
    (13, 4): 0x06, (14, 4): 0x80, (15, 4): 0x80, (16, 4): 0x80,
    (13, 5): 0x06, (14, 5): 0x81, (15, 5): 0x81, (16, 5): 0x81,
    (13, 6): 0x04, (14, 6): 0x82, (15, 6): 0x82, (16, 6): 0x82,
    (13, 7): 0x03, (14, 7): 0x03, (15, 7): 0x03, (16, 7): 0x01,
}


def test_level_1_pixel_exact():
    """Engine surface matches emulator f00500 in all non-dice pixels."""
    sys.path.insert(0, '/tmp/tb')
    from PIL import Image
    import dump as _dump
    import render as _romrender

    lvl = Level(1)
    rec = next(r for r in atlas.levels() if r['index'] == 1)
    pal = atlas.gameplay_palette(rec['backdrop_color'])[0]
    surf = lvl.build_surface(pal)
    for etype, col, row in lvl.block_entities():
        lvl.draw_block(surf, etype, col, row, pal)

    v, c, regs, ram = _dump.load(REF_FRAME)
    rom_img = _romrender.render(v, c, regs)

    # Convert engine surface to PIL for pixel comparison
    engine_rgb = pygame.image.tostring(surf, 'RGB')
    engine_img = Image.frombytes('RGB', (256, 224), engine_rgb)
    rom_rgb = rom_img.convert('RGB')

    # Dice-block regions (animating 3x3 faces — allowed to differ)
    # Entity (3,5):   x=24-47,  y=24-47
    # Entity (19,9):  x=152-175, y=56-79
    # Entity (3,21):  x=24-47,  y=152-175
    # Entity (19,25): x=152-175, y=184-191
    dice_regions = [
        (24, 47, 24, 47),
        (152, 175, 56, 79),
        (24, 47, 152, 175),
        (152, 175, 184, 191),
    ]

    non_dice_diffs = []
    for y in range(192):
        for x in range(256):
            ep = engine_img.getpixel((x, y + 16))
            rp = rom_rgb.getpixel((x, y))
            if ep != rp:
                in_dice = any(x1 <= x <= x2 and y1 <= y <= y2
                               for x1, x2, y1, y2 in dice_regions)
                if not in_dice:
                    non_dice_diffs.append((x, y, ep, rp))

    assert len(non_dice_diffs) == 0, \
        f'{len(non_dice_diffs)} non-dice pixel diffs: {non_dice_diffs[:5]}'


def test_wall_expansion_solidity():
    """The two cells below every 0x80 are solid (ROM 0x0BB1)."""
    lvl = Level(1)
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lvl.map[r][c] == 0x80:
                for k in (1, 2):
                    rr = (r + k) % C.MAP_ROWS
                    assert lvl.solid(c, rr), \
                        f'0x80 at ({c},{r}): cell ({c},{rr}) not solid!'


def test_platform_immunity():
    """0x83 platform bricks are immune to bullets (ROM 0x1C1E)."""
    lvl = Level(1)
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lvl.map[r][c] == 0x83:
                assert not lvl.breakable(c, r), \
                    f'0x83 at ({c},{r}) is breakable!'


def test_wall_breakability():
    """0x80-0x82 are breakable by bullets."""
    lvl = Level(1)
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lvl.map[r][c] in (0x80, 0x81, 0x82):
                assert lvl.breakable(c, r), \
                    f'0x{lvl.map[r][c]:02x} at ({c},{r}) not breakable!'


def test_nametable_tiles():
    """cell_tile() produces the exact nametable bytes from the ROM."""
    lvl = Level(1)
    for (c, r), expected in EXPECTED_NT.items():
        actual = lvl.cell_tile(c, r) & 0xFF  # strip base
        assert actual == expected, \
            f'cell_tile({c},{r}) = 0x{actual:02x}, expected 0x{expected:02x}'


def test_28_row_map():
    """The map has 28 rows x 32 cols."""
    lvl = Level(1)
    assert len(lvl.map) == 28, f'MAP_ROWS = {len(lvl.map)}, expected 28'
    for row in lvl.map:
        assert len(row) == 32, f'row length = {len(row)}, expected 32'


def test_levels_json_28_rows():
    """assets/levels.json has 28 rows for all 102 levels."""
    L = atlas.levels()
    assert len(L) == 102, f'{len(L)} levels, expected 102'
    for rec in L:
        assert len(rec['rows']) == 28, \
            f'level {rec["index"]}: {len(rec["rows"])} rows, expected 28'
        for row in rec['rows']:
            assert len(row) == 32, \
                f'level {rec["index"]}: row length {len(row)}, expected 32'


def test_collision_no_oscillation():
    """Walking across a wall does not produce grounded/fall flip.

    The wall at row 4, cols 14-16 must be 3 cells solid so the player
    lands on row 4 (not row 6, which would cause a fall-through oscillation).
    """
    lvl = Level(1)
    # Simulate: player feet at y=4*8=32 (top of wall), collision box 26px
    # The cell at row 4 is solid, row 5 is solid, row 6 is solid.
    # Player should be grounded at row 4 (feet at y=32-26=6).
    for c in range(14, 17):
        assert lvl.solid(c, 4), f'({c},4) should be solid (wall top)'
        assert lvl.solid(c, 5), f'({c},5) should be solid (wall mid)'
        assert lvl.solid(c, 6), f'({c},6) should be solid (wall bot)'
    # The cell above the wall (row 3) should NOT be solid
    for c in range(14, 17):
        assert not lvl.solid(c, 3), f'({c},3) should be air (above wall)'


if __name__ == '__main__':
    test_28_row_map()
    print('  ✓ 28-row map')
    test_levels_json_28_rows()
    print('  ✓ levels.json 28 rows (102 levels)')
    test_wall_expansion_solidity()
    print('  ✓ wall expansion solidity')
    test_platform_immunity()
    print('  ✓ 0x83 bullet immunity')
    test_wall_breakability()
    print('  ✓ 0x80-0x82 breakable')
    test_nametable_tiles()
    print('  ✓ nametable tile bytes match ROM')
    test_collision_no_oscillation()
    print('  ✓ collision: no oscillation across wall')
    test_level_1_pixel_exact()
    print('  ✓ level 1 pixel-exact vs emulator f00500 (0 non-dice diffs)')
    print('\nAll tests passed.')