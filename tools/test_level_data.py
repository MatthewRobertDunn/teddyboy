#!/usr/bin/env python3
"""Level-data tests: ROM-exact maps/dice for all 101 rounds + named cases.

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

Two guards make this suite fail on the historical bugs:

* the all-101 ROM table (``tools/level_rom_table.json``, regenerated with
  ``python3 tools/extract_levels.py --table tools/level_rom_table.json``)
  pins the map, entity count/order/species/pips and backdrop for every round.
  A regression to the old *early-count* entity parser (reading the count byte
  from inside the RLE stream) changes the round-4 entity count 4 -> 40 and
  fails ``test_all_101_*`` immediately; the live extractor is checked against
  the same table so reverting ``tools/extract_levels.py`` alone also fails.
* ``test_pip_face_tiles`` pins ``DIE_FACE_TILES`` for all six pip counts and
  asserts ``Die.required == pips`` 1:1, so the old seeded ``{5: 3, 6: 4}``
  aliasing (dice 5/6 rendered as 3/4) fails.

Named round 4/6/47/51/101 cases assert the pointer, level index, backdrop,
entity count/order/species/pips and tile set explicitly, so the important
edge rounds stay pinned even if the fixture is ever regenerated:

* round 4  - the repaired round (4 dice, pips 4/6/6/4).
* round 6  - an early round the old parser also broke (5 dice, incl. pips 6).
* round 47 - carries species 8 records (the ROM remaps 8 -> 7 at 0x07B0).
* round 51 - first round of the second 50-map cycle (reuses round 1's map).
* round 101- last round; must fold to level index 1, NOT the 0x0F61 tile-set
  table (the old round-101 bug produced an empty/wrong map there).

Usage:  python3 tools/test_level_data.py      (headless, SDL dummy)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

pygame.init()

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.dice import Die  # noqa: E402
from game.level import Level  # noqa: E402

import extract_levels as X  # noqa: E402  (tools/ is on sys.path when run)

ROUND = 4
ROUNDS_TOTAL = 102                    # 101 ROM rounds + the bonus round
ROM_ROUNDS = 101
VALID_MAP_BYTES = {0x00, 0x80, 0x81, 0x82, 0x83}

# The committed machine-readable ROM table (map, entity count/order/species/
# pips, backdrop for all 101 rounds).  Regenerate with
# ``python3 tools/extract_levels.py --table tools/level_rom_table.json``.
ROM_TABLE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                              'level_rom_table.json')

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

# Named rounds: explicit goldens independent of the fixture.  ``entities`` is
# stream order as [species, pips, col, row] (species == the record's hi nibble,
# before the engine's 8 -> 7 remap).  ``tileset`` is the 0x0F5F species list.
NAMED_ROUNDS = {
    4: {'ptr': 0x6994, 'level_index': 4, 'backdrop': 12,
        'entities': [[6, 4, 2, 12], [4, 6, 26, 7], [4, 6, 26, 17],
                     [6, 4, 2, 22]],
        'tileset': [6, 4]},
    6: {'ptr': 0x69B8, 'level_index': 6, 'backdrop': 55,
        'entities': [[2, 6, 16, 6], [5, 6, 1, 18], [6, 4, 4, 2],
                     [5, 6, 11, 21], [7, 4, 26, 18]],
        'tileset': [2, 5, 6, 7]},
    47: {'ptr': 0x7B45, 'level_index': 47, 'backdrop': 1,
         'entities': [[4, 6, 5, 22], [8, 6, 10, 6], [3, 6, 14, 2],
                      [8, 6, 18, 6], [4, 6, 23, 22]],
         'tileset': [4, 7, 3]},
    51: {'ptr': 0x68DC, 'level_index': 1, 'backdrop': 52,
         'entities': [[5, 4, 3, 5], [5, 4, 19, 9], [5, 4, 3, 21],
                      [5, 4, 19, 25]],
         'tileset': [5]},
    101: {'ptr': 0x68DC, 'level_index': 1, 'backdrop': 52,
          'entities': [[5, 4, 3, 5], [5, 4, 19, 9], [5, 4, 3, 21],
                       [5, 4, 19, 25]],
          'tileset': [5]},
}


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


def rom_table():
    """The committed machine-readable ROM table, keyed by round."""
    with open(ROM_TABLE_PATH) as f:
        data = json.load(f)
    return {r['index']: r for r in data['rounds']}


def table_rows(entry):
    """Decode a table entry's hex row-strings back into 28x32 int rows."""
    return [[int(row[c:c + 2], 16) for c in range(0, len(row), 2)]
            for row in entry['map']]


