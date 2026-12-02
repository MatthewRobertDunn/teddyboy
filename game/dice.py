"""DICE / hatch / shrink / eyeball-bug mechanic (ROM 0x071D/0x079C/0x1D69/0x1DC6).

Reverse-engineered from "Teddy Boy (USA, Europe).sms" (CRC32 2728FAA3); the full
write-up with every ROM address lives in /workspace/dice/dice_mechanic.md and the
per-frame evidence in /workspace/dice/dyn/sess1 + shoot1..3 (Gearsystem dumps:
VRAM|CRAM|REGS|8KB RAM, RAM base 0xC000).

The mechanic, one frame-exact loop per round:

* Each die is a 3x3 NAMETABLE block (entity types 0-6), NOT a sprite.  The block
  layout is row-major [07 08 09 / 0A f1 f2 / 0D f3 f4]; the four face cells sit
  at (r+1,c+1),(r+1,c+2),(r+2,c+1),(r+2,c+2) and show the pip count.  Face tiles
  cycle 0x90-group -> 0x8C-group -> 0x88-group -> 0x84-group -> erased.
* ONE global scheduler (ROM 0xC041 budget / 0xC042 frames-to-next-tick) is
  shared by every die in the round: init budget 8, first tick after 30 frames,
  then one tick every 40 frames.  A tick finds the FIRST die record with pips>0
  and hatches its whole batch: species 6/7 hatch all remaining pips at once
  (batch = etype), species 1-5 and 8 hatch one monster.  The budget must cover
  the batch (0x076C), then decrements once per copy (0x0792).  Each copy gets
  the record index (+0x1F), a per-copy ordinal (+0x20, batch..1) and
  TIMER_B (+0x1D, (batch-ordinal)*4+1 -> 1/5/9/13).  The face is re-stamped or
  erased on the NEXT frame (0xC032 -> VBlank 0x0D3B), not the spawn frame.
* The hatched monster emerges as an 8x8 blob (ROM type 0x11, the species'
  0x2016 egg tile) for exactly 16 countdown frames of REAL ballistic flight
  (ROM 0x1CF2/0x1D33 + the shared flight body l1EF4H: VX = +-1 px/frame from
  the spawn DIR bit, VY = 0xFE80 = -1.5 px/frame with +0x30 gravity, no
  terrain probes because FLAGS3 bit5 is set), then promotes to its species
  (types 1-7) on a stationary frame that still shows the egg, and patrols
  using the shared Enemy code from the next frame.
* Shooting a monster miniaturises it (type 0x0F): it bounces at +-2 px/frame
  (ROM 0x1D69, velocity +-0x200) for 120 + 3*240 = 840 frames.  PLAYER CONTACT
  with a shrunk monster = collect (+200, ROM 0x1E84).  Letting the timer run out
  turns it into an EYEBALL BUG (type 0x10) which flies away through a 5-state
  chain (0x10 -> 0x16 -> 0x1B -> 0x17 -> 0x18, handlers 0x2CF2/0x2DC1/0x2EFA/
  0x2E30/0x2E82, measured shoot3 k10 f2159-2262 = 104 frames) ending in a
  despawn at the TIME bar (ROM 0x2EBB grants the scheduler one extra tick).
  In its final state (0x18) the eyeball SITS ON the TIME bar and BITES it:
  handler 0x2E82 calls the shared bar routine 0x149B every 10 frames (+0x1D
  reload 0x0A), removing one bar pixel per bite - the manual's "takes bites
  out of the timer" is REAL (measured: two live eyeballs took the bar from
  X=140 to X=136 over f2242-2253, while the normal 1 px/128 f drain
  contributed nothing in that window).  Eyeball CONTACT IS HARMLESS: the
  eyeball handlers never call the player-contact test 0x066B (only the
  species handlers do), and measured shoot3 has direct eyeball/player sprite
  overlaps at f2196-2231 with C016 staying 0x82 (playing).  The other cost
  is the lost per-collect timer refill (0x1E84 resets C030=0x32, 0x1EC4 does
  not).
* The round is clear (ROM 0x071D) when every die has pips==0 (all hatched) AND
  every die-done flag is set (all monsters removed - collected or eyeballed).

Coordinate notes verified against the emulator dumps (sess1 f00680-f00900):
  * object +9 = X, +0xB = Y in WORLD (name-table) coordinates - the player
    record holds (120, 86) = its screen position and the die monsters' records
    hold their world position (SAT = (X-1, Y-vscroll)).
  * the die record +5/+6 hold the hatch point as (X, Y) = the die block's
    TOP-MIDDLE cell ((col+1)*8, row*8): the emerging blob's SAT position lands
    exactly there for all four round-1 dice (the dice_mechanic.md table labels
    +5 "spawn Y" / +6 "spawn X", which is swapped relative to the object write
    at 0x07BF/0x07C8 - the VALUES in dice_state.json are correct).
"""
import game.constants as C
from game import atlas
from game.enemy import Enemy

# ---- eyeball spawn mapping (ROM 0x2D20 / 0x2D3D) ---------------------------
# 0x2D3D does NOT read the object's world position: it loads the object's own
# SAT bytes out of the sprite shadow at 0xC600 (`ld h,0c6h / ld c,(hl)` for X,
# `res 7,l / srl l / ld b,(hl)` for Y), writes them back into +9/+0xB
# (0x2D43/0x2D4B) and derives dx/dy from those bytes.  The sprite writer that
# fills the shadow stores plain bytes (ROM sub_053dh/sub_049dh):
#     SAT X = (C022 + objX) & 0xFF      SAT Y = C025 + objY   (+0x20 bias)
# so the screen position is a BYTE pair, not a 224-row name-table pair:
#     screenX = (wx - cam) & 0xFF       screenY = (wy - vscroll) & 0xFF
# with the engine camera cam = -C022 (scenes/play.py) and vscroll = C023.
SAT_WRAP = 0x100            # SAT X/Y are bytes: they wrap at 256, not at 224
SAT_Y_BIAS = 0x20           # sub_049dh adds 0x20 to a SAT Y >= 0xC0 so rows
                            # 192..223 stay visible on the 224-line screen:
                            # a SAT Y byte >= 0xE0 therefore means "row +0x20"


