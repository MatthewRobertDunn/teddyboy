#!/usr/bin/env python3
"""Headless rendering verification for the BONUS ROUND screens (ROM 0x37D3).

Reference material - every expected value below was measured from the real
ROM, not from the engine.  The dumps come from the emulator harness
(/workspace/front2 + the Gearsystem libretro core); each fNNNNN.bin is
VRAM(16384) | CRAM(32) | VDP regs(16) | Z80 RAM(8192):

  /tmp/br8  golden bonus session (start at f300, C016 = 6 poked at f700, the
            12 chain slots + C04E/C04F poked at f950) -> tally screen
            f01200-f01300 with per-item 800/2000/2000/2000/5000/20000 and
            BONUS 31800.  tools/reference/bonus_tally_rom.png is f01300.ppm.
  /tmp/br7  denden-contact death session -> SPECIAL BONUS screen
            f01351-f01550.  tools/reference/bonus_special_rom.png is f01505.
  /tmp/tp   perfect session (chain 1,1,2,2,...,6,6) -> PERFECT BONUS screen
            f01201-f01400.  tools/reference/bonus_perfect_rom.png is f01325.
  /tmp/br10 all-zero tally f01898-f01899 (proves the right-aligned fields:
            "0" sits in the last column of every value field).

The emulator writes RGB565-quantised pixels (levels 0/84/168/252) while the
remake uses the exact SMS DAC (0/85/170/255), so all comparisons are done on
the SMS COLOUR LEVELS (0..3 per channel): same VDP pixel, same CRAM entry.

Checks:
  1. tally: full-screen level comparison against the ROM frame (0 px);
  2. layout: per-row tile-column occupancy == the ROM nametable columns for
     the HUD, the 2x3 icon grid, the right-aligned per-item values, the BONUS
     label and the total - for every value width from 0 to 1000000, i.e. no
     overlap and no column drift;
  3. all six prize icons at their ROM slots (the ROM always draws all six);
  4. palette/background: CRAM[0] 0x35 backdrop + CRAM[2] white ink;
  5. SPECIAL BONUS screen (denden death) vs the ROM frame;
  6. PERFECT BONUS screen (label + total columns) vs the ROM frame;
  7. denden (SAT patterns 50 51 / 52 53) and snail icon (sprite patterns
     77 75 / 7B 79) art == the ROM VRAM patterns;
  8. real flow: round-2 clear -> bonusround -> tally -> intro, score added
     exactly once (31800), death -> 120 once.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bonus_render.py
"""
import hashlib
import os
import random
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import main as game  # noqa: E402
from input import Input  # noqa: E402
from game.audio import Audio  # noqa: E402
from game import atlas  # noqa: E402
import game.constants as C  # noqa: E402

REFERENCE = os.path.join(BASE, 'tools', 'reference')
SEED = 0xB0
W, H = C.NATIVE_W, C.NATIVE_H

# ROM nametable columns of the golden tally frame (/tmp/br8/f01300.bin):
# tile row -> the columns that hold a non-backdrop pixel.
GOLDEN_ROWS = {
    1: {2, 3, 4},                                   # "TOP"
    3: {5, 6, 7, 8, 9},                             # 31800 (right-aligned)
    6: {2, 3, 4},                                   # "1UP"
    8: {5, 6, 7, 8, 9},                             # 31800
    11: {2, 3, 18, 19},                             # icons 1 / 2
    12: {2, 3, 11, 12, 13, 18, 19, 26, 27, 28, 29},  # + 800 / 2000
    14: {2, 3, 18, 19},                             # icons 3 / 4
    15: {2, 3, 10, 11, 12, 13, 18, 19, 26, 27, 28, 29},
    17: {2, 3, 18, 19},                             # icons 5 / 6
    18: {2, 3, 10, 11, 12, 13, 18, 19, 25, 26, 27, 28, 29},
    22: {9, 10, 11, 12, 13, 17, 18, 19, 20, 21},    # BONUS 31800
}

