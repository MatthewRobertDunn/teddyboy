"""Gameplay scene: the scrolling torus world, player, enemies, bullets, HUD.

Frame order mirrors the ROM's VBlank flow (0x00FE):
    input -> camera scroll -> player update (floor fire, ROM sub_2FA7h) ->
    player physics -> entities -> bullets -> collisions -> particles ->
    HUD/timer -> render
"""

import game.constants as C
from game import atlas
from game.level import Level
from game.player import Player
from game.enemy import EnemyManager, hits_player, touches_player_collect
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
        # gameplay paints from the ROM's boot pattern set (the default bank):
        # tiles 352-375 are not referenced by any round's nametable data, and
        # the bonus-round reload must never leak into the playfield.
        self.level = Level(number, bg_bank=atlas.BG_BANK_DEFAULT)
        self.pal = atlas.gameplay_palette(self.level.backdrop_color)
        self.level_surface = self.level.build_surface(self.pal[0])
        self.player.reset(86, facing_left=True)
        self.enemies = EnemyManager(self.level)
        # ---- DICE hook (game/dice.py) -------------------------------------
        # Entity types 0-6 are dice: DiceManager stamps their 3x3 blocks
        # (block_bytes + face tiles), runs the shared hatch scheduler and owns
        # the hatch/shrink/eyeball lifecycle.  Types 7-15 are invalid shipped
        # data (the 7-entry ENTITY_TYPE_TABLE reads past its end); EnemyManager
        # skips them, so it only ever holds the dice blocks (which the dice
        # manager also owns) - the hatched monsters live in this same list.
        self.dice = DiceManager(self.level, self.level_surface, self.pal[0],
                                self.enemies)
        # ---------------------------------------------------------------------
        self.bullets = BulletManager()
        self.hud = Hud(self.state)
        self.hud.timer_frames = C.TIMER_START_UNITS * 256
        # EYEBALL timer bite (ROM 0x149B called from the type-0x18 handler
        # 0x2E82): the dice manager needs the HUD to remove a bar pixel, and
        # the camera/vscroll to derive the spawn fly-away velocity (0x2D20).
        self.dice.hud = self.hud
        self.cam = 0
        self.dice.cam = self.cam
        self.dice.vscroll = self.player.vscroll
        self.mode = 'play'
        self.timer = 0
        self.particles = Particles()
        # ROM round start (0x0EA0-0x0EA3) copies C00F into C070, i.e. the
        # player enters the entry-countdown state as soon as the round loads.
        self.floor_fire.start(self.cam)
        # new round: re-arm the one-shot extra-life flag (ROM round_flags)
        self.state.scorer.begin_round()

    # ------------------------------------------------------- floor-fire
    # ROM 0x2FB9 (entry countdown) -> 0x302C (idle/fire) -> 0x3065 (tick) ->
    # 0x3074 (tile clear).  The fire is not a map tile: PLAYER_DRAW 0x303E
    # rewrites THREE nametable cells (0xC074..+2) with tile 0x0E/0x0F, which
    # is the red/yellow puff art (nametable 0x10E/0x10F) already in
    # assets/bg_patterns.json.  The engine paints the same tiles onto the
    # world surface at (col*8, row*8); the collapse repaints the cells from
    # the map through Level.fire_clear_cell().

    def _floor_fire_cell(self, cam):
        """Map (col, row) the fire starts at (ROM 0xC074), or None.

        ROM 0x2FD2-0x3010: starting at the feet cell the ROM walks DOWN the
        playfield for 28 rows, testing two cells per row (the feet column and
        the one to its right), and stops on the first tile with bit 7 set
        whose value is below 0x84 - that is 0x80, 0x81, 0x82 or 0x83.  Walls
        are therefore valid fire targets exactly like platforms: the traced
        second fire on round-1 row 20 ignites the 0x80 wall top
        (C074 = 0xCA8E at f1071).  The stored cell is the found cell - 1
        (0x3011-0x301D)."""
        p = self.player
        # sub_0630h is called with DE = 0x727C: E = 124 (screen X), D = 114
        # (screen Y, 2 px below the 112 px feet used by the collision test).
        start_row = ((p.vscroll + C.FLOOR_FIRE_SCAN_Y)
                     % C.VSCROLL_WRAP) // C.TILE
        # sub_0630 does `ld hl,(0xC022) ... sub l`: the ROM column is
        # ((E - C022) mod 256) >> 3.  The engine's camera is m = -C022 (RAM
        # 0xC024, see Player.walk_col), so that is ((124 + m) mod 256) >> 3 -
        # the same plus sign the vertical collision uses.  MEASURED with a
        # camera poke on the round-1 countdown (the countdown keeps running
        # for moves under the 0x2FC0 reset threshold): C022 0xF0 (m 16) ->
        # C074 = 0xCA10 (col 16), C022 0x08 (m 248, wrapped) -> 0xCA0D
        # (col 13), C022 0x9C (m 100) -> 0xCA1B (col 27); the minus form
        # would have given cols 12 / 15 / 2.
        start_col = (((C.FLOOR_FIRE_SCAN_X + cam) & 0xFF)
                     >> 3) % C.MAP_COLS
        for i in range(C.MAP_ROWS):
            row = (start_row + i) % C.MAP_ROWS
            for dc in (0, 1):
                col = (start_col + dc) % C.MAP_COLS
                t = self.level.eff_tile(col, row)
                if 0x80 <= t <= C.FLOOR_FIRE_MAX_TILE:
                    return ((col - 1) % C.MAP_COLS, row)
        return None

    def _paint_fire(self):
        """Draw the current fire tile on the 3 cells, or repaint them from the
        map when the fire has stopped.

        The ROM never clears the fire tiles itself: PLAYER_DRAW keeps
        overwriting the 3 name-table cells every 7 frames and the collapse's
        block redraw (sub_30CB) is what puts the map tiles back, one cell per
        frame.  This mirrors that: the painted tiles are only replaced by
        Level.paint_cell() from the collapse, so a fire that ends without a
        collapse still needs the explicit repaint here."""
        ff = self.floor_fire
        tile = ff.fire_tile()
        for col, row in ff.cells():
            if tile is None:
                self.level.repaint_tile(col, row)
            else:
                self.level_surface.blit(
                    atlas.bg_tile(tile, self.pal[0],
                                  bank=atlas.BG_BANK_DEFAULT),
                    (col * C.TILE, row * C.TILE))

    def _update_floor_fire(self, cam):
        """Advance the floor-fire state machine one frame and apply its
        rendering / map changes.  Called BEFORE the vertical physics so the
        tile clear and the support loss land on the same frame (ROM f812-f814
        clears the 3 cells and the player falls on the last one).

        ``cam`` is the horizontal camera byte at the START of the frame: the
        ROM's state-1 handler runs before the walk applies its displacement
        (measured in /tmp/ff_walk: at f513 C073 is set to 239, the f512
        camera, while the frame ends at 238).
        """
        ff = self.floor_fire
        if ff.phase == ff.PHASE_OFF:
            return
        ev = ff.update(cam)
        if ev == ff.EV_SCAN:
            # 0x301D: aim at the scanned cell and enter state 2.  No tile is
            # drawn on this frame (the state-2 handler only runs from the
            # next frame on - measured: C074 set at f691, first fire tile
            # f692).  No target under the feet -> the countdown just
            # restarts, the state is kept.
            cell = self._floor_fire_cell(cam)
            if cell is not None:
                ff.set_cell(*cell)
        elif ev == ff.EV_TILE:
            self._paint_fire()
        elif ev == ff.EV_CLEAR:
            col, row = ff.collapse_cell()
            self.level.fire_clear_cell(col, row)
        elif ev == ff.EV_DONE:
            # the collapse repainted the fire cells from the map already
            pass

    # -------------------------------------------------------------- update
    def update(self, inp):
        if inp.pressed('pause'):
            return 'pause'
        if inp.pressed('mute'):
            self.audio.toggle_mute()
        super().update(inp)
        self.timer += 1

        if self.mode == 'play':
            self._update_play(inp)
        elif self.mode == 'dying':
            if self.player.update_death():
                # the death animation has finished: charge the life and either
                # restart the round or end the run.  state.lose_life() is the
                # one place the counter drops (and honours --infinite-lives).
                if self.state.lose_life():
                    self.state.game_over = True
                    return 'gameover'
                return 'intro'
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
                # same life accounting as a death (ROM time-up -> card)
                if self.state.lose_life():
                    self.state.game_over = True
                    return 'gameover'
                return 'intro'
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

        # 3. floor-fire (ROM 0x2FB9 entry -> 0x302C idle/fire -> 0x3065 tick
        #    -> 0x3074 tile clear).  It runs BEFORE the vertical physics so the
        #    collapse's tile clear and the support loss land on the same frame
        #    (ROM f812-f814 clears the 3 cells and the player falls on the last
        #    one).  The state-1 countdown runs whatever the player does - a
        #    standing jump or a shot does not touch it, only a >= 16 px camera
        #    move does (measured /tmp/ff_fire f501-f547 and /tmp/ff_jump
        #    f500-f506: C072 keeps counting and the fire still starts at
        #    f691) - and once the idle state is entered the ROM handler never
        #    reads the pad, so input does NOT cancel the fire either.
        self._update_floor_fire(cam0)

        # 4. vertical physics: the jump/fall state machine advances the
        #    vertical camera byte (RAM 0xC023 / VDP reg 9); the sprite never
        #    moves - the WORLD scrolls (see game/player.py)
        if not self.player.update_vertical(self.level, inp, cam0):
            return

        # 5. fire
        if self.player.want_fire(inp):
            b = self.player.fire(None)
            if b:
                self.bullets.fire(b['x'], b['y'], b['dx'],
                                  wy=b['y'] + self.player.vscroll)
                self.particles.muzzle(b['x'], b['y'])
                self.audio.play_sfx('pickup1')
        if self.player.fire_cooldown:
            self.player.fire_cooldown -= 1

        # 6. bullets
        self.bullets.update()
        # 6b. bullets vs the world tiles - ROM 0x1BB2 (the type-0x0C bullet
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

        # 7. enemies + the shared DICE hatch scheduler (ROM 0x071D/0x079C)
        # The dice manager needs THIS frame's screen mapping BEFORE the entity
        # update: the shrunk -> eyeball switch (ROM 0x1EC4) happens inside
        # DiceMonster.update() and its phase/fly-away velocity (ROM 0x2D20 /
        # 0x2D3D) is read from the object's SAT bytes, i.e. from the camera and
        # vscroll the sprite writer used for this frame.  The same pair feeds
        # the TIME-bar bite (ROM 0x149B).  (It used to be refreshed only after
        # the entity update, so the spawn frame saw the previous frame's pair.)
        self.dice.cam = self.cam
        self.dice.vscroll = self.player.vscroll
        self.enemies.cam = self.cam
        self.enemies.update(self.level)
        self.dice.update()

        # 8. player vs enemies
        # Both contact decisions are the ROM's own windowed tests on the
        # object's shadow-SAT bytes - NOT centred boxes around the player
        # (whose sprite is pinned at screen (120, 86), so the ROM's windows
        # are absolute):
        #   kill    sub_066B (0x066B): SAT X in [0x73, 0x7D), SAT Y < 0x63,
        #           SAT Y + (ix+0x1C) >= 0x5F          -> game state 5 (death)
        #   collect sub_06FD (0x06FD): SAT X in [0x75, 0x83), SAT Y < 0x6E,
        #           SAT Y + (ix+0x1C) >= 0x5A          -> SHRINK_COLLECT 0x1E84
        # (ix+0x1C) is the object's BODY_H (see game.enemy.hits_player /
        # touches_player_collect).  The height term is what keeps a player
        # jumping beneath a platform safe from an enemy standing on it: the
        # head probe (0x1ADC-0x1B0E, cell offset 0x5E = the row containing
        # screen y 94) stops the ascent with the platform's top row at screen
        # 94 at the deepest, so the enemy's bottom row is at most 93 < 95.
        for e in self.enemies.enemies:
            ex, ey = e.screen_pos(self.cam, self.player.vscroll)
            if e.is_lethal() and hits_player(ex, ey, e.body_h):
                self._die()
                return
            if e.can_collect() and touches_player_collect(ex, ey, e.body_h):
                # DICE collect (ROM 0x1E84): touching a shrunk die monster
                # collects it - +200, die counter, scheduler re-arm, timer
                if self.dice.collect(e):
                    gained, extra = self.state.add_score(C.DICE_COLLECT_SCORE)
                    if extra:
                        self.audio.play_sfx('extra_life')
                    self.particles.collect(ex, ey)
                    self.audio.play_sfx('pickup3')
                    continue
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

        # 9. round clear (ROM 0x071D): every die hatched (pips==0) AND every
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
        # 10. timer
        self.hud.tick()
        if self.hud.time_up():
            self.mode = 'timeup'
            self.timer = 0
            self.audio.play_sfx('hurt')

    def _die(self):
        if self.player.hurt():
            self.mode = 'dying'
            # ROM death handlers (0x31CC/0x32BE/0x3FA6) zero C070: the
            # floor-fire state machine stops until the round reloads.
            self.floor_fire.reset()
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
        # The fire tiles are painted directly onto level_surface by
        # _paint_fire() (world space), so no per-frame overlay is needed.

        # entities & player
        self.enemies.draw(surf, self.cam, spr, self.player.vscroll)
        if self.mode != 'dying' or self.player.state == self.player.STATE_FLOAT:
            self.player.draw(surf, spr)
        self.bullets.draw(surf, spr)
        self.particles.draw(surf)
        # HUD + TIME bar
        self.hud.draw(surf, self.pal)
        self.hud.draw_time(surf, spr)
