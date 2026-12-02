#!/usr/bin/env python3
"""Per-species MINI sprite regression (ROM descriptor 0x2016).

The mini is the 8x8 tile a monster wears in the emerge state (object type
0x11) and in the post-shot shrunk state (type 0x0F).  Both entry paths jump
through ROM 0x1D15, the only place the sprite script is written:

    0x1D19/0x1D1D  +0x0C/+0x0D := 0x2016
    0x1D21/0x1D25  +0x07        := (+0x11) - 1     ; POSE = species - 1

Descriptor 0x2016 in ROM is ``01 01 01`` (1x1, one pattern per pose) followed
by the seven pose patterns ``11 0F 10 12 14 0E 13``, so each species has its
own mini and there is no shared/fallback art:

    species  1    2    3    4    5    6    7
    pattern 0x11 0x0F 0x10 0x12 0x14 0x0E 0x13

This suite is a NATIVE regression: it renders the real `DiceMonster` class -
the only monster the game spawns - and compares it against
evidence/enemy_mini_sprites.json, which `tools/capture_enemy_mini.py` records
from the emulator (SAT pattern + X/Y + an 8x8 framebuffer crop per species,
for both the emerge and the post-shot shrunk state).  Every opaque pixel must
match, so a wrong descriptor, a wrong pose, a wrong tile or a wrong blit
offset all fail.

The checks are hard requirements: if the evidence file or a crop is missing
the suite FAILS, it never skips silently.

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
      python3 tools/test_enemy_mini_sprites.py
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.dice import DiceMonster  # noqa: E402
from game.enemy import Enemy  # noqa: E402

EVIDENCE = os.path.join(BASE, 'evidence', 'enemy_mini_sprites.json')

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


def evidence():
    if not os.path.exists(EVIDENCE):
        fail('%s missing - run tools/capture_enemy_mini.py'
             % os.path.relpath(EVIDENCE, BASE))
        return None
    return json.load(open(EVIDENCE))


def mini_monster(species, round_no, satx, saty, state, active):
    """A DiceMonster (the class the game spawns) posed at one SAT position."""
    m = DiceMonster.__new__(DiceMonster)
    Enemy.__init__(m, species, 1, 1, species=species)
    m.round = round_no
    m.wx = float(satx)
    m.wy = float(saty)
    m.active = active
    m.hatch_frame_pending = False
    m.state = state
    return m


def compare_against_crop(rec, species, kind):
    """Render the real DiceMonster and diff it against the native crop."""
    crop_path = os.path.join(BASE, rec['crop_png'])
    if not os.path.exists(crop_path):
        fail('species %d %s: crop %s missing'
             % (species, kind, rec['crop_png']))
        return False
    crop = pygame.image.load(crop_path)
    pal = [tuple(c) for c in rec['sprite_palette_rgb']]
    emerge = kind == 'emerge'
    m = mini_monster(species, rec.get('round', 1), rec['satx'], rec['saty'],
                     Enemy.ALIVE if emerge else Enemy.SHRUNK,
                     active=not emerge)
    surf = pygame.Surface((C.MAP_W_PX, C.VSCROLL_WRAP), pygame.SRCALPHA)
    m.draw(surf, 0, pal, 0)
    dx, dy = rec['render_offset']
    bad = opaque = 0
    for y in range(8):
        for x in range(8):
            got = surf.get_at((rec['satx'] + dx + x, rec['saty'] + dy + y))
            if got[3] == 0:
                continue
            opaque += 1
            want = crop.get_at((x, y))
            if (got[0], got[1], got[2]) != (want[0], want[1], want[2]):
                bad += 1
    if opaque == 0:
        fail('species %d %s: DiceMonster drew nothing at the SAT position'
             % (species, kind))
        return False
    if bad:
        fail('species %d %s: %d/%d opaque px differ from the native '
             'framebuffer crop' % (species, kind, bad, opaque))
        return False
    return opaque


def test_descriptor_table():
    """Descriptor 0x2016 is 1x1 with the seven per-species pose patterns."""
    if C.SHRINK_PATTERNS != (0x11, 0x0F, 0x10, 0x12, 0x14, 0x0E, 0x13):
        fail('SHRINK_PATTERNS = %r (ROM 0x2016 poses 0..6)'
             % (C.SHRINK_PATTERNS,))
        return
    if len(set(C.SHRINK_PATTERNS)) != 7:
        fail('descriptor 0x2016 has duplicate patterns %r - the seven '
             'species would share art' % (C.SHRINK_PATTERNS,))
        return
    ok('descriptor 0x2016 = seven distinct patterns 0x11 0F 10 12 14 0E 13 '
       '(species 1..7 -> pose 0..6)')


def test_pose_mapping():
    """Every species' mini pattern is SHRINK_PATTERNS[species-1]."""
    bad = []
    for sp in range(1, 8):
        e = Enemy(4, 0, 0, species=sp)
        want = C.SHRINK_PATTERNS[sp - 1]
        if e._mini_pattern() != want:
            bad.append('sp%d -> 0x%02X (want 0x%02X)'
                       % (sp, e._mini_pattern(), want))
        # the emerge blob and the shrunk body are the same ROM tile
        if e._egg_pattern() != want:
            bad.append('sp%d _egg_pattern 0x%02X != _mini_pattern 0x%02X'
                       % (sp, e._egg_pattern(), e._mini_pattern()))
    if bad:
        fail('mini pose mapping: %s' % ', '.join(bad))
        return
    ok('species 1..7 -> pattern 0x11 0F 10 12 14 0E 13 (pose = species-1), '
       'emerge and shrunk share the one descriptor 0x2016 tile')


