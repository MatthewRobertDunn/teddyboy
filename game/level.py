"""Level loading: the 101-round torus playfield from assets/levels.json.

The playfield is 32x28 tiles (256x224 px) that wraps on BOTH axes (torus).
Solidity rule (ROM 0x2FDB/0x3078/0x3095): map_byte & 0x80 with the byte
below 0x84 (0x80..0x83 are solid, 0x83 = breakable brick).
"""
import pygame

import game.constants as C
from game import atlas


class Level:
    def __init__(self, index, bg_bank=atlas.BG_BANK_DEFAULT):
        """Load round ``index``.

        ``bg_bank`` is the atlas background-pattern bank the playfield is
        painted from: the gameplay rounds use the default bank (the one the
        ROM loads at boot), the bonus round passes atlas.BG_BANK_BONUS because
        its ROM reload puts the item icons where the title logo lives.
        """
        self.bg_bank = bg_bank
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
        # the ROM's post-expansion map (0x0BB1 marker scan) - see _expand()
        self.eff = [row[:] for row in self.map]
        self._expand()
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

    # -------------------------------------------------- ROM map expansion
    def _expand(self):
        """Rebuild the ROM's post-expansion map view (ROM 0x0BB1).

        RLE_MARKERS_SCAN (0x0BB1-0x0BE2) walks the map array from row 0 to
        row 27 in address order and, for every 0x80 byte it finds, writes
        0x81 into the cell one row below and 0x82 into the cell two rows
        below it - both wrapping at 28 rows (0x0BBF-0x0BDF) and both written
        UNCONDITIONALLY: whatever was in those two cells (0x00, 0x83 or
        another 0x80) is overwritten.  Because the scan is one forward pass
        and only writes downwards, a marker that has just been overwritten
        is never expanded again: the first (topmost) marker of a column
        wins, and a 0x80 one or two rows under another 0x80 is destroyed.

        ``map`` keeps the RLE-decoded bytes (the ROM's array *before* the
        scan); this view is what every ROM routine actually reads - the
        floor-fire entry scan (0x2FD5), the tile-collision dispatch
        (0x3078), the bullet test (0x1C1E), the decoration pass (0x0C62)
        and the nametable copy (0x0E68).  Verified against the emulator: the
        RAM map of round 1 holds 0x80/0x81/0x82 at rows 4/5/6 cols 14-16,
        and a poked 0x80/0x83/0x00 column clears as 0x80/0x81/0x82.
        """
        eff = [row[:] for row in self.map]
        for r in range(C.MAP_ROWS):
            for c in range(C.MAP_COLS):
                if eff[r][c] == 0x80:
                    eff[(r + 1) % C.MAP_ROWS][c] = 0x81
                    eff[(r + 2) % C.MAP_ROWS][c] = 0x82
        self.eff = eff

    def solid(self, col, row):
        """True when the cell blocks movement.

        NOTE: this keeps its own raw-byte expansion test instead of reading
        ``eff``.  The two agree on every shipped cell except 26 cells in
        rounds 43/93 (col 29 row 4) and 101 (rows 11-12, cols 15-26), where
        a raw 0x80 was overwritten by the expansion of a 0x80 two rows above
        it: the ROM sees an empty cell there, this test still reports solid
        from the raw byte.  That is a pre-existing collision question outside
        the floor-fire geometry (which reads ``eff`` through ``eff_tile``),
        left unchanged on purpose.
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        b = self.map[row][col]
        if C.TILE_SOLID_MIN <= b <= C.TILE_SOLID_MAX:
            return True
        # wall expansion (ROM 0x0BB1): the two rows below a 0x80 are solid too
        a1 = self.map[(row - 1) % C.MAP_ROWS][col]
        a2 = self.map[(row - 2) % C.MAP_ROWS][col]
        if a1 == 0x80 or a2 == 0x80:
            return True
        # entity-block bytes (dice cubes) are solid when bit 7 is set
        return bool(self.block_bytes[row][col] & 0x80)

    def is_brick(self, col, row):
        return self.tile(col, row) == C.TILE_BRICK

    def breakable(self, col, row):
        """True for map tiles a bullet can wear down.

        ROM 0x1C1E: only 0x80-0x82 (the disappearing-wall tiles) are
        breakable; 0x83 platform bricks are immune (``cp 0x83; ret nc``).
        Entity-block/dice bytes live in ``block_bytes``, never in the map,
        so they stay solid and unbreakable.

        The 0x81/0x82 cells are virtual (ROM 0x0BB1 wall expansion): they
        are not stored as raw map bytes but are generated from the 0x80 cell
        above.  A bullet that reaches row r+1 or r+2 of a wall column must
        still count as breakable, exactly as ``solid()`` already treats
        them as solid.
        """
        b = self.tile(col, row)
        if 0x80 <= b <= 0x82:
            return True
        # virtual 0x81/0x82 — the cell below a 0x80 raw map byte
        a1 = self.map[(row - 1) % C.MAP_ROWS][col]
        a2 = self.map[(row - 2) % C.MAP_ROWS][col]
        if a1 == 0x80 or a2 == 0x80:
            return True
        return False

    # ------------------------------------------------------------ rendering
    # Decoration table from ROM 0x0C7A — the 3-bit neighbour code selects
    # which edge/side face tile a blank cell draws.
    _DECO = [0x00, 0x04, 0x02, 0x06, 0x01, 0x05, 0x03, 0x05]

    def cell_tile(self, col, row):
        """Nametable tile number to draw in one cell of the world.

        Implements the ROM's map->VRAM pipeline: the map byte after the
        0x0BB1 wall expansion (so a 0x80 cell expands into a 3-tile column
        0x80/0x81/0x82), and the 0x0C62/0x0C82 decoration pass for blank
        cells (3-neighbour code -> edge tile).
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        b = self.eff[row][col]
        if b != 0x00:
            return C.NAMETABLE_TILE_BASE | b      # wall/platform/block byte
        # decoration pass — ROM 0x0C62/0x0C82 (runs after wall expansion)
        below = self._eff(col, (row + 1) % C.MAP_ROWS)
        br = self._eff((col + 1) % C.MAP_COLS, (row + 1) % C.MAP_ROWS)
        right = self._eff((col + 1) % C.MAP_COLS, row)
        code = (self._solid(below) << 2) | (self._solid(br) << 1) | self._solid(right)
        return C.NAMETABLE_TILE_BASE | self._DECO[code]

    @staticmethod
    def _solid(b):
        return b >= 0x80

    def _eff(self, col, row):
        """Map byte at (col,row) as the ROM's map holds it (post-0x0BB1).

        The ROM's decoration pass runs *after* the marker scan, so the
        0x81/0x82 expansion bytes - and the 0x80s it overwrote - are what
        the neighbour test and every other map reader see.
        """
        return self.eff[row % C.MAP_ROWS][col % C.MAP_COLS]

    def eff_tile(self, col, row):
        """The map byte a ROM routine would read in this cell.

        The ROM stores the wall expansion (0x81/0x82) in its map, so a cell
        that renders as the middle/bottom of a wall IS a 0x81/0x82 byte
        there - and a raw 0x80 that a marker two rows above overwrote is
        gone.  The engine keeps the RLE bytes in ``map``, so every routine
        that reads map bytes (the floor-fire entry scan, the tile-collision
        dispatch) has to use this view.
        """
        return self._eff(col, row)

    def build_surface(self, bg_pal):
        """Render the whole playfield once; play.py re-blits single tiles when
        the map changes (brick breaking) so per-frame cost is one blit + 1-3
        tile blits.

        The surface is 256x224 (28 rows) — the map is genuinely 28 rows
        (ROM 0xC800-0xCB7F), so we render rows 0..27 directly.  Vertical
        scrolling wraps mod 224 = 28 rows exactly like the ROM."""
        surf = pygame.Surface((C.MAP_W_PX, C.VSCROLL_WRAP))
        surf.fill(bg_pal[0])
        for r in range(C.MAP_ROWS):
            y = r * C.TILE
            for c in range(C.MAP_COLS):
                surf.blit(atlas.bg_tile(self.cell_tile(c, r), bg_pal,
                                        bank=self.bg_bank),
                          (c * C.TILE, y))
        self.surface = surf
        self.bg_pal = tuple(bg_pal)
        return surf

    def paint_cell(self, col, row):
        """Blit exactly one cell from the map (no neighbour fix-ups).

        ROM sub_30CB's redraw (0x312E-0x3170) writes precisely the block it
        was given, one name-table entry per cell, so the floor-fire collapse
        must not over-paint: the fire tiles outside the block stay on screen
        until their own step redraws them (measured in /tmp/ff_run3:
        f812 nametable row 16 = 183 104 10F 10F, i.e. only the first fire
        cell is repainted on the first collapse frame)."""
        col %= C.MAP_COLS
        for rr in (row % C.MAP_ROWS, (row % C.MAP_ROWS) + C.MAP_ROWS):
            if rr >= C.VSCROLL_WRAP // C.TILE:
                continue
            self.surface.fill(self.bg_pal[0], (col * C.TILE, rr * C.TILE, 8, 8))
            self.surface.blit(
                atlas.bg_tile(self.cell_tile(col, rr), self.bg_pal,
                              bank=self.bg_bank),
                (col * C.TILE, rr * C.TILE))

    def repaint_tile(self, col, row):
        """Re-blit a cell and its right neighbour (a cell's decoration depends
        on the cell to its right, ROM 0x0C62 left-to-right scan)."""
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        for c in (col, (col + 1) % C.MAP_COLS):
            self.paint_cell(c, row)

    def redraw_rect(self, col, row, w, h):
        for r in range(row, row + h):
            for c in range(col, col + w):
                self.repaint_tile(c, r)

    # ---------------------------------------------------------- destruction
    def hit_tile(self, col, row):
        """Wear a breakable wall tile down by one bullet hit.

        ROM 0x1BB2/0x1C1E: each bullet that reaches a 0x80-0x82 cell
        increments the per-cell counter at map+0x400.  On the 3rd hit the
        ROM clears the whole 3-cell column (0x80/0x81/0x82 -> 0) and
        re-runs the decoration pass over the affected cells and their
        neighbours (ROM 0x30B2 + 0x30CB).

        When the bullet hits a virtual 0x81 or 0x82 cell (the ROM walks
        down the column to find the 0x80 cell — 0x1C27 `sbc hl,de` with
        DE=0x0020 per hit), we resolve the top cell the same way.
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        if not self.breakable(col, row):
            return False
        # find the wall top cell (the counter lives at the 0x80 cell)
        b = self.map[row][col]
        if b == 0x80:
            top = row
        elif b == 0x81:
            top = (row - 1) % C.MAP_ROWS
        elif b == 0x82:
            top = (row - 2) % C.MAP_ROWS
        else:
            # virtual 0x81/0x82 — the raw byte is 0x00 but the cell above
            # is 0x80 (ROM 0x1C27 walks down b rows of 32 bytes each)
            a1 = self.map[(row - 1) % C.MAP_ROWS][col]
            a2 = self.map[(row - 2) % C.MAP_ROWS][col]
            if a1 == 0x80:
                top = (row - 1) % C.MAP_ROWS
            elif a2 == 0x80:
                top = (row - 2) % C.MAP_ROWS
            else:
                return False
        self.hits[top][col] += 1
        if self.hits[top][col] >= C.BRICK_HITS_TO_BREAK:
            self.hits[top][col] = 0
            # clear the 3-cell column
            for r in (top, (top + 1) % C.MAP_ROWS, (top + 2) % C.MAP_ROWS):
                self.map[r][col] = 0x00
            self._expand()
            # re-decorate the affected region (rows top-1..top+2, cols col-1..col+1)
            for r in range(top - 1, top + 3):
                for c in range(col - 1, col + 2):
                    self.repaint_tile(c % C.MAP_COLS, r % C.MAP_ROWS)
            return True
        return False

    def fire_clear_cell(self, col, row):
        """Burn the cell the floor fire is standing on: ROM 0x3074.

        PLAYER_TILE_COLLISION (0x3074) reads the map byte at C074 and
        dispatches on it - this is the *same* routine the bullet path uses
        only for its final clear, but the fire never touches the per-cell
        hit counters, it clears straight away:

          * 0x83 (platform): the cell is zeroed and sub_30CB is called with
            BC=0x0202 -> a 2-column x 2-row decoration pass starting one row
            above and one column left of the cell.
          * 0x80/0x81/0x82 (wall): 0x3095-0x30B0 subtracts 0x80 to get the
            number of rows to walk UP to the real 0x80, then sub_30B2 zeroes
            three cells DOWN the column (the 0x80 and the two 0x81/0x82
            below it) and sub_30CB runs with BC=0x0204 -> 2 columns x 4 rows
            (rows top-1..top+2, the row above included so the platform edge
            above the wall is re-decorated).
          * anything below 0x80: zeroed + the 2x2 pass (0x3096-0x3097).

        The block pass only rewrites cells below 0x80 (0x30F0-0x30F2 skips
        solid bytes), so walls outside the selected footprint are untouched.
        sub_30B2 (0x30B2-0x30C5) zeroes its three cells unconditionally - it
        never looks at what is there - so a cell whose RLE byte was 0x83 but
        which the 0x0BB1 expansion turned into 0x81/0x82 is cleared with the
        rest of the column (verified on the emulator: a poked 0x80/0x83/0x00
        column clears to 0x00/0x00/0x00 in one tick).  The decoration tiles
        come from cell_tile()'s neighbour pass, which is the same table
        (ROM 0x0C7A) the ROM's sub_30CB writes.
        """
        col %= C.MAP_COLS
        row %= C.MAP_ROWS
        t = self.eff[row][col]
        if 0x80 <= t <= 0x82:
            top = (row - (t - 0x80)) % C.MAP_ROWS
            # sub_30B2: the 3-cell wall column, top to bottom, unconditionally
            for r in (top, (top + 1) % C.MAP_ROWS, (top + 2) % C.MAP_ROWS):
                self.map[r][col] = 0x00
            self._expand()
            self._decorate_block(col - 1, top - 1, 2, 4)
            return 0x80
        # 0x83 and anything already below 0x80: sub_307C clears one cell
        self.map[row][col] = 0x00
        self._expand()
        self._decorate_block(col - 1, row - 1, 2, 2)
        return 0x83

    def _decorate_block(self, col, row, w, h):
        """Repaint a w x h block (ROM sub_30CB 0x30CB-0x3170).

        The ROM's pass rewrites every cell of the block that is not solid
        (0x30F0-0x30F2 skips bytes >= 0x80) and then re-blits exactly those
        cells to the name table (0x312E-0x3170).  Here the cell art is
        derived from the map, so painting the block is the equivalent.
        """
        for r in range(row, row + h):
            for c in range(col, col + w):
                self.paint_cell(c % C.MAP_COLS, r % C.MAP_ROWS)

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
            surf.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, bg_pal,
                                    bank=self.bg_bank),
                      (cx * C.TILE, cy * C.TILE))
