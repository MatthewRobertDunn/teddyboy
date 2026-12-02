#!/usr/bin/env python3
"""Extract the per-round enemy sprite bank + RAM sprite scripts from the ROM.

The ROM reloads the enemy sprite patterns *and* the RAM sprite scripts every
round.  This tool decodes loader 0x1572 in full -- the VRAM pattern blocks, the
``count == 1`` base-set load, and the 0x15B9 run-length script expander -- and
writes a compact, de-duplicated asset the engine draws and animates from.
Every field is validated byte-exactly against native Gearsystem VRAM *and* RAM
dumps for all 50 rounds (``/tmp/sp/g_r<N>/f00700.bin``: VRAM 0x4000 | CRAM 32 |
regs 16 | RAM 0x2000).  See ``tools/test_enemy_banks.py``.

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
descriptor; species 4 loads 0xD2A9 (launch/landing).

Because C054 accumulates across descriptors, the *same* ROM script source
expands to different VRAM pattern numbers depending on the round's descriptor
order -- that is why species 1 walks on 0x63.. in round 16 but 0x73.. in round
35, and species 6 uses 0x38.. in round 2 but 0x98.. in round 24.  The pixels
do NOT change: every species' script resolves to one and the same artwork in
every round that loads it (tools/test_enemy_banks.py asserts this).  Only the
numeric VRAM placement differs, and that placement is what the ROM/native SAT
needs.

Output format (format ``enemy-sprite-atlas/2``)
----------------------------------------------
``assets/enemy_sprite_atlas.png``
    One deterministic 8-bit palette PNG.  Every pixel is an SMS colour *index*
    (0..15); palette index 0 is transparent at draw time, exactly like the
    hardware.  The PNG palette itself is only a fixed grey ramp for viewing -
    the runtime never reads it.  The 8x8 tiles are laid out in 16 columns,
    grouped by species (one row band per species, first-use order inside a
    band); ``_meta.atlas.bands`` records each band.

``assets/enemy_sprite_banks.json``
    ``tiles``: ``[column, row, species]`` per tile id (the atlas manifest).
    ``rounds[R]``: ``species`` (the descriptor/count order), ``base_set`` (the
    VRAM pattern the 32-pattern base set lands on, or null), ``patterns``
    (one entry per VRAM pattern from 0x38, ``tile_id | 0x100`` when the stored
    tile is the horizontal mirror / bit-reversed copy) and ``scripts`` (per
    RAM destination, the flat pose/frame pattern numbers; the per-script
    width/height/frame_count live once in ``_meta.scripts``).

Every 32-byte payload is stored exactly once.  There are 4,646 pattern slots
over the 50 rounds but only 245 distinct payloads (139 once horizontal
bit-reversed copies are canonicalised); the old per-round hex+pixels JSON
repeated them 19 times on average.

Usage::

    python3 tools/extract_enemy_banks.py                 # write both assets
    python3 tools/extract_enemy_banks.py --check         # verify both assets
    python3 tools/extract_enemy_banks.py --round 11      # print one round
"""
import argparse
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

from game import indexed_png  # noqa: E402

ROM_PATH = os.environ.get(
    'TEDDYBOY_ROM', '/workspace/uploads/Teddy Boy (USA, Europe).sms')
OUT = os.path.join(BASE, 'assets', 'enemy_sprite_banks.json')
ATLAS_PNG = os.path.join(BASE, 'assets', 'enemy_sprite_atlas.png')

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

FORMAT = 'enemy-sprite-atlas/2'
ATLAS_COLUMNS = 16              # 8x8 tiles per atlas row
FLIP_BIT = 0x100                # patterns[] entry: stored tile is mirrored
TILE_PX = 8

