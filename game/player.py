"""Player: state-machine walker with a faithful ROM jump, brick breaking,
shooting.

Vertical model (reverse-engineered from the SMS ROM and validated FRAME-BY-FRAME
against /workspace/jumpdyn/jump_trace.csv and the probe dumps in
/workspace/jumpdyn/runs - see VERIFICATION.md "Jump implementation"):

* The sprite NEVER moves during a jump: screen Y stays 86 (ROM 0x1787: the
  grounded check is object Y == 0x56) and screen X stays 120.  A jump moves
  the WORLD: the vertical camera byte (RAM 0xC023 / VDP reg 9) is advanced
  every frame by the *integer part* (floor) of the signed 8.8 velocity
  accumulator, wrapping mod 224 (the 28-row name table).  The maze is a torus
  that wraps on both axes, so the world scrolls down as the player rises.
* Jump trigger: RISING EDGE of pad button 1 (input name 'a') only, only while
  grounded (object state < 9; grounded = state 0/8) and at the anchored
  screen Y 86.  Airborne state 9 cannot re-trigger (no double jump, no
  buffering: a press made in the air is dropped, and holding through landing
  is not a new edge - measured c2_double / e7_uphold_b).  On trigger: state
  0xC200 = 9 (ROM 0x183A) and the velocity accumulator = 0xFD20
  (ROM 0x1A05/0x1A01) = -2.875 px/frame.
* Frame pipeline (exactly as measured; c1_b500 matches byte-for-byte):
    trigger frame: acc = 0xFD20, NO scroll advance, no collision tests;
    every later frame: acc += 0x20 (ROM 0x1A32-0x1A3E, +0.125 px/f^2);
      on the negative->positive wrap the phase flips to "descending" and the
      accumulator low byte is zero (that single rule produces the measured
      8-frame apex hang, f520-f527, with no special-case timer);
      descending: acc is clamped to 4/5/6 px/f (ROM 0x1A20-0x1A2B: Up/none/
      Down; the normal jump peaks at 3.5 px/f so the clamp only engages on
      long falls);
      vscroll += floor(acc)  (the high byte of the signed 8.8 accumulator);
      ascent: if the ceiling cell is solid -> acc = 0, phase = descending
      (ROM 0x1AFD-0x1B0E; measured walk_b: the rise stops after 9 px under
      the round-1 ceiling/dice);
      descent: if the feet cell is solid -> land: state 9 -> 8 (ROM 0x1AA2)
      and vscroll snaps to the solid row boundary (measured landings at
      vscroll 16/16/48/80).
* Collision cells (ROM sub_0630 + the DE offsets): row = ((vscroll + D) mod
  224) >> 3; the columns are the INSET vertical box edges ((126+cam) mod 256)
  >> 3 and ((129+cam) mod 256) >> 3 for every vertical probe, and the OUTER
  edges ((124+cam) >> 3, ((131+cam) >> 3) for the horizontal walk probe:
    support  sub_186dh  DE 0x707E/0x7081  D = 0x70 (feet, 86 + 26)
    ceiling  l1adch     DE 0x5E7E/0x5E81  D = 0x5E (head + 8)
    landing  l1a60      DE 0x6E7E/0x6E81 + 0x767E/0x7681  D = 0x6E / 0x76
    walk blk sub_18a8h  DE 0x607C/0x6083  D = 0x60 (rows r, r+1; the airborne
             path l1aa6h probes 3 rows) - OUTER 124/131 columns.
  Solidity = map byte & 0x80 (0x80-0x83, the expanded 0x81/0x82 cells and the
  entity-block bytes such as the dice 0x90/0x91/0x92 - measured: the walk_b
  bump hit dice byte 0x92).  The ceiling and 0x76-landing probes also apply
  the ROM sub-tile rule (a vs the velocity high byte, 0x1AF1/0x1A88) so a
  bump/landing only fires when the velocity would cross the tile boundary;
  a = (-vscroll) mod 8 on landing, so the advance snaps to the row base
  (measured landings at vscroll 16/48/80/208).
* State 10 = falling (walked off a ledge / fell through a hole): entered from
  the grounded support check (ROM sub_186Dh, the same feet cells), the
  accumulator re-initialised to +2.875 px/f (measured 0x02E0 at c5_walkL
  f534) on the frame after the transition, then the same
  gravity/advance/landing pipeline.  Falls wrap on the 224 px torus and land
  on the first solid row (measured c5_walkL: two 32 px falls, landings at
  vscroll 48 and 80) - there is no pit death in the jump/fall path.
* Horizontal during a jump (ROM walk handler 0x1799-0x17F8, re-measured
  frame-by-frame on runs e1_release / e2_reverse / e3_stand_then_right /
  c4_left / c5_walkL / walk_b): the handler has NO state gate.  A held L/R
  walks that way on the ground AND in the air, and with no direction held an
  airborne player keeps walking in the last direction (the "latch"
  0xC21F, set at the press by 0x1842-0x1850 and by every applied step at
  0x17B1/0x17CB) while a grounded one stops (0x17FA).  The jump therefore
  drifts at the walk speed 1.25 px/frame for the WHOLE arc - rise, apex and
  fall - e.g. c4_left: camera 0 -> 70 px over the 57 airborne frames
  (f460-f507), per-frame deltas +1,+1,+1,+2 throughout; e1_release: the drift
  continues after the direction is released at f510; e2_reverse: holding the
  opposite direction reverses the drift after a one-frame penalty (0x17A5/
  0x17BF clear the opposite latch bit and 0x17FA zeroes the accumulator, so
  f510 does not move and f511 is the first step the other way).
  The walk accumulator is the ROM's 8.8 byte 0xC213 (+0x140 per frame, ROM
  0x1796): the step is 1.25 px and the phase carries across ground <-> air.
  The wall-block clear (l1aceh 0x1ACE) IS modelled - see the horizontal
  walk block test note above.
* Horizontal walk block test (ROM sub_18a8h 0x18A8 + l1aa6h 0x1AA6 +
  l1ab8h/l1aceh 0x1AB8/0x1ACE): the walk handler probes ONE column - the
  leading edge of the 12 px collision box (screen x 131 walking right = DE
  0x6083, screen x 124 walking left = DE 0x607C) - evaluated at the
  frame-START camera (the ROM applies the scroll delta to 0xC022 only
  afterwards, 0x0434).  The row window is STATE-DEPENDENT: grounded frames
  (and the airborne INIT frame, via l19a1h) use sub_18a8h's TWO rows
  (`ld b,002h` at 0x18B8) covering screen y 96..111 (r = (vscroll + 0x60) mod
  224 >> 3, r+1); airborne frames use l1aa6h's THREE rows (`ld b,003h` at
  0x1AB6) covering screen y 96..119 (r, r+1, r+2).  Native: sweep_b_walk
  f474-f478 stalls the drift at cam 30 with only row r+2 solid (the dice
  block at col 20) - a 2-row probe would not block.
  Solidity is a plain `bit 7,(hl)` on the map byte: 0x80-0x83, the expanded
  0x81/0x82 cells and the entity-block bytes ALL block - there is NO 0x83
  exemption.  The head band (screen y 86..95) is NOT probed, so 0x83 platform
  bricks at head height (round 1 row 12) still pass a grounded walk while a
  0x83 column in the lower band blocks it (round 2's staircase walls are all
  0x83 columns - that is the "walk through vertical walls on level 2" bug:
  the old engine's `not is_brick` exemption made every round-2 vertical wall
  walk-through-able, and its 3 sprite rows falsely blocked round-1 walks at
  cam 49 where the ROM walks freely).
  A solid probe clears the pending scroll delta + the 8.8 walk accumulator
  (0xC212/0xC213) + the direction latch (0xC21F) at l1aceh, which freezes the
  drift for the frame(s) the window overlaps a floor/wall (measured: the
  frame right after the press, f461 of c4_left/c5_walkL/walk_b, e5_stand_left
  f502, f474-f478 of sweep_b_walk, and f464-f471 of walk_b under the
  ceiling) and restarts a fresh 5 px / 4 f cadence on the next free step.
* Death (0xC026 machine: 3 -> 0 hidden -> 1 float): the hidden phase draws
  nothing; at the 0 -> 1 transition the ROM REWRITES VRAM sprite patterns
  21-38 with the white ghost art (measured d_play f00868: VRAM 21-38 change,
  pixels use only palette index 4 = white), then the SAT slots 7-12 cycle
  (21..26) -> (27..32) -> (33..38) every 7 frames while the ghost floats up
  at 0.625 px/frame (5 px per 8 frames, measured idle2 f747-f883).  The
  engine composes the same three poses from atlas.death_pattern() (the
  death-time VRAM copies), so the rendered ghost is pixel-identical to the
  emulator (verified 0/130 px mismatch vs d_play/f00880.ppm).
"""
import pygame

