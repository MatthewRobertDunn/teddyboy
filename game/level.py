"""Level loading: the 101-round torus playfield from assets/levels.json.

The playfield is 32x24 tiles (256x192 px) that wraps on BOTH axes (torus).
Solidity rule (ROM 0x2FDB/0x3078/0x3095): map_byte & 0x80 with the byte
below 0x84 (0x80..0x83 are solid, 0x83 = breakable brick).
"""
import pygame

import game.constants as C
from game import atlas


class Level:
    def __init__(self, index):
        rounds = atlas.levels()
        rec = None
        for r in rounds:
            if r['index'] == index:
                rec = r
                break
        if rec is None:                      # round > 50 wraps to 1..50
            index = ((index - 1) % C.ROUNDS_PER_LEVEL_CYCLE) + 1
            for r in rounds:
                if r['index'] == index:
                    rec = r
                    break
        self.index = rec['index']
        self.backdrop_color = rec['backdrop_color']
        self.entities = rec['entities']
        # rows[r][c] = map_byte
        self.map = [row[:] for row in rec['rows']]
        # entity-block map bytes (ROM writes the 3x3 block bytes into its map
        # array - the dice cells carry bytes like 0x90/0x92 which ARE solid,
        # measured: the walk_b head bump hit dice byte 0x92)
        self.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
        # how many hits each brick has taken (ROM 0x1BB2: 3 hits -> broken)
        self.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
        self.surface = None
        self.bg_pal = ()

    # ------------------------------------------------------------- geometry
    def tile(self, col, row):
        return self.map[row % C.MAP_ROWS][col % C.MAP_COLS]

    def solid(self, col, row):
        b = self.tile(col, row)
        if C.TILE_SOLID_MIN <= b <= C.TILE_SOLID_MAX:
            return True
        # entity-block bytes (dice cubes) are solid when bit 7 is set
        return bool(self.block_bytes[row % C.MAP_ROWS][col % C.MAP_COLS]
                    & 0x80)

    def is_brick(self, col, row):
        return self.tile(col, row) == C.TILE_BRICK

    def breakable(self, col, row):
        """True for map tiles a bullet can wear down.

        ROM 0x1BB2 damages the solid map bytes 0x80-0x82 (the wall blocks;
        the 0x83 platform bricks are excluded there but are kept breakable
        here so the advertised "bricks break after 3 hits" holds for them
        too).  Entity-block/dice bytes live in ``block_bytes``, never in the
        map, so they stay solid and unbreakable.
        """
        b = self.tile(col, row)
        return C.TILE_SOLID_MIN <= b <= C.TILE_SOLID_MAX

    # ------------------------------------------------------------ rendering
    def cell_tile(self, col, row):
        """Nametable tile number to draw in one cell of the world.

        The base tile is ``0x100 | map_byte``.  On top of that the ROM's
        map->VRAM pass paints a platform edge tile (0x03, or 0x01 at the right
        end of a run) in every blank cell that sits directly above a solid
        cell (measured on the round-1 nametable, see VERIFICATION.md).
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        b = self.map[row][col]
        if b != 0:
            return C.NAMETABLE_TILE_BASE | b
        below = self.map[(row + 1) % C.MAP_ROWS][col]
        if C.TILE_SOLID_MIN <= below <= C.TILE_SOLID_MAX:
            nxt = self.map[row][(col + 1) % C.MAP_COLS]
            nxt_below = self.map[(row + 1) % C.MAP_ROWS][(col + 1) % C.MAP_COLS]
            right_open = (nxt == 0 and
                          C.TILE_SOLID_MIN <= nxt_below <= C.TILE_SOLID_MAX)
            return C.NAMETABLE_TILE_BASE | (0x03 if right_open else 0x01)
        return C.NAMETABLE_TILE_BASE

    def build_surface(self, bg_pal):
        """Render the whole playfield once; play.py re-blits single tiles when
        the map changes (brick breaking) so per-frame cost is one blit + 1-3
        tile blits.

        The surface is 256x224 (28 rows): rows 0-23 = the 24-row map, rows
        24-27 = a copy of rows 0-3 - the ROM's name table is 28 rows tall with
        the first four map rows pre-wrapped at the bottom, which is what makes
        vertical scrolling wrap at 224 px (measured on the emulator dumps)."""
        surf = pygame.Surface((C.MAP_W_PX, C.VSCROLL_WRAP))
        surf.fill(bg_pal[0])
        for r in range(C.MAP_ROWS):
            y = r * C.TILE
            for c in range(C.MAP_COLS):
                surf.blit(atlas.bg_tile(self.cell_tile(c, r), bg_pal),
                          (c * C.TILE, y))
        # pre-wrapped band: the ROM's name-table rows 24-27 repeat rows 0-3
        for r in range(C.MAP_ROWS, C.VSCROLL_WRAP // C.TILE):
            y = r * C.TILE
            for c in range(C.MAP_COLS):
                surf.blit(atlas.bg_tile(self.cell_tile(c, r), bg_pal),
                          (c * C.TILE, y))
        self.surface = surf
        self.bg_pal = tuple(bg_pal)
        return surf

    def repaint_tile(self, col, row):
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        for rr in (row, row + C.MAP_ROWS):
            if rr >= C.VSCROLL_WRAP // C.TILE:
                break
            self.surface.fill(self.bg_pal[0], (col * C.TILE, rr * C.TILE, 8, 8))
            self.surface.blit(
                atlas.bg_tile(self.cell_tile(col, rr), self.bg_pal),
                (col * C.TILE, rr * C.TILE))

    def redraw_rect(self, col, row, w, h):
        for r in range(row, row + h):
            for c in range(col, col + w):
                self.repaint_tile(c, r)

    # ---------------------------------------------------------- destruction
    def hit_tile(self, col, row):
        """Wear a breakable tile down by one bullet hit.

        ROM 0x1BB2: each bullet that reaches a breakable solid tile
        increments that tile's counter (map_ptr+0x400 in the ROM, mirrored
        by ``self.hits``); at BRICK_HITS_TO_BREAK (3) the counter resets and
        the tile becomes the ROM's broken-brick byte (0x06 -> nametable
        0x106, measured in d_play f00726).
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        if not self.breakable(col, row):
            return False
        self.hits[row][col] += 1
        if self.hits[row][col] >= C.BRICK_HITS_TO_BREAK:
            self.hits[row][col] = 0
            self.map[row][col] = C.TILE_BROKEN_MAP_BYTE
            self.repaint_tile(col, row)
            # the cell above decorates itself from the row below, so repaint
            # it too (a vanished platform edge must not stay on screen)
            self.repaint_tile(col, row - 1)
            return True
        return False

    # ---------------------------------------------------------- entity spawn
    def block_entities(self):
        """Types 0-6 place a 3x3 BG block (ROM 0x529D+9i) via ENTITY_PLACE."""
        return [(e['type'], e['col'], e['row'])
                for e in self.entities if e['type'] <= 6]

    def sprite_entities(self):
        """Types 7-15 spawn as sprite enemies."""
        return [(e['type'], e['col'], e['row'])
                for e in self.entities if 7 <= e['type'] <= 15]

    def draw_block(self, surf, etype, col, row, bg_pal):
        """Draw a 3x3 entity block (9 tiles from ROM 0x529D+9*type).

        The playfield is a 32x24 torus, so every one of the nine cells is
        wrapped individually - a block placed against the right or bottom edge
        (round 1's (19,25) block, for instance) must reappear on the opposite
        side instead of being clipped off the world surface.
        """
        tiles = atlas.rom_data()['entity_blocks_0x529D'][etype]
        for i, t in enumerate(tiles):
            cx = (col + i % 3) % C.MAP_COLS
            cy = (row + i // 3) % C.MAP_ROWS
            surf.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, bg_pal),
                      (cx * C.TILE, cy * C.TILE))
