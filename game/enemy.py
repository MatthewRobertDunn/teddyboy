"""Enemies.

A hatched monster's object *state* IS its species: the emerge handler copies
object ``+0x11`` into ``+0x00`` (ROM 0x1D39), so ``OBJECT_JUMPTABLE`` (ROM
0x1945) dispatches state 1..7 to a per-species handler:

    1 -> 0x28BE   2 -> 0x2367   3 -> 0x2198   4 -> 0x25A2
    5 -> 0x2020   6 -> 0x2285   7 -> 0x2424

Species 8 remaps to 7 at hatch (ROM 0x07B0).  This module implements the
shared object machinery and six handlers:

  * **species 1** (0x28BE) - a terrain-following slider: a six-entry
    sub-dispatch on the FLAGS3 byte (walk L/R, move down/up, fall L/R) that
    writes DX/DY straight into the 8.8 frame channels at +-0x0140 (1.25
    px/frame), plus a 10/18-frame state-0x12 pause and the 0x2BBC/0x2BE3/
    0x2BC4/0x1D69 shot routing.  Verified frame-exact over 460 frames of a
    real round-16 trace (all six branches).
  * **species 5** (0x2020) - the original exact path: 1 px/frame walk, ledge
    and wall jumps, 8.8 gravity, the landing-turn RNG, shot -> shrink ->
    collect/eyeball.  Verified frame-by-frame against /tmp/enemy_jump1.
  * **species 3** (0x2198) - a slow
    hopper at +-0x0080 (0.5 px/frame) with its own hit reaction (8 shots to
    shrink) and a terrain probe, falling through to the *shared* walker body
    at 0x2032 when it is not in the hit reaction.
  * **species 6** (0x2285) - a continuous arc/bounce mover: +-0x0140
    (1.25 px/frame) horizontal, 16x16 body, a 0xFD00 (-3 px/f) hop that
    becomes 0xFB00 (-5 px/f) after 6 stuck frames, 8.8 gravity, a mid-air
    direction flip, and the 0xD000 group-spawn delay band (1/5/9/13).
  * **species 2** (0x2367) - a fast continuous arc/bounce mover: +-0x0200
    (2.0 px/frame) horizontal, 16x16 body, species-2 probe offsets
    (col A=1, col B=14, ceiling row Y+0), a 4-entry random hop table at
    0x23B5 (0xFE00/0xFD00/0xFC00/0xFB00 = -2..-5 px/f) selected by R&6,
    a 10-frame wall-bounce recovery that flips direction, and a genuine
    ceiling bounce (FLAGS3 bit2 clear).  Verified frame-exact over 210
    frames of a real round-6 trace (one wall bounce + 5 hops).
  * **species 7** (0x2424) - a medium walker/jumper at +-0x0130 (1.1875
    px/frame) with 16x16 body.  It has its own 0x2424 state machine: a
    TIMER_B latch, a per-monster byte in the 0xD000 group band, a re-jump
    latch that chains the batch members together, a 0xFB00 (-5 px/f) jump,
    a landing direction flip when the monster lands back on its take-off X,
    and a group-hit countdown (band bit5) that launches a 0xFB00 jump with
    the ceiling bounce enabled.  Verified frame-exact over 815 frames x 4
    slots of a real round-11 group trace and 369 frames of the round-47
    species-8 remap.

  * **species 4** (0x25A2) - a slow ground walker.  FLAGS3 (+0x17) low three
    bits index the eight-entry jump table at 0x25CC; every branch is a three
    probe chain that either writes the +-0x0100 DX/DY frame channel, sets the
    wall-hit latch (bit6, TIMER_B 1 or 17) or enters state 0x15 (0x2847), a
    shared-flight launch/landing tail that re-runs the 0x2817 init.  The
    0x2785 wall hold drifts +-0.5 px/f and then installs a 16-entry (DX, DY,
    FLAGS3) table at 0x27C7.  Verified frame-exact over 172 frames of a real
    round-46 trace (f601..f772: 4 wall holds, 4 table bounces, one launch).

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


def _s16(v):
    """Signed 16-bit view of a stored 8.8 velocity (0xFF00 = -256, not 255)."""
    return v - 0x10000 if v & 0x8000 else v


def hits_player(sat_x, sat_y, body_h):
    """ROM sub_066B (0x066B): does this object's sprite block touch the player?

    The ROM does **not** use a centred box.  It reads the object's own
    shadow-SAT bytes (``sub_04BBh``/``sub_053Dh`` write them every frame) and
    requires all three of:

    * SAT X (screen, top-left cell) in ``[0x73, 0x7D)`` = [115, 125)
      -- 0x0671/0x0673 ``cp 0x73 / ret c`` and 0x0674/0x0676
      ``cp 0x7D / ret nc``;
    * SAT Y (screen, top row) ``< 0x63`` = 99 -- 0x067C/0x067E
      ``cp 0x63 / ret nc``;
    * SAT Y + ``(ix+0x1C)`` ``>= 0x5F`` = 95 -- 0x067F..0x0685
      ``ld l,(ix+1Ch) / add a,l / cp 0x5F / ret c``.

    ``(ix+0x1C)`` is the object's BODY_H (the same field the terrain probes
    use): 0x17 = 23 for the 16x24 walker (0x2155), 0x10 for the 16x16
    species (0x2250/0x233F/0x2565/0x23E8), 0x0D for species 1 (0x2BEE),
    0x0C/0x08 for species 4 (0x2817/0x25B5), 0x09 for the shrunk body
    (0x1DB5) and 0x0F for the egg (0x1D4F).

    The ``[0x5F, 0x63)`` band is the player's head/torso (his sprite top is
    SAT Y 0x56 = 86).  Because the object's own height is *added* to its top,
    an object standing on a platform above the player's head can never reach
    the band: the ascent's head probe (0x1ADC-0x1B0E, cell offset 0x5E = the
    row containing screen y 94) stops the jump with the platform's top row at
    screen 94 at the deepest, so the enemy's bottom row is at most 93 < 95.
    That is the whole "jump under a platform" immunity -- no platform test is
    involved, and a shrunk body (state 0x0F) is flagged instead of killing
    (0x0686/0x0698).
    """
    return (0x73 <= sat_x < 0x7D and sat_y < 0x63
            and sat_y + body_h >= 0x5F)


def touches_player_collect(sat_x, sat_y, body_h):
    """ROM sub_06FD (0x06FD): does the player touch this *shrunk* body?

    The collect decision is a SEPARATE window from the kill test.  sub_06FD is
    called only from the shrink handler (0x1DCD inside 0x1DC6) and returns
    B=0 ("touching" -> SHRINK_COLLECT 0x1E84) iff all three hold:

    * SAT X (screen, top-left cell) in ``[0x75, 0x83)`` = [117, 131)
      -- 0x0705/0x0707 ``cp 0x75 / ret c`` and 0x0708/0x070A
      ``cp 0x83 / ret nc``;
    * SAT Y (screen, top row) ``< 0x6E`` = 110 -- 0x0710/0x0712
      ``cp 0x6E / ret nc`` (SAT Y wraps mod 224, so a wrapped row never
      collects either);
    * SAT Y + ``(ix+0x1C)`` ``>= 0x5A`` = 90 -- 0x0713..0x0719.

    For the shrunk body ``(ix+0x1C)`` is 9 (SHRINK_INIT 0x1DB5), so the window
    is SAT Y in [81, 110) - lower than the kill window's 95, because the 8x8
    blob is collected rather than lethal.
    """
    return (0x75 <= sat_x < 0x83 and sat_y < 0x6E
            and sat_y + body_h >= 0x5A)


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
        # = the behaviour set (1-7).  Every hatched monster carries a real
        # species (ROM +0x11, promoted into +0x00 at hatch), so a bare Enemy
        # must name one: None or anything outside 1..7 (other than 8, which
        # remaps to 7 at ROM 0x07B0) raises instead of silently walking as
        # species 5.  The legacy direct-sprite test helpers pass species=5.
        self.etype = etype
        if species is None:
            raise ValueError('Enemy requires an explicit species in 1..7 '
                             '(species 8 remaps to 7); got None')
        if species in C.SPECIES_REMAP:
            species = C.SPECIES_REMAP[species]
        if not (C.SPECIES_MIN <= species <= C.SPECIES_MAX):
            raise ValueError('invalid enemy species %r (must be %d..%d, '
                             '8 remaps to %d)'
                             % (species, C.SPECIES_MIN, C.SPECIES_MAX,
                                C.SPECIES_REMAP.get(8, 7)))
        self.species = species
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
        # Start direction alternates by spawn variant (ROM: the DIR bit is
        # set per spawn; measured on all six round-1 hatches, slot 4/6/8 face
        # right and 5/7/9 face left, i.e. variant parity).  Native /tmp/sp/g_r1
        # f00482 slot 4: ix+0x17 = 0x01, pose 1, vx = +0x0100.
        self.dir = -1 if variant % 2 else 1
        self.anim = 0
        self.timer = 0
        # VX as explicit 8.8 fixed point (the ROM stores it as a signed
        # big-endian pair at +0x12/+0x13; the engine keeps the magnitude here
        # and applies ``dir`` for the sign, which is equivalent and lets a
        # test set ``.dir`` directly).  Species 5 = 0x0100 (1.0 px/f),
        # species 3 = 0x0080 (0.5 px/f).
        self._vx_8_8 = C.ENEMY_SPEED_8_8
        # ROM 0x1D0E (emerge init): +0x16 := 0x10 -- exactly 16 frames for
        # every species/etype (measured on all six round-1 hatches:
        # f00466->f00482, f00506->f00522, ...).
        self.hatch_delay = C.ENEMY_HATCH_DELAY
        self.hatch_timer = self.hatch_delay
        # ROM 0x1CF2 emerge state: the blob is LAUNCHED, not wobbled.  VX is
        # +-0x0100 from the DIR bit the spawner wrote into +0x17 (0x1CFC
        # /0x1D05) and VY starts at 0xFE80 = -1.5 px/f (0x1D12).  They are the
        # shared flight fields: the emerge runs the same l1EF4H integration as
        # a jump, only with FLAGS3 bit5 set so the terrain probes are skipped.
        self.hatch_vx_8_8 = (C.ENEMY_HATCH_VX_8_8 * self.dir) & 0xFFFF
        self.hatch_vy_8_8 = C.ENEMY_HATCH_VY_8_8 & 0xFFFF
        self.hatch_grounded = False    # ROM +0x17 bit1 (l1F10h ground latch)
        self.hatch_frame_pending = False  # promotion frame still shows the egg
        self.active = False
        # ENEMYPHYS: shrink physics state (ROM 0x1D69/0x1DC6/0x1EF4)
        self._shrink_vx = 0.0          # horizontal velocity (px/frame, float)
        self._shrink_vx_8_8 = 0        # ROM ix+0x12/0x13 (8.8 world X velocity)
        self._shrink_vy_acc = 0       # vertical accumulator (8.8 fixed-point int)
        self._shrink_flags = 0        # ROM ix+0x17: bit0 facing, bit1 falling,
                                      # bit6 wall, bit7 bounce-pending
        self._shrink_wx_8_8 = 0       # ROM ix+0x08/0x09 (8.8 world X)
        self._shrink_wy_8_8 = 0       # ROM ix+0x0A/0x0B (8.8 world Y)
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
        # ROM sub_079CH gives every spawned object +0x1D = (L-B)*4+1, where L
        # is the batch size and B the per-copy loop counter.  A batch-1 spawn
        # (species 1-5, 8) therefore leaves +0x1D = 1; the spawner's stagger
        # (1/5/9/13 for a batch of 4) is written per copy and must survive the
        # species handler's first-entry init (0x233F does NOT touch +0x1D).
        self.timer_b = 1
        self.anim_timer = 0            # ROM ix+0x05
        self.anim_reload = 0           # ROM ix+0x06
        self.anim_frame = 0            # ROM ix+0x04: the frame index the SAT
                                       # pattern was last reloaded with
        self._anim_pose = 0            # the pose of the last pattern reload
        self.body_h = C.ENEMY_BODY_H_PX  # ROM ix+0x1C (species 5 = 0x17)
        self._species3_initialised = False
        self._species5_initialised = False     # ROM l2155h first-entry init
        # species-1 state (ROM 0x28BE): FLAGS3 low bits are the locomotion
        # mode, ROM state 1/0x12/0x13/0x14 tracks the handler, and the
        # handler's own timer/box bytes are kept here.
        self.sp1_flags = 0             # ROM ix+0x17 low bits (0-5)
        self.sp1_state = 1             # ROM ix+0x00 (1, 0x12, 0x13, 0x14)
        self.sp1_t16 = 0               # ROM ix+0x16 (TIMER16)
        self.sp1_f18 = 0               # ROM ix+0x18 (R & 4)
        self.sp1_f19 = 0               # ROM ix+0x19 (transition countdown)
        self.sp1_f21 = 0               # ROM ix+0x21 (transition counter)
        self.sp1_box_u = 0             # ROM ix+0x1B
        self.sp1_box_l = 0             # ROM ix+0x1A
        self.sp1_box_r = 0             # ROM ix+0x1E
        self.sp1_hit_timer = 0         # ROM ix+0x1D during the hit reaction
        self._species1_initialised = False
        self._species6_initialised = False
        self._species2_initialised = False
        self._species4_initialised = False
        # Per-species probe offsets (ROM ix+0x1A / ix+0x1E / ix+0x21).
        # Species 5 defaults: col A=5, col B=10, ceil off=9.
        # Species 2 init (0x23e8): col A=1, col B=14, ceil off=0 (Y+0).
        self._probe_col_a = C.ENEMY_PROBE_COL_A
        self._probe_col_b = C.ENEMY_PROBE_COL_B
        self._probe_ceil_off = C.ENEMY_FLIGHT_CEIL_OFF
        # species-7 state (ROM 0x2424): FLAGS3 bit4 (+0x17) is the re-jump
        # latch, +0x1B is the walk/jump body offset, +0x1D is TIMER_B and the
        # 0xD000 band is the group-coordination array (shared with species 6).
        self._species7_initialised = False
        self._sp7_rejump_latch = False  # ROM ix+0x17 bit4 (re-jump latch)
        self._sp7_f1b = C.SPECIES7_F1B_WALK  # ROM ix+0x1B (6 walk / 0 jump)
        self._sp7_takeoff_x = 0        # ROM ix+0x19 (integer X at last landing)
        # FLAGS3 (ix+0x17) bit2: the l1fefh rising-bounce suppress latch.
        # Walkers (species 3/5/7) emerge with it set (native f17 = 0x6/0x86/
        # 0xC6..) so the rising bounce only stops (vy = 0); species 6 emerges
        # with it clear (native f17 = 0x82/0x83) so vy = -DY, a real mid-air
        # bounce off a ledge.
        self._f17_bit2 = True
        self._hit_frame = False        # the frame a shot landed (no movement)
        # species-6 group-spawn delay band (ROM 0xD000, 4 bytes per record).
        # Shared across all enemies of a round, like the ROM's global RAM
        # array; EnemyManager resets it at round load (0x0E0B clears 0xC020..
        # 0xD03F).
        self._hop_counter = 0          # ROM ix+0x16 TIMER_A
        self._spawn_rec = 0            # ROM ix+0x1F (record index)
        self._spawn_batch = 1          # ROM ix+0x20 (batch size)
        # species-4 state (ROM 0x25A2): FLAGS3 & 7 selects one of the 8
        # jump-table branches at 0x25CC; TIMER_B (ix+0x1D) is the wall-hit
        # recovery countdown; sp4_state is the ROM object state (4 or 0x15).
        self.sp4_flags3 = 0            # ROM ix+0x17 (whole byte; low 3 = mode)
        self.sp4_mode = 0              # ROM ix+0x17 & 7 (locomotion branch)
        self.sp4_state = 4             # ROM ix+0x00 (4 = walk, 0x15 = launch)
        self.sp4_timer_b = 0           # ROM ix+0x1D during the wall-hit hold
        self.sp4_dy_8_8 = 0            # ROM 0xC02A (DY frame channel, 8.8)
        self.sp4_dx_8_8 = 0            # ROM 0xC028 (DX frame channel, 8.8)
        # per-round sprite bank (ROM 0x1572 loader); set by the scene/dice
        self.round = None
        # horizontal camera scroll for the handler's screen-space probes
        # (species 4's 0x2774 SAT-X window).  PlayScene sets this each frame;
        # tests default to 0, matching screen_pos(cam=0).
        self.cam = 0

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
            self._update_emerging()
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

    def _update_emerging(self):
        """ROM 0x1CF2/0x1D33/0x1D39 + l1EF4H: the exact emerge state machine.

        The emerge init (0x1CF2, run on the spawner's own frame, i.e. here in
        the constructor) sets VX = +-0x0100 from the DIR bit, VY = 0xFE80,
        TIMER16 (+0x16) = 0x10 and the 0x2016 one-tile descriptor.  Every
        active frame then decrements TIMER16 (0x1D33) and, while it is
        non-zero, runs the shared flight body l1EF4H.  Because the emerge
        sets FLAGS3 bit5, l1EF4H returns right after the velocity work, so
        the blob is pure ballistic motion with NO terrain probes:

          1. 0x1EF4  0xC028 := VX (+-0x0100, never changes)
          2. 0x1F0A  VY += 0x30 (gravity); if the sum is exactly 0 the ROM
             sets FLAGS3 bit1 (the ground latch) and stores 0
          3. 0x1F12  with bit1 set and VY >= 0x0500 the record keeps the old
             VY (terminal-velocity clamp); unreachable inside the 16-frame
             emerge, where VY peaks at 0x0150
          4. 0x1F26  0xC02A := the NEW VY (the clamp only skips the record
             store, never the movement)
          5. sub_0471H -> sub_049DH: Y += 0xC02A, sub_053DH: X += 0xC028

        The frame the counter reaches 0 (0x1D39) promotes to the species and
        returns BEFORE l1EF4H: no movement, POSE := the DIR bit (0x1D5B) and
        FLAGS1 := 0.  The sprite pattern is only rewritten by the animation
        reload, which the species handler runs on the NEXT frame, so the
        promotion frame still draws the species' 0x2016 egg (native
        /tmp/sp/g_r11 f00484 egg 0x13 -> f00485 state 7 with 0x13 -> f00486
        the 0x3B.. walker block).

        The shared sprite reload (sub_058DH 0x0597-0x05C4) runs after EVERY
        handler call, including this one, and its last instruction is
        ``set 0,(ix+001h)`` (0x05C0).  So +0x01 bit0 ("shape reloaded") is set
        on every emerge frame; the native records hold +0x01 = 0x01 from the
        spawn frame through the last emerge tick, and 0x00 only on the
        promotion frame (0x1D43 clears it).
        """
        self.flags1 |= 0x01          # 0x05C0 sprite-reload flag (every frame)
        self.hatch_timer -= 1
        if self.hatch_timer <= 0:
            # ROM 0x1D39: promote -- state := +0x11 (the engine's active flag),
            # POSE := DIR bit, FLAGS1 := 0.  No movement on this frame.
            self.active = True
            self.hatch_frame_pending = True
            self.pose = 1 if self.dir > 0 else 0     # ROM 0x1D47/0x1D64
            self.flags1 = 0                          # ROM 0x1D43
            # 0x1D5B/0x1D60: FLAGS3 is masked to the DIR bit only, so every
            # other +0x17 flag (airborne/wall/re-jump/no-ceiling-bounce) is
            # cleared on the promotion frame; each species init re-sets the
            # bits its own ROM init sets (0x217C/0x226B/0x2B77 for 5/3/1).
            self._f17_bit2 = False
            self.airborne = False
            self._wall_hit = False
            # 0x1D39 does NOT touch +0x14/+0x15: the shared flight accumulator
            # keeps the last emerge VY (0x0150).  Species 6's first walk step
            # (0x22B5 -> l1EF4H) adds gravity to it, which is why the first
            # hop frame moves Y by +1 (0x0150+0x30 = 0x0180 -> 1.5 px) and not
            # by 0.19 px: native round-2 f489/f493/f497/f501, all four copies.
            self._vy_acc = self.hatch_vy_8_8
            return
        # l1EF4H velocity work (steps 2-4 above)
        vy = self.hatch_vy_8_8
        new_vy = (vy + C.ENEMY_JUMP_GRAVITY_8_8) & 0xFFFF
        if new_vy == 0:
            self.hatch_grounded = True               # ROM 0x1F10 set bit1
        if not (self.hatch_grounded
                and (new_vy >> 8) >= (C.ENEMY_JUMP_TERMINAL_VY_8_8 >> 8)):
            self.hatch_vy_8_8 = new_vy               # ROM 0x1F1B store
        # sub_0471H movement: Y += 0xC02A (the NEW vy), X += 0xC028 (vx).
        # Both are SIGNED 16-bit 8.8 values: 0xFF00 is -1.0 px/frame, not 255.
        self.wy = (self.wy + _s16(new_vy) / 256.0) % C.VSCROLL_WRAP
        self.wx = (self.wx + _s16(self.hatch_vx_8_8) / 256.0) % C.MAP_W_PX


    def _update_alive(self, level):
        """Dispatch the live monster to its species handler (0x1945).

        The ROM dispatches state-1, so species N -> entry N-1 -> handler.  Every
        species 1..7 has its own handler now; spawn, emerging, shrink, collect
        and eyeball are shared and never rewritten here.
        """
        handler = self.SPECIES_HANDLERS.get(self.species)
        # Every species 1..7 has a handler; there is no fallback.  An invalid
        # species is rejected at construction time, so this can never land on
        # a missing handler (defensive: raise, never silently walk as 5).
        fn = getattr(self, '_update_' + handler, None) if handler else None
        if fn is None:
            raise RuntimeError('no handler for species %r (%r)'
                               % (self.species, handler))
        # The species handler's first frame reloads the 0x2016 egg with the
        # species' own art (ROM animation reload, 0x0597): the promotion frame
        # before it is the last frame that draws the egg.
        self.hatch_frame_pending = False
        fn(level)

    # ------------------------------------------------- ENEMY JUMP (ROM l2020h/l2094h/l2123h, physics l1ef4h)
    def _col(self, px):
        return int(px) // C.TILE % C.MAP_COLS

    def _row(self, py):
        return int(py) // C.TILE % C.MAP_ROWS

    def _tick_script_anim(self, frame_count=2):
        """ROM sub_057F + 0x05D6 for the species-3 script (+2 = 5 -> the low
        bits select the INCREMENT dispatch): dec +5 (ANIM_TIMER); on 0 reload
        +5 from +6 (ANIM_RELOAD) and advance +4.  The sprite pattern is only
        rewritten by that reload, so the DRAWN art lags the handler's POSE
        byte until the timer expires.  Native /tmp/h2_* (round 11, slot 9,
        hit poked at f612): +5 counts 5,4,3,2,1 while the SAT still shows the
        walk block 0x48/4A/4C/4E, then the hit pose appears on the 5th frame
        with frame index 1 (0x5B/59/5F/5D) and alternates every frame after.
        """
        self.anim_timer = (self.anim_timer - 1) & 0xFF
        if self.anim_timer:
            return
        self.anim_timer = self.anim_reload
        self.anim_frame = (self.anim_frame + 1) % max(1, frame_count)
        self._anim_pose = self.pose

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

        Probe columns and ceiling offset are per-species (ROM ix+0x1A /
        ix+0x1E / ix+0x21); species 2 uses col A=1, col B=14, ceil off=0.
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
        # Per-species probe columns (ROM ix+0x1A / ix+0x1E).
        ca, cb = self._probe_col_a, self._probe_col_b
        cols = [self._col(x0 + ca), self._col(x0 + cb)]
        if not falling:
            # l1fcch (bit1 clear = still rising): probe the ceiling row.
            # If ix+0x21 == 0 the row is Y+9; if non-zero (species 2) the
            # row is Y+0.  A solid cell runs l1fefh: DY = 0 and vy = -DY --
            # UNLESS FLAGS3 bit2 is set (0x2001 `bit 2,a`), in which case
            # the bounce is suppressed and vy = 0.  Species 5/3 emerge with
            # bit2 set (native f17 = 0x6/0x86/0xC6..), so they only stop;
            # species 6/2 emerge with bit2 clear (native f17 = 0x82/0x83 /
            # 0x80..), so they genuinely bounce off the ceiling.
            if any(level.solid(c, self._row(y0 + self._probe_ceil_off))
                   for c in cols):
                move = 0.0
                self._vy_acc = 0 if self._f17_bit2 else -vy
        else:
            feet = y0 + self.body_h                # l1f38h: d = Y + ix+0x1c
            if any(level.solid(c, self._row(feet)) for c in cols):
                move = 0.0                         # l1f7eh: land, no movement
                landed = True
            elif (level.solid(self._col(x0 + cb),
                                  self._row(feet + C.ENEMY_FLIGHT_SNAP_OFF))
                     or level.solid(self._col(x0 + ca),
                                    self._row(feet + C.ENEMY_FLIGHT_SNAP_OFF))):
                # l1f6dh: clamp to the last pixel row above the platform
                a = 7 - ((feet + 1) & 7)
                if a < (vy >> 8) + 1:
                    move = float(a)
                    landed = True
        # l1f89h: airborne wall probe (always runs, also after the ceiling
        # hit).  Leading edge is probe_col_B+2 (dir 1) / probe_col_A-2 (dir 0),
        # sprite_rows rows starting at Y+9, +8 per row (3 rows: 9/17/25,
        # 2 rows: 9/17).
        if self.dir > 0:
            lcol = self._col(x0 + cb + 2)
        else:
            lcol = self._col(x0 + ca - 2)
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
    def _init_species5(self):
        """ROM l2155h (0x2155) first-entry init, on the first handler frame.

        +0x1C = 0x17 body height, ANIM_TIMER/ANIM_RELOAD = 0x0A, script
        0xD328, ANIM_MODE = 5, FLAGS3 |= 4 (no ceiling bounce), VX = +-0x0100,
        and Y -= 8 (the walker stands 8 px above the emerge spawn point).
        The Y shift applies only on a real hatch (the 16-frame countdown has
        run out); the direct-sprite replay fixtures start mid-episode at the
        ROM's post-init Y with the countdown still pending and must not be
        moved again.
        """
        self.body_h = C.ENEMY_BODY_H_PX            # 0x2155: +0x1C = 0x17
        self.anim_timer = C.SPECIES5_ANIM_RELOAD   # 0x2159: +0x05 = 0x0A
        self.anim_reload = C.SPECIES5_ANIM_RELOAD  # 0x215D: +0x06 = 0x0A
        # 0x217C (the init falls through into it): FLAGS3 |= 4 (no ceiling
        # bounce).  The promotion (0x1D60) cleared bit2, so re-set it here.
        self._f17_bit2 = True
        self._vx_8_8 = C.ENEMY_SPEED_8_8          # 0x2181/0x2186 +-0x0100
        self.pose = 1 if self.dir > 0 else 0       # hatch +0x07 = 1, then DIR
        self.flags1 |= 0x01                        # script-load "initialised"
        if self.hatch_timer <= 0:
            # 0x216D..0x2174: y = (ix+0x0B - 8), wrapped by 224
            self.wy = (self.wy - 8) % C.VSCROLL_WRAP
        self._species5_initialised = True

    def _update_species5(self, level):
        """ROM 0x2020 walker - the original exact path, unchanged.

        The ROM handler also calls the shot/player hit tests (0x069d/0x066b)
        before this body; the engine does those in the scene (``on_shot`` and
        the contact test), so only the movement is left here.  The l2155h
        first-entry init runs once, like species 3's 0x2250 init.
        """
        if not self._species5_initialised and self.hatch_timer <= 0:
            self._init_species5()
            return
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
        # 0x2268/0x226B: FLAGS3 |= 4 (no ceiling bounce); the promotion
        # (0x1D60) cleared bit2, so re-set it here like the ROM init does.
        self._f17_bit2 = True
        # POSE is the DIR bit: the emerge promotion (0x1D47/0x1D5B) copies it
        # and 0x2250 leaves it alone (native f612: dirbit 0 -> pose 0).
        self.pose = 1 if self.dir > 0 else 0
        self.anim_frame = 0                        # the emerge reload set +4 = 0
        self._anim_pose = self.pose                # the SAT still holds the
                                                   # pose the reload wrote
        self.hit_count = 0
        self.timer_b = 0
        self.flags1 |= 0x01               # 0x05C0 shape-reload "initialised"
        self._species3_initialised = True

    def _update_species3(self, level):
        self._update_species3_body(level)
        # sub_057F runs after the handler inside sub_0471H, on every frame
        # (the shot frame included: 0x221C's ret is followed by the animation,
        # which is why the hit pose's art only appears 5 frames later).
        self._tick_script_anim()

    def _update_species3_body(self, level):
        """ROM 0x2198 slow hopper (handler body).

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
            self.pose = 1 if self.dir > 0 else 0          # 0x21DC/0x21E1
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

    # ------------------------------------------------------- species 1 (0x28BE)
    def _rand8(self):
        """Z80 R-register stand-in: a 0-255 byte from the injectable RNG."""
        rng = self.rng
        if hasattr(rng, 'getrandbits'):
            return rng.getrandbits(8)
        return int(rng.random() * 256) & 0xFF

    def _init_species1(self):
        """ROM 0x2BEE first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x0D, +0x1B = 0x02, script = 0xD200, ANIM_MODE = 4 (reload),
        +0x18 = R & 4, +0x16 = 0x41 (65).  The direction byte +0x17 is left
        alone: it still holds the DIR bit the hatch copied (0x1D5B).
        """
        self.body_h = C.SPECIES1_BODY_H            # 0x2BEE: +0x1C = 0x0D
        self.sp1_box_u = C.SPECIES1_BOX_U          # 0x2BEE: +0x1B = 2
        self.sp1_box_l = 0
        self.sp1_box_r = 0
        self.anim_mode = C.SPECIES1_ANIM_MODE      # 0x2BFE: +0x02 = 4
        self.sp1_f18 = self._rand8() & 0x04        # 0x2C02: R & 4
        self.sp1_t16 = C.SPECIES1_TIMER16          # 0x2C09: +0x16 = 0x41
        self.sp1_flags = 1 if self.dir > 0 else 0  # hatch DIR bit
        self.pose = 1 if self.dir > 0 else 0       # hatch +0x07
        self.sp1_state = 1
        self.sp1_f19 = 0
        self.sp1_f21 = 0
        self.sp1_hit_timer = 0
        # sub_0471's script reload (0x05C0) sets FLAGS1 bit0 on the same
        # frame the init returns, so the next frame runs the handler body.
        self.flags1 |= 0x01
        self._species1_initialised = True

    def _sp1_probe(self, level, b, c):
        """ROM sub_0646h map probe from the object's integer X/Y.

        ``b``/``c`` are pixel offsets (B = row, C = column) and the solid
        test is bit 7 of the post-expansion map cell (or of a dice block
        byte), exactly the ``rla`` the handler uses.
        """
        x = int(self.wx) + c
        y = int(self.wy) + b
        col = (x >> 3) & 0x1F
        row = y & 0xFF
        if row >= 0xE0:
            row = (row + (0xE0 if (b & 0x80) else 0x20)) & 0xFF
        row = (row >> 3) % C.MAP_ROWS
        if level.eff[row][col] & 0x80:
            return True
        return bool(level.block_bytes[row][col] & 0x80)

    def _sp1_move(self, dx_8_8, dy_8_8):
        """Apply the ROM's DX/DY 8.8 channels (sub_049D / sub_053D).

        X is a free mod-256 ring, Y wraps mod 224 (the 28-row name table).
        The values are signed 16-bit 8.8 fixed point (0xFE00 = -0x200).
        """
        if dx_8_8:
            if dx_8_8 >= 0x8000:
                dx_8_8 -= 0x10000
            self.wx = (self.wx + dx_8_8 / 256.0) % C.MAP_W_PX
        if dy_8_8:
            if dy_8_8 >= 0x8000:
                dy_8_8 -= 0x10000
            self.wy = (self.wy + dy_8_8 / 256.0) % C.VSCROLL_WRAP

    def _sp1_expire(self, level):
        """ROM 0x2AF1: TIMER16 reached 0."""
        a = (self.sp1_f21 + 1) & 0xFF
        if a < C.SPECIES1_F21_MAX:
            self._sp1_begin_transition(level, a)       # 0x2AF1 -> 0x2B08
            return
        self._sp1_wall_hit(level)                      # 0x2AF7 -> 0x2AF9

    def _sp1_wall_hit(self, level):
        """ROM 0x2AF9: wall hit (or f21 overflow)."""
        r = self._rand8()
        if r & 0x07 == 0:                              # 0x2AFB/0x2AFD
            self.sp1_t16 = C.SPECIES1_TIMER16          # 0x2B50
            return
        self.sp1_f18 = r & 0x04                        # 0x2B02/0x2B04
        self._sp1_begin_transition(level, 0)           # 0x2B07 xor a

    def _sp1_begin_transition(self, level, a):
        """ROM 0x2B08: enter state 0x12 and pick the next mode."""
        self.sp1_state = 0x12                          # 0x2B08
        self.sp1_f21 = a                               # 0x2B0C
        self.sp1_f19 = C.SPECIES1_TRANS_TIMER          # 0x2B0F: 0x0A
        idx = (self.sp1_f18 + self.sp1_flags) & 0x07
        self.sp1_flags = C.SPECIES1_DIR_TABLE[idx]     # 0x2B16..0x2B21
        b1, c1, b2, c2 = C.SPECIES1_PROBE_TABLE[self.sp1_flags & 0x03]
        # 0x2B2B..0x2B46: first probe solid -> flip DIR; else second probe
        # solid -> flip DIR; second probe empty -> keep DIR.
        if self._sp1_probe(level, b1, c1):
            self.sp1_flags ^= 0x01
        elif self._sp1_probe(level, b2, c2):
            self.sp1_flags ^= 0x01
        self.sp1_t16 = C.SPECIES1_TIMER16              # 0x2B50

    def _sp1_floor_transition(self, level):
        """ROM 0x2B89: fall/ledge/wall transition while in a fall mode."""
        self.pose = (self.sp1_flags + 2) & 0xFF        # 0x2B92/0x2B94
        self.sp1_flags = 3                             # 0x2B97
        self.sp1_state = 0x12                          # 0x2B9B
        self.anim_reload = 0x0A                        # 0x2B9F
        self.anim_timer = 0x0A                         # 0x2BA3
        self.sp1_f19 = C.SPECIES1_FLOOR_TIMER          # 0x2BA7: 0x12
        self.sp1_t16 = C.SPECIES1_TRANS_TIMER_B        # 0x2BAB: 0x39
        self.flags1 = 0                                # 0x2BAF
        self._sp1_move(0, C.SPECIES1_FALL_DY_8_8)      # 0x2B89: DY = +0x200

    def _sp1_ground_hit(self, level):
        """ROM 0x2B6D: ground hit while moving down -> bounce up."""
        r = self._rand8()
        self.sp1_flags = (r & 0x01) | 0x04             # 0x2B73..0x2B79
        self.pose = 8                                  # 0x2B7C
        self.sp1_f18 = self._rand8() & 0x04            # 0x2B80/0x2B84
        self.sp1_state = 0x12                          # 0x2B9B
        self.anim_reload = 0x0A
        self.anim_timer = 0x0A
        self.sp1_f19 = C.SPECIES1_FLOOR_TIMER
        self.sp1_t16 = C.SPECIES1_TRANS_TIMER_B
        self.flags1 = 0
        self._sp1_move(0, C.SPECIES1_JUMP_DY_8_8)      # 0x2B6D: DY = -0x200

    def _sp1_enter_hit(self):
        """ROM 0x2BC4: bullet hit -> state 0x13 hit reaction."""
        self.anim_mode = 5                             # 0x2BC4
        self.sp1_hit_timer = C.SPECIES1_HIT_TIMER      # 0x2BC8: +0x1D = 0x3C
        self.anim_reload = C.SPECIES1_HIT_ANIM         # 0x2BCC
        self.anim_timer = C.SPECIES1_HIT_ANIM          # 0x2BD0
        self.sp1_f19 = C.SPECIES1_HIT_LIFE             # 0x2BD4: +0x19 = 0x26
        self.sp1_state = 0x13                          # 0x2BD8
        self._hit_frame = True                         # no move this frame

    def _sp1_walk(self, level, d):
        """ROM 0x28DD (d = -1, left) / 0x2936 (d = +1, right)."""
        if self._hit_frame:
            self._hit_frame = False
            return
        self.sp1_t16 = (self.sp1_t16 - 1) & 0xFF
        if self.sp1_t16 == 0:
            self._sp1_expire(level)
            return
        lead = 0x10 if d > 0 else -1
        if self._sp1_probe(level, 0x04, lead) or \
                self._sp1_probe(level, 0x0C, lead):
            self._sp1_wall_hit(level)                  # 0x2AF9
            return
        g1 = self._sp1_probe(level, 0x14, 0)
        g2 = self._sp1_probe(level, 0x14, 8)
        if not g1 or not g2:
            self._sp1_move(d * C.SPECIES1_DX_8_8, 0)
            return
        # ground under both probes -> pop up and switch to the fall mode
        self.sp1_flags = 4 if d < 0 else 5             # 0x2923/0x297C
        self.anim_mode = 3                             # 0x2927/0x2980
        self.sp1_box_u = 0                             # 0x292B/0x2984
        self.body_h = 0x10                             # 0x292F/0x2988
        self._sp1_move(d * C.SPECIES1_DX_8_8,
                       C.SPECIES1_JUMP_DY_8_8)         # DX + DY = -0x200

    def _sp1_vertical(self, level, d):
        """ROM 0x29D8 (d = +1, down) / 0x298F (d = -1, up)."""
        if self._hit_frame:
            self._hit_frame = False
            return
        # 0x29D8/0x298F set +0x1B = 0/+0x1C = 8 for the first bullet probe and
        # +0x1B = 8/+0x1C = 0x10 for the second (the scene does the hit test);
        # the branch leaves +0x1B = 0, +0x1C = 0x10.
        self.sp1_box_u = 0
        self.body_h = 0x10
        self.sp1_t16 = (self.sp1_t16 - 1) & 0xFF
        if self.sp1_t16 == 0:
            self._sp1_expire(level)
            return
        if d > 0:
            # 0x2A08/0x2A13: probes at (Y+0x10, X+4) and (Y+0x10, X+0x0C)
            if self._sp1_probe(level, 0x10, 0x04) or \
                    self._sp1_probe(level, 0x10, 0x0C):
                self._sp1_ground_hit(level)            # 0x2B6D
                return
            self._sp1_move(0, C.SPECIES1_DY_8_8)       # 0x2C15: DY = +0x140
        else:
            # 0x29BF/0x29CA: probes at (Y-1, X+4) and (Y-1, X+0x0C)
            if self._sp1_probe(level, -1, 0x04) or \
                    self._sp1_probe(level, -1, 0x0C):
                self._sp1_wall_hit(level)              # 0x2AF9
                return
            self._sp1_move(0, -C.SPECIES1_DY_8_8)      # 0x2C0E: DY = -0x140

    def _sp1_fall(self, level, d):
        """ROM 0x2A21 (d = -1, left) / 0x2A89 (d = +1, right)."""
        if self._hit_frame:
            self._hit_frame = False
            return
        self.sp1_t16 = (self.sp1_t16 - 1) & 0xFF
        if self.sp1_t16 == 0:
            self._sp1_floor_transition(level)          # 0x2B89
            return
        lead = 0x10 if d > 0 else -1
        if self._sp1_probe(level, 0x04, lead) or \
                self._sp1_probe(level, 0x0C, lead):
            self._sp1_floor_transition(level)
            return
        if not self._sp1_probe(level, 0x14, lead):
            self._sp1_floor_transition(level)
            return
        if self._sp1_probe(level, 0x14, 0x04) or \
                self._sp1_probe(level, 0x14, 0x0C):
            self._sp1_move(d * C.SPECIES1_DX_8_8, 0)   # ground: walk only
            return
        # no ground -> fall and switch back to the walk mode
        self.sp1_flags = 0 if d < 0 else 1             # 0x2A72/0x2ADA
        self.pose = 0 if d < 0 else 1                  # 0x2A76/0x2ADE
        self.anim_mode = 3                             # 0x2A7A/0x2AE2
        self.sp1_box_u = 2                             # 0x2A7E/0x2AE6
        self.body_h = C.SPECIES1_BODY_H                # 0x2A82/0x2AEA
        self._sp1_move(d * C.SPECIES1_DX_8_8,
                       C.SPECIES1_FALL_DY_8_8)         # 0x2A6C/0x2AD4

    def _sp1_transition(self, level):
        """ROM 0x2C2A state 0x12: 10/18-frame pause, then back to state 1."""
        if not (self.flags1 & 0x01):
            self.anim_mode = 5                         # 0x2C7C
            self.flags1 |= 0x01                        # 0x05C0 script reload
            return
        if self._hit_frame:
            self._hit_frame = False
            return
        self.sp1_f19 = (self.sp1_f19 - 1) & 0xFF       # 0x2C3C
        if self.sp1_f19 != 0:
            return
        self.pose = self.sp1_flags                     # 0x2C40/0x2C43
        idx = (self.sp1_flags & 0xFE) // 2
        box_u, box_d, box_l, box_r = C.SPECIES1_BOX_TABLE[idx]
        self.sp1_state = 1                             # 0x2C53
        self.sp1_box_u = box_u                         # 0x2C57
        self.body_h = box_d                            # 0x2C5A
        self.sp1_box_l = box_l                         # 0x2C5D
        self.sp1_box_r = box_r                         # 0x2C60
        self.anim_mode = C.SPECIES1_ANIM_MODE          # 0x2C6B

    def _sp1_hit_reaction(self, level):
        """ROM 0x2C81 state 0x13: 60-frame hit pose, then state 0x14."""
        if self._hit_frame:
            self._hit_frame = False
            return
        if self.anim_mode != 0:                        # 0x2C94
            self.sp1_f19 = (self.sp1_f19 - 1) & 0xFF   # 0x2C9A
            if self.sp1_f19 != 0:
                return
            self.anim_mode = 0                         # 0x2C9E
            return
        self.sp1_hit_timer = (self.sp1_hit_timer - 1) & 0xFF   # 0x2CA3
        if self.sp1_hit_timer != 0:
            return
        self.sp1_state = 0x14                          # 0x2CA7
        self.sp1_f19 = C.SPECIES1_RECOVERY_TIMER       # 0x2CAB: 0x0D
        self.anim_mode = 1                             # 0x2CAF
        self.anim_timer = 1                            # 0x2CB3

    def _sp1_recovery(self, level):
        """ROM 0x2CB8 state 0x14: 13-frame recovery, then back to state 1."""
        if self._hit_frame:
            self._hit_frame = False
            return
        self.sp1_f19 = (self.sp1_f19 - 1) & 0xFF       # 0x2CC3
        if self.sp1_f19 != 0:
            return
        self.sp1_state = 1                             # 0x2CC7
        self.anim_mode = C.SPECIES1_ANIM_MODE          # 0x2CD3

    def _update_species1(self, level):
        """ROM 0x28BE terrain-following slider (species 1).

        0x28BE checks FLAGS1 bit0 and runs the 0x2BEE init on the first
        frame, then dispatches on FLAGS3 through the six-entry table at
        0x28D1.  The handler writes DX/DY directly (0xC028/0xC02A), never
        the shared l1EF4 walk step, so VX stays at the emerge value while
        the observed step is +-1.25 px/frame.  The shot/player tests are
        done by the scene; ``_hit_frame`` marks the frame a shot landed.
        """
        if not self._species1_initialised:
            self._init_species1()
            return
        if self.sp1_state == 0x12:
            self._sp1_transition(level)
            self.anim += 1
            return
        if self.sp1_state == 0x13:
            self._sp1_hit_reaction(level)
            self.anim += 1
            return
        if self.sp1_state == 0x14:
            self._sp1_recovery(level)
            self.anim += 1
            return
        s = self.sp1_flags
        if s == 0:
            self._sp1_walk(level, -1)
        elif s == 1:
            self._sp1_walk(level, 1)
        elif s == 2:
            self._sp1_vertical(level, 1)
        elif s == 3:
            self._sp1_vertical(level, -1)
        elif s == 4:
            self._sp1_fall(level, -1)
        elif s == 5:
            self._sp1_fall(level, 1)
        self.anim += 1

    def _shot_species1(self, shot_dir=None):
        """ROM bullet hit routing for species 1.

        The handler's per-branch bullet test checks the bullet's +0x17 bit1
        (copied from the player's direction, 0x182D/0x1830): a shot from
        behind gives the hit reaction, a shot from the front shrinks.

          0x2BBC (walk/fall left)  : bit1 -> shrink, else state 0x13
          0x2BE3 (walk/fall right) : bit1 -> state 0x13, else shrink
          0x2BC4 (move down)       : state 0x13
          0x1D69 (move up)         : shrink
        """
        bit1 = shot_dir is not None and shot_dir < 0
        s = self.sp1_flags
        if s in (0, 4):
            if bit1:
                self._begin_shrink(shot_dir)
                return True
            self._sp1_enter_hit()
            return True
        if s in (1, 5):
            if bit1:
                self._sp1_enter_hit()
            else:
                self._begin_shrink(shot_dir)
            return True
        if s == 2:
            self._sp1_enter_hit()
            return True
        if s == 3:
            self._begin_shrink(shot_dir)
            return True
        self._begin_shrink(shot_dir)
        return True

    # ------------------------------------------------------- species 6 (0x2285)
    def _init_species6(self):
        """ROM 0x233F first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x10, script 0xD2CC, ANIM_MODE = 7 (one-shot reload),
        VX = +-0x0140 (8.8 big-endian: +0x12 pixel byte, +0x13 fraction
        byte) at 0x2355/0x2359 (dir=1) or 0x235E/0x2362 (dir=0).
        +0x1D (TIMER_B) is NOT touched here: the spawner's per-copy stagger
        (1/5/9/13 for a batch of 4) must survive so the group members start
        their hop 0/4/8/12 frames apart (native round-2/round-11).
        """
        self.body_h = C.SPECIES6_BODY_H             # 0x233F: +0x1C = 0x10
        self._vx_8_8 = C.SPECIES6_VX_8_8            # 0x2355/0x235E: +-0x0140
        self.anim_timer = 0
        self.anim_reload = 0
        self.flags1 |= 0x01                         # 0x05C0 shape-reload "initialised"
        self._f17_bit2 = False                      # species 6 emerges with FLAGS3 bit2 clear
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
                self.pose = 1 if self.dir > 0 else 0  # 0x22FF/0x2301
                # 0x2304 writes ANIM_MODE (+0x02) = 3, NOT FLAGS1: the native
                # +0x01 byte for a species-6 object is only ever bit0|bit6.
                self.anim_mode = 3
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
        Then bit7 (airborne) is set and the FLAGS3 ground latch (bit1) is
        cleared (0x22EE ``and 0xFD`` runs on ix+0x17, not on FLAGS1), and the
        wall-hit flag (bit6, from l1ef4h) is checked for a direction flip.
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
        # 0x22E5: store vy, set bit7 (airborne) of FLAGS3, clear its bit1
        # (0x22EE ``and 0xFD`` operates on ix+0x17; FLAGS1 is untouched here)
        self._vy_acc = vy
        self.airborne = True                   # 0x22EC: or 0x80
        # 0x22F4: check wall hit (from l1ef4h)
        if self._wall_hit:
            self._turn()
            self.pose = 1 if self.dir > 0 else 0   # ROM 0x23C5/0x23CF
            self.anim_mode = 3                 # 0x2304: +0x02 = 3 (ANIM_MODE)

    # ------------------------------------------------------- species 7 (0x2424)
    def _sp7_band_idx(self):
        """Index of this monster's byte in the 0xD000 band (ROM 0x2442-0x2450).

        ``HL = 0xD000 + (ix+0x1F)*4 + (ix+0x20)-1``: the record index times
        four plus the 1-based batch position minus one.
        """
        return (self._spawn_rec * 4) + self._spawn_batch - 1

    def _init_species7(self):
        """ROM 0x2561 first-entry init (FLAGS1 bit0 clear).

        0x2561 +0x1B = 6, 0x2565 +0x1C = 0x10, 0x2569-0x257C if TIMER_B == 1
        set bit4 of this monster's 0xD000 band byte (the spawner's batch-0
        stagger latch; sub_079C gives TIMER_B = (L-B)*4+1), 0x257E script
        0xD315, 0x2586 ANIM_MODE = 7, 0x2590/0x2599 VX = +-0x0130.
        """
        self.body_h = C.SPECIES7_BODY_H            # 0x2565: +0x1C = 0x10
        self._sp7_f1b = C.SPECIES7_F1B_WALK        # 0x2561: +0x1B = 6
        # 0x2569-0x256D: `ld a,(ix+01dh); dec a; jr nz` -> only TIMER_B == 1
        if self.timer_b == 1:
            Enemy.DELAY_BAND[self._sp7_band_idx()] |= C.SPECIES7_BAND_STAGGER
        self._vx_8_8 = C.SPECIES7_VX_8_8           # 0x2590/0x2599: +-0x0130
        self.anim_mode = C.SPECIES7_ANIM_MODE_INIT  # 0x2586: +0x02 = 7
        self.pose = 1 if self.dir > 0 else 0        # emerge pose (walk facing)
        # 0x2561 does NOT touch FLAGS3: bit2 stays clear (the promotion
        # 0x1D60 masked it) until the first re-jump launch sets it
        # (0x24DD `or 0x84`), exactly like the native records.
        self._sp7_rejump_latch = False               # +0x17 bit4 clear
        self.flags1 |= 0x01                         # 0x05C0 script reload
        self._species7_initialised = True

    def _sp7_negate_vx_flip(self):
        """ROM 0x2480-0x2497 / 0x2502-0x2510 / 0x24D8: negate VX, flip DIR.

        The ROM does ``hl = 0; sbc hl,de`` on the signed 8.8 vx pair (negate)
        and then flips bit0 of FLAGS3 (the direction).  The engine stores the
        magnitude in ``_vx_8_8`` and the sign in ``dir``, so this is a dir flip.
        """
        self.dir = -self.dir

    def _sp7_land(self, level, band_idx):
        """ROM 0x246E-0x24A2: landing after the l1ef4h flight step.

        ``res 6,(hl)`` clears the band ready bit, +0x1B = 6, and the current
        integer X (+0x09) is compared with the take-off X (+0x19).  If they
        are equal the monster negates VX and flips direction (it landed back
        at its take-off column); either way the pose becomes the direction bit
        and ANIM_MODE becomes 3.
        """
        Enemy.DELAY_BAND[band_idx] &= ~C.SPECIES7_BAND_READY   # 0x246E
        self._sp7_f1b = C.SPECIES7_F1B_WALK                    # 0x2470
        x0 = int(self.wx) & 0xFF                               # 0x2475
        same = (x0 == (self._sp7_takeoff_x & 0xFF))            # 0x2478
        self._sp7_takeoff_x = x0                               # 0x247B
        self._landed = False                                   # engine flag
        if same:
            self._sp7_negate_vx_flip()                         # 0x2489/0x2492
        self.pose = 1 if self.dir > 0 else 0                   # 0x2498-0x249E
        self.anim_mode = 3                                     # 0x249E

    def _sp7_airborne(self, level, band_idx):
        """ROM 0x2463-0x24A2: airborne branch (l1ef4h then the landing test).

        ``exx; call l1ef4h; exx`` runs the shared 8.8 flight step; the exx
        pairs preserve HL (the band pointer) across it.  If the monster is
        still airborne after the step the handler returns; otherwise the
        landing block above runs.
        """
        self._update_flight(level)              # 0x2464: call l1ef4h
        self.anim += 1
        if self.airborne:                       # 0x2468-0x246D: bit7 still set
            return
        self._sp7_land(level, band_idx)         # 0x246E-0x24A2

    def _sp7_grounded(self, level, band_idx, band):
        """ROM 0x24A3-0x24C4: grounded band scan.

        If the current band byte has bit4 (spawner stagger) set the handler
        jumps to the re-jump scan at 0x24B8; otherwise it inspects the NEXT
        band byte (HL+1).  A set bit7 (a hit group member) or bit6 (a ready
        group member) sets the re-jump latch (+0x17 bit4) and TIMER_B = 4;
        neither set returns without moving (0x24AE ``ret z``).  The re-jump
        scan walks BACKWARD through the batch's band bytes looking for bit7
        or bit6 and falls through to the same latch.
        """
        if band & C.SPECIES7_BAND_STAGGER:          # 0x24A3: bit 4,a
            self._sp7_rejump_scan(band_idx)          # 0x24A5 -> 0x24B8
            return
        nxt = Enemy.DELAY_BAND[(band_idx + 1) & 0xFF]   # 0x24A7: inc hl
        if (nxt & C.SPECIES7_BAND_HIT) or \
                (nxt & C.SPECIES7_BAND_READY):       # 0x24A8/0x24AC
            self._sp7_set_rejump()                   # 0x24AF
            return
        # 0x24AE ret z: nothing to do this frame (stands still)

    def _sp7_rejump_scan(self, band_idx):
        """ROM 0x24B8-0x24C4: scan the batch's earlier band bytes.

        ``dec b; jr z,l24afh`` (the last batch member sets the latch), then
        walk HL backward while checking bit7 (hit) and bit6 (ready); either
        sets the latch, and exhausting the batch also falls through to it.
        """
        b = self._spawn_batch - 1                    # 0x24B8: dec b
        if b == 0:
            self._sp7_set_rejump()                   # 0x24B9 -> 0x24AF
            return
        hl = band_idx
        while b:
            hl = (hl - 1) & 0xFF                     # 0x24BB: dec hl
            v = Enemy.DELAY_BAND[hl]
            if v & C.SPECIES7_BAND_HIT:              # 0x24BC/0x24BE rlca
                self._sp7_set_rejump()
                return
            if v & C.SPECIES7_BAND_READY:            # 0x24C0/0x24C1
                return                               # ready -> run the re-jump
            b -= 1                                   # 0x24C2 djnz
        self._sp7_set_rejump()                       # 0x24C4 jr l24afh

    def _sp7_set_rejump(self):
        """ROM 0x24AF-0x24B7: set the re-jump latch and TIMER_B = 4."""
        self._sp7_rejump_latch = True                # 0x24AF: set 4,(ix+17)
        self.timer_b = C.SPECIES7_TIMER_B_REJUMP     # 0x24B3: +0x1D = 4

    def _sp7_rejump(self, band_idx):
        """ROM 0x24C6-0x24ED: re-jump countdown, then launch.

        ``dec (ix+01dh); ret nz`` holds for TIMER_B frames.  When it reaches
        0: +0x1B = 0, set bit6 of the band byte, vy = 0xFB00 (-5.0 px/f),
        FLAGS3 = (FLAGS3 & 0xED) | 0x84 (clear bits 1/4, set bits 2/7),
        pose = dir | 2, ANIM_MODE = 3.
        """
        self.timer_b = (self.timer_b - 1) & 0xFF     # 0x24C6
        if self.timer_b != 0:                        # 0x24C9 ret nz
            return
        self._sp7_f1b = C.SPECIES7_F1B_JUMP          # 0x24CA: +0x1B = 0
        Enemy.DELAY_BAND[band_idx] |= C.SPECIES7_BAND_READY  # 0x24CE
        self._vy_acc = C.SPECIES7_REJUMP_VY_8_8           # 0x24D0: 0xFB00 (-5.0)
        self._sp7_rejump_latch = False                # 0x24DB: and 0xED
        self._f17_bit2 = True                        # 0x24DD: or 0x84
        self.airborne = True                         # 0x24DD: bit7
        self.pose = (1 if self.dir > 0 else 0) | 2   # 0x24E2-0x24E6
        self.anim_mode = 3                           # 0x24E9

    def _sp7_band_countdown(self, level, band_idx, band):
        """ROM 0x24EE-0x253A: group hit countdown (band bit5 set).

        Decrements the low nibble each frame.  While it stays non-zero the
        handler falls back into the 0x245D airborne/grounded dispatch.  When
        it reaches zero: clear bit5, set bit6, negate VX, vy = 0xFB00, +0x1B
        = 0, flip direction, clear FLAGS3 bit2, set bit7, pose = dir | 2,
        ANIM_MODE = 3.
        """
        high = band & 0xF0                           # 0x24EE-0x24F1
        low = band & 0x0F                            # 0x24F2-0x24F5
        low = (low - 1) & 0x0F                       # 0x24F6
        Enemy.DELAY_BAND[band_idx] = high | low      # 0x24F7/0x24F8
        if low != 0:                                 # 0x24F9/0x24FA
            # 0x24FA jp nz,l245dh: re-dispatch this frame
            if self.airborne:                        # 0x245D bit 7
                self._sp7_airborne(level, band_idx)
            else:
                self._sp7_grounded(level, band_idx,
                                   Enemy.DELAY_BAND[band_idx])
            return
        v = Enemy.DELAY_BAND[band_idx] & ~C.SPECIES7_BAND_COUNTDOWN  # 0x24FD
        v |= C.SPECIES7_BAND_READY                    # 0x24FF
        Enemy.DELAY_BAND[band_idx] = v               # 0x2501
        self._sp7_negate_vx_flip()                    # 0x2502-0x2510
        self._vy_acc = C.SPECIES7_REJUMP_VY_8_8           # 0x2513: 0xFB00 (-5.0)
        self._sp7_f1b = C.SPECIES7_F1B_JUMP          # 0x251B/0x2536
        self._f17_bit2 = False                        # 0x2524: and 0xFD
        self.airborne = True                          # 0x2526: or 0x80
        self.pose = (1 if self.dir > 0 else 0) | 2    # 0x252B-0x252F
        self.anim_mode = 3                            # 0x2532

    def _update_species7(self, level):
        """ROM 0x2424 medium walker with group-coordinated re-jumps.

        Flow (all addresses static):
          0x2424  FLAGS1 bit0 clear -> init (0x2561) and return
          0x242B  bit6 of FLAGS1 set -> skip the timer; else dec TIMER_B,
                  return while non-zero, then set bit6
          0x2437  bullet test (scene); hit -> 0x253B band init + shrink
          0x243F  player test (scene)
          0x2442  band read at 0xD000 + rec*4 + batch-1
          0x2451  bit5 set -> 0x24EE group-hit countdown
          0x2456  FLAGS3 bit4 set -> 0x24C6 re-jump countdown
          0x245D  bit7 set -> 0x2463 airborne (l1ef4h + landing)
                  else     -> 0x24A3 grounded band scan
        """
        if not self._species7_initialised:
            self._init_species7()
            return
        # 0x242B-0x2436: wall-hit/timer latch is bit6 of FLAGS1
        if not (self.flags1 & 0x40):
            self.timer_b = (self.timer_b - 1) & 0xFF   # 0x242F
            if self.timer_b != 0:                      # 0x2432 ret nz
                return
            self.flags1 |= 0x40                        # 0x2433
        # 0x2437/0x243F: the scene already ran the shot/player tests; a shot
        # frame returns from 0x253B without moving (the flag is set by on_shot).
        if self._hit_frame:
            self._hit_frame = False
            return
        band_idx = self._sp7_band_idx()                # 0x2442-0x2450
        band = Enemy.DELAY_BAND[band_idx]              # 0x2450
        if band & C.SPECIES7_BAND_COUNTDOWN:           # 0x2451
            self._sp7_band_countdown(level, band_idx, band)  # 0x2453 -> 0x24EE
            return
        if self._sp7_rejump_latch:                     # 0x2456 bit 4
            self._sp7_rejump(band_idx)                 # 0x245A -> 0x24C6
            return
        if self.airborne:                              # 0x245D bit 7
            self._sp7_airborne(level, band_idx)        # 0x2461 -> 0x2463
            return
        self._sp7_grounded(level, band_idx, band)      # 0x2461 -> 0x24A3

    def _shot_species7(self, shot_dir=None):
        """ROM 0x253B-0x255E: group-hit band init + shrink.

        Sets bit7 of this monster's band byte.  With batch 1 it shrinks
        immediately; otherwise it walks back through the earlier batch bytes,
        setting bit4 and OR-ing 0x21/0x25/0x29/0x2D (the 1/5/9/13 countdown
        values with bit5) so the survivors jump in sequence, then shrinks.
        """
        b = self._spawn_batch - 1                      # 0x253B/0x253E
        idx = self._sp7_band_idx()                     # 0x253F-0x2547
        Enemy.DELAY_BAND[idx] |= C.SPECIES7_BAND_HIT   # 0x2549
        if b == 0:                                     # 0x254B/0x254D
            self._begin_shrink(shot_dir)
            return True
        idx = (idx - 1) & 0xFF                         # 0x2550
        Enemy.DELAY_BAND[idx] |= C.SPECIES7_BAND_STAGGER   # 0x2551
        a = C.SPECIES7_BAND_VALUES[0]                  # 0x2553: 0x21
        i = 0
        while b:
            Enemy.DELAY_BAND[idx] |= a                 # 0x2556/0x2557
            idx = (idx - 1) & 0xFF                     # 0x2558
            a = C.SPECIES7_BAND_VALUES[min(i + 1, 3)]  # 0x255A: +4
            i += 1
            b -= 1                                     # 0x255C djnz
        self._begin_shrink(shot_dir)                   # 0x255E -> 0x1D69
        return True

    # ------------------------------------------------------- species 2 (0x2367)
    def _init_species2(self):
        """ROM 0x23e8 first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x10, probe cols +0x1A = 1 / +0x1E = 14, ceiling probe
        row +0x21 = 1 (non-zero -> Y+0 in l1ef4h), ANIM_TIMER/RELOAD = 9,
        script 0xD2D7, ANIM_MODE = 5 (reload script), VX = +-0x0200
        (2.0 px/f, 8.8 big-endian at 0x2412/0x2416 or 0x241B/0x241F).
        The script reload (sub_0471h at 0x05C0) sets FLAGS1 bit0 on the
        same frame the init returns, so the next frame runs the handler body.
        """
        self.body_h = C.SPECIES2_BODY_H           # 0x23e8: +0x1C = 0x10
        self._probe_col_a = C.SPECIES2_PROBE_COL_A  # 0x23EC: +0x1A = 1
        self._probe_col_b = C.SPECIES2_PROBE_COL_B  # 0x23F0: +0x1E = 14
        self._probe_ceil_off = 0                   # 0x23F4: +0x21 = 1 -> Y+0
        self.anim_timer = C.SPECIES2_ANIM_TIMER    # 0x23F8: 9
        self.anim_reload = C.SPECIES2_ANIM_TIMER   # 0x23FC: 9
        self._vx_8_8 = C.SPECIES2_VX_8_8           # 0x2412/0x241B: +-0x0200
        self._f17_bit2 = False                     # species 2 emerges with bit2 clear
        self.flags1 |= 0x01                        # 0x05C0 script reload latch
        self._species2_initialised = True

    def _update_species2(self, level):
        """ROM 0x2367 continuous arc/bounce mover (2.0 px/f).

        Flow (all addresses static):
          0x2367  FLAGS1 bit0 clear -> init (0x23e8) and return
          0x236b  (init returns; script reload sets bit0 via 0x05C0)
          0x236e  call sub_069dh (bullet hit); hit -> 0x1D69 shrink
          0x2376  call sub_066bh (player hit test; engine: scene)
          0x2379  FLAGS1 bit5 set? -> 0x23BD wall-bounce timer
          0x2381  call l1ef4h (shared flight physics with species-2 probes)
          0x2384  ld b,(ix+017h); bit 7 (airborne)?
          0x2389  airborne -> 0x23A9 wall-bounce check
          0x238C  grounded: R&6 (0,2,4,6) -> table 0x23B5 vy
                   (0xFE00/0xFD00/0xFC00/0xFB00 = -2..-5 px/f),
                   set bit7 (airborne), clear bit2, fall through to 0x23A9
          0x23A9  bit 6 (wall hit)? -> set FLAGS1 bit5, TIMER_B = 10
          0x23BD  wall-bounce timer: dec TIMER_B; ret nz
          0x23C1  TIMER_B == 0: clear bit5, flip dir, pose = dir,
                   ANIM_TIMER = 1, negate vx (sbc hl,de)
        """
        if not self._species2_initialised:
            self._init_species2()
            return
        # 0x236E: bullet hit test (engine: scene runs on_shot before update)
        if self._hit_frame:
            self._hit_frame = False
            return
        # 0x2379: FLAGS1 bit5 = wall-bounce recovery latch
        if self.flags1 & 0x20:
            self._species2_wall_bounce_timer(level)
            return
        # 0x2381: shared flight physics (l1ef4h with species-2 probe offsets)
        self._update_flight(level)
        self.anim += 1
        # 0x2384-0x2389: airborne?
        if self.airborne:
            # 0x23A9: wall-bounce check (bit 6 from l1ef4h)
            if self._wall_hit:
                self._species2_wall_bounce_init()
            return
        # 0x238C: grounded -> random hop from the R&6 table at 0x23B5
        self._species2_hop()

    def _species2_hop(self):
        """ROM 0x238C..0x23A6: grounded hop setup.

        Reads the Z80 R register, masks to 0/2/4/6, and indexes the 4-entry
        vy table at 0x23B5 (0xFE00/0xFD00/0xFC00/0xFB00 = -2.0..-5.0 px/f).
        Then sets bit7 (airborne), clears bit2 (ceiling bounce active), and
        falls through to the wall-bounce check at 0x23A9.
        """
        r = self._rand8() & 0x06               # 0x238C: ld a,r; and 6
        vy = C.SPECIES2_HOP_VY_TABLE_8_8[r >> 1]  # index 0..3
        self._vy_acc = vy                       # signed 8.8 (-2..-5 px/f)
        self.airborne = True                     # 0x23A1: or 0x80
        self.flags1 &= ~0x04                     # 0x23A3: and 0xFD (clear bit2)
        self._f17_bit2 = False                   # FLAGS3 bit2 clear -> ceiling bounces
        # 0x23A9: wall-bounce check (b still holds modified FLAGS3)
        if self._wall_hit:
            self._species2_wall_bounce_init()

    def _species2_wall_bounce_init(self):
        """ROM 0x23AC-0x23B4: set the wall-bounce recovery latch.

        Sets FLAGS1 bit5 and TIMER_B = 10.  The next 10 frames decrement
        TIMER_B without moving; when it reaches 0 the direction flips and
        vx is negated (0x23C1-0x23E7).
        """
        self.flags1 |= 0x20                      # 0x23AC: set 5,(ix+001h)
        self.timer_b = C.SPECIES2_WALL_BOUNCE_TIMER  # 0x23B0: +0x1D = 10

    def _species2_wall_bounce_timer(self, level):
        """ROM 0x23BD..0x23E7: wall-bounce recovery countdown.

        Decrements TIMER_B; while non-zero the enemy holds still (ret nz).
        When it reaches 0: clears FLAGS1 bit5, flips the direction bit
        (ix+0x17 bit0), sets pose = dir, ANIM_TIMER = 1, and negates vx
        (sbc hl,de with HL=0 -> HL = -DE).
        """
        self.timer_b = (self.timer_b - 1) & 0xFF  # 0x23BD: dec (ix+01dh)
        if self.timer_b != 0:
            return                                 # 0x23C0: ret nz
        # 0x23C1: end of wall-bounce recovery
        self.flags1 &= ~0x20                     # res 5,(ix+001h)
        # 0x23C5-0x23CF: flip direction, set pose.  The engine keeps |vx|
        # in _vx_8_8 and applies dir for the sign, so the ROM's `sbc hl,de`
        # negation at 0x23DF is this dir flip (the magnitude is unchanged).
        self.dir = -self.dir                     # xor 001h on ix+017h
        self.pose = 1 if self.dir > 0 else 0    # and 001h -> ix+007h
        self.anim_timer = 1                      # 0x23D2: +0x05 = 1

    def _shot_species2(self, shot_dir=None):
        """ROM 0x236E/0x2373: bullet hit -> shrink (0x1D69).

        Species 2 shrinks on the first hit (no multi-hit reaction like
        species 3).  The 0x236E call to sub_069dh tests the bullet; if hit,
        0x2373 jumps to l1d69h (the shared shrink handler).
        """
        self._begin_shrink(shot_dir)
        return True

    def _species2_patterns(self):
        """(patterns) for the current species-2 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-2 script to RAM 0xD2D7
        (``02 02 02`` + 8 pattern bytes per frame = two frame_count-2 poses).
        The animation alternates between the two frames every ANIM_TIMER
        (9) frames.
        """
        rnd = self.round
        poses = atlas.species2_poses(rnd)
        if poses is None:
            # Not a shipped round/species combination: fail loudly instead of
            # painting the round-1 static atlas in a later round.
            raise KeyError('round %r has no species-2 script 0xD2D7' % (rnd,))
        # ROM 0x23CF stores the direction bit directly into the pose byte:
        # dir=1 (right) -> pose 1, dir=0 (left) -> pose 0.  The 0xD2D7
        # script is stored in that order (pose 1 = 0x3B.. right-facing,
        # pose 0 = 0x38.. left-facing) unlike the species-1/6 scripts.
        pose_idx = 1 if self.dir > 0 else 0
        if pose_idx >= len(poses):
            pose_idx = 0
        frame = (self.anim // max(1, self.anim_reload)) % 2
        if frame >= len(poses[pose_idx]):
            frame = 0
        return tuple(poses[pose_idx][frame])

    # ------------------------------------------------------- species 4 (0x25A2)
    def _init_species4(self):
        """ROM 0x2817 first-entry init (FLAGS1 bit0 clear).

        +0x1C = 0x0C, +0x1B = 0, ANIM_TIMER = 1, ANIM_RELOAD = 9,
        script 0xD266, ANIM_MODE = 5 (reload script), FLAGS3 &= 1 (keep the
        DIR bit), pose = DIR, VX = 0 (0x283E/0x2842: the walker is stationary
        until a branch writes the DX/DY frame channels).
        """
        self.body_h = C.SPECIES4_BODY_H            # 0x2817: +0x1C = 0x0C
        self.sp1_box_u = 0                          # 0x281B: +0x1B = 0
        self.anim_timer = C.SPECIES4_ANIM_TIMER     # 0x281F: +0x05 = 1
        self.anim_reload = C.SPECIES4_ANIM_RELOAD   # 0x2823: +0x06 = 9
        self.anim_mode = C.SPECIES4_ANIM_MODE       # 0x282F: +0x02 = 5
        self._vx_8_8 = C.SPECIES4_VX_8_8           # 0x283E/0x2842: VX = 0
        # 0x2833..0x2838: FLAGS3 &= 1 -> only the DIR bit survives; the low
        # three bits (the jump-table index) are therefore 0 (left) / 1 (right).
        self.sp4_set_flags3(0x01 if self.dir > 0 else 0x00)
        self.pose = 1 if self.dir > 0 else 0        # 0x283B: pose = FLAGS3 & 1
        self.sp4_state = 4
        self.sp4_timer_b = 0
        self.sp4_dx_8_8 = 0
        self.sp4_dy_8_8 = 0
        self.flags1 |= 0x01                         # 0x05C0 script reload latch
        self._species4_initialised = True

    def _init_species4_launch(self):
        """ROM 0x288D state-0x15 first-entry init.

        script 0xD2A9, ANIM_TIMER = 1, ANIM_RELOAD = 3, pose = !DIR,
        FLAGS3 = 0x82 (airborne + falling, DIR bit clear), ANIM_MODE = 5,
        probe columns +0x1A = 5 / +0x1E = 11.
        """
        self.anim_timer = C.SPECIES4_LAUNCH_ANIM_TIMER     # 0x2895: 1
        self.anim_reload = C.SPECIES4_LAUNCH_ANIM_RELOAD   # 0x2899: 3
        self.anim_mode = C.SPECIES4_LAUNCH_ANIM_MODE       # 0x28AB: 5
        self._probe_col_a = C.SPECIES4_PROBE_COL_A         # 0x28AF: 5
        self._probe_col_b = C.SPECIES4_PROBE_COL_B         # 0x28B3: 11
        # 0x289D..0x28A4: pose = (FLAGS3 & 1) ^ 1
        self.pose = 0 if self.dir > 0 else 1
        self.sp4_set_flags3(C.SPECIES4_LAUNCH_FLAGS3)      # 0x28A7: 0x82
        self._vy_acc = 0
        self.flags1 |= 0x01                     # 0x05C0 script reload latch
        self._species4_initialised = True

    # -- FLAGS3 (ix+0x17) helpers.  Species 4 uses the whole byte as an
    # 8-way locomotion index; the engine keeps it in sp4_flags3 and mirrors
    # bit0/bit6/bit7 into dir/_wall_hit/airborne so the shared code agrees.
    def sp4_set_flags3(self, f):
        self.sp4_flags3 = f & 0xFF
        self.sp4_mode = f & 0x07
        self.dir = 1 if (f & 0x01) else -1
        self._wall_hit = bool(f & 0x40)
        self.airborne = bool(f & 0x80)
        self._f17_bit2 = bool(f & 0x04)

    def _sp4_build_flags3(self):
        """Rebuild the FLAGS3 byte from the engine's state fields.

        Used after the shared ``_update_flight`` (ROM l1ef4h) has touched
        bit6 (wall) / bit7 (airborne) so the raw byte the handler dispatches
        on stays consistent.
        """
        f = self.sp4_mode & 0x07
        if self.dir > 0:
            f |= 0x01
        if self._f17_bit2:
            f |= 0x04
        if self._wall_hit:
            f |= 0x40
        if self.airborne:
            f |= 0x80
        return f

    def _sp4_probe(self, level, b, c):
        """ROM sub_0646h map probe from the object's integer X/Y.

        ``b`` is the signed row offset (added to Y), ``c`` the signed column
        offset (added to X); both are bytes (0xFC = -4).
        """
        x = int(self.wx) + c
        y = int(self.wy) + b
        col = (x >> 3) & 0x1F
        row = y & 0xFF
        if row >= 0xE0:
            row = (row + (0xE0 if (b & 0x80) else 0x20)) & 0xFF
        row = (row >> 3) % C.MAP_ROWS
        return bool(level.solid(col, row))

    def _sp4_sat_x(self):
        """Shadow-SAT X byte (0xC680 + satbase), ROM 0x2774..0x2784.

        ``sub_2774h`` reads ``(0xC600 + (ix+0x10))`` = the sprite X pair of the
        object's slot (``ix+0x10 = 0x80 | 2*slot`` so 0xC600 + that byte lands
        in the 0xC680 X/pattern table) and returns B=1 when the byte is in
        ``[0x60, 0x90)``.  That is the screen X (camera applied), so the engine
        uses ``(wx - cam) & 0xFF``.
        """
        return (int(self.wx) - int(self.cam)) & 0xFF

    def _sp4_sat_window(self):
        """ROM 0x2774: B = 1 when 0x60 <= SAT-X < 0x90, else 0."""
        x = self._sp4_sat_x()
        return 0x60 <= x < 0x90

    # -- shared branch tails (0x25F6 / 0x2608 / 0x2615 / 0x263D / 0x2676 /
    #    0x26A7 / 0x26E3).  Each returns True (the ROM tail is a ret).
    def _sp4_t_solid5(self):
        self.sp4_set_flags3(self.sp4_flags3 | 0x48)   # 0x2618: or 0x48
        self.sp4_timer_b = 1                           # 0x261D
        return True

    def _sp4_t_solid6(self):
        self.sp4_set_flags3(self.sp4_flags3 | 0x40)   # 0x260B: or 0x40
        self.sp4_timer_b = 17                          # 0x2610
        return True

    def _sp4_t_state15(self):
        self.sp4_state = 0x15                          # 0x26E3
        self.flags1 = 0                                # 0x26E7
        return True

    def _sp4_t_up(self):
        self.sp4_dy_8_8 = 0xFF00                       # 0x25F6: DY = -1.0
        return True

    def _sp4_t_down(self):
        self.sp4_dy_8_8 = 0x0100                       # 0x263D: DY = +1.0
        return True

    def _sp4_t_right(self):
        self.sp4_dx_8_8 = 0x0100                       # 0x2676: DX = +1.0
        return True

    def _sp4_t_left(self):
        self.sp4_dx_8_8 = 0xFF00                       # 0x26A7: DX = -1.0
        return True

    def _sp4_branch(self, level, mode):
        """The eight 0x25CC branches (indexed by FLAGS3 & 7).

        Probe offsets are signed byte pairs from ``ld bc,0xNNNN`` (B = high
        byte = row offset, C = low byte = col offset).  Order and targets are
        exactly the ROM's:
          [0] 0x268C  [1] 0x274A  [2] 0x25DC  [3] 0x26BC
          [4] 0x26EC  [5] 0x2652  [6] 0x2720  [7] 0x2622
        """
        if mode == 0:
            # 0x268C: (Y+12,X+4) -> 0x2615; (Y+20,X+4) -> 0x26A7;
            #         (Y+20,X+12) -> 0x2608; else 0x26E3
            if self._sp4_probe(level, 0x0C, 0x04):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0x14, 0x04):
                return self._sp4_t_left()
            if self._sp4_probe(level, 0x14, 0x0C):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 1:
            # 0x274A: (Y+12,X+12) -> 0x2615; (Y+20,X+12) -> 0x2676;
            #         (Y+20,X+4) -> 0x2608; else 0x26E3
            if self._sp4_probe(level, 0x0C, 0x0C):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0x14, 0x0C):
                return self._sp4_t_right()
            if self._sp4_probe(level, 0x14, 0x04):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 2:
            # 0x25DC: (Y+4,X+4) -> 0x2615; (Y+4,X-4) -> 0x25F6;
            #         (Y+12,X-4) -> 0x2608; else 0x26E3
            if self._sp4_probe(level, 0x04, 0x04):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0x04, 0xFC):
                return self._sp4_t_up()
            if self._sp4_probe(level, 0x0C, 0xFC):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 3:
            # 0x26BC: (Y+12,X+4) -> 0x2615; (Y+12,X-4) -> 0x263D;
            #         (Y+4,X-4) -> 0x2608; else 0x26E3
            if self._sp4_probe(level, 0x0C, 0x04):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0x0C, 0xFC):
                return self._sp4_t_down()
            if self._sp4_probe(level, 0x04, 0xFC):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 4:
            # 0x26EC: call 0x2774 (SAT Y < 0x80 -> 0x26E3); (Y+4,X+4) ->
            #         0x2615; (Y-4,X+4) -> 0x26A7; (Y-4,X+12) -> 0x2608;
            #         else 0x26E3
            if self._sp4_sat_window():
                return self._sp4_t_state15()
            if self._sp4_probe(level, 0x04, 0x04):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0xFC, 0x04):
                return self._sp4_t_left()
            if self._sp4_probe(level, 0xFC, 0x0C):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 5:
            # 0x2652: call 0x2774 (SAT Y < 0x80 -> 0x26E3); (Y+4,X+12) ->
            #         0x2615; (Y-4,X+12) -> 0x2676; (Y-4,X+4) -> 0x2608;
            #         else 0x26E3
            if self._sp4_sat_window():
                return self._sp4_t_state15()
            if self._sp4_probe(level, 0x04, 0x0C):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0xFC, 0x0C):
                return self._sp4_t_right()
            if self._sp4_probe(level, 0xFC, 0x04):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        if mode == 6:
            # 0x2720: (Y+4,X+12) -> 0x2615; (Y+4,X+20) -> 0x25F6;
            #         (Y+12,X+20) -> 0x2608; else 0x26E3
            if self._sp4_probe(level, 0x04, 0x0C):
                return self._sp4_t_solid5()
            if self._sp4_probe(level, 0x04, 0x14):
                return self._sp4_t_up()
            if self._sp4_probe(level, 0x0C, 0x14):
                return self._sp4_t_solid6()
            return self._sp4_t_state15()
        # mode == 7 (0x2622): (Y+12,X+12) -> 0x2615; (Y+12,X+20) -> 0x263D;
        #                     (Y+4,X+20) -> 0x2608; else 0x26E3
        if self._sp4_probe(level, 0x0C, 0x0C):
            return self._sp4_t_solid5()
        if self._sp4_probe(level, 0x0C, 0x14):
            return self._sp4_t_down()
        if self._sp4_probe(level, 0x04, 0x14):
            return self._sp4_t_solid6()
        return self._sp4_t_state15()

    def _sp4_wall_timer(self, level):
        """ROM 0x2785 wall-hit hold.

        ``dec TIMER_B``; while it is non-zero the handler stores +-0x0080
        (0.5 px/frame) into DX (FLAGS3 bit1 clear) or DY (bit1 set), sign
        taken from FLAGS3 bit0 (DIR).  When TIMER_B reaches 0 it indexes the
        16 x 5-byte table at 0x27C7 by ``FLAGS3 & 0x0F`` and installs the
        (DX, DY, FLAGS3) triple, sets pose = FLAGS3 and ANIM_TIMER = 1.
        """
        self.sp4_timer_b = (self.sp4_timer_b - 1) & 0xFF
        if self.sp4_timer_b == 0:
            dx, dy, f3 = C.SPECIES4_WALL_TABLE[self.sp4_flags3 & 0x0F]
            self.sp4_dx_8_8 = dx
            self.sp4_dy_8_8 = dy
            self.sp4_set_flags3(f3)
            self.pose = f3 & 0x01
            self.anim_timer = 1
            return
        de = 0x0080 if (self.sp4_flags3 & 0x01) else -0x0080
        if self.sp4_flags3 & 0x02:
            self.sp4_dy_8_8 = de & 0xFFFF
        else:
            self.sp4_dx_8_8 = de & 0xFFFF

    def _sp4_apply(self, level):
        """Apply the DX/DY frame channels (ROM sub_0471h / 0x049D / 0x053D).

        X is a free mod-256 ring; Y wraps mod 224.  Signed 8.8 values.
        """
        if self.sp4_dx_8_8:
            v = self.sp4_dx_8_8
            if v >= 0x8000:
                v -= 0x10000
            self.wx = (self.wx + v / 256.0) % C.MAP_W_PX
        if self.sp4_dy_8_8:
            v = self.sp4_dy_8_8
            if v >= 0x8000:
                v -= 0x10000
            self.wy = (self.wy + v / 256.0) % C.VSCROLL_WRAP

    def _update_species4(self, level):
        """ROM 0x25A2 slow ground walker.

        Flow (all addresses static):
          0x25A2  FLAGS1 bit0 clear -> init (0x2817) and return
          0x25A9  body_h = 0x10 (pre-bullet-test collision height)
          0x25AD  call sub_069dh (bullet hit) -> 0x1D69 shrink
          0x25B5  body_h = 0x08 (post-bullet-test collision height)
          0x25B9  call sub_066bh (player contact; engine: scene)
          0x25BC  FLAGS3 bit6 set -> 0x2785 wall-hit hold
          0x25C4  FLAGS3 & 7 -> 8-entry jump table at 0x25CC
        """
        # ROM OBJECT_JUMPTABLE dispatches state 0x15 to 0x2847 and state 4
        # to 0x25A2, so the launch handler must be selected before the
        # walker's FLAGS1-bit0 init test.  ROM 0x25A2's own guard is
        # FLAGS1 bit0 (the script-loaded latch); the state-0x15 landing tail
        # clears FLAGS1 (0x2880) so the walker re-runs the 0x2817 init on
        # the next frame, exactly like the ROM.
        if self.sp4_state == 0x15:
            self._species4_launch(level)
            return
        if not (self.flags1 & 0x01):
            self._init_species4()
            return
        self.body_h = 0x10                     # 0x25A9
        if self._hit_frame:                    # 0x25AD/0x25B2 (scene ran on_shot)
            self._hit_frame = False
            return
        self.body_h = C.SPECIES4_BODY_H_POSTBULLET   # 0x25B5
        # 0x25B9 player contact (engine: scene) / 0x25BC FLAGS3 bit6
        if self.sp4_flags3 & 0x40:
            self.sp4_dx_8_8 = 0
            self.sp4_dy_8_8 = 0
            self._sp4_wall_timer(level)        # 0x2785
            self._sp4_apply(level)
            self.anim += 1
            return
        # 0x25C4: FLAGS3 & 7 -> 0x25CC table
        self.sp4_mode = self.sp4_flags3 & 0x07
        self.sp4_dx_8_8 = 0
        self.sp4_dy_8_8 = 0
        self._sp4_branch(level, self.sp4_mode)
        self._sp4_apply(level)
        self.anim += 1

    def _species4_launch(self, level):
        """ROM 0x2847 state 0x15 (launch / fall recovery).

        Flow:
          0x2847  FLAGS1 bit0 clear -> init (0x288D) and return
          0x284E  bullet test -> 0x28B8 shrink (HL = 0x0400)
          0x2856  player contact test (engine: scene)
          0x2859  call l1ef4h (shared flight step)
          0x285C  airborne -> return
          0x2861  SAT Y < 0x80 -> FLAGS3 = 1 else 0
          0x2872  DY += 0xF800 (-8.0 px/f)
          0x287C  state = 4, FLAGS1 = 0, VY = 0
        """
        if not (self.flags1 & 0x01):
            self._init_species4_launch()
            return
        if self._hit_frame:                    # 0x284E/0x2853
            self._hit_frame = False
            return
        # 0x2859: shared flight step (gravity + probes + DX/DY commit).
        # l1ef4h sets/clears bit6 (wall) and bit7 (airborne) in ix+0x17, so
        # mirror the engine's flight fields back into the FLAGS3 byte.
        self._update_flight(level)
        self.anim += 1
        self.sp4_flags3 = self._sp4_build_flags3()
        if self.airborne:
            return
        # 0x2861..0x286F: SAT-X window -> FLAGS3 = 1, else 0
        self.sp4_set_flags3(0x01 if self._sp4_sat_window() else 0x00)
        # 0x2872: DY += 0xF800 (-8.0 px/f), then 0x287C state = 4,
        # FLAGS1 = 0, VY = 0.  The ROM has already integrated this frame's
        # flight move; the -8 px impulse is an extra world-Y step here.
        self.wy = (self.wy - 8.0) % C.VSCROLL_WRAP
        self.sp4_state = 4
        self.flags1 = 0
        self._vy_acc = 0

    def _shot_species4(self, shot_dir=None):
        """ROM 0x25B2/0x25AD: bullet hit -> shrink (0x1D69).

        The 0x25AD call to sub_069dh tests the bullet; on a hit 0x25B2 jumps
        to l1d69h.  Species 4 shrinks on the first hit (no multi-hit reaction).
        """
        self._begin_shrink(shot_dir)
        return True

    def _species4_patterns(self):
        """(patterns) for the current species-4 pose/facing, from the RAM script.

        The 0x1572 loader copies two scripts for species 4:
        * 0xD266 -- the walk script (``02 02 02`` + 8 poses x 2 frames x 4
          patterns).  The pose byte (ix+0x07) is ``FLAGS3 & 1`` (0 = left,
          1 = right).  The frame index alternates every ANIM_RELOAD (9)
          frames, exactly like the shared 0x057F animator.
        * 0xD2A9 -- the state-0x15 launch/landing script (``02 02 04`` + 2
          poses x 4 frames x 4 patterns).  The pose byte is ``!DIR`` (0 = right,
          1 = left), set by the 0x288D init.  The frame index alternates every
          ANIM_RELOAD (3) frames.

        The handler dispatches on ``self.sp4_state``: 4 -> walk script,
        0x15 -> launch script.  There is no fallback; both scripts are present
        in every round that loads species 4.
        """
        rnd = self.round
        if self.sp4_state == 0x15:
            poses = atlas.species4_launch_poses(rnd)
            if poses is None:
                # The extractor exposes 0xD2A9 for every round that loads
                # species 4, so this is a malformed call, not a shipped round.
                raise KeyError('round %r has no species-4 launch script '
                               '0xD2A9' % (rnd,))
            # Launch pose = !DIR (0 = right, 1 = left), set by 0x288D.
            pose = 0 if self.dir > 0 else 1
            frame = (self.anim // max(1, self.anim_reload)) % 4
        else:
            poses = atlas.species4_poses(rnd)
            if poses is None:
                raise KeyError('round %r has no species-4 script 0xD266'
                               % (rnd,))
            # Walk pose = DIR (0 = left, 1 = right), set by 0x2817.
            pose = 1 if self.dir > 0 else 0
            frame = (self.anim // max(1, self.anim_reload)) % 2
        if pose >= len(poses):
            pose = 0
        if frame >= len(poses[pose]):
            frame = 0
        return tuple(poses[pose][frame])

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
        """Ground support under the blob's feet (box bottom Y+BOX_D, plus the
        ROM's deep probe Y+BOX_D+8 that catches the penetration fix).

        Mirrors ROM 0x1EF4: the floor row below the body is solid, or the
        row eight pixels deeper (touched after the +0x20 row bias wraps to
        the map top).  Not to be confused with _shrink_wall_hit (side wall).
        """
        bx, by = (wx + C.SHRUNK_BODY_X_OFF, wy + C.SHRUNK_BODY_Y_OFF)
        cols = (int(bx) // C.TILE % C.MAP_COLS,
                (int(bx) + C.SHRUNK_BODY_W - 1) // C.TILE % C.MAP_COLS)
        for row_off in (C.SHRUNK_BODY_D, C.SHRUNK_BODY_D + 8):
            row = (int(by) + row_off) // C.TILE % C.MAP_ROWS
            if any(level.solid(c, row) for c in cols):
                return True
        return False

    # -- MAP_PROBE 0x0646: tile address with the row bias ----------------

    def _shrink_probe_solid(self, level, x, y, off_y=0):
        """ROM MAP_PROBE (sub_0646h): is the tile at (x, y) solid?

        Address = 0xC800 + ((y & 0xF8) after row-bias) / 8 * 32 + col.
        Row bias (0x0652-0x065E): if the biased Y byte reaches 0xE0 the ROM
        adds 0x20 for a POSITIVE probe offset (B = +8/+9/+17) and 0xE0 for a
        NEGATIVE one (B = 0xFE, the (X+4, Y-2) mid probe) - so the same
        absolute Y wraps to a different row depending on which probe ran.
        ``off_y`` is that signed B offset; the tile byte's bit 7 is the
        solid flag (ROM 0x1F46 `rla` / 0x1F82 `rlca`).
        """
        yb = y & 0xFF
        if yb >= 0xE0:                              # sub_0646h row bias
            yb = (yb + (0xE0 if off_y < 0 else 0x20)) & 0xFF
        row = (yb >> 3) % C.MAP_ROWS                # tile row, torus-wrapped
        col = (x >> 3) % C.MAP_COLS
        return bool(level.map[row][col] & 0x80)

    def _update_shrunk(self, level):
        """Shrunk-enemy bounce physics (ROM 0x1EF4 + 0x1DE5, frame-exact).

        The ROM's model stores vx/vy as 16-bit 8.8 accumulators (ix+0x12/13
        and ix+0x14/15).  Each frame the shared body 0x1EF4 runs:

          1. vy += 0x30 (gravity).  On 16-bit wrap or zero, flags bit1 := 1
             (falling).  If bit1 was already set AND vy_hi >= 5, vy is NOT
             stored (clamp at 5 px/f).
          2. C02A := vy (always - this is the Y integration velocity).
          3. If bit1 CLEAR (rising): probe (X+L, Y+0) / (X+R, Y+0).
             Solid -> C02A := 0 (Y frozen), vy := -vy (stored), bit1 toggled.
          4. If bit1 SET (falling): probe (X+L, Y+BOX_D) / (X+R, Y+BOX_D).
             Solid -> C02A := 0, bit7 := 0 (contact).
             Else probe (X+R, Y+BOX_D+8) / (X+L, Y+BOX_D+8).  Solid ->
             pen = (~(Y+BOX_D+1)) & 7;  if pen < vy_hi + 1:
             C02A := pen << 8 (Y frozen), bit7 := 0.
             If NEITHER the Y+BOX_D nor the Y+BOX_D+8 row is solid, nothing
             happens (Y moves by C02A = post-gravity vy).
          5. Horizontal: probe (X-1, Y+8) (facing left) or (X+8, Y+8)
             (facing right).  Solid -> flags bit6 := 1 (wall), C028 := 0.
          6. Bounce (0x1DE5, runs when bit7 is CLEAR = a vertical probe
             found solid): t = 3*vy / 4 (LOGICAL shifts).  If t in
             [0, 0x7F]: mid-probe (X+4, Y-2) sets vx := 0 or ±facing;
             vy := -0x80 ALWAYS.  Else vy := -t.  flags bit7 := 1, bit1 := 0.
             vx := 3*vx / 4 (ARITHMETIC shifts).
          7. Wall (bit6): vx := -vx, bit0 (facing) toggled.
          8. Y += C02A; X += C028.

        The Y coordinate is NEVER snapped.  Only the velocity is written;
        Y integrates C02A which may be 0 (frozen), pen<<8 (penetration
        fix), -vy (ceiling bounce), or the unmodified post-gravity vy.

        The "floor" the monster rests on in the ROM's shoot2 trace is map
        row 0 reached via the Y+17 deep probe's +0x20 row bias: once the
        monster's Y >= 207 (Y+17 >= 224), the deep probe wraps to row 0.
        The penetration rule freezes Y exactly when (~(Y+10)) & 7 < vy_hi+1,
        producing the ROM's sub-pixel micro-jitter limit cycle.

        All state is kept as 16-bit 8.8 ints internally; wx/wy are exposed
        as the truncated integer part (matching the ROM's ix+0x09/0x0B).
        The integer part of _shrink_wx_8_8/_shrink_wy_8_8 is re-synced from
        wx/wy at the start of each frame so that code which sets state to
        SHRUNK without calling _begin_shrink (e.g. manual test setup) still
        probes at the right world position.
        """
        # ---- 8.8 state ------------------------------------------------
        self._shrink_wx_8_8 = (int(self.wx) << 8) | (self._shrink_wx_8_8 & 0xFF)
        self._shrink_wy_8_8 = (int(self.wy) << 8) | (self._shrink_wy_8_8 & 0xFF)
        vx = self._shrink_vx_8_8          # 16-bit 8.8 world X velocity
        vy = self._shrink_vy_acc          # 16-bit 8.8 world Y velocity
        flags = self._shrink_flags
        falling = bool(flags & 0x02)      # bit1: falling flag
        x_full = self._shrink_wx_8_8      # 16-bit 8.8 world X
        y_full = self._shrink_wy_8_8      # 16-bit 8.8 world Y
        xi = x_full >> 8                  # ROM probes use integer bytes
        yi = y_full >> 8
        box_l = C.SHRUNK_BODY_X_OFF            # 1
        box_r = C.SHRUNK_BODY_X_OFF + C.SHRUNK_BODY_W - 1  # 6
        box_d = C.SHRUNK_BODY_D                # 9

        # C028 := vx at frame start (pre-bounce; ROM 0x1EFA), before the
        # bounce (0x1DE5) overwrites the stored vx for the NEXT frame.  On a
        # wall hit the ROM stores C028 := 0 (does not move into the wall this
        # frame - ROM 0x1FC1-0x1FCB).
        c028_pre = vx

        # ---- 1. gravity ------------------------------------------------
        old_vy = vy
        vy = (vy + C.SHRUNK_GRAVITY_8_8) & 0xFFFF
        if vy == 0 or vy < old_vy:            # wrapped past zero
            falling = True
        # clamp: if falling and vy_hi >= 5, keep old stored vy
        if falling and ((vy >> 8) & 0xFF) >= 5:
            vy = old_vy
        c02a = vy                              # Y integration velocity
        contact = False                        # bit7: contact this frame

        if falling:
            # ---- 4. falling: box-bottom probes -------------------------
            if (self._shrink_probe_solid(level, xi + box_l, yi + box_d)
                    or self._shrink_probe_solid(level, xi + box_r,
                                                yi + box_d)):
                c02a = 0                       # Y frozen
                contact = True
            else:
                # deep probe: Y + BOX_D + 8 (with row bias)
                dy8 = yi + box_d + 8
                if (self._shrink_probe_solid(level, xi + box_r, dy8)
                        or self._shrink_probe_solid(level, xi + box_l,
                                                    dy8)):
                    pen = (~(yi + box_d + 1)) & 7
                    if pen < ((c02a >> 8) & 0xFF) + 1:
                        c02a = pen << 8        # Y frozen
                        contact = True
        else:
            # ---- 3. rising: ceiling probes at Y + 0 --------------------
            if (self._shrink_probe_solid(level, xi + box_l, yi)
                    or self._shrink_probe_solid(level, xi + box_r, yi)):
                c02a = 0                       # Y frozen
                vy = (-vy) & 0xFFFF            # vy := -vy
                falling = not falling          # toggle bit1

        # ---- 5. horizontal probe --------------------------------------
        # ROM 0x1F89-0x1FC1: scan the leading edge column.  For a 1x1 sprite
        # ((ix+0x0F) == 1, measured for the mini) the start row is Y+8 and
        # the loop runs once; the column is boxR + 2 facing right, boxL - 2
        # facing left (0x1F93-0x1FA2).  The old code probed X+W+1 (one pixel
        # short of boxR+2), which missed walls the ROM bounces off.
        wall = False
        # The scan direction is the FACING bit, not the vx sign (ROM
        # 0x1F98 `bit 0,(ix+017)`): after a wall bounce vx is negative
        # while the facing has already been flipped, and testing the raw
        # 16-bit vx made 0xFEE0 look positive.
        if self.dir > 0:
            if self._shrink_probe_solid(level, xi + box_r + 2, yi + 8):
                wall = True
        else:
            if self._shrink_probe_solid(level, xi + box_l - 2, yi + 8):
                wall = True

        # ---- 6. bounce (only when a vertical probe found solid) --------
        if contact:
            # t = 3*vy/4 via LOGICAL shifts (ROM 0x1DEF-0x1DFE)
            vy_u = vy & 0xFFFF
            t = (((vy_u >> 1) & 0x7FFF) + ((vy_u >> 2) & 0x3FFF)) & 0xFFFF
            t_hi = (t >> 8) & 0xFF
            t_lo = t & 0xFF
            if t_hi == 0 and (t_lo & 0x80) == 0:   # t in [0, 0x7F]
                # mid probe (X+4, Y-2): vx := 0 or ±facing
                if self._shrink_probe_solid(level, xi + 4, (yi - 2) & 0xFF,
                                            off_y=-2):
                    vx = 0x0100 if self.dir > 0 else 0xFF00
                else:
                    vx = 0x0000
                vy = 0xFF80                        # vy := -0x80
            else:
                vy = (-t) & 0xFFFF                 # vy := -3vy/4
            falling = False                        # res bit1
            # vx := 3*vx/4 via ARITHMETIC shifts (ROM 0x1E47-0x1E54):
            # sra/rra pairs shift the sign bit in, so the result FLOORS
            # toward -infinity (a truncating int() was 1 LSB high for
            # negative vx - caught at f1414, ROM 0xFF86 vs engine 0xFF87).
            vx_s = vx if vx < 0x8000 else vx - 0x10000
            vx = ((vx_s * 3) // 4) & 0xFFFF

        # ---- 7. wall bounce --------------------------------------------
        if wall:
            vx = (-vx) & 0xFFFF
            self.dir = -self.dir
        # C028 := vx at frame start (pre-bounce), but on a wall hit the ROM
        # stores C028 := 0 (does not move into the wall this frame - ROM
        # 0x1FC1-0x1FCB).
        c028 = 0x0000 if wall else c028_pre

        # ---- 8. integrate ----------------------------------------------
        c02a_s = c02a - 0x10000 if c02a >= 0x8000 else c02a
        c028_s = c028 - 0x10000 if c028 >= 0x8000 else c028
        x_full = (x_full + c028_s) & 0xFFFF
        y_full = (y_full + c02a_s) & 0xFFFF
        x_int = (x_full >> 8) % C.MAP_W_PX
        y_int = (y_full >> 8) % C.VSCROLL_WRAP
        self.wx = float(x_int)
        self.wy = float(y_int)
        self._shrink_wx_8_8 = (x_int << 8) | (x_full & 0xFF)
        self._shrink_wy_8_8 = (y_int << 8) | (y_full & 0xFF)
        self._shrink_vx = (vx if vx < 0x8000 else vx - 0x10000) / 256.0
        self._shrink_vx_8_8 = vx & 0xFFFF
        self._shrink_vy_acc = vy & 0xFFFF
        # ROM record byte (ix+0x17): bit7 is set by the bounce train on
        # EVERY frame (0x1E39 `or 080h`); only the physics contact path
        # clears it mid-frame (0x1F85 `res 7`), and an airborne frame never
        # touches it.  So the stored byte always has bit7 set once the
        # shrink has started - verified against shoot2 k9/k10, whose +0x17
        # reads 0x81/0x80/0x82 (never below 0x80) for the whole trace.
        flags |= 0x80
        # bit0 is the facing: the ROM's wall bounce flips it (0x1E6B `xor 001h`)
        flags = (flags | 0x01 if self.dir > 0 else flags & ~0x01)
        flags = (flags | 0x02 if falling else flags & ~0x02)
        flags = (flags | 0x40 if wall else flags & ~0x40)
        self._shrink_flags = flags
        # engine-only: did THIS frame's physics find a vertical contact?
        self._shrink_on_ground = contact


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
        # ROM l1D69 sets C028 := C02A := 0x0400, so the common integrators
        # (sub_053dh / sub_049dh) add 0x400 to BOTH 8.8 positions: the +4/+4
        # knock that preserves the source's fractional bytes exactly (shoot2
        # k9 f1316->f1317: X 82.00->86.00; recap5 k9 f1466->f1467:
        # Y 7c.e0->80.e0 - fraction 0xE0 carried through the add).  The new
        # facing is the SHOOTER's (0x1D7A-0x1D8A: flags := pad bit | 0x80),
        # i.e. the bullet's travel direction, not the monster's old dir.
        frac_x = int(round((self.wx - int(self.wx)) * 256.0)) & 0xFF
        frac_y = int(round((self.wy - int(self.wy)) * 256.0)) & 0xFF
        x_int = (int(self.wx) & 0xFF) + 4
        y_int = (int(self.wy) & 0xFF) + 4
        if y_int >= 0xE0:                     # sub_049dh wrap, positive vy
            y_int = (y_int + 0x20) & 0xFF
        self._shrink_wx_8_8 = ((x_int & 0xFF) << 8) | frac_x
        self._shrink_wy_8_8 = ((y_int & 0xFF) << 8) | frac_y
        self._shrink_vx = (C.SHRUNK_VX_INIT_8_8 / 256.0) * d
        self._shrink_vx_8_8 = C.SHRUNK_VX_INIT_8_8 * d
        self._shrink_vy_acc = C.SHRUNK_KNOCKUP_VY_8_8 & 0xFFFF
        self._shrink_on_ground = False
        self.dir = d                          # face the shot direction
        self._shrink_flags = 0x80 | (1 if d > 0 else 0)   # bit7 set, bit0 facing
        self.body_h = C.SHRUNK_BODY_D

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
        shrink).  Species 1 uses the per-branch 0x2BBC/0x2BE3/0x2BC4/0x1D69
        routing (front hit -> shrink, back hit -> hit reaction).  Every
        other species shrinks on the first hit.
        """
        if self.state != self.ALIVE:
            return False
        if self.species == 1 and self.active:
            return self._shot_species1(shot_dir)
        if self.species == 3 and self.active:
            return self._shot_species3(shot_dir)
        if self.species == 6 and self.active:
            return self._shot_species6(shot_dir)
        if self.species == 2 and self.active:
            return self._shot_species2(shot_dir)
        if self.species == 7 and self.active:
            return self._shot_species7(shot_dir)
        if self.species == 4 and self.active:
            return self._shot_species4(shot_dir)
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
        """(patterns) for the current species-3 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-3 script to RAM 0xD2EA
        (five frame_count-2 2x2 poses).  Pose 0/1 are the walk cycle (0 =
        left-facing raw, 1 = right-facing mirrored) and the frame flips every
        ANIM_TIMER (0x12) frames; poses 2/3/4 are the 0x224C hit-reaction
        poses.  Native /tmp/sp/g_r11: pose 0 -> 0x48../0x50.., pose 1 ->
        0x4B../0x53..; the old static table was round-11-only (and its hit
        entry 0x40.. was species-7 art), which is why it is now read per round.
        """
        poses = atlas.species3_poses(self.round)
        if poses is None:
            raise KeyError('round %r has no species-3 script 0xD2EA'
                           % (self.round,))
        # The ROM draws the pose/frame of the last ANIMATION RELOAD, not the
        # handler's current POSE byte: the pattern bytes are only rewritten
        # when +5 (ANIM_TIMER) expires (sub_057F), so a pose change mid-cycle
        # (a hit, a landing turn) shows the previous block until then.  Native
        # /tmp/h2_*: the hit pose's block appears 5 frames after the shot and
        # the walk block follows a turn one reload later (g_r11 slot 9 f600
        # turn -> f601 reload).
        pose = min(self._anim_pose, len(poses) - 1)
        frame = min(self.anim_frame, len(poses[pose]) - 1)
        return tuple(poses[pose][frame])

    def _species1_patterns(self):
        """(patterns) for the current species-1 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-1 script to RAM 0xD200 (six walk
        poses, frame_count 1) and a transient/hit segment to 0xD21B
        (frame_count 2).  Poses 0-5 are the six walk/climb poses (0 walk-left,
        1 walk-right, 2 move-down, 3 move-up, 4 fall-left, 5 fall-right); the
        transient poses 6/7/8 (0x2B89 floor transition -> pose 6/7, 0x2B6D
        ground hit -> pose 8) and the state-0x13/0x14 hit reaction all come
        from the 0xD21B segment, where the pose stride is 2 frames.
        """
        rnd = self.round
        frame = (self.anim // max(1, self.anim_reload)) % 2
        trans = atlas.species1_transient_poses(rnd)
        if self.sp1_state in (0x13, 0x14):
            # hit reaction: transient pose 0/1 (facing) with 2-frame stride
            if trans is not None:
                return trans[self.pose & 0x01][frame]
        if self.pose >= 6:
            # transient poses 6/7/8 from the 0xD21B segment
            if trans is not None and self.pose < len(trans):
                return trans[self.pose][frame]
        walk = atlas.species1_walk_poses(rnd)
        if walk is None:
            raise KeyError('round %r has no species-1 script 0xD200' % (rnd,))
        return walk[self.pose % len(walk)][0]         # frame_count 1

    def _species6_patterns(self):
        """(patterns) for the current species-6 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-6 script to RAM 0xD2CC
        (``02 02 01`` + 8 pattern bytes = two frame_count-1 poses).  The pose
        byte (ix+0x07) IS the DIR bit (ROM 0x23C5/0x23CF after a wall flip and
        the 0x1D5B hatch copy), and script pose 1 is the mirrored right-facing
        set: native /tmp/sp/g_r2 slot 4/5, 3248 frames, every frame with
        FLAGS3 bit0 set moves +1.25 px/frame and draws 0x3B/0x39/0x3F/0x3D,
        every frame with it clear moves left and draws 0x38/0x3A/0x3C/0x3E.
        The pattern numbers differ per round (0x38.. in round 2, 0x98.. in
        round 24) because C054 accumulates across the round's descriptors.
        """
        poses = atlas.species6_poses(self.round)
        pose = 1 if self.dir > 0 else 0
        if poses is None:
            raise KeyError('round %r has no species-6 script 0xD2CC'
                           % (self.round,))
        if pose >= len(poses):
            pose = 0
        return poses[pose][0]                         # frame_count 1

    def _species7_patterns(self):
        """(patterns) for the current species-7 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-7 script to RAM 0xD315
        (four frame_count-1 poses).  The pose byte (ix+0x07) is
        ``dir | (2 if airborne/jumping else 0)`` (ROM 0x2498 landing, 0x24E2
        re-jump, 0x252B countdown), so pose 0/1 = walk left/right and 2/3 =
        jump left/right.  The pattern numbers differ per round (0x38.. in
        round 11, 0x78.. in round 47).
        """
        poses = atlas.species7_poses(self.round)
        pose = self.pose & 0x03
        if poses is None:
            raise KeyError('round %r has no species-7 script 0xD315'
                           % (self.round,))
        if pose >= len(poses):
            pose = 0
        return poses[pose][0]                         # frame_count 1

    def _species5_patterns(self):
        """(patterns) for the current species-5 pose/facing, from the RAM script.

        The 0x1572 loader copies the species-5 script to RAM 0xD328
        (``02 03 02`` + 12 pattern bytes per pose = two frame_count-2 2x3
        poses).  The walker init (0x2155) sets POSE = DIR bit and
        ANIM_TIMER/RELOAD = 0x0A, so pose 1 = right-facing (mirrored art),
        pose 0 = left-facing, and the frame flips every 10 frames.  Native
        /tmp/sp/g_r1 f00483+ confirms the 10-frame cadence and the pose/art
        mapping.  The ARTWORK is identical in every round - rounds
        1/6/17/27/38 all render the same pixels - only the script's VRAM
        pattern numbers differ per round (0x38.. in round 1, 0x48.. in
        round 6, 0x70.. in round 17) because C054 accumulates across the
        round's descriptors.
        """
        poses = atlas.species5_poses(self.round)
        if poses is None:
            raise KeyError('round %r has no species-5 script 0xD328'
                           % (self.round,))
        pose = 1 if self.dir > 0 else 0
        if pose >= len(poses):
            pose = 0
        frames = poses[pose]
        frame = (self.anim // max(1, self.anim_reload)) % len(frames)
        return tuple(frames[frame])

    def _mini_pattern(self):
        """The per-species 8x8 MINI sprite (ROM descriptor 0x2016).

        One descriptor covers both the emerge blob (state 0x11, handler
        0x1CF2) and the post-shot shrunk body (state 0x0F, handler 0x1D94):
        both enter at 0x1D15, the only place the script is written, and both
        set ``+0x07 := (ix+0x11) - 1``.  Descriptor 0x2016 in ROM is
        ``01 01 01`` (1x1, one pattern per pose) followed by the seven pose
        patterns ``11 0F 10 12 14 0E 13``, so species N wears pattern
        SHRINK_PATTERNS[N-1] - seven distinct 8x8 miniatures, no shared or
        fallback art.  Native evidence: evidence/enemy_mini_sprites.json
        (SAT pattern + framebuffer crop per species, emerge and post-shot).

        Kept as ``_egg_pattern`` too: the emerge blob and the shrunk body are
        the same ROM tile, so the older name still reads correctly.
        """
        return C.SHRINK_PATTERNS[(self.species - 1) % len(C.SHRINK_PATTERNS)]

    # the emerge blob and the shrunk body are the same descriptor 0x2016 tile
    _egg_pattern = _mini_pattern

    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        if self.state == self.COLLECTED:
            return
        x, y = self.screen_pos(cam, vscroll)
        if self.state == self.ALIVE and (
                not self.active or self.hatch_frame_pending):
            # ROM emerge state 0x11 (0x1CF2) AND the promotion (hatch) frame
            # 0x1D39: the 8x8 egg tile (descriptor 0x2016, pose = species-1).
            # The sprite pattern is only rewritten by the animation reload,
            # which the species handler runs on the frame AFTER the promotion,
            # so every species 1..7 still shows its own egg on the hatch frame
            # and the walker art only from the next one.  Native SAT evidence
            # (pattern byte of the object's first sprite):
            #   /tmp/sp/g_r1  f00466-f00482 species 5 -> 0x14 (egg, then the
            #                 f00483 0x3B.. 2x3 walker block)
            #   /tmp/sp/g_r11 f00469-f00485 species 7 -> 0x13 (egg on the
            #                 promotion frame f00485, walker 0x3B.. on f00486)
            #   species 1 -> 0x11 (g_r16 f00500+), 2 -> 0x0F (g_r3), 3 -> 0x10
            #   (g_r11 f00509+), 4 -> 0x12 (g_r4), 6 -> 0x0E (g_r2) -- 100
            #   rounds scanned, every species' egg constant across rounds.
            # The tile is drawn at the object's SAT position with the SMS +1
            # Y rule, exactly like every other sprite: the ROM's sprite writer
            # (sub_04BBH/sub_055BH) emits SAT Y = object Y - vscroll and the
            # VDP displays it one row lower.  Verified pixel-exact against the
            # emulator framebuffer at the SAT position for all seven species
            # (evidence/enemy_mini_sprites.json -> emerge records, offset
            # (0, +1)).
            surf.blit(atlas.sprite_pattern(self._egg_pattern(), spr_pal),
                      (x, y + 1))
            return
        if self.state in (self.DYING, self.SHRUNK):
            # ROM shrink state 0x0F (0x1D15): the same descriptor 0x2016 at
            # pose = species-1, drawn as a single 8x8 at the object's own SAT
            # position (the ROM rewrites the 1x1 block in place - it does NOT
            # centre it in the old 16x24 footprint).  Native
            # /workspace/dice/dyn/shoot2 f01312+ and the poked post-shot
            # records in evidence/enemy_mini_sprites.json both put the tile at
            # SAT + (0, +1), the same rule as the walker blocks.
            img = atlas.sprite_pattern(self._egg_pattern(), spr_pal)
            surf.blit(img, (x, y + 1))
            return
        if self.species == 1:
            # species 1: 16x16, per-round art bank (ROM 0x1572 + script
            # 0xD200 loaded from ROM 0x1658).  Poses come from the handler
            # state; species1_block resolves the script's VRAM numbers to
            # the round's reloaded bank (base set and/or descriptor chunks).
            # The artwork is shared across rounds; only the numeric VRAM
            # placement of the script differs per round.
            pats = self._species1_patterns()
            img = atlas.species1_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 3:
            # species 3: 16x16, per-round art bank (ROM 0x1572).  The pattern
            # sets are the four 8x8 tiles of the 2x2 block; the bank resolves
            # them to this round's reloaded art (same artwork every round,
            # different VRAM numbers).
            pats = self._species3_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 6:
            # species 6: 16x16, per-round art bank (ROM 0x1572).  The pattern
            # sets are the four 8x8 tiles of the 2x2 block; pose 0/1 selects
            # the facing direction (same artwork every round, different VRAM
            # numbers: 0x38.. in round 2, 0x98.. in round 24).
            pats = self._species6_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 2:
            # species 2: 16x16, per-round art bank (ROM 0x1572).  The pattern
            # sets are the four 8x8 tiles of the 2x2 block; pose 0/1 selects
            # the facing direction, and the animation alternates between the
            # two frames of the 0xD2D7 script every ANIM_TIMER frames (same
            # artwork every round, different VRAM numbers).
            pats = self._species2_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 7:
            # species 7: 16x16, per-round art bank (ROM 0x1572 + script
            # 0xD315).  Pose 0/1 = walk left/right, 2/3 = jump left/right
            # (same artwork every round, different VRAM numbers: 0x38.. in
            # round 11, 0x78.. in round 47).
            pats = self._species7_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 4:
            # species 4: 16x16, per-round art bank (ROM 0x1572).  The script
            # 0xD266 has 8 poses x 2 frames; pose 0/1 is the facing direction
            # (FLAGS3 & 1) and the frame alternates every ANIM_RELOAD (9)
            # (same artwork every round, different VRAM numbers).
            pats = self._species4_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))               # +1: SMS sprite Y rule
            return
        if self.species == 5:
            # species 5: 16x24, per-round art bank (ROM 0x1572 + script
            # 0xD328).  Six patterns per pose; pose = facing, frame flips
            # every ANIM_RELOAD (0x0A) frames.  The artwork is one and the
            # same in every round - rounds 1/6/17/27/38 all render identical
            # pixels - only the script's VRAM pattern numbers differ
            # (0x38.. in round 1/27, 0x48.. in round 6, 0x70.. in round 17).
            pats = self._species5_patterns()
            img = atlas.enemy_block(self.round, pats, spr_pal)
            surf.blit(img, (x, y + 1))           # +1: SMS sprite Y rule
            return
        raise ValueError('no draw path for species %r' % (self.species,))


class EnemyManager:
    """Container for the live monsters; the round-clear rule is the dice
    scheduler's, not a group table.

    ROM 0x071D reads the die records at 0xCB82 (per-record collected count
    0xCB83+16k, required 0xCB89+16k, done flag 0xCB8A+16k) and DiceManager
    owns them, so there is no engine-side group table to mirror: the hatched
    monsters are appended here and the level entity list only holds dice
    blocks (types 0-6).  Types 7-15 are invalid shipped data and never spawn
    anything.  ``self.groups`` stays for the tests that drive the round-clear
    predicate directly.
    """

    def __init__(self, level, rng=None):
        self.enemies = []
        self.groups = []          # list of dicts {required, collected, done}
        self.rng = rng            # landing-turn RNG (None -> the random module)
        self.round = getattr(level, 'index', None)
        self.cam = 0              # PlayScene sets this; 0 matches the tests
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
            e.cam = self.cam
            e.update(level)

    def round_clear(self):
        return (all(g['collected'] >= g['required'] for g in self.groups)
                and all(g['done'] for g in self.groups))

    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        for e in self.enemies:
            e.draw(surf, cam, spr_pal, vscroll)
