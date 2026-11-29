"""Enemies.

The real behaviour table (types, patrol rules, per-type speeds) is still being
extracted by another agent; until it lands this module implements the
documented, observable behaviour and is structured so the table can replace it:

  * spawn from the per-round entity list (types 0-15, position col/row),
  * walk on platforms / patrol between walls, 1 px/frame (ROM state 5 handler
    l2020h; every walker in /tmp/enemy_jump1 moves exactly +-1 px/frame),
  * jump: hop off a ledge or up through a wall opening, arc under gravity and
    land (ROM l2094h/l2123h/l1ef4h -- see the ENEMY JUMP block below),
  * shot -> shrink state -> collectible; touching a shrunk enemy collects it
    (arcade rule, decomp 0x1DC6: progress at 0xCB83+16k vs required
    0xCB89+16k, completion flag 0xCB8A),
  * touching an unshrunk enemy kills the player.

Placeholder flags are marked PLACEHOLDER: below.  Enemy groups (per round)
track collected/required counts so the round-clear rule in play.py matches
ROM 0x071D.
"""
import random

import game.constants as C
from game import atlas


class Enemy:
    ALIVE, SHRUNK, COLLECTED, DYING = 0, 1, 2, 3
    # NOTE: the ROM has no separate enemy "jump state".  In a fresh round-1
    # capture (/tmp/enemy_jump1, 2500 frames) every hatched walker stays in ROM
    # object state 5 the whole time; "airborne" is bit 7 of the flags byte
    # (ix+0x17) and the vertical velocity lives in the 8.8 accumulator at
    # ix+0x14/0x15.  States 10/11 belong to the player object, not enemies.

    def __init__(self, etype, col, row, variant=0, rng=None):
        self.type = etype
        self.variant = variant
        # landing-turn RNG (ROM l2064h reads the Z80 R register).  Injectable
        # like scenes/bonusround.randomise_items(rng) so tests stay deterministic.
        self.rng = rng or random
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
        # ENEMY JUMP (ROM state 5 handler l2020h/l2094h/l2123h + physics l1ef4h,
        # verified frame-by-frame against /tmp/enemy_jump1): the enemy stays in
        # state ALIVE while jumping; airborne is a flag, vy is an 8.8 accumulator.
        self.airborne = False          # ROM ix+0x17 bit 7
        self._vy_acc = 0               # ROM ix+0x14/0x15 (8.8 signed fixed point)
        self._jump_row = 0             # ROM ix+0x18: trigger probe row (b=1..5)
        self._ground_y = 0.0           # ROM ix+0x19: Y when the jump started
        self._landed = False           # ROM ix+0x01 bit 2: landed -> next frame l2060h
        self._wall_hit = False         # ROM ix+0x17 bit 6: airborne wall probe hit
        self._bounce = False           # ROM ix+0x17 bit 4: re-jump with the same b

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
        # patrol AI (ROM object state 5, handler l2020h) ----------------------
        # Everything below is the ROM's state-5 walker handler, so the jumps
        # below apply to exactly the objects the ROM runs through it: every
        # hatched walker, whether it came from a 3x3 block (engine types 0-6)
        # or is a direct-sprite enemy (7-15).  etype 15 (vertical mover), the
        # DYING/SHRUNK paths above and the dice monsters never reach it.
        if self.vertical:                              # PLACEHOLDER
            self.wy += self.vspeed * self.dir
            r = (self.wy // C.TILE) % C.MAP_ROWS
            c = int(self.wx) // C.TILE % C.MAP_COLS
            if level.solid(c, int((self.wy + (24 if self.dir > 0 else -2)) //
                                   C.TILE % C.MAP_ROWS)):
                self.dir = -self.dir
            return
        # l2060h: after landing the ROM negates vx (turns around)
        # l2032h bit2 -> l2060h: the frame after a landing decides the direction
        if self._landed:
            self._landed = False
            if self._landing_turn():
                # l2064h `ld a,r; and 3; jr nz` -> 1 in 4 turns (l206ah)
                self._turn()
                return                    # l206ah ends with ret: no move this frame
            if self._bounce:
                # l208bh: hit a wall and landed on the take-off Y -> re-jump
                self._bounce = False
                self._start_jump(self._jump_row)
                return
        if self.airborne:
            # l1ef4h: gravity + probes + integrate while airborne (ix+0x17 bit 7)
            self._update_flight(level)
            self.anim += 1
            return
        self._walk_and_probe(level)
        self.anim += 1

    # ------------------------------------------------- ENEMY JUMP (ROM l2020h/l2094h/l2123h, physics l1ef4h)
    def _col(self, px):
        return int(px) // C.TILE % C.MAP_COLS

    def _row(self, py):
        return int(py) // C.TILE % C.MAP_ROWS

    def _turn(self):
        """l206ah: flip the direction bit (ix+0x17 bit0 / ix+0x07), negate vx
        (ix+0x12/0x13) and clear the wall-hit flag (bit6).  bit4 (the re-jump
        latch) is left alone, exactly like the ROM -- only l20f0h clears it."""
        self.dir = -self.dir
        self._wall_hit = False

    def _landing_turn(self):
        """ROM l2064h: ``ld a,r; and 003h; jr nz,l208bh`` -- the turn at l206ah
        is taken only when the low two bits of the Z80 refresh register are 0,
        i.e. 1 landing in 4; the other 3 fall through to the walk/re-jump path
        without turning (measured 37/203 landings in /tmp/enemy_jump1, the R
        register is only pseudo-random so the trace is biased below 1/4).
        Modelled with the project RNG (injectable, like
        scenes/bonusround.randomise_items)."""
        odds = C.ENEMY_LAND_TURN_ODDS
        rng = self.rng
        if hasattr(rng, 'getrandbits'):
            return rng.getrandbits(2) == 0
        return int(rng.random() * odds) % odds == 0

    def _start_jump(self, row_b):
        """Begin a jump.  ``row_b`` is the ROM's probe counter (ix+0x18): 5 for
        the ledge hop (no ground under the body, or nothing solid ahead),
        1..4 for a wall opening found at that row going up.  Initial vy comes
        from the ROM table at 0x2119 (8.8 fixed point, negative = up); vx is
        left unchanged and the jump frame itself does not move: l20f0h stores
        0 in the ROM's movement pointer (0xC028), so the walk step is skipped."""
        self.airborne = True
        self._jump_row = row_b
        self._ground_y = self.wy               # ix+0x19 (integer Y at take-off)
        self._vy_acc = C.ENEMY_JUMP_VY_TABLE_8_8[row_b - 1]
        self._wall_hit = False                 # `and 0xed` clears bit4 (bounce)
        self._bounce = False

    def _walk_and_probe(self, level):
        """Grounded walk + jump trigger (ROM l2094h/l20d3h/l2123h).

        The walk step (vx, 1 px/frame) is applied at l209a *before* the probes,
        so the enemy still steps on the frame a full wall turns it around
        (l2123h -> l206ah); a jump clears the movement pointer (l20f0h) and the
        landing turn (l206ah from l2060h) returns before it is set, so neither
        of those frames moves the enemy.
        """
        step = self.speed * self.dir               # vx for this frame (l209a)
        foot = self._row(self.wy + C.ENEMY_FEET_PROBE_OFF)
        cols = [self._col(self.wx + off) for off in C.ENEMY_GROUND_PROBE_COLS]
        if not all(level.solid(c, foot) for c in cols):
            self._start_jump(5)                    # l20ebh: no ground -> hop
            return
        # l20c0h: leading edge X+18 (dir 1) / X-2 (dir 0), rows Y+16,+24,+32
        lcol = self._col(self.wx + (C.ENEMY_WALL_LEAD[0] if self.dir > 0
                                    else C.ENEMY_WALL_LEAD[1]))
        down = [level.solid(lcol, self._row(self.wy + off))
                for off in C.ENEMY_WALL_ROW_DOWN]
        if down[0] or down[1]:
            # l2123h: walk up rows Y+16,+8,+0,-8; first open row -> jump
            for b, off in zip((4, 3, 2, 1), C.ENEMY_WALL_ROW_UP):
                if not level.solid(lcol, self._row(self.wy + off)):
                    self._start_jump(b)
                    return
            self._turn()                           # all four solid -> l206ah
        elif not down[2]:
            self._start_jump(5)                    # nothing ahead -> hop
        if not self.airborne:
            self.wx = (self.wx + step) % C.MAP_W_PX

    def _update_flight(self, level):
        """Airborne physics (ROM l1ef4h + position update in sub_0471h).

        Order matters and was verified frame-by-frame: gravity, then the vy
        store, then the probes -- all with the PRE-integration Y, because the
        position update runs later (sub_0471h uses the 0xC028/0xC02A values
        this routine leaves behind).  So a probe hit clamps the MOVEMENT for
        the frame instead of correcting the position afterwards; that is why
        the ROM never sinks into a platform and why the apex frame does not
        move at all (vy forced to 0).
        """
        y0, x0 = int(self.wy), int(self.wx)
        vy = self._vy_acc + C.ENEMY_JUMP_GRAVITY_8_8
        falling = vy >= 0
        # l1f12h: once falling at >= 5 px/f the record keeps the old value, but
        # the movement below still uses the new one (the ROM only skips the
        # store, it does not cap the integration)
        if not (falling and vy >= C.ENEMY_JUMP_TERMINAL_VY_8_8):
            self._vy_acc = vy
        move = vy / 256.0
        landed = False
        cols = [self._col(x0 + off) for off in C.ENEMY_FLIGHT_PROBE_COLS]
        if not falling:
            # l1fcch: body row Y+9 (ix+0x21 == 0 keeps b=9); a solid cell means
            # the body is pressed into a wall/ceiling -> vy = 0 (l1fefh, bit2
            # of ix+0x17 is always set for walkers so there is no -vy bounce)
            if any(level.solid(c, self._row(y0 + C.ENEMY_FLIGHT_CEIL_OFF))
                   for c in cols):
                move = 0.0
                self._vy_acc = 0
        else:
            feet = y0 + C.ENEMY_BODY_H_PX          # l1f38h: d = Y + ix+0x1c
            if any(level.solid(c, self._row(feet)) for c in cols):
                move = 0.0                         # l1f7eh: land, no movement
                landed = True
            elif any(level.solid(c, self._row(feet + C.ENEMY_FLIGHT_SNAP_OFF))
                     for c in cols):
                # l1f6dh: clamp to the last pixel row above the platform
                a = 7 - ((feet + 1) & 7)
                if a < (vy >> 8) + 1:
                    move = float(a)
                    landed = True
        # l1f89h: airborne wall probe (always runs, also after the ceiling hit)
        lcol = self._col(x0 + (C.ENEMY_FLIGHT_WALL_LEAD[0] if self.dir > 0
                               else C.ENEMY_FLIGHT_WALL_LEAD[1]))
        self._wall_hit = any(level.solid(lcol, self._row(y0 + off))
                             for off in C.ENEMY_FLIGHT_WALL_ROWS)
        self.wy = (self.wy + move) % C.VSCROLL_WRAP
        if not self._wall_hit:
            self.wx = (self.wx + self.speed * self.dir) % C.MAP_W_PX
        if landed:
            # l1f85h + the state handler (l2048h): airborne off, landed flag
            # set; a wall hit plus a landing on the take-off Y sets bit4, which
            # makes the next frame re-jump with the same counter (l208bh).
            self.airborne = False
            self._landed = True
            self._bounce = self._wall_hit and y0 == int(self._ground_y)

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
        direction (ROM 0x1D69 +-0x200); the plain Enemy ignores it.

        A jumping enemy is still shootable: the ROM's state-5 handler checks
        the bullet collision (l2020h -> sub_069dh -> l1d69h) before the
        airborne branch, and jumping enemies stay in state ALIVE, so this
        accepts them unchanged.  Only DYING/SHRUNK/COLLECTED are immune."""
        if self.state != self.ALIVE:
            return False
        self.state = self.DYING
        self.dying_start = self.timer
        # clear any in-flight jump state so the shrink physics starts clean
        self.airborne = False
        self._vy_acc = 0
        self._landed = False
        self._wall_hit = False
        self._bounce = False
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
        # A jumping enemy still kills on contact: the ROM's player-contact
        # check runs on the live object record, and jumping enemies stay in
        # state ALIVE (the airborne flag is separate), so ALIVE+active covers
        # mid-jump contact too.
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

    def __init__(self, level, rng=None):
        self.enemies = []
        self.groups = []          # list of dicts {required, collected, done}
        self.rng = rng            # landing-turn RNG (None -> the random module)
        for e in level.entities:
            t, col, row = e['type'], e['col'], e['row']
            # types 0-6 place a 3x3 BG block that hatches one walker; types
            # 7-15 are direct sprite enemies.  Both are one group per entity
            # until the real group table arrives (ROM 0x071D).
            n = self.spawn(t, col, row, variant=len(self.enemies))
            self.groups.append({'required': 1, 'collected': 0,
                                'done': False, 'enemy': n})

    def spawn(self, etype, col, row, variant=0):
        e = Enemy(etype, col, row, variant, rng=self.rng)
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