def test_native_emerge_minis():
    """The emerge mini is pixel-exact vs the native framebuffer, all 7."""
    ev = evidence()
    if ev is None:
        return
    total = 0
    for sp in range(1, 8):
        rec = ev.get(str(sp), {}).get('emerge')
        if rec is None:
            fail('species %d: no native emerge mini record' % sp)
            continue
        if rec['pattern'] != C.SHRINK_PATTERNS[sp - 1]:
            fail('species %d: native emerge pattern 0x%02X != 0x%02X'
                 % (sp, rec['pattern'], C.SHRINK_PATTERNS[sp - 1]))
            continue
        if rec['pose'] != sp - 1:
            fail('species %d: native emerge pose %d != %d'
                 % (sp, rec['pose'], sp - 1))
            continue
        n = compare_against_crop(rec, sp, 'emerge')
        if n:
            total += n
    if not fails:
        ok('emerge mini pixel-exact vs the native framebuffer for species '
           '1..7 (%d opaque px total)' % total)


def test_native_shrunk_minis():
    """The POST-SHOT shrunk mini is pixel-exact natively, all 7 species."""
    ev = evidence()
    if ev is None:
        return
    total = 0
    for sp in range(1, 8):
        rec = ev.get(str(sp), {}).get('shrunk')
        if rec is None:
            fail('species %d: no native post-shot shrunk mini record' % sp)
            continue
        if rec['state'] != 0x0F:
            fail('species %d: shrunk record state 0x%02X != 0x0F'
                 % (sp, rec['state']))
            continue
        if rec['pattern'] != C.SHRINK_PATTERNS[sp - 1]:
            fail('species %d: native shrunk pattern 0x%02X != 0x%02X'
                 % (sp, rec['pattern'], C.SHRINK_PATTERNS[sp - 1]))
            continue
        if (rec['cols'], rec['rows']) != (1, 1):
            fail('species %d: shrunk block %dx%d (ROM 0x2016 is 1x1)'
                 % (sp, rec['cols'], rec['rows']))
            continue
        if rec['pose'] != sp - 1:
            fail('species %d: native shrunk pose %d != %d'
                 % (sp, rec['pose'], sp - 1))
            continue
        n = compare_against_crop(rec, sp, 'shrunk')
        if n:
            total += n
    if not fails:
        ok('post-shot shrunk mini pixel-exact vs the native framebuffer for '
           'species 1..7 (%d opaque px total)' % total)


