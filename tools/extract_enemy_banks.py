#!/usr/bin/env python3
"""Extract the per-round enemy sprite bank + RAM sprite scripts from the ROM.

The ROM reloads the enemy sprite patterns *and* the RAM sprite scripts every
round.  This tool decodes loader 0x1572 in full -- the VRAM pattern blocks, the
``count == 1`` base-set load, and the 0x15B9 run-length script expander -- and
writes a JSON asset the engine draws and animates from.  Every field was
validated byte-exactly against native Gearsystem VRAM *and* RAM dumps for all
50 rounds (``/tmp/sp/g_r<N>/f00700.bin``: VRAM 0x4000 | CRAM 32 | regs 16 |
RAM 0x2000).  See ``tools/test_enemy_banks.py``.

Decoded loader (ROM 0x1572 .. 0x15D3, all [STATIC])
--------------------------------------------------
::

    C054 = 0x38                             ; 0x1572  running delta for 0x15B9
    vram_addr(0x0700)                       ; 0x1577  set ONCE, auto-increments
    p = word(0x0F5F + 2*round)              ; per-round count/species stream
    while True:
        count = ROM[p]; p += 1
        if count == 0: break
        if count == 1:                      ; 0x158C  base set
            write ROM[0x5B7C] 0x400 bytes -> VRAM   ; 32 raw patterns
        idx  = 0 if count == 1 else count-1 ; 0x1596  descriptor index
        d    = 0x15D4 + 8*idx               ; 8-byte descriptor
        ; --- part 1: VRAM pattern chunks (l029Ah) ---
        src  = word(d+0); n = d[2]
        for i in range(n):
            write 0x20 bytes src        -> VRAM (raw)       ; pattern 0x38+2k
            write 0x20 bytes bitrev(src) -> VRAM            ; pattern 0x39+2k
            src += 0x20
        ; --- part 2: RAM sprite-script RLE (sub_15B9h) ---
        dest = word(d+3); len = d[5]; s = word(d+6)
        while True:                         ; one segment = 3 raw + len deltas
            write ROM[s:s+3] -> RAM[dest]   ; ldir, 3 bytes
            for j in range(len):
                RAM[dest] = ROM[s] + C054   ; running delta
            a = ROM[s]
            if a == 0:                      ; l15b6h: next segment
                len = ROM[s+1]; s += 2; continue
            C054 = (C054 + a) & 0xFF; break

The ``count`` stream is the list of **species** present in the round (count 1 ->
descriptor 0 -> species 1, ..., count 7 -> descriptor 6 -> species 7).  Each
descriptor's VRAM part loads that species' art; its RAM part loads that
species' 0xD2xx sprite script (species 1 -> 0xD200, 2 -> 0xD2D7, 3 -> 0xD2EA,
4 -> 0xD266, 5 -> 0xD328, 6 -> 0xD2CC, 7 -> 0xD315).  Species 1 additionally
loads a second script segment at 0xD21B (the transient/hit poses) from the same
descriptor.

Because C054 accumulates across descriptors, the *same* ROM script source
expands to different VRAM pattern numbers depending on the round's descriptor
order -- that is why species 1 walks on 0x63.. in round 16 but 0x73.. in round
35, and species 6 uses 0x38.. in round 2 but 0x98.. in round 24.

The VRAM pattern blocks are 4bpp *planar* (4 bytes per 8 pixels, one per
bitplane).  The "raw" form is the source bytes verbatim; the "bit-reversed" form
is what the ROM's 0x02AA expander writes (each source byte bit-reversed).  Both
are kept so a species' sprite script can select whichever it needs.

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
BASE_SET = 0x5B7C               # count==1 base pattern set (0x400 bytes = 32)
FIRST_PATTERN = 0x38            # chunk 0 lands here (VRAM 0x0700)
CHUNK = 0x20                    # one 8x8 pattern = 0x20 bytes
PATTERNS_PER_CHUNK = 2          # raw at 0x38+2k, bitrev at 0x39+2k
BASE_PATTERNS = 0x400 // CHUNK  # 32 base-set patterns
MAX_ROUND = 50                  # art table holds rounds 1..50 (loader wraps)
C054_INIT = 0x38                # 0x1572: initial 0x15B9 running delta
RAM_BASE = 0xC000
RAM_SIZE = 0x2000               # 0xC000..0xDFFF

# Sprite-script destination per species (descriptor index = species-1).
# Species 1 has a second segment (the transient/hit poses) at 0xD21B.
SPECIES_SCRIPT_DEST = {
    1: 0xD200, 2: 0xD2D7, 3: 0xD2EA, 4: 0xD266,
    5: 0xD328, 6: 0xD2CC, 7: 0xD315,
}
SPECIES1_TRANSIENT = 0xD21B     # ROM 0x2BB3: hit/transient script pointer
SPECIES4_LAUNCH_SCRIPT = 0xD2A9  # ROM 0x288D: state-0x15 launch/landing script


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


def round_species(rom, round_no):
    """Raw count stream for a round: the list of species present (0x1572 loop).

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
        if count > 7:                  # not a valid species/count index
            break
        seq.append(count)
        p += 1
        guard += 1
    return seq