# Sprite-script destination per species (descriptor index = species-1).
# Species 1 has a second segment (the transient/hit poses) at 0xD21B.
SPECIES_SCRIPT_DEST = {
    1: 0xD200, 2: 0xD2D7, 3: 0xD2EA, 4: 0xD266,
    5: 0xD328, 6: 0xD2CC, 7: 0xD315,
}
SPECIES1_TRANSIENT = 0xD21B     # ROM 0x2BB3: hit/transient script pointer
SPECIES4_LAUNCH_SCRIPT = 0xD2A9  # ROM 0x288D: state-0x15 launch/landing script
SCRIPT_EXTRA = {
    SPECIES1_TRANSIENT: (1, 'species-1 transient/hit poses (ROM 0x2BB3)'),
    SPECIES4_LAUNCH_SCRIPT: (4, 'species-4 state-0x15 launch/landing poses '
                                '(ROM 0x288D)'),
}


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


def encode_4bpp_planar(rows):
    """8 rows of 8 palette indices -> 32-byte SMS sprite pattern (inverse).

    Accepts rows of ints (from the PNG) or hex characters, so the same helper
    round-trips :func:`decode_4bpp_planar`.
    """
    if len(rows) != 8 or any(len(r) != 8 for r in rows):
        raise ValueError('expected 8 rows of 8 pixels')
    out = bytearray()
    for row in rows:
        planes = [0, 0, 0, 0]
        for x, ch in enumerate(row):
            v = ch if isinstance(ch, int) else int(ch, 16)
            bit = 7 - x
            for p in range(4):
                if v & (1 << p):
                    planes[p] |= 1 << bit
        out.extend(planes)
    return bytes(out)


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
    """Replay the full 0x1572 loader.

    Returns ``(vram, ram, segments, owner)``.  ``vram`` maps a VRAM pattern
    number -> ('rom', offset, transform) or ('base', index, 'raw'); ``ram`` is
    the 0xC000..0xDFFF byte array; ``segments`` lists the RAM script segments
    (dest, byte count) in order; ``owner`` maps every loaded pattern number to
    the species whose descriptor (or base set) loaded it.
    """
    c054 = C054_INIT
    vram = {}                          # pattern number -> source spec
    owner = {}                         # pattern number -> species
    vram_off = 0x0700                  # byte address; pattern = off // 0x20
    ram = bytearray(RAM_SIZE)
    segments = []
    for count in round_species(rom, round_no):
        species = count                 # count IS the species (descriptor-1)
        if count == 1:                 # base set: 32 raw patterns
            base_off = vram_off // CHUNK
            for i in range(BASE_PATTERNS):
                vram[base_off + i] = ('base', i, 'raw')
                owner[base_off + i] = species
            vram_off += BASE_PATTERNS * CHUNK
            idx = 0
        else:
            idx = count - 1
        src, n, dest, rle_len, rle_src = descriptor(rom, idx)
        # part 1: VRAM pattern chunks
        for _ in range(n):
            pat = vram_off // CHUNK
            vram[pat] = ('rom', src, 'raw')
            owner[pat] = species
            vram[pat + 1] = ('rom', src, 'bitrev')
            owner[pat + 1] = species
            src += CHUNK
            vram_off += PATTERNS_PER_CHUNK * CHUNK
        # part 2: RAM sprite-script RLE
        c054 = _rle_expand(rom, rle_src, dest, rle_len, c054, ram,
                           segments)
    return vram, ram, segments, owner


def payload_for(rom, spec):
    """32-byte VRAM payload for a vram[] source spec (raw or bit-reversed)."""
    if spec[0] == 'base':
        off = BASE_SET + spec[1] * CHUNK
        return rom[off:off + CHUNK]
    off, transform = spec[1], spec[2]
    blob = rom[off:off + CHUNK]
    if transform == 'bitrev':
        blob = bytes(bit_reverse(b) for b in blob)
    return blob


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


def flatten_poses(parsed):
    """poses[P][F] -> one flat pattern-number list (pose-major, frame-major)."""
    return [p for pose in parsed['poses'] for frame in pose for p in frame]


def unflatten_poses(flat, width, height, frames):
    """Inverse of :func:`flatten_poses` (shape comes from ``_meta.scripts``)."""
    tiles = width * height
    stride = frames * tiles
    nposes = len(flat) // stride if stride else 0
    return [[list(flat[(p * frames + f) * tiles:(p * frames + f + 1) * tiles])
             for f in range(frames)] for p in range(nposes)]


