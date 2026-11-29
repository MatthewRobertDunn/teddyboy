"""Enemies.

The real behaviour table (types, patrol rules, per-type speeds) is still being
extracted by another agent; until it lands this module implements the
documented, observable behaviour and is structured so the table can replace it:

  * spawn from the per-round entity list (types 0-15, position col/row),
  * walk on platforms / patrol between walls, ~1 px/frame (bounded patrol was
    observed: "walkers ~1px/frame with bounded patrol; one moved vertically
    at 8px/frame"),
  * shot -> shrink state -> collectible; touching a shrunk enemy collects it
    (arcade rule, decomp 0x1DC6: progress at 0xCB83+16k vs required
    0xCB89+16k, completion flag 0xCB8A),
  * touching an unshrunk enemy kills the player.

Placeholder flags are marked PLACEHOLDER: below.  Enemy groups (per round)
track collected/required counts so the round-clear rule in play.py matches
ROM 0x071D.
"""
import game.constants as C
from game import atlas


class Enemy:
    ALIVE, SHRUNK, COLLECTED, DYING = 0, 1, 2, 3
    # ROM state 11 = jumping, state 10 = post-jump grounded (see constants)
    JUMP = 11
    JUMP_LAND = 10

    def __init__(self, etype, col, row, variant=0):
        self.type = etype
        self.variant = variant
        # world position (px).  wx wraps at 256 (the horizontal torus); wy is
        # the name-table Y and wraps at 224 (the vertical torus, 28 rows) -
        # spawn rows 24-27 are the ROM's pre-wrapped band.
        self.col = col % C.MAP_COLS          # spawn cell (for the 3x3 block)
        self.row = row % (C.VSCROLL_WRAP // C.TILE)
        self.has_block = etype <= 6           # types 0-6 place a BG block
        self.wx = col * C.TILE
        self.wy = (row % (C.VSCROLL_WRAP // C.TILE)) * C.TILE
        self.state = self.ALIVE
        self.dir = -1 if variant % 2 else 1          # PLACEHOLDER: start dir
        self.anim = 0
        self.timer = 0
        self.speed = C.ENEMY_SPEED                    # PLACEHOLDER
        self.vertical = (etype == 15)                 # PLACEHOLDER: one enemy
        self.vspeed = 8.0 / 60                        # observed 8 px/frame
        self.hatch_delay = 16 + (etype % 4) * 8       # PLACEHOLDER: measured 16-32 f in round 1
        self.hatch_timer = self.hatch_delay           # (was 0: enemies hatched on frame 1)
        self.active = False
        # ENEMYPHYS: shrink physics state (ROM 0x1D69/0x1DC6/0x1EF4)
        self._shrink_vx = 0.0          # horizontal velocity (px/frame, float)
        self._shrink_vy_acc = 0       # vertical accumulator (8.8 fixed-point int)
        self._shrink_on_ground = False
        # ENEMY JUMP: normal-locomotion jump state (ROM 0x1B56/0x1B3B/0x2020)
        self._jump_vx = 0.0            # horizontal velocity during jump (px/f)
        self._jump_vy_acc = 0          # vertical accumulator (8.8 signed int)
        self._jump_on_ground = False
        self._blocked_frames = 0       # consecutive frames stuck (jump trigger)

    # ------------------------------------------------------------- geometry
    @property
    def rect(self):
        return (self.wx, self.wy, C.PLAYER_W, C.PLAYER_H)

    def screen_pos(self, cam, vscroll=C.VSCROLL_Y):
        x = int(self.wx - cam) % C.MAP_W_PX
        # vertical: the name table is 28 rows (224 px) and vscroll is the
        # ROM's RAM 0xC023 - the world scrolls under a fixed screen window
        y = (int(self.wy) - vscroll) % C.VSCROLL_WRAP
        return x, y

    # -------------------------------------------------------------- update
    def update(self, level):
        self.timer += 1
        if not self.active:
            self.hatch_timer -= 1
            if self.hatch_timer <= 0:
                self.active = True
                # NOTE: the 3x3 BG block (the dice cube) is NOT cleared here.
                # It used to call level.redraw_rect(col, row, 3, 3), which
                # repainted the nine cells from the bare map byte and so wiped
                # the dice faces *and* the platform edge tiles around them for
                # good (the world surface is only rebuilt on a round reload).
                # The ROM keeps the block on screen for the whole dice-roll
                # animation (verified in d_play: the dice at (6,4) are still
                # there at frame 720, ~150 frames into play) and re-draws it
                # column by column as the world scrolls.
            return
        if self.state == self.DYING:
            if self.timer - self.dying_start >= C.ENEMY_SHRINK_FRAMES:
                self.state = self.SHRUNK
            return
        if self.state == self.SHRUNK:
            # ENEMYPHYS: bounce physics (ROM 0x1DC6/0x1EF4)
            self._update_shrunk(level)
            return
        # ENEMY JUMP: state 11 = airborne, state 10 = post-jump grounded
        if self.state == self.JUMP:
            self._update_jump(level)
            return
        if self.state == self.JUMP_LAND:
            self._update_jump_land(level)
            return
        # patrol AI ------------------------------------------------------
        if self.vertical:                              # PLACEHOLDER
            self.wy += self.vspeed * self.dir
            r = (self.wy // C.TILE) % C.MAP_ROWS
            c = int(self.wx) // C.TILE % C.MAP_COLS
            if level.solid(c, int((self.wy + (24 if self.dir > 0 else -2)) //
                                  C.TILE % C.MAP_ROWS)):
                self.dir = -self.dir
            return
        rows = [r % C.MAP_ROWS for r in
                range(int(self.wy) // C.TILE, int(self.wy) // C.TILE + 3)]
        c0 = int(self.wx) // C.TILE % C.MAP_COLS
        # support under the feet (stay on platforms).  wy/wx are WORLD
        # coordinates, so the foot row is computed without any extra scroll
        # offset (adding VSCROLL_Y here put the support row 2 rows too low
        # and glued enemies to platforms they had already fallen past).
        foot = (int(self.wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS

        def _wall_at(wx, dir):
            lead = int(wx + self.speed * dir +
                       (C.PLAYER_W if dir > 0 else 0))
            col = lead // C.TILE % C.MAP_COLS
            return (any(level.solid(col, r) for r in rows), col)

        wall, col = _wall_at(self.wx, self.dir)
        if wall:
            # turn around and try the OTHER side before giving up: flipping
            # the direction without re-testing froze enemies that had a
            # solid tile on both sides (they flipped every frame, never moved)
            self.dir = -self.dir
            wall, col = _wall_at(self.wx, self.dir)
            if not wall:
                self.wx = (self.wx + self.speed * self.dir) % C.MAP_W_PX
                self._blocked_frames = 0
            else:
                # still blocked on both sides → count frames, jump when
                # the ROM's threshold is reached (measured 12 f at f1055)
                self._blocked_frames += 1
                if self._blocked_frames >= C.ENEMY_JUMP_BLOCK_FRAMES:
                    # ROM 0x1B56: initiate jump
                    self.state = self.JUMP
                    self._jump_vx = -self.speed if self.dir > 0 else self.speed
                    self._jump_vy_acc = C.ENEMY_JUMP_VY_8_8 & 0xFFFF
                    self._jump_on_ground = False
                    self._blocked_frames = 0
                    return
        else:
            self.wx = (self.wx + self.speed * self.dir) % C.MAP_W_PX
            self._blocked_frames = 0
        # gravity: unsupported enemies fall (PLACEHOLDER - the real per-type
        # table may keep some types glued to their platform).  The support
        # range spans the whole body, sorted so it is never empty when the
        # enemy moves left (range(c0, col+1) was empty for col < c0, which
        # made left-walkers fall through platforms at tile crossings).
        c0 = int(self.wx) // C.TILE % C.MAP_COLS
        lo, hi = sorted((c0, col))
        if not any(level.solid(c, foot) for c in range(lo, hi + 1)):
            self.wy = (self.wy + C.ENEMY_FALL_SPEED_4_4 / 16.0) % C.VSCROLL_WRAP
        self.anim += 1

    # -------------------------------------------------------- ENEMY JUMP (ROM 0x1B56)
    def _jump_ground_solid(self, level, wx, wy):
        """Ground support under the enemy's feet (row BELOW the body)."""
        foot = (int(wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS
        c0 = int(wx) // C.TILE % C.MAP_COLS
        c1 = (int(wx) + C.PLAYER_W - 1) // C.TILE % C.MAP_COLS
        return any(level.solid(c, foot) for c in (c0, c1))

    def _jump_wall_hit(self, level, wx, vx):
        """Side-wall test at the leading edge of the enemy body."""
        rows = [r % C.MAP_ROWS for r in
                range(int(self.wy) // C.TILE, int(self.wy) // C.TILE + 3)]
        lead = int(wx + (C.PLAYER_W if vx > 0 else -1))
        col = lead // C.TILE % C.MAP_COLS
        return any(level.solid(col, r) for r in rows)

    def _update_jump(self, level):
        """Enemy jump arc (ROM 0x1B56 → 0x1B3B → 0x2020).

        Init (state 5 → 11): vy_acc = 0xFE80 (-1.5 px/f), vx = ±1 px/f.
        Per frame: vy_acc += 0x20 (gravity), integrate vy, check ground.
        On landing: state → 10 (JUMP_LAND), vy_acc = 0x02E0 (impact).
        After 1-2 frames on ground: state → 5 (walking).
        """
        # --- vertical: gravity → integrate → collide -------------------
        acc = self._jump_vy_acc if self._jump_vy_acc < 0x8000 \
            else self._jump_vy_acc - 0x10000          # signed 8.8
        vy = acc / 256.0 + C.ENEMY_JUMP_GRAVITY_8_8 / 256.0

        if vy > 0:                                      # falling
            foot = (int(self.wy) + C.PLAYER_COLLISION_H + int(vy)) // C.TILE % C.MAP_ROWS
            c0 = int(self.wx) // C.TILE % C.MAP_COLS
            c1 = (int(self.wx) + C.PLAYER_W - 1) // C.TILE % C.MAP_COLS
            if any(level.solid(c, foot) for c in (c0, c1)):
                # land: snap feet onto the platform top
                self.wy = float((foot * C.TILE - C.PLAYER_COLLISION_H) % C.VSCROLL_WRAP)
                self.state = self.JUMP_LAND
                self._jump_vy_acc = C.ENEMY_JUMP_LANDING_VY_8_8 & 0xFFFF
                self._jump_on_ground = True
                return
            else:
                self._jump_on_ground = False
                self.wy = (self.wy + vy) % C.VSCROLL_WRAP
                self._jump_vy_acc = int(round(vy * 256)) & 0xFFFF
        elif vy < 0:                                    # rising
            head = (int(self.wy) + int(vy)) // C.TILE % C.MAP_ROWS
            c0 = int(self.wx) // C.TILE % C.MAP_COLS
            c1 = (int(self.wx) + C.PLAYER_W - 1) // C.TILE % C.MAP_COLS
            if any(level.solid(c, head) for c in (c0, c1)):
                # ceiling bump: stop, fall back
                self.wy = float((head + 1) * C.TILE % C.VSCROLL_WRAP)
                vy = 0.0
                self._jump_vy_acc = 0
            else:
                self._jump_on_ground = False
                self.wy = (self.wy + vy) % C.VSCROLL_WRAP
                self._jump_vy_acc = int(round(vy * 256)) & 0xFFFF
        else:                                           # apex / zero vy
            if self._jump_ground_solid(level, self.wx, self.wy):
                self.state = self.JUMP_LAND
                self._jump_vy_acc = C.ENEMY_JUMP_LANDING_VY_8_8 & 0xFFFF
                self._jump_on_ground = True
                return
            self._jump_on_ground = False
            self._jump_vy_acc = (self._jump_vy_acc + C.ENEMY_JUMP_GRAVITY_8_8) & 0xFFFF

        # --- horizontal: slide, wall stop -------------------------------
        if self._jump_vx:
            new_wx = (self.wx + self._jump_vx) % C.MAP_W_PX
            if self._jump_wall_hit(level, new_wx, self._jump_vx):
                self._jump_vx = 0.0                # stop at wall (ROM: no bounce)
            else:
                self.wx = new_wx

    def _update_jump_land(self, level):
        """Post-jump grounded state (ROM 0x1B3B): absorb impact, resume walk."""
        self._jump_on_ground = True
        # the impact vy (0x02E0) is absorbed immediately; the enemy stands
        self._jump_vy_acc = 0
        self._jump_vx = 0.0
        # transition back to walking after one frame on the ground
        self.state = self.ALIVE
        self._blocked_frames = 0

    # ------------------------------------------------------------- ENEMYPHYS
    def _shrink_body_rect(self):
        """The 8x8 shrunk blob's world rect inside the 16x24 record frame.

        The draw call centres the blob at (+4, +9) (see draw()); the ROM
        probes the same 8x8 body for an 8x8 object record (+0x1A = 1,
        +0x1C = 9, +0x1E = 6, ROM 0x1D94).
        """
        return (self.wx + C.SHRUNK_BODY_X_OFF,
                self.wy + C.SHRUNK_BODY_Y_OFF,
                C.SHRUNK_BODY_W, C.SHRUNK_BODY_H)

    def _shrink_wall_hit(self, level, wx, wy, vx):
        """Genuine side-wall test for the shrunk blob (ROM 0x1F89-0x1FC1).

        The ROM walks the object's BODY rows (sprite height in tiles,
        starting at the row the blob occupies - 0x1F8A/0x1F93 load the row
        offsets, 0x1FAB loops `+0x0F` rows) at the LEADING horizontal edge
        (left probe X-1, right probe X+8, ROM 0x1F97-0x1FA2).  The floor row
        below the feet is never probed here - it belongs to the vertical
        ground test (0x1FCC).  Probing the floor row here instead (the old
        bug) made the test true every frame on the ground, so vx flipped
        sign each frame and the monster froze in place.
        """
        bx, by, bw, bh = (wx + C.SHRUNK_BODY_X_OFF, wy + C.SHRUNK_BODY_Y_OFF,
                          C.SHRUNK_BODY_W, C.SHRUNK_BODY_H)
        lead = int(bx - 1) if vx < 0 else int(bx + bw)
        col = lead // C.TILE % C.MAP_COLS
        rows = sorted({int(by) // C.TILE,
                       (int(by) + bh - 1) // C.TILE})
        return any(level.solid(col, r) for r in rows)

    def _shrink_ground_solid(self, level, wx, wy):
        """Ground support under the blob's feet (row BELOW the body)."""
        bx, by = (wx + C.SHRUNK_BODY_X_OFF, wy + C.SHRUNK_BODY_Y_OFF)
        row = (int(by) + C.SHRUNK_BODY_H) // C.TILE
        return any(level.solid(c, row) for c in
                   (int(bx) // C.TILE % C.MAP_COLS,
                    (int(bx) + C.SHRUNK_BODY_W - 1) // C.TILE % C.MAP_COLS))

    def _update_shrunk(self, level):
        """Shrunk-enemy bounce physics.

        ROM 0x1DC6 -> 0x1EF4 -> 0x1DE5/0x1E57, verified frame-by-frame
        against the emulator trace /workspace/dice/dyn/shoot2 (object k10,
        shot at f1311):
          * knock-up on the shot: vy = 0xFD80 (-2.5 px/f, ROM 0x1D94);
          * gravity: the 8.8 accumulator gains 0x30 per frame (ROM 0x1F0A),
            falling speed capped at 0x0500 = 5 px/f (ROM 0x1F17);
          * ground hit (probe the row BELOW the feet, ROM 0x1FCC): the
            impact velocity is negated - the monster bounces (emulator:
            f1340 vy=0260 -> f1350 vy=FEC8 = -0x260 exactly);
          * the bounce decays 3/4 per frame (ROM 0x1E50 damping); below
            0.5 px/f (ROM 0x1E29, 0x80) it becomes rest instead of the
            ROM's sub-pixel micro-jitter;
          * horizontal: vx slides freely in the air and decays 3/4 per
            frame only while resting on the ground (emulator: vx=0200 for
            the whole f1311-f1345 flight, decaying from f1345);
          * walls: only a genuine side wall (body rows at the leading edge,
            ROM 0x1F89-0x1FC1 + negate at 0x1E57) reverses vx - never the
            floor row.
        """
        # --- vertical: gravity -> integrate -> collide -------------------
        acc = self._shrink_vy_acc if self._shrink_vy_acc < 0x8000 \
            else self._shrink_vy_acc - 0x10000          # signed 8.8
        vy = acc / 256.0 + C.SHRUNK_GRAVITY_8_8 / 256.0
        cap = C.SHRUNK_TERMINAL_VY_8_8 / 256.0
        if vy > cap:                                    # falling cap only
            vy = cap
        ground_contact = False                          # friction trigger

        if vy > 0:                                      # falling
            bx, by, _, bh = self._shrink_body_rect()
            new_bottom = by + bh + vy                   # bottom edge next frame
            foot_row = int(new_bottom) // C.TILE % C.MAP_ROWS
            if self._shrink_ground_solid(level, self.wx, self.wy + vy):
                # land: snap the blob's bottom onto the platform top
                self.wy = (foot_row * C.TILE - C.SHRUNK_BODY_Y_OFF
                           - C.SHRUNK_BODY_H) % C.VSCROLL_WRAP
                # ROM 0x1FFC negates the impact velocity; the settle path
                # (ROM 0x1E50, 3/4 per frame) decays it - applied here at the
                # bounce so the arcs shrink and rest is guaranteed on flat
                # ground too (the pure negate oscillates forever)
                vy = -vy * C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
                if -vy < C.SHRUNK_SETTLE_VY_8_8 / 256.0:
                    vy = 0.0                            # rest, no jitter
                self._shrink_vy_acc = int(round(vy * 256)) & 0xFFFF
                self._shrink_on_ground = vy == 0.0
                ground_contact = True
            else:
                self._shrink_on_ground = False
                self.wy = (self.wy + vy) % C.VSCROLL_WRAP
                self._shrink_vy_acc = int(round(vy * 256)) & 0xFFFF
        elif vy < 0:                                    # rising (knock-up)
            bx, by, _, _ = self._shrink_body_rect()
            new_top = by + vy
            head_row = int(new_top) // C.TILE % C.MAP_ROWS
            blocked = any(level.solid(c, head_row) for c in
                          (int(bx) // C.TILE % C.MAP_COLS,
                           (int(bx) + C.SHRUNK_BODY_W - 1) // C.TILE
                           % C.MAP_COLS))
            if blocked:                                 # ROM 0x1F7E/0x1F80
                # park the blob's top just below the solid tile
                self.wy = ((head_row + 1) * C.TILE
                           - C.SHRUNK_BODY_Y_OFF) % C.VSCROLL_WRAP
                vy = 0.0                                # stop, no bounce
                self._shrink_vy_acc = 0
            else:
                self._shrink_on_ground = False
                self.wy = (self.wy + vy) % C.VSCROLL_WRAP
                self._shrink_vy_acc = int(round(vy * 256)) & 0xFFFF
        else:                                           # settled
            if self._shrink_ground_solid(level, self.wx, self.wy):
                ground_contact = True                   # resting on support
            else:
                # the platform vanished under the blob -> fall again
                self._shrink_on_ground = False
                self._shrink_vy_acc = 0

        # --- horizontal: slide, wall bounce, friction --------------------
        if ground_contact or self._shrink_on_ground:
            # friction every frame in contact with the ground (ROM 0x1E50,
            # settle path; emulator shoot2: vx=0200 while airborne, decaying
            # from the first ground contact at f1345)
            self._shrink_vx *= C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
            if abs(self._shrink_vx) * 256.0 <= C.SHRUNK_REST_VX_THRESH_8_8:
                self._shrink_vx = 0.0                   # full rest
        if self._shrink_vx:
            new_wx = (self.wx + self._shrink_vx) % C.MAP_W_PX
            if self._shrink_wall_hit(level, new_wx, self.wy,
                                     self._shrink_vx):
                # genuine side wall: negate vx and flip facing (ROM 0x1E57,
                # 0x1E6C); do not move into the wall this frame
                self._shrink_vx = -self._shrink_vx
                self.dir = -self.dir
            else:
                self.wx = new_wx

        if self._shrink_on_ground and self._shrink_vx == 0.0:
            self._shrink_vy_acc = 0                     # stay pinned

    # -------------------------------------------------------------- update
    def on_shot(self, shot_dir=None):
        """Bullet hit: start shrinking (arcade: shoot -> shrink -> collect).

        ``shot_dir`` (optional, supplied by scenes/play.py from the bullet's
        dx) is used by the dice monsters (game/dice.py) for the knock-back
        direction (ROM 0x1D69 +-0x200); the plain Enemy ignores it."""
        if self.state != self.ALIVE:
            return False
        self.state = self.DYING
        self.dying_start = self.timer
        # ENEMYPHYS: initialise shrink bounce physics (ROM 0x1D69 shot handler
        # sets vx = +-0x200; 0x1D94 adds the knock-up vy = 0xFD80 = -2.5 px/f)
        d = 1 if shot_dir is None or shot_dir > 0 else -1
        self._shrink_vx = (C.SHRUNK_VX_INIT_8_8 / 256.0) * d
        self._shrink_vy_acc = C.SHRUNK_KNOCKUP_VY_8_8 & 0xFFFF
        self._shrink_on_ground = False
        return True

    def can_collect(self):
        return self.state in (self.SHRUNK, self.DYING)

    def is_lethal(self):
        return self.state == self.ALIVE and self.active

    # ---------------------------------------------------------------- draw
    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        if self.state == self.COLLECTED:
            return
        x, y = self.screen_pos(cam, vscroll)
        if self.state in (self.DYING, self.SHRUNK):
            # shrink: draw the small collectible sprite (pattern 20 = small
            # effect sprite; PLACEHOLDER until the shrink art is confirmed)
            img = atlas.sprite_pattern(20, spr_pal)
            surf.blit(img, (x + 4, y + 9))     # +1: SMS sprite Y rule
            return
        # walker art is composed straight from the ROM sprite patterns
        # (68-79); the framebuffer-extracted PNGs were cropped wrong
        pats = C.ENEMY_WALK_A if (self.anim // 8) % 2 == 0 else C.ENEMY_WALK_B
        img = atlas.sprite_block(pats, spr_pal, flip=self.dir < 0)
        surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule


class EnemyManager:
    """Spawns and tracks enemies; per-group progress for the round-clear rule.

    ROM 0x071D: records at 0xCB82, per-group collected count 0xCB83+16k,
    required count 0xCB89+16k, completion flag 0xCB8A+16k.  A round is clear
    when every group is collected AND every flag is set.  PLACEHOLDER: one
    group per entity until the real group table arrives.
    """

    def __init__(self, level):
        self.enemies = []
        self.groups = []          # list of dicts {required, collected, done}
        for e in level.entities:
            t, col, row = e['type'], e['col'], e['row']
            # types 0-6 place a 3x3 BG block that hatches one walker; types
            # 7-15 are direct sprite enemies.  Both are one group per entity
            # until the real group table arrives (ROM 0x071D).
            n = self.spawn(t, col, row, variant=len(self.enemies))
            self.groups.append({'required': 1, 'collected': 0,
                                'done': False, 'enemy': n})

    def spawn(self, etype, col, row, variant=0):
        e = Enemy(etype, col, row, variant)
        self.enemies.append(e)
        return e

    @property
    def remaining(self):
        return sum(1 for e in self.enemies if e.state != Enemy.COLLECTED)

    def update(self, level):
        for e in self.enemies:
            e.update(level)

    def round_clear(self):
        return (all(g['collected'] >= g['required'] for g in self.groups)
                and all(g['done'] for g in self.groups))

    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        for e in self.enemies:
            e.draw(surf, cam, spr_pal, vscroll)
