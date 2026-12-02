"""Round-clear bonus tally (every 4th round in the ROM, state 6)."""
import game.constants as C
from game import atlas
from scenes import Scene


class BonusScene(Scene):
    name = 'bonus'

    def __init__(self, app):
        super().__init__(app)
        self.wait = 180
        self.shown = 0
        self.scored = False

    def enter(self):
        """Reset the tally state - without this the 2nd+ bonus screen skips
        after 1 frame (set_scene runs on every re-entry)."""
        self.wait = 180
        self.shown = 0
        self.scored = False

    def update(self, inp):
        if inp.pressed('pause'):
            return 'pause'
        if inp.pressed('mute'):
            self.audio.toggle_mute()
        super().update(inp)
        self.wait -= 1
        if self.frame % 20 == 0 and self.shown < 4:
            self.shown += 1
            self.audio.play_sfx('pickup1')
        # M5: add the tally to the score exactly once, when all four rows
        # have been shown (BonusTally.points(), game/scoring.py)
        if not self.scored and self.shown >= 4 and self.state.bonus:
            self.scored = True
            gained = self.state.add_score(self.state.bonus.points())
            if gained[1]:
                self.audio.play_sfx('extra_life')
        if self.wait <= 0 or inp.pressed('start'):
            self.state.round += 1
            if self.state.round > C.ROUNDS_MAX:
                self.state.game_over = True
                return 'gameover'
            return 'intro'
        return None

    def draw(self, surf):
        bg, spr = self.app.palette('round_intro')
        surf.fill((0, 0, 0))
        b = self.state.bonus
        atlas.text(surf, 'BONUS', 104, 24, bg)
        if not b:
            return
        rows = [('TIME', b.time * 10),
                ('ENEMIES', b.enemies * C.ENEMY_COLLECT_SCORE),
                ('SPECIAL', b.bonus),
                ('TOTAL', b.time * 10 + b.enemies * C.ENEMY_COLLECT_SCORE +
                 b.bonus)]
        y = 56
        for i, (label, pts) in enumerate(rows):
            if i >= self.shown:
                break
            atlas.text(surf, label, 72, y, bg)
            atlas.text(surf, '%06d' % pts, 144, y, bg)
            y += 20
        atlas.text(surf, 'ROUND %02d' % (self.state.round + 1), 88, 168, bg)