def canonical_tile(blob):
    """(canonical 32-byte payload, flip) with the horizontal mirror removed.

    A bit-reversed 4bpp pattern is the exact horizontal mirror of the source
    (pixel x <-> 7-x on every row), so storing the lexicographically smaller of
    ``blob`` / ``bitrev(blob)`` and flagging the reference keeps every payload
    once: 139 distinct tiles instead of 245.
    """
    rev = bytes(bit_reverse(b) for b in blob)
    return (blob, 0) if blob <= rev else (rev, FLIP_BIT)


def _record_shape(shapes, dest, species, parsed, blob):
    """Remember (and cross-check) one script's constant shape."""
    shape = {'species': species, 'width': parsed['width'],
             'height': parsed['height'], 'frames': parsed['frames']}
    # A script is exactly header + nposes*stride bytes; a mismatch would mean
    # the flat pose list cannot reproduce the RAM bytes byte-for-byte.
    stride = shape['frames'] * shape['width'] * shape['height']
    if len(blob) != 3 + len(parsed['poses']) * stride:
        raise SystemExit('script 0x%X: %d bytes do not match its shape'
                         % (dest, len(blob)))
    old = shapes.get('%x' % dest)
    if old is not None and old != shape:
        raise SystemExit('script 0x%X shape changed: %r != %r'
                         % (dest, old, shape))
    shapes['%x' % dest] = shape


