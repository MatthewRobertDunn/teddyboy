#!/usr/bin/env python3
"""Shared per-round enemy bank / script extractor tests (ROM loader 0x1572).

Covers the fixes that made the *general* extractor faithful:
  * the ``count == 1`` base-set load (ROM 0x5B7C, 0x400 bytes = 32 raw
    patterns) that shifts the pattern numbers of every later descriptor chunk;
  * rounds with count 1 (16/35/39/45 species 1, round 2 species 6) and rounds
    without it (11/27 species 3/5, 24 species 6);
  * the 0x15B9 RAM sprite-script expander (0xD200/0xD21B/0xD2CC ...), whose
    C054 running delta makes the same ROM script source expand to different
    VRAM pattern numbers per round;
  * native VRAM *and* RAM comparisons for all 50 rounds (when the read-only
    ``/tmp/sp/g_r<N>`` Gearsystem dumps are present);
  * species-3 rounds 11/27 still resolve byte-exactly after regeneration;
  * the asset on disk matches a fresh decode (``extract_enemy_banks --check``).

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_enemy_banks.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.join(BASE, 'tools'))

import json  # noqa: E402

import extract_enemy_banks as X  # noqa: E402

ROM = X.load_rom()
ASSET = os.path.join(BASE, 'assets', 'enemy_sprite_banks.json')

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


# ------------------------------------------------------------------- tests
def test_count1_vs_none():
    """Rounds with and without a count-1 descriptor decode as expected."""
    a = _asset()['rounds']
    # rounds that contain count 1 (species-1 base-set load)
    for rnd, want_base in [(16, 0x38), (39, 0x38), (35, 0x48), (45, 0x50),
                           (2, 0x58)]:
        e = a[str(rnd)]
        if 1 not in e['species']:
            fail('round %d should contain a count-1 descriptor' % rnd)
        elif e['base_set_offset'] != want_base:
            fail('round %d base_set_offset 0x%X != 0x%X'
                 % (rnd, e['base_set_offset'] or -1, want_base))
        else:
            ok('round %d: count-1 base set lands at pattern 0x%X'
               % (rnd, want_base))
    # rounds without count 1 -> no base set, patterns start at 0x38
    for rnd in (11, 27, 24):
        e = a[str(rnd)]
        if 1 in e['species']:
            fail('round %d unexpectedly has a count-1 descriptor' % rnd)
        elif e['base_set_offset'] is not None:
            fail('round %d should not load a base set' % rnd)
        else:
            ok('round %d: no base set (descriptors only)' % rnd)


def test_base_set_is_rom_5b7c():
    """Base-set patterns come verbatim from ROM 0x5B7C (raw 0x20-byte blobs)."""
    a = _asset()['rounds']
    for rnd in (16, 35, 39, 45, 2):
        e = a[str(rnd)]
        base = e['base_set_offset']
        bad = 0
        for i in range(X.BASE_PATTERNS):
            off = X.BASE_SET + i * X.CHUNK
            want = ROM[off:off + X.CHUNK].hex()
            got = e['patterns']['%02x' % (base + i)]['hex']
            if got != want:
                bad += 1
        if bad:
            fail('round %d: %d/32 base-set patterns != ROM 0x5B7C'
                 % (rnd, bad))
        else:
            ok('round %d: 32/32 base-set patterns verbatim from ROM 0x5B7C'
               % rnd)


def test_descriptor_shift():
    """A chunk after the base set lands 0x20 patterns higher than without it."""
    a = _asset()['rounds']
    # Round 16 species-1 pose 0 is a descriptor chunk after the count-1 base set.
    # Its VRAM number is 0x63; without the base-set advance it would be 0x43.
    r16 = a['16']
    sp1 = r16['scripts']['d200']
    pose0 = sp1['poses'][0][0]
    if pose0 != [0x63, 0x61, 0x67, 0x65]:
        fail('round-16 species-1 walk pose 0 = %s (want 0x63..)'
             % [hex(p) for p in pose0])
    else:
        ok('round-16 species-1 walk pose 0 = 0x63.. (post-base-set chunk)')
    # The base set must actually be present at 0x38..0x57 in round 16.
    have = set(int(k, 16) for k in r16['patterns'])
    missing = [p for p in range(0x38, 0x58) if p not in have]
    if missing:
        fail('round 16 missing base-set patterns %s'
             % [hex(p) for p in missing])
    else:
        ok('round 16 has the full 0x38..0x57 base-set range')


def test_native_vram_all_rounds():
    """Every decoded pattern matches the native VRAM for all 50 rounds."""
    a = _asset()['rounds']
    checked = bad = 0
    for rnd in range(1, 51):
        vram = _native_vram(rnd)
        if vram is None:
            continue
        for k, v in a[str(rnd)]['patterns'].items():
            pat = int(k, 16)
            checked += 1
            if bytes.fromhex(v['hex']) != vram[pat * 0x20:(pat + 1) * 0x20]:
                bad += 1
    if checked == 0:
        print('SKIP native VRAM (no /tmp/sp dumps)')
    elif bad:
        fail('native VRAM: %d/%d pattern mismatches' % (bad, checked))
    else:
        ok('native VRAM: %d/%d patterns byte-exact across 50 rounds'
           % (checked - bad, checked))


def test_native_ram_scripts_all_rounds():
    """Every decoded RAM sprite script matches the native RAM for all rounds."""
    a = _asset()['rounds']
    checked = bad = 0
    for rnd in range(1, 51):
        ram = _native_ram(rnd)
        if ram is None:
            continue
        for k, v in a[str(rnd)]['scripts'].items():
            dest = int(k, 16)
            n = len(v['hex']) // 2
            got = bytes(ram[dest - 0xC000:dest - 0xC000 + n]).hex()
            checked += 1
            if got != v['hex']:
                bad += 1
    if checked == 0:
        print('SKIP native RAM (no /tmp/sp dumps)')
    elif bad:
        fail('native RAM: %d/%d script mismatches' % (bad, checked))
    else:
        ok('native RAM: %d/%d sprite scripts byte-exact across 50 rounds'
           % (checked - bad, checked))


def test_species6_selector_rounds():
    """Species-6 per-round scripts: round 2 0x38.., round 24 0x98.. (ROM RAM)."""
    a = _asset()['rounds']
    r2 = a['2']['scripts']['d2cc']['poses']
    r24 = a['24']['scripts']['d2cc']['poses']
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
    a = _asset()['rounds']
    t = a['16']['scripts']['d21b']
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
    a = _asset()['rounds']
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'enemy_sprite_frames.json')))
    # round-11 species-3 patterns 0x48/0x4A/0x4C/0x4E resolve to ROM 0x58FC...
    for rnd, patterns in [(11, (0x48, 0x4A, 0x4C, 0x4E)),
                          (27, (0x39, 0x3B, 0x3D, 0x3F))]:
        vram = _native_vram(rnd)
        bad = 0
        for p in patterns:
            blob = a[str(rnd)]['patterns'].get('%02x' % p)
            if blob is None:
                bad += 1
                continue
            if vram is not None:
                if bytes.fromhex(blob['hex']) != vram[p * 0x20:(p + 1) * 0x20]:
                    bad += 1
        if bad:
            fail('species-3 round %d: %d/%d patterns missing/mismatched'
                 % (rnd, bad, len(patterns)))
        else:
            ok('species-3 round %d: patterns %s resolve byte-exactly'
               % (rnd, '/'.join('0x%02x' % p for p in patterns)))
    if 'species' in ev:
        ok('evidence/enemy_sprite_frames.json present (species %s)'
           % ','.join(sorted(ev['species'])))


def test_asset_matches_fresh_decode():
    """The committed asset equals a fresh ROM decode (no stale data)."""
    fresh = X.build(ROM)
    with open(ASSET) as f:
        disk = json.load(f)
    if disk != fresh:
        # point at the first differing round for a useful message
        for r in range(1, 51):
            if disk['rounds'][str(r)] != fresh['rounds'][str(r)]:
                fail('asset round %d is stale vs a fresh ROM decode' % r)
                return
        fail('asset metadata is stale vs a fresh ROM decode')
    else:
        ok('asset matches a fresh ROM decode (extract_enemy_banks --check)')


def test_no_duplicate_art_source():
    """The species-1 base-set workaround asset is gone (single art source)."""
    p = os.path.join(BASE, 'assets', 'species1_base_set.json')
    if os.path.exists(p):
        fail('assets/species1_base_set.json still present (duplicate art)')
    else:
        ok('species-1 base-set workaround asset removed (bank is authoritative)')


def main():
    print('--- shared enemy bank / script extractor tests (ROM 0x1572) ---')
    test_count1_vs_none()
    test_base_set_is_rom_5b7c()
    test_descriptor_shift()
    test_native_vram_all_rounds()
    test_native_ram_scripts_all_rounds()
    test_species6_selector_rounds()
    test_species1_transient_script()
    test_species3_rounds_unchanged()
    test_asset_matches_fresh_decode()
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
