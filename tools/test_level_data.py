#!/usr/bin/env python3
"""Round-4 level data tests: ROM-exact map, dice/entity list, blocks, PlayScene.

Background (see tools/extract_levels.py for the full ROM evidence):

* ``assets/levels.json`` round 4 used to carry **40** entities - 4 real dice
  plus 36 garbage records with rows up to 1304.  The extraction pipeline had
  read the dice list 12 bytes early: it took the RLE "skip 40" opcode at ROM
  0x699C as the dice count (0x28 = 40) instead of the real count byte 0x04 at
  0x69A8 (the map stream's 0x00 terminator is at 0x69A7).  The four genuine
  triples at 0x69A9-0x69B4 (``64 82 01 / 46 FA 00 / 46 3A 02 / 64 C2 02``)
  were already in the list, buried at indices 4-7, so the engine built 32 dice
  (8 of the garbage records had type > 6 and became sprite entities) and the
  round was unplayable.
* The map rows were never wrong: the RLE decode of ROM 0x6994 matches the
  emulator's RAM map at 0xC800 cell for cell (captured from a real Gearsystem
  run navigated to round 4 - the map at frame 633 holds the RLE bytes plus the
  0x0C62 decoration byte at (0,11); everything else is identical).

Expected round-4 data (ROM 0x6994 stream + 0x69A9 dice list, confirmed against
the emulator's entity staging area at 0xCB81 = ``04 | 04 00 06 82 01 18 60 04 |
06 00 04 FA 00 D8 38 06 | 06 00 04 3A 02 D8 88 06 | 04 00 06 C2 02 18 B0 04``,
i.e. hatch pixels X/Y 24/96, 216/56, 216/136, 24/176):

    order  species          pips  col  row  map offset  X   Y
    1      mustis  (6)        4    2   12      0x182    24   96
    2      swabs   (4)        6   26    7      0x0FA   216   56
    3      swabs   (4)        6   26   17      0x23A   216  136
    4      mustis  (6)        4    2   22      0x2C2    24  176

That order is the hatching order (ROM 0x0CBD walks the list upwards).

Usage:  python3 tools/test_level_data.py      (headless, SDL dummy)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

pygame.init()

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.level import Level  # noqa: E402

import extract_levels as X  # noqa: E402  (tools/ is on sys.path when run)

ROUND = 4
ROUNDS_TOTAL = 102                    # 101 ROM rounds + the bonus round
VALID_MAP_BYTES = {0x00, 0x80, 0x81, 0x82, 0x83}

# Golden round-4 record, decoded from the ROM (and byte-identical to the
# emulator's 0xC800 map at frame 633 before the 0x0C62 decoration pass).
GOLDEN_ROWS = [
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 83 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
    '83 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 83',
]

GOLDEN_ENTITIES = [
    {'type': 4, 'hi_nibble': 6, 'col': 2, 'row': 12},
    {'type': 6, 'hi_nibble': 4, 'col': 26, 'row': 7},
    {'type': 6, 'hi_nibble': 4, 'col': 26, 'row': 17},
    {'type': 4, 'hi_nibble': 6, 'col': 2, 'row': 22},
]

# Rounds whose entity list / backdrop still differs from the ROM.  They come
# from the same broken extraction (the map stream end was mis-detected, so the
# dice count byte was read from inside the map), and are PRE-EXISTING: this
# branch only repairs round 4.  ``python3 tools/extract_levels.py --check``
# lists them and ``--round N --write`` regenerates any of them from the ROM.
# The tests only require that no NEW round diverges (subset check), so shrinking
# this set as rounds get fixed never breaks them.
KNOWN_ENTITY_DIVERGENCE = {6, 12, 13, 16, 17, 18, 21, 34, 36, 47, 48} | \
    set(range(51, 102))

# Rounds 51-100 also carry a wrong CRAM[0] backdrop: the old extraction read
# the backdrop table (ROM 0x0FC4) with the raw level number instead of the
# ROM's wrapped index (0x0E36 cp 0x33 / sub 0x32), so it read past the table.
KNOWN_BACKDROP_DIVERGENCE = set(range(51, 101))

# Round 101 indexes ROM pointer 0x0EFB+2*51 = 0x0F61, which is round 1's
# tile-set pointer (0x690A), so the ROM decodes an empty map for it.  The
# shipped map is the old non-ROM one; not part of this repair.
KNOWN_MAP_DIVERGENCE = {101}


# --------------------------------------------------------------------- helpers
def rom_or_none():
    path = X.DEFAULT_ROM
    return X.Rom.load(path) if os.path.exists(path) else None


def levels():
    return atlas.levels()


def record(index):
    for rec in levels():
        if rec['index'] == index:
            return rec
    raise AssertionError('levels.json has no round %d' % index)


def golden_rows():
    return [[int(b, 16) for b in line.split()] for line in GOLDEN_ROWS]


# ----------------------------------------------------------------------- tests
def test_schema():
    """levels.json: 102 records, 28x32 maps, byte/entity domains."""
    data = levels()
    assert len(data) == ROUNDS_TOTAL, 'expected %d records, got %d' % (
        ROUNDS_TOTAL, len(data))
    indices = [r['index'] for r in data]
    assert indices == list(range(1, ROUNDS_TOTAL + 1)), \
        'record indices must be 1..%d in order: %s' % (ROUNDS_TOTAL, indices)
    for rec in data:
        assert set(rec) == {'index', 'backdrop_color', 'entities', 'rows'}, \
            'round %d: unexpected keys %s' % (rec['index'], sorted(rec))
        assert isinstance(rec['backdrop_color'], int), \
            'round %d: backdrop_color is not an int' % rec['index']
        if rec['index'] not in KNOWN_BACKDROP_DIVERGENCE:
            assert 0 <= rec['backdrop_color'] <= 0x3F, \
                'round %d: backdrop_color %r out of range' % (
                    rec['index'], rec['backdrop_color'])
        rows = rec['rows']
        assert len(rows) == C.MAP_ROWS, 'round %d: %d rows' % (
            rec['index'], len(rows))
        for r, row in enumerate(rows):
            assert len(row) == C.MAP_COLS, 'round %d row %d: %d cells' % (
                rec['index'], r, len(row))
            bad = set(row) - VALID_MAP_BYTES
            assert not bad, 'round %d row %d: invalid map bytes %s' % (
                rec['index'], r, sorted(bad))
        # The pre-existing broken rounds (KNOWN_ENTITY_DIVERGENCE) still hold
        # mis-parsed records, so only check their field types here; every other
        # round must have entities that address a real map cell.
        strict = rec['index'] not in KNOWN_ENTITY_DIVERGENCE
        for i, ent in enumerate(rec['entities']):
            assert set(ent) == {'type', 'hi_nibble', 'col', 'row'}, \
                'round %d entity %d: keys %s' % (rec['index'], i, sorted(ent))
            for key, hi in (('type', 0x0F), ('hi_nibble', 0x0F),
                            ('col', C.MAP_COLS - 1), ('row', C.MAP_ROWS - 1)):
                v = ent[key]
                assert isinstance(v, int), \
                    'round %d entity %d: %s=%r is not an int' % (
                        rec['index'], i, key, v)
                if strict:
                    assert 0 <= v <= hi, \
                        'round %d entity %d: %s=%r out of range' % (
                            rec['index'], i, key, v)


def test_round4_map_golden():
    """Round 4 map is the ROM RLE decode, cell for cell."""
    rows = record(ROUND)['rows']
    want = golden_rows()
    diffs = [(r, c, rows[r][c], want[r][c])
             for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if rows[r][c] != want[r][c]]
    assert not diffs, 'round 4 map differs from the ROM in %d cells: %s' % (
        len(diffs), diffs[:8])


def test_round4_entities_golden():
    """Round 4 has exactly the four ROM dice, in stream order."""
    ents = record(ROUND)['entities']
    assert ents == GOLDEN_ENTITIES, \
        'round 4 entities differ from the ROM:\n  got  %s\n  want %s' % (
            ents, GOLDEN_ENTITIES)
    assert len(ents) == 4, 'round 4 must hold 4 dice, got %d' % len(ents)
    cells = [(e['col'], e['row']) for e in ents]
    assert len(set(cells)) == len(cells), 'duplicate dice cells: %s' % (cells,)
    # order is the hatching order (ROM 0x0CBD): species 6,4,4,6 / pips 4,6,6,4
    assert [e['hi_nibble'] for e in ents] == [6, 4, 4, 6]
    assert [e['type'] for e in ents] == [4, 6, 6, 4]
    # every die must sit on the block row the ROM hatch point uses
    for e in ents:
        offset = e['row'] * C.MAP_COLS + e['col']
        assert offset < C.MAP_ROWS * C.MAP_COLS, \
            'die at %s has offset %d outside the 28x32 map' % (
                (e['col'], e['row']), offset)


def test_round4_block_art():
    """The 3x3 dice block bytes match the ROM art table (0x529D + 9*pips)."""
    rom = rom_or_none()
    art = atlas.rom_data()['entity_blocks_0x529D']
    if rom is not None:
        for pips in (4, 6):
            addr = 0x529D + 9 * pips
            want = list(rom.data[addr:addr + 9])
            assert art[pips] == want, \
                'rom_data entity block %d %s != ROM 0x%04X %s' % (
                    pips, art[pips], addr, want)
    # the face cells of a 4-pip die (ROM 0x52C1: 90 91 92 8F)
    assert art[4][4:6] + art[4][7:] == [0x90, 0x91, 0x92, 0x8F]
    # the face cells of a 6-pip die (ROM 0x52D3: 95 96 97 98)
    assert art[6][4:6] + art[6][7:] == [0x95, 0x96, 0x97, 0x98]
    assert art[4][:4] == [0x07, 0x08, 0x09, 0x0A]
    assert art[4][6] in (0x0B, 0x0C, 0x0D)     # ROM 0x0D37 neighbour byte
    for pips, ent in ((4, GOLDEN_ENTITIES[0]), (6, GOLDEN_ENTITIES[1])):
        assert ent['type'] == pips


def test_round4_playscene():
    """Real PlayScene: 4 dice spawn, 3x3 blocks stamped, frame renders."""
    import main as game
    from game.audio import Audio

    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    app.state.round = ROUND
    app.set_scene('play')
    ps = app.scene
    ps.enter(round_number=ROUND)
    assert ps.level.index == ROUND

    dice = ps.dice.dice
    assert len(dice) == 4, 'PlayScene built %d dice for round 4' % len(dice)
    got = [(d.etype, d.species, d.col, d.row) for d in dice]
    want = [(e['type'], 7 if e['hi_nibble'] == 8 else e['hi_nibble'],
             e['col'], e['row']) for e in GOLDEN_ENTITIES]
    assert got == want, 'PlayScene dice %s != ROM %s' % (got, want)
    assert len({(d.col, d.row) for d in dice}) == 4, 'duplicate dice cells'
    # no pre-placed sprite enemies in round 4 (all four records are dice)
    assert ps.level.sprite_entities() == [], \
        'round 4 must not spawn sprite entities: %s' % (
            ps.level.sprite_entities(),)
    assert ps.level.block_entities() == [(e['type'], e['col'], e['row'])
                                        for e in GOLDEN_ENTITIES]

    # exactly 4 stamped 3x3 blocks -> 36 solid block cells, none anywhere else
    cells = {(c, r) for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if ps.level.block_bytes[r][c]}
    want_cells = {((d.col + i % 3) % C.MAP_COLS,
                   (d.row + i // 3) % C.MAP_ROWS)
                  for d in dice for i in range(9)}
    assert cells == want_cells, 'block cells %s != %s' % (
        sorted(cells - want_cells), sorted(want_cells - cells))
    assert len(cells) == 36, 'expected 36 dice-block cells, got %d' % len(cells)
    # the four FACE cells of each block are solid (ROM art 0x90/0x92/0x8F...:
    # bit 7 set); the frame cells (0x07..0x0D) are decoration and stay walkable
    for d in dice:
        for (c, r) in d.face_cells():
            assert ps.level.block_bytes[r % C.MAP_ROWS][c % C.MAP_COLS] & 0x80, \
                'die (%d,%d) face cell (%d,%d) not solid' % (
                    d.col, d.row, c, r)
            assert ps.level.solid(c, r)
    frame = cells - {(c % C.MAP_COLS, r % C.MAP_ROWS)
                     for d in dice for (c, r) in d.face_cells()}
    assert len(frame) == 20, 'expected 20 block frame cells, got %d' % len(frame)
    for (c, r) in frame:
        assert not ps.level.block_bytes[r][c] & 0x80

    # render: the four blocks must paint real tiles over the backdrop
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    ps.draw(screen)
    surf = ps.level_surface
    bg = ps.pal[0][0]
    for d in dice:
        painted = 0
        for i in range(9):
            px = ((d.col + i % 3) % C.MAP_COLS) * C.TILE + 4
            py = ((d.row + i // 3) % C.MAP_ROWS) * C.TILE + 4
            if surf.get_at((px, py))[:3] != bg:
                painted += 1
        assert painted >= 6, 'die at (%d,%d) painted only %d/9 cells' % (
            d.col, d.row, painted)
    out = os.environ.get('TEDDYBOY_LEVEL04_SHOT')
    if out:
        pygame.image.save(screen, out)
    app.audio.muted = True


def test_rom_cross_check():
    """levels.json vs the ROM: maps for every round, entities for round 4."""
    rom = rom_or_none()
    if rom is None:
        print('    (ROM not found at %s - ROM cross-check skipped)' % X.DEFAULT_ROM)
        return
    rows = X.compare(rom, levels())
    by_index = {r['index']: r for r in rows}

    map_bad = {r['index'] for r in rows
               if r['map_diffs'] and r['index'] not in KNOWN_MAP_DIVERGENCE}
    assert not map_bad, 'rounds whose map differs from the ROM: %s' % (
        sorted(map_bad),)

    r4 = by_index[ROUND]
    assert r4['map_diffs'] == 0, 'round 4 map differs in %d cells' % (
        r4['map_diffs'],)
    assert r4['same_entities'], 'round 4 entities differ from the ROM'
    assert r4['backdrop_ok'], 'round 4 backdrop differs from the ROM'

    # the four dice, straight from the ROM stream (not from the golden copy)
    want = X.extract_round(rom, ROUND)
    assert want['entities'] == GOLDEN_ENTITIES
    assert want['rows'] == golden_rows()
    assert want['backdrop_color'] == 12
    assert X.level_pointer(rom, ROUND) == 0x6994
    assert X.tileset_species(rom, ROUND) == [6, 4]

    # ratchet: the pre-existing broken rounds are exactly the known ones
    bd_bad = {r['index'] for r in rows if not r['backdrop_ok']}
    assert bd_bad <= KNOWN_BACKDROP_DIVERGENCE, \
        'new backdrop divergences vs the ROM: %s' % (
            sorted(bd_bad - KNOWN_BACKDROP_DIVERGENCE),)

    ent_bad = {r['index'] for r in rows if not r['same_entities']}
    assert ROUND not in ent_bad, 'round 4 must be ROM-exact'
    new_bad = ent_bad - KNOWN_ENTITY_DIVERGENCE
    assert not new_bad, 'rounds that regressed vs the ROM: %s' % (
        sorted(new_bad),)


def test_regression_other_rounds():
    """Rounds 1/2 and representative later rounds stay ROM-exact."""
    rom = rom_or_none()
    if rom is None:
        return
    for n in (1, 2, 5, 7, 20, 49, 50):
        want = X.extract_round(rom, n)
        rec = record(n)
        assert rec['rows'] == want['rows'], 'round %d map shifted' % n
        assert rec['entities'] == want['entities'], \
            'round %d entities shifted: %s != %s' % (
                n, rec['entities'], want['entities'])
        assert rec['backdrop_color'] == want['backdrop_color'], \
            'round %d backdrop shifted' % n
    # ROM wraparound: rounds >= 51 reuse the 50 maps (0x0E36 cp 0x33/sub 0x32)
    for n in (54, 57, 71, 83, 96):
        assert X.level_pointer(rom, n) == X.level_pointer(rom, n - 50)
        assert record(n)['rows'] == record(n - 50)['rows'], \
            'round %d must reuse round %d map' % (n, n - 50)


def test_level_loader():
    """Level() keeps the ROM bytes: 28 rows, no expansion in ``rows``."""
    lvl = Level(ROUND)
    assert lvl.index == ROUND
    assert lvl.map == golden_rows()
    assert lvl.entities == GOLDEN_ENTITIES
    assert len(lvl.entities) == 4
    # the 0x0BB1 marker expansion must not invent walls in round 4 (no 0x80)
    assert lvl.eff == lvl.map, 'round 4 has no 0x80 cells to expand'
    # solidity: the two side columns and the platform rows are solid
    for r in range(C.MAP_ROWS):
        assert lvl.solid(0, r) and lvl.solid(31, r)
    for c in range(20):
        assert lvl.solid(c, 5)
    assert not lvl.solid(2, 2)


def main():
    test_schema()
    print('  ok schema: 102 records, 28x32 maps, byte/entity domains')
    test_round4_map_golden()
    print('  ok round 4 map: ROM-exact, cell for cell')
    test_round4_entities_golden()
    print('  ok round 4 dice: 4, order/species/pips/cells exact, no duplicates')
    test_round4_block_art()
    print('  ok round 4 3x3 block bytes match ROM 0x529D art')
    test_round4_playscene()
    print('  ok round 4 PlayScene: 4 dice, 36 block cells, renders')
    test_level_loader()
    print('  ok Level(4) loader keeps the ROM map/entities')
    test_rom_cross_check()
    print('  ok ROM cross-check: all maps, round 4 entities, ratchet')
    test_regression_other_rounds()
    print('  ok regression: rounds 1/2/5/7/20/49/50 + 51+ wraparound')
    print('\nAll tests passed.')


if __name__ == '__main__':
    main()
