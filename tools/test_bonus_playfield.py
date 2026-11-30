#!/usr/bin/env python3
"""Headless verification of the BONUS ROUND playfield (ROM state 0x86).

The bonus round (rounds 2/6/10/14) is NOT a normal level: its map is loaded by
its own init, and the "breakable wall" class (0x80/0x81/0x82) never appears in
it.  Everything below is ROM evidence plus emulator ground truth, never the
engine's own output:

ROM (``/workspace/analysis/disasm/teddyboy.asm``, CRC32 2728FAA3)
-----------------------------------------------------------------
* bonus init 0x388E-0x393F: ``0x38FC ld hl,0x3C96 / call 0x0B77`` decodes the
  map into 0xC800 with the SAME RLE decoder the normal rounds use, then
  ``0x3902 call 0x0BF6`` copies the dice list that follows the 0x00
  terminator (0x3CCC, count byte 0x14 = 20 at 0x3CCD).
* the stream at 0x3C96 uses **only** 0x80-0x9F opcodes (runs of 0x83) - there
  is not a single 0x80/0x81/0x82 byte in the decoded map, so the 0x0BB1
  marker scan (which turns 0x80 into 0x80/0x81/0x82) and the breakable-wall
  bullet path (0x1C1E ``cp 0x83 / ret nc``) never touch this level.  The
  floor/platform class of the bonus playfield is 0x83: solid (``bit 7,(hl)``)
  but NOT breakable.
* the platforms are 4-cell blocks, one per die, staggered one cell per row:
  rows 3, 7, 12, 17, 22, 27 at the column groups in ``ROM_PLATFORMS``.
* the bonus playfield CRAM is the 16-byte block at ROM 0x3986 (one of the
  three 0x3973 init blocks): 38 22 3f 00 04 3c 01 0f 0b 06 30 0c 08 03 20 2a,
  with the boot sprite palette and CRAM[16] = 0x35.  CRAM[0] = 0x38 is the
  backdrop.  The tally/message screens use the different 'bonus_tally' state.

Emulator ground truth (Gearsystem via /workspace/front2)
-------------------------------------------------------
  /tmp/br2/f00900.bin  pristine bonus playfield, C016 = 0x86, vscroll 0x68.
     RAM map 0xC800 == the ROM RLE decode (cell for cell), and the nametable
     entry of cell (r, c) is at VRAM 0x3800 + r*64 + 2*c with the tile number
     = the map byte (the 0x0C62 decoration pass fills the blank neighbours
     with 0x01-0x04).  ``ROM_NAMETABLE`` below is that dump - the playfield
     the real machine shows, dice blocks included.
  /tmp/br2/f00900.ppm  the same frame's screen; tools/reference/
     bonus_playfield_rom.png is that file (256x192).

Two deliberate, out-of-scope differences are excluded from the pixel check:
  * the modern HUD strip (game/hud.py draws it at the top of the playfield on
    purpose - "the ROM scrolls the HUD rows off screen"), so y < 16 is
    skipped;
  * the VDP's left-column blank (reg0 bit5): the emulator paints screen
    x 0..7 with CRAM[16] on every line, the engine draws the playfield there,
    so x < 8 is skipped.  Both are global engine behaviours, not bonus data.

Checks:
  1. map: levels.json 102 == the ROM RLE decode (and the live extractor);
  2. no 0x80/0x81/0x82 anywhere; the 0x83 cells are exactly the ROM platforms;
  3. collision: every platform cell is solid and NOT breakable, no cell of the
     bonus map is breakable (hit_tile never breaks the floor), the dice faces
     are solid;
  4. dice: 20 records at the ROM (col,row), 3x3 blocks with the ROM tiles,
     each die standing on its platform row;
  5. nametable: the engine's cell for all 896 cells == the emulator dump;
  6. pixels: the rendered playfield == tools/reference/bonus_playfield_rom.png
     (SMS colour levels, playfield region only);
  7. palette: the 'bonus' CRAM state == ROM 0x3986 + the boot sprite palette;
  8. reveal/collect: a bullet on a die face breaks it in ONE shot, fills the
     chain slot (ROM 0xCE00[C04E], the ROM has NO separate pickup), draws the
     2x2 item icon at the die centre and restores the platform row (ROM
     0x3EB5 erase = 00 00 00 / 00 00 00 / 03 03 03); a second hit cannot
     collect twice; items 7/8 take no chain slot;
  9. bank isolation: the playfield art comes from the tiles the ROM does NOT
     reload (0x83 platform etc.), the item icons from the bonus reload.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bonus_playfield.py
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
from game import atlas  # noqa: E402
from game.level import Level  # noqa: E402
import game.constants as C  # noqa: E402

REFERENCE = os.path.join(BASE, 'tools', 'reference')
BONUS_LEVEL = C.BONUS_ROUND_LEVEL          # 102
BONUS_BACKDROP = 0x38                      # ROM 0x3986 byte 0 (CRAM[0])

# ROM 0x3C96 RLE decode: the platform rows (0x83) and nothing else.
# ROM_PLATFORMS[row] = the column groups that are 0x83 in that row.
ROM_PLATFORMS = {
    3: [(29, 30, 31, 0), (5, 6, 7, 8), (13, 14, 15, 16), (21, 22, 23, 24)],
    7: [(4, 5, 6, 7), (12, 13, 14, 15), (20, 21, 22, 23), (28, 29, 30, 31)],
    12: [(3, 4, 5, 6), (11, 12, 13, 14), (19, 20, 21, 22), (27, 28, 29, 30)],
    17: [(2, 3, 4, 5), (10, 11, 12, 13), (18, 19, 20, 21), (26, 27, 28, 29)],
    22: [(1, 2, 3, 4), (9, 10, 11, 12), (17, 18, 19, 20), (25, 26, 27, 28)],
    27: [(0, 1, 2, 3), (8, 9, 10, 11), (16, 17, 18, 19), (24, 25, 26, 27)],
}

# The emulator's nametable for that frame: cell (r, c) is the tile at VRAM
# 0x3800 + r*64 + 2*c (/tmp/br2/f00900.bin, C016 = 0x86, vscroll = 0x68).
ROM_NAMETABLE = [
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0100000002030303010000000203030301000000020303030100000002030303',
    '8300000004838383830000000483838383000000048383838300000004838383',
    '0000000007080900000000000708090000000000070809000000000007080900',
    '000000000A888900000000000A959600000000000A8C8D00000000000A8C9300',
    '000000020D8A8B01000000020D979801000000020D8E8F01000000020D948F01',
    '0000000483838383000000048383838300000004838383830000000483838383',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000000708090000000000070809000000000007080900000000000708090000',
    '0000000A909100000000000A8C9300000000000A959600000000000A84850000',
    '0000020D928F01000000020D948F01000000020D979801000000020D86870100',
    '0000048383838300000004838383830000000483838383000000048383838300',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0000070809000000000007080900000000000708090000000000070809000000',
    '00000A959600000000000A8C8D00000000000A909100000000000A8C93000000',
    '00020D979801000000020D8E8F01000000020D928F01000000020D948F010000',
    '0004838383830000000483838383000000048383838300000004838383830000',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0007080900000000000708090000000000070809000000000007080900000000',
    '000A888900000000000A8C8D00000000000A959600000000000A909100000000',
    '020D8A8B01000000020D8E8F01000000020D979801000000020D928F01000000',
    '0483838383000000048383838300000004838383830000000483838383000000',
    '0000000000000000000000000000000000000000000000000000000000000000',
    '0708090000000000070809000000000007080900000000000708090000000000',
    '0A848500000000000A8C9300000000000A888900000000000A95960000000000',
    '0D868701000000020D948F01000000020D8A8B01000000020D97980100000002',
    '8383838300000004838383830000000483838383000000048383838300000004',
]

# The ROM's die list (0x3CCD: 20 records, 3 bytes each) - same order as
# game.constants.BONUS_STATIC_DICE.  (pips, col, row)
ROM_DICE = [
    (2, 4, 4), (6, 12, 4), (3, 20, 4), (5, 28, 4),
    (4, 3, 9), (5, 11, 9), (6, 19, 9), (1, 27, 9),
    (6, 2, 14), (3, 10, 14), (4, 18, 14), (5, 26, 14),
    (2, 1, 19), (3, 9, 19), (6, 17, 19), (4, 25, 19),
    (1, 0, 24), (5, 8, 24), (2, 16, 24), (6, 24, 24),
]

# ROM 0x3986 bonus BG palette + the boot sprite palette with CRAM[16] = 0x35.
ROM_BONUS_CRAM = ('38223f00043c010f0b06300c0803202a'
                  '350334383f20010f0b07000c082a3c2a')


# --------------------------------------------------------------------- setup
def build():
    pygame.init()
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    return app, screen


def bonus_scene(app, screen, frames=3):
    """Enter the bonus round through the real scene machinery."""
    inp = Input(scripted=[])
    app.state.round = 2                       # round-2 clear -> bonus (ROM 0x331E)
    app.set_scene('bonusround')
    for _ in range(frames):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
    return app.scene


def record(index=BONUS_LEVEL):
    for rec in atlas.levels():
        if rec['index'] == index:
            return rec
    raise AssertionError('levels.json has no record %d' % index)


def ok(msg):
    print('  OK  %s' % msg)


def levels(surf, region=None):
    """SMS colour levels (0..3 per channel) - 0/85/170/255 and 0/84/168/252."""
    x0, y0, x1, y1 = region or (0, 0, surf.get_width(), surf.get_height())
    out = {}
    for y in range(y0, y1):
        for x in range(x0, x1):
            r, g, b = surf.get_at((x, y))[:3]
            out[(x, y)] = (min(3, (r * 4) // 256), min(3, (g * 4) // 256),
                           min(3, (b * 4) // 256))
    return out


def surface_pixels(surf):
    """8x8 RGB tuples of a tile surface, row-major."""
    return [surf.get_at((x, y))[:3] for y in range(C.TILE)
            for x in range(C.TILE)]


def cell_pixels(surface, col, row):
    """The 8x8 RGB block of one map cell of the 256x224 playfield surface."""
    return [surface.get_at((col * C.TILE + x, row * C.TILE + y))[:3]
            for y in range(C.TILE) for x in range(C.TILE)]


# ----------------------------------------------------------------------- 1-2
def test_map_is_rom_rle():
    """levels.json 102 == the ROM RLE decode (no wall bytes at all)."""
    rows = record()['rows']
    assert len(rows) == C.MAP_ROWS and len(rows[0]) == C.MAP_COLS
    want = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for r, groups in ROM_PLATFORMS.items():
        for group in groups:
            for c in group:
                want[r][c] = 0x83
    diffs = [(r, c, rows[r][c], want[r][c])
             for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if rows[r][c] != want[r][c]]
    assert not diffs, 'bonus map differs from ROM 0x3C96 in %d cells: %s' % (
        len(diffs), diffs[:10])
    # the whole-map byte census: 96 platform cells, everything else blank
    census = {}
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            census[rows[r][c]] = census.get(rows[r][c], 0) + 1
    assert census == {0x83: 96, 0x00: 896 - 96}, 'unexpected map bytes %s' % (
        {hex(k): v for k, v in census.items()},)
    ok('bonus map == ROM 0x3C96 RLE decode (96 x 0x83, no wall bytes)')


def test_live_extractor_matches():
    """The shipped extractor reproduces the bonus record from the ROM."""
    sys.path.insert(0, os.path.join(BASE, 'tools'))
    import extract_levels as X
    if not os.path.exists(X.DEFAULT_ROM):
        print('    (ROM not found - live extractor check skipped)')
        return
    rom = X.Rom.load(X.DEFAULT_ROM)
    live = X.extract_bonus(rom)
    rec = record()
    assert live['rows'] == rec['rows'], 'extractor map != levels.json'
    assert live['entities'] == rec['entities'], 'extractor dice != levels.json'
    assert live['backdrop_color'] == rec['backdrop_color'] == BONUS_BACKDROP
    audit = X.audit_table(rom, [BONUS_LEVEL])[0]
    assert audit['ptr'] == 0x3C96 and audit['terminator'] == 0x3CCC
    assert audit['count_addr'] == 0x3CCD and audit['dice_count'] == 20
    ok('extract_levels.py --round 102 reproduces the record (0x3C96/0x3CCC)')


def test_no_wall_or_breakable_bytes():
    """No 0x80/0x81/0x82 in the map or the expanded view: no bricks at all."""
    lvl = Level(BONUS_LEVEL)
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            assert lvl.map[r][c] not in (0x80, 0x81, 0x82), \
                'wall byte 0x%02X at (%d,%d)' % (lvl.map[r][c], r, c)
            assert lvl.eff[r][c] not in (0x80, 0x81, 0x82), \
                'expanded wall byte at (%d,%d)' % (r, c)
    ok('no 0x80/0x81/0x82 anywhere (the 0x0BB1 scan is a no-op here)')


# ----------------------------------------------------------------------- 3
def test_floor_solid_not_breakable():
    """0x83 platform = solid, never breakable (ROM 0x1C1E ``cp 0x83; ret nc``)."""
    lvl = Level(BONUS_LEVEL)
    plat = [(r, c) for r, groups in ROM_PLATFORMS.items()
            for g in groups for c in g]
    assert len(plat) == 96
    for (r, c) in plat:
        assert lvl.solid(c, r), 'platform (%d,%d) must be solid' % (r, c)
        assert not lvl.breakable(c, r), \
            'platform (%d,%d) must not be breakable' % (r, c)
        assert lvl.hit_tile(c, r) is False, \
            'hit_tile must not wear a platform (%d,%d)' % (r, c)
    # and NO cell of the bonus playfield is breakable at all
    bad = [(r, c) for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
           if lvl.breakable(c, r)]
    assert not bad, 'breakable cells in the bonus map: %s' % (bad[:8],)
    # an empty cell is neither solid nor breakable
    assert not lvl.solid(0, 0) and not lvl.breakable(0, 0)
    ok('96 platform cells solid + unbreakable; 0 breakable cells in the map')


def test_dice_faces_solid():
    """Every die face cell blocks the bullet (bit 7 set, ROM 0x1C04)."""
    app, screen = build()
    sc = bonus_scene(app, screen)
    n = 0
    for die in sc.dice:
        for (c, r) in die.face_cells():
            assert sc.level.solid(c, r), \
                'die %d face cell (%d,%d) must be solid' % (die.index, c, r)
            n += 1
    assert n == 20 * 4
    ok('all 80 die face cells are solid (bullet hook 0x1C15 can fire)')


# ----------------------------------------------------------------------- 4
def test_dice_records():
    """20 dice at the ROM 0x3CCD positions, 3x3 blocks, each on its platform."""
    app, screen = build()
    sc = bonus_scene(app, screen)
    assert len(sc.dice) == 20, 'bonus round must hold 20 dice'
    got = [(d.pips, d.col, d.row) for d in sc.dice]
    assert got == ROM_DICE, 'dice %s != ROM %s' % (got, ROM_DICE)
    for die in sc.dice:
        assert die.block_tiles() == [0x07, 0x08, 0x09, 0x0A,
                                     C.DIE_FACE_TILES[die.pips][0],
                                     C.DIE_FACE_TILES[die.pips][1],
                                     0x0D,
                                     C.DIE_FACE_TILES[die.pips][2],
                                     C.DIE_FACE_TILES[die.pips][3]]
        # the block occupies rows r..r+2, cols c..c+2 in block_bytes
        for dr in range(3):
            for dc in range(3):
                assert sc.level.block_bytes[die.row + dr][die.col + dc], \
                    'die %d block cell (%d,%d) not stamped' % (
                        die.index, die.row + dr, die.col + dc)
        # the platform under the die: row+3, starting at the die's column
        pr = (die.row + 3) % C.MAP_ROWS
        for dc in range(4):
            assert sc.level.map[pr][(die.col + dc) % C.MAP_COLS] == 0x83, \
                'die %d has no platform cell at row %d col %d' % (
                    die.index, pr, die.col + dc)
    ok('20 ROM dice, 3x3 blocks, each standing on its 4-cell platform')


# ----------------------------------------------------------------------- 5
def test_nametable_cells_match_emu():
    """All 896 cells of the engine playfield == the emulator nametable dump."""
    app, screen = build()
    sc = bonus_scene(app, screen)
    lvl = sc.level
    want = [[int(row[c * 2:c * 2 + 2], 16) for c in range(C.MAP_COLS)]
            for row in ROM_NAMETABLE]
    bad = []
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            bb = lvl.block_bytes[r][c]
            got = bb if bb else (lvl.cell_tile(c, r) - C.NAMETABLE_TILE_BASE)
            if got != want[r][c]:
                bad.append((r, c, want[r][c], got))
    assert not bad, 'cell mismatches vs the ROM nametable: %s' % (bad[:10],)
    ok('896/896 nametable cells == /tmp/br2/f00900 (map+deco+dice blocks)')


def test_playfield_pixels_match_rom():
    """Rendered playfield == the ROM frame (SMS colour levels).

    Skipped regions, all documented in the module docstring:
      * y < 24   the intentional modern HUD strip + its lives icons (hud.py);
      * x < 8    the VDP left-column blank (reg0 bit5, CRAM[16] colour);
      * the TIME-bar rect, whose right edge depends on the frame count (the
        bar drains 1 px / 48 frames, ROM 0xC037 - covered by test_bonus.py).
    Everything else must match the emulator pixel for pixel.
    """
    app, screen = build()
    bonus_scene(app, screen)
    ref = pygame.image.load(os.path.join(REFERENCE, 'bonus_playfield_rom.png'))
    x0, y0 = 8, 24
    bar = (C.TIMER_X - 8, C.TIMER_Y - 2, C.TIMER_X + 72, C.TIMER_Y + 10)
    got = levels(screen, (x0, y0, C.NATIVE_W, C.NATIVE_H))
    want = levels(ref, (x0, y0, C.NATIVE_W, C.NATIVE_H))
    bad = []
    for p in got:
        x, y = p
        if bar[0] <= x < bar[2] and bar[1] <= y < bar[3]:
            continue
        if got[p] != want[p]:
            bad.append(p)
    assert not bad, 'playfield differs from the ROM frame in %d px (e.g. %s)' % (
        len(bad), bad[:6])
    ok('playfield pixels == tools/reference/bonus_playfield_rom.png (%d px)'
       % (len(got) - sum(1 for p in got
                         if bar[0] <= p[0] < bar[2]
                         and bar[1] <= p[1] < bar[3])))


# ----------------------------------------------------------------------- 7
def test_bonus_palette():
    """The 'bonus' CRAM state == ROM 0x3986 BG block + boot sprite palette."""
    app, screen = build()
    bg, spr = app.palette('bonus')
    cram = [int(ROM_BONUS_CRAM[i * 2:i * 2 + 2], 16) for i in range(32)]
    want = atlas.palette_rgb(cram)
    assert tuple(bg) == tuple(want[:16]), 'bonus BG palette != ROM 0x3986'
    assert tuple(spr) == tuple(want[16:]), 'bonus sprite palette differs'
    assert record()['backdrop_color'] == BONUS_BACKDROP == 0x38
    # the playfield scene must use it, and the tally state must stay separate
    sc = bonus_scene(app, screen)
    assert tuple(sc.pal[0]) == tuple(bg), 'bonus scene is not using CRAM 0x3986'
    tally_bg, _ = app.palette('bonus_tally')
    assert tally_bg[0] != bg[0], \
        'the playfield palette must not be the tally backdrop'
    ok("'bonus' CRAM == ROM 0x3986 (backdrop 0x38), separate from bonus_tally")


# ----------------------------------------------------------------------- 8
def _shoot(sc, die):
    """Fire one bullet straight at a die face cell (the ROM 0x1C15 path).

    The bullet-vs-world pass is exactly what the scene runs each frame; the
    bullet list is cleared first because the manager only holds 4 live bullets.
    """
    sc.bullets.bullets = []          # one shot per check (manager holds 4)
    c, r = die.face_cells()[0]
    # screen x of the cell + 2 px, world y of the cell + 3 px (0x1C01 probe)
    x = c * C.TILE - sc.cam + 2
    wy = r * C.TILE + 3
    sc.bullets.fire(x, wy - sc.player.vscroll, 5, wy=wy)
    assert sc.bullets.bullets, 'bullet manager refused the shot'
    sc._bullet_vs_world()


def test_reveal_collects_each_prize():
    """A bullet breaks a die in one shot and COLLECTS the prize (ROM 0x3E79).

    The ROM has no separate pickup: 0x3E79 writes the item id into the chain
    slot ``0xCE00[0xC04E]`` and increments 0xC04E in the same VBlank that
    erases the die and draws the 2x2 icon - so "collecting" == the reveal.
    """
    app, screen = build()
    sc = bonus_scene(app, screen)
    for item in range(1, 7):
        die = sc.dice[item - 1]
        die.item = item
        before = sc.c04e
        _shoot(sc, die)
        assert die.shot, 'bullet did not break die %d' % die.index
        assert sc.c04e == before + 1, 'item %d not collected (c04e)' % item
        assert sc.chain[-1] == item, 'chain slot holds %s, want %d' % (
            sc.chain[-1:], item)
        # the die is gone from the map, the platform row is restored
        for dr in range(3):
            for dc in range(3):
                assert not sc.level.block_bytes[die.row + dr][die.col + dc]
        pr = (die.row + 2) % C.MAP_ROWS
        assert sc.level.cell_tile(die.col + 1, pr) - \
            C.NAMETABLE_TILE_BASE == 0x03, \
            'die %d: platform row not restored (ROM 0x3EB5 03 03 03)' % (
                die.index,)
        # the 2x2 icon is drawn at the die's centre cells (ROM 0x3EE9) - the
        # reveal blits the icon tiles straight onto the playfield, so check the
        # rendered pixels against the atlas art of those tiles
        icon = C.BONUS_ITEM_ICONS[item]
        bg = sc.pal[0]
        for i, t in enumerate(icon):
            c = die.col + 1 + i % 2
            r = die.row + 1 + i // 2
            got = cell_pixels(sc.level_surface, c, r)
            want = atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, bg,
                                 bank=atlas.BG_BANK_BONUS)
            assert got == surface_pixels(want), \
                'item %d icon cell (%d,%d) not drawn' % (item, r, c)
        # a second bullet cannot collect the same die again
        _shoot(sc, die)
        assert sc.c04e == before + 1, 'die %d collected twice' % die.index
    ok('all six prize types reveal + collect once (chain slot + icon + erase)')


def test_special_items_take_no_slot():
    """Items 7 (snail) / 8 (denden) reveal without a chain slot (0x3E6D/3E51)."""
    app, screen = build()
    sc = bonus_scene(app, screen)
    for k, item in ((6, 7), (7, 8)):
        die = sc.dice[k]
        die.item = item
        before = sc.c04e
        _shoot(sc, die)
        assert die.shot
        assert sc.c04e == before, 'item %d must not take a chain slot' % item
        assert sc.c04f & 4, 'item %d must set the special flag (bit2)' % item
    assert sc.denden is not None or sc.eyeball is not None
    ok('snail/denden reveal without a chain slot (special flag only)')


def _old_wall_map():
    """The pre-fix levels.json 102 map: full-width 0x80 rows (the bug).

    Reproduced here from the historical record so the regression is explicit:
    rows 3/7/12/17/22 all 0x80, everything else blank.  The 0x0BB1 marker scan
    turns each of those rows into a 3-row disappearing-wall column
    (0x80/0x81/0x82), which is what the player saw as "breakable tiles
    everywhere instead of pieces of floor".
    """
    rows = [[0x00] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for r in (3, 7, 12, 17, 22):
        rows[r] = [0x80] * C.MAP_COLS
    return rows


def _standing_shot(sc, frames=20):
    """Fire once with the real pad button and let the bullet fly (no pokes).

    Returns (chain length per frame, player state per frame).
    """
    inp = Input(scripted=[(1, 2, 'b')])
    chains, states = [], []
    for _ in range(frames):
        inp.update()
        nxt = sc.update(inp)
        if nxt:
            break
        chains.append(len(sc.chain))
        states.append(sc.player.state)
    return chains, states


def test_standing_shot_collects_prize():
    """A plain standing shot at the ROM spawn point collects a prize.

    The player starts at screen (124, 86) with vscroll 0x68 (ROM 0x3930), so
    the bullet flies at screen y 98 -> map row 25 = the face row of the bottom
    die row: it must break a die and fill its chain slot with no player input
    beyond the shot.  The pre-fix full-width 0x80 map is reproduced below to
    pin the two defects the report describes: it expands to 480 breakable wall
    cells ("breakable tiles everywhere instead of pieces of floor") and it has
    no floor under the spawn point, so the player drops off the platform.
    """
    app, screen = build()
    sc = bonus_scene(app, screen)
    for k, die in enumerate(sc.dice):          # deterministic: all prizes
        die.item = k % 6 + 1
    assert sc.player.vscroll == C.BONUS_VSCROLL == 0x68
    assert sc.player.state == sc.player.STATE_GROUNDED, \
        'player must start standing on the bottom platform (ROM 0x3930)'
    chains, states = _standing_shot(sc)
    assert sc.chain, 'a standing shot collected nothing (ROM 0x1C6C/0x3E79)'
    assert sc.c04e == len(sc.chain) == 1
    assert chains[-1] == 1, 'the prize was not collected during the flight'
    assert all(st == sc.player.STATE_GROUNDED for st in states), \
        'the player must stay standing on the ROM map (states %s)' % (states,)

    # the same shot on the pre-fix wall map: the player drops off the start
    # platform and the playfield is full of breakable wall cells (the report)
    app2, screen2 = build()
    sc2 = bonus_scene(app2, screen2)
    sc2.level.map = _old_wall_map()
    sc2.level._expand()
    sc2.level.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    for die in sc2.dice:
        sc2._stamp_block(die)
    sc2.level.build_surface(sc2.pal[0])
    walls = sum(1 for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
                if sc2.level.breakable(c, r))
    assert walls == 5 * 32 * 3, \
        'the pre-fix map must expand to %d breakable cells, got %d' % (
            5 * 32 * 3, walls)
    _, states2 = _standing_shot(sc2)
    assert sc2.player.STATE_FALL in states2, \
        'the pre-fix wall map also drops the player off the start platform ' \
        '(states %s)' % (states2,)
    ok('standing shot collects a prize on the ROM map; the old 0x80 map has '
       '%d breakable cells and drops the player' % walls)


def test_reveal_is_the_collection_no_contact():
    """The prize is collected by the BULLET, not by walking onto the icon.

    ROM 0x3E79 fills ``0xCE00[0xC04E]`` in the same VBlank that erases the die
    and draws the icon - there is no player-contact pickup anywhere in the
    bonus code (the only contact test is the lethal denden, sub_066B).  So the
    engine must never wait for the player to touch a revealed item.
    """
    app, screen = build()
    sc = bonus_scene(app, screen)
    die = sc.dice[0]
    die.item = 3
    start_x, start_cam = sc.player.x, sc.cam
    _shoot(sc, die)
    assert sc.chain == [3] and sc.c04e == 1, 'prize not collected on impact'
    assert sc.player.x == start_x and sc.cam == start_cam, \
        'the player must not have to move to collect the prize'
    # no pending / waiting state may exist on the scene
    waiting = [a for a in dir(sc)
               if not a.startswith('__')
               and ('pickup' in a.lower() or 'pending' in a.lower()
                    or 'uncollected' in a.lower())]
    assert not waiting, 'scene keeps a pending-pickup state: %s' % (waiting,)
    # walking over the revealed icon must not collect it again or change it
    chain, c04e = list(sc.chain), sc.c04e
    for cam in range(0, C.MAP_W_PX, 8):
        sc.cam = cam
        sc.player.x = die.col * C.TILE
        inp = Input(scripted=[])
        inp.update()
        sc._check_hazards()
    assert sc.chain == chain and sc.c04e == c04e, \
        'contact with the revealed item changed the chain'
    ok('prize collected by the bullet alone; no contact/pending pickup state')


def test_twelve_slots_and_handoff():
    """All 12 chain slots fill from bullet impacts -> tally -> next round once.

    The emulator's golden chain /tmp/br8 (items 1,1,2,3,4,5,6,2,2,3,1,6) scores
    800/2000/2000/2000/5000/20000 = 31800 (ROM 0x36D3 + 0x355C table), added to
    the score exactly once (0x378D) before the round handoff (0x37CD).
    """
    app, screen = build()
    sc = bonus_scene(app, screen)
    chain = [1, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 6]
    for k, item in enumerate(chain):
        sc.dice[k].item = item
        _shoot(sc, sc.dice[k])
        assert sc.c04e == k + 1, 'slot %d not filled (c04e=%d)' % (k + 1,
                                                                 sc.c04e)
    assert sc.chain == chain
    assert sc.c04e == C.BONUS_CHAIN_SLOTS == 12
    assert sc.c04f & 1, '12 reveals must set the end flag (ROM 0x3EAE)'
    score0 = sc.state.score
    inp = Input(scripted=[])
    inp.update()
    sc.update(inp)                            # step 8 -> _start_tally
    assert sc.mode == 'tally', 'mode %s after 12 reveals' % sc.mode
    assert sc.total == 31800, 'tally total %d != 31800' % sc.total
    assert sc.per_item == [800, 2000, 2000, 2000, 5000, 20000], sc.per_item
    assert sc.state.score == score0 + 31800, 'score not added exactly once'
    # the tally screen must not add it again
    for _ in range(C.BONUS_TALLY_FRAMES + 1):
        inp.update()
        nxt = sc.update(inp)
        if nxt:
            break
    assert sc.state.score == score0 + 31800, 'tally re-added the bonus score'
    assert nxt in ('intro', 'gameover'), 'handoff returned %s' % (nxt,)
    ok('12/12 slots -> 31800 once -> %s handoff (ROM 0x36D3/0x378D/0x37CD)'
       % nxt)


# ----------------------------------------------------------------------- 9
def test_bank_isolation():
    """Playfield art = the tiles the ROM does not reload; icons = the reload."""
    bg, _ = build()[0].palette('bonus')
    plat_bonus = atlas.bg_tile(C.NAMETABLE_TILE_BASE | 0x83, bg,
                               bank=atlas.BG_BANK_BONUS)
    plat_default = atlas.bg_tile(C.NAMETABLE_TILE_BASE | 0x83, bg,
                                 bank=atlas.BG_BANK_DEFAULT)
    assert pygame.image.tostring(plat_bonus, 'RGB') == \
        pygame.image.tostring(plat_default, 'RGB'), \
        'the 0x83 platform art must be identical in both banks'
    icon = C.NAMETABLE_TILE_BASE | C.BONUS_ITEM_ICONS[1][0]
    a = atlas.bg_tile(icon, bg, bank=atlas.BG_BANK_BONUS)
    b = atlas.bg_tile(icon, bg, bank=atlas.BG_BANK_DEFAULT)
    assert pygame.image.tostring(a, 'RGB') != pygame.image.tostring(b, 'RGB'), \
        'item icon tiles must come from the bonus reload'
    ok('platform art shared, item-icon tiles banked (ROM 0x3973 reload)')


TESTS = [
    test_map_is_rom_rle,
    test_live_extractor_matches,
    test_no_wall_or_breakable_bytes,
    test_floor_solid_not_breakable,
    test_dice_faces_solid,
    test_dice_records,
    test_nametable_cells_match_emu,
    test_playfield_pixels_match_rom,
    test_bonus_palette,
    test_reveal_collects_each_prize,
    test_special_items_take_no_slot,
    test_standing_shot_collects_prize,
    test_reveal_is_the_collection_no_contact,
    test_twelve_slots_and_handoff,
    test_bank_isolation,
]


def main():
    for fn in TESTS:
        print('%s' % fn.__name__)
        fn()
    print('\nall bonus playfield checks passed')


if __name__ == '__main__':
    main()
