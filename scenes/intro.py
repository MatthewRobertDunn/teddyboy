"""Round intro card.

Layout measured from the emulator (card screen at /tmp/ref1 f00470, and
/workspace/assets/round_intro.png which is pixel-perfect):

    row 1   "  TOP        ROUND   REMAIN"
    row 3   TOP score       ROUND n
    row 6   "1UP"            3 life icons
    row 8   1UP score       REMAIN n
    row 17  "PLAYER 1 GAME START"

Background = CRAM[0] of the round_intro palette (80,84,248).
Lasts ~130 frames (measured) or until a button press.
"""
import pygame

import game.constants as C
from game import atlas
from scenes import Scene


class IntroScene(Scene):
    name = 'intro'

    def __init__(self, app):
        super().__init__(app)
        self.wait = C.CARD_DURATION
        self.player_index = 1

    def enter(self):
        """Called by the app when the scene starts (round may have changed).

        The round intro card is the ROM's round setup: the in-game music
        0x81 is requested there (ROM 0x0E9D, `ld a,0x81 / ld (0xC080),a` in
        the round-setup routine) and streams through the card AND gameplay
        (audio_map.json: scene "round intro card + gameplay, states 3/5").
        It re-triggers on every round (death -> card and clear -> card), so
        the song starts over with the card instead of the engine going
        silent on the card and starting the music late, at play entry.
        """
        self.wait = C.CARD_DURATION
        self.audio.play_song('gameplay', restart=True)

    def update(self, inp):
        super().update(inp)
        self.wait -= 1
        if inp.pressed('start') or inp.pressed('a') or self.wait <= 0:
            # round-start jingle 0x89 with C081 = round (ROM 0x1E96/0x1E9A):
            # the ROM fires it while the 0x81 song is still streaming, so the
            # music must NOT be stopped here - play.enter() then finds the
            # song already running and does not restart it.
            self.audio.play_round_start(self.state.round, stop=False)
            return 'play'
        return None

    def draw(self, surf):
        bg, spr = self.app.palette('round_intro')
        surf.fill(bg[0])
        st = self.state
        # positions = ROM nametable cells (x = col*8, y = row*8):
        # row 1: TOP@col2, ROUND@col13, REMAIN@col22; row 3: values @col9/17;
        # row 6: 1UP@col2 + life icons @col22-27; row 8: values @col9/17
        atlas.text(surf, 'TOP', 16, 8, bg)
        atlas.text(surf, 'ROUND', 104, 8, bg)
        atlas.text(surf, 'REMAIN', 176, 8, bg)
        atlas.text(surf, '%d' % st.top_score, 72, 24, bg)
        atlas.text(surf, '%d' % st.round, 136, 24, bg)
        atlas.text(surf, '1UP', 16, 48, bg)
        atlas.text(surf, '%d' % st.score, 72, 64, bg)
        # m10: the card's REMAIN digit is the RESERVE lives (lives - 1), not
        # the total - the ROM card never shows the total (fresh-boot dump:
        # lives byte 0xC01B = 3, REMAIN digit = 1; the icon row carries the
        # lives count, 3 -> 2 -> 1 as they are lost).
        atlas.text(surf, '%d' % max(0, st.lives - 1), 136, 64, bg)
        # three life icons (2 cols x 3 rows of player sprite, as in the ROM card)
        for i in range(max(0, min(3, st.lives))):
            img = atlas.sprite_block(C.PLAYER_PATTERNS_IDLE_A, spr)
            surf.blit(img, (176 + i * 16, 48))
        atlas.text(surf, 'PLAYER %d GAME START' % self.player_index,
                   56, 136, bg)