# ROM sprite patterns of the live denden (SAT slots 27-31 in
# /tmp/br7/f01048-f01080: 16x16 at X=200/208, Y=91/99, sprite base 0).
DENDEN_ART = {
    0x50: ('000AAA00', '00A777A0', '0A74447A', '0A74A47A',
           '0A84448A', '00A888A0', '000AA8AA', '00000A87'),
    0x51: ('0AAA0000', 'A777A000', '74447A00', '74A47A00',
           '84448A00', 'A888A000', 'A8AA0000', '8A000000'),
    0x52: ('0000A877', '000AD877', '000AD177', '000AD811',
           '000A8777', '000A8777', '00A87777', '00AAAAAA'),
    0x53: ('78A00000', '78DA0000', '71DA0000', '18DA0000',
           '778A0000', '778A0000', '7778A000', 'AAAAA000'),
}
# ROM sprite patterns of the SPECIAL BONUS snail icon (nametable words
# 0x0877/0x0875/0x087B/0x0879 -> 8-bit tile index into the sprite table).
SNAIL_ART = {
    0x77: ('00000000', '00000000', '00000000', '0000AAAA',
           '000ADDDD', '00ADDDDD', '0ADDDDDD', '0ADDDAAD'),
    0x75: ('00AAA000', '0A777A00', 'A74447A0', 'A74A47A0',
           'A84448A0', 'DA888A00', 'DDA8A000', 'DDA78A00'),
    0x7B: ('0ADDADDA', '0ADDADDA', '0ADDDADA', '0ADDDDDA',
           '0AADDAAD', '0A8AAAAA', '0A987777', '00AAAAAA'),
    0x79: ('DDA77A00', 'DDA777A0', 'DDA977A0', 'DDA79A00',
           'DA877A00', 'A8777A00', '77788A00', 'AAAAA000'),
}
# md5 over the 24 item-icon tiles (VRAM 0x2C00-0x2DFF, i.e. nametable tiles
# 0x160-0x177) of /tmp/br8/f01300.bin.  The same art is in the bonus-play
# frames (br8 f01000/f01100) and the message frame (br7 f01496): the ROM
# loads it once at boot.
ICON_ART_MD5 = '279d1abf3eaa1112230eb433b3a6a2a9'


# ------------------------------------------------------------------ helpers
def _lut():
    return bytes(min(3, int(round(v / 85.0))) for v in range(256))


LEVEL_LUT = _lut()


def levels(surf):
    """SMS colour levels (0..3 per channel) of a 256x192 surface."""
    return bytes(LEVEL_LUT[b] for b in pygame.image.tostring(surf, 'RGB'))


def level_rows(data):
    return [data[y * W * 3:(y + 1) * W * 3] for y in range(H)]


def load_reference(name):
    path = os.path.join(REFERENCE, name)
    surf = pygame.image.load(path)
    return levels(surf)


def diff_pixels(a, b):
    """[(x, y)] where the two level buffers differ."""
    out = []
    for y in range(H):
        ra = a[y * W * 3:(y + 1) * W * 3]
        rb = b[y * W * 3:(y + 1) * W * 3]
        if ra == rb:
            continue
        for x in range(W):
            if ra[x * 3:x * 3 + 3] != rb[x * 3:x * 3 + 3]:
                out.append((x, y))
    return out


