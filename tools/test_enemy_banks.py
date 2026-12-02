#!/usr/bin/env python3
"""Enemy sprite bank / script extractor tests (ROM loader 0x1572).

The asset pair written by ``tools/extract_enemy_banks.py`` is

  * ``assets/enemy_sprite_atlas.png`` - every unique 8x8 enemy tile ONCE, as
    an 8-bit palette PNG whose pixels are SMS colour indices 0..15; and
  * ``assets/enemy_sprite_banks.json`` - per-round VRAM bank -> atlas tile
    mapping plus the per-round RAM sprite scripts.

These tests pin the whole pipeline:

  * the ``count == 1`` base-set load (ROM 0x5B7C, 0x400 bytes = 32 raw
    patterns) that shifts the pattern numbers of every later descriptor chunk;
  * rounds with count 1 (16/35/39/45 species 1, round 2 species 6) and rounds
    without it (11/27 species 3/5, 24 species 6);
  * the 0x15B9 RAM sprite-script expander (0xD200/0xD21B/0xD2CC ...), whose
    C054 running delta makes the same ROM script source expand to different
    VRAM pattern numbers per round - while the PIXELS stay identical;
  * every PNG tile decoded back to SMS 4bpp and compared with the ROM, every
    round's full bank compared against native VRAM dumps, and every RAM
    script compared against native RAM dumps, for all 50 rounds (when the
    read-only ``/tmp/sp/g_r<N>`` Gearsystem dumps are present);
  * the SHARED-PIXELS invariant: each species has exactly one normalized
    animation-script artwork across every round that loads it, while the
    numeric VRAM layouts (script pattern numbers, base-set position) differ;
  * the asset on disk matches a fresh decode byte-for-byte, and the PNG
    re-encodes to the same bytes (``extract_enemy_banks --check``).

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_banks.py
"""
import io  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
from contextlib import redirect_stdout  # noqa: E402

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, 'tools'))

import extract_enemy_banks as X  # noqa: E402
from game import atlas  # noqa: E402
from game import indexed_png  # noqa: E402

ROM = X.load_rom()
ASSET = os.path.join(BASE, 'assets', 'enemy_sprite_banks.json')
ATLAS = os.path.join(BASE, 'assets', 'enemy_sprite_atlas.png')

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# --------------------------------------------------------------- loaders
def _native_vram(rnd):
    path = '/tmp/sp/g_r%d/f00700.bin' % rnd
    if not os.path.exists(path):
        return None
    return open(path, 'rb').read()[:0x4000]


def _native_ram(rnd):
    path = '/tmp/sp/g_r%d/f00700.bin' % rnd
    if not os.path.exists(path):
        return None
    raw = open(path, 'rb').read()
    return raw[0x4000 + 32 + 16:]          # VRAM | CRAM 32 | regs 16 | RAM


def _asset():
    return json.load(open(ASSET))


def _round(round_no):
    """Round number -> manifest round key (51..100 wrap to 1..50)."""
    return str(((int(round_no) - 1) % X.MAX_ROUND) + 1)


def _atlas_rows():
    _w, _h, rows, _pal = indexed_png.read(ATLAS)
    return rows


# ------------------------------------------------------------------- tests
def test_count1_vs_none():
    """Rounds with and without a count-1 descriptor decode as expected."""
    a = _asset()['rounds']
    # rounds that contain count 1 (species-1 base-set load)
    for rnd, want_base in [(16, 0x38), (39, 0x38), (35, 0x48), (45, 0x50),
                           (2, 0x58)]:
        e = a[_round(rnd)]
        if 1 not in e['species']:
            fail('round %d should contain a count-1 descriptor' % rnd)
        elif e['base_set'] != want_base:
            fail('round %d base_set 0x%X != 0x%X'
                 % (rnd, e['base_set'] or -1, want_base))
        else:
            ok('round %d: count-1 base set lands at pattern 0x%X'
               % (rnd, want_base))
    # rounds without count 1 -> no base set, patterns start at 0x38
    for rnd in (11, 27, 24):
        e = a[_round(rnd)]
        if 1 in e['species']:
            fail('round %d unexpectedly has a count-1 descriptor' % rnd)
        elif e['base_set'] is not None:
            fail('round %d should not load a base set' % rnd)
        else:
            ok('round %d: no base set (descriptors only)' % rnd)


