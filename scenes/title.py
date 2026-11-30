"""Title screen: attract demo, 1P/2P select, high score.

Layout measured from the emulator (d_title, d_idle f00100): the HUD row
"1UP 0  TOP 0  2UP 0" on rows 0-1, the TEDDY BOY logo (BG tiles 352-380)
centred, "PUSH 1PLAY START BUTTON / OR / PUSH 2PLAY START BUTTON",
"© SEGA 1985".  The colour scheme alternates (yellow <-> blue <-> white)
which is the ROM cycling its CRAM.
"""
import pygame

import game.constants as C
from game import atlas
from scenes import Scene, GameState


# The ROM logo is a 17x4 tile block at (56, 32) using tiles 352-380
# (extracted verbatim from the emulator title nametable, rows 4-7 cols 7-23;
# 256 = blank).  10 tiles "TEDDY" + gap + 6 tiles "BOY", each letter 2x4.
LOGO_ROWS = [
    [352, 353, 354, 355, 354, 356, 354, 356, 357, 358, 256, 354, 359, 360, 356, 357, 358],
    [361, 362, 363, 364, 365, 366, 365, 366, 365, 366, 256, 363, 367, 365, 366, 365, 366],
    [361, 362, 368, 369, 365, 366, 365, 366, 370, 371, 256, 368, 372, 365, 366, 370, 371],
    [373, 374, 375, 376, 375, 377, 375, 377, 378, 374, 256, 375, 379, 380, 377, 378, 374],
]


class TitleScene(Scene):
    name = 'title'

    def __init__(self, app):
        super().__init__(app)
        self.demo_frames = 0
        self.demo_active = False
        self.starting = False
        self.start_timer = 0
        self.two_player = False
        from game.attract_demo import DemoInput
        self.demo = DemoInput()
        self.demo_input = None
        # m5: the attract demo is rendered - a demo player walks along the
        # bottom of the title screen, driven by the ROM's recorded script
        self.demo_x = 40
        self.demo_y = 160
        self.demo_dir = 1
        self.demo_moving = False
        self.demo_anim = 0

    def enter(self):
        """Reset per-entry state (set_scene runs this on every re-entry):
        restarts the title song after game-over -> title and re-arms the
        attract-demo delay.  The frame counter is reset as well: the attract
        delay is measured from it (m6), so without the reset the demo would
        re-trigger instantly on every revisit."""
        self.frame = 0
        self.demo_frames = 0
        self.demo_active = False
        self.starting = False
        self.start_timer = 0
        self.demo_x = 40
        self.demo_y = 160
        self.demo_dir = 1
        self.demo_moving = False
        self.demo_anim = 0
        self.audio.play_song('title')

    # -------------------------------------------------------------- update
    def update(self, inp):
        super().update(inp)
        # colour cycle (measured: the title swaps its CRAM periodically)
        if self.frame % 64 == 0:
            self.app.cycle_title_palette()

        if inp.pressed('start') or inp.pressed('a'):
            # start pressed -> 1P game (2P with the 2PLAY line, modern extra)
            self.two_player = inp.down('down')
            self.starting = True
            self.start_timer = 0
            self.audio.play_sfx('round_start')
            return 'intro'
        # attract demo after TITLE_ATTRACT_DELAY frames
        if not self.demo_active and self.frame >= C.TITLE_ATTRACT_DELAY:
            self.demo_active = True
            self.demo_frames = 0
        if self.demo_active:
            self.demo.update()
            self.demo_frames += 1
            # drive the visible demo player from the recorded script
            if self.demo.down('right'):
                self.demo_dir, self.demo_moving = 1, True
            elif self.demo.down('left'):
                self.demo_dir, self.demo_moving = -1, True
            else:
                self.demo_moving = False
            if self.demo_moving:
                self.demo_x = (self.demo_x + self.demo_dir) % C.NATIVE_W
                self.demo_anim += 1
            if self.demo_frames > 1800 or self.demo.done:
                self.demo_active = False
                self.demo_frames = 0
        if inp.pressed('mute'):
            self.audio.toggle_mute()
        return None

    # ---------------------------------------------------------------- draw
    def draw(self, surf):
        bg, spr = self.app.palette('title')
        surf.fill((0, 0, 0))
        # HUD: ROM nametable rows 0-1 - labels on row 0, values on row 1
        # (x = col*8: 1UP@8, TOP@96, 2UP@184; values @64, 152, 240)
        atlas.text(surf, '1UP', 8, 0, bg)
        atlas.text(surf, '%d' % self.state.score, 64, 8, bg)
        atlas.text(surf, 'TOP', 96, 0, bg)
        atlas.text(surf, '%d' % self.state.top_score, 152, 8, bg)
        atlas.text(surf, '2UP', 184, 0, bg)
        atlas.text(surf, '0', 240, 8, bg)          # 2P score (2P = TODO)
        # logo (17x4 block at (56, 32)) - the ROM's BOOT pattern set, i.e.
        # atlas.BG_BANK_DEFAULT: tiles 352-380 are the TEDDY BOY logo here.
        # The bonus round reloads those same tile numbers with the item icons
        # (atlas.BG_BANK_BONUS), so this call must name the default bank.
        for r, row in enumerate(LOGO_ROWS):
            for i, t in enumerate(row):
                surf.blit(atlas.bg_tile(C.NAMETABLE_TILE_BASE | t, bg,
                                        bank=atlas.BG_BANK_DEFAULT),
                          (56 + i * 8, 32 + r * 8))
        # menu text (ROM rows 12/14/16 = y 96/112/128, x = col*8 = 32/120/32)
        # the ROM blinks the prompt by cycling its CRAM
        col = bg if (self.frame // 32) % 2 == 0 else spr
        atlas.text(surf, 'PUSH 1PLAY START BUTTON', 32, 96, col)
        atlas.text(surf, 'OR', 120, 112, col)
        atlas.text(surf, 'PUSH 2PLAY START BUTTON', 32, 128, col)
        # copyright (ROM row 19, col 10 -> x=80; '©' is glyph 0x5B in the font)
        atlas.text(surf, '© SEGA 1985', 80, 152, bg)
        # m5: attract demo - render the demo player so the demo is visible
        # (the ROM plays itself during attract; here its recorded script
        # walks a player sprite along the bottom of the title screen)
        if self.demo_active:
            if self.demo_moving:
                pats = (C.PLAYER_PATTERNS_WALK_A
                        if (self.demo_anim // 4) % 2 == 0
                        else C.PLAYER_PATTERNS_WALK_B)
            else:
                pats = (C.PLAYER_PATTERNS_IDLE_A
                        if (self.frame // 8) % 2 == 0
                        else C.PLAYER_PATTERNS_IDLE_B)
            img = atlas.sprite_block(pats, spr, flip=self.demo_dir < 0)
            surf.blit(img, (int(self.demo_x), int(self.demo_y) + 1))  # Y+1
