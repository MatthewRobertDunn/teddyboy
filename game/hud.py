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

    def tick(self):
        self.timer_frames -= 1
        if self.timer_frames % 256 == 0:
            self.timer_units = max(0, self.timer_units - 1)

    @property
    def time_fraction(self):
        total = C.TIMER_START_UNITS * 256.0
        return max(0.0, min(1.0, self.timer_frames / total))

    def time_up(self):
        return self.timer_frames <= 0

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
        the rightmost cell shrinks 1 px per ~120 frames.  (The ROM draws no
        text label - the first cell, pattern 5, is the 'T' box.)"""
        cells = C.TIMER_CELLS
        px_left = self.time_fraction * cells * 8
        for i in range(cells):
            w = max(0, min(8, int(round(px_left - i * 8))))
            if w <= 0:
                break
            img = atlas.sprite_pattern(C.TIMER_PATTERNS[i], spr_pal)
            surf.blit(pygame.transform.scale(img, (w, 8)),
                       (C.TIMER_X + i * 8, C.TIMER_Y + 1))  # SMS Y+1 rule