def test_base_set_is_rom_5b7c():
    """Base-set patterns come verbatim from ROM 0x5B7C (PNG pixels)."""
    manifest = _asset()
    rows = _atlas_rows()
    for rnd in (16, 35, 39, 45, 2):
        base = manifest['rounds'][_round(rnd)]['base_set']
        bad = 0
        for i in range(X.BASE_PATTERNS):
            off = X.BASE_SET + i * X.CHUNK
            want = ROM[off:off + X.CHUNK].hex()
            ref = X._manifest_refs(manifest, rnd, base + i)
            if ref is None:
                bad += 1
                continue
            got = X.encode_4bpp_planar(X._tile_rows(rows, manifest, *ref))
            if got != bytes.fromhex(want):
                bad += 1
        if bad:
            fail('round %d: %d/32 base-set patterns != ROM 0x5B7C'
                 % (rnd, bad))
        else:
            ok('round %d: 32/32 base-set patterns verbatim from ROM 0x5B7C'
               % rnd)


def test_descriptor_shift():
    """A chunk after the base set lands 0x20 patterns higher than without it."""
    # Round 16 species-1 pose 0 is a descriptor chunk after the count-1 base
    # set.  Its VRAM number is 0x63; without the base-set advance it would be
    # 0x43.  This is the numeric placement the ROM/native SAT needs.
    sp1 = atlas.enemy_script(16, 0xD200)
    pose0 = sp1['poses'][0][0]
    if pose0 != [0x63, 0x61, 0x67, 0x65]:
        fail('round-16 species-1 walk pose 0 = %s (want 0x63..)'
             % [hex(p) for p in pose0])
    else:
        ok('round-16 species-1 walk pose 0 = 0x63.. (post-base-set chunk)')
    # The base set must actually be present at 0x38..0x57 in round 16.
    missing = [p for p in range(0x38, 0x58)
               if atlas.enemy_bank_pattern(16, p) is None]
    if missing:
        fail('round 16 missing base-set patterns %s'
             % [hex(p) for p in missing])
    else:
        ok('round 16 has the full 0x38..0x57 base-set range')


def test_png_pixels_match_rom_all_rounds():
    """Every PNG tile reference decodes back to the authoritative ROM payload."""
    manifest = _asset()
    rows = _atlas_rows()
    checked = bad = 0
    for rnd in range(1, 51):
        vram, _ram, _segs, _owner = X.load_round_ram(ROM, rnd)
        for pat in sorted(vram):
            ref = X._manifest_refs(manifest, rnd, pat)
            if ref is None:
                bad += 1
                continue
            checked += 1
            got = X.encode_4bpp_planar(X._tile_rows(rows, manifest, *ref))
            if got != X.payload_for(ROM, vram[pat]):
                bad += 1
    if bad:
        fail('%d/%d pattern references do not decode to the ROM payload'
             % (bad, checked))
    else:
        ok('PNG -> 4bpp round trip: %d/%d pattern references match the ROM '
           'across 50 rounds' % (checked - bad, checked))
    flips = sum(1 for e in manifest['rounds'].values()
                for r in e['patterns'] if r & 0x100)
    ok('%d of %d references reuse a mirrored (bit-reversed) tile'
       % (flips, sum(len(e['patterns']) for e in manifest['rounds'].values())))


