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
        else:
            self.wx = (self.wx + self.speed * self.dir) % C.MAP_W_PX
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

    # ------------------------------------------------------------- ENEMYPHYS
    def _update_shrunk(self, level):
        """Shrunk-enemy bounce physics (ROM 0x1DC6/0x1EF4).

        Vertical accumulator is 8.8 fixed point (consistent with the player
        jump at ROM 0x1A05/0x1A32); horizontal velocity is a plain float
        (px/frame) damped by 3/4 on each ground contact (emulator trace:
        0x0200 -> 0x0180 -> 0x00D8 -> 0x0000).
        """
        # --- horizontal: move, wall-bounce ---
        old_wx = self.wx
        self.wx = (self.wx + self._shrink_vx) % C.MAP_W_PX
        # wall test: leading edge in the direction of travel
        lead = int(self.wx + (C.PLAYER_W if self._shrink_vx > 0 else 0))
        c = lead // C.TILE % C.MAP_COLS
        foot = (int(self.wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS
        if level.solid(c, foot):
            # bounce off the wall (ROM 0x1E57: negate vx, flip dir bit)
            self._shrink_vx = -self._shrink_vx
            self.dir = -self.dir
            self.wx = old_wx  # stay in place this frame

        # --- vertical: gravity accumulator + fall ---
        self._shrink_vy_acc = (self._shrink_vy_acc + C.SHRUNK_GRAVITY_8_8) & 0xFFFF

        # ground test: is there a solid tile directly below the enemy?
        foot_row = (int(self.wy) + C.PLAYER_COLLISION_H) // C.TILE % C.MAP_ROWS
        c0 = int(self.wx) // C.TILE % C.MAP_COLS
        on_ground = level.solid(c0, foot_row)

        if on_ground:
            if not self._shrink_on_ground:
                # first frame on ground: friction + bounce
                self._shrink_vx *= C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
                self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF
                self._shrink_on_ground = True
            else:
                # already on ground: micro-bounce cycle (emulator trace:
                # vy_acc oscillates 0xFF80..0x0070, resetting when >= 0x0040)
                # NOTE: check signed range [0x0040, 0x7FFF] to avoid matching
                # negative values like 0xFF80 (which is > 0x0040 unsigned)
                if 0x0040 <= self._shrink_vy_acc <= 0x7FFF:
                    self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF
                    # each wrap = one ground contact -> friction
                    self._shrink_vx *= C.SHRUNK_FRICTION_NUM / C.SHRUNK_FRICTION_DEN
                # y position does NOT change while on ground
        else:
            # falling: move down at terminal velocity (emulator: ~2 px/f)
            self._shrink_on_ground = False
            self.wy = (self.wy + C.SHRUNK_TERMINAL_FALL_PX) % C.VSCROLL_WRAP

        # --- at rest? ---
        if (abs(self._shrink_vx) * 256.0 <= C.SHRUNK_REST_VX_THRESH_8_8
                and self._shrink_on_ground):
            self._shrink_vx = 0.0
            self._shrink_vy_acc = C.SHRUNK_BOUNCE_VY_8_8 & 0xFFFF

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
        # ENEMYPHYS: initialise shrink bounce physics (ROM 0x1D69)
        d = 1 if shot_dir is None or shot_dir > 0 else -1
        self._shrink_vx = (C.SHRUNK_VX_INIT_8_8 / 256.0) * d
        self._shrink_vy_acc = 0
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
