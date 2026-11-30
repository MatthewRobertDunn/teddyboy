#!/usr/bin/env python3
"""Extract the per-round enemy sprite bank from the read-only ROM.

The ROM reloads the enemy sprite pattern bank every round.  `enemy-spawn-
species.md` section 13.3 documents the loader (ROM 0x1572) but leaves the
descriptor packing open.  This tool finishes that decode and writes a JSON
asset the engine can draw from, so enemy art is no longer stuck on the
first-seen round-1 variant in ``assets/sprite_patterns.json``.

Decoded loader (ROM 0x1572 .. 0x15D3, all [STATIC])
--------------------------------------------------
::

    C052 = 2*round
    vram_addr(0x0700)                       ; 0x1577  rst 8
    p = word(0x0F5F + C052)                 ; per-round art pointer
    while True:
        count = ROM[p]; p += 1
        if count == 0: break
        if count == 1:                      ; 0x158C  base set
            copy ROM[0x5B7C] 0x400 bytes -> VRAM 0x0700
        d = 0x15D4 + 8*(count-1)            ; descriptor, 8 bytes
        src  = word(d+0)                    ; ROM pattern blob source
        n    = d[2]                         ; number of 0x40-byte chunks
        dest = d[4..5]                      ; (not needed: see below)
        for i in range(n):                  ; l029ah 0x029A
            copy 0x20 bytes src -> VRAM (raw)        ; sub_0019h
            copy 0x20 bytes src+0x20 -> VRAM (4bpp)  ; sub_02aah (bit-reverse)
            src += 0x40

The VDP address is set ONCE (0x0700 = sprite pattern 0x38 with the gameplay
sprite base 0x0000) and auto-increments, so the chunks are written
sequentially: chunk *k* lands in **pattern 0x38+2k (raw)** and **0x39+2k
(bit-reversed)**.  This was verified against ``evidence/enemy_sprite_frames
.json``: species 3 in round 11 (patterns 0x48/0x4A/0x4C/0x4E) resolves to ROM
0x58FC/0x591C/0x593C/0x595C raw, and species 5 in round 27 (0x39..0x43)
resolves to 0x675C..0x67FC bit-reversed -- both exactly as recorded.

The ROM art region 0x5700-0x6800 is stored as 4bpp *planar* rows (4 bytes per
8 pixels, one per bitplane); the "raw" pattern is the source bytes verbatim,
the "bitrev" pattern is what the ROM's 0x02AA expander writes (each source
byte bit-reversed).  Both forms are kept so a caller can pick whichever the
species' sprite script uses.

Usage::

    python3 tools/extract_enemy_banks.py                 # write the asset
    python3 tools/extract_enemy_banks.py --check         # verify the asset
    python3 tools/extract_enemy_banks.py --round 11      # print one round
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROM_PATH = os.environ.get(
    'TEDDYBOY_ROM', '/workspace/uploads/Teddy Boy (USA, Europe).sms')
OUT = os.path.join(BASE, 'assets', 'enemy_sprite_banks.json')

ROM_SIZE = 0x8000
ART_PTR_TABLE = 0x0F5F          # word per round (index = round number)
DESC_TABLE = 0x15D4             # 8-byte descriptor table
BASE_SET = 0x5B7C               # count==1 base pattern set (0x400 bytes)
FIRST_PATTERN = 0x38            # chunk 0 lands here (VRAM 0x0700)
CHUNK = 0x20                    # one 8x8 pattern = 0x20 bytes
PATTERNS_PER_CHUNK = 2          # raw at 0x38+2k, bitrev at 0x39+2k
MAX_ROUND = 50                  # art table holds rounds 1..50 (loader wraps)


def load_rom(path=ROM_PATH):
    with open(path, 'rb') as f:
        rom = f.read()
    if len(rom) != ROM_SIZE:
        raise SystemExit('%s is not the 32 KB Teddy Boy ROM' % path)
    return rom


def bit_reverse(byte):
    out = 0
    for i in range(8):
        if byte & (1 << i):
            out |= 1 << (7 - i)
    return out


def decode_4bpp_planar(blob):
    """32-byte SMS sprite pattern -> 8 rows of 8 hex pixel indices.

    Each row is 4 bytes (bitplanes 0-3); pixel x uses bit (7-x) of each plane
    (MSB first).  Verified against evidence/enemy_sprite_frames.json: ROM
    0x58FC row 0 ``00 07 00 07`` decodes to ``00000aaa`` exactly as recorded.
    """
    rows = []
    for y in range(8):
        p0, p1, p2, p3 = blob[y * 4:y * 4 + 4]
        row = []
        for x in range(8):
            bit = 7 - x
            v = ((p0 >> bit) & 1) | (((p1 >> bit) & 1) << 1) | \
                (((p2 >> bit) & 1) << 2) | (((p3 >> bit) & 1) << 3)
            row.append('%x' % v)
        rows.append(''.join(row))
    return rows


def round_descriptors(rom, round_no):
    """Descriptor indices loaded for a round, in order (0x1572 loop).

    The ROM loader does ``cp 0x33 / sub 0x32`` (0x0E36-0x0E3C), so rounds
    51..100 reuse rounds 1..50; the table itself only has 50 entries.
    """
    if round_no > MAX_ROUND:
        round_no = ((round_no - 1) % MAX_ROUND) + 1
    ptr = rom[ART_PTR_TABLE + 2 * round_no] | \
        (rom[ART_PTR_TABLE + 2 * round_no + 1] << 8)
    if not (0x4000 <= ptr < 0x8000):
        return []
    seq = []
    p = ptr
    guard = 0
    while guard < 64 and p < len(rom):
        count = rom[p]
        if count == 0:
            break
        if count > 7:                  # not a valid descriptor index
            break
        seq.append(count - 1)
        p += 1
        guard += 1
    return seq


def descriptor(rom, index):
    d = rom[DESC_TABLE + 8 * index: DESC_TABLE + 8 * index + 8]
    return d[0] | (d[1] << 8), d[2]


def round_chunks(rom, round_no):
    """Ordered list of (pattern_number, rom_offset) the round loads.

    Only the *source* chunks are needed; the destination pattern is implied by
    the sequential write (0x38+2k raw / 0x39+2k bitrev).  Returns
    ``{pattern_number: (rom_offset, transform)}``.
    """
    out = {}
    k = 0
    for idx in round_descriptors(rom, round_no):
        src, n = descriptor(rom, idx)
        for _ in range(n):
            even = FIRST_PATTERN + PATTERNS_PER_CHUNK * k
            out[even] = (src, 'raw')
            out[even + 1] = (src, 'bitrev')
            src += CHUNK
            k += 1
    return out


def build(rom, only=None):
    rounds = {}
    for r in ([only] if only else range(1, MAX_ROUND + 1)):
        chunks = round_chunks(rom, r)
        entry = {}
        for pattern, (offset, transform) in sorted(chunks.items()):
            blob = rom[offset:offset + CHUNK]
            if transform == 'bitrev':
                blob = bytes(bit_reverse(b) for b in blob)
            entry['%02x' % pattern] = {
                'hex': blob.hex(),
                'pixels': decode_4bpp_planar(blob),
            }
        rounds[str(r)] = {
            'descriptors': round_descriptors(rom, r),
            'patterns': entry,
        }
    return {
        '_meta': {
            'purpose': 'Per-round enemy sprite bank decoded from ROM 0x1572.',
            'rom': 'Teddy Boy (USA, Europe).sms',
            'rom_crc32': '2728FAA3',
            'loader': '0x1572',
            'art_pointer_table': '0x0F5F + 2*round',
            'descriptor_table': '0x15D4 + 8*(count-1)',
            'pattern_order': ('chunk k -> pattern 0x38+2k (raw) / 0x39+2k '
                              '(bit-reversed); VDP address set once at 0x0700'),
            'validated_against': 'evidence/enemy_sprite_frames.json',
            'validated_rounds': [11, 27],
            'note': ('The species sprite scripts select the pattern numbers; '
                     'the art at a given pattern number is what the round '
                     'loads there.  Species 3 round-11 and species 5 round-27 '
                     'patterns resolve byte-exactly to the recorded ROM '
                     'offsets.'),
        },
        'rounds': rounds,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--rom', default=ROM_PATH)
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--check', action='store_true',
                    help='compare the existing asset with a fresh decode')
    ap.add_argument('--round', type=int, default=None,
                    help='print one round instead of writing the asset')
    args = ap.parse_args(argv)

    rom = load_rom(args.rom)
    data = build(rom, only=args.round)

    if args.round is not None:
        r = str(args.round)
        if r not in data['rounds']:
            raise SystemExit('round %d out of range' % args.round)
        print(json.dumps(data['rounds'][r], indent=1))
        return 0

    if args.check:
        with open(args.out) as f:
            existing = json.load(f)
        if existing != data:
            raise SystemExit('asset %s is out of date' % args.out)
        print('OK  %s matches a fresh ROM decode' % args.out)
        return 0

    with open(args.out, 'w') as f:
        json.dump(data, f, indent=0, sort_keys=True)
    print('wrote %s (%d rounds)' % (args.out, len(data['rounds'])))
    return 0


if __name__ == '__main__':
    sys.exit(main())
