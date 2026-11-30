"""HUD: TOP / 1UP / 2UP / ROUND / REMAIN + lives, and the TIME bar.

The original draws the HUD with sprites (SAT slots 0-6 = the TIME bar) and the
title/intro screens use BG text rows.  During gameplay the ROM scrolls the HUD
rows off screen (vscroll = 16); this remake keeps a readable HUD strip at the
top (modern presentation) rendered with the ROM's own 8x8 font.
"""
import pygame

import game.constants as C
from game import atlas

HUD_H = 16


class Hud:
    def __init__(self, p1, p2=None):
        self.p1 = p1
        self.p2 = p2
        self.timer_frames = C.TIMER_START_UNITS * 256  # coarse unit = 256f
        self.timer_units = C.TIMER_START_UNITS
        # ROM 0xC037 divider (init/reload 0x80): the visible TIME bar drains
        # exactly 1 px per 128 frames, regardless of eyeball bugs (measured
        # frame-exact in dice/dyn/sess1 - px drops at f641/769/897/1030/...).
        self.bar_divider = C.TIMER_FRAMES_PER_PX
        self.bar_px = C.TIMER_CELLS * C.TILE          # 56 px full bar

    def tick(self):
        # visible bar: 1 px per 128 frames (ROM 0x1492 + divider 0xC037)
        self.bar_divider -= 1
        if self.bar_divider <= 0:
            self.bar_divider = C.TIMER_FRAMES_PER_PX
            if self.bar_px > 0:
                self.bar_px -= 1
        # the 0xC030 unit clock (kept for the bonus tally, dec 1/256f)
        self.timer_frames -= 1
        if self.timer_frames % 256 == 0:
            self.timer_units = max(0, self.timer_units - 1)

    def bite(self, px=1):
        """One EYEBALL-BUG bite out of the visible TIME bar (ROM 0x149B).

        The type-0x18 eyeball handler (ROM 0x2E82) calls the SHARED bar
        routine 0x149B every 10 frames (its +0x1D reload is 0x0A) while the
        eyeball sits on the bar.  0x149B does `dec (hl)` on the byte pointed at
        by 0xC044 - the X coordinate of the last visible bar sprite - so each
        call removes one pixel.  Measured shoot3: two live eyeballs take the
        bar from X=140 to X=136 over f2242-2253, while the normal drain
        (1 px / 128 f) contributes nothing in that window."""
        if self.bar_px > 0:
            self.bar_px = max(0, self.bar_px - px)

    @property
    def bar_right(self):
        """X of the visible TIME bar's right edge, in SCREEN pixels.

        The ROM builds the bar in sub_145fh (0x145F): 7 (X, pattern) pairs at
        0xC680+2k with X = 0x68, 0x70 ... 0x98 (104..152) and leaves 0xC044
        pointing at the X byte of the rightmost VISIBLE cell.  0x149B bites the
        bar by `dec (hl)` on that byte and steps the pointer back one cell when
        the byte reaches a multiple of 8, so *(0xC044) = TIMER_X + bar_px - 8
        and the visible bar covers TIMER_X .. TIMER_X+bar_px-1.  The type-0x18
        eyeball init (0x2ECB: `ld hl,(0c044h); ld a,(hl); add a,8`) therefore
        targets *(0xC044)+8 = TIMER_X + bar_px - the CURRENT right edge, which
        is exactly what draw_time() paints (the partial cell shrinks from the
        right).  Measured shoot3: (0xC044)=0x8A/140 at f2231 -> eyeball X 148;
        0x88/136 at f2274 -> 144; 0x84/132 at f2511 -> 140.
        """
        return C.TIMER_X + self.bar_px

    @property
    def time_fraction(self):
        return max(0.0, min(1.0,
                           self.bar_px / float(C.TIMER_CELLS * C.TILE)))

    def time_up(self):
        return self.bar_px <= 0

    # ---------------------------------------------------------------- draw
    def draw(self, surf, pal):
        bg, spr = pal
        # translucent strip so the playfield stays visible underneath
        strip = pygame.Surface((C.NATIVE_W, HUD_H), pygame.SRCALPHA)
        strip.fill((0, 0, 0, 120))
        surf.blit(strip, (0, 0))
        atlas.text(surf, '1UP', 8, 2, bg)
        atlas.text(surf, '%06d' % self.p1.score, 32, 2, bg)
        atlas.text(surf, 'TOP', 96, 2, bg)
        atlas.text(surf, 'ROUND', 136, 2, bg)
        atlas.text(surf, '%02d' % self.p1.round, 176, 2, bg)
        atlas.text(surf, 'REMAIN', 200, 2, bg)
        for i in range(max(0, self.p1.lives)):
            img = atlas.sprite_block(C.PLAYER_PATTERNS_IDLE_A, spr)
            small = pygame.transform.scale(img, (8, 12))
            surf.blit(small, (8 + i * 9, 10))

    def draw_time(self, surf, spr_pal):
        """The ROM's TIME bar: 7 sprites at Y=176, X=104..152, patterns 5..11;
        the rightmost cell shrinks 1 px per 128 frames (divider 0xC037).
        (The ROM draws no text label - the first cell, pattern 5, is the
        'T' box.)"""
        cells = C.TIMER_CELLS
        px_left = self.time_fraction * cells * 8
        for i in range(cells):
            w = max(0, min(8, int(round(px_left - i * 8))))
            if w <= 0:
                break
            img = atlas.sprite_pattern(C.TIMER_PATTERNS[i], spr_pal)
            surf.blit(pygame.transform.scale(img, (w, 8)),
                       (C.TIMER_X + i * 8, C.TIMER_Y + 1))  # SMS Y+1 rule