def build(rom):
    """Return ``(manifest, atlas_rows)`` for the current ROM.

    ``atlas_rows`` is the PNG pixel grid (height rows of width palette
    indices); ``manifest`` is the JSON document written next to the PNG.
    """
    rounds = {}
    tile_ids = {}                      # canonical payload -> tile id
    tile_info = []                     # tile id -> {hex, species, first, col, row}
    shapes = {}                        # RAM dest -> shape/species (constant)

    for r in range(1, MAX_ROUND + 1):
        vram, ram, segs, owner = load_round_ram(rom, r)
        species = round_species(rom, r)
        seg_by_dest = {d: n for d, n in segs}

        # --- VRAM bank: one tile reference per pattern from 0x38 -----------
        pats = sorted(vram)
        want = list(range(FIRST_PATTERN, FIRST_PATTERN + len(pats)))
        if pats != want:
            raise SystemExit('round %d: VRAM patterns are not contiguous from '
                             '0x%02X' % (r, FIRST_PATTERN))
        refs = []
        base_set = None
        for pat in pats:
            spec = vram[pat]
            if spec[0] == 'base' and base_set is None:
                base_set = pat
            blob = payload_for(rom, spec)
            canon, flip = canonical_tile(blob)
            tid = tile_ids.get(canon)
            if tid is None:
                tid = len(tile_info)
                tile_ids[canon] = tid
                tile_info.append({'hex': canon.hex(),
                                  'species': owner[pat],
                                  'first': [r, pat]})
            elif tile_info[tid]['species'] != owner[pat]:
                raise SystemExit(
                    'round %d pattern 0x%02X: shared tile belongs to species '
                    '%d and %d' % (r, pat, tile_info[tid]['species'],
                                   owner[pat]))
            refs.append(tid | flip)

        # --- RAM scripts ---------------------------------------------------
        scripts = {}
        for sp in species:
            dest = SPECIES_SCRIPT_DEST.get(sp)
            if dest is None or dest not in seg_by_dest:
                continue
            blob = _script_from_ram(ram, dest, seg_by_dest[dest])
            parsed = parse_script(blob)
            if parsed is None:
                continue
            scripts['%x' % dest] = flatten_poses(parsed)
            _record_shape(shapes, dest, sp, parsed, blob)
            if sp == 1 and SPECIES1_TRANSIENT in seg_by_dest:
                td = SPECIES1_TRANSIENT
                tblob = _script_from_ram(ram, td, seg_by_dest[td])
                tparsed = parse_script(tblob)
                if tparsed is not None:
                    scripts['%x' % td] = flatten_poses(tparsed)
                    _record_shape(shapes, td, 1, tparsed, tblob)
            if sp == 4 and SPECIES4_LAUNCH_SCRIPT in seg_by_dest:
                td = SPECIES4_LAUNCH_SCRIPT
                tblob = _script_from_ram(ram, td, seg_by_dest[td])
                tparsed = parse_script(tblob)
                if tparsed is not None:
                    scripts['%x' % td] = flatten_poses(tparsed)
                    _record_shape(shapes, td, 4, tparsed, tblob)

        rounds[str(r)] = {
            'species': species,
            'base_set': base_set,
            'patterns': refs,
            'scripts': scripts,
        }

    # --- atlas layout: one row band per species, first-use order -----------
    order = sorted(range(len(tile_info)),
                   key=lambda i: (tile_info[i]['species'], i))
    col = row = 0
    band = None
    bands = {}
    for tid in order:
        sp = tile_info[tid]['species']
        if sp != band:
            if col:
                row += 1
                col = 0
            band = sp
            bands[str(sp)] = [row, row]
        tile_info[tid]['col'] = col
        tile_info[tid]['row'] = row
        bands[str(sp)][1] = row
        col += 1
        if col == ATLAS_COLUMNS:
            col = 0
            row += 1
    height = row + (1 if col else 0)
    width = ATLAS_COLUMNS * TILE_PX
    atlas = [bytearray(width) for _ in range(height * TILE_PX)]
    for info in tile_info:
        rows = decode_4bpp_planar(bytes.fromhex(info['hex']))
        for y, line in enumerate(rows):
            for x, ch in enumerate(line):
                atlas[info['row'] * TILE_PX + y][info['col'] * TILE_PX + x] = \
                    int(ch, 16)
    atlas = [bytes(r) for r in atlas]

    manifest = {
        '_meta': {
            'format': FORMAT,
            'purpose': ('Per-round enemy VRAM bank + RAM sprite scripts '
                        'decoded from ROM 0x1572 (incl. count-1 base set and '
                        'the 0x15B9 script expander), with every unique 8x8 '
                        'payload stored once in an indexed PNG atlas.'),
            'rom': 'Teddy Boy (USA, Europe).sms',
            'rom_crc32': '2728FAA3',
            'loader': '0x1572',
            'art_pointer_table': '0x0F5F + 2*round',
            'descriptor_table': '0x15D4 + 8*(count-1)',
            'base_set': 'count == 1 -> ROM 0x5B7C 0x400 bytes (32 raw patterns)',
            'pattern_order': ('chunk k -> pattern 0x38+2k (raw) / 0x39+2k '
                              '(bit-reversed); VDP address set once at 0x0700'),
            'pattern_base': FIRST_PATTERN,
            'pattern_ref': ('tile id in "tiles"; | 0x%X when the reference is '
                            'the horizontal mirror (bit-reversed 4bpp) of the '
                            'stored tile' % FLIP_BIT),
            'atlas': {
                'file': os.path.basename(ATLAS_PNG),
                'tile_px': TILE_PX,
                'columns': ATLAS_COLUMNS,
                'rows': height,
                'tile_count': len(tile_info),
                'pixel': ('PNG palette index == SMS colour index 0..15; '
                          'index 0 is transparent at draw time'),
                'layout': ('8x8 tiles, 16 per row, grouped by species (one row '
                           'band per species, first-use order inside a band)'),
                'bands': {k: bands[k] for k in sorted(bands, key=int)},
            },
            'scripts': {k: shapes[k] for k in sorted(shapes)},
            'script_dest_extra': {
                '0x%X' % d: label for d, (_, label) in SCRIPT_EXTRA.items()},
            'validated_against': ('native Gearsystem VRAM+RAM dumps '
                                  '/tmp/sp/g_r<N>/f00700.bin, all 50 rounds'),
            'validated_rounds': 'all 1..50 (VRAM patterns + 0xD200..0xD343 RAM)',
            'note': ('The count stream is the list of species present (the '
                     'descriptor order); each descriptor loads that species '
                     'art + its 0xD2xx script.  C054 accumulates, so the same '
                     'ROM script source yields different VRAM numbers per '
                     'round, but the PIXELS are identical: every species has '
                     'exactly one animation-script artwork across all rounds.'),
        },
        'tiles': [[info['col'], info['row'], info['species']]
                  for info in tile_info],
        'rounds': rounds,
    }
    return manifest, atlas