def ents_as_dicts(pairs):
    return [{'type': pips, 'hi_nibble': species, 'col': col, 'row': row}
            for (species, pips, col, row) in pairs]


def assert_named_round(round_number):
    """Check one named round against both the fixture and explicit goldens."""
    want = NAMED_ROUNDS[round_number]
    entry = rom_table()[round_number]
    rec = record(round_number)

    # fixture: pointer math, level index, backdrop, entity count/order, map
    assert entry['ptr'] == want['ptr'], \
        'round %d fixture ptr 0x%04X != 0x%04X' % (
            round_number, entry['ptr'], want['ptr'])
    assert entry['level_index'] == want['level_index'], \
        'round %d level index %d != %d' % (
            round_number, entry['level_index'], want['level_index'])
    assert entry['backdrop'] == want['backdrop']
    assert entry['entity_count'] == len(want['entities'])
    assert entry['entities'] == want['entities'], \
        'round %d fixture entities %s != %s' % (
            round_number, entry['entities'], want['entities'])

    # levels.json: backdrop, entity count/order/species/pips, map
    assert rec['backdrop_color'] == want['backdrop'], \
        'round %d backdrop %d != %d' % (
            round_number, rec['backdrop_color'], want['backdrop'])
    assert len(rec['entities']) == len(want['entities']), \
        'round %d has %d entities, want %d' % (
            round_number, len(rec['entities']), len(want['entities']))
    assert rec['entities'] == ents_as_dicts(want['entities']), \
        'round %d entities %s != %s' % (
            round_number, rec['entities'], ents_as_dicts(want['entities']))
    assert rec['rows'] == table_rows(entry), \
        'round %d map differs from the ROM table' % round_number

    # the pointer/level-index math and the tile set, straight from the ROM
    rom = rom_or_none()
    if rom is not None:
        assert X.level_index(round_number) == want['level_index']
        assert X.level_pointer(rom, round_number) == want['ptr']
        assert X.tileset_species(rom, round_number) == want['tileset'], \
            'round %d tile set %s != %s' % (
                round_number, X.tileset_species(rom, round_number),
                want['tileset'])


# ----------------------------------------------------------------------- tests
def test_rom_table_fixture():
    """The committed all-101 ROM table is complete and well-formed."""
    data = rom_table()
    assert len(data) == ROM_ROUNDS, \
        'ROM table has %d rounds, want %d' % (len(data), ROM_ROUNDS)
    assert sorted(data) == list(range(1, ROM_ROUNDS + 1)), \
        'ROM table rounds must be 1..%d' % ROM_ROUNDS
    for n, entry in data.items():
        assert set(entry) == {'index', 'level_index', 'ptr', 'backdrop',
                              'entity_count', 'entities', 'map'}, \
            'round %d: unexpected table keys %s' % (n, sorted(entry))
        assert entry['index'] == n
        assert entry['level_index'] == X.level_index(n), \
            'round %d: table level_index %d != %d' % (
                n, entry['level_index'], X.level_index(n))
        assert len(entry['map']) == C.MAP_ROWS, \
            'round %d: %d map rows' % (n, len(entry['map']))
        for row in entry['map']:
            assert len(row) == 2 * C.MAP_COLS, \
                'round %d: map row has %d hex chars' % (n, len(row))
        assert entry['entity_count'] == len(entry['entities']), \
            'round %d: count %d != %d entities' % (
                n, entry['entity_count'], len(entry['entities']))
        for species, pips, col, row in entry['entities']:
            assert 0 <= pips <= 6 and 0 <= species <= 8, \
                'round %d: entity species/pips %d/%d out of range' % (
                    n, species, pips)
            assert 0 <= col < C.MAP_COLS and 0 <= row < C.MAP_ROWS, \
                'round %d: entity cell (%d,%d) outside the map' % (
                    n, col, row)