class Die:
    """One die record (ROM 0xCB82 + 16*index, 16 bytes).

    +0 pips, +1 collected, +2 species, +3/+4 map offset, +5/+6 hatch (X, Y),
    +7 required, +8 done flag.
    """

    def __init__(self, index, etype, species, col, row, map_offset):
        self.index = index
        self.etype = etype                  # entity type = block art (0-6)
        # +2 species: keep the RAW level-data value (1-8) for the scheduler's
        # batch filter (ROM 0x075F tests it before the 0x07B0 remap) and the
        # remapped dispatch value for the object latch.
        self.level_species = species
        self.species = 7 if species == 8 else species   # ROM 0x07B0 remap
        self.col = col % C.MAP_COLS
        self.row = row % (C.VSCROLL_WRAP // C.TILE)
        self.map_offset = map_offset
        # +7 required (0x0C2C-0x0C2D): the ROM copies b0 & 0x0F (the PIPS
        # nibble, parked with ``ex af,af'`` at 0x0C01/0x0C04) straight into
        # +7, so required == pips == the block-art index 1:1 for 0-6.  The
        # preset path (0x0C39-0x0C60) confirms it: ``pips = required - collected``
        # (0x0C54).  Types 5/6 are NOT aliased to 3/4 - the ROM's 3x3 art
        # table 0x529D+9*pips has its own groups at 0x52CA (5 pips) and 0x52D3
        # (6 pips), and 80 of the 227 shipped dice carry pips 6.
        self.required = etype if etype <= 6 else 0
        # +0 pips = required - collected (ROM 0x0C54 at level preset)
        self.pips = self.required
        self.collected = 0                  # +1 (0xCB83+16k)
        self.done = self.required == 0      # +8 (0xCB8A+16k)
        # +5/+6 hatch point = the block's top-middle cell (world coords)
        self.spawn_x = (self.col + 1) * C.TILE
        self.spawn_y = self.row * C.TILE

    # ------------------------------------------------------------ geometry
    def face_cells(self):
        """The four face cells (col, row) of the 3x3 block."""
        return [(self.col + 1, self.row + 1), (self.col + 2, self.row + 1),
                (self.col + 1, self.row + 2), (self.col + 2, self.row + 2)]

    def face_tiles(self, pips=None):
        """(f1, f2, f3, f4) nametable tiles for a pip count (ROM 1.3 table)."""
        return C.DIE_FACE_TILES.get(self.required if pips is None else pips)

    def block_tiles(self, pips=None):
        """The 9 block tiles, row-major [07 08 09 / 0A f1 f2 / 0D f3 f4]."""
        pips = self.pips if pips is None else pips
        face = self.face_tiles(pips)
        if face is None:                    # erased / empty die
            return None
        return [0x07, 0x08, 0x09, 0x0A, face[0], face[1],
                0x0D, face[2], face[3]]


class DiceMonster(Enemy):
    """A monster hatched from a die.  Reuses the shared Enemy patrol code for
    the walking species and adds the ROM lifecycle around it:

EMERGING (type 0x11)  16 ballistic frames at the hatch point drawn as the
                             species' 8x8 egg tile (ROM descriptor 0x2016,
                             pose = species-1), then a stationary promotion
                             frame (still the egg), then the species art.
      ALIVE    (types 1-7)  shared Enemy patrol (game/enemy.py); contact kills.
      SHRUNK   (type 0x0F)  the same per-species 8x8 mini (descriptor 0x2016,
                             pose = species-1), drawn at the object's own SAT
                             position + the SMS +1 Y rule; bounces at
                             +-2 px/frame away from the shooter
                             (ROM 0x1D69 +-0x200), lifetime 120+3*240 = 840 f
                             (ROM 0x1DC6); player contact collects it.
      EYEBALL  (type 0x10)  8x8 sprite pattern 0x0C (circular eyeball with
                             pupil, SAT slot 51 at shoot3 f2159).  Flies away
                             through a 5-state chain 0x10->0x16->0x1B->0x17->
                             0x18 (measured shoot3 k10 f2159-2262, 104 f;
                             k9 f2165-2261; per-spawn phase at +0x16 sets
                             the 0x10 duration: 46/39/61/50 f) ending in a
                             despawn at the TIME bar Y=176 (ROM 0x2EBB).
                             In state 0x18 the ROM handler 0x2E82 calls the
                             shared bar routine 0x149B every 10 frames
                             (its +0x1D reload), so the eyeball DOES bite the
                             visible TIME bar: 1 px per 10 f per eyeball
                             (measured: 2 eyeballs -> bar X 140->136 over
                             f2242-2253; normal drain is 1 px/128 f).
                             Contact does NOT kill - the eyeball handlers
                             (0x2CF2/0x2DC1/0x2EFA/0x2E30/0x2E82) never call
                             the player-contact test 0x066B; measured SAT
                             overlap f2196-2231 leaves C016 at 0x82 (alive).
                             Bullets pass through.  The lost per-collect
                             timer refill (0x1E84 vs 0x1EC4) is the other
                             cost.
    """

    EMERGING, EYEBALL = 4, 5        # ids beyond Enemy.ALIVE/SHRUNK/COLLECTED/DYING

    # Eyeball state-chain types (ROM object +0x00, measured shoot3 k10)
    EB_S10, EB_S16, EB_S1B, EB_S17, EB_S18 = 0x10, 0x16, 0x1B, 0x17, 0x18

    def __init__(self, die, manager, variant=0, spawn_batch=1, timer_b=1):
        super().__init__(die.species, die.col, die.row, variant,
                         species=die.species)
        self.round = getattr(manager.level, 'index', None)
        # hatch at the die's top-middle cell in WORLD coordinates (see module
        # docstring): object +9 = X, +0xB = Y, SAT = (X-1, Y-vscroll)
        self.wx = die.spawn_x % C.MAP_W_PX
        self.wy = die.spawn_y % C.VSCROLL_WRAP
        # ROM sub_079CH spawner fields: +0x1F = the die record index,
        # +0x20 = per-copy ordinal (the Z80 B loop counter, running from the
        # batch size down to 1), +0x1D = TIMER_B = (batch - ordinal)*4 + 1.
        # Native round-2/round-11 spawns confirm ordinal 4/3/2/1 paired with
        # TIMER_B 1/5/9/13.  Species 6/7 dice hatch their whole remaining-pip
        # count as one batch on a single scheduler tick (ROM 0x071D/0x079C);
        # species 1-5 and 8 hatch one monster per tick (batch=1, ordinal=1,
        # TIMER_B=1).
        self._spawn_rec = die.index
        self._spawn_batch = spawn_batch
        self.timer_b = timer_b
        self.die = die
        self.manager = manager
        self.type = die.species          # object type = the species (1-7)
        self.species_id = die.species    # object +0x11 species latch
        self.hatch_delay = C.DIE_EMERGE_FRAMES   # exactly 16 frames (ROM 0x11)
        self.hatch_timer = self.hatch_delay
        self.shrink_timer = 0            # ROM +0x1D (init 0x78 on the shot)
        self.shrink_phase = 0            # ROM +0x16 (init 4)
        self.shot_dir = 1
        self.eyeball_frames = 0
        self.eyeball_state = self.EB_S10  # current state in the chain
        self.eyeball_frame_in_state = 0   # frames within the current state
        self.eyeball_phase = C.EYEBALL_S10_FRAMES  # ROM +0x16 at spawn (46 k10)
        self._eb_vx = C.EYEBALL_S10_VX     # per-spawn vx (8.8; k10 0x0200)
        self._eb_vy = C.EYEBALL_S10_VY     # per-spawn vy (8.8; k10 0x0148)
        self._eb_vx_acc = 0               # 8.8 fixed-point vx accumulator
        self._eb_vy_acc = 0               # 8.8 fixed-point vy accumulator
        self.eb_bite_phase = 0            # ROM +0x16 in state 0x18 (bites left)
        self.eb_bite_timer = 0            # ROM +0x1D in state 0x18 (0x0A reload)
        self.eb_s18_init = False          # first 0x18 frame = init only
        self.bonus_round = False          # the bonus snail eyeball (ROM 0x3E6D):
                                          # 0xC016 == 0x86, so the 0x2ECB init
                                          # takes the 0x2ED8 branch (phase 0x10)
                                          # and the bite calls l3955h (0x2EB8);
                                          # 0xC047/0xC048 are never incremented.
        self.has_block = False           # the 3x3 block is BG, not this sprite
        # ENEMYPHYS: shrink physics state lives in the shared Enemy fields
        # (_shrink_vx / _shrink_vy_acc / _shrink_on_ground; ROM +0x12/0x13 vx,
        # +0x14/0x15 vy, +0x17 flags)

    # -------------------------------------------------------------- lifecycle
    def on_shot(self, shot_dir=None):
        """Bullet hit: species 3 uses the 0x221C hit reaction (8 shots),
        species 1 uses the 0x2BBC/0x2BE3/0x2BC4/0x1D69 per-branch routing,
        species 6/7 initialise the 0xD000 group band (0x2326/0x253B);
        every other species shrinks on the first hit (ROM 0x1D69)."""
        if self.state != Enemy.ALIVE or not self.active:
            return False
        if self.species == 1:
            return self._shot_species1(shot_dir)
        if self.species == 3:
            return self._shot_species3(shot_dir)
        if self.species == 6:
            return self._shot_species6(shot_dir)
        if self.species == 7:
            return self._shot_species7(shot_dir)
        self._begin_shrink(shot_dir)
        return True

    def _begin_shrink(self, shot_dir=None):
        """Dice shrink init (ROM 0x1D69): type 0x0F, velocity +-0x200 away
        from the shooter, shrunk lifetime timer starts (120f first phase).
        Overrides the plain-Enemy DYING animation with the dice SHRUNK state."""
        self.state = Enemy.SHRUNK
        self.shrink_timer = C.SHRINK_LIFE_FIRST_FRAMES       # 0x78
        self.shrink_phase = C.SHRINK_LIFE_PHASES             # 4
        # knock-back runs along the bullet's travel direction, i.e. away from
        # the player (ROM 0x1D69: velocity sign from the shooter's facing bit)
        d = 1 if shot_dir is None or shot_dir > 0 else -1
        self.shot_dir = d
        # clear any in-flight jump state so the shrink physics starts clean
        self.airborne = False
        self._vy_acc = 0
        self._landed = False
        self._wall_hit = False
        self._bounce = False
        # ENEMYPHYS: initialise shrink physics (ROM 0x1D69 vx +-0x200 away
        # from the shooter; ROM 0x1D94 knock-up vy = 0xFD80 = -2.5 px/f)
        self._shrink_vx = (C.SHRUNK_VX_INIT_8_8 / 256.0) * d
        self._shrink_vy_acc = C.SHRUNK_KNOCKUP_VY_8_8 & 0xFFFF
        self._shrink_on_ground = False

    def update(self, level):
        if not self.active:
            # EMERGING (type 0x11): the exact ROM 0x1CF2/0x1D33/0x1D39 machine
            # lives in Enemy._update_emerging (shared with every species): 16
            # countdown frames of ballistic l1EF4H flight, then a stationary
            # promotion frame that still draws the 0x2016 egg.
            super().update(level)
            if self.active:
                self.type = self.species_id              # ROM 0x1D3C
            return
        if self.state == Enemy.SHRUNK:
            self.timer += 1
            self._update_shrunk(level)
            return
        if self.state == self.EYEBALL:
            self.timer += 1
            self._update_eyeball()
            return
        super().update(level)            # ALIVE: shared patrol (game/enemy.py)

    def _update_shrunk(self, level):
        # ROM 0x1DC6: dec +0x1D; on 0 reload 0xF0 and dec +0x16; +0x16 == 0
        # -> 0x1EC4 (eyeball bug).  Total 120 + 3*240 = 840 frames.
        # ENEMYPHYS: the bounce physics (gravity + knock-up + ground bounce +
        # horizontal slide/friction + body-row wall bounce) is shared with the
        # plain Enemy (game/enemy.py::_update_shrunk, ROM 0x1EF4/0x1DE5/0x1E57
        # - verified against /workspace/dice/dyn/shoot2).  The dice-specific
        # part is only the lifetime timer below.
        super()._update_shrunk(level)
        if self.state != Enemy.SHRUNK:
            return                                  # collected mid-update

        self.shrink_timer -= 1
        if self.shrink_timer <= 0:
            self.shrink_phase -= 1
            if self.shrink_phase <= 0:
                self.manager.to_eyeball(self)            # ROM 0x1EC4
                return
            self.shrink_timer = C.SHRINK_LIFE_PHASE_FRAMES   # 0xF0

    def _update_eyeball(self):
        # ROM fly-away chain: 0x10 -> 0x16 -> 0x1B -> 0x17 -> 0x18 -> despawn.
        # Measured frame-exact in shoot3 (k10 f2159-2262 = 104 f, k9
        # f2165-2261, k4 f2186-2304, k8 f2389-2541):
        #
        #   0x10  phase f  (object +0x16 set at spawn = max(|dx|,|dy|)/2 where
        #                   dx,dy = 0x80 - screen pos; 46 k10, 39 k9, 61 k4,
        #                   50 k8) velocity vx/vy also per-spawn: 2 px/f on
        #                   the dominant axis, proportional on the other
        #                   (k10 vx=0x0200 vy=0x0148: X+2, Y +1/+1/+2)
        #   0x16   1 f  no movement (transition frame)
        #   0x1B   1 f  one step with the 0x10 velocity
        #   0x17  24 f  vx=0x00D3 vy=0x0200  X mostly +1, Y+2 (steeper)
        #   0x18  up to 30 f  reaches Y=176 (TIME bar), then BITES the bar
        #                every 10 frames and despawns (ROM 0x2EBB)
        #
        # The ROM moves each axis by the integer part of an 8.8 accumulator
        # (velocity in the object record, +0x12/0x13 vx, +0x14/0x15 vy).  The
        # engine reproduces the trajectory with the same 8.8 accumulation: the
        # fractional part carries, which yields the measured +1/+1/+2 Y cadence
        # in 0x10 and the +1/+0 X cadence in 0x17 without hard-coding a zig-zag.
        self.eyeball_frames += 1
        self.eyeball_frame_in_state += 1
        st = self.eyeball_state

        if st == self.EB_S16:
            # transition frame: no movement, promote to 0x1B on the next frame
            if self.eyeball_frame_in_state >= C.EYEBALL_S16_FRAMES:
                self.eyeball_state = self.EB_S1B
                self.eyeball_frame_in_state = 0
            return

        if st == self.EB_S1B:
            # one movement step with the 0x10 velocity, then promote to 0x17
            self._eb_step(self._eb_vx, self._eb_vy)
            if self.eyeball_frame_in_state >= C.EYEBALL_S1B_FRAMES:
                self.eyeball_state = self.EB_S17
                self.eyeball_frame_in_state = 0
            return

        if st == self.EB_S17:
            # ROM 0x2E30: the phase counts down and the object moves while
            # phase>0; on the frame the phase hits 0 the type flips to 0x18
            # with NO movement (measured f2230->f2231: X,Y unchanged).
            if self.eyeball_frame_in_state >= C.EYEBALL_S17_FRAMES:
                self.eyeball_state = self.EB_S18
                self.eyeball_frame_in_state = 0
                self._eb_vx_acc = 0
                self._eb_vy_acc = 0
                self.eb_s18_init = True      # first 0x18 frame = init only
                return
            self._eb_step(C.EYEBALL_S17_VX, C.EYEBALL_S17_VY)
            return

        if st == self.EB_S18:
            if self.eb_s18_init:
                # ROM 0x2ECB (first type-0x18 frame, `bit 0,(ix+1); jp z`):
                # snap onto the bar sprite - Y = 0xB0 (176) and
                # X = *(0xC044) + 8 (`ld hl,(0c044h); ld a,(hl); add a,008h;
                # ld (ix+009h),a`), where 0xC044 points at the X byte of the
                # CURRENTLY VISIBLE rightmost bar cell (0x145F leaves it on the
                # last cell, 0x149B decrements it and steps it back one cell
                # when the cell is eaten).  So the target is the LIVE right
                # edge - TIMER_X + bar_px - sampled on THIS frame, not the
                # fly-away arrival X and not a spawn-time/full-bar value.
                # Measured: k10 f2231/2232 X 148 = 140+8; k4 f2274 X 144 =
                # 136+8 (it moves 1 px BACK from the f2273 arrival 145); k8
                # f2511 X 140 = 132+8 (back from 141).  No countdown on this
                # frame.
                self.eb_s18_init = False
                self.wy = C.EYEBALL_BAR_Y
                edge = self.manager.bar_end_x() if self.manager else None
                if edge is not None:
                    self.wx = edge % C.MAP_W_PX     # screen X, not world X
                self._init_eyeball_bite()
                return
            # ROM 0x2E82: +0x1D counts down from 0x0A; when it hits 0 the
            # handler decrements the bite phase +0x16 and, if that is still
            # non-zero, reloads +0x1D = 0x0A, sets the one-shot velocity
            # C028 = 0xFF00 (X -= 1) and calls 0x149B - the SHARED TIME-bar
            # routine - which drops the visible bar by one pixel.  The bite
            # moves the edge left by exactly 1, so the -1 px drift keeps the
            # eyeball ON the moving edge (measured k4 X 144->143->142 with the
            # bar 136->135->134 at f2284/f2294; k8 X 140->139->138 with the bar
            # 132->131->130 at f2521/f2531).  When +0x16 reaches 0 the eyeball
            # despawns (0x2EBB: C047--, C041++).  Y stays clamped at 176.
            # Measured: two live eyeballs drop the bar 140->136 over
            # f2242-2253 while the normal drain (1 px / 128 f) contributes
            # nothing in that window.
            self._eb_descend(C.EYEBALL_S18_VY, C.EYEBALL_BAR_Y)
            self.eb_bite_timer -= 1
            if self.eb_bite_timer <= 0:
                self.eb_bite_phase -= 1
                if self.eb_bite_phase <= 0:
                    self.manager.despawn_eyeball(self)       # ROM 0x2EBB
                    return
                self.eb_bite_timer = C.EYEBALL_S18_BITE_FRAMES   # 0x0A
                self.wx = (self.wx - 1) % C.MAP_W_PX   # measured X drift
                self.manager.bite_timer()              # ROM 0x149B
            return

        # st == EB_S10: initial fly-away, duration = the spawn phase
        self._eb_step(self._eb_vx, self._eb_vy)
        if self.eyeball_frame_in_state >= self.eyeball_phase:
            self.eyeball_state = self.EB_S16
            self.eyeball_frame_in_state = 0

    def _init_eyeball_bite(self):
        """ROM 0x2ECB (type 0x18 init): phase +0x16 = (min(C048,8)+1)/2+1,
        +0x1D = 0x0A.  With 3 live eyeballs (C048=3) the phase is 3 -> two
        bites then a despawn on the third tick (measured k10 f2242/2252/2262).

        In the BONUS round (0xC016 == 0x86) the same init takes the 0x2ED8
        branch and sets a FIXED phase of 0x10 (16) - C048 is never incremented
        there, so the formula would give 1.  Measured /tmp/br11: the snail
        eyeball's 0x18 init (f1036) has phase 0x10, bites every 10 frames and
        despawns on the 16th tick (f1196)."""
        if self.bonus_round:
            self.eb_bite_phase = C.EYEBALL_BONUS_S18_PHASE   # 0x10
            self.eb_bite_timer = C.EYEBALL_S18_BITE_FRAMES    # 0x0A
            return
        total = self.manager.eyeballs_total if self.manager else 0
        phase = (min(total, 8) + 1) // 2 + 1
        self.eb_bite_phase = phase
        self.eb_bite_timer = C.EYEBALL_S18_BITE_FRAMES      # 0x0A

    def _eb_descend(self, vy_8_8, clamp_y):
        """Descend toward the TIME bar (ROM type-0x18 handler 0x2E82).  Only
        the Y axis moves; X is pinned to the bar and drifts per bite."""
        self._eb_vy_acc = (self._eb_vy_acc + vy_8_8) & 0xFFFF
        dy = self._eb_vy_acc >> 8
        self._eb_vy_acc &= 0xFF
        ny = self.wy + dy
        if ny >= clamp_y:
            ny = clamp_y
        self.wy = ny % SAT_WRAP

    def _eb_step(self, vx_8_8, vy_8_8, clamp_y=None):
        """Advance the eyeball by one frame of 8.8 velocity.

        The ROM adds the velocity to the object's position accumulator each
        frame and moves by the integer (high byte) part; the low byte carries.
        This reproduces the measured X/Y cadence (e.g. vy=0x0148 -> +1,+1,+2).
        ``clamp_y`` pins the descent at the TIME bar (state 0x18).

        Both axes are SAT bytes, so both wrap at 256 (SAT_WRAP), not at the
        224-row name-table height: a negative 8.8 velocity carries as a byte
        (vy = 0xFE00 gives dy = 0xFE, i.e. -2 through the wrap) and k8's
        screen Y runs 229 -> 195 -> 193 ... inside one 256-byte field."""
        self._eb_vx_acc = (self._eb_vx_acc + vx_8_8) & 0xFFFF
        self._eb_vy_acc = (self._eb_vy_acc + vy_8_8) & 0xFFFF
        dx = self._eb_vx_acc >> 8
        dy = self._eb_vy_acc >> 8
        self._eb_vx_acc &= 0xFF
        self._eb_vy_acc &= 0xFF
        self.wx = (self.wx + dx) % C.MAP_W_PX
        ny = self.wy + dy
        if clamp_y is not None and ny >= clamp_y:
            ny = clamp_y
        self.wy = ny % SAT_WRAP

    # --------------------------------------------------------------- queries
    def can_collect(self):
        """Only a SHRUNK monster may be collected by contact (ROM 0x066B)."""
        return self.state == Enemy.SHRUNK

    def is_lethal(self):
        """Only a FULL-SIZED monster kills on contact.

        ROM 0x066B is reached from the species handlers (0x2020/0x2198/0x2285/
        0x2367/0x2424/0x25A2/0x2847/0x28BE and the bonus 0x3F01) only - the
        eyeball chain handlers (0x2CF2 / 0x2DC1 / 0x2EFA / 0x2E30 / 0x2E82)
        never call it, so an eyeball bug is HARMLESS.  Measured: shoot3 has
        direct eyeball/player SAT overlaps at f2196-2231 (dx 0..10, dy 1..22)
        and C016 stays 0x82 (playing) throughout - the player never dies."""
        return self.active and self.state == Enemy.ALIVE

    # -------------------------------------------------------------- geometry
    def screen_pos(self, cam, vscroll=C.VSCROLL_Y):
        """Screen position for drawing / contact.

        The eyeball bug lives in SCREEN space: ROM 0x2D43/0x2D4B overwrite the
        object's +9/+0xB with the SAT bytes and the fly-away handlers add the
        8.8 velocity to those bytes (the sprite writer at sub_053dh then adds
        C022 back).  So during the EYEBALL state wx/wy already ARE the screen
        bytes - subtracting cam/vscroll here would double-convert.

        The % 224 on Y is not a conversion: it is sub_049dh's +0x20 bias for
        rows 192..223 (a stored row >= 224 is drawn at row-0x20)."""
        if self.state == self.EYEBALL:
            return (int(self.wx) % C.MAP_W_PX, int(self.wy) % C.VSCROLL_WRAP)
        return super().screen_pos(cam, vscroll)

    # ------------------------------------------------------------------ draw
    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        if self.state == Enemy.COLLECTED:
            return
        if self.state == self.EYEBALL:
            # eyeball bug: 8x8 sprite pattern 0x0C (circular eyeball with
            # pupil, verified against SAT slot 51 at shoot3 f2159).
            # The old code drew BG tile 0x6D which rendered as a red square.
            # This is a DIFFERENT sprite from the mini - keep it separate.
            x, y = self.screen_pos(cam, vscroll)
            surf.blit(atlas.sprite_pattern(C.EYEBALL_SPRITE_PATTERN,
                                          spr_pal), (x, y + 1))
            return
        # EMERGING (state 0x11) and SHRUNK (state 0x0F) are the ROM's shared
        # descriptor 0x2016 mini - pose = species-1, one 8x8 tile at the
        # object's own SAT position + the SMS +1 Y rule.  Delegate to the
        # base-class path so a dice monster wears the same per-species art
        # the ROM gives it; the old code hardcoded a single blob pattern
        # (0x14, which is species 5's tile) for every species here.
        super().draw(surf, cam, spr_pal, vscroll)    # ALIVE / EMERGING / SHRUNK


class DiceManager:
    """Owns the die records, the shared hatch scheduler, the timer unit and
    the round-clear predicate (ROM 0x071D/0x079C/0x1E84/0x2EBB)."""

    def __init__(self, level, surface, bg_pal, enemies,
                 bg_bank=atlas.BG_BANK_DEFAULT):
        self.level = level
        self.surface = surface
        self.bg_pal = bg_pal
        # atlas background-pattern bank the dice blocks are stamped from: the
        # gameplay rounds use the default bank (the ROM's boot pattern set)
        self.bg_bank = bg_bank
        self.enemies = enemies           # the shared EnemyManager list
        self.dice = []
        self.events = []                 # (frame, event) log for verification
        self.frame = 0
        # ---- scheduler (ROM 0xC041 budget / 0xC042 frames-to-next-tick)
        self.budget = C.DIE_TICK_BUDGET_INIT          # 8 (measured sess1)
        self.frames_to_tick = C.DIE_TICK_FIRST_FRAMES  # 0x1E (ROM 0x1E8B)
        self.spawns = 0                                # facing alternation
        # ---- pending block stamp (ROM 0xC032 consumed by VBlank 0x0D3B).
        # The scheduler parks the record whose 3x3 block must be re-stamped
        # and blitted; the next frame's VBlank path performs the repaint, so
        # the die face/erase lands one frame after the spawn (native round-2:
        # spawn frame 471 still shows the 4-pip face, frame 472 is erased).
        self._pending_die = None
        # ---- round timer unit (ROM 0xC030=0x32, 0xC031 counter)
        self.timer_unit = C.TIMER_UNIT_INIT
        self.unit_expired = False
        self.unit_expiry_count = 0                     # ROM 0xC031
        # ---- eyeball counters (ROM 0xC047 live / 0xC048 total)
        self.eyeballs_alive = 0
        self.eyeballs_total = 0
        # ---- TIME-bar bite integration (ROM 0x149B, called from 0x2E82)
        self.hud = None                # set by PlayScene; None = no bar to bite
        self.timer_bites = 0
        # screen mapping for the eyeball spawn velocity (ROM 0x2D20 reads the
        # object's SAT position); PlayScene updates these each frame.
        self.cam = 0
        self.vscroll = C.VSCROLL_Y
        self._build(level)

    # ---------------------------------------------------------------- setup
    def _build(self, level):
        """Die records from the round's entity list (types 0-6) + block stamp."""
        for e in level.entities:
            if e['type'] > 6:
                continue
            die = Die(len(self.dice), e['type'], e.get('hi_nibble', 0),
                      e['col'], e['row'], e['row'] * C.MAP_COLS + e['col'])
            self.dice.append(die)
            self._stamp_block(die)

    def _cells(self, die):
        """The 9 (col, row) cells of the die's 3x3 block, row-major."""
        return [((die.col + i % 3) % C.MAP_COLS,
                 (die.row + i // 3) % C.MAP_ROWS) for i in range(9)]

    def _blit(self, col, row, tile_byte):
        """Paint one nametable tile into the world surface (both the map row
        and its pre-wrapped copy, as the ROM's name table holds 28 rows)."""
        col %= C.MAP_COLS
        base = row % C.MAP_ROWS
        for rr in (base, base + C.MAP_ROWS):
            if rr >= C.VSCROLL_WRAP // C.TILE:
                break
            self.surface.blit(
                atlas.bg_tile(C.NAMETABLE_TILE_BASE | tile_byte, self.bg_pal,
                              bank=self.bg_bank),
                (col * C.TILE, rr * C.TILE))

    def _stamp_block(self, die, pips=None):
        """Place/refresh the 3x3 block: solidity bytes (bit 7 set = solid, the
        measured head-bump rule) + the face tiles."""
        tiles = die.block_tiles(pips)
        if tiles is None:
            return
        for (c, r), t in zip(self._cells(die), tiles):
            self.level.block_bytes[r][c] = t
            self._blit(c, r, t)

    def _erase_die(self, die):
        """Last pip hatched (ROM f792): the 9 cells return to the underlying
        map - rows r..r+1 go blank, row r+2 restores the platform edge that
        Level.cell_tile() paints above a solid row."""
        for (c, r) in self._cells(die):
            self.level.block_bytes[r][c] = 0
            self.level.repaint_tile(c, r)

    # ---------------------------------------------------------------- update
    def update(self):
        """One frame: pending block stamp, timer unit, scheduler tick."""
        self.frame += 1
        ev = []
        # pending block stamp (ROM 0x0142 VBlank -> 0x0D3B pending_place):
        # the record parked by the previous scheduler tick is re-stamped
        # (remaining pips) or erased (pips == 0) and blitted to VRAM here,
        # one frame after the spawn.
        if self._pending_die is not None:
            die = self._pending_die
            self._pending_die = None
            if die.pips == 0:
                self._erase_die(die)
                ev.append((self.frame, 'die %d erased' % die.index))
            else:
                self._stamp_block(die, die.pips)
        # timer unit (ROM 0x1EEB): dec per frame, refill 0x32 per collect.
        # Nothing visible happens on expiry in the traced sessions (the TIME
        # bar is the authoritative timer), so it is an internal counter.
        self.timer_unit = (self.timer_unit - 1) & 0xFF
        if self.timer_unit == 0:
            self.unit_expired = True
            self.unit_expiry_count += 1
            ev.append((self.frame, 'timer_unit_expired'))
        # scheduler: every frame dec frames-to-next-tick; on 0 reload 40 and
        # fire one tick (ROM 0x071D/0x079C).  The budget is decremented
        # INSIDE _tick() once per created monster (the ROM's djnz loop at
        # 0x078B does `mem[0xC041] -= 1` per init_object call), and the
        # budget-vs-batch check happens there too.
        self.frames_to_tick -= 1
        if self.frames_to_tick <= 0:
            self.frames_to_tick = C.DIE_TICK_PERIOD_FRAMES   # 0x28
            ev.extend(self._tick())
        self.events.extend(ev)
        return ev

    def _tick(self):
        """One hatch tick: dec the FIRST die with pips>0, spawn its batch,
        repaint its face (ROM 0x071D/0x079C/0x07D3).

        Batch size: raw level-data species 6/7 use the die's remaining pips
        (the etype = copies to hatch); species 1-5 and 8 use 1.  The budget
        must cover the whole batch before starting (ROM 0x076C `cp (hl);
        jr c`), then decrements once per created monster (0x0792).  Each
        copy gets a per-copy ordinal (+0x20): the first-spawned copy
        receives the batch size, the last receives 1, so the 0xD000
        delay-band index ``rec*4 + ordinal - 1`` walks backward through the
        band and TIMER_B (+0x1D) = (batch - ordinal)*4 + 1 -> 1/5/9/13.
        """
        die = next((d for d in self.dice if d.pips > 0), None)
        if die is None:
            return []

        # ---- batch size (ROM 0x075F-0x076A) -------------------------------
        # The ROM tests the RAW level-data species at 0x0762: species 6/7
        # batch their remaining pips, species 1-5 AND 8 spawn one.  Species 8
        # is remapped to 7 later in init_object (0x07B0), so the batch filter
        # must use level_species, not the latched die.species.
        if die.level_species in (6, 7):
            batch = die.pips                 # remaining pips = etype
        else:
            batch = 1                        # species 1-5, 8

        # ---- budget must cover the whole batch (ROM 0x076C) ---------------
        if self.budget < batch:
            return []                        # insufficient budget: no spawn,
                                             # no pip consumption, no repaint

        # ---- park the record; defer the face repaint/erase to next frame ----
        # (ROM 0x0776 parks the record pointer in 0xC032; the VBlank path
        # 0x0142 -> 0x0D3B re-stamps the block one frame later.  Native
        # round 2: spawn frame 471 still shows the 4-pip face, frame 472 is
        # erased.)  The pips are NOT consumed here: sub_079CH decrements the
        # record's pips (ix+0) once per created copy, inside the batch loop,
        # exactly as the budget is decremented at 0x0792.
        self._pending_die = die
        ev = [(self.frame, 'tick die=%d pips=%d batch=%d'
               % (die.index, die.pips, batch))]

        # ---- spawn the batch ----------------------------------------------
        # The ROM's free-slot scan (sub_07D3H) starts at object record 3
        # (iy = 0xC290) and adds 0x30 before the first test, so the first
        # slot examined is 0xC2C0 (record 4); it then walks forward until
        # it finds a record whose type byte (+0x00) is 0.  The scan has NO
        # capacity check and NO skip path: the whole DJNZ batch
        # (0x0784-0x0794) always runs to completion and sub_079CH is called
        # once per copy, so the die's pips AND the budget each decrement
        # once per copy (0x079C `dec (ix+0)` / 0x0792 `dec (hl)`).
        #
        # The 8 dice slots (records 4-11, 0xC2C0-0xC40F) can never all be
        # taken while a spawn is in progress.  The scheduler invariant
        #     budget + live_dice_monsters == DIE_TICK_BUDGET_INIT (8)
        # is conserved by every operation that touches either side: the
        # budget is decremented once per created copy (0x0792) and
        # incremented once per collect (0x1E84) or eyeball despawn
        # (0x2EBF), and each of those moves the live count the same amount
        # in the opposite direction.  A tick only spawns when
        # budget >= batch >= 1, so live <= 7 whenever a copy is placed and
        # the free-slot scan always lands on a free slot.  Overflow is
        # therefore unreachable in any legitimate scene; there is no
        # partial group and no discarded copy to model.
        #
        # The guard below checks the overflow condition itself (a free slot
        # among records 4-11) rather than the budget half of the invariant:
        # the full invariant is proven in test_scheduler_invariant against
        # 36502 native play frames, and isolated eyeball test fixtures are
        # not expected to conserve the budget.
        if die.species > 0:
            live = self._live_monsters()
            assert live < C.DIE_MONSTER_SLOTS, \
                'free-slot scan overflow: %d live dice monsters fill all %d ' \
                'dice slots (records 4-11, 0xC2C0-0xC40F)' % (
                    live, C.DIE_MONSTER_SLOTS)
            for i in range(batch):
                # Per-copy ordinal: the Z80 B loop counter runs from the
                # batch size down to 1, so the first-spawned copy gets
                # ordinal `batch` and the last gets 1.  TIMER_B is
                # (batch - ordinal)*4 + 1 -> 1, 5, 9, 13 for a batch of 4
                # (native round-2/round-11 object dumps).
                ordinal = batch - i
                copy_timer_b = (batch - ordinal) * 4 + 1
                m = DiceMonster(die, self, variant=self.spawns,
                                spawn_batch=ordinal,
                                timer_b=copy_timer_b)
                self.enemies.enemies.append(m)
                die.pips -= 1              # ROM sub_079CH: dec (ix+0)/copy
                self.budget -= 1           # ROM 0x0792: dec (hl)/copy
                self.spawns += 1
                ev.append((self.frame,
                           'hatch die=%d species=%d at (%d,%d) ordinal=%d '
                           'timer_b=%d'
                           % (die.index, die.species, die.spawn_x,
                              die.spawn_y, ordinal, copy_timer_b)))
        return ev

    def _live_monsters(self):
        return sum(1 for e in self.enemies.enemies
                   if isinstance(e, DiceMonster)
                   and e.state != Enemy.COLLECTED)

    # ------------------------------------------------------------- lifecycle
    def collect(self, monster):
        """Player contact with a shrunk die monster (ROM 0x1E84).  Returns
        False for anything that is not a collectible dice monster."""
        if not isinstance(monster, DiceMonster) or \
                monster.state != Enemy.SHRUNK:
            return False
        monster.state = Enemy.COLLECTED
        die = monster.die
        die.collected += 1
        if die.collected >= die.required:            # ROM 0x1EB5/0x1EE5
            die.done = True                          # ROM 0x1EB9
        # re-arm: budget += 1 and frames-to-next-tick = 30 (ROM 0x1E84-0x1E8B:
        # `inc (hl)` - each removal grants ONE more hatch tick, not a refill
        # to 8; the 8-tick budget is the round-init value)
        self.budget += 1
        self.frames_to_tick = C.DIE_TICK_FIRST_FRAMES
        # round timer unit refill (ROM 0x1E8D-0x1E93)
        self.timer_unit = C.TIMER_UNIT_INIT
        self.unit_expired = False
        self.events.append((self.frame, 'collect die=%d collected=%d'
                            % (die.index, die.collected)))
        return True

    def to_eyeball(self, monster, bonus=False):
        """Shrunk expiry (ROM 0x1EC4): type 0x10 eyeball bug.  NO timer refill
        on this path; the die's collected count still increments (0x1EE0) so
        the round can clear without collecting everything.

        ``bonus=True`` arms the BONUS-ROUND snail eyeball (ROM 0x3E6D -> 0x3EFF
        -> 0x3F5F -> 0x2D20).  The bonus spawns the SAME shared type-0x10
        object and the SAME 0x2D20 anchor; only the normal-play-only bookkeeping
        is skipped here - 0x1EC4's 0xC047/0xC048 increments and the die's
        collected/done bookkeeping (measured /tmp/br11: C047 stays 00 through
        the whole fly-away and wraps to 0xFF at the 0x2EBB despawn).

        ROM 0x2D20 (the type-0x10 first frame) re-anchors the eyeball to the
        sprite-table slot and derives the fly-away velocity and the phase from
        the SCREEN position relative to the screen centre (0x80,0x80):
          dx = 0x80 - screenX, dy = 0x80 - screenY
          phase (+0x16) = max(|dx|,|dy|)/2
          the dominant axis gets 2 px/f (0x0200), the other gets a velocity
          proportional to its share, both pointing AWAY from the centre.
        Measured: k10 phase 46 vx 0x0200 vy 0x0148; k9 phase 39 vy 0x0183;
        k4 phase 61 vx 0x0086; k8 phase 50 vx 0xFFA9 vy 0xFE00.

        ``monster.wx/wy`` are WORLD coordinates here (object +9/+0xB before the
        switch), so the screen position has to be mapped first: 0x2D3D reads
        the object's SAT bytes, which the sprite writer built from the frame's
        camera/vscroll (see SAT_WRAP above).  PlayScene refreshes
        ``self.cam``/``self.vscroll`` BEFORE the entity update for this."""
        monster.state = DiceMonster.EYEBALL
        monster.eyeball_state = DiceMonster.EB_S10
        monster.eyeball_frames = 0
        monster.eyeball_frame_in_state = 0
        monster.bonus_round = bool(bonus)
        if not bonus:
            self.eyeballs_alive += 1                 # ROM 0xC047
            self.eyeballs_total += 1                 # ROM 0xC048
        # ROM 0x2D3D/0x2D42: SAT X = (C022 + objX) & 0xFF, SAT Y = the same
        # byte add on C023.  The engine camera is cam = -C022 (the world blits
        # at -cam), so the object's SCREEN bytes are
        #     screenX = (wx - cam) & 0xFF   screenY = (wy - vscroll) & 0xFF
        # Using the raw world position here (the pre-merge bug) only happened
        # to work for a camera at 0 / vscroll 16.
        sx = (int(monster.wx) - int(self.cam)) % SAT_WRAP
        sy = (int(monster.wy) - int(self.vscroll)) % SAT_WRAP
        dx = 0x80 - sx
        dy = 0x80 - sy
        adx, ady = abs(dx), abs(dy)
        major = max(adx, ady)
        minor = min(adx, ady)
        # phase (+0x16) = major/2 (ROM 0x2D64/0x2D90 `srl d` / `srl e`)
        monster.eyeball_phase = major // 2
        # the dominant axis gets exactly +-2 px/f (0x0200, sign away from the
        # screen centre); the minor axis gets sub_03EEh(minor<<8, major/2),
        # the ROM's 17-step restoring division = (minor<<8) // (major//2).
        minor_vel = (minor << 8) // (major // 2) if major >= 2 else 0
        if adx >= ady:
            monster._eb_vx = C.EYEBALL_S10_VX * (1 if dx >= 0 else -1)
            monster._eb_vy = minor_vel * (1 if dy >= 0 else -1)
        else:
            monster._eb_vy = C.EYEBALL_S10_VX * (1 if dy >= 0 else -1)
            monster._eb_vx = minor_vel * (1 if dx >= 0 else -1)
        # ROM 0x2D20 only rewrites the integer bytes +9/+0xB - the 8.8
        # sub-pixel fractions at +8/+0xA survive the switch and keep carrying
        # in the fly-away (measured k8: +8 = 0x40 at f2389, and the X step
        # lands on f2393/f2396, not f2392/f2395).  Carry them over.
        monster._eb_vx_acc = int(round(
            (monster.wx - int(monster.wx)) * 256)) & 0xFF
        monster._eb_vy_acc = int(round(
            (monster.wy - int(monster.wy)) * 256)) & 0xFF
        # ROM 0x2D43/0x2D4B store the SAT bytes back into +9/+0xB: from here on
        # the object position IS the screen position (see screen_pos), so the
        # fly-away runs in screen space and the sprite writer adds cam back.
        # A SAT Y byte >= 0xE0 carries sub_049dh's +0x20 wrap bias; the object
        # row it stands for is byte-0x20 (measured k8: SAT Y 229 at f2389 ->
        # object Y 195 on the first moving frame f2390).
        monster.wx = sx
        monster.wy = sy - SAT_Y_BIAS if sy >= SAT_WRAP - SAT_Y_BIAS else sy
        if not bonus:
            # ROM 0x1EE0/0x1EE8: the normal-play eyeball path still marks the
            # die collected so the round can clear without collecting it.
            die = monster.die
            die.collected += 1
            if die.collected >= die.required:
                die.done = True
        self.events.append((self.frame, 'eyeball (bonus=%s) die=%d'
                            % (bonus, monster.die.index)))

    def bite_timer(self):
        """ROM 0x149B (the shared TIME-bar routine, called from the eyeball's
        type-0x18 handler 0x2E82 every 10 frames): drop the visible bar by one
        pixel.  Measured: two live eyeballs take the bar from X=140 to X=136
        over f2242-2253 while the normal 1 px/128 f drain contributes nothing
        in that window."""
        self.timer_bites += 1
        if self.hud is not None:
            self.hud.bite()

    def bar_end_x(self):
        """Current TIME-bar right edge, in SCREEN pixels (ROM *(0xC044) + 8).

        The type-0x18 init (0x2ECB) reads the bar pointer 0xC044 on the frame
        the state is entered and adds 8, so the eyeball lands on whatever the
        bar's visible right edge is at THAT moment - after the normal
        1 px/128 f drain and after any earlier eyeball bites.  A fixed
        endpoint (full bar / spawn-time / the fly-away arrival X) is wrong:
        shoot3 k4 snaps 145 -> 144 (edge 136) and k8 141 -> 140 (edge 132).

        ``self.hud`` is the live bar (PlayScene always attaches it); without a
        HUD the bar stands at its 0x145F init width of 7 full cells."""
        if self.hud is not None:
            return self.hud.bar_right
        return C.TIMER_X + C.TIMER_CELLS * C.TILE

    def despawn_eyeball(self, monster):
        """Eyeball despawn (ROM 0x2EBB): C047--, and the scheduler budget
        gains one extra hatch tick."""
        monster.state = Enemy.COLLECTED              # despawned (type 0x00)
        self.eyeballs_alive = max(0, self.eyeballs_alive - 1)
        self.budget += 1                             # ROM 0x2EBF: inc (hl)
        self.events.append((self.frame, 'eyeball despawn (budget+1)'))

    # -------------------------------------------------------- round clearing
    def round_clear(self):
        """ROM 0x071D: the round is clear when every die has pips==0 (all
        hatched) AND every die-done flag is set (all monsters removed)."""
        return bool(self.dice) and \
            all(d.pips == 0 for d in self.dice) and \
            all(d.done for d in self.dice)

    def bonus_eligible(self):
        """ROM 0x074C: on a clear with no eyeball bugs alive the bonus game
        state (0xC016=4) is entered, otherwise the round completes."""
        return self.round_clear() and self.eyeballs_alive == 0