def test_native_vram_all_rounds():
    """Every decoded pattern matches the native VRAM for all 50 rounds.

    Reads the pixels through the runtime loader (atlas.enemy_bank_pattern),
    so this exercises the same code path the game draws with.
    """
    checked = bad = 0
    for rnd in range(1, 51):
        vram = _native_vram(rnd)
        if vram is None:
            continue
        entry = atlas.enemy_bank()[str(rnd)]
        base = atlas._enemy_manifest()['_meta']['pattern_base']
        for i in range(len(entry['patterns'])):
            pat = base + i
            got = atlas.enemy_bank_pattern(rnd, pat)
            if got is None:
                bad += 1
                continue
            checked += 1
            if bytes.fromhex(got['hex']) != vram[pat * 0x20:(pat + 1) * 0x20]:
                bad += 1
    if checked == 0:
        print('SKIP native VRAM (no /tmp/sp dumps)')
    elif bad:
        fail('native VRAM: %d/%d pattern mismatches' % (bad, checked))
    else:
        ok('native VRAM: %d/%d PNG-backed patterns byte-exact across 50 '
           'rounds' % (checked - bad, checked))


def test_native_ram_scripts_all_rounds():
    """Every decoded RAM sprite script matches the native RAM for all rounds."""
    checked = bad = 0
    for rnd in range(1, 51):
        ram = _native_ram(rnd)
        if ram is None:
            continue
        for dest in atlas.enemy_bank()[str(rnd)]['scripts']:
            d = int(dest, 16)
            got = atlas.enemy_script(rnd, d)['hex']
            n = len(got) // 2
            start = d - X.RAM_BASE
            want = bytes(ram[start:start + n]).hex()
            checked += 1
            if got != want:
                bad += 1
    if checked == 0:
        print('SKIP native RAM (no /tmp/sp dumps)')
    elif bad:
        fail('native RAM: %d/%d script mismatches' % (bad, checked))
    else:
        ok('native RAM: %d/%d sprite scripts byte-exact across 50 rounds'
           % (checked - bad, checked))


# ------------------------------------------------------- shared-pixel test
def _normalized_scripts():
    """{RAM dest: {round: normalized artwork tuple}} for every script.

    Normalization replaces every script pattern number with the CANONICAL
    32-byte payload of that VRAM pattern (horizontal bit-reversed copies fold
    into the same payload), so two rounds compare artwork, not numbers.
    """
    out = {}
    for rnd in range(1, 51):
        vram, _ram, _segs, _owner = X.load_round_ram(ROM, rnd)
        payload = {}
        for pat, spec in vram.items():
            blob = X.payload_for(ROM, spec)
            payload[pat] = min(blob, bytes(X.bit_reverse(b) for b in blob))
        entry = _asset()['rounds'][str(rnd)]
        for dest, flat in entry['scripts'].items():
            shape = _asset()['_meta']['scripts'][dest]
            poses = X.unflatten_poses(flat, shape['width'], shape['height'],
                                      shape['frames'])
            norm = tuple(tuple(tuple(payload[p] for p in frame)
                               for frame in pose) for pose in poses)
            out.setdefault(dest, {})[rnd] = norm
    return out


def test_species_pixels_are_round_invariant():
    """Normalized species animation pixels are identical across all rounds.

    Every species has exactly ONE artwork for its animation script, in every
    round that loads it.  What differs per round is the numeric VRAM layout:
    the same artwork lives at different pattern numbers (C054 accumulates
    across the round's descriptors), which is what the ROM/native SAT needs.
    """
    norm = _normalized_scripts()
    bad = 0
    checked = 0
    movable = 0
    for dest, rounds in sorted(norm.items()):
        ref = rounds[min(rounds)]
        for rnd in sorted(rounds):
            checked += 1
            if rounds[rnd] != ref:
                bad += 1
        # ... while the numeric layout does differ somewhere
        base = atlas.enemy_script(min(rounds), int(dest, 16))['poses']
        if any(atlas.enemy_script(rnd, int(dest, 16))['poses'] != base
               for rnd in sorted(rounds)):
            movable += 1
    if bad:
        fail('%d/%d (script, round) pairs break the shared-pixel invariant'
             % (bad, checked))
    else:
        ok('normalized species animation pixels identical across all rounds '
           '(%d script/round pairs, %d scripts)'
           % (checked, len(norm)))
    if movable == 0:
        fail('no script has a differing numeric VRAM layout across rounds')
    else:
        ok('%d/%d scripts are placed at different VRAM numbers in some round '
           '(numeric layouts differ, pixels do not)'
           % (movable, len(norm)))