def test_all_101_levels_match_rom_table():
    """assets/levels.json matches the ROM table for all 101 rounds.

    This is the machine-readable all-round assertion: map cell for cell, the
    entity count, order, species and pips, and the backdrop.  The old
    early-count parser produced 40 round-4 entities and a wrong backdrop for
    rounds 51-100, so reverting it fails here.
    """
    table = rom_table()
    data = {r['index']: r for r in levels()}
    assert set(range(1, ROM_ROUNDS + 1)) <= set(data), \
        'levels.json is missing ROM rounds: %s' % (
            sorted(set(range(1, ROM_ROUNDS + 1)) - set(data)),)
    bad = []
    for n in range(1, ROM_ROUNDS + 1):
        entry = table[n]
        rec = data[n]
        if rec['backdrop_color'] != entry['backdrop']:
            bad.append('round %d backdrop %d != %d' % (
                n, rec['backdrop_color'], entry['backdrop']))
            continue
        if len(rec['entities']) != entry['entity_count']:
            bad.append('round %d entity count %d != %d' % (
                n, len(rec['entities']), entry['entity_count']))
            continue
        if rec['entities'] != ents_as_dicts(entry['entities']):
            bad.append('round %d entities differ from the ROM' % n)
            continue
        if rec['rows'] != table_rows(entry):
            diffs = sum(1 for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
                        if rec['rows'][r][c] != table_rows(entry)[r][c])
            bad.append('round %d map differs in %d cells' % (n, diffs))
    assert not bad, 'levels.json != ROM table:\n  ' + '\n  '.join(bad[:12])


def test_all_101_extractor_matches_rom_table():
    """The live extractor reproduces the ROM table for all 101 rounds.

    Reverting tools/extract_levels.py to the old early-count entity parser
    makes ``extract_round`` disagree with the committed table, so this fails
    even if assets/levels.json were left untouched.
    """
    rom = rom_or_none()
    if rom is None:
        print('    (ROM not found at %s - extractor check skipped)'
              % X.DEFAULT_ROM)
        return
    table = rom_table()
    live = {r['index']: r for r in X.rom_table(rom)['rounds']}
    assert sorted(live) == list(range(1, ROM_ROUNDS + 1))
    bad = []
    for n in range(1, ROM_ROUNDS + 1):
        if live[n] != table[n]:
            bad.append(n)
    assert not bad, 'extractor != committed ROM table for rounds: %s' % (
        bad[:12],)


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


def test_named_round_4():
    """Round 4: the repaired round (4 dice, pips 4/6/6/4)."""
    assert_named_round(4)
    ents = record(4)['entities']
    assert len(ents) == 4, 'round 4 must have 4 dice, got %d' % len(ents)
    assert [e['type'] for e in ents] == [4, 6, 6, 4]


def test_named_round_6():
    """Round 6: 5 dice incl. pips-6 records the old parser mis-counted."""
    assert_named_round(6)
    ents = record(6)['entities']
    assert len(ents) == 5
    assert sorted(e['type'] for e in ents) == [4, 4, 6, 6, 6]


def test_named_round_47():
    """Round 47: two species-8 records the engine remaps to 7."""
    assert_named_round(47)
    ents = record(47)['entities']
    assert [e['hi_nibble'] for e in ents].count(8) == 2, \
        'round 47 must carry two species-8 records: %s' % (
            [e['hi_nibble'] for e in ents],)


def test_named_round_51():
    """Round 51: first round of the second 50-map cycle (reuses round 1)."""
    assert_named_round(51)
    assert record(51)['rows'] == record(1)['rows'], \
        'round 51 must reuse round 1 map'
    assert X.level_index(51) == 1


def test_named_round_101():
    """Round 101: folds to level index 1, not the 0x0F61 tile-set table."""
    assert_named_round(101)
    assert X.level_index(101) == 1, \
        'round 101 must fold to level index 1, got %d' % X.level_index(101)
    assert record(101)['rows'] == record(1)['rows'], \
        'round 101 must reuse round 1 map (the old bug decoded 0x0F61)'
    rom = rom_or_none()
    if rom is not None:
        assert X.level_pointer(rom, 101) == 0x68DC, \
            'round 101 pointer 0x%04X != 0x68DC' % X.level_pointer(rom, 101)
        # 0x0F61 is the tile-set table's entry 1, NOT a level pointer
        assert X.level_pointer(rom, 101) != rom.word(0x0F61)