def dumps(manifest):
    """Deterministic JSON text (compact, sorted keys, trailing newline)."""
    return json.dumps(manifest, sort_keys=True, separators=(',', ':')) + '\n'


def write_assets(manifest, atlas, out=OUT, png=ATLAS_PNG):
    indexed_png.write(png, len(atlas[0]), len(atlas), atlas)
    with open(out, 'w') as f:
        f.write(dumps(manifest))


# --------------------------------------------------------------- --check
def _tile_rows(atlas, manifest, tile_id, flip):
    """8 rows of 8 palette indices for a tile reference (applies the flip)."""
    col, row, _species = manifest['tiles'][tile_id]
    rows = []
    for y in range(TILE_PX):
        line = atlas[row * TILE_PX + y][col * TILE_PX:col * TILE_PX + TILE_PX]
        if flip:
            line = line[::-1]
        rows.append(line)
    return rows


def _manifest_refs(manifest, round_no, pattern):
    """(tile id, flip) for a VRAM pattern of a round, or None."""
    r = ((int(round_no) - 1) % MAX_ROUND) + 1
    entry = manifest['rounds'][str(r)]
    i = pattern - manifest['_meta']['pattern_base']
    if i < 0 or i >= len(entry['patterns']):
        return None
    ref = entry['patterns'][i]
    return ref & 0xFF, bool(ref & FLIP_BIT)


def verify_against_rom(rom, manifest, atlas):
    """Check the atlas pixels + manifest against a fresh authoritative decode.

    For every round and every VRAM pattern the loader writes: decode the
    referenced PNG tile back to 32-byte SMS 4bpp and compare with the ROM
    payload.  Also rebuild every RAM script from the manifest and compare it
    with the bytes the 0x15B9 expander wrote into RAM.
    """
    meta = manifest['_meta']
    if meta.get('format') != FORMAT:
        raise SystemExit('manifest format %r != %r'
                         % (meta.get('format'), FORMAT))
    errors = []
    checked_pat = checked_script = 0
    for r in range(1, MAX_ROUND + 1):
        vram, ram, segs, owner = load_round_ram(rom, r)
        entry = manifest['rounds'][str(r)]
        if entry['species'] != round_species(rom, r):
            errors.append('round %d: descriptor/species order differs' % r)
        if len(entry['patterns']) != len(vram):
            errors.append('round %d: %d pattern refs for %d patterns'
                          % (r, len(entry['patterns']), len(vram)))
        for pat in sorted(vram):
            ref = _manifest_refs(manifest, r, pat)
            if ref is None:
                errors.append('round %d: pattern 0x%02X missing' % (r, pat))
                continue
            tid, flip = ref
            want = payload_for(rom, vram[pat])
            got = encode_4bpp_planar(_tile_rows(atlas, manifest, tid, flip))
            checked_pat += 1
            if got != want:
                errors.append('round %d pattern 0x%02X: PNG tile %d%s != ROM'
                              % (r, pat, tid, ' (flipped)' if flip else ''))
        # scripts: manifest flat list -> exact RAM bytes
        seg_by_dest = {d: n for d, n in segs}
        for key, flat in entry['scripts'].items():
            dest = int(key, 16)
            shape = meta['scripts'][key]
            blob = (bytes([shape['width'], shape['height'],
                           shape['frames']]) +
                    bytes(flat))
            want = _script_from_ram(ram, dest, seg_by_dest.get(dest, 0))
            checked_script += 1
            if blob != want:
                errors.append('round %d script 0x%X: manifest != RAM'
                              % (r, dest))
        for dest, _n in seg_by_dest.items():
            if '%x' % dest not in entry['scripts']:
                errors.append('round %d: RAM script 0x%X not in manifest'
                              % (r, dest))
    if errors:
        raise SystemExit('manifest/atlas disagree with the ROM:\n  ' +
                         '\n  '.join(errors[:20]))
    return checked_pat, checked_script


def check(rom, out=OUT, png=ATLAS_PNG):
    """Verify the committed PNG pixels and JSON metadata reproducibly."""
    manifest, atlas = build(rom)
    problems = []

    # 1. metadata: byte-for-byte (the writer is deterministic)
    want_json = dumps(manifest)
    try:
        with open(out) as f:
            have_json = f.read()
    except OSError as e:
        raise SystemExit('cannot read %s (%s)' % (out, e))
    if have_json != want_json:
        problems.append('%s differs from a fresh decode (metadata)' % out)

    # 2. PNG pixels: decode every tile back to indices and compare
    try:
        w, h, rows, _pal = indexed_png.read(png)
    except (OSError, ValueError) as e:
        raise SystemExit('cannot read %s (%s)' % (png, e))
    if (w, h) != (len(atlas[0]), len(atlas)):
        problems.append('%s is %dx%d, expected %dx%d'
                        % (png, w, h, len(atlas[0]), len(atlas)))
    elif rows != atlas:
        bad = sum(1 for a, b in zip(rows, atlas) if a != b)
        problems.append('%s pixel data differs (%d/%d rows)'
                        % (png, bad, len(atlas)))

    # 3. PNG bytes: the encoder is deterministic (zlib level 9, filter 0)
    want_png = indexed_png.encode(len(atlas[0]), len(atlas), atlas)
    with open(png, 'rb') as f:
        have_png = f.read()
    if have_png != want_png:
        if rows == atlas:
            print('NOTE %s re-encodes to different bytes (zlib version) but '
                  'the pixels are identical' % png)
        else:
            problems.append('%s bytes differ from a fresh encode' % png)

    # 4. authoritative ROM cross-check of the PNG pixels + manifest
    try:
        checked_pat, checked_script = verify_against_rom(rom, manifest, atlas)
    except SystemExit as e:
        problems.append(str(e))

    if problems:
        raise SystemExit('ASSET CHECK FAILED:\n  ' + '\n  '.join(problems))
    print('OK  %s matches a fresh ROM decode (%d rounds, %d tiles)'
          % (out, len(manifest['rounds']), len(manifest['tiles'])))
    print('OK  %s: %d PNG tile references decode to the ROM payload, '
          '%d scripts match RAM' % (png, checked_pat, checked_script))
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--rom', default=ROM_PATH)
    ap.add_argument('--out', default=OUT, help='JSON manifest path')
    ap.add_argument('--atlas', default=ATLAS_PNG, help='indexed PNG path')
    ap.add_argument('--check', action='store_true',
                    help='verify the existing PNG + JSON against a fresh '
                         'ROM decode')
    ap.add_argument('--round', type=int, default=None,
                    help='print one round instead of writing the assets')
    args = ap.parse_args(argv)

    rom = load_rom(args.rom)

    if args.check:
        return check(rom, args.out, args.atlas)

    manifest, atlas = build(rom)

    if args.round is not None:
        r = str(((args.round - 1) % MAX_ROUND) + 1)
        if r not in manifest['rounds']:
            raise SystemExit('round %d out of range' % args.round)
        print(json.dumps(manifest['rounds'][r], indent=1, sort_keys=True))
        return 0

    write_assets(manifest, atlas, args.out, args.atlas)
    print('wrote %s (%d rounds, %d tiles, %d bytes)'
          % (args.out, len(manifest['rounds']), len(manifest['tiles']),
             os.path.getsize(args.out)))
    print('wrote %s (%dx%d px, %d bytes)'
          % (args.atlas, len(atlas[0]), len(atlas),
             os.path.getsize(args.atlas)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