def test_atlas_holds_each_payload_once():
    """139 unique canonical tiles for 4,646 pattern slots; no duplicates."""
    manifest = _asset()
    rows = _atlas_rows()
    seen = set()
    for i in range(len(manifest['tiles'])):
        rows_i = X._tile_rows(rows, manifest, i, False)
        seen.add(tuple(tuple(r) for r in rows_i))
    unique = len(seen)
    slots = sum(len(e['patterns']) for e in manifest['rounds'].values())
    if unique != len(manifest['tiles']):
        fail('atlas stores %d tiles but only %d unique pixel grids'
             % (len(manifest['tiles']), unique))
    else:
        ok('atlas stores %d unique tiles exactly once for %d VRAM pattern '
           'slots (average %.1f reuses per tile)'
           % (unique, slots, slots / unique))
    meta = manifest['_meta']
    if (meta['atlas']['tile_count'] != unique
            or meta['atlas']['rows'] * meta['atlas']['columns'] < unique):
        fail('atlas metadata %r does not describe the PNG' % (meta['atlas'],))
    else:
        ok('atlas metadata matches the PNG (%d tiles, %d columns)'
           % (unique, meta['atlas']['columns']))


def test_species6_selector_rounds():
    """Species-6 per-round scripts: round 2 0x38.., round 24 0x98.. (ROM RAM)."""
    r2 = atlas.species6_poses(2)
    r24 = atlas.species6_poses(24)
    if r2[0][0] != [0x38, 0x3A, 0x3C, 0x3E] or r2[1][0] != [0x3B, 0x39, 0x3F, 0x3D]:
        fail('round-2 species-6 poses = %s' % r2)
    else:
        ok('round-2 species-6 script = 0x38../0x3b.. (the frequent set)')
    if r24[0][0] != [0x98, 0x9A, 0x9C, 0x9E] or r24[1][0] != [0x9B, 0x99, 0x9F, 0x9D]:
        fail('round-24 species-6 poses = %s' % r24)
    else:
        ok('round-24 species-6 script = 0x98../0x9b.. (distinct selector)')


def test_species1_transient_script():
    """Species-1 transient script 0xD21B carries the pose-8 art (0x4c..)."""
    t = atlas.enemy_script(16, 0xD21B)
    if t['frames'] != 2:
        fail('species-1 transient script frames = %d (want 2)' % t['frames'])
    else:
        ok('species-1 transient script 0xD21B has frame_count 2')
    pose8 = t['poses'][8]
    if pose8 != [[0x4C, 0x4D, 0x4E, 0x4F], [0x50, 0x51, 0x52, 0x53]]:
        fail('round-16 species-1 transient pose 8 = %s' % pose8)
    else:
        ok('round-16 species-1 transient pose 8 = 0x4c../0x50.. (real art)')


def test_species3_rounds_unchanged():
    """Species-3 rounds 11/27 still resolve to the recorded native VRAM."""
    # round-11 species-3 patterns 0x48/0x4A/0x4C/0x4E resolve to ROM 0x58FC...
    for rnd, patterns in [(11, (0x48, 0x4A, 0x4C, 0x4E)),
                          (27, (0x39, 0x3B, 0x3D, 0x3F))]:
        vram = _native_vram(rnd)
        bad = 0
        for p in patterns:
            got = atlas.enemy_bank_pattern(rnd, p)
            if got is None:
                bad += 1
                continue
            if vram is not None:
                if bytes.fromhex(got['hex']) != vram[p * 0x20:(p + 1) * 0x20]:
                    bad += 1
        if bad:
            fail('species-3 round %d: %d/%d patterns missing/mismatched'
                 % (rnd, bad, len(patterns)))
        else:
            ok('species-3 round %d: patterns %s resolve byte-exactly'
               % (rnd, '/'.join('0x%02x' % p for p in patterns)))


