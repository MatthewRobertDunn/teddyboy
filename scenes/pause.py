"""Pause overlay (drawn on top of a frozen play scene)."""
import pygame

import game.constants as C
from game import atlas
from scenes import Scene


class PauseScene(Scene):
    name = 'pause'

    def __init__(self, app, under=None):
        super().__init__(app)
        self.under = under

    def update(self, inp):
        super().update(inp)
        if inp.pressed('pause') or inp.pressed('start'):
            return self.under.name if self.under else 'title'
        if inp.pressed('mute'):
            self.audio.toggle_mute()
        return None

    def draw(self, surf):
        if self.under:
            self.under.draw(surf)
        overlay = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
        overlay.fill((0, 0, 0, 140))
        surf.blit(overlay, (0, 0))
        # atlas.text() expects its 4th argument to be a 16-entry CRAM
        # palette (glyph() maps the font art's ink pixels through pal[]),
        # NOT a bare RGB tuple - passing one raised IndexError inside
        # glyph().  Ink the font through the real 'gameplay' palette with an
        # explicit recolour (same mechanism as the bonus tally's
        # color=BONUS_TALLY_INK): PAUSE_INK is CRAM index 1 = white, so the
        # labels stay readable on the dimmed frame whatever scene is under
        # the overlay.
        bg, _spr = self.app.palette('gameplay')
        atlas.text(surf, 'PAUSE', 112, 88, bg, color=C.PAUSE_INK)
        atlas.text(surf, 'P/ESC RESUME   M MUTE', 48, 108, bg,
                   color=C.PAUSE_INK)