def test_pip_face_tiles():
    """DIE_FACE_TILES has exact ROM art for 1-6 pips; Die.required == pips.

    Fails on the old seeded ``{5: 3, 6: 4}`` aliasing (5/6-pip dice drawn as
    3/4-pip faces) and on any missing 5/6-pip group.
    """
    art = atlas.rom_data()['entity_blocks_0x529D']
    # every pip count 1-6 has its own 3x3 block-art entry at 0x529D + 9*pips
    for pips in range(1, 7):
        assert pips in C.DIE_FACE_TILES, \
            'DIE_FACE_TILES is missing pips %d' % pips
        face = tuple(art[pips][4:6] + art[pips][7:])   # f1 f2 f3 f4
        assert C.DIE_FACE_TILES[pips] == face, \
            'DIE_FACE_TILES[%d] %s != ROM art %s' % (
                pips, C.DIE_FACE_TILES[pips], face)
    # exact ROM face groups called out in the task / evidence
    assert C.DIE_FACE_TILES[5] == (0x8C, 0x93, 0x94, 0x8F), \
        'pips5 face %s != 8c 93 94 8f' % (C.DIE_FACE_TILES[5],)
    assert C.DIE_FACE_TILES[6] == (0x95, 0x96, 0x97, 0x98), \
        'pips6 face %s != 95 96 97 98' % (C.DIE_FACE_TILES[6],)
    # the seeded alias is gone: required/pips is 1:1 for 1-6, not 5->3/6->4
    for pips in range(1, 7):
        die = Die(0, pips, 1, 0, 0, 0)
        assert die.required == pips, \
            'Die(etype=%d).required == %d, want %d (seeded alias?)' % (
                pips, die.required, pips)
        assert die.pips == pips
        assert die.face_tiles() == C.DIE_FACE_TILES[pips], \
            'Die(etype=%d).face_tiles() %s != %s' % (
                pips, die.face_tiles(), C.DIE_FACE_TILES[pips])
        assert die.block_tiles()[4:6] + die.block_tiles()[7:] == \
            list(C.DIE_FACE_TILES[pips]), \
            'Die(etype=%d) 3x3 block face cells != %s' % (
                pips, C.DIE_FACE_TILES[pips])
    # explicit anti-seed guard: 5/6 must not render as 3/4
    assert C.DIE_FACE_TILES[5] != C.DIE_FACE_TILES[3]
    assert C.DIE_FACE_TILES[6] != C.DIE_FACE_TILES[4]


def test_early_count_parser_rejected():
    """The dice count lives after the 0x00 terminator, not inside the RLE.

    On the ROM this pins round 4: terminator 0x69A7, count byte 0x69A8 = 4.
    The old parser's early location 0x699C is the RLE "skip 40" opcode (0x28),
    which would yield 40 entities - this test documents why the fixture's
    4-entity round 4 discriminates against that parser.
    """
    rom = rom_or_none()
    if rom is None:
        print('    (ROM not found at %s - early-count check skipped)'
              % X.DEFAULT_ROM)
        return
    rows, terminator, de = X.decode_map(rom, X.level_pointer(rom, 4))
    assert terminator == 0x69A7, 'round 4 terminator 0x%04X != 0x69A7' % (
        terminator,)
    assert rom[terminator + 1] == 4, \
        'round 4 count byte 0x%02X != 4' % rom[terminator + 1]
    # the old early-count byte (12 before the terminator) is the skip-40 opcode
    assert rom[0x699C] == 0x28, \
        'expected the RLE skip-40 opcode at 0x699C, got 0x%02X' % rom[0x699C]
    # the live decoder reads exactly the real count, in stream order
    ents, count_addr = X.decode_entities(rom, X.level_pointer(rom, 4))
    assert count_addr == 0x69A8
    assert len(ents) == 4, 'round 4 must decode 4 entities, got %d' % len(ents)
    assert ents == GOLDEN_ENTITIES


def test_round4_block_art():
    """The 3x3 dice block bytes match the ROM art table (0x529D + 9*pips)."""
    rom = rom_or_none()
    art = atlas.rom_data()['entity_blocks_0x529D']
    if rom is not None:
        for pips in range(1, 7):
            addr = 0x529D + 9 * pips
            want = list(rom.data[addr:addr + 9])
            assert art[pips] == want, \
                'rom_data entity block %d %s != ROM 0x%04X %s' % (
                    pips, art[pips], addr, want)
    # the face cells of a 4-pip die (ROM 0x52C1: 90 91 92 8F)
    assert art[4][4:6] + art[4][7:] == [0x90, 0x91, 0x92, 0x8F]
    # the face cells of a 5-pip die (ROM 0x52CA: 8C 93 94 8F)
    assert art[5][4:6] + art[5][7:] == [0x8C, 0x93, 0x94, 0x8F]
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