def descriptor(rom, index):
    """(vram_src_word, chunk_count, ram_dest, rle_len, rle_src_word)."""
    d = rom[DESC_TABLE + 8 * index: DESC_TABLE + 8 * index + 8]
    return (d[0] | (d[1] << 8), d[2], d[3] | (d[4] << 8), d[5],
            d[6] | (d[7] << 8))


def _rle_expand(rom, src, dest_addr, length, c054, ram, segments):
    """sub_15B9h: expand one descriptor's RAM sprite script.

    Writes into ``ram`` (indexed by absolute address - RAM_BASE), appends each
    segment's ``(dest_addr, byte_count)`` to ``segments`` and returns the
    updated running delta ``C054``.  A segment is 3 raw bytes followed by
    ``length`` delta bytes (each ``ROM[src] + C054``); a 0 terminator starts a
    new segment with the next byte as its length, any other terminator ends the
    descriptor and adds to C054.
    """
    seg = 0
    while True:
        start = dest_addr
        for _ in range(3):             # ldir: 3 raw header bytes
            ram[dest_addr - RAM_BASE] = rom[src]
            src += 1
            dest_addr += 1
        for _ in range(length):        # B delta bytes: ROM byte + C054
            ram[dest_addr - RAM_BASE] = (rom[src] + c054) & 0xFF
            src += 1
            dest_addr += 1
        segments.append((start, dest_addr - start))
        a = rom[src]
        if a == 0:                     # l15b6h: next segment
            length = rom[src + 1]
            src += 2
            seg += 1
            if seg > 60:
                raise SystemExit('script RLE runaway at ROM 0x%04X' % src)
            continue
        return (a + c054) & 0xFF       # nonzero terminator: end descriptor


def load_round_ram(rom, round_no):
    """Replay the full 0x1572 loader; return (vram_patterns, ram, segments).

    ``vram_patterns`` maps a VRAM pattern number -> ('rom', offset, transform)
    or ('base', index, 'raw').  ``ram`` is the 0xC000..0xDFFF byte array.
    ``segments`` lists the RAM script segments (dest, byte count) in order.
    """
    c054 = C054_INIT
    vram = {}                          # pattern number -> source spec
    vram_off = 0x0700                  # byte address; pattern = off // 0x20
    ram = bytearray(RAM_SIZE)
    segments = []
    for count in round_species(rom, round_no):
        if count == 1:                 # base set: 32 raw patterns
            base_off = vram_off // CHUNK
            for i in range(BASE_PATTERNS):
                vram[base_off + i] = ('base', i, 'raw')
            vram_off += BASE_PATTERNS * CHUNK
            idx = 0
        else:
            idx = count - 1
        src, n, dest, rle_len, rle_src = descriptor(rom, idx)
        # part 1: VRAM pattern chunks
        for _ in range(n):
            pat = vram_off // CHUNK
            vram[pat] = ('rom', src, 'raw')
            vram[pat + 1] = ('rom', src, 'bitrev')
            src += CHUNK
            vram_off += PATTERNS_PER_CHUNK * CHUNK
        # part 2: RAM sprite-script RLE
        c054 = _rle_expand(rom, rle_src, dest, rle_len, c054, ram,
                           segments)
    return vram, ram, segments


def _script_from_ram(ram, dest, nbytes):
    return bytes(ram[dest - RAM_BASE:dest - RAM_BASE + nbytes])


def parse_script(blob):
    """Parse a RAM sprite script into {width, height, frames, poses}.

    Layout (enemy-locomotion.md load_command 0x0597 / copy_patterns 0x05EB):
    ``[width, height, frame_count, data...]``; ``pose P frame F`` starts at
    ``data + (P*frame_count + F) * (width*height)``.  ``poses[P][F]`` is the
    list of VRAM pattern numbers for that pose/frame.
    """
    if len(blob) < 3:
        return None
    width, height, frames = blob[0], blob[1], blob[2]
    tiles = width * height
    data = blob[3:]
    if frames == 0 or tiles == 0:
        return None
    stride = frames * tiles
    nposes = len(data) // stride if stride else 0
    poses = []
    for p in range(nposes):
        pf = []
        for f in range(frames):
            o = (p * frames + f) * tiles
            pf.append(list(data[o:o + tiles]))
        poses.append(pf)
    return {'width': width, 'height': height, 'frames': frames,
            'poses': poses}


