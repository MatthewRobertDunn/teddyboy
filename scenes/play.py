"""Gameplay scene: the scrolling torus world, player, enemies, bullets, HUD.

Frame order mirrors the ROM's VBlank flow (0x00FE):
    input -> camera scroll -> player physics -> entities -> bullets ->
    collisions -> particles -> HUD/timer -> render
"""
import pygame

import game.constants as C
from game import atlas
from game.level import Level
from game.player import Player
from game.enemy import EnemyManager
from game.dice import DiceManager          # DICE: game/dice.py (ROM 0x071D/0x079C)
from game.projectile import BulletManager
from game.particles import Particles
from game.hud import Hud
from game.scoring import BonusTally
from game.floor_fire import FloorFire
from scenes import Scene


class PlayScene(Scene):
    name = 'play'

    def __init__(self, app):
        super().__init__(app)
        self.level = None
        self.player = Player()
        self.enemies = None
        self.dice = None                   # DICE: DiceManager (game/dice.py)
        self.bullets = BulletManager()
        self.particles = Particles()
        self.hud = None
        self.cam = 0
        self.mode = 'play'           # play | dying | clearing | timeup
        self.timer = 0
        self.pal = None
        self.level_surface = None
        self.floor_fire = FloorFire()      # floor-fire / collapse state machine
        self._fire_tile_a = None        # cached fire tile surface (frame A)
        self._fire_tile_b = None        # cached fire tile surface (frame B)

    # ------------------------------------------------------------- set-up
    def enter(self, round_number=None, lives=None, score=None):
        """(Re)load the round. Called by the app before the scene runs."""
        if round_number:
            self.state_round(round_number)
        if lives is not None:
            self.state.lives = lives
        if score is not None:
            self.state.score = score
        self._load_round(self.state.round)
        self.audio.play_song('gameplay')

    def state_round(self, n):
        self.state.round = n

    def _load_round(self, number):
        self.level = Level(number)
        self.pal = atlas.gameplay_palette(self.level.backdrop_color)
        self.level_surface = self.level.build_surface(self.pal[0])
        self.player.reset(86, facing_left=True)
        self.enemies = EnemyManager(self.level)
        # ---- DICE hook (game/dice.py) -------------------------------------
        # Entity types 0-6 are dice: DiceManager stamps their 3x3 blocks
        # (block_bytes + face tiles), runs the shared hatch scheduler and owns
        # the hatch/shrink/eyeball lifecycle.  EnemyManager keeps only the
        # direct sprite entities (types 7-15).
        self.dice = DiceManager(self.level, self.level_surface, self.pal[0],
                                self.enemies)
        self.enemies.enemies = [e for e in self.enemies.enemies
                                if e.type > 6]
        self.enemies.groups = [g for g in self.enemies.groups
                               if g.get('enemy') is None or g['enemy'].type > 6]
        # ---------------------------------------------------------------------
        self.bullets = BulletManager()
        self.hud = Hud(self.state)
        self.hud.timer_frames = C.TIMER_START_UNITS * 256
        self.cam = 0
        self.mode = 'play'
        self.timer = 0
        self.particles = Particles()
        self.floor_fire.reset()
        self._init_fire_tiles()
        # new round: re-arm the one-shot extra-life flag (ROM round_flags)
        self.state.scorer.begin_round()

    def _init_fire_tiles(self):
        """Create the 8x8 fire tile surfaces (2-frame animation cycle)."""
        if self._fire_tile_a is not None:
            return
        # Simple 8x8 fire pattern: red/orange pixels on a transparent surface
        # Frame A: flame pattern 1
        surf_a = pygame.Surface((8, 8), pygame.SRCALPHA)
        # Row 0: . . . # . . . .
        # Row 1: . . # # # . . .
        # Row 2: . # # # # # . .
        # Row 3: # # # # # # # #
        # Row 4: # # # # # # # #
        # Row 5: . # # # # # . .
        # Row 6: . . # # # . . .
        # Row 7: . . . # . . . .
        colors_a = [
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (255, 69, 0, 255),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 165, 0, 255), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
            (0, 0, 0, 0), (255, 69, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 165, 0, 255), (255, 165, 0, 255), (255, 69, 0, 255), (0, 0, 0, 0),
            (255, 69, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 165, 0, 255), (255, 165, 0, 255), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (255, 165, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
        ]
        for i, color in enumerate(colors_a):
            surf_a.set_at((i % 8, i // 8), color)

        # Frame B: slightly different flame pattern
        surf_b = pygame.Surface((8, 8), pygame.SRCALPHA)
        colors_b = [
            (0, 0, 0, 0), (0, 0, 0, 0), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
            (0, 0, 0, 0), (255, 165, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 165, 0, 255), (255, 165, 0, 255), (0, 0, 0, 0), (0, 0, 0, 0),
            (255, 69, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 165, 0, 255), (255, 165, 0, 255), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (255, 165, 0, 255), (255, 165, 0, 255), (255, 165, 0, 255),
            (255, 69, 0, 255), (255, 165, 0, 255), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (255, 69, 0, 255), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
            (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0),
        ]
        for i, color in enumerate(colors_b):
            surf_b.set_at((i % 8, i // 8), color)

        self._fire_tile_a = surf_a
        self._fire_tile_b = surf_b

    # -------------------------------------------------------------- update
    def update(self, inp):
        super().update(inp)
        self.timer += 1
        if inp.pressed('pause'):
            return 'pause'
        if inp.pressed('mute'):
            self.audio.toggle_mute()

        if self.mode == 'play':
            self._update_play(inp)
        elif self.mode == 'dying':
            if self.player.update_death():
                if self.state.lives > 1:
                    self.state.lives -= 1
                    return 'intro'
                self.state.lives -= 1
                self.state.game_over = True
                return 'gameover'
        elif self.mode == 'clearing':
            # m9: self.timer is already incremented once per frame in
            # update() - incrementing it again here made the clear pause
            # 45 frames instead of 90.
            if self.timer >= C.CLEARING_FRAMES:
                # BONUSROUND: on a clear with no live eyeballs on rounds
                # 2/6/10/14 (ROM 0x331E-0x3324: (round-2)&3 == 0) enter the
                # bonus treasure hunt instead of the straight tally.
                if self.state.dice_bonus and \
                        (self.state.round - C.BONUS_ROUND_OFFSET) % \
                        C.BONUS_ROUND_MOD == 0:
                    return 'bonusround'
                if self.state.round % C.BONUS_SCREEN_EVERY == 0:
                    # M4: the ROM shows the bonus tally only every 4th
                    # round (decomp 0x32B8); BonusScene advances the round
                    # on exit, so this path must not.
                    self.state.bonus = BonusTally()
                    self.state.bonus.time = self.hud.timer_units
                    self.state.bonus.enemies = len(self.enemies.groups)
                    return 'bonus'
                # not a bonus round: advance exactly once and go straight to
                # the next round card
                self.state.round += 1
                if self.state.round > C.ROUNDS_MAX:
                    self.state.game_over = True
                    return 'gameover'
                return 'intro'
        elif self.mode == 'timeup':
            if self.timer >= 60:
                if self.state.lives > 1:
                    self.state.lives -= 1
                    return 'intro'
                self.state.lives -= 1
                self.state.game_over = True
                return 'gameover'
        # animation timers advance in update(), not in draw() (a headless run
        # that never draws must not freeze the walk/idle cycle)
        self.player.update_anim()
        self.particles.update()
        return None

    def _update_play(self, inp):
        # the collision tests use the camera value at the START of the frame
        # (the ROM applies the walk displacement to C022 only after the entity
        # dispatcher; measured c5_walkL f532/f533 support timing)
        cam0 = self.cam
        # 1. jump trigger: rising edge of button 1, grounded only (ROM 0x1804
        #    -> 0x1834; state < 9 and object Y == 0x56); the held L/R is
        #    latched for the air direction (ROM 0x1842-0x1850)
        if self.player.want_jump(inp):
            self.player.jump(inp)
        # 2. horizontal walk (the world moves, the player screen X is locked;
        #    ROM 0x1799-0x17F8: a held L/R walks that way on the ground AND in
        #    the air, so a jump drifts at the walk speed for the whole arc;
        #    with no direction held a grounded player stops (0x17FA) while an
        #    airborne one keeps the latched direction (0x17DC-0x17F8) - the
        #    jump momentum (measured e1_release / e2_reverse / e3 / c4_left)
        d = self.player.walk_input(self.level, inp, self.cam,
                                   vscroll=self.player.vscroll)
        self.player.walk_anim_frame = 1 if d else 0
        self.cam = (self.cam + d) % C.MAP_W_PX

        # 3. vertical physics: the jump/fall state machine advances the
        #    vertical camera byte (RAM 0xC023 / VDP reg 9); the sprite never
        #    moves - the WORLD scrolls (see game/player.py)
        if not self.player.update_vertical(self.level, inp, cam0):
            return

        # 3. fire
        fired_this_frame = False
        if self.player.want_fire(inp):
            fired_this_frame = True
            b = self.player.fire(None)
            if b:
                self.bullets.fire(b['x'], b['y'], b['dx'],
                                  wy=b['y'] + self.player.vscroll)
                self.particles.muzzle(b['x'], b['y'])
                self.audio.play_sfx('pickup1')
            # firing cancels the floor-fire idle timer
            self.player.reset_idle_timer()
            self.floor_fire.reset()
        if self.player.fire_cooldown:
            self.player.fire_cooldown -= 1

        # 3b. floor-fire idle timer (ROM 0xC072 = 0x12, 7-frame anim cycle)
        # Only starts when the player is grounded on a 0x83 platform tile and
        # has not moved/jumped/fired.  Once the FIRE phase begins the collapse
        # runs to completion regardless of later input (the ROM's tile clear
        # at 0x3074 is unconditional once triggered).
        player_idle = (self.player.state == self.player.STATE_GROUNDED
                       and d == 0)
        if self.floor_fire.phase == self.floor_fire.PHASE_OFF:
            if player_idle and not fired_this_frame:
                if not self.player.idle_active:
                    # check the tile under the player's feet is 0x83 (platform)
                    feet_row = ((self.player.vscroll + C.PLAYER_SCREEN_Y
                                 + C.PLAYER_FEET_OFF) % C.VSCROLL_WRAP) // C.TILE
                    c0 = (((124 + cam0) % 256) >> 3) % C.MAP_COLS
                    c1 = (((131 + cam0) % 256) >> 3) % C.MAP_COLS
                    for col in (c0, c1):
                        if self.level.tile(col, feet_row) == 0x83:
                            self.player.start_idle_timer()
                            self.floor_fire.start(col, feet_row)
                            break
                else:
                    self.player.idle_tick()
            elif self.player.idle_active:
                self.player.reset_idle_timer()
        elif self.floor_fire.phase == self.floor_fire.PHASE_IDLE:
            if not player_idle:
                # movement/jump cancels the timer before it expires
                self.player.reset_idle_timer()
                self.floor_fire.reset()
            else:
                self.player.idle_tick()
                self.floor_fire.update()

        # 3c. fire / collapse phases (run to completion once triggered)
        elif self.floor_fire.phase in (self.floor_fire.PHASE_FIRE,
                                       self.floor_fire.PHASE_COLLAPSE):
            if self.floor_fire.update():
                if self.floor_fire.igniting:
                    # fire phase started: play ignite SFX
                    self.audio.play_sfx(C.FLOOR_FIRE_SFX_IGNITE)
                elif self.floor_fire.collapsing:
                    # collapse: clear BOTH foot columns (ROM sub_30cbh with
                    # BC=0x0202 walks a 2-cell span) so the existing support
                    # check fails and the real FALL physics takes over.
                    row = self.floor_fire.row
                    for col in (self.floor_fire.col,
                                (self.floor_fire.col + 1) % C.MAP_COLS):
                        if self.level.tile(col, row) == 0x83:
                            self.level.map[row][col] = 0x00
                            self.level.repaint_tile(col, row)
                    self.audio.play_sfx(C.FLOOR_FIRE_SFX_COLLAPSE)
                    self.floor_fire.reset()
                    self.player.reset_idle_timer()

        # 4. bullets
        self.bullets.update()
        # 4b. bullets vs the world tiles - ROM 0x1BB2 (the type-0x0C bullet
        # handler): the bullet's map cell is ((x+cam+2)>>3, (wy+3)>>3) with
        # wy = y+vscroll baked in at the fire frame (sub_0646).  A solid
        # cell kills the bullet (entity type 0x0D, SFX
        # 0x87); a breakable tile additionally takes one of the 3 hits that
        # break it (per-tile counter at map_ptr+0x400 in the ROM = Level.hits,
        # SFX 0x88 per hit / 0x8E when it breaks).
        for b in self.bullets.bullets:
            # ROM sub_0646: col = (x_world + 2) >> 3, row = (y_world + 3) >> 3
            bcol = (int(b.x) + int(self.cam) + 2) // C.TILE % C.MAP_COLS
            brow = (int(b.wy) + 3) // C.TILE % (C.VSCROLL_WRAP // C.TILE)
            if self.level.solid(bcol, brow):
                b.dead = True
                self.audio.play_sfx('0x87')          # ROM 0x1C10: bullet hit
                if self.level.breakable(bcol, brow):
                    if self.level.hit_tile(bcol, brow):
                        self.audio.play_sfx('0x8E')  # ROM 0x1C4D: broken
                    else:
                        self.audio.play_sfx('0x88')  # ROM 0x1C38: hit
                    self.particles.brick(int(b.x) // C.TILE, int(b.y) // C.TILE)
        for b in self.bullets.bullets:
            for e in self.enemies.enemies:
                if e.state != e.ALIVE or not e.active:
                    continue
                ex, ey = e.screen_pos(self.cam, self.player.vscroll)
                if (abs(((b.x - ex + C.MAP_W_PX / 2) % C.MAP_W_PX) -
                        C.MAP_W_PX / 2) < 12 and
                        abs(b.y - ey) < 20):
                    if e.on_shot(b.dx):          # DICE: dir = knock-back (0x1D69)
                        gained, extra = self.state.add_score(C.ENEMY_SHOOT_SCORE)
                        if extra:
                            self.audio.play_sfx('extra_life')
                        self.particles.pop(ex, ey)
                        self.audio.play_sfx('pickup2')
                    b.dead = True
                    break
        self.bullets.bullets = [b for b in self.bullets.bullets
                                if not b.dead]

        # 5. enemies + the shared DICE hatch scheduler (ROM 0x071D/0x079C)
        self.enemies.update(self.level)
        self.dice.update()

        # 6. player vs enemies
        px, py = self.player.x, self.player.y
        for e in self.enemies.enemies:
            ex, ey = e.screen_pos(self.cam, self.player.vscroll)
            if abs(ex - px) < 14 and abs(ey - py) < 22:
                # DICE collect (ROM 0x1E84): touching a shrunk die monster
                # collects it - +200, die counter, scheduler re-arm, timer
                if self.dice.collect(e):
                    gained, extra = self.state.add_score(C.DICE_COLLECT_SCORE)
                    if extra:
                        self.audio.play_sfx('extra_life')
                    self.particles.collect(ex, ey)
                    self.audio.play_sfx('pickup3')
                    continue
                if e.can_collect():
                    e.state = e.COLLECTED
                    gained, extra = self.state.add_score(C.ENEMY_COLLECT_SCORE)
                    if extra:
                        self.audio.play_sfx('extra_life')
                    self.particles.collect(ex, ey)
                    self.audio.play_sfx('pickup3')
                    for g in self.enemies.groups:
                        if g.get('enemy') is e:
                            g['collected'] += 1
                            g['done'] = True
                elif e.is_lethal():
                    self._die()
                    return

        # 7. round clear (ROM 0x071D): every die hatched (pips==0) AND every
        # die-done flag set.  With no eyeball bugs alive the bonus game state
        # is entered (ROM 0x074C), otherwise the round completes.  (A round
        # with no dice at all - e.g. round 97 - falls back to the generic
        # enemy-group placeholder.)
        if self.dice.round_clear() or \
                (not self.dice.dice and self.enemies.round_clear()):
            self.state.dice_bonus = self.dice.bonus_eligible()
            self.mode = 'clearing'
            self.timer = 0
            self.audio.play_sfx('round_clear')
            return
        # 8. timer
        self.hud.tick()
        if self.hud.time_up():
            self.mode = 'timeup'
            self.timer = 0
            self.audio.play_sfx('hurt')

    def _die(self):
        if self.player.hurt():
            self.mode = 'dying'
            self.particles.pop(self.player.x, self.player.y)
            self.audio.play_sfx('death')
            self.particles.shake = 6

    # ---------------------------------------------------------------- draw
    def draw(self, surf):
        bg, spr = self.pal
        ox, oy = self.particles.offset
        # the world blits at (-cam, -vscroll) with wrap on BOTH axes (torus).
        # The level surface is 256x224 (28 rows, the ROM's name table incl.
        # the 4 pre-wrapped rows) and the vertical camera is the ROM's
        # RAM 0xC023 / VDP reg 9 - the sprite stays at screen (120, 86) while
        # the WORLD scrolls (the jump moves the world, not the player).
        x0 = -int(self.cam) % C.MAP_W_PX
        y0 = -(int(self.player.vscroll) % C.VSCROLL_WRAP) + oy
        for dx in (0, -C.MAP_W_PX):
            for dy in (0, C.VSCROLL_WRAP):
                surf.blit(self.level_surface, (x0 + dx + ox, y0 + dy))
        # floor-fire overlay (drawn on top of the level surface, below entities)
        if self.floor_fire.phase == self.floor_fire.PHASE_FIRE:
            fire_tile = self._fire_tile_a if self.floor_fire.fire_frame() == 0 \
                else self._fire_tile_b
            # The fire burns across BOTH foot columns at the player's feet
            # (screen X 120..135, feet screen Y 112).  The player screen X is
            # locked at 120, so the tile columns are 15 and 16.
            fire_y = (C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF) // C.TILE * C.TILE
            for fire_x in (C.PLAYER_SCREEN_X,
                           C.PLAYER_SCREEN_X + C.TILE):
                surf.blit(fire_tile, (fire_x, fire_y))

        # entities & player
        self.enemies.draw(surf, self.cam, spr, self.player.vscroll)
        if self.mode != 'dying' or self.player.state == self.player.STATE_FLOAT:
            self.player.draw(surf, spr)
        self.bullets.draw(surf, spr)
        self.particles.draw(surf)
        # HUD + TIME bar
        self.hud.draw(surf, self.pal)
        self.hud.draw_time(surf, spr)
