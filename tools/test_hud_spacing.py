#!/usr/bin/env python3
"""Focused test for Bug 7: the status bar needs a space between `1UP` and the
score.

Static ROM evidence (uploads/Teddy Boy (USA, Europe).sms, disassembly of the
title-screen HUD setup at 0x33F6):

    LD HL,0x342D   ; "TOP        ROUND   REMAIN1UP2UP..."
    LD DE,0x3818   ; nametable row 0, col 12  -> "TOP"
    LD B,3
    RST 0x20       ; VRAM copy
    LD HL,0x3446   ; "1UP"
    LD DE,0x3802   ; nametable row 0, col 1   -> "1UP"
    LD B,3
    RST 0x20
    LD DE,0x382E   ; nametable row 0, col 23  -> "2UP"
    LD B,3
    RST 0x20
    LD HL,0xC00C   ; score (BCD)
    LD DE,0x385A   ; nametable row 1, col 13  -> score digits
    CALL 0x3423

so on the title screen the label row is row 0 and the value row is row 1,
and the score field starts 5 cells right of the "1UP" start (cols 1-3 label,
col 8 value in the native frame).  The ROM's own text strings (0x342D) use
tile 0x20 (space) to separate groups, and the title HUD is:

    row 0:  "1UP"  cols 1-3    "TOP"  cols 12-14    "2UP"  cols 23-25
    row 1:  "0"    col 8       "0"    col 19         "0"    col 30

verified against the native nametable dump /workspace/d_title/f00080.bin
(row 0: 32 49 85 80 32 ... 84 79 80 ... 50 85 80 ...; row 1: '0' at
cols 8/19/30).  The remake's title scene reproduces this exactly.

The modern in-game status strip (game/hud.py) prints everything on ONE row:

    1UP @ x=8 (cols 1-3)   score @ x=32 (col 4)   TOP @ x=96 (col 12)

i.e. the score was glued to the "1UP" label with no blank cell.  The fix
inserts exactly one blank 8x8 glyph cell (the ROM's space tile) between them:
the score now starts at x=40 (col 5), leaving col 4 empty.  Nothing else
moves (TOP/ROUND/REMAIN and the lives icons are untouched), and a 6-digit
'%06d' score occupies cols 5-10, still clear of TOP at col 12.

Checks:
  1. native title nametable -> title scene glyph cells (label row 0, values
     row 1), i.e. the title path already has the ROM's spacing;
  2. play HUD glyph cells: "1UP" at cols 1-3, col 4 EMPTY (the fix), first
     score digit at col 5; TOP still at col 12;
  3. pixel equivalence at the 1UP/score boundary: the rendered ink mask of
     the "1UP" glyph cells on the play HUD equals the native title screen's
     "1UP" cells, and the boundary cell (col 4) is blank while col 5 is not;
  4. multi-digit scores (0..999999) keep the score inside cols 5-10 and never
     reach TOP at col 12.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_hud_spacing.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import main as game  # noqa: E402
from game.audio import Audio  # noqa: E402
from game.hud import Hud  # noqa: E402
from game import atlas  # noqa: E402
import game.constants as C  # noqa: E402

# Native title-screen nametable (VRAM 0x3800, /workspace/d_title/f00080.bin):
# tile row -> {tile col: ascii tile number}.  Space (0x20) cells are omitted.
NATIVE_TITLE_ROWS = {
    0: {1: 49, 2: 85, 3: 80,          # "1UP"
        12: 84, 13: 79, 14: 80,       # "TOP"
        23: 50, 24: 85, 25: 80},      # "2UP"
    1: {8: 48, 19: 48, 30: 48},       # 1P / TOP / 2P scores ("0")
}

# The ROM's font space tile is 0x20: one blank 8x8 cell.
ROM_SPACE = 0x20


def ink_mask(surf, y0, y1, bg=(0, 0, 0)):
    """{(x, y)} of pixels that differ from *bg* inside the band y0..y1-1."""
    out = set()
    for y in range(y0, y1):
        for x in range(surf.get_width()):
            if tuple(surf.get_at((x, y))[:3]) != bg:
                out.add((x, y))
    return out


def ink_cols(surf, y0, y1, bg=(0, 0, 0)):
    return {x // 8 for (x, _y) in ink_mask(surf, y0, y1, bg)}


def main():
    fails = []

    def check(cond, ok, bad):
        if cond:
            print('OK  ' + ok)
        else:
            fails.append(bad)
            print('FAIL ' + bad)

    pygame.init()
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))

    # ------------------------------------------------ 1. title screen cells
    # The title scene is the native ROM layout (labels row 0, values row 1).
    title = app.scenes['title']
    title.state.score = 0
    title.state.top_score = 0
    title.frame = 0
    screen.fill((0, 0, 0))
    title.draw(screen)

    label_ink = ink_cols(screen, 0, 8)
    want_label = set(NATIVE_TITLE_ROWS[0])
    check(label_ink == want_label,
          'title label row == native nametable cols %r' % (sorted(want_label),),
          'title label row cols %r != native %r'
          % (sorted(label_ink), sorted(want_label)))

    value_ink = ink_cols(screen, 8, 16)
    want_value = set(NATIVE_TITLE_ROWS[1])
    check(value_ink == want_value,
          'title value row == native nametable cols %r (score at col 8)'
          % (sorted(want_value),),
          'title value row cols %r != native %r'
          % (sorted(value_ink), sorted(want_value)))
    check(8 in value_ink and 4 not in value_ink and 5 not in value_ink,
          'title score sits at native col 8 - a 4-cell space after "1UP"',
          'title score is not at native col 8 (cols %r)'
          % (sorted(value_ink),))

    # ------------------------------------------------ 2. play HUD glyph cells
    # The gameplay status strip renders everything on one row.
    app.state.score = 123456
    app.state.round = 3
    app.state.lives = 2
    bg, spr = atlas.gameplay_palette()
    hud = Hud(app.state)
    screen.fill((0, 0, 0))
    hud.draw(screen, (bg, spr))
    # atlas.text(..., 2) -> glyphs occupy y=2..9
    play_ink = ink_mask(screen, 2, 10)
    play_cols = {x // 8 for (x, _y) in play_ink}

    check({1, 2, 3} <= play_cols,
          'play "1UP" glyphs at cols 1-3 (x=8..31)',
          'play "1UP" glyphs missing: cols %r' % (sorted(play_cols),))
    check(4 not in play_cols,
          'play col 4 (x=32..39) is BLANK - the added space between 1UP/score',
          'play col 4 has ink - "1UP" and the score are still glued together')
    check(5 in play_cols,
          'play score first digit starts at col 5 (x=40)',
          'play score first digit not at col 5; cols %r'
          % (sorted(play_cols),))
    check(12 in play_cols and 4 not in play_cols,
          'play TOP label still at col 12 (x=96) - unrelated text not moved',
          'play TOP label moved: cols %r' % (sorted(play_cols),))

    # --------------------------------- 3. pixel equivalence at the boundary
    # The "1UP" glyph art on the play strip must be the same font glyphs the
    # native title screen draws (same ROM tiles), just at y=2 instead of y=0.
    screen.fill((0, 0, 0))
    title.draw(screen)
    title_1up = {(x, y) for (x, y) in ink_mask(screen, 0, 8)
                 if 8 <= x < 32}
    screen.fill((0, 0, 0))
    hud.draw(screen, (bg, spr))
    play_1up = {(x, y - 2) for (x, y) in ink_mask(screen, 2, 10)
                if 8 <= x < 32}
    check(title_1up == play_1up,
          'play "1UP" ink == native title "1UP" ink (same ROM glyph pixels)',
          'play "1UP" glyph pixels differ from the native title frame: %d px'
          % len(title_1up ^ play_1up))
    # boundary: col 4 blank, col 5 inked on the play strip
    play_boundary = {x // 8 for (x, _y) in ink_mask(screen, 2, 10)
                     if 32 <= x < 48}
    check(play_boundary == {5},
          'boundary cells x=32..47: col 4 blank, col 5 = first score digit',
          'boundary cells x=32..47 inked at %r (expected only col 5)'
          % (sorted(play_boundary),))

    # ------------------------------------------- 4. multi-digit score widths
    bad = []
    for score in (0, 9, 99, 999, 9999, 99999, 999999):
        app.state.score = score
        screen.fill((0, 0, 0))
        hud.draw(screen, (bg, spr))
        cols = ink_cols(screen, 2, 10)
        # '%06d' is always 6 glyphs: cols 5..10.  TOP starts at col 12.
        score_cols = {c for c in cols if 5 <= c <= 10}
        if 4 in cols or 11 in cols or (score_cols & {12, 13, 14}):
            bad.append((score, sorted(cols)))
        if not score_cols:
            bad.append((score, 'no score ink'))
    check(not bad,
          'scores 0..999999 stay in cols 5-10, never touch TOP@col 12',
          'score alignment/overlap wrong for %r' % (bad[:3],))

    pygame.quit()
    if fails:
        print('\n%d check(s) FAILED' % len(fails))
        return 1
    print('\nALL HUD SPACING CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