def build(rom, only=None):
    rounds = {}
    for r in ([only] if only else range(1, MAX_ROUND + 1)):
        vram, ram, segs = load_round_ram(rom, r)
        entry = {}
        base_offset = None
        for pattern, spec in sorted(vram.items()):
            if spec[0] == 'base':
                offset = BASE_SET + spec[1] * CHUNK
                blob = rom[offset:offset + CHUNK]
                if base_offset is None:
                    base_offset = pattern
            else:
                offset, transform = spec[1], spec[2]
                blob = rom[offset:offset + CHUNK]
                if transform == 'bitrev':
                    blob = bytes(bit_reverse(b) for b in blob)
            entry['%02x' % pattern] = {
                'hex': blob.hex(),
                'pixels': decode_4bpp_planar(blob),
            }
        # Per-species RAM sprite scripts (only for species the round loads).
        # Map each exact RLE segment (dest, nbytes) the loader wrote.
        species = round_species(rom, r)
        seg_by_dest = {d: n for d, n in segs}
        scripts = {}
        for sp in species:
            dest = SPECIES_SCRIPT_DEST.get(sp)
            if dest is None or dest not in seg_by_dest:
                continue
            blob = _script_from_ram(ram, dest, seg_by_dest[dest])
            parsed = parse_script(blob)
            if parsed is None:
                continue
            scripts['%x' % dest] = {
                'species': sp,
                'hex': blob.hex(),
                **parsed,
            }
            if sp == 1 and SPECIES1_TRANSIENT in seg_by_dest:
                # species-1 second segment: the transient/hit pose script
                td = SPECIES1_TRANSIENT
                tblob = _script_from_ram(ram, td, seg_by_dest[td])
                tparsed = parse_script(tblob)
                if tparsed is not None:
                    scripts['%x' % td] = {
                        'species': 1,
                        'hex': tblob.hex(),
                        **tparsed,
                    }
            if sp == 4 and SPECIES4_LAUNCH_SCRIPT in seg_by_dest:
                # species-4 second segment: the state-0x15 launch/landing script
                td = SPECIES4_LAUNCH_SCRIPT
                tblob = _script_from_ram(ram, td, seg_by_dest[td])
                tparsed = parse_script(tblob)
                if tparsed is not None:
                    scripts['%x' % td] = {
                        'species': 4,
                        'hex': tblob.hex(),
                        **tparsed,
                    }
        rounds[str(r)] = {
            'descriptors': [c - 1 for c in species],   # legacy: descriptor idx
            'species': species,                        # raw count stream
            'base_set_offset': base_offset,
            'patterns': entry,
            'scripts': scripts,
        }
    return {
        '_meta': {
            'purpose': ('Per-round enemy sprite bank + RAM sprite scripts '
                        'decoded from ROM 0x1572 (incl. count-1 base set and '
                        'the 0x15B9 script expander).'),
            'rom': 'Teddy Boy (USA, Europe).sms',
            'rom_crc32': '2728FAA3',
            'loader': '0x1572',
            'art_pointer_table': '0x0F5F + 2*round',
            'descriptor_table': '0x15D4 + 8*(count-1)',
            'base_set': 'count == 1 -> ROM 0x5B7C 0x400 bytes (32 raw patterns)',
            'pattern_order': ('chunk k -> pattern 0x38+2k (raw) / 0x39+2k '
                              '(bit-reversed); VDP address set once at 0x0700'),
            'script_dest': {str(k): '0x%X' % v
                            for k, v in SPECIES_SCRIPT_DEST.items()},
                'script_dest_extra': {
                    '0xD21B': 'species-1 transient/hit poses (ROM 0x2BB3)',
                    '0xD2A9': 'species-4 state-0x15 launch/landing poses (ROM 0x288D)',
                },
            'validated_against': ('native Gearsystem VRAM+RAM dumps '
                                  '/tmp/sp/g_r<N>/f00700.bin, all 50 rounds'),
            'validated_rounds': 'all 1..50 (VRAM patterns + 0xD200..0xD340 RAM)',
            'note': ('The count stream is the list of species present; each '
                     'descriptor loads that species art + its 0xD2xx script. '
                     'C054 accumulates, so the same ROM script source yields '
                     'different VRAM numbers per round.'),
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
