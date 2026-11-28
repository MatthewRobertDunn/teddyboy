"""Game over screen + high score bookkeeping."""
import pygame

import game.constants as C
from game import atlas
from scenes import Scene


class GameOverScene(Scene):
    name = 'gameover'

    def __init__(self, app):
        super().__init__(app)
        self.wait = 300

    def enter(self):
        """Reset the wait counter on every re-entry (set_scene runs it)."""
        self.wait = 300
        # the ROM stops the in-game music when the run ends (state change)
        self.audio.stop_music()
        self.audio.play_sfx('0x93')

    def update(self, inp):
        super().update(inp)
        self.wait -= 1
        if inp.pressed('start') or self.wait <= 0:
            self.state.top_score = max(self.state.top_score, self.state.score)
            self.app.save_high_score()
            self.state.score = 0
            self.state.lives = C.LIVES_START
            self.state.round = 1
            self.state.game_over = False
            return 'title'
        return None

    def draw(self, surf):
        bg, spr = self.app.palette('round_intro')
        surf.fill((0, 0, 0))
        atlas.text(surf, 'GAME OVER', 96, 64, bg)
        atlas.text(surf, '1UP', 72, 96, bg)
        atlas.text(surf, '%06d' % self.state.score, 112, 96, bg)
        atlas.text(surf, 'TOP', 72, 112, bg)
        atlas.text(surf, '%06d' % max(self.state.top_score, self.state.score),
                   112, 112, bg)
        if (self.frame // 32) % 2 == 0:
            atlas.text(surf, 'PRESS START', 88, 152, spr)