import game.constants as C
from game import atlas


class Player:
    # state ids mirror the ROM player record RAM 0xC200:
    # 0 = standing, 8 = walking/grounded, 9 = jump, 10 = falling.
    # Death reuses the separate 0xC026 machine (0 = hidden, 1 = float).
    STATE_IDLE = 0
    STATE_GROUNDED = 8
    STATE_JUMP = 9
    STATE_FALL = 10
    STATE_HURT = 0                          # death: hidden (0xC026 = 0)
    STATE_FLOAT = 1                         # death: float (0xC026 = 1)

    # 8.8 fixed point velocity constants (ROM 0x1A05/0x1A01 and 0x20 gravity)
    V_INIT_JUMP = 0xFD20                    # -2.875 px/frame
    V_INIT_FALL = 0x02E0                    # +2.875 px/frame
    V_GRAVITY = 0x20
    V_WRAP = 0x10000
    # ROM 0x1794-0x17F8: horizontal walk accumulator.  Every walking frame the
    # handler does hl = 0x00:frac +- 0x140 and applies the high byte (1 or 2
    # px, negative going right) to the scroll; the low byte keeps the fraction
    # (0xC213, +-0x40 per step).  MEASURED: left starts +1,+1,+1,+2 and right
    # starts -2,-1,-1,-1 from a zeroed accumulator (e5_stand_left f500 = +1,
    # e3_stand_then_right f505 = -2, walk_b f460 = -2), 5 px / 4 frames.
    V_WALK = 0x140                          # 1.25 px/frame in 8.8 fixed point
    WALK_FRAC_STEP = 0x40                   # the low-byte increment of V_WALK

    # Player sprite pattern tuples (SAT slots 7-12, 2x3 of 8x8; order
    # top-left, top-right, mid-left, mid-right, low-left, low-right).
    # Measured from the emulator: the ROM keeps SEPARATE pattern data for
    # each facing (SMS sprites cannot be flipped), so facing is chosen by
    # which tuple we draw - there is no runtime mirroring.
    #   right walk frame 1 = (36,34,40,38,44,42), frame 2 = (24,22,28,26,32,30)
    #   left  walk frame 1 = (33,35,37,39,41,43), frame 2 = (21,23,25,27,29,31)
    # Frame 2 is the held idle/standing pose (measured: 218+ frames constant
    # in idle2 f451-f744 and idr f481-f699).
    RIGHT_WALK_A = (36, 34, 40, 38, 44, 42)
    RIGHT_WALK_B = (24, 22, 28, 26, 32, 30)
    LEFT_WALK_A  = (33, 35, 37, 39, 41, 43)
    LEFT_WALK_B  = (21, 23, 25, 27, 29, 31)

    # Animation-script command (ROM sub_057fh dispatches on ix+0x02 & 3).
    # 0 = hold, 1 = walk cycle, 3 = jump/fall hold (the running pose).
    POSE_CMD_HOLD = 0
    POSE_CMD_WALK = 1
    POSE_CMD_AIR = 3

    def __init__(self):
        self.reset(86, facing_left=True)

    def reset(self, y=86, facing_left=True):
        self.x = C.PLAYER_SCREEN_X            # screen X, always 120
        self.y = y                            # screen Y, always 86 except death
        self.vacc = 0                         # signed 8.8 velocity accumulator
        self.vphase = 0                       # 0 = ascent, 1 = descent (0xC217)
        self.jsub = 0                         # jump init frame pending
        self.fsub = 0                         # fall init frame pending
        self.vscroll = C.VSCROLL_Y            # vertical camera byte (RAM 0xC023)
        self.facing_left = facing_left
        self.anim_timer = 0
        self.anim_index = 0
        self.state = self.STATE_GROUNDED
        self.float_timer = 0
        self.fire_cooldown = 0
        self.walk_anim_frame = 0
        self.walk_frac = 0                    # 8.8 fraction byte of the walk
                                              # accumulator (ROM 0xC213)
        self.pending_scroll = 0
        self.air_dir = 0                      # direction latch (ROM 0xC21F)
        # animation script state (ROM object 0xC200: ix+0x04 pose, ix+0x05
        # frame counter, ix+0x02 low bits command).  The pose selects the
        # SAT block: 0 = standing (21,23.. / 24,22..), 1 = running
        # (33,35.. / 36,34..) - see C.POSE_* and game/constants.py.
        self.pose = C.POSE_STANDING           # ROM ix+0x04
        self.pose_timer = C.POSE_TIMER_RELOAD  # ROM ix+0x05
        self.pose_cmd = self.POSE_CMD_HOLD    # ROM ix+0x02 & 3
        self.walk_flag = False                 # ROM ix+0x02 bit 7 (walk flag)
        self.ground_init = False              # ROM: the state-8 init is due

    # ------------------------------------------------------------- geometry
    @property
    def rect(self):
        return (self.x, self.y, C.PLAYER_W, C.PLAYER_H)

    def sprite_row(self):
        """Name-table row of the sprite top: ((vscroll + 86) mod 224) >> 3."""
        return ((self.vscroll + C.PLAYER_SCREEN_Y) % C.VSCROLL_WRAP) // C.TILE

    def body_rows(self, vscroll=None):
        """Tile rows the sprite overlaps (torus-wrapped, vscroll-aware).

        The three map rows that the 24 px sprite (screen y 86..109) covers.
        Kept for tests/telemetry; the ROM's horizontal block test does NOT
        use these rows - see :meth:`walk_rows`.
        """
        if vscroll is None:
            vscroll = self.vscroll
        r0 = ((vscroll + C.PLAYER_SCREEN_Y) % C.VSCROLL_WRAP) // C.TILE
        return [(r0 + i) % C.MAP_ROWS for i in range(3)]

    def rows(self, vscroll=None):
        """ROM sub_18a8h probe rows: the two map rows covering screen y
        96..111 - the lower half of the 26 px body box.  The head band
        (screen y 86..95) is NOT tested, so a 0x83 platform at head height
        never blocks a walk while a 0x83 column in this band does."""
        return self.walk_rows(vscroll)

    # --------------------------------------------------- ROM collision cells
    # Vertical probe box: the ROM's vertical probes all pass DE with
    # E = 0x7E (126) / 0x81 (129) - the INSET box edges - NOT the outer
    # 124/131 edges the horizontal walk probe (sub_18a8h 0x607C/0x6083) uses:
    #   support  sub_186dh  0x707E/0x7081   (D = 0x70 = feet)
    #   ceiling  l1adch     0x5E7E/0x5E81   (D = 0x5E = head + 8)
    #   landing  l1a60      0x6E7E/0x6E81 + 0x767E/0x7681 (D = 0x6E / 0x76)
    VERT_PROBE_LEFT_EDGE = 0x7E            # 126
    VERT_PROBE_RIGHT_EDGE = 0x81           # 129

    def _vert_cols(self, cam):
        """The two map columns of the inset vertical probe box."""
        return ((((self.VERT_PROBE_LEFT_EDGE + cam) % 256) >> 3),
                (((self.VERT_PROBE_RIGHT_EDGE + cam) % 256) >> 3))

    def cell_solid(self, level, cam, offset):
        """ROM sub_0630 vertical cell test: row = ((vscroll+offset) mod
        224)>>3, cols = the INSET edges ((126+cam) mod 256)>>3 and
        ((129+cam) mod 256)>>3.  Solidity = map byte & 0x80.

        Used by the grounded support test (sub_186dh, offset 0x70) and by
        the ceiling probe (offset 0x5E, see :meth:`ceiling_probe`).

        Why the inset: when the player is grounded against a vertical wall
        the leading edge of the outer 124..131 box sits ON the wall column,
        so a 124/131 ceiling probe would read the wall as a ceiling and
        abort the jump on the next frame.  The 126/129 inset probes the two
        columns 2 px inside, which are empty when the sprite merely touches
        the wall (measured: round 1, walk right to cam 109 then press A ->
        before: state 9 -> 8 after one frame; after: full 39 px arc)."""
        row = ((self.vscroll + offset) % C.VSCROLL_WRAP) // C.TILE
        c0, c1 = self._vert_cols(cam)
        return (level.solid(c0, row) or level.solid(c1, row))

    def ceiling_probe(self, level, cam):
        """ROM ceiling test (l1adch 0x1ADC-0x1B11) at the PRE-advance vscroll.
        True = the rise is cut (velocity -> 0, phase flips to descent).

        Probes DE 0x5E7E/0x5E81 (row offset 0x5E = head+8, inset cols
        126/129).  A solid cell cuts the rise only when a < h, where
        a = -(d & 7) (d = (vscroll+0x5E) mod 224) and h = the high byte of
        the velocity accumulator (0x1AF1-0x1AFA) - the sub-tile rule: the
        head must be close enough to the tile boundary for the velocity to
        carry it in."""
        d = (self.vscroll + 0x5E) % C.VSCROLL_WRAP
        row = d // C.TILE
        c0, c1 = self._vert_cols(cam)
        if not (level.solid(c0, row) or level.solid(c1, row)):
            return False
        a = (-(d & 7)) & 0xFF
        h = (self.vacc >> 8) & 0xFF
        return a < h

    def landing_probe(self, level, cam):
        """ROM landing test (l1a60 0x1A60-0x1AA6) at the PRE-advance vscroll.

        Returns None while the player must keep falling, otherwise the
        velocity accumulator the ROM stores on landing (0xC02A):
        * DE 0x6E7E/0x6E81 (row offset 0x6E = 110, 2 px above the feet,
          inset cols 126/129): solid -> land with velocity 0 (l1a98h).
        * DE 0x767E/0x7681 (row offset 0x76 = 118, 6 px below the feet,
          inset cols 126/129): solid -> land with velocity a:00 where
          a = (~(d+1)) & 7, d = (vscroll+0x76) mod 224, but ONLY when
          a <= h (h = velocity high byte) - the sub-tile rule 0x1A88-0x1A97.
          a = (-vscroll) mod 8, so advancing by a snaps the vscroll to the
          tile row base (the measured landings at vscroll 16/48/80).
        """
        c0, c1 = self._vert_cols(cam)
        # 0x6E probes (2 px above the feet)
        row = ((self.vscroll + 0x6E) % C.VSCROLL_WRAP) // C.TILE
        if level.solid(c0, row) or level.solid(c1, row):
            return 0
        # 0x76 probes (6 px below the feet)
        d = (self.vscroll + 0x76) % C.VSCROLL_WRAP
        row = d // C.TILE
        if level.solid(c0, row) or level.solid(c1, row):
            a = (~(d + 1)) & 7
            h = (self.vacc >> 8) & 0xFF
            if a <= h:
                return (a << 8)
        return None

    # --------------------------------------------------- ROM walk block test
    # ROM 0x18A8 (sub_18a8h): the horizontal block test probes ONE column -
    # the leading edge of the 12 px collision box (screen x 131 walking
    # right, screen x 124 walking left) - at the TWO map rows that cover
    # screen y 96..111.  Solidity is a plain `bit 7,(hl)` on the map byte:
    # 0x80-0x83, the expanded 0x81/0x82 cells and the entity-block bytes
    # all block - there is NO 0x83 exemption.  (That exemption is what made
    # round 2's 0x83 staircase columns walk-through-able: every vertical
    # structure on round 2 is a 0x83 column, and round 1 has no 0x83
    # columns, so the exemption was invisible there.)
    WALK_PROBE_ROW_OFFSET = 0x60       # ROM 0x18A8 (DE = 0x607C / 0x6083)
    WALK_PROBE_RIGHT_EDGE = 0x83       # screen x 131: right box edge
    WALK_PROBE_LEFT_EDGE = 0x7C        # screen x 124: left box edge

    def walk_rows(self, vscroll=None, n=2):
        """The map rows the ROM's horizontal block probe tests, starting at
        r = ((vscroll + 0x60) mod 224) >> 3.

        ``n=2`` is the grounded probe (sub_18a8h, `ld b,002h` at 0x18B8:
        rows r, r+1 = screen y 96..111, the lower 16 px of the 26 px body box
        - the head band y 86..95 is never tested horizontally).  ``n=3`` is
        the airborne probe (l1aa6h, `ld b,003h` at 0x1AB6: rows r, r+1, r+2
        = screen y 96..119).  See :meth:`walk_block_rows` for the
        state-dependent choice.
        """
        if vscroll is None:
            vscroll = self.vscroll
        r = ((vscroll + self.WALK_PROBE_ROW_OFFSET) % C.VSCROLL_WRAP) // C.TILE
        return [(r + i) % C.MAP_ROWS for i in range(n)]

    def walk_block_rows(self, vscroll=None):
        """The rows the ROM's horizontal block probe tests for the CURRENT
        state: 3 rows on airborne frames (l1aa6h 0x1AA6, reached from the
        state-9/10 per-frame handler l1a1eh after the ceiling/landing test),
        2 rows while grounded (state 8 -> 0x197D -> sub_18a8h) and on the
        airborne INIT frame (0x19F2/0x1B3B with C201 bit 0 clear -> l19a1h
        -> sub_18a8h).  Native proof: sweep_b_walk holds RIGHT through the
        f446 jump; the drift stalls at cam 30 on f474-f478 while the 2-row
        window (r, r+1) is clear and only row r+2 (the dice block at col 20)
        is solid."""
        init_frame = ((self.state == self.STATE_JUMP and self.jsub == 0) or
                      (self.state == self.STATE_FALL and self.fsub == 0))
        airborne_frame = self.airborne() and not init_frame
        return self.walk_rows(vscroll, n=3 if airborne_frame else 2)

    def walk_col(self, direction, cam):
        """The map column the ROM probes when blocking a horizontal step:
        the leading edge of the 12 px collision box (screen x 131 walking
        right, 124 walking left), evaluated at the camera value *cam*.

        The engine's camera is the mechanics-camera m = -0xC022 (increasing
        when walking right); the ROM's sub_0630 computes the column as
        ((E - 0xC022) mod 256) >> 3 = ((E + m) mod 256) >> 3.
        """
        edge = (self.WALK_PROBE_RIGHT_EDGE if direction > 0
                else self.WALK_PROBE_LEFT_EDGE)
        return ((edge + cam) % 256) // C.TILE % C.MAP_COLS

    # ------------------------------------------------------------- movement
    def walk(self, level, direction, cam_now=0, particles=None, vscroll=None):
        """direction: +1 right / -1 left.  Advances the camera; returns the
        camera delta in px (0 when blocked or on a direction turn).

        ``cam_now`` is the current camera position.  The block test runs on
        the camera value at the START of the frame (the ROM applies the
        pending scroll delta to 0xC022 only afterwards, ROM 0x0434), so it
        probes the column under the leading edge at *cam_now*, not at the
        would-be new position.

        This is the ROM walk step (0x1794-0x17F8) - the ROM handler has no
        state gate, so a jump keeps scrolling at the walk speed (measured
        c4_left / c5_walkL: the camera advances on every airborne frame,
        rise and apex included).  The block probe itself IS state-dependent:
        grounded frames use sub_18a8h's 2 rows, airborne frames use l1aa6h's
        3 rows - see :meth:`walk_block_rows`.
        """
        if self.state not in (self.STATE_IDLE, self.STATE_GROUNDED,
                              self.STATE_JUMP, self.STATE_FALL):
            return 0
        # ROM 0x17A1/0x17BB: the facing follows the input immediately, even on
        # a turn frame or when the step is blocked.
        self.facing_left = direction < 0
        if self.air_dir == -direction:
            # ROM 0x17A5/0x17BF: walking against the latched direction costs
            # one frame - the opposite latch bit is cleared (0x17AB/0x17C5)
            # and the accumulator zeroed (0x17FA); no step is applied.
            # MEASURED e2_reverse f510: reversing in mid-air does not move.
            self.air_dir = 0
            self.walk_frac = 0
            return 0
        # ROM 0x1794-0x17F4: hl = 0x00:frac +- 0x140, applied to the HSCROLL
        # byte 0xC022 (= -camera).  Walking RIGHT subtracts 0x140 (0x17EC) so
        # the camera advances +2,+1,+1,+1; walking LEFT adds 0x140 (0x17E8) so
        # the camera advances -1,-1,-1,-2.  MEASURED byte-exact: e_walk_r
        # f700-704 camera 0,2,3,4,5,7 (right) and e5_stand_left f500-505
        # C022 0,1,2,3,4,6 = camera 0,-1,-2,-3,-5 (left), both from a zeroed
        # accumulator (ROM 0xC213, +-0x40 per step).
        if direction > 0:                       # right: ROM 0x17EC sbc hl,de
            step = 1 + (1 if self.walk_frac - self.WALK_FRAC_STEP < 0 else 0)
            frac = self.walk_frac - self.WALK_FRAC_STEP
        else:                                   # left: ROM 0x17E8 add hl,de
            step = -(1 + (1 if self.walk_frac + self.WALK_FRAC_STEP > 0xFF
                          else 0))
            frac = self.walk_frac + self.WALK_FRAC_STEP
        cam = step
        # ROM sub_18a8h / l1aa6h: a plain `bit 7,(hl)` solidity test on the
        # leading edge column (walk_col: OUTER 124/131 edges) at the rows from
        # walk_block_rows - 2 rows grounded (sub_18a8h), 3 rows airborne
        # (l1aa6h).  No 0x83 exemption: 0x83 platform bricks block here
        # (round 2's staircase columns are 0x83) while 0x83 at head height
        # (round 1) still passes because the head band is not probed.
        col = self.walk_col(direction, cam_now)
        blocked = any(level.solid(col, r) for r in self.walk_block_rows(vscroll))
        if blocked:
            # ROM l1aceh (0x1ACE): a solid cell at the leading edge clears the
            # pending scroll delta, the latch AND the accumulator, so a jump
            # drifting into a wall loses its momentum and the next step
            # starts a fresh 5 px / 4 f cycle.
            self.air_dir = 0
            self.walk_frac = 0
            self.pending_scroll = 0
            return 0
        # cadence advances only when the step is actually applied, so the
        # fraction does not drift after wall contact (ROM 0x17EE-0x17F5)
        self.walk_frac = frac & 0xFF
        self.air_dir = direction          # ROM 0x17B1/0x17CB: latch the dir
        self.pending_scroll += cam
        return cam

    # ------------------------------------------------------- ROM walk input
    def airborne(self):
        """States 9/10 share the ROM walk branch at 0x17D1."""
        return self.state in (self.STATE_JUMP, self.STATE_FALL)

    def walk_input(self, level, inp, cam_now=0, vscroll=None):
        """One frame of the ROM's walk handler (0x1799-0x17F8).

        * a held L/R (exclusively) walks that way - on the ground AND in the
          air (0x1799/0x17B7 branch straight into 0x17A1/0x17BB, no state
          test; measured e2_reverse f511 and e3_stand_then_right f505: a
          direction pressed in mid-air starts scrolling);
        * neither (or both) held: a grounded player stops and clears the
          accumulator + latch (0x17FA), an airborne one keeps walking in the
          latched direction (0x17DC-0x17F8) - the jump momentum (measured
          e1_release: the drift survives releasing the direction at f510).
        """
        left = inp.down('left')
        right = inp.down('right')
        if left != right:
            return self.walk(level, -1 if left else 1, cam_now,
                             vscroll=vscroll)
        if self.airborne() and self.air_dir:
            return self.walk(level, self.air_dir, cam_now, vscroll=vscroll)
        if not self.airborne():
            # ROM 0x17FA: no direction on the ground -> accumulator and
            # latch cleared (the next step starts a fresh 5 px / 4 f cycle)
            self.air_dir = 0
            self.walk_frac = 0
        return 0

    # ----------------------------------------------------------- jump input
    def want_jump(self, inp):
        """True on this frame's rising edge of button 1 while grounded.

        ROM 0x1804 `bit 4,b` (edge latch) -> 0x1834: `cp 9 / ret nc` rejects
        any state >= 9 (no double jump), 0x1787 requires the anchored
        screen Y 0x56.  A press held in the air is dropped (no buffering);
        holding through landing produces no new edge.
        """
        return (inp.pressed('a') and
                self.state in (self.STATE_IDLE, self.STATE_GROUNDED) and
                self.y == C.JUMP_GROUNDED_Y)

    def jump(self, inp=None):
        """Enter jump state 9 with the ROM's initial velocity 0xFD20.

        ``inp`` (optional) samples the held L/R for the direction latch
        (ROM 0x1842-0x1850: a direction held at the press becomes the initial
        air momentum; both held -> 0).  It keeps the walk accumulator exactly
        as it is (measured c5_walkL f460: the cadence continues seamlessly
        from the walk into the flight).

        Pose: the state-9 init (0x1A13/0x1A17) writes ix+4 = 1, but the
        script reload that follows in sub_057fh (0x0597) resets ix+4 = 0 and
        leaves ix+2 = 3, so the TRIGGER frame keeps the standing pose.  From
        the next airborne frame l1b14h forces ix+4 = 1 (the running pose)."""
        self.state = self.STATE_JUMP
        self.vacc = self.V_INIT_JUMP
        self.vphase = 0
        self.jsub = 0
        self.pose = C.POSE_STANDING
        self.pose_cmd = self.POSE_CMD_AIR
        if inp is not None:
            self.air_dir = (1 if inp.down('right')
                            else -1 if inp.down('left') else 0)

    # ---------------------------------------------------- vertical dynamics
    def vy(self):
        """Velocity in px/frame (float, signed) for telemetry."""
        v = self.vacc
        return (v - self.V_WRAP) / 256.0 if v >= 0x8000 else v / 256.0

    def _int_part(self, acc):
        """floor(acc / 256) of the signed 8.8 accumulator = its high byte."""
        h = (acc >> 8) & 0xFF
        return h - 256 if h >= 128 else h

    def _snap_to_row(self):
        """Snap the vertical camera to the solid row boundary under the feet
        (measured: every ROM landing restores vscroll to the exact row base -
        16/16/48/80 in the probe runs).  The feet sit at screen Y 112, so the
        row base is ((vscroll + 112) & 0xF8) - 112.

        The % VSCROLL_WRAP must be applied BEFORE the & 0xF8 mask: when
        vscroll + 112 >= 256 the raw & 0xF8 can round to a different tile
        row than the wrapped value, which made the feet jump to the row above
        and caused grounded/falling oscillation on landings near the wrap
        seam (vscroll >= 144)."""
        feet = C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF          # 112
        self.vscroll = ((((self.vscroll + feet) % C.VSCROLL_WRAP)
                         & 0xF8) - feet) % C.VSCROLL_WRAP

    def update_vertical(self, level, inp, cam):
        """One frame of vertical physics.  Returns False only when the death
        float finished (handled elsewhere); the jump/fall path never kills.

        Frame order matches the ROM state-9/state-10 handlers (0x19F2 /
        0x1B3B -> l1a1eh): gravity is added to the 8.8 accumulator, the
        ceiling/landing probes run at the PRE-advance vscroll (the scroll
        byte 0xC023 is only advanced afterwards by l1b14h/l0434h), and the
        advance is the integer part of the (possibly landing-clipped)
        accumulator, mod 224.
        """
        if self.state == self.STATE_JUMP:
            if self.jsub == 0:
                # trigger frame: accumulator initialised, NO advance yet
                # (measured: vscroll stays 16 on the press frame, f500).
                # The pose stays the standing one set by jump() (ROM script
                # reload ix+4 = 0).
                self.jsub = 1
                return True
            # ROM l1b14h (0x1B22/0x1B26) runs at the end of EVERY airborne
            # frame: ix+2 = 3, ix+4 = 1 -> the RUNNING pose is frozen for the
            # whole jump (rise, apex and fall) and on the landing frame
            # (the landing test below runs after this).
            self.pose = C.POSE_RUNNING
            self.pose_cmd = self.POSE_CMD_AIR
            old = self.vacc
            self.vacc = (old + self.V_GRAVITY) % self.V_WRAP
            if old >= 0xFFE0:
                # negative->positive wrap: phase flip to descent, low byte 0
                # (ROM 0x1A3F-0x1A41; this IS the apex hang: floor(0)=0)
                self.vphase = 1
            if self.vphase == 0:
                # ascent: ceiling test with the PRE-advance vscroll
                # (ROM l1adch 0x1ADC-0x1B0E, DE 0x5E7E/0x5E81, cols 126/129)
                if self.ceiling_probe(level, cam):
                    self.vacc = 0
                    self.vphase = 1
                    return True
            else:
                # descent: fall clamp 4/5/6 px/f (ROM 0x1A20-0x1A2B)
                clamp = C.FALL_CLAMP_DEFAULT
                if inp.down('up'):
                    clamp = C.FALL_CLAMP_UP
                elif inp.down('down'):
                    clamp = C.FALL_CLAMP_DOWN
                if self.vacc > (clamp << 8):
                    self.vacc = (clamp << 8) | (self.vacc & 0xFF)
                # ROM landing test with the PRE-advance vscroll
                # (0x1A60-0x1AA6: DE 0x6E7E/0x6E81 + 0x767E/0x7681, cols 126/129)
                land = self.landing_probe(level, cam)
                if land is not None:
                    # ROM: the clipped value goes to the advance copy 0xC02A
                    # only; C214:C215 keeps the gravity-incremented velocity
                    # (native f548: vel stays 3.5 while vscroll advances by a)
                    self.state = self.STATE_GROUNDED
                    # the landing frame still runs l1b14h (running pose);
                    # the state-8 init follows on the next grounded frame
                    self.ground_init = True
                    self.vscroll = (self.vscroll + self._int_part(land)) \
                        % C.VSCROLL_WRAP
                    self._snap_to_row()
                    return True
            # scroll advance = floor(accumulator), mod 224
            self.vscroll = (self.vscroll + self._int_part(self.vacc)) \
                % C.VSCROLL_WRAP
            return True

        if self.state == self.STATE_FALL:
            if self.fsub == 0:
                # frame after the transition: (re)initialise the accumulator
                # downward (ROM state-10 init, measured 0x02E0 at f534).
                # The state-10 init (0x1B47-0x1B53 -> 0x1A0E) also takes the
                # script reload, which resets ix+4 = 0: this init frame keeps
                # the standing pose; l1b14h forces the running pose after.
                self.vacc = self.V_INIT_FALL
                self.fsub = 1
                self.pose = C.POSE_STANDING
                self.pose_cmd = self.POSE_CMD_AIR
                return True
            # ROM l1b14h, as for the jump: running pose, frozen.
            self.pose = C.POSE_RUNNING
            self.pose_cmd = self.POSE_CMD_AIR
            self.vacc = (self.vacc + self.V_GRAVITY) % self.V_WRAP
            clamp = C.FALL_CLAMP_DEFAULT
            if inp.down('up'):
                clamp = C.FALL_CLAMP_UP
            elif inp.down('down'):
                clamp = C.FALL_CLAMP_DOWN
            if self.vacc > (clamp << 8):
                self.vacc = (clamp << 8) | (self.vacc & 0xFF)
            # ROM landing test with the PRE-advance vscroll (same probes as
            # the jump descent: 0x1A60-0x1AA6)
            land = self.landing_probe(level, cam)
            if land is not None:
                # same as the jump descent: only the advance copy is clipped
                self.state = self.STATE_GROUNDED
                # the landing frame still runs l1b14h (running pose); the
                # state-8 init follows on the next grounded frame
                self.ground_init = True
                self.vscroll = (self.vscroll + self._int_part(land)) \
                    % C.VSCROLL_WRAP
                self._snap_to_row()
                return True
            self.vscroll = (self.vscroll + self._int_part(self.vacc)) \
                % C.VSCROLL_WRAP
            return True

        # grounded (states 0/8): support check with the frame-start camera
        # (ROM sub_186Dh 0x707E/0x7081, feet cells offset 0x70, cols 126/129).
        # No support -> falling.
        if not self.cell_solid(level, cam, 0x70):
            self.state = self.STATE_FALL
            self.vphase = 0
            self.fsub = 0
            self.vacc = 0
        return True

    # -------------------------------------------------------------- weapons
    def want_fire(self, inp):
        """Button 2 ('b') fires - rising edge, as in the ROM."""
        return (self.state in (self.STATE_IDLE, self.STATE_GROUNDED,
                               self.STATE_JUMP, self.STATE_FALL) and
                inp.pressed('b'))

    def fire(self, world):
        if self.fire_cooldown > 0:
            return None
        self.fire_cooldown = 12
        dx = -C.BULLET_SPEED if self.facing_left else C.BULLET_SPEED
        # MEASURED (j_early f460): the bullet SAT slot 13 spawns at Y = 98
        # (= sprite top + 12) and the first left-facing bullet at x = 124
        # (= sprite left + 4)
        return {'x': self.x + (4 if self.facing_left else C.PLAYER_W),
                'y': self.y + 12, 'dx': dx, 'life': C.BULLET_LIFE}

    # --------------------------------------------------------------- damage
    def hurt(self):
        """Enemy contact: 0xC026 3 -> 0 (hidden) -> 1 (float)."""
        if self.state not in (self.STATE_IDLE, self.STATE_GROUNDED,
                              self.STATE_JUMP, self.STATE_FALL):
            return False
        self.state = self.STATE_HURT
        self.float_timer = 0
        return True

    def update_death(self):
        """Advance the death animation.  Returns True when it is over."""
        self.float_timer += 1
        if self.state == self.STATE_HURT:
            if self.float_timer >= C.DEATH_HIDDEN_FRAMES:
                self.state = self.STATE_FLOAT
                self.float_timer = 0
            return False
        if self.state == self.STATE_FLOAT:
            # MEASURED (idle2 f747-f883): -1 on 5 of every 8 frames
            # = 5 px / 8 f = 0.625 px/frame upward (DEATH_FLOAT_NUM/DEN)
            if self.float_timer % C.DEATH_FLOAT_DEN < C.DEATH_FLOAT_NUM:
                self.y -= 1
            if self.float_timer >= C.DEATH_FLOAT_FRAMES:
                self.state = self.STATE_IDLE
                return True
        return False

    # ----------------------------------------------------------- animation
    def _anim_walk_init(self):
        """ROM state-8 init (0x1981-0x199D): the script reload resets the
        pose (ix+4) to 0 and the counter (ix+5) to 1, and the walk cycle
        (command 1) starts.  The reload frame itself does not tick the
        counter - sub_057fh's reload path writes the patterns directly."""
        self.pose = C.POSE_STANDING
        self.pose_timer = 1
        self.pose_cmd = self.POSE_CMD_WALK
        self.walk_flag = True

    def update_anim(self):
        """Execute one frame of the ROM's player animation script.

        Called from update(), never from draw(): a headless run that skips
        draw() must not freeze the animation.  Mirrors sub_057fh (0x057F),
        which dispatches on the low two bits of ix+2:

        * command 3 (states 9/10): l1b14h already forced the RUNNING pose
          (ix+4 = 1) in :meth:`update_vertical`; this frame just holds it.
          The command is consumed so the next grounded frame resumes the
          walk/stand cycle.  This is what makes the jump use the running
          block (33,35.. / 36,34..) instead of the standing block.
        * command 1 (walking): ix+5 counts down every frame; when it hits 0
          the pose (ix+4) toggles and ix+5 reloads from ix+6 = 3.  The walk
          pose therefore alternates every 3 frames (measured walk_b
          f448-f459).  Entering the walk takes the state-8 init
          (0x1981-0x199D: script reload -> ix+4 = 0, ix+5 = 1).
        * command 0 (standing): pose frozen at the standing block.
        """
        if self.pose_cmd == self.POSE_CMD_AIR:
            # states 9/10: the handler forced the running pose; hold it.
            # The landing frame belongs to the jump too (the ROM's l1b14h
            # runs before the landing test), so the state-8 init waits for
            # the next grounded frame.
            self.pose_cmd = self.POSE_CMD_HOLD
            return
        if self.state in (self.STATE_JUMP, self.STATE_FALL):
            # the init frame (jump()/the state-10 init) keeps the standing
            # pose; nothing else to do here
            return
        if self.ground_init:
            # the frame after the landing: the ROM's state-8 init
            self.ground_init = False
            self._anim_walk_init()
            return
        if self.pose_cmd != self.POSE_CMD_WALK and self.walk_anim_frame:
            # the walk step is applied: (re)enter the walk cycle
            self._anim_walk_init()
            return
        if self.pose_cmd == self.POSE_CMD_WALK:
            # Command 1.  The cycle keeps running while the pose is still the
            # running block even after the direction is released: the ROM's
            # state-8 handler only drops to state 0 once ix+4 is back to 0
            # (l19e5h 0x19E5-0x19EA), so a stop finishes the current step.
            if not self.walk_anim_frame and not self.walk_flag and \
                    self.pose == C.POSE_STANDING:
                self.pose_cmd = self.POSE_CMD_HOLD
                return
            if not self.walk_anim_frame:
                # l19da 0x19DA/0x19E0: the ROM clears the walk flag (ix+2
                # bit 7) on the first frame without a direction held
                self.walk_flag = False
            self.pose_timer -= 1
            if self.pose_timer <= 0:
                self.pose_timer = C.POSE_TIMER_RELOAD
                self.pose ^= 1
            return
        # standing (command 0): the ROM holds ONE pose per facing
        self.pose = C.POSE_STANDING
        self.pose_timer = C.POSE_TIMER_RELOAD
        self.pose_cmd = self.POSE_CMD_HOLD

    # Death float poses: the SAT slots 7-12 cycle these three tuples every
    # DEATH_POSE_FRAMES (7) frames while 0xC026 = 1 (measured d_play
    # f869-f1044).  The pattern NUMBERS are the same 21-38 that hold walk art
    # during play; at death the ROM rewrites their VRAM data to the white
    # ghost, which atlas.death_pattern() resolves.
    DEATH_POSES = (C.PLAYER_PATTERNS_FLOAT_A,
                   C.PLAYER_PATTERNS_FLOAT_B,
                   C.PLAYER_PATTERNS_FLOAT_C)

    def sprite_name(self):
        """Pattern tuple (SAT slots 7-12) for the player's 2x3 sprite.

        The pose comes from the ROM animation script (0x1909): block
        ``pose + 2*facing`` where pose 0 = standing and pose 1 = running, so

            pose 0, left  -> (21,23,25,27,29,31)   RIGHT/LEFT_WALK_B
            pose 1, left  -> (33,35,37,39,41,43)   LEFT_WALK_A
            pose 0, right -> (24,22,28,26,32,30)   RIGHT_WALK_B
            pose 1, right -> (36,34,40,38,44,42)   RIGHT_WALK_A

        During a jump (state 9) or a fall (state 10) the ROM forces pose 1
        every frame (l1b14h), so the running block is held for the whole arc;
        that is the "jumping sprite" the ROM draws.  Each facing uses its own
        pattern data (SMS sprites cannot be flipped) - no runtime mirroring.

        Death states (HURT hidden / FLOAT visible) return the death-float
        pose tuples; during the float the pose cycles A -> B -> C every
        DEATH_POSE_FRAMES frames (measured on the ROM SAT).  The HURT phase
        is never drawn (scenes/play.py skips the blit), matching the ROM's
        hidden phase.
        """
        if self.state in (self.STATE_HURT, self.STATE_FLOAT):
            pose = (self.float_timer // C.DEATH_POSE_FRAMES) % len(self.DEATH_POSES)
            return self.DEATH_POSES[pose]
        if self.facing_left:
            return (self.LEFT_WALK_B, self.LEFT_WALK_A)[self.pose]
        return (self.RIGHT_WALK_B, self.RIGHT_WALK_A)[self.pose]

    def draw(self, surf, spr_pal):
        name = self.sprite_name()
        # death states use the ROM's death-time (rewritten, white ghost) VRAM
        # patterns; walk/idle use the regular atlas sprite patterns
        death = self.state in (self.STATE_HURT, self.STATE_FLOAT)
        img = pygame.Surface((16, 24), pygame.SRCALPHA)
        for row in range(3):
            for col in range(2):
                p = name[row * 2 + col]
                tile = (atlas.death_pattern(p, spr_pal) if death
                        else atlas.sprite_pattern(p, spr_pal))
                img.blit(tile, (col * 8, row * 8))
        # the SMS VDP draws a sprite one scanline below its SAT Y value
        surf.blit(img, (self.x, self.y + 1))