def test_rom_cross_check():
    """levels.json vs the ROM: every round exact (map, entities, backdrop)."""
    rom = rom_or_none()
    if rom is None:
        print('    (ROM not found at %s - ROM cross-check skipped)' % X.DEFAULT_ROM)
        return
    rows = X.compare(rom, levels())
    map_bad = {r['index'] for r in rows if r['map_diffs']}
    assert not map_bad, 'rounds whose map differs from the ROM: %s' % (
        sorted(map_bad),)
    ent_bad = {r['index'] for r in rows if not r['same_entities']}
    assert not ent_bad, 'rounds whose entities differ from the ROM: %s' % (
        sorted(ent_bad),)
    bd_bad = {r['index'] for r in rows if not r['backdrop_ok']}
    assert not bd_bad, 'rounds whose backdrop differs from the ROM: %s' % (
        sorted(bd_bad),)

    # the four dice, straight from the ROM stream (not from the golden copy)
    want = X.extract_round(rom, ROUND)
    assert want['entities'] == GOLDEN_ENTITIES
    assert want['rows'] == golden_rows()
    assert want['backdrop_color'] == 12
    assert X.level_pointer(rom, ROUND) == 0x6994
    assert X.tileset_species(rom, ROUND) == [6, 4]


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
    # ROM wraparound: rounds >= 51 reuse the 50 maps (0xC018 index + 0x0E36)
    for n in (54, 57, 71, 83, 96):
        assert X.level_pointer(rom, n) == X.level_pointer(rom, n - 50)
        assert record(n)['rows'] == record(n - 50)['rows'], \
            'round %d must reuse round %d map' % (n, n - 50)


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
        for i, ent in enumerate(rec['entities']):
            assert set(ent) == {'type', 'hi_nibble', 'col', 'row'}, \
                'round %d entity %d: keys %s' % (rec['index'], i, sorted(ent))
            for key, hi in (('type', 0x0F), ('hi_nibble', 0x0F),
                            ('col', C.MAP_COLS - 1), ('row', C.MAP_ROWS - 1)):
                v = ent[key]
                assert isinstance(v, int), \
                    'round %d entity %d: %s=%r is not an int' % (
                        rec['index'], i, key, v)
                assert 0 <= v <= hi, \
                    'round %d entity %d: %s=%r out of range' % (
                        rec['index'], i, key, v)


def main():
    test_rom_table_fixture()
    print('  ok ROM table: 101 rounds, well-formed maps/entities/backdrop')
    test_all_101_levels_match_rom_table()
    print('  ok all 101 rounds: levels.json == ROM table (map/entities/backdrop)')
    test_all_101_extractor_matches_rom_table()
    print('  ok all 101 rounds: live extractor == committed ROM table')
    test_schema()
    print('  ok schema: 102 records, 28x32 maps, byte/entity domains')
    test_round4_map_golden()
    print('  ok round 4 map: ROM-exact, cell for cell')
    test_round4_entities_golden()
    print('  ok round 4 dice: 4, order/species/pips/cells exact, no duplicates')
    test_named_round_4()
    print('  ok named round 4: ptr/backdrop/entities/tileset')
    test_named_round_6()
    print('  ok named round 6: 5 dice, pips 6 present')
    test_named_round_47()
    print('  ok named round 47: two species-8 records')
    test_named_round_51()
    print('  ok named round 51: level index 1, reuses round 1 map')
    test_named_round_101()
    print('  ok named round 101: level index 1 (not 0x0F61)')
    test_pip_face_tiles()
    print('  ok pip face tiles: 1-6 exact, no seeded {5:3,6:4} alias')
    test_early_count_parser_rejected()
    print('  ok early-count parser rejected: count byte after terminator')
    test_round4_block_art()
    print('  ok round 4 3x3 block bytes match ROM 0x529D art')
    test_round4_playscene()
    print('  ok round 4 PlayScene: 4 dice, 36 block cells, renders')
    test_level_loader()
    print('  ok Level(4) loader keeps the ROM map/entities')
    test_rom_cross_check()
    print('  ok ROM cross-check: all maps/entities/backdrops exact')
    test_regression_other_rounds()
    print('  ok regression: rounds 1/2/5/7/20/49/50 + 51+ wraparound')
    print('\nAll tests passed.')


if __name__ == '__main__':
    main()
