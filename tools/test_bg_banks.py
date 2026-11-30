#!/usr/bin/env python3
"""Per-screen background pattern BANKS: title logo vs bonus item icons.

The ROM does not keep one background pattern table for the whole game.  It
writes a second set of tiles into VRAM 0x2000+352*8 (nametable tiles 352-375)
when the bonus round starts:

  * title / round intro / gameplay / HUD / game over - the pattern set loaded
    at boot, where 352-380 is the TEDDY BOY logo
    (d_title/f00100.bin nametable rows 4-7 = 352 353 354 ... 380);
  * bonus round / tally / SPECIAL BONUS / PERFECT BONUS - the reload, where
    the same 24 tile numbers are the six 2x2 item icons (map bytes 0x60-0x77
    of the ROM's item-icon table, drawn by 0x3EE9).

A single global tile->art mapping is therefore wrong for one of the two
screens.  The atlas keeps one bank per pattern set (``atlas.BG_BANK_DEFAULT``
= assets/bg_patterns.json + assets/bg_patterns_0x3000.json,
``atlas.BG_BANK_BONUS`` = assets/bg_patterns_bonus.json) and every drawing
caller names the bank of the screen it paints.

Checks:
  1. bank tables: the default bank holds the logo tiles 352-380, the bonus
     bank exactly the 24 reloaded tiles 352-375; tiles outside that block
     resolve identically in both banks;
  2. isolation: all 24 shared tile numbers render differently in the two
     banks, the surface caches are per (bank, tile, palette), and an unknown
     bank is rejected instead of silently falling back;
  3. title screen: the 17x4 logo block (56,32) is pixel-exact against the ROM
     frame tools/reference/title_rom.png (d_title/f00100.ppm) - 0 px differ -
     and no diff outside the logo is in the logo rows;
  4. bonus tally: still 0/49152 px vs the ROM frame, and each of the six item
     icons at its ROM slot is pixel-exact through the bonus bank;
  5. bonus playfield: the 2x2 icon the ROM paints into the playfield is the
     bonus-bank art;
  6. SPECIAL BONUS / PERFECT BONUS + the denden and snail sprite art do not
     depend on the bank (they use sprites and font tiles, not 352-375);
  7. gameplay background: no round's nametable references 352-375, and the
     level surface is byte-identical whichever bank is requested;
  8. the OLD shared mapping fails: forcing one bank for every screen breaks
     the tally icons (default bank on the bonus screen) and the title logo
     (bonus bank on the title) - the regression this bank mechanism fixes.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bg_banks.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import test_bonus_render as tbr  # noqa: E402  (shared ROM-frame helpers)
from game import atlas  # noqa: E402
import game.constants as C  # noqa: E402

W, H = C.NATIVE_W, C.NATIVE_H
TILE = atlas.TILE
REFERENCE = os.path.join(BASE, 'tools', 'reference')

# The ROM's boot pattern set: the TEDDY BOY logo occupies nametable tiles
# 352-380 (17x4 block; 256 = blank).  The bonus reload rewrites 352-375.
LOGO_TILES = set(range(352, 381))
BONUS_TILES = set(range(352, 376))
# Rows of the ROM title frame that legitimately differ from the remake: the
# HUD score values (rows 8-14: the ROM prints 0) and the copyright line
# (rows 152-159).  Pre-existing, unrelated to the pattern banks - identical in
# master.
TITLE_OTHER_ROWS = set(range(8, 15)) | set(range(152, 160))
# Rows the ROM rewrites with the live HUD score on the SPECIAL BONUS frame.
SPECIAL_HUD_ROWS = set(range(24, 32)) | set(range(64, 72)) | set(range(176, 184))


def levels(surf):
    return bytes(tbr.LEVEL_LUT[b] for b in pygame.image.tostring(surf, 'RGB'))


def load_ref(name):
    return levels(pygame.image.load(os.path.join(REFERENCE, name)))


def pixels(data, x0, y0, w, h):
    """(x, y) -> 3 level bytes for a rectangle of a level buffer."""
    return {(x, y): data[(y * W + x) * 3:(y * W + x) * 3 + 3]
            for y in range(y0, y0 + h) for x in range(x0, x0 + w)}


def diff(a, b):
    return [(x, y) for y in range(H) for x in range(W)
            if a[(y * W + x) * 3:(y * W + x) * 3 + 3]
            != b[(y * W + x) * 3:(y * W + x) * 3 + 3]]


def surface_bytes(surf):
    return pygame.image.tostring(surf, 'RGB')


def force_bank(bank):
    """Make every atlas.bg_tile() call use `bank` (the pre-bank behaviour)."""
    real = atlas.bg_tile

    def forced(tile_number, bg_pal, bank_=None, **kwargs):
        return real(tile_number, bg_pal, bank=bank)
    atlas.bg_tile = forced
    return real


def icon_block(tiles, pal):
    """16x16 surface for one 2x2 item icon (the ROM's 0x3EE9 layout)."""
    s = pygame.Surface((16, 16))
    for i, t in enumerate(tiles):
        s.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, pal,
                             bank=atlas.BG_BANK_BONUS),
               ((i % 2) * 8, (i // 2) * 8))
    return s


def main():
    fails = []

    def check(cond, ok, bad):
        if cond:
            print('OK  ' + ok)
        else:
            fails.append(bad)
            print('FAIL ' + bad)

    # ---- 1. the two bank tables ----------------------------------------
    default_tiles = atlas.bg_bank_tiles(atlas.BG_BANK_DEFAULT)
    bonus_tiles = atlas.bg_bank_tiles(atlas.BG_BANK_BONUS)
    check(atlas.BG_BANKS == (atlas.BG_BANK_DEFAULT, atlas.BG_BANK_BONUS),
          'atlas exposes two named banks: %r' % (atlas.BG_BANKS,),
          'unexpected bank list %r' % (atlas.BG_BANKS,))
    check(LOGO_TILES <= set(default_tiles),
          'default bank holds the whole title logo block 352-380 (%d tiles)'
          % len(LOGO_TILES),
          'default bank is missing logo tiles %r'
          % sorted(LOGO_TILES - set(default_tiles)))
    check(set(bonus_tiles) == BONUS_TILES,
          'bonus bank holds exactly the 24 reloaded tiles 352-375',
          'bonus bank tile set is %r..%r (%d tiles), expected 352-375'
          % (min(bonus_tiles), max(bonus_tiles), len(bonus_tiles)))
    shared = sorted(set(default_tiles) & set(bonus_tiles))
    check(shared == sorted(BONUS_TILES),
          'the banks share exactly the 24 tile numbers the ROM reloads',
          'banks share %r' % (shared,))
    probe = (0x100, 0x10A, 0x120, 0x13F, 0x180, 0x184, 0x18F)
    other = [t for t in probe
             if surface_bytes(atlas.bg_tile(t, atlas.gameplay_palette()[0]))
             != surface_bytes(atlas.bg_tile(t, atlas.gameplay_palette()[0],
                                            bank=atlas.BG_BANK_BONUS))]
    check(not other,
          'every tile outside 352-375 resolves to the same art in both banks '
          '(%d probed)' % len(probe),
          'tiles %r differ between the banks' % (other,))
    try:
        atlas.bg_tile(0x100, atlas.gameplay_palette()[0], bank='nope')
        rejected = False
    except ValueError:
        rejected = True
    check(rejected, 'an unknown bank raises ValueError',
          'atlas.bg_tile() accepted an unknown bank name')

    # ---- 2. isolation of the 24 shared tiles ---------------------------
    bg, spr = atlas.gameplay_palette()
    title_pal = atlas.state_palette('title')[0]
    for pal, label in ((bg, 'gameplay'), (title_pal, 'title')):
        same = [t for t in sorted(BONUS_TILES)
                if surface_bytes(atlas.bg_tile(t, pal)) ==
                surface_bytes(atlas.bg_tile(t, pal,
                                            bank=atlas.BG_BANK_BONUS))]
        check(not same,
              'all 24 shared tile numbers render differently in the two '
              'banks (%s palette)' % label,
              'tiles %r render identically in both banks (%s palette)'
              % (same[:4], label))
    a = atlas.bg_tile(352, bg)
    check(a is atlas.bg_tile(352, bg)
          and a is not atlas.bg_tile(352, bg, bank=atlas.BG_BANK_BONUS),
          'the surface cache is keyed per bank (repeat call is the same '
          'object, the other bank is not)',
          'the surface cache does not separate the banks')
    check(atlas.bg_tile(352, bg, bank=atlas.BG_BANK_BONUS)
          is atlas.bg_tile(352, bg, bank=atlas.BG_BANK_BONUS),
          'bonus-bank surfaces are cached too',
          'bonus-bank surface is rebuilt on every call')

    # ---- 3. title screen: logo pixel-exact vs the ROM -------------------
    app, screen = tbr.build()
    app.state.score = 0
    app.state.top_score = 0
    app.set_scene('title')
    title = app.scenes['title']
    title.frame = 0
    title.demo_active = False
    title.draw(screen)
    rom = load_ref('title_rom.png')
    got = levels(screen)
    d = diff(rom, got)
    logo = [p for p in d if 56 <= p[0] < 56 + 17 * 8 and 32 <= p[1] < 64]
    check(not logo,
          'title logo (17x4 tiles at 56,32) == ROM d_title/f00100 (0 px '
          'differ)',
          'title logo differs from the ROM in %d px: %r' % (len(logo),
                                                           logo[:6]))
    stray = [p for p in d if p[1] not in TITLE_OTHER_ROWS]
    check(not stray,
          'the rest of the title screen only differs in the known HUD-score/'
          'copyright rows (%d px, no bank leakage)' % len(d),
          'unexpected title diffs outside the logo: %r' % (stray[:6],))
    inked = sum(1 for v in pixels(rom, 56, 32, 17 * 8, 32).values()
                if v != bytes(rom[0:3]))
    check(inked > 500,
          'the ROM logo block is inked (%d px), so the comparison is not '
          'blank-vs-blank' % inked,
          'the ROM logo block looks blank (%d px)' % inked)

    # ---- 4. bonus tally: 0/49152 + the six icons via the bonus bank ----
    chain = [1, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 6]
    br = tbr.tally_screen(app, screen, chain)
    tally = load_ref('bonus_tally_rom.png')
    got = levels(screen)
    d = diff(tally, got)
    check(not d,
          'bonus tally still == ROM frame (0/%d px differ)' % (W * H),
          'bonus tally differs from the ROM in %d px: %r' % (len(d), d[:6]))
    bad = []
    for e in range(6):
        col, row = e % 2, e // 2
        x0 = C.BONUS_TALLY_ICON_X[col]
        y0 = C.BONUS_TALLY_ICON_Y[row]
        want = pixels(tally, x0, y0, 16, 16)
        have = pixels(got, x0, y0, 16, 16)
        wrong = [p for p in want if want[p] != have[p]]
        if wrong:
            bad.append((e + 1, len(wrong), wrong[:3]))
    check(not bad,
          'all six item icons at their ROM tally slots are pixel-exact '
          'through the bonus bank',
          'item icons differ from the ROM: %r' % (bad,))

    # ---- 4b. the old shared mapping would break the tally --------------
    # Force the boot pattern set for every screen (what the pre-bank atlas
    # did: one global tile->art map) and re-draw the same tally.
    real = force_bank(atlas.BG_BANK_DEFAULT)
    try:
        br.draw(screen)
        shared_tally = levels(screen)
    finally:
        atlas.bg_tile = real
    d_tally = diff(tally, shared_tally)
    icon_cells = {(x, y) for e in range(6)
                  for x in range(C.BONUS_TALLY_ICON_X[e % 2],
                                 C.BONUS_TALLY_ICON_X[e % 2] + 16)
                  for y in range(C.BONUS_TALLY_ICON_Y[e // 2],
                                 C.BONUS_TALLY_ICON_Y[e // 2] + 16)}
    outside = [p for p in d_tally if p not in icon_cells]
    check(len(d_tally) > 0,
          'the old shared mapping breaks the bonus tally (%d px wrong with '
          'the boot pattern set)' % len(d_tally),
          'forcing the default bank still reproduces the tally - the bank '
          'mechanism would be dead code')
    check(not outside,
          'that damage is confined to the six 16x16 icon slots',
          'forcing the default bank also changes non-icon pixels: %r'
          % (outside[:6],))

    # ---- 5. bonus playfield icon uses the bonus bank -------------------
    br2 = tbr.bonus_round(app, [1] + [7] * 11)
    tbr.reveal(br2, [1])
    die = next(d for d in br2.dice if d.item == 1)
    x0, y0 = (die.col + 1) % C.MAP_COLS * TILE, (die.row + 1) % C.MAP_ROWS * TILE
    got_icon = surface_bytes(br2.level_surface.subsurface((x0, y0, 16, 16)))
    check(got_icon == surface_bytes(icon_block(C.BONUS_ITEM_ICONS[1],
                                               br2.pal[0])),
          'the bonus playfield shows the bonus-bank item icon (ROM 0x3EE9)',
          'the bonus playfield icon is not the bonus-bank art')
    check(br2.level.bg_bank == atlas.BG_BANK_BONUS,
          "the bonus round's playfield is built from atlas.BG_BANK_BONUS",
          'the bonus round builds its level from %r' % (br2.level.bg_bank,))

    # ---- 6. SPECIAL/PERFECT + denden/snail are bank-independent --------
    # Both screens print font tiles + sprite blocks only - they never touch
    # 352-375 - so they must render identically whichever bank is asked for.
    def draw_special():
        items = [7] * 20
        items[0] = 3
        items[12] = 8
        br = tbr.bonus_round(app, items, score=0)
        tbr.reveal(br, [3])
        br._shoot_die(12)
        br._die(denden_contact=True)
        br.message_frame = 60
        score = app.state.score          # the 120PTS has been added
        br.draw(screen)
        return br, levels(screen), score

    def draw_perfect():
        br = tbr.tally_screen(app, screen, [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6])
        return br, levels(screen), app.state.score

    allowed = {'special': SPECIAL_HUD_ROWS,
               'perfect': SPECIAL_HUD_ROWS | set(range(176, 184))}
    refs = {'special': load_ref('bonus_special_rom.png'),
            'perfect': load_ref('bonus_perfect_rom.png')}
    for name, make in (('special', draw_special), ('perfect', draw_perfect)):
        br, normal, score = make()
        d = diff(refs[name], normal)
        other = [p for p in d if p[1] not in allowed[name]]
        check(not other,
              '%s BONUS screen matches the ROM apart from the documented HUD/'
              'total digits (%d px)' % (name.upper(), len(d)),
              '%s BONUS screen differs outside the HUD: %r'
              % (name.upper(), other[:6]))
        real = force_bank(atlas.BG_BANK_BONUS)
        try:
            app.state.score = score       # same HUD as the capture
            br.draw(screen)
            forced = levels(screen)
        finally:
            atlas.bg_tile = real
        check(forced == normal,
              '%s BONUS renders identically under either bank (it uses no '
              '352-375 tile)' % name.upper(),
              'the %s BONUS screen changed when the bank was forced'
              % name.upper())
    # the denden (SAT 50-53) and snail icon (77/75/7B/79) art is sprite data
    bad_art = []
    for table, name in ((tbr.DENDEN_ART, 'denden'),
                        (tbr.SNAIL_ART, 'snail icon')):
        for pn, rows in table.items():
            surf = atlas.sprite_pattern(pn, spr)
            for y, row in enumerate(rows):
                for x, v in enumerate(row):
                    col = surf.get_at((x, y))
                    if v == '0':
                        if col[3] != 0:
                            bad_art.append((name, hex(pn), x, y, 'opaque'))
                    elif tuple(col[:3]) != tuple(spr[int(v, 16)]):
                        bad_art.append((name, hex(pn), x, y, col[:3]))
    check(not bad_art,
          'denden 50-53 + snail icon 77/75/7B/79 == ROM VRAM sprite art '
          '(unaffected by the BG banks)',
          'sprite art differs: %r' % (bad_art[:4],))

    # ---- 7. gameplay background is unaffected --------------------------
    from game.level import Level
    bad_levels = []
    for rec in atlas.levels():
        for row in rec['rows']:
            for v in row:
                if v in range(0x60, 0x78):
                    bad_levels.append(rec['index'])
                    break
            else:
                continue
            break
    check(not bad_levels,
          'no round nametable references tiles 352-375 (%d rounds checked)'
          % len(atlas.levels()),
          'rounds %r use the icon/logo tile range' % (bad_levels[:5],))
    pal = atlas.gameplay_palette(atlas.levels()[0]['backdrop_color'])[0]
    plain = surface_bytes(Level(1).build_surface(pal))
    with_bonus = surface_bytes(Level(1, bg_bank=atlas.BG_BANK_BONUS)
                               .build_surface(pal))
    check(plain == with_bonus,
          'the round-1 playfield surface is byte-identical whichever bank is '
          'requested (%d bytes)' % len(plain),
          'the playfield surface changes with the bank')
    check(Level(1).bg_bank == atlas.BG_BANK_DEFAULT,
          'a Level defaults to atlas.BG_BANK_DEFAULT (the gameplay rounds)',
          'Level() defaults to %r' % (Level(1).bg_bank,))
    app.set_scene('play')
    check(app.scenes['play'].level.bg_bank == atlas.BG_BANK_DEFAULT,
          'the gameplay scene builds its level from atlas.BG_BANK_DEFAULT',
          'the gameplay scene builds its level from %r'
          % (app.scenes['play'].level.bg_bank,))
    app.set_scene('title')

    # ---- 8. the old shared mapping fails on the title too --------------
    app.state.score = 0
    app.state.top_score = 0
    real = force_bank(atlas.BG_BANK_BONUS)        # bonus art everywhere
    try:
        title.draw(screen)
        bonus_title = levels(screen)
    finally:
        atlas.bg_tile = real
    d_logo = [p for p in diff(rom, bonus_title)
              if 56 <= p[0] < 56 + 17 * 8 and 32 <= p[1] < 64]
    check(len(d_logo) > 1000,
          'the bonus bank on the title screen destroys the logo (%d px of the '
          '17x4 block wrong)' % len(d_logo),
          'the bonus bank renders the title logo unchanged - the banks are '
          'not isolated')
    # and the real title is still correct afterwards (no cache poisoning)
    title.draw(screen)
    check(not [p for p in diff(rom, levels(screen))
               if 56 <= p[0] < 56 + 17 * 8 and 32 <= p[1] < 64],
          'the title logo is exact again after the forced-bank experiments',
          'the title logo stayed wrong after restoring the banks')

    pygame.quit()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL BACKGROUND-BANK CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
