"""Pause overlay (drawn on top of a frozen play scene)."""
import pygame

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
        bg = (248, 252, 248)
        atlas.text(surf, 'PAUSE', 112, 88, bg)
        atlas.text(surf, 'P/ESC RESUME   M MUTE', 48, 108, bg)
