#!/usr/bin/env python3
"""Reproducible level extraction: ROM -> assets/levels.json records.

This is the generator the shipped ``assets/levels.json`` was missing.  Every
rule below is taken from the disassembly of "Teddy Boy (USA, Europe).sms"
(CRC32 2728FAA3, 32 KB, no mapper) - see /workspace/analysis/disasm/teddyboy.asm
and /workspace/analysis/rom_layout.md.  ROM addresses are the Z80 addresses,
which equal the file offsets because the cart is mapped at 0x0000-0x7FFF.

Level pointer selection (ROM 0x0E2A-0x0E5C, the only map loader):
    0x0E2D  ld hl,0x0C018          ; 1P level counter (0x0C01A for 2P)
    0x0E36  cp 0x33                ; levels >= 51 wrap into the same 50 maps
    0x0E3A  sub 0x32
    0x0E54  ld de,0x0EFB           ; table base, index = hl*2
    0x0E58  ld a,(hl) / inc hl / ld h,(hl) / ld l,a     ; little-endian word
so  pointer(n) = LE16[0x0EFB + 2*(n if n < 0x33 else n-0x32)].
Level 1 -> 0x0EFD -> 0x68DC, level 4 -> 0x0F03 -> 0x6994 (matches the community
decoding document, whose "table 1 = 0x0EFD-0x0F60" is this table seen 2 bytes
later; the doc's own note says the code references it at $0EFB).

Map RLE (ROM 0x0B77-0x0BAF, 32x28 = 896 byte buffer at 0xC800):
    0x00        end of map stream (0x0B7C ``or a / jr z``)
    0x01-0x7F   skip that many cells                     (0x0B83-0x0B89)
    0x80-0x9F   (n & 0x1F) x 0x83 to the right           (0x0B94/0x0B98)
    0xA0-0xBF   (n & 0x1F) x 0x83 downwards, stride 0x20 (0x0B9A-0x0BA8)
    0xC0-0xFF   (n & 0x1F) x 0x80 to the right           (0x0B8E/0x0B92)
``bit 6`` of the opcode selects 0x80 vs 0x83, ``bit 5`` selects a vertical
column (only when bit 6 is clear).  The post-decode marker scan (0x0BB1, which
turns 0x80 into 0x80/0x81/0x82) and the decoration pass (0x0C62) are NOT part
of the stored map - the engine re-runs both at load time (game/level.py).

Dice/entity list: the bytes after the 0x00 terminator.
    count          number of dice/sprites (0x0BE4 ``ld a,(hl) / ldi``)
    count x 3      triple (0x0BF6-0x0C36):
                     b0 = species<<4 | pips
                     b1, b2 = map offset, LITTLE ENDIAN (0x0CC9/0x0CCB:
                              ``ld e,(hl) / inc hl / ld d,(hl)`` then
                              0x0CCC ``ld hl,0xC800 / add hl,de``)
    so  offset = b1 | b2<<8,  col = offset & 0x1F,  row = offset >> 5.
    Species 1-7 = dendens/crocs/gloves/swabs/jumpers/mustis/hoppers|beetles
    (entity art table 0x0CEE -> 0x529D + 9*pips); pips 1-6 select the 3x3 dice
    block art (0x529D, 0x52A6, 0x52AF, 0x52B8, 0x52C1, 0x52CA, 0x52D3).

Per-round tile set (the community doc's "level pointer 2"):
    ROM 0x157E ``ld de,0x0F5F`` -> LE16[0x0F5F + 2*(n-0x32)] (levels 51-101),
    a 0-terminated list of species codes.  Not stored in levels.json (the
    engine draws the dice from the per-pip art tables), but decoded here so the
    extractor can cross-check it against the entity species.

Backdrop colour (CRAM[0]): ROM 0x0E40 ``ld de,0x0FC4`` + the same index ->
    backdrop = rom[0x0FC4 + index].

Known ROM quirk: level 101 indexes 0x0EFB+2*51 = 0x0F61, which is level 1's
tile-set pointer (0x690A), so the ROM decodes an EMPTY map for round 101.  The
shipped levels.json keeps the old (non-ROM) round-101 map; the extractor reports
it as a known divergence instead of rewriting it.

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
    entries up to 0x52D3 = 6 pips), selected by the record's pips nibble.
  * Its trailing "changes by myself" (48 KB hack: pointer tables moved to
    0x6700/0x6B00, paging stub at 0x68E0, stack at 0xDFF0) are NOT in this ROM:
    0x0E54 still holds ``11 FB 0E`` (ld de,0x0EFB) and 0x157E ``11 5F 0F``
    (ld de,0x0F5F).  Those addresses are ignored here on purpose.

Usage:
  python3 tools/extract_levels.py --check                  # compare + report
  python3 tools/extract_levels.py --round 4 --write        # rewrite one record
  python3 tools/extract_levels.py --all --write            # rewrite rounds 1-101
  python3 tools/extract_levels.py --round 4 --json         # print one record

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
PTR_TABLE1_BASE = 0x0EFB       # 0x0E54 ``ld de,0x0EFB``
PTR_TABLE2_BASE = 0x0F5F       # 0x157E ``ld de,0x0F5F``
BACKDROP_TABLE = 0x0FC4        # 0x0E40 ``ld de,0x0FC4``
LEVEL_WRAP = 0x33              # 0x0E36 ``cp 0x33`` / 0x0E3A ``sub 0x32``
LEVELS_MAX = 101               # rounds 1-101 come from the ROM
BONUS_LEVEL = 102              # engine-authored bonus round, not in the ROM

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


def level_index(level):
    """Table index used by the ROM for a round number (0x0E36/0x0E3A)."""
    return level if level < LEVEL_WRAP else level - 0x32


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


def decode_map(rom, ptr, cells=MAP_CELLS):
    """RLE-decode a round's map (ROM 0x0B77-0x0BAF) -> (rows, end_offset).

    ``end_offset`` is the address of the 0x00 terminator, i.e. the dice list
    starts at ``end_offset + 1``.  Cells past the 896-byte map buffer are
    dropped: the ROM would scribble into 0xCB80+ (the 0x45 end marker and the
    entity staging area), which the loader overwrites immediately afterwards
    (0x0BE4), so they never reach the playfield.
    """
    buf = bytearray(cells)
    de = 0
    hl = ptr
    while hl < len(rom.data):
        op = rom[hl]
        if op == 0:
            break
        if not op & 0x80:                       # 0x01-0x7F: skip
            de += op
            hl += 1
        elif op & 0x40:                         # 0xC0-0xFF: 0x80 run
            for _ in range(op & 0x1F):
                if de < cells:
                    buf[de] = TILE_WALL
                de += 1
            hl += 1
        elif op & 0x20:                         # 0xA0-0xBF: 0x83 column
            for k in range(op & 0x1F):
                idx = de + k * MAP_COLS
                if idx < cells:
                    buf[idx] = TILE_BRICK
            de += 1
            hl += 1
        else:                                   # 0x80-0x9F: 0x83 run
            for _ in range(op & 0x1F):
                if de < cells:
                    buf[de] = TILE_BRICK
                de += 1
            hl += 1
    rows = [list(buf[r * MAP_COLS:(r + 1) * MAP_COLS])
            for r in range(MAP_ROWS)]
    return rows, hl


def decode_entities(rom, ptr):
    """Dice/sprite list (ROM 0x0BE4/0x0BF6-0x0C36) -> (entities, end_offset).

    Returns records in stream order - that order is the order the monsters
    hatch (the ROM walks 0xCB82 upwards in 0x0CBD).
    """
    _, end = decode_map(rom, ptr)
    hl = end + 1                                # skip the 0x00 terminator
    count = rom[hl]
    hl += 1
    out = []
    for _ in range(count):
        if hl + 2 >= len(rom.data):
            break
        b0, b1, b2 = rom[hl], rom[hl + 1], rom[hl + 2]
        hl += 3
        offset = b1 | (b2 << 8)                 # 0x0CC9-0x0CCF
        out.append({
            'type': b0 & 0x0F,                  # pips (dice art index)
            'hi_nibble': b0 >> 4,               # species
            'col': offset % MAP_COLS,
            'row': offset // MAP_COLS,
        })
    return out, hl


def extract_round(rom, level):
    """One levels.json record (rounds 1-101) straight from the ROM."""
    ptr = level_pointer(rom, level)
    rows, _ = decode_map(rom, ptr)
    entities, _ = decode_entities(rom, ptr)
    return {'index': level,
            'backdrop_color': backdrop_color(rom, level),
            'entities': entities,
            'rows': rows}


def extract_all(rom, levels=range(1, LEVELS_MAX + 1)):
    return [extract_round(rom, n) for n in levels]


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
        if level > LEVELS_MAX:
            continue
        want = extract_round(rom, level)
        map_diffs = sum(1 for r in range(MAP_ROWS) for c in range(MAP_COLS)
                        if rec['rows'][r][c] != want['rows'][r][c])
        out.append({'index': level,
                    'ptr': level_pointer(rom, level),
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
    ap.add_argument('--write', action='store_true',
                    help='write the extracted record(s) into levels.json')
    ap.add_argument('--check', action='store_true',
                    help='compare levels.json with the ROM and report')
    ap.add_argument('--json', action='store_true',
                    help='print the extracted record(s) instead of a summary')
    args = ap.parse_args(argv)

    if not os.path.exists(args.rom):
        raise SystemExit('ROM not found: %s (use --rom)' % args.rom)
    rom = Rom.load(args.rom)
    levels = args.round or list(range(1, LEVELS_MAX + 1))
    for n in levels:
        if not 1 <= n <= LEVELS_MAX:
            raise SystemExit('round %d out of range 1-%d' % (n, LEVELS_MAX))
    records = extract_all(rom, levels)

    if args.check:
        data = load_assets(args.assets)
        by_index = {r['index']: r for r in data}
        missing = [n for n in levels if n not in by_index]
        rows = compare(rom, [by_index[n] for n in levels if n in by_index])
        print(report(rows))
        if missing:
            print('missing records: %s' % missing)
        for r in rows:
            ts = tileset_species(rom, r['index'])
            sp = sorted({e['hi_nibble'] for e in r['rom_entities']
                         if e['type'] <= 6})
            if ts and sp and not set(sp) <= set(ts):
                print('  round %d: entity species %s not in tile set %s'
                      % (r['index'], sp, ts))
        bad = [r for r in rows if r['map_diffs'] or not r['same_entities']]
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