def test_no_shared_art_in_gameplay():
    """DiceMonster must draw seven DIFFERENT minis, not one shared blob."""
    pal = [(i * 16, 0, 0) for i in range(16)]
    sigs = {}
    for sp in range(1, 8):
        m = mini_monster(sp, 1, 0, 0, Enemy.SHRUNK, active=True)
        surf = pygame.Surface((32, 32), pygame.SRCALPHA)
        m.draw(surf, 0, pal, 0)
        sigs[sp] = tuple((surf.get_at((x, y))[0] // 16, surf.get_at((x, y))[3])
                         for y in range(32) for x in range(32))
    dupes = [(a, b) for a in sigs for b in sigs if a < b
             and sigs[a] == sigs[b]]
    if dupes:
        fail('DiceMonster draws identical mini art for species %s - the game '
             'is using shared/wrong art' % dupes)
        return
    if any(not any(v[1] for v in sig) for sig in sigs.values()):
        fail('DiceMonster drew nothing for some species in the shrunk state')
        return
    ok('DiceMonster (the gameplay class) renders seven DISTINCT shrunk minis')


def test_eyeball_stays_separate():
    """The eyeball bug keeps its own sprite 0x0C, not the mini."""
    pal = [(i * 16, 0, 0) for i in range(16)]
    sp5 = C.SHRINK_PATTERNS[4]
    if C.EYEBALL_SPRITE_PATTERN == sp5:
        fail('EYEBALL_SPRITE_PATTERN collides with the mini table')
        return
    m = mini_monster(5, 1, 0, 0, DiceMonster.EYEBALL, active=True)
    surf = pygame.Surface((32, 32), pygame.SRCALPHA)
    m.draw(surf, 0, pal, 0)
    # the eyeball keeps its own (0, +1) SAT placement
    got = [surf.get_at((x, y + 1)) for y in range(8) for x in range(8)]
    want = [atlas.sprite_pattern(C.EYEBALL_SPRITE_PATTERN, pal).get_at((x, y))
            for y in range(8) for x in range(8)]
    if got != want:
        fail('the EYEBALL state no longer draws its own sprite 0x0C')
        return
    ok('the eyeball bug still draws its own sprite 0x%02X (separate from the '
       'mini table)' % C.EYEBALL_SPRITE_PATTERN)


def test_species8_hatches_as_7():
    """Raw species 8 still dispatches/hatches as species 7 (ROM 0x07B0)."""
    m = mini_monster(7, 1, 0, 0, Enemy.SHRUNK, active=True)
    if m.species != 7:
        fail('species 7 fixture is %r' % (m.species,))
        return
    raw = Enemy(4, 0, 0, species=8)
    if raw.species != 7:
        fail('raw species 8 did not remap to 7 (got %r)' % (raw.species,))
        return
    if raw._mini_pattern() != C.SHRINK_PATTERNS[6]:
        fail('species 8 (-> 7) mini 0x%02X != 0x%02X'
             % (raw._mini_pattern(), C.SHRINK_PATTERNS[6]))
        return
    ok('raw species 8 remaps to 7 and wears the species-7 mini 0x13 '
       '(ROM 0x07B0)')


def test_placement_offset():
    """The mini is blitted at the SAT position + the SMS +1 Y rule."""
    ev = evidence()
    if ev is None:
        return
    bad = []
    for sp in range(1, 8):
        for kind in ('emerge', 'shrunk'):
            rec = ev.get(str(sp), {}).get(kind)
            if rec is None:
                bad.append('species %d %s: missing' % (sp, kind))
            elif list(rec['render_offset']) != [0, 1]:
                bad.append('species %d %s: native offset %r'
                           % (sp, kind, rec['render_offset']))
    if bad:
        fail('mini placement: %s' % '; '.join(bad))
        return
    # the engine must reproduce that offset for the SAT position it is given
    pal = [(i * 16, 0, 0) for i in range(16)]
    for sp in range(1, 8):
        for state, active in ((Enemy.ALIVE, False), (Enemy.SHRUNK, True)):
            m = mini_monster(sp, 1, 40, 20, state, active=active)
            surf = pygame.Surface((C.MAP_W_PX, C.VSCROLL_WRAP),
                                  pygame.SRCALPHA)
            m.draw(surf, 0, pal, 0)
            pix = [(x, y) for y in range(C.VSCROLL_WRAP)
                   for x in range(C.MAP_W_PX) if surf.get_at((x, y))[3]]
            if not pix:
                fail('species %d state %d: drew nothing' % (sp, state))
                continue
            x0 = min(p[0] for p in pix)
            y0 = min(p[1] for p in pix)
            # the tile's first inked row/col may be inset; the offset test is
            # that the tile starts inside the 8x8 box at SAT+(0,+1)
            if not (40 <= x0 <= 47 and 21 <= y0 <= 28):
                fail('species %d state %d: mini bbox origin (%d,%d) is not '
                     'inside the SAT box at +(0,+1)' % (sp, state, x0, y0))
    if not fails:
        ok('mini blit offset is SAT + (0, +1) for every species in both the '
           'emerge and the shrunk state (native render_offset)')


def main():
    test_descriptor_table()
    test_pose_mapping()
    test_placement_offset()
    test_native_emerge_minis()
    test_native_shrunk_minis()
    test_no_shared_art_in_gameplay()
    test_eyeball_stays_separate()
    test_species8_hatches_as_7()
    print()
    if fails:
        print('%d MINI SPRITE FAILURE(S)' % len(fails))
        return 1
    print('ALL MINI SPRITE CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