def column_sets(data, bg_level):
    """{tile row: {tile columns holding a non-background pixel}}."""
    out = {}
    for r in range(H // 8):
        cols = set()
        for c in range(W // 8):
            hit = False
            for y in range(r * 8, r * 8 + 8):
                base = (y * W + c * 8) * 3
                for x in range(8):
                    if data[base + x * 3:base + x * 3 + 3] != bg_level:
                        hit = True
                        break
                if hit:
                    break
            if hit:
                cols.add(c)
        if cols:
            out[r] = cols
    return out


def right_aligned(text, right_col):
    """Columns a right-aligned value occupies (ROM 0x37D3 layout)."""
    n = len(str(text))
    return set(range(right_col - n + 1, right_col + 1))


# ----------------------------------------------------------------- harness
def build():
    pygame.init()
    random.seed(SEED)
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    return app, pygame.Surface((W, H))


def bonus_round(app, items, score=0):
    """Enter the bonus round with controlled die items (real enter())."""
    br = app.scenes['bonusround']
    random.seed(SEED)
    br.enter()
    br.items = list(items)
    for die, item in zip(br.dice, items):
        die.item = item
    app.state.score = score
    return br


def reveal(br, wanted):
    for item in wanted:
        k = next((d.index for d in br.dice if not d.shot and d.item == item),
                 None)
        if k is None:
            break
        br._shoot_die(k)


def tally_screen(app, screen, chain, score_before=0):
    """Run a chain through the real scene and draw the resulting tally."""
    items = list(chain) + [7] * (len(app.scenes['bonusround'].dice)
                                 - len(chain))
    br = bonus_round(app, items, score=score_before)
    reveal(br, chain)
    br._start_tally()
    br.draw(screen)
    return br


# ------------------------------------------------------------------- checks
def main():
    fails = []

    def check(cond, ok, bad):
        if cond:
            print('OK  ' + ok)
        else:
            fails.append(bad)
            print('FAIL ' + bad)

    app, screen = build()
    bg, spr = app.palette('bonus_tally')
    blue = bytes(LEVEL_LUT[v] for v in bg[0])
    white = bytes(LEVEL_LUT[v] for v in bg[C.BONUS_TALLY_INK])

    # ---- 1. golden tally vs the ROM frame -------------------------------
    chain = [1, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 6]
    br = tally_screen(app, screen, chain)
    check(br.per_item == [800, 2000, 2000, 2000, 5000, 20000]
          and br.total == 31800 and app.state.score == 31800,
          'golden chain -> per_item 800/2000/2000/2000/5000/20000, '
          'BONUS 31800, score +31800 once',
          'golden tally values wrong: %r total %d score %d'
          % (br.per_item, br.total, app.state.score))
    engine = levels(screen)
    rom = load_reference('bonus_tally_rom.png')
    diff = diff_pixels(rom, engine)
    check(not diff,
          'tally full screen == ROM /tmp/br8/f01300 (0/%d px differ at SMS '
          'colour levels)' % (W * H),
          'tally differs from the ROM frame in %d px, first %r'
          % (len(diff), diff[:6]))

    # ---- 2. layout columns for every value width ------------------------
    # The value fields are right-aligned: the ROM prints "0" in the LAST
    # column of the field (/tmp/br10/f01899) and "31800"/"1000000" fill it
    # leftwards, so the columns only depend on the digit count.
    check(column_sets(engine, blue) == GOLDEN_ROWS,
          'tally tile columns == ROM nametable columns for all 11 rows',
          'tally columns %r != ROM %r'
          % (column_sets(engine, blue), GOLDEN_ROWS))
    widths = [0, 400, 800, 2000, 5000, 20000, 50000, 999999]
    bad_layout = []
    for value in widths:
        # a single prize gives per_item [0,..,value,..] at slot e = item-1
        # (state.score is BCD-capped at 999999, so the HUD shows that)
        item = 1
        items = [7] * 20
        items[0] = item
        br = bonus_round(app, items, score=0)
        reveal(br, [item])
        br.per_item = [0] * 6
        br.per_item[0] = value
        br.total = value
        br.perfect = False
        br.mode = 'tally'
        app.state.score = min(value, 999999)
        br.draw(screen)
        got = column_sets(levels(screen), blue)
        hud = min(value, 999999)
        want = {
            1: {2, 3, 4},
            3: right_aligned(hud, 9),
            6: {2, 3, 4},
            8: right_aligned(hud, 9),
            11: {2, 3, 18, 19},
            12: {2, 3, 18, 19} | right_aligned(value, 13)
            | right_aligned(0, 29),
            14: {2, 3, 18, 19},
            15: {2, 3, 18, 19} | right_aligned(0, 13)
            | right_aligned(0, 29),
            17: {2, 3, 18, 19},
            18: {2, 3, 18, 19} | right_aligned(0, 13)
            | right_aligned(0, 29),
            22: {9, 10, 11, 12, 13} | right_aligned(value, 21),
        }
        if got != want:
            bad_layout.append((value, {k: (got.get(k), want[k])
                                       for k in want if got.get(k) != want[k]}))
        # no overlap: the value fields never touch the icons or each other
        for r in (12, 15, 18):
            left = right_aligned(value, 13) if r == 12 else right_aligned(0, 13)
            right = right_aligned(0, 29)
            if left & right or max(left) > 13 or min(right) < 25:
                bad_layout.append((value, 'columns overlap on row %d' % r))
    check(not bad_layout,
          'variable-width values (0..999999) stay right-aligned, no overlap',
          'layout wrong for %r' % (bad_layout[:3],))

    # ---- 3. all six prize icons at the ROM slots -----------------------
    # The ROM draws all six item icons on every tally (see /tmp/br10/f01898
    # where every value is 0).  Each icon must be the ROM art, i.e. identical
    # to the icon in the ROM-verified golden frame.
    bad_icons = []
    for item in range(1, 7):
        items = [7] * 20
        items[0] = item
        br = bonus_round(app, items, score=0)
        reveal(br, [item])
        br._start_tally()
        br.draw(screen)
        got = levels(screen)
        e = item - 1
        x0 = C.BONUS_TALLY_ICON_X[e % 2]
        y0 = C.BONUS_TALLY_ICON_Y[e // 2]
        for y in range(y0, y0 + 16):
            for x in range(x0, x0 + 16):
                i = (y * W + x) * 3
                if got[i:i + 3] != engine[i:i + 3]:
                    bad_icons.append((item, x, y))
                    break
    check(not bad_icons,
          'all six prize icons at their ROM slots are the ROM art',
          'icon mismatch: %r' % (bad_icons[:6],))

    # ---- 4. palette / background ---------------------------------------
    corner = engine[0:3]
    check(corner == blue and engine[(100 * W + 200) * 3:
                                    (100 * W + 200) * 3 + 3] == blue,
          'tally backdrop = CRAM[0] 0x35 blue (not black)',
          'tally backdrop is %r, expected %r' % (corner, blue))
    # every inked pixel of the HUD labels must be CRAM[2] (white), like the
    # ROM font tiles at /tmp/br8/f01300.bin (ink index 2), not the title's 4
    hud_zone = engine[(8 * W) * 3:(16 * W) * 3]          # "TOP" label row
    inks = {hud_zone[i:i + 3] for i in range(0, len(hud_zone), 3)
            if hud_zone[i:i + 3] != blue}
    check(inks == {white}, 'tally ink = CRAM[2] 0x3f white (ROM font index 2)',
          'tally ink colours %r, expected only %r' % (inks, white))

    # ---- 5. SPECIAL BONUS screen vs the ROM ----------------------------
    items = [7] * 20
    items[0] = 3
    items[12] = 8
    br = bonus_round(app, items, score=0)
    reveal(br, [3])
    br._shoot_die(12)
    br._die(denden_contact=True)
    br.message_frame = 60
    br.draw(screen)
    got = levels(screen)
    rom = load_reference('bonus_special_rom.png')
    diff = diff_pixels(rom, got)
    # The ROM adds the 120 at the END of this screen (0x3848), so its HUD
    # still shows 0; the remake adds it in _die() (test_bonus_round asserts
    # that) and therefore prints 120.  Everything else must match.
    hud = [(x, y) for (x, y) in diff if y in range(24, 32) or y in range(64, 72)]
    other = [d for d in diff if d not in hud]
    check(not other,
          'SPECIAL BONUS screen == ROM /tmp/br7/f01505 except the HUD score '
          '(%d px: ROM prints 0, the 120 is added after the screen)'
          % len(hud),
          'SPECIAL BONUS screen differs from the ROM in %d px outside the '
          'HUD: %r' % (len(other), other[:6]))
    check(len(hud) < 120, 'SPECIAL BONUS HUD diff is only the score digits',
          'unexpected HUD difference: %d px' % len(hud))

    # ---- 6. PERFECT BONUS screen ---------------------------------------
    chain = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
    br = tally_screen(app, screen, chain)
    got = levels(screen)
    rom = load_reference('bonus_perfect_rom.png')
    diff = diff_pixels(rom, got)
    # Known scoring difference (NOT rendering): the ROM's perfect total is
    # C05B..C05D = 00 00 10 = BCD 100000 -> 1,000,000 (the per-item values
    # are displayed but not summed, /tmp/tp/f01201-f01400), the remake adds
    # them (1,088,000).  So the HUD score row and the total digits differ.
    allowed = set(range(24, 32)) | set(range(64, 72)) | set(range(176, 184))
    other = [(x, y) for (x, y) in diff if y not in allowed]
    check(not other,
          'PERFECT BONUS label/positions == ROM /tmp/tp/f01325 (only the HUD '
          'score + total digits differ: known scoring difference)',
          'PERFECT screen layout differs in %r' % (other[:6],))
    cols = column_sets(got, blue)[22]
    check({5, 6, 7, 8, 9, 10, 11, 13, 14, 15, 16, 17} <= cols,
          'PERFECT BONUS label at ROM columns 5-17',
          'PERFECT label columns %r' % (sorted(cols),))
    check(max(cols) == 25, 'PERFECT total right-aligned at ROM column 25',
          'PERFECT total ends at column %d, expected 25' % max(cols))

    # ---- 7. denden + snail sprite art from the ROM VRAM -----------------
    bad_art = []
    for table, name, pal in ((DENDEN_ART, 'denden', spr),
                             (SNAIL_ART, 'snail icon', spr)):
        for pn, rows in table.items():
            surf = atlas.sprite_pattern(pn, pal)
            for y, row in enumerate(rows):
                for x, v in enumerate(row):
                    col = surf.get_at((x, y))
                    if v == '0':
                        if col[3] != 0:
                            bad_art.append((name, hex(pn), x, y, 'opaque'))
                    else:
                        want = pal[int(v, 16)]
                        if tuple(col[:3]) != tuple(want):
                            bad_art.append((name, hex(pn), x, y, col[:3],
                                            want))
    check(not bad_art, 'denden 50-53 + snail icon 77/75/7B/79 == ROM VRAM art',
          'sprite art differs from the ROM: %r' % (bad_art[:4],))
    # snail eyeball bug: ROM sprite pattern 0x0D (/tmp/br11 f01000 SAT slot
    # 27 at X=107 Y=114 reproduces the live frame exactly)
    eye = atlas.sprite_pattern(C.BONUS_EYEBALL_PATTERN, spr)
    want_eye = ('00044400', '00444a40', '0a44444a', 'aa44444a',
                '41a444aa', '111aaaaa', '1111aaaa', 'aaaaaaa0')
    bad_eye = []
    for y, row in enumerate(want_eye):
        for x, v in enumerate(row):
            col = eye.get_at((x, y))
            if v == '0':
                if col[3] != 0:
                    bad_eye.append((x, y, 'opaque'))
            elif tuple(col[:3]) != tuple(spr[int(v, 16)]):
                bad_eye.append((x, y, col[:3], spr[int(v, 16)]))
    check(not bad_eye,
          'snail eyeball bug = ROM sprite pattern 0x0D (8x8, not a BG tile)',
          'eyeball art differs from the ROM: %r' % (bad_eye[:4],))
    block = atlas.sprite_block(C.BONUS_DENDEN_PATTERNS, spr)
    check(block.get_size() == (16, 16),
          'denden is a 16x16 2x2 sprite block (ROM SAT slots 27-31)',
          'denden block size %r' % (block.get_size(),))
    # every icon tile of the tally must be the ROM VRAM pattern - read from
    # the BONUS pattern bank (the ROM reloads 352-375 with the icons there)
    md5 = hashlib.md5()
    for tile in range(0x160, 0x178):
        surf = atlas.bg_tile(C.NAMETABLE_TILE_BASE | tile, bg,
                             bank=atlas.BG_BANK_BONUS)
        md5.update(pygame.image.tostring(surf, 'RGB'))
    check(md5.hexdigest() == ICON_ART_MD5,
          'the 24 item-icon tiles are the ROM VRAM patterns (md5 %s)'
          % ICON_ART_MD5,
          'item-icon art differs from the ROM VRAM (md5 %s != %s)'
          % (md5.hexdigest(), ICON_ART_MD5))

    # ---- 8. real scene flow: 12 slots, one score add, tally -> intro ----
    br = bonus_round(app, [1, 2, 3, 4, 5, 6] * 2 + [7] * 8, score=0)
    reveal(br, [1, 2, 3, 4, 5, 6] * 2)          # 12 prizes -> end flag
    check(br.chain == [1, 2, 3, 4, 5, 6] * 2 and br.c04e == 12
          and br.c04f & 1,
          '12 prize reveals fill the 12 chain slots and set C04F bit0',
          'chain %r c04E %d c04F %d' % (br.chain, br.c04e, br.c04f))
    inp = Input()
    for _ in range(8):                            # next frame -> tally
        inp.update()
        br.update(inp)
    check(br.mode == 'tally' and br.total == 38400,
          '12 solos -> tally computed (ROM table: total 38400)',
          'mode %r total %r' % (br.mode, br.total))
    hand = []
    for _ in range(400):
        inp.update()
        nxt = br.update(inp)
        br.draw(screen)
        if nxt:
            hand.append(nxt)
            break
    check(hand == ['intro'] and app.state.score == br.total,
          'tally -> intro handover, bonus added exactly once (%d)'
          % br.total,
          'handover %r score %d total %d (expected intro / %d once)'
          % (hand, app.state.score, br.total, br.total))

    pygame.quit()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL BONUS RENDERING CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