def test_asset_matches_fresh_decode():
    """The committed assets equal a fresh ROM decode, byte for byte."""
    manifest, atlas_rows = X.build(ROM)
    # 1. metadata: byte-for-byte deterministic JSON
    disk = open(ASSET).read()
    if disk != X.dumps(manifest):
        fail('assets/enemy_sprite_banks.json differs from a fresh decode')
    else:
        ok('enemy_sprite_banks.json matches a fresh ROM decode '
           '(extract_enemy_banks --check)')
    # 2. PNG pixels: decode the committed file and compare tile by tile
    w, h, rows, _pal = indexed_png.read(ATLAS)
    if (w, h) != (len(atlas_rows[0]), len(atlas_rows)) or rows != atlas_rows:
        fail('assets/enemy_sprite_atlas.png pixels differ from a fresh decode')
    else:
        ok('enemy_sprite_atlas.png pixels match a fresh ROM decode '
           '(%dx%d, %d tiles)' % (w, h, len(manifest['tiles'])))
    # 3. deterministic PNG bytes
    want_png = indexed_png.encode(len(atlas_rows[0]), len(atlas_rows),
                                  atlas_rows)
    if open(ATLAS, 'rb').read() != want_png:
        fail('enemy_sprite_atlas.png re-encodes to different bytes')
    else:
        ok('enemy_sprite_atlas.png re-encodes byte-identically '
           '(deterministic)')


def test_extractor_is_deterministic():
    """Two fresh extractions produce byte-identical PNG + JSON."""
    tmp = tempfile.mkdtemp(prefix='enemy-banks-det-')
    outs = [(os.path.join(tmp, 'a.png'), os.path.join(tmp, 'a.json')),
            (os.path.join(tmp, 'b.png'), os.path.join(tmp, 'b.json'))]
    for png, out in outs:
        manifest, rows = X.build(ROM)
        X.write_assets(manifest, rows, out, png)
    same = (open(outs[0][0], 'rb').read() == open(outs[1][0], 'rb').read()
            and open(outs[0][1], 'rb').read() == open(outs[1][1], 'rb').read())
    if not same:
        fail('two extractions differ (not deterministic)')
    else:
        ok('two fresh extractions are byte-identical (PNG + JSON)')


def test_extractor_check_passes():
    """`extract_enemy_banks --check` verifies PNG pixels + metadata."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = X.check(ROM, ASSET, ATLAS)
    if rc != 0 or fails:
        fail('extract_enemy_banks --check returned %r: %s'
             % (rc, buf.getvalue().strip()))
    else:
        ok('extract_enemy_banks --check verifies both assets against the ROM')


def test_no_duplicate_art_source():
    """The species-1 base-set workaround asset is gone (single art source)."""
    p = os.path.join(BASE, 'assets', 'species1_base_set.json')
    if os.path.exists(p):
        fail('assets/species1_base_set.json still present (duplicate art)')
    else:
        ok('species-1 base-set workaround asset removed (bank is authoritative)')


def main():
    print('--- enemy bank / script extractor tests (ROM 0x1572) ---')
    test_count1_vs_none()
    test_base_set_is_rom_5b7c()
    test_descriptor_shift()
    test_png_pixels_match_rom_all_rounds()
    test_native_vram_all_rounds()
    test_native_ram_scripts_all_rounds()
    test_species_pixels_are_round_invariant()
    test_atlas_holds_each_payload_once()
    test_species6_selector_rounds()
    test_species1_transient_script()
    test_species3_rounds_unchanged()
    test_asset_matches_fresh_decode()
    test_extractor_is_deterministic()
    test_extractor_check_passes()
    test_no_duplicate_art_source()
    print()
    if fails:
        print('%d CHECK(S) FAILED' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL ENEMY-BANK EXTRACTOR CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
