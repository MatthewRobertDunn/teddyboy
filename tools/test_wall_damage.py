#!/usr/bin/env python3
"""Headless wall-damage tests driven through the REAL play-scene bullet path.

Covers:
  * the full bullet path (play._update_play) with the player standing on a
    valid platform, firing 3 shots that wear down and finally break a
    0x80 wall column (round 1, row 12, col 30 — the same wall measured in
    /tmp/shoot);
  * hits on the wall's middle (0x81) and bottom (0x82) cells, which the ROM
    reaches via the walk-down at 0x1C27 when the bullet's map row lands on
    r+1 or r+2 instead of r;
  * the torus-wrapped column (col 0 = col 31 wrapped), verifying that
    hit_tile / breakable / solid all honour col % MAP_COLS;
  * 0x83 platform immunity (ROM 0x1C1E `cp 0x83; ret nc`);
  * dice-block integrity — breaking a wall must not erase dice faces.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_wall_damage.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import main as game  # noqa: E402
from input import Input  # noqa: E402
from game.audio import Audio  # noqa: E402
from scenes.play import PlayScene  # noqa: E402
from game.level import Level  # noqa: E402
from game import atlas  # noqa: E402
import game.constants as C  # noqa: E402


def build_app():
    pygame.init()
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    return app


def setup_play(app, round_number=1):
    """Enter the play scene for *round_number* and return (app, ps, screen, inp)."""
    app.state.round = round_number
    app.set_scene('intro')
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    inp = Input(scripted=[(30, 34, 'start')])
    # step through the intro card
    for _ in range(60):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == 'play':
            break
    ps = app.scenes['play']
    return app, ps, screen, inp


# ---------------------------------------------------------------------------
# 1.  Real bullet path — 3 hits break the wall at row 12, col 30
# ---------------------------------------------------------------------------
def test_real_bullet_path_destruction(app):
    app, ps, screen, inp = setup_play(app)

    # Position the player on the row-16 platform, just left of the wall at
    # col 30.  cam=96  →  player cols 28/29, bullet starts at col 29 and
    # reaches col 30 on the 2nd frame after firing.
    # vscroll=16 (default) → bullet row = (98+16+3)//8 % 28 = 14 = the
    # virtual 0x82 cell of the wall column whose 0x80 is at row 12.
    ps.cam = 96
    ps.player.vscroll = 16
    ps.player.state = ps.player.STATE_GROUNDED
    ps.player.facing_left = False

    lvl = ps.level
    col, top_row = 30, 12

    assert lvl.map[top_row][col] == 0x80, \
        f'expected 0x80 at ({col},{top_row})'
    assert lvl.hits[top_row][col] == 0

    # Fire 3 shots with enough gap between them (fire_cooldown = 12 frames).
    # The bullet from shot N dies on the wall before shot N+1 is fired.
    fire_frames = [1, 30, 60]
    next_fire = iter(fire_frames)

    for frame in range(90):
        inp.update()
        # script the 'b' (fire) press on the exact frame
        if frame in fire_frames:
            inp.keys.add('script:b')
            inp.prev.discard('script:b')  # make pressed() see the edge
        else:
            inp.keys.discard('script:b')

        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)

    # After 3 hits the wall column must be cleared.
    assert lvl.hits[top_row][col] == 0, \
        f'counter should be reset after break, got {lvl.hits[top_row][col]}'
    for r in (top_row, (top_row + 1) % C.MAP_ROWS, (top_row + 2) % C.MAP_ROWS):
        assert lvl.map[r][col] == 0x00, \
            f'map[{r}][{col}] should be 0x00 after break, got {lvl.map[r][col]:02x}'
        assert not lvl.solid(col, r), \
            f'({col},{r}) should not be solid after break'

    # The neighbouring wall column (col 31) must still be intact.
    assert lvl.map[top_row][31] == 0x80, 'col 31 should still be 0x80'
    assert lvl.solid(31, top_row), 'col 31 should still be solid'

    print('  ✓ real bullet path: 3 hits broke the wall at (30,12)')


# ---------------------------------------------------------------------------
# 2.  Middle / bottom cell hits (ROM 0x1C27 walk-down)
# ---------------------------------------------------------------------------
def test_middle_bottom_cell_hits():
    """hit_tile must accept the virtual 0x81/0x82 cells, exactly as the ROM
    does when the bullet's map row lands on r+1 or r+2 (0x1C26 `ld b,a`
    + 0x1C27 `sbc hl,de` loop)."""
    lvl = Level(1)
    pal = atlas.gameplay_palette(lvl.backdrop_color)[0]
    lvl.build_surface(pal)

    col, top = 31, 12          # the second wall column of round 1
    assert lvl.map[top][col] == 0x80

    # hit the virtual 0x82 cell (row 14) twice, then the 0x80 cell (row 12)
    assert lvl.breakable(col, 14), 'virtual 0x82 must be breakable'
    assert lvl.breakable(col, 13), 'virtual 0x81 must be breakable'

    assert not lvl.hit_tile(col, 14), '1st hit should not break'
    assert lvl.hits[top][col] == 1
    assert not lvl.hit_tile(col, 13), '2nd hit should not break'
    assert lvl.hits[top][col] == 2
    assert lvl.hit_tile(col, 12), '3rd hit should break'
    assert lvl.hits[top][col] == 0

    for r in (top, (top + 1) % C.MAP_ROWS, (top + 2) % C.MAP_ROWS):
        assert lvl.map[r][col] == 0x00
        assert not lvl.solid(col, r)

    print('  ✓ middle/bottom cell hits: walk-down + 3-hit break')


def test_three_hits_all_on_bottom_cell():
    """All 3 hits on the same virtual 0x82 cell must also break the column."""
    lvl = Level(1)
    pal = atlas.gameplay_palette(lvl.backdrop_color)[0]
    lvl.build_surface(pal)

    col, top = 0, 12            # torus-wrapped column (col 31 wraps to 0)
    assert lvl.map[top][col] == 0x80, \
        f'expected wrapped 0x80 at ({col},{top})'

    for i in range(3):
        result = lvl.hit_tile(col, 14)  # virtual 0x82 cell
        if i < 2:
            assert not result, f'hit {i+1} should not break'
        else:
            assert result, '3rd hit should break'
        assert lvl.hits[top][col] == (0 if i == 2 else i + 1)

    for r in (top, (top + 1) % C.MAP_ROWS, (top + 2) % C.MAP_ROWS):
        assert lvl.map[r][col] == 0x00
        assert not lvl.solid(col, r)

    print('  ✓ 3 hits on bottom cell break the wrapped column (0,12)')


# ---------------------------------------------------------------------------
# 3.  Torus-wrapped column
# ---------------------------------------------------------------------------
def test_torus_wrapped_column():
    """col 0 is the wrap of col 31 — all tile/solid/breakable accessors must
    honour col % MAP_COLS."""
    lvl = Level(1)

    # The wall at row 12 spans cols 30, 31 and wraps to col 0.
    for c in (30, 31, 0):
        assert lvl.map[12][c] == 0x80, f'expected 0x80 at ({c},12)'
        assert lvl.solid(c, 12), f'({c},12) should be solid'
        assert lvl.solid(c, 13), f'({c},13) should be solid (virtual 0x81)'
        assert lvl.solid(c, 14), f'({c},14) should be solid (virtual 0x82)'
        assert lvl.breakable(c, 12), f'({c},12) should be breakable'
        assert lvl.breakable(c, 13), f'({c},13) should be breakable'
        assert lvl.breakable(c, 14), f'({c},14) should be breakable'

    print('  ✓ torus-wrapped column (0,12) solid + breakable')


# ---------------------------------------------------------------------------
# 4.  0x83 platform immunity
# ---------------------------------------------------------------------------
def test_platform_immunity():
    lvl = Level(1)
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lvl.map[r][c] == 0x83:
                assert not lvl.breakable(c, r), \
                    f'0x83 at ({c},{r}) must not be breakable'
    print('  ✓ 0x83 platform bricks are bullet-immune')


# ---------------------------------------------------------------------------
# 5.  Dice-block integrity
# ---------------------------------------------------------------------------
def test_dice_integrity_after_wall_break():
    lvl = Level(1)
    pal = atlas.gameplay_palette(lvl.backdrop_color)[0]
    lvl.build_surface(pal)

    # Snapshot the dice block bytes before breaking a wall.
    blocks_before = {}
    for etype, col, row in lvl.block_entities():
        tiles = atlas.rom_data()['entity_blocks_0x529D'][etype]
        for i, t in enumerate(tiles):
            cx = (col + i % 3) % C.MAP_COLS
            cy = (row + i // 3) % C.MAP_ROWS
            blocks_before[(cx, cy)] = lvl.map[cy][cx]

    # Break the wall at row 12, col 30.
    for _ in range(3):
        lvl.hit_tile(30, 14)

    # Dice block bytes must be unchanged.
    for (cx, cy), before in blocks_before.items():
        after = lvl.map[cy][cx]
        assert after == before, \
            f'dice byte at ({cx},{cy}) changed from {before:02x} to {after:02x}'

    print('  ✓ dice blocks intact after wall destruction')


# ---------------------------------------------------------------------------
def main():
    print('Wall damage tests (real play-scene bullet path)')
    app = build_app()

    test_real_bullet_path_destruction(app)
    test_middle_bottom_cell_hits()
    test_three_hits_all_on_bottom_cell()
    test_torus_wrapped_column()
    test_platform_immunity()
    test_dice_integrity_after_wall_break()

    print('\nAll wall-damage tests passed.')


if __name__ == '__main__':
    main()