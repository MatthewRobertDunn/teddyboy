#!/usr/bin/env python3
"""Reproducible level extraction: ROM -> assets/levels.json records.

This is the generator the shipped ``assets/levels.json`` was missing.  Every
rule below is taken from the disassembly of "Teddy Boy (USA, Europe).sms"
(CRC32 2728FAA3, 32 KB, no mapper) - see /workspace/analysis/disasm/teddyboy.asm
and /workspace/analysis/rom_layout.md.  ROM addresses are the Z80 addresses,
which equal the file offsets because the cart is mapped at 0x0000-0x7FFF.

Round counter: the round number vs the LEVEL index
--------------------------------------------------
* RAM 0xC017/0xC018 is a 16-bit BCD pair: 0xC017 = the DISPLAYED round
  (BCD 1..100), 0xC018 = the *level index* (1..50).  The round-advance code
  (0x32F6-0x3318) does ``add a,1 / daa`` on 0xC017 and propagates the carry
  into 0xC018 - so the level index is +1 exactly on the 100->1 round wrap:
  rounds 1-50 -> index 1..50, rounds 51-100 -> index 1..50 again, and the
  engine's round 101 -> index 51.
* The map loader (0x0E2A-0x0E5C) reads **0xC018, the level index - not the
  round** - and re-wraps it: ``cp 0x33 / sub 0x32`` (0x0E36/0x0E3A) folds an
  index of 51 back to 1.  Both views therefore collapse to

      table_index(round) = ((round - 1) % 50) + 1

  round 1..50 -> index 1..50, rounds 51-100 -> 1..50, round 101 -> index 51
  folded to 1.  Getting this wrong is exactly the old round-101 bug: applying
  ``n - 0x32`` to the ROUND number 101 yields index 51 and lands on
  0x0EFB+102 = 0x0F61, which is the *tile-set* table's entry 1 (0x690A, the
  round-1 tile-set pointer) - 0x0F61 is not a level pointer at all.  The level
  pointer table holds exactly 50 entries at 0x0EFD..0x0F60; its last word
  (level 50 -> 0x7326) shares the two bytes 0x0F5F/0x0F60 with the tile-set
  table's unused slot 0.

Map stream (ROM 0x0B77-0x0BAF, 32x28 = 896-byte buffer at 0xC800)
-----------------------------------------------------------------
    ptr = LE16[0x0EFB + 2 * table_index]        (0x0E54 ``ld de,0x0EFB``)

  The decode loop stops ONLY at a 0x00 opcode (0x0B7A ``ld a,(hl)`` / 0x0B7B
  ``or a`` / 0x0B7C ``jr z``) - the terminator; it is never a run count.
  Every other byte is consumed as an opcode:

    0x01-0x7F   skip that many cells                     (0x0B83-0x0B89)
    0x80-0x9F   (n & 0x1F) x 0x83 to the right           (0x0B94/0x0B98)
    0xA0-0xBF   (n & 0x1F) x 0x83 downwards, stride 0x20 (0x0B9A-0x0BA8)
    0xC0-0xFF   (n & 0x1F) x 0x80 to the right           (0x0B8E/0x0B92)

  ``bit 6`` of the opcode selects 0x80 vs 0x83, ``bit 5`` selects a vertical
  column (only when bit 6 is clear).  The buffer is cleared to 0x00 first
  (0x0E0B-0x0E16, ``ldir`` over 0xC020..0xD03F), so cells past DE stay blank;
  DE itself is unchecked by the ROM, so a stream longer than 896 cells would
  scribble over 0xCB80 (the 0x45 end marker written at 0x0E25-0x0E27) and the
  entity staging area - no shipped stream does (max DE = 896), and the
  extractor raises if one would.  The post-decode marker scan (0x0BB1, which
  turns 0x80 into 0x80/0x81/0x82) and the decoration pass (0x0C62) are NOT part
  of the stored map - the engine re-runs both at load time (game/level.py).

Dice/entity list (ROM 0x0BE4 / 0x0BF6-0x0C36)
---------------------------------------------
  When the RLE loop stops, DE still holds the ROM address of the 0x00
  terminator (0x0BB1 ``ex de,hl`` moves the source pointer into DE and keeps
  it through the marker scan).  The entity copy then does ``ex de,hl`` /
  ``inc hl`` (0x0BF6/0x0BF7) and resumes at terminator+1:

    count          number of dice/sprites (0x0BFB ``ld a,(hl)`` + 0x0BFC ldi)
    count x 3      triples (0x0BFF-0x0C36, ``djnz`` on ``ld b,a``):
                     b0 = species<<4 | pips
                     b1, b2 = map offset, LITTLE ENDIAN (0x0CC9/0x0CCB:
                              ``ld e,(hl) / inc hl / ld d,(hl)`` then
                              0x0CCC ``ld hl,0xC800 / add hl,de``)
    so  offset = b1 | b2<<8,  col = offset & 0x1F,  row = offset >> 5.

  The unpacked 16-byte record lands at 0xCB82+16k: +0 pips (0x0C01-0x0C04),
  +2 species (0x0C08-0x0C0F), +3/+4 offset (0x0C12-0x0C17), +5 = (b1*8+8)&0xFF
  = hatch X (0x0C1A-0x0C1F), +6 = ((b1|b2<<8)>>2)&0xF8 = hatch Y (0x0C21-0x0C2A)
  and +7 required = b0 & 0x0F = the PIPS NIBBLE ITSELF (0x0C01/0x0C04 ``and
  0x0F`` parked with ``ex af,af'``, stored at 0x0C2C-0x0C2D).  The preset path
  (0x0C39-0x0C60) confirms the layout: ``pips = required - collected``.
  So required == pips == the block-art index 1:1 for every record 1-6 - the
  old ``{5: 3, 6: 4}`` seeding in game/dice.py had no ROM basis (80 dice carry
  pips 6 and 8 dice carry pips 5).  Species 1-7 = the walking monsters
  (species 8 is remapped to 7 by 0x07B0); pips 1-6 select the 3x3 dice block
  art 0x529D + 9*pips (entity art table 0x0CEE, 7 entries 0x529D..0x52D3).

Per-round tile set (0x157B-0x1584, table at 0x0F5F)
---------------------------------------------------
    ptr = LE16[0x0F5F + 2 * table_index]
  a 0-terminated list of species codes; decoded here so the extractor can
  cross-check it against the entity species.

Backdrop colour (CRAM[0]): ROM 0x0E40 ``ld de,0x0FC4`` + the same index ->
    backdrop = rom[0x0FC4 + table_index]
(the ROM writes the byte straight to CRAM 0x8000; the hardware keeps 6 bits,
 so the extractor stores value & 0x3F).

Community document ("teddy boy levels.txt") vs the ROM - audited, not followed:
  * Its pointer tables ("0x0EFD-0x0F60" / "0x0F61-0x0FC4", "referenced using
    $0EFB / $0F5F") are right: 0x0EFB/0x0F5F are the bases the code loads and
    the first entries are 0x68DC (round 1) and 0x690A (round 1 tile set).  Its
    per-level pointers (0x68DC/0x6994/0x69B5 ...) match this ROM exactly.
  * Its RLE ranges are WRONG.  It claims 0x80-0x9F floor, 0xA0-0xBF wall,
    0xC0-0xDF shootable blocks and 0xE0-0xFF "blocks in the last two rows".
    The code (0x0B8B-0x0BAC) only looks at bit 7, bit 6 and bit 5: 0x80-0x9F is
    a horizontal 0x83 (brick/platform) run, 0xA0-0xBF a VERTICAL 0x83 column,
    and 0xC0-0xFF a horizontal 0x80 (disappearing wall) run - bit 5 is ignored
    whenever bit 6 is set, so 0xE0-0xFF behaves like 0xC0-0xDF.  There is no
    "floor" or "wall" tile class in the map at all.
  * Its dice triple description is right in spirit (species<<4|pips, then the
    position and the screen band) but the exact packing is b1 = low byte and
    b2 = high byte of a 16-bit map offset, so row = offset>>5 is
    (b1>>5) + 8*b2 and col = b1 & 0x1F.
  * Its dice "mapping" tables at 0x52A6/0x52AF/0x52B8/0x52C1 are not per-die:
    they are the 3x3 block art for 1, 2, 3 and 4 pips (0x529D + 9*pips, 7
    entries up to 0x52D3 = 6 pips; 5 pips = 0x52CA).
  * Its trailing "changes by myself" (48 KB hack: pointer tables moved to
    0x6700/0x6B00, paging stub at 0x68E0, stack at 0xDFF0) are NOT in this ROM:
    0x0E54 still holds ``11 FB 0E`` (ld de,0x0EFB) and 0x157E ``11 5F 0F``
    (ld de,0x0F5F).  Those addresses are ignored here on purpose.

Usage:
  python3 tools/extract_levels.py --check                  # compare + report
  python3 tools/extract_levels.py --round 4 --write        # rewrite one record
  python3 tools/extract_levels.py --all --write            # rewrite rounds 1-101
  python3 tools/extract_levels.py --round 4 --json         # print one record
  python3 tools/extract_levels.py --audit audit.json       # machine-readable
                                                           # per-round table
  python3 tools/extract_levels.py --table tools/level_rom_table.json  # golden
                                                           # table for the tests

The ROM defaults to $TEDDYBOY_ROM or /workspace/uploads/Teddy Boy (USA,
Europe).sms; --rom overrides it.
"""
import argparse
import json
import os
import sys

DEFAULT_ROM = os.environ.get(
    'TEDDYBOY_ROM', '/workspace/uploads/Teddy Boy (USA, Europe).sms')
ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                      'assets', 'levels.json')

MAP_COLS = 32
MAP_ROWS = 28
MAP_CELLS = MAP_COLS * MAP_ROWS

# ---- ROM addresses (see the module docstring for the instruction evidence) --
PTR_TABLE1_BASE = 0x0EFB       # 0x0E54 ``ld de,0x0EFB`` (level pointers)
PTR_TABLE1_LAST = 0x0F60       # word 0x0F5F/0x0F60 = level 50's pointer: the
                               # table's last entry.  0x0F61 onwards belongs to
                               # the tile-set pointer table, not to a level.
PTR_TABLE2_BASE = 0x0F5F       # 0x157E ``ld de,0x0F5F`` (tile-set pointers)
BACKDROP_TABLE = 0x0FC4        # 0x0E40 ``ld de,0x0FC4`` (CRAM[0] colour)
LEVEL_WRAP = 0x33              # 0x0E36 ``cp 0x33`` / 0x0E3A ``sub 0x32``
LEVEL_CYCLE = 50               # 0xC017 round wrap 100->1 (+1 on 0xC018)
LEVELS_MAX = 101               # rounds 1-101 come from the ROM
BONUS_LEVEL = 102              # engine-authored bonus round, not in the ROM
BONUS_MAP_PTR = 0x3C96         # bonus init 0x38FC ``ld hl,0x3C96`` -> 0x0B77
BONUS_PALETTE = 0x3986         # bonus BG CRAM block (0x3973 init entry 1);
                               # byte 0 = CRAM[0] = the bonus backdrop
BONUS_ENTITY_COUNT = 0x14      # 0x3CCD count byte after the RLE terminator
MAP_BUFFER = 0xC800            # RLE destination (0x0B77 ``ld de,0xC800``)
MAP_END_MARKER = 0xCB80        # 0x0E27 ``ld (0xCB80),a`` with a = 0x45

TILE_BLANK = 0x00
TILE_BRICK = 0x83
TILE_WALL = 0x80


class Rom:
    """Thin byte-array wrapper (ROM == file offset, no bank switching)."""

    def __init__(self, data):
        self.data = data

    @classmethod
    def load(cls, path):
        with open(path, 'rb') as f:
            data = f.read()
        if len(data) != 32768:
            raise SystemExit('%s: expected a 32 KB SMS ROM, got %d bytes'
                             % (path, len(data)))
        return cls(data)

    def __getitem__(self, addr):
        return self.data[addr]

    def word(self, addr):
        return self.data[addr] | (self.data[addr + 1] << 8)


# --------------------------------------------------------------- level tables
def level_index(level):
    """Table index for a round: 0xC018 (level index) + the 0x0E36/0x0E3A wrap.

    Rounds 1-50 -> index 1..50 (0xC018 = the round), rounds 51-100 -> 1..50
    (0xC018 = the level index, +1 per 100->1 round wrap), round 101 -> level
    index 51, which ``cp 0x33 / sub 0x32`` folds back to 1.  One formula covers
    all of them - and it never lands on 0x0F61 (the tile-set pointer table).
    """
    return ((level - 1) % LEVEL_CYCLE) + 1


def level_pointer(rom, level):
    """Map-stream pointer for a round (0x0E2A-0x0E5C)."""
    return rom.word(PTR_TABLE1_BASE + 2 * level_index(level))


def tileset_pointer(rom, level):
    """Tile-set list pointer for a round (0x157B-0x1584)."""
    return rom.word(PTR_TABLE2_BASE + 2 * level_index(level))


def tileset_species(rom, level):
    """The round's 0-terminated species-code list (ROM 0x157E table)."""
    ptr = tileset_pointer(rom, level)
    out = []
    while ptr < len(rom.data) and rom[ptr] and len(out) < 16:
        out.append(rom[ptr])
        ptr += 1
    return out


def backdrop_color(rom, level):
    """Per-round CRAM[0] backdrop (0x0E40-0x0E4B)."""
    return rom[BACKDROP_TABLE + level_index(level)] & 0x3F


# ------------------------------------------------------------------- map RLE
def decode_map(rom, ptr, cells=MAP_CELLS):
    """RLE-decode a round's map (ROM 0x0B77-0x0BAF) -> (rows, terminator, de).

    Returns the 28x32 rows plus the address of the 0x00 terminator (the dice
    list starts at ``terminator + 1``, ROM 0x0BF6/0x0BF7) and the final DE
    (cells written/skipped).  Cells past the 896-byte map buffer are dropped:
    the ROM would scribble into 0xCB80+ (the 0x45 end marker and the entity
    staging area), which the loader overwrites immediately afterwards (0x0BE4),
    so they never reach the playfield.
    """
    buf = bytearray(cells)
    de = 0
    hl = ptr
    while hl < len(rom.data):
        op = rom[hl]
        if op == 0:                             # 0x0B7B ``or a`` / 0x0B7C jr z
            break
        if not op & 0x80:                       # 0x01-0x7F: skip (0x0B83)
            de += op
            hl += 1
        elif op & 0x40:                         # 0xC0-0xFF: 0x80 run (0x0B8E)
            for _ in range(op & 0x1F):
                if de < cells:
                    buf[de] = TILE_WALL
                de += 1
            hl += 1
        elif op & 0x20:                         # 0xA0-0xBF: 0x83 column
            for k in range(op & 0x1F):          # stride 0x20 (0x0B9E)
                idx = de + k * MAP_COLS
                if idx < cells:
                    buf[idx] = TILE_BRICK
            de += 1                             # 0x0BA7 ``inc de``
            hl += 1
        else:                                   # 0x80-0x9F: 0x83 run
            for _ in range(op & 0x1F):
                if de < cells:
                    buf[de] = TILE_BRICK
                de += 1
            hl += 1
    rows = [list(buf[r * MAP_COLS:(r + 1) * MAP_COLS])
            for r in range(MAP_ROWS)]
    return rows, hl, de


def decode_entities(rom, ptr, cells=MAP_CELLS):
    """Dice/sprite list (ROM 0x0BE4/0x0BF6-0x0C36) -> (entities, count_addr).

    The count byte is the FIRST byte after the 0x00 map terminator (0x0BF6
    ``ex de,hl``, 0x0BF7 ``inc hl``, 0x0BFB ``ld a,(hl)``) and the loader then
    reads exactly ``count`` triples (0x0BFF ``djnz`` on ``ld b,a``) - no
    length-based or heuristic end detection.  Raises when the map stream would
    overflow the 896-cell buffer (no shipped stream does).  Returns records in
    stream order: that order is the order the monsters hatch (the ROM walks
    0xCB82 upwards in 0x0CBD).
    """
    _, terminator, de = decode_map(rom, ptr, cells)
    if de > cells:
        raise ValueError('map stream at 0x%04X overflows the %d-cell buffer '
                         '(DE=%d); the ROM would corrupt 0xCB80+'
                         % (ptr, cells, de))
    count_addr = terminator + 1
    count = rom[count_addr]
    hl = count_addr + 1
    out = []
    for _ in range(count):
        if hl + 2 >= len(rom.data):
            raise ValueError('dice list at 0x%04X runs off the ROM' % hl)
        b0, b1, b2 = rom[hl], rom[hl + 1], rom[hl + 2]
        hl += 3
        offset = b1 | (b2 << 8)                 # 0x0CC9-0x0CCF
        out.append({
            'type': b0 & 0x0F,                  # pips (dice art index)
            'hi_nibble': b0 >> 4,               # species
            'col': offset % MAP_COLS,
            'row': offset // MAP_COLS,
        })
    return out, count_addr


def extract_round(rom, level):
    """One levels.json record (rounds 1-102) straight from the ROM."""
    if level == BONUS_LEVEL:
        return extract_bonus(rom)
    ptr = level_pointer(rom, level)
    rows, _, _ = decode_map(rom, ptr)
    entities, _ = decode_entities(rom, ptr)
    return {'index': level,
            'backdrop_color': backdrop_color(rom, level),
            'entities': entities,
            'rows': rows}


def extract_bonus(rom):
    """The BONUS ROUND record (index 102) straight from the ROM.

    The bonus map stream is loaded by its own init (0x388E-0x393F), not by
    the normal round loader: 0x38FC ``ld hl,0x3C96`` -> ``call 0x0B77`` with
    the same RLE decoder, and the dice list follows the 0x00 terminator at
    0x3CCC (count 0x14 = 20 dice at 0x3CCD, ROM 0x3902 ``call 0x0BF6``).

    The stream uses ONLY 0x83 platform runs (0x80-0x9F opcodes) - there is no
    0x80/0x81/0x82 wall byte anywhere, so the 0x0BB1 marker scan and the
    breakable-wall bullet path (0x1C1E ``cp 0x83 / ret nc``) never touch this
    level.  The backdrop is the bonus CRAM[0] = the first byte of the bonus
    BG palette block at 0x3986 (0x38 = light blue), not a 0x0FC4 table entry.
    """
    rows, _, _ = decode_map(rom, BONUS_MAP_PTR)
    entities, count_addr = decode_entities(rom, BONUS_MAP_PTR)
    if rom[count_addr] != BONUS_ENTITY_COUNT:
        raise ValueError('bonus dice count at 0x%04X is %d, expected %d'
                         % (count_addr, rom[count_addr], BONUS_ENTITY_COUNT))
    return {'index': BONUS_LEVEL,
            'backdrop_color': rom[BONUS_PALETTE] & 0x3F,
            'entities': entities,
            'rows': rows}


def extract_all(rom, levels=None):
    if levels is None:
        levels = list(range(1, LEVELS_MAX + 1)) + [BONUS_LEVEL]
    return [extract_round(rom, n) for n in levels]


# ------------------------------------------------------------------ auditing
def rom_table(rom, levels=range(1, LEVELS_MAX + 1)):
    """Compact machine-readable per-round ROM table (the test's golden fixture).

    One entry per round: the pointer math, the backdrop byte, the parsed
    dice/sprites in stream order ([species, pips, col, row]) and the full 28x32
    map as 28 hex row-strings.  ``python3 tools/extract_levels.py --table
    tools/level_rom_table.json`` regenerates it from the ROM; the test asserts
    both ``assets/levels.json`` and the live extractor against it, so a
    regression to the old early-count entity parser or a wrong pointer index
    fails immediately.
    """
    out = {
        'rom_crc32': '2728FAA3',
        'source': 'Teddy Boy (USA, Europe).sms',
        'note': 'Machine-readable per-round ROM table (map, entity '
                'count/order/species/pips, backdrop). Regenerated with '
                'tools/extract_levels.py --table; asserted by '
                'tools/test_level_data.py.',
        'rounds': [],
    }
    for rec in audit_table(rom, levels):
        out['rounds'].append({
            'index': rec['index'],
            'level_index': rec['level_index'],
            'ptr': rec['ptr'],
            'backdrop': rec['backdrop_color'],
            'entity_count': rec['dice_count'],
            'entities': [[e['hi_nibble'], e['type'], e['col'], e['row']]
                         for e in rec['entities']],
            'map': [''.join('%02x' % v for v in row) for row in rec['rows']],
        })
    return out


def audit_table(rom, levels=range(1, LEVELS_MAX + 1)):
    """Machine-readable per-round ROM facts (used by --audit and the tests).

    One dict per round with the pointer math spelled out: the table index, the
    map-stream pointer and its table address, the RLE terminator/count
    addresses, the raw dice-list bytes, the parsed entities, the backdrop table
    byte and the tile-set list.  The bonus round (102) is audited from its own
    0x388E init addresses instead of the shared pointer table.
    """
    out = []
    for n in levels:
        if n == BONUS_LEVEL:
            rows, terminator, de = decode_map(rom, BONUS_MAP_PTR)
            entities, count_addr = decode_entities(rom, BONUS_MAP_PTR)
            out.append({
                'index': n,
                'level_index': n,
                'ptr': BONUS_MAP_PTR,
                'ptr_addr': 0x38FC,             # ``ld hl,0x3C96`` operand
                'terminator': terminator,
                'count_addr': count_addr,
                'dice_count': entities and rom[count_addr] or 0,
                'map_cells': de,
                'dice_bytes': [rom[a] for a in range(count_addr,
                                                     count_addr + 1
                                                     + 3 * len(entities))],
                'entities': entities,
                'backdrop_addr': BONUS_PALETTE,
                'backdrop_raw': rom[BONUS_PALETTE],
                'backdrop_color': rom[BONUS_PALETTE] & 0x3F,
                'tileset_ptr': 0,               # no tile-set list for 102
                'tileset_species': [],
                'rows': rows,
            })
            continue
        idx = level_index(n)
        ptr = rom.word(PTR_TABLE1_BASE + 2 * idx)
        rows, terminator, de = decode_map(rom, ptr)
        entities, count_addr = decode_entities(rom, ptr)
        count = rom[count_addr]
        out.append({
            'index': n,
            'level_index': idx,
            'ptr': ptr,
            'ptr_addr': PTR_TABLE1_BASE + 2 * idx,
            'terminator': terminator,
            'count_addr': count_addr,
            'dice_count': count,
            'map_cells': de,
            'dice_bytes': [rom[a] for a in range(count_addr,
                                                 count_addr + 1 + 3 * count)],
            'entities': entities,
            'backdrop_addr': BACKDROP_TABLE + idx,
            'backdrop_raw': rom[BACKDROP_TABLE + idx],
            'backdrop_color': rom[BACKDROP_TABLE + idx] & 0x3F,
            'tileset_ptr': rom.word(PTR_TABLE2_BASE + 2 * idx),
            'tileset_species': tileset_species(rom, n),
            'rows': rows,
        })
    return out


# --------------------------------------------------------------------- tools
def load_assets(path=ASSETS):
    with open(path) as f:
        return json.load(f)


def save_assets(data, path=ASSETS):
    """Rewrite assets/levels.json byte-identically apart from the change."""
    with open(path, 'w') as f:
        f.write(json.dumps(data, indent=2))


def compare(rom, records):
    """Compare assets/levels.json with the ROM.

    Returns a list of dicts: {index, map_diffs, rom_entities, json_entities,
    same_entities}.  Rounds whose record is missing count as fully different.
    """
    out = []
    for rec in records:
        level = rec['index']
        if level == BONUS_LEVEL:
            want = extract_bonus(rom)
        else:
            if level > LEVELS_MAX:
                continue
            want = extract_round(rom, level)
        map_diffs = sum(1 for r in range(MAP_ROWS) for c in range(MAP_COLS)
                        if rec['rows'][r][c] != want['rows'][r][c])
        out.append({'index': level,
                    'ptr': (BONUS_MAP_PTR if level == BONUS_LEVEL
                            else level_pointer(rom, level)),
                    'map_diffs': map_diffs,
                    'rom_entities': want['entities'],
                    'json_entities': rec['entities'],
                    'same_entities': rec['entities'] == want['entities'],
                    'backdrop_ok':
                        rec['backdrop_color'] == want['backdrop_color']})
    return out


def report(rows):
    """Human-readable audit of compare() output."""
    lines = []
    bad = [r for r in rows if r['map_diffs'] or not r['same_entities']
           or not r['backdrop_ok']]
    lines.append('rounds checked: %d' % len(rows))
    lines.append('rounds matching the ROM: %d' % (len(rows) - len(bad)))
    for r in bad:
        lines.append('  round %3d (ptr 0x%04X): map cells differ %d, '
                     'entities rom=%d json=%d%s, backdrop %s'
                     % (r['index'], r['ptr'], r['map_diffs'],
                        len(r['rom_entities']), len(r['json_entities']),
                        '' if r['same_entities'] else ' MISMATCH',
                        'ok' if r['backdrop_ok'] else 'MISMATCH'))
    return '\n'.join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='extract_levels.py',
        description='Extract Teddy Boy round data from the ROM and '
                    'validate/repair assets/levels.json.')
    ap.add_argument('--rom', default=DEFAULT_ROM, help='path to the SMS ROM')
    ap.add_argument('--assets', default=ASSETS, help='levels.json to read/write')
    ap.add_argument('--round', type=int, action='append', default=None,
                    help='round to extract (repeatable; default all 1-101)')
    ap.add_argument('--all', action='store_true',
                    help='same as the default: rounds 1-%d' % LEVELS_MAX)
    ap.add_argument('--write', action='store_true',
                    help='write the extracted record(s) into levels.json')
    ap.add_argument('--check', action='store_true',
                    help='compare levels.json with the ROM and report')
    ap.add_argument('--json', action='store_true',
                    help='print the extracted record(s) instead of a summary')
    ap.add_argument('--audit', metavar='PATH', default=None,
                    help='write the machine-readable per-round ROM audit '
                         'table (pointer math, dice list, backdrop, tile set) '
                         'as JSON')
    ap.add_argument('--table', metavar='PATH', default=None,
                    help='write the compact golden ROM table asserted by '
                         'tools/test_level_data.py (map, entities, backdrop)')
    args = ap.parse_args(argv)

    if not os.path.exists(args.rom):
        raise SystemExit('ROM not found: %s (use --rom)' % args.rom)
    rom = Rom.load(args.rom)
    levels = args.round or list(range(1, LEVELS_MAX + 1))
    for n in levels:
        if not 1 <= n <= BONUS_LEVEL:
            raise SystemExit('round %d out of range 1-%d' % (n, BONUS_LEVEL))
    records = extract_all(rom, levels)

    if args.audit:
        table = audit_table(rom, levels)
        with open(args.audit, 'w') as f:
            json.dump(table, f, indent=2)
        print('wrote the ROM audit table for %d round(s) to %s'
              % (len(table), args.audit))

    if args.table:
        table = rom_table(rom, levels)
        with open(args.table, 'w') as f:
            json.dump(table, f, indent=1)
        print('wrote the golden ROM table for %d round(s) to %s'
              % (len(table['rounds']), args.table))

    if args.check:
        data = load_assets(args.assets)
        by_index = {r['index']: r for r in data}
        missing = [n for n in levels if n not in by_index]
        rows = compare(rom, [by_index[n] for n in levels if n in by_index])
        print(report(rows))
        if missing:
            print('missing records: %s' % missing)
        for r in rows:
            if r['index'] == BONUS_LEVEL:
                continue                # 102 has no 0x0F5F tile-set list
            ts = tileset_species(rom, r['index'])
            sp = sorted({e['hi_nibble'] for e in r['rom_entities']
                         if e['type'] <= 6})
            if ts and sp and not set(sp) <= set(ts) | {8}:
                print('  round %d: entity species %s not in tile set %s'
                      % (r['index'], sp, ts))
        bad = [r for r in rows if r['map_diffs'] or not r['same_entities']
               or not r['backdrop_ok']]
        return 1 if (bad or missing) else 0

    if args.write:
        data = load_assets(args.assets)
        by_index = {r['index']: r for r in data}
        for rec in records:
            if rec['index'] not in by_index:
                raise SystemExit('levels.json has no record %d' % rec['index'])
            by_index[rec['index']].update(rec)
        save_assets(data, args.assets)
        print('wrote %d record(s) to %s' % (len(records), args.assets))
        return 0

    if args.json:
        print(json.dumps(records if len(records) > 1 else records[0],
                         indent=2))
        return 0

    for rec in records:
        print('round %3d ptr 0x%04X backdrop %2d dice/sprites %2d '
              'tile set %s'
              % (rec['index'], level_pointer(rom, rec['index']),
                 rec['backdrop_color'], len(rec['entities']),
                 tileset_species(rom, rec['index'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
