"""Enemies.

A hatched monster's object *state* IS its species: the emerge handler copies
object ``+0x11`` into ``+0x00`` (ROM 0x1D39), so ``OBJECT_JUMPTABLE`` (ROM
0x1945) dispatches state 1..7 to a per-species handler:

    1 -> 0x28BE   2 -> 0x2367   3 -> 0x2198   4 -> 0x25A2
    5 -> 0x2020   6 -> 0x2285   7 -> 0x2424

Species 8 remaps to 7 at hatch (ROM 0x07B0).  This module implements the
shared object machinery and three handlers:

  * **species 5** (0x2020) - the original exact path: 1 px/frame walk, ledge
    and wall jumps, 8.8 gravity, the landing-turn RNG, shot -> shrink ->
    collect/eyeball.  Verified frame-by-frame against /tmp/enemy_jump1.
  * **species 3** (0x2198) - the pilot for the remaining species: a slow
    hopper at +-0x0080 (0.5 px/frame) with its own hit reaction (8 shots to
    shrink) and a terrain probe, falling through to the *shared* walker body
    at 0x2032 when it is not in the hit reaction.
  * **species 6** (0x2285) - a continuous arc/bounce mover: +-0x0140
    (1.25 px/frame) horizontal, 16x16 body, a 0xFD00 (-3 px/f) hop that
    becomes 0xFB00 (-5 px/f) after 6 stuck frames, 8.8 gravity, a mid-air
    direction flip, and the 0xD000 group-spawn delay band (1/5/9/13).

Species 1/2/4/7 are **not** implemented yet: they fall back to the species-5
walker through :data:`game.constants.SPECIES_HANDLERS`.  A follow-up agent
adds one entry plus one ``_update_speciesN`` method; spawn, emerging, shrink,
collect and eyeball are already shared.

Three layers that must not be confused (docs/enemy_species.md section 1):
  * **entity type** (level byte low nibble, 0-6) selects the 3x3 dice block
    and the hatch count; 7-15 are invalid and never spawn anything.
  * **species** (level byte high nibble, 1-8) selects the behaviour set; it is
    latched into object +0x11 and promoted into +0x00 at hatch.
  * **object state** (+0x00) is the dispatch index.  It equals the species
    only while the monster is alive; 0x0F/0x10/0x11 are shrink/eyeball/emerge.

The module docstring of the previous revision claimed every walker used
0x2020 and that types 7-15 were direct sprite enemies.  Both were wrong and
are corrected here.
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

    # Species dispatch (ROM OBJECT_JUMPTABLE 0x1945).  A value is a method
    # name; a missing species falls back to the species-5 walker.
    SPECIES_HANDLERS = C.SPECIES_HANDLERS

    # Shared species-6 group-spawn delay band (ROM RAM 0xD000, 4 bytes per
    # record, cleared by the round-load RAM clear at 0x0E0B).  Class-level so
    # every enemy of a round sees the same band, exactly like the ROM.
    DELAY_BAND = [0] * 256

    @classmethod
    def reset_delay_band(cls):
        """Clear the 0xD000 band (round load / new round)."""
        cls.DELAY_BAND = [0] * 256

    def __init__(self, etype, col, row, variant=0, rng=None, species=None):
        # etype = entity type (0-6 valid dice classes, 7-15 invalid).  species
        # = the behaviour set (1-7); defaults to 5 so a bare Enemy (the
        # round-1 tests and the legacy spawn path) keeps the exact walker.
        self.etype = etype
        self.species = C.SPECIES_REMAP.get(species, species) \
            if species is not None else C.SPECIES_FALLBACK
        self.type = etype                            # legacy alias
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
        # VX as explicit 8.8 fixed point (the ROM stores it as a signed
        # big-endian pair at +0x12/+0x13; the engine keeps the magnitude here
        # and applies ``dir`` for the sign, which is equivalent and lets a
        # test set ``.dir`` directly).  Species 5 = 0x0100 (1.0 px/f),
        # species 3 = 0x0080 (0.5 px/f).
        self._vx_8_8 = C.ENEMY_SPEED_8_8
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
        # species-3 state (ROM 0x2198): flags1 bit3 = hit reaction, TIMER16 =
        # hit counter, TIMER_B = hit-reaction countdown, POSE = sprite pose.
        self.flags1 = 0                # ROM ix+0x01
        self.pose = 0                  # ROM ix+0x07 (0/1 facing, 2..4 hit)
        self.hit_count = 0             # ROM ix+0x16 (TIMER16) during the hit
        self.timer_b = 0               # ROM ix+0x1D (TIMER_B)
        self.anim_timer = 0            # ROM ix+0x05
        self.anim_reload = 0           # ROM ix+0x06
        self.body_h = C.ENEMY_BODY_H_PX  # ROM ix+0x1C (species 5 = 0x17)
        self._species3_initialised = False
        self._species6_initialised = False
        self._hit_frame = False        # the frame a shot landed (no movement)
        # species-6 group-spawn delay band (ROM 0xD000, 4 bytes per record).
        # Shared across all enemies of a round, like the ROM's global RAM
        # array; EnemyManager resets it at round load (0x0E0B clears 0xC020..
        # 0xD03F).
        self._hop_counter = 0          # ROM ix+0x16 TIMER_A
        self._spawn_rec = 0            # ROM ix+0x1F (record index)
        self._spawn_batch = 1          # ROM ix+0x20 (batch size)
        # per-round sprite bank (ROM 0x1572 loader); set by the scene/dice
        self.round = None

    # ------------------------------------------------------------- geometry
    @property
    def sprite_rows(self):
        return C.SPECIES_SPRITE_ROWS.get(self.species, 3)

    @property
    def sprite_h(self):
        return self.sprite_rows * C.TILE

    @property
    def rect(self):
        # Contact uses the species' sprite block height (16x16 vs 16x24).
        return (self.wx, self.wy, C.PLAYER_W, self.sprite_h)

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
                # The ROM keeps the block on screen for the whole dice-roll
                # animation and re-draws it column by column as the world
                # scrolls.
            return
        if self.state == self.DYING:
            if self.timer - self.dying_start >= C.ENEMY_SHRINK_FRAMES:
                self.state = self.SHRUNK
            return
        if self.state == self.SHRUNK:
            # ENEMYPHYS: bounce physics (ROM 0x1DC6/0x1EF4)
            self._update_shrunk(level)
            return
        # ALIVE: dispatch on the species (ROM OBJECT_JUMPTABLE 0x1945).
        self._update_alive(level)

    def _update_alive(self, level):
        """Dispatch the live monster to its species handler (0x1945).

        The ROM dispatches state-1, so species N -> entry N-1 -> handler.  A
        species without an implementation uses the species-5 walker (see
        ``game.constants.SPECIES_HANDLERS``); spawn, emerging, shrink, collect
        and eyeball are shared and never rewritten here.
        """
        handler = self.SPECIES_HANDLERS.get(self.species)
        fn = getattr(self, '_update_' + handler, None) if handler else None
        if fn is None:
            fn = self._update_species5          # documented fallback
        fn(level)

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
        step = (self._vx_8_8 * self.dir) / 256.0   # vx for this frame (l209a)
        # l209d..l20b1: ground probes at (Y + body_h + 4, X+5) and (..., X+10)
        foot = self._row(self.wy + self.body_h + 4)
        cols = [self._col(self.wx + off) for off in C.ENEMY_GROUND_PROBE_COLS]
        if not all(level.solid(c, foot) for c in cols):
            self._start_jump(5)                    # l20ebh: no ground -> hop
            return
        # l20c0h..l20e8: leading edge X+18 (dir 1) / X-2 (dir 0), sprite_rows
        # rows starting at Y+16, +8 per row (species 5: Y+16,+24,+32;
        # species 3: Y+16,+24).  The last row is the fall-through test.
        lcol = self._col(self.wx + (C.ENEMY_WALL_LEAD[0] if self.dir > 0
                                    else C.ENEMY_WALL_LEAD[1]))
        rows = tuple(16 + 8 * i for i in range(self.sprite_rows))
        down = [level.solid(lcol, self._row(self.wy + off)) for off in rows]
        if any(down[:-1]):
            # l2123h: walk up rows Y+16,+8,+0,-8; first open row -> jump
            for b, off in zip((4, 3, 2, 1), C.ENEMY_WALL_ROW_UP):
                if not level.solid(lcol, self._row(self.wy + off)):
                    self._start_jump(b)
                    return
            self._turn()                           # all four solid -> l206ah
        elif not down[-1]:
            self._start_jump(5)                    # nothing ahead -> hop
        if not self.airborne:
            self.wx = (self.wx + step) % C.MAP_W_PX

    def _update_flight(self, level, move_x=True):
        """Airborne physics (ROM l1ef4h + position update in sub_0471h).

        Order matters and was verified frame-by-frame: gravity, then the vy
        store, then the probes -- all with the PRE-integration Y, because the
        position update runs later (sub_0471h uses the 0xC028/0xC02A values
        this routine leaves behind).  So a probe hit clamps the MOVEMENT for
        the frame instead of correcting the position afterwards; that is why
        the ROM never sinks into a platform and why the apex frame does not
        move at all (vy forced to 0).

        ``move_x`` is False on the species-3-specific paths that end with
        ``ld hl,0 / ld (0xC028),hl`` (0x2215), which cancels the horizontal
        step the ROM's l1ef4h just committed.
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
            feet = y0 + self.body_h                # l1f38h: d = Y + ix+0x1c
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
        # l1f89h: airborne wall probe (always runs, also after the ceiling
        # hit).  Leading edge X+12 (dir 1) / X+3 (dir 0), sprite_rows rows
        # starting at Y+9, +8 per row (3 rows: 9/17/25, 2 rows: 9/17).
        lcol = self._col(x0 + (C.ENEMY_FLIGHT_WALL_LEAD[0] if self.dir > 0
                               else C.ENEMY_FLIGHT_WALL_LEAD[1]))
        wall_rows = tuple(9 + 8 * i for i in range(self.sprite_rows))
        self._wall_hit = any(level.solid(lcol, self._row(y0 + off))
                             for off in wall_rows)
        self.wy = (self.wy + move) % C.VSCROLL_WRAP
        if not self._wall_hit and move_x:
            self.wx = (self.wx + (self._vx_8_8 * self.dir) / 256.0) \
                % C.MAP_W_PX
        if landed:
            # l1f85h + the state handler (l2048h): airborne off, landed flag
            # set; a wall hit plus a landing on the take-off Y sets bit4, which
            # makes the next frame re-jump with the same counter (l208bh).
            self.airborne = False
            self._landed = True
            self._bounce = self._wall_hit and y0 == int(self._ground_y)

    # ------------------------------------------------------- species 5 (0x2020)
    def _update_species5(self, level):
        """ROM 0x2020 walker - the original exact path, unchanged.

        The ROM handler also calls the shot/player hit tests (0x069d/0x066b)
        before this body; the engine does those in the scene (``on_shot`` and
        the contact test), so only the movement is left here.
        """
        self._walker_common(level)

    def _walker_common(self, level):
        """Shared walker body at ROM 0x2032 (species 5 and species 3 fall into
        it when the species-3 hit-reaction flag is clear).

        l2032: landed? -> l2060 landing handler; airborne? -> l1ef4h flight
        (and the l2048/l208b landing decision); else -> l2094 walk trigger.
        """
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

    # ------------------------------------------------------- species 3 (0x2198)
    def _init_species3(self):
        """ROM 0x2250 first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x10, ANIM_TIMER/RELOAD = 0x12, script 0xD2EA, ANIM_MODE = 5
        (reload shape), FLAGS3 |= 4 (no ceiling bounce), VX = +-0x0080 (8.8
        big-endian: +0x12 pixel byte, +0x13 fraction byte).
        """
        self._vx_8_8 = C.SPECIES3_VX_8_8
        self.anim_timer = C.SPECIES3_ANIM_TIMER
        self.anim_reload = C.SPECIES3_ANIM_TIMER
        self.body_h = C.SPECIES3_BODY_H            # 0x2250: +0x1C = 0x10
        self.pose = 0 if self.dir > 0 else 1
        self.hit_count = 0
        self.timer_b = 0
        self.flags1 |= 0x01               # 0x05C0 shape-reload "initialised"
        self._species3_initialised = True

    def _update_species3(self, level):
        """ROM 0x2198 slow hopper.

        Flow (all addresses static):
          0x2198  FLAGS1 bit0 clear -> init (0x2250) and return
          0x219F  POSE < 2 and ANIM_FRAME bit0 -> BODY_Y_OFF = 5 (hitbox tweak)
          0x21B0  player test + shot test (engine: scene); 0x21BF hit -> 0x221C
          0x21C2  FLAGS1 bit3 clear -> fall through to the shared body 0x2032
          0x21C7  hit reaction: dec TIMER_B; 0 -> 0x21CC end, else 0x21ED probe
        """
        if not self._species3_initialised:
            self._init_species3()
            return
        # 0x21B0-0x21BF: the scene already ran the shot/player tests before
        # update(); on the frame a shot landed the ROM's 0x221C returns
        # without moving, so skip this frame (the flag is set by on_shot).
        if self._hit_frame:
            self._hit_frame = False
            return
        # 0x21C2: no hit reaction -> shared walker body at 0x2032
        if not (self.flags1 & 0x08):
            self._walker_common(level)
            return
        # 0x21C7: hit-reaction countdown
        self.timer_b = (self.timer_b - 1) & 0xFF
        if self.timer_b == 0:
            # 0x21CC: end the hit reaction and restart the walk animation
            self.flags1 &= ~0x08
            self.hit_count = 0            # 0x21D0 TIMER16 = 0
            self.anim_timer = C.SPECIES3_ANIM_TIMER       # 0x21D4
            self.anim_reload = C.SPECIES3_ANIM_TIMER      # 0x21D8
            self.pose = 0 if self.dir > 0 else 1          # 0x21DC/0x21E1
            if self.airborne:
                self._update_flight(level, move_x=False)  # 0x21E8 -> 0x2212
            else:
                self._start_jump(5)                       # 0x21EA -> 0x20EB
            return
        # 0x21ED: hit-reaction hold
        if self.airborne:
            self._update_flight(level, move_x=False)      # 0x21F1 -> 0x2212
            return
        self._species3_probe(level)

    def _species3_probe(self, level):
        """ROM 0x21ED..0x221B: probe the ground ahead while in the hit pose.

        First probe (Y+0x12, X+4): a solid cell means the ground is right
        there, so the monster holds still (``ret c`` at 0x2201).  Otherwise
        the ROM runs a second probe (Y+0x12, X+0x0C) whose result it then
        *discards* (0x2209 ``rlca`` is overwritten by 0x220a ``ld a,(ix+17)``),
        sets FLAGS3 = 0x82 (airborne + falling) and falls from rest through
        l1ef4h, with DX cancelled at 0x2215.
        """
        foot = self._row(self.wy + C.SPECIES3_PROBE_ROW)
        if level.solid(self._col(self.wx + C.SPECIES3_PROBE_COL_A), foot):
            return                                    # 0x21FC-0x2201
        # second probe executed for ROM fidelity, result unused (0x2202-0x2209)
        level.solid(self._col(self.wx + C.SPECIES3_PROBE_COL_B), foot)
        self.airborne = True                          # 0x220A OR 0x82
        self._wall_hit = False
        self._vy_acc = 0                              # fall from rest
        self._update_flight(level, move_x=False)      # 0x2212 + 0x2215 DX=0

    def _shot_species3(self, shot_dir=None):
        """ROM 0x221C hit reaction for species 3.

        Each shot hit sets FLAGS1 bit3, clears bit2, bumps TIMER16 and picks a
        hit pose from the 0x224C table; on the 8th hit (TIMER16 == 8) the
        monster shrinks (0x222E -> 0x1D69).  TIMER16 resets when the hit
        reaction ends (0x21D0), so the 8 hits must land within the 40-frame
        windows.
        """
        self.flags1 |= 0x08                           # 0x221F
        self.flags1 &= ~0x04                          # 0x2221 clear landed
        self.hit_count += 1                           # 0x2226
        if self.hit_count >= C.SPECIES3_HIT_SHRINK_AT:
            self._begin_shrink(shot_dir)              # 0x222E -> 0x1D69
            return True
        idx = (self.hit_count - 1) >> 1               # 0x2231/0x2233
        idx = min(idx, len(C.SPECIES3_HIT_POSES) - 1)
        self.pose = C.SPECIES3_HIT_POSES[idx]         # 0x223C
        self.timer_b = C.SPECIES3_HIT_TIMER_B         # 0x223F
        self.anim_reload = C.SPECIES3_HIT_ANIM_RELOAD  # 0x2243
        self.anim_timer = C.SPECIES3_HIT_ANIM_TIMER   # 0x2247
        self._hit_frame = True                        # 0x224B ret: no move
        return True

    # ------------------------------------------------------- species 6 (0x2285)
    def _init_species6(self):
        """ROM 0x233F first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x10, script 0xD2CC, ANIM_MODE = 7 (one-shot reload),
        VX = +-0x0140 (8.8 big-endian: +0x12 pixel byte, +0x13 fraction
        byte) at 0x2355/0x2359 (dir=1) or 0x235E/0x2362 (dir=0).
        """
        self.body_h = C.SPECIES6_BODY_H             # 0x233F: +0x1C = 0x10
        self._vx_8_8 = C.SPECIES6_VX_8_8            # 0x2355/0x235E: +-0x0140
        self.anim_timer = 0
        self.anim_reload = 0
        self.timer_b = 1                            # ROM 0x079C spawner: TIMER_B = 1
        self.flags1 |= 0x01                         # 0x05C0 shape-reload "initialised"
        self._species6_initialised = True

    def _update_species6(self, level):
        """ROM 0x2285 continuous arc/bounce mover.

        Flow (all addresses static):
          0x2285  FLAGS1 bit0 clear -> init (0x233F) and return
          0x2288  rra; jp nc,0x233F  (bit0 = initialised latch)
          0x228C  bit5 (rotated = original bit6 wall-hit) set -> skip timer
          0x2290  dec TIMER_B; ret nz if not zero; set bit6 when 0
          0x2298  bullet hit test (0x069D); hit -> 0x2326 group band + shrink
          0x22A0  player hit test (0x066B)
          0x22A3  delay-band read at 0xD000+rec*4+batch-1; non-zero -> 0x231A
          0x231A  dec band; if still non-zero -> walk (0x22B5); if 0 -> set bit6
          0x22B5  call l1ef4h (shared walk step: gravity, probes, commit dx/dy)
          0x22B8  ld b,(ix+017); bit7 airborne?
          0x22BD  airborne -> 0x22F4 (wall bounce check)
          0x22C0  grounded: compare Y with takeoff Y, set up hop vy, set bit7
          0x22F4  bit6 wall-hit? -> flip dir, negate vx, set pose, anim mode 3
        """
        if not self._species6_initialised:
            self._init_species6()
            return
        # 0x228C: test bit6 of FLAGS1 (wall-hit/grounded from the rotated A)
        # via bit5 of the rra-rotated value.  When set, skip the timer.
        if not (self.flags1 & 0x40):     # bit6 = wall-hit/grounded latch
            # 0x2290: dec TIMER_B (ix+0x1D)
            self.timer_b = (self.timer_b - 1) & 0xFF
            if self.timer_b != 0:
                return                     # 0x2293 ret nz: no movement this frame
            self.flags1 |= 0x40            # 0x2294 set bit6 (grounded)
        # 0x2298: bullet hit test
        # The scene already ran the shot test; on the frame a shot landed the
        # ROM's 0x2326 returns without moving (via shrink).
        if self._hit_frame:
            self._hit_frame = False
            return
        # 0x22A0: player hit test (engine: scene)
        # 0x22A3: delay-band read
        idx = (self._spawn_rec * 4) + self._spawn_batch - 1
        band = Enemy.DELAY_BAND[idx]
        if band != 0:
            # 0x231A: decrement the band
            band -= 1
            Enemy.DELAY_BAND[idx] = band
            if band == 0:
                # band reached 0: set bit6, grounded handling (skip walk)
                self.flags1 |= 0x40        # 0x2321 set bit6
                self._species6_hop()
                return
            # 0x231C: band still non-zero -> walk step, then the usual
            # airborne/grounded split below.
        # 0x22B5: shared walk step (l1ef4h: gravity, probes, commit dx/dy)
        self._update_flight(level)
        self.anim += 1
        # 0x22B8: check airborne
        if self.airborne:
            # 0x22F4: wall bounce check (0x22F8 xor 1, 0x22FA and 0xBF)
            if self._wall_hit:
                self._turn()                  # flips dir and clears bit6
                self.pose = 0 if self.dir > 0 else 1  # 0x22FF/0x2301
                self.flags1 |= 0x04           # 0x2304: anim mode 3 (one-shot)
            return
        # 0x22C0: grounded -> set up hop
        self._species6_hop()

    def _shot_species6(self, shot_dir=None):
        """ROM 0x2326 group-spawn delay-band init + shrink.

        When a bullet hits a species-6 monster, the delay band at 0xD000 is
        initialised with values 1, 5, 9, 13 (for batch copies 0..batch-1) and
        the monster shrinks (0x233C -> 0x1D69).  The band staggers the remaining
        group members: each reads its byte, decrements it, and only starts the
        hop behaviour when the byte reaches 0.
        """
        # 0x2326: initialise the delay band
        idx = (self._spawn_rec * 4) + self._spawn_batch - 1
        a = C.SPECIES6_DELAY_INIT              # 0x2334: a = 1
        for i in range(self._spawn_batch):
            Enemy.DELAY_BAND[idx - i] = a     # 0x2336: store, 0x2337: dec hl
            a += C.SPECIES6_DELAY_STEP         # 0x2338: a += 4
        # 0x233C: jump to shrink
        self._begin_shrink(shot_dir)
        return True

    def _species6_hop(self):
        """ROM 0x22C0..0x22F3: grounded hop setup for species 6.

        Compares the current Y with the takeoff Y (ix+0x19).  If Y is
        unchanged the stuck counter (ix+0x16) increments; at >= 6 it resets
        to 3 and the hop vy becomes 0xFB00 (-5.0 px/f), otherwise 0xFD00
        (-3.0 px/f).  If Y changed the counter resets to 0 and vy = 0xFD00.
        Then bit7 (airborne) is set, bit2 is cleared, and the wall-hit flag
        (bit6, from l1ef4h) is checked for a direction flip.
        """
        y0 = int(self.wy)
        if y0 == self._ground_y:
            # Y unchanged: increment stuck counter
            self._hop_counter += 1
            if self._hop_counter >= C.SPECIES6_STUCK_FRAMES:
                self._hop_counter = 3     # 0x22D5: reset to 3
                vy = C.SPECIES6_HOP_VY_STUCK_8_8  # 0x22D9: 0xFB00
            else:
                vy = C.SPECIES6_HOP_VY_8_8      # 0x22E2: 0xFD00
        else:
            # Y changed: reset counter
            self._hop_counter = 0             # 0x22DE
            vy = C.SPECIES6_HOP_VY_8_8        # 0x22E2: 0xFD00
        self._ground_y = y0                   # 0x22C6: store takeoff Y
        # 0x22E5: store vy, set bit7 (airborne), clear bit2
        self._vy_acc = vy
        self.airborne = True                   # 0x22EC: or 0x80
        self.flags1 &= ~0x04                   # 0x22EE: and 0xFD (clear bit2)
        # 0x22F4: check wall hit (from l1ef4h)
        if self._wall_hit:
            self._turn()
            self.pose = 0 if self.dir > 0 else 1
            self.flags1 |= 0x04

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
    def _begin_shrink(self, shot_dir=None):
        """Shared shot -> shrink init (ROM 0x1D69 + 0x1D94).

        Sets the DYING state (the engine's short shrink animation) and starts
        the bounce physics with vx = +-0x200 away from the shooter and the
        0xFD80 knock-up.
        """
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

    def on_shot(self, shot_dir=None):
        """Bullet hit: start shrinking (arcade: shoot -> shrink -> collect).

        ``shot_dir`` (optional, supplied by scenes/play.py from the bullet's
        dx) is used by the dice monsters (game/dice.py) for the knock-back
        direction (ROM 0x1D69 +-0x200); the plain Enemy ignores it.

        A jumping enemy is still shootable: the ROM's state-5 handler checks
        the bullet collision (l2020h -> sub_069dh -> l1d69h) before the
        airborne branch, and jumping enemies stay in state ALIVE, so this
        accepts them unchanged.  Only DYING/SHRUNK/COLLECTED are immune.

        Species 3 overrides this with the 0x221C hit reaction (8 shots to
        shrink); every other species shrinks on the first hit.
        """
        if self.state != self.ALIVE:
            return False
        if self.species == 3 and self.active:
            return self._shot_species3(shot_dir)
        if self.species == 6 and self.active:
            return self._shot_species6(shot_dir)
        self._begin_shrink(shot_dir)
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
    def _species3_patterns(self):
        """(patterns) for the current species-3 pose/facing (evidence sets)."""
        if self.pose >= 2:
            key = (2, 1 if self.dir < 0 else 0)
        else:
            frame = 1 if (self.anim // C.SPECIES3_ANIM_TIMER) % 2 else 0
            key = (frame, 1 if self.dir < 0 else 0)
        return C.SPECIES3_PATTERNS.get(key, C.SPECIES3_PATTERNS[(0, 0)])

    def _species6_patterns(self):
        """(patterns) for the current species-6 pose/facing (evidence sets).

        Species 6 has a single walk pose (no walking animation); the pose byte
        (ix+0x07) is 0 or 1 based on the direction bit, exactly like the ROM's
        pattern writer at 0x05EB.
        """
        facing = 1 if self.dir < 0 else 0
        key = (0, facing)
        return C.SPECIES6_PATTERNS.get(key, C.SPECIES6_PATTERNS[(0, 0)])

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
        if self.species == 3:
            # species 3: 16x16, per-round art bank (ROM 0x1572).  The pattern
            # sets are the four 8x8 tiles of the 2x2 block; the bank resolves
            # them to this round's reloaded art.
            pats = self._species3_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 6:
            # species 6: 16x16, per-round art bank (ROM 0x1572).  The pattern
            # sets are the four 8x8 tiles of the 2x2 block; pose 0/1 selects
            # the facing direction.
            pats = self._species6_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        # species 5 (and unimplemented species until their agents land): the
        # existing exact walker art (round-1 variant, as before).  An
        # unimplemented 16x16 species draws the first 4 patterns so its block
        # still matches its hit box; species 5 keeps the full 16x24 art.
        pats = C.ENEMY_WALK_A if (self.anim // 8) % 2 == 0 else C.ENEMY_WALK_B
        if self.sprite_rows == 2:
            pats = pats[:4]
        img = atlas.sprite_block(pats, spr_pal, flip=self.dir < 0)
        surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule


class EnemyManager:
    """Spawns and tracks enemies; per-group progress for the round-clear rule.

    ROM 0x071D: records at 0xCB82, per-group collected count 0xCB83+16k,
    required count 0xCB89+16k, completion flag 0xCB8A+16k.  A round is clear
    when every group is collected AND every flag is set.  PLACEHOLDER: one
    group per entity until the real group table arrives.

    It is a container: the level entity list only holds dice blocks (types
    0-6), which DiceManager owns, and the hatched monsters are appended here.
    Types 7-15 are invalid shipped data and never spawn anything.
    ``EnemyManager.spawn`` remains for tests and for a future direct-spawn
    path.
    """

    def __init__(self, level, rng=None):
        self.enemies = []
        self.groups = []          # list of dicts {required, collected, done}
        self.rng = rng            # landing-turn RNG (None -> the random module)
        self.round = getattr(level, 'index', None)
        # ROM 0x0E0B round-load RAM clear wipes 0xC020..0xD03F, which includes
        # the species-6/7 group-spawn delay band at 0xD000.
        Enemy.reset_delay_band()
        # The level entity list only holds dice blocks (types 0-6).  Those are
        # owned by DiceManager, which stamps the 3x3 block and runs the hatch
        # scheduler; the hatched monsters are appended to this list.  There is
        # NO direct-spawn entity type: types 7-15 index past the end of the
        # 7-entry ENTITY_TYPE_TABLE (ROM 0x0CEE) and never appear in shipped
        # data, so nothing is spawned from them here.

    def spawn(self, etype, col, row, variant=0, species=None):
        e = Enemy(etype, col, row, variant, rng=self.rng, species=species)
        e.round = self.round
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
