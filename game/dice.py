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
  chain (0x10 -> 0x16 -> 0x1B/0x1C -> 0x17 -> 0x18, handlers 0x2CF2/0x2DC1/
  0x2EFA/0x2F59/0x2E30/0x2E82 - 0x1C is 0x2DC1's second promote target at
  0x2E2B, taken when vx is negative; measured shoot3 k10 f2159-2262 = 104
  frames) ending in a despawn at the TIME bar (ROM 0x2EBB grants the scheduler
  one extra tick).
  The chain is an exact port of the ROM's object record (see DiceMonster's
  _eb_h10/_eb_h16/_eb_h1b/_eb_h17/_eb_h18 and the shared body sub_0471h):
  the phase counter is decremented BEFORE the move (so the frame that reaches
  phase 0 promotes without moving), the 0x16/0x1B handlers decelerate the
  velocity toward the LIVE bar edge and the 0x17 init re-derives the descent
  velocity from that target (0x00D3 in k10/k9, 0x00C8 in k4, 0x004B in k8,
  0x0137 in the bonus episode - it is NOT a constant), and the sprite is a
  two-frame animation (patterns 0x0C/0x0D, switching every 5 frames).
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
SAT_Y_BIAS = 0x20           # sub_049dh's row bias: a Y integer byte >= 0xE0
                            # is remapped by +0x20 (vy>0) or +0xE0 (vy<0) -
                            # applied exactly in DiceMonster._eb_integrate_y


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

    # Class-level defaults for the eyeball record, so a DiceMonster built
    # without __init__ (the sprite-fixture tests) can still be drawn.
    _eb_pat = C.EYEBALL_PATTERNS[0]
    _eb_xf = 0
    _eb_yf = 0

    # Eyeball state-chain types (ROM object +0x00, measured shoot3 k10)
    EB_S10, EB_S16, EB_S1B, EB_S17, EB_S18 = 0x10, 0x16, 0x1B, 0x17, 0x18
    EB_S1C = 0x1C                                  # ROM 0x2E2B (vx<0 variant)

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
        # ---- eyeball fly-away state chain (exact ROM port of the object
        # record: +0x00 type, +0x01 flags, +0x02 anim selector, +0x03 anim
        # frames, +0x04 anim frame, +0x05/+0x06 anim timer/reload, +0x08/+0x09
        # X 8.8, +0x0A/+0x0B Y 8.8, +0x12/13 vx, +0x14/15 vy, +0x16 phase,
        # +0x19 target, +0x1D bite timer).  Handlers 0x2CF2/0x2DC1/0x2EFA/
        # 0x2E30/0x2E82 + shared sub_0471h/sub_049dh/sub_053dh/0x149B.
        self.eyeball_frames = 0
        self.eyeball_state = self.EB_S10  # ROM +0x00
        self.eyeball_frame_in_state = 0   # frames within the current state
        self.eyeball_phase = 0            # ROM +0x16 (phase/bite phase)
        self._eb_f1 = 0                   # ROM +0x01 (bit0 = "initialised")
        self._eb_f2 = 0                   # ROM +0x02 (bit2 = script pending)
        self._eb_vx = 0                   # ROM +0x12/13 (signed 8.8)
        self._eb_vy = 0                   # ROM +0x14/15 (signed 8.8)
        self._eb_xf = 0                   # ROM +0x08 (X fraction)
        self._eb_yf = 0                   # ROM +0x0A (Y fraction)
        self._eb_target = 0               # ROM +0x19 (bar edge + 8)
        self._eb_bite_timer = 0           # ROM +0x1D (0x0A reload)
        self._eb_anim_frame = 0           # ROM +0x04
        self._eb_anim_timer = 0           # ROM +0x05
        self._eb_anim_reload = 0          # ROM +0x06
        self._eb_anim_frames = 0          # ROM +0x03
        self._eb_C028 = 0                 # per-frame vx register (sub_053dh)
        self._eb_C02A = 0                 # per-frame vy register (sub_049dh)
        self._eb_C027 = 0                 # per-frame VDP reg5 + flags (sub_0471h)
        self._eb_pat = C.EYEBALL_PATTERNS[0]  # current sprite pattern byte
        self.has_block = False           # the 3x3 block is BG, not this sprite
        # ENEMYPHYS: shrink physics state lives in the shared Enemy fields
        # (_shrink_vx / _shrink_vy_acc / _shrink_on_ground; ROM +0x12/0x13 vx,
        # +0x14/0x15 vy, +0x17 flags)

    # ------------------------------------------------------- ROM 0x2D64/0x2D90
    @staticmethod
    def _eb_axis_vel(dx, dy):
        """Phase = major/2, dominant axis +-0x200, minor axis
        (minor<<8)//(major>>1) via the 17-step restoring division sub_03EEh.

        ``dx``/``dy`` are the raw byte differences from the target (0x80 - SAT
        for the spawn, +0x19 - X / 0xB0 - Y for the 0x17 init); they are
        interpreted as SIGNED bytes exactly like the ROM's `neg`/`bit 7`.
        Returns (phase, vx, vy) as signed 8.8 ints."""
        sdx = dx if dx < 0x80 else dx - 0x100
        sdy = dy if dy < 0x80 else dy - 0x100
        adx, ady = abs(sdx), abs(sdy)
        if ady >= adx:                       # ROM 0x2D60 `cp e` / jp nc 0x2D90
            ph = ady >> 1
            vy = 0x0200 if sdy >= 0 else -0x0200
            vx = ((adx << 8) // ph) if ph else 0
            if sdx < 0:
                vx = -vx
        else:                                # ROM 0x2D64
            ph = adx >> 1
            vx = 0x0200 if sdx >= 0 else -0x0200
            vy = ((ady << 8) // ph) if ph else 0
            if sdy < 0:
                vy = -vy
        return ph, vx, vy

    @property
    def eb_s18_init(self):
        """ROM +0x01 bit0: the first type-0x18 frame is the 0x2ECB init.

        Kept as a settable property so the lifecycle tests can drive the
        init frame directly (they set it True and call update once)."""
        return not (self._eb_f1 & 0x01)

    @eb_s18_init.setter
    def eb_s18_init(self, value):
        if value:
            self._eb_f1 &= ~0x01
        else:
            self._eb_f1 |= 0x01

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
        # from the shooter; ROM 0x1D94 knock-up vy = 0xFD80 = -2.5 px/f).
        # The knock itself is C028 := C02A := 0x0400 (l1D69): both 8.8
        # positions gain 0x400 through the common integrators, preserving the
        # source's fractional bytes exactly, and the facing comes from the
        # shooter (flags := pad bit | 0x80) - see Enemy._begin_shrink.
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
        # ROM 0x1DB5 (SHRINK_INIT): (ix+0x1C) = 9 - the shrunk body's BODY_H
        # that sub_066B/sub_06FD add to its SAT Y.
        self.body_h = C.SHRUNK_BODY_D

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

    # ------------------------------------------------- eyeball state chain
    def _update_eyeball(self):
        """One frame of the ROM eyeball chain: the type handler + sub_0471h.

        Exact port of ROM 0x2CF2 (0x10) / 0x2DC1 (0x16) / 0x2EFA (0x1B) /
        0x2E30 (0x17) / 0x2E82 (0x18) plus the shared movement body
        sub_0471h -> sub_049dh (Y) + sub_053dh (X) and the shared TIME-bar
        routine 0x149B.  Every field of the object record is mirrored here so
        the per-frame trajectory, the sprite pose and the bar cadence are the
        ROM's, not a re-derived approximation.

        Frame shape (validated frame-exact against the four native shoot3
        episodes k10 f2158-2262, k9 f2164-2261, k4 f2185-2304, k8 f2388-2541;
        see tools/test_eyeball_lifecycle.py):

          0x10  phase decremented FIRST; the phase==0 frame promotes to 0x16
                and does NOT move, so it contributes exactly `phase` frames
                but only `phase-1` steps.
          0x16  one frame that DOES move (with the 0x10 velocity) while it
                decelerates toward the live bar edge / bar Y, then promotes
                to 0x1B (0x1C when vx < 0).
          0x1B  one moving frame; promotes to 0x17 when the two axis
                quotients agree, otherwise nudges the slower axis by 0x20.
          0x1C  the vx<0 mirror of 0x1B (ROM 0x2F59, reached from 0x16 at
                0x2E2B): same promote test with the X terms negated, and its
                nudge subtracts 0x20 from vx instead of adding.
          0x17  1 init frame (reuses the 0x2D64/0x2D90 derivation against
                +0x19 / 0xB0, no movement) + `phase` frames, the last of
                which promotes to 0x18 without moving.  Its per-frame vy
                register carries the ROM's 0x2E4E quirk (see _eb_h17).
          0x18  1 init frame (snap X to *(0xC044)+8, Y to 0xB0, no movement)
                + bite frames: +0x1D counts 0x0A down, each expiry decrements
                the bite phase and (unless it hit 0 -> despawn 0x2EBB) reloads
                and calls 0x149B, moving X by the one-shot C028 = 0xFF00.
        """
        self.eyeball_frames += 1
        self.eyeball_frame_in_state += 1
        self._eb_C028 = self._eb_C02A = self._eb_C027 = 0
        st = self.eyeball_state
        if st == self.EB_S10:
            self._eb_h10()
        elif st == self.EB_S16:
            self._eb_h16()
        elif st == self.EB_S1B:
            self._eb_h1b()
        elif st == self.EB_S1C:
            self._eb_h1c()
        elif st == self.EB_S17:
            self._eb_h17()
        elif st == self.EB_S18:
            self._eb_h18()
        self._eb_move_and_anim()

    # ------------------------------------------------------------ sub_0471h
    def _eb_move_and_anim(self):
        """ROM sub_0471h: per-frame integrate + sub_057fh sprite script/anim."""
        if self.state == Enemy.COLLECTED:
            return
        if not (self._eb_f2 & 0x04):
            # C027 is the handler's VDP-reg5 byte; bits 6/4 select the move.
            # All five eyeball handlers write 0x50, so both axes always move.
            if not (self._eb_C027 & 0x40) or (self._eb_C027 & 0x10):
                self._eb_integrate_y()
                self._eb_integrate_x()
        if self._eb_f2 & 0x04:
            self._eb_script_load()
            self._eb_write_pattern()         # sub_057fh `jp l05ebh`
        elif self._eb_f2 & 0x03:
            if self._eb_anim_tick():         # ROM sub_061C + anim routine 0
                self._eb_write_pattern()
        self._eb_C028 = self._eb_C02A = self._eb_C027 = 0

    def _eb_integrate_y(self):
        """ROM sub_049dh: 16-bit 8.8 Y accumulation + the 0xE0/0x20 row bias."""
        hl = (((self.wy & 0xFF) << 8) | self._eb_yf) + (self._eb_C02A & 0xFFFF)
        hl &= 0xFFFF
        self._eb_yf = hl & 0xFF
        a = (hl >> 8) & 0xFF
        if a >= 0xE0:                        # ROM 0x04AB-0x04B7
            if self._eb_C02A & 0x8000:       # vy negative -> row-0x20 space
                a = (a + 0xE0) & 0xFF
            else:
                a = (a + 0x20) & 0xFF
        self.wy = a

    def _eb_integrate_x(self):
        """ROM sub_053dh: 16-bit 8.8 X accumulation (C027 bit7 off = no
        off-screen despawn probe; every eyeball handler writes 0x50)."""
        hl = (((self.wx & 0xFF) << 8) | self._eb_xf) + (self._eb_C028 & 0xFFFF)
        hl &= 0xFFFF
        self._eb_xf = hl & 0xFF
        self.wx = (hl >> 8) & 0xFF

    def _eb_script_load(self):
        """ROM sub_057fh l0597h: read the 3-byte script at ROM 0x2DBC."""
        self._eb_f2 &= ~0x04
        self._eb_anim_frames = C.EYEBALL_SCRIPT[2]
        self._eb_anim_frame = 0
        self._eb_f1 |= 0x01

    def _eb_anim_tick(self):
        """ROM sub_061C + anim routine 0 (0x05D6): +0x05 counts down; on 0 it
        reloads from +0x06 and advances +0x04 modulo +0x03."""
        self._eb_anim_timer = (self._eb_anim_timer - 1) & 0xFF
        if self._eb_anim_timer != 0:
            return False
        self._eb_anim_timer = self._eb_anim_reload
        self._eb_anim_frame = (self._eb_anim_frame + 1) % self._eb_anim_frames
        return True

    def _eb_write_pattern(self):
        """ROM 0x05EB: pattern = ROM[+0x0C/+0x0D + offset].  The eyeball's
        script pointer advanced to 0x2DBF, so the frames are 0x0C / 0x0D."""
        self._eb_pat = C.EYEBALL_PATTERNS[self._eb_anim_frame]

    # ------------------------------------------------------------- handlers
    def _eb_h10(self):
        """ROM 0x2CF2 (type 0x10): fly away from the screen centre."""
        self._eb_C027 = 0x50
        if not (self._eb_f1 & 0x01):
            self._eb_enter_s10()             # ROM 0x2D20 (first frame)
            return
        self.eyeball_phase = (self.eyeball_phase - 1) & 0xFF
        if self.eyeball_phase == 0:          # ROM 0x2D01 -> 0x2D17
            self.eyeball_state = self.EB_S16
            self._eb_f1 = 0
            return
        self._eb_C028 = self._eb_vx           # ROM 0x2D04-0x2D13
        self._eb_C02A = self._eb_vy

    def _eb_enter_s10(self):
        """ROM 0x2D20: re-anchor to the object's SAT bytes and derive the
        fly-away phase/velocity from the screen position vs (0x80, 0x80)."""
        self._eb_f2 = 0x05                   # ROM 0x2D39 (+0x02 = 5)
        self._eb_anim_timer = C.EYEBALL_ANIM_RELOAD      # +0x05 = 5
        self._eb_anim_reload = C.EYEBALL_ANIM_RELOAD     # +0x06 = 5
        self._eb_anim_frames = C.EYEBALL_SCRIPT[2]
        self._eb_anim_frame = 0
        sx = self.wx & 0xFF
        sy = self.wy & 0xFF
        ph, vx, vy = self._eb_axis_vel((0x80 - sx) & 0xFF,
                                       (0x80 - sy) & 0xFF)
        self.eyeball_phase = ph & 0xFF
        self._eb_vx = vx & 0xFFFF
        self._eb_vy = vy & 0xFFFF

    def _eb_h16(self):
        """ROM 0x2DC1 (type 0x16): track the live bar edge, decelerate the
        velocity toward it, promote to 0x1B/0x1C when both axes agree."""
        self._eb_C027 = 0x50
        self._eb_C02A = self._eb_vy           # ROM 0x2DC6-0x2DCC
        self._eb_C028 = self._eb_vx           # ROM 0x2DD0-0x2DD6
        target = self.manager.bar_end_x() if self.manager else 0
        target &= 0xFF                        # ROM 0x2DD9-0x2DE0 (+0x19)
        self._eb_target = target
        a = ((target - (self.wx & 0xFF)) & 0xFF) ^ ((self._eb_vx >> 8) & 0xFF)
        c = 0
        if a & 0x80:                          # ROM 0x2DEC-0x2DFD
            de = 0x0020 if (self._eb_vx & 0x8000) else 0xFFE0
            self._eb_vx = (self._eb_vx + de) & 0xFFFF
            c = 1
        a = ((0xB0 - (self.wy & 0xFF)) & 0xFF) ^ ((self._eb_vy >> 8) & 0xFF)
        if not (a & 0x80):                    # ROM 0x2E06 -> 0x2E1B
            if (self._eb_vy >> 8) == 0:       # ROM 0x2E1D -> 0x2E10
                self._eb_vy = (self._eb_vy + 0x0020) & 0xFFFF
                return
            if c:                             # ROM 0x2E23 `ret nz`
                return
            self.eyeball_state = self.EB_S1B   # ROM 0x2E24
            if not (self._eb_vx & 0x8000):    # ROM 0x2E28 `bit 7,h`
                return
            self.eyeball_state = self.EB_S1C   # ROM 0x2E2B
            return
        de = 0x0020 if (self._eb_vy & 0x8000) else 0xFFE0
        self._eb_vy = (self._eb_vy + de) & 0xFFFF

    def _eb_h1b(self):
        """ROM 0x2EFA (type 0x1B): divide each velocity by the remaining
        distance; promote to 0x17 when the high bytes agree, else decelerate
        the slower axis by 0x20."""
        self._eb_C027 = 0x50
        e = (self._eb_target - (self.wx & 0xFF)) & 0xFF
        # sub_03EEh is a 16-bit/8-bit restoring division; divisor 0 -> 0.
        q1 = ((self._eb_vx & 0xFFFF) // e) & 0xFFFF if e else 0
        d = (q1 >> 8) & 0xFF
        e = (0xB0 - (self.wy & 0xFF)) & 0xFF
        q2 = ((self._eb_vy & 0xFFFF) // e) & 0xFFFF if e else 0
        self._eb_C028 = self._eb_vx
        self._eb_C02A = self._eb_vy
        a = (q2 >> 8) & 0xFF
        if a == d:                            # ROM 0x2F28 -> 0x2F50
            self.eyeball_state = self.EB_S17
            self._eb_f1 = 0
            return
        if a > d:                             # ROM 0x2F2B `jp nc, 0x2F3F`
            self._eb_vx = (self._eb_vx + 0x0020) & 0xFFFF
            return
        self._eb_vy = (self._eb_vy + 0x0020) & 0xFFFF

    def _eb_h1c(self):
        """ROM 0x2F59 (type 0x1C): the vx<0 mirror of 0x1B (0x2EFA).

        ROM 0x2DC1 promotes to 0x1C instead of 0x1B on the very same path
        (0x2E24 sets +0x00 = 0x1B, then 0x2E28 `bit 7,h` and 0x2E2B sets
        +0x00 = 0x1C when vx is negative), and OBJECT_JUMPTABLE (0x1945,
        index (state & 0x3F) - 1) maps 0x1C to 0x2F59 - the 28-entry table
        ends there (0x1945 + 2*27 = 0x197D is already code).  Without this
        handler an eyeball that reaches 0x1C has no handler at all, so its
        velocity registers stay 0 and it never promotes, never reaches 0x18
        and never despawns: it freezes in mid-screen for the rest of the
        round (measured: a spawn right of the live bar edge entering 0x1C
        holds X/Y byte-for-byte for 4000+ frames).

        The arithmetic is 0x2EFA mirrored on the X axis, so a leftward
        eyeball homing on a bar edge to its LEFT gets the same treatment the
        rightward one gets:
          0x2F5E-0x2F66  e = neg(+0x19 - +0x09) = (X - target) & 0xFF
          0x2F6D         C028 = vx   (this frame moves by the OLD vx)
          0x2F70-0x2F74  dividend = 0 - vx   (sbc hl,de after HL = 0)
          0x2F77         sub_03EEh -> q1 = (-vx) / (X - target); 0x2F7A d = h
                         (sub_03EEh's quotient is 0xFFFF for a zero divisor;
                         e != 0 is guaranteed only at state entry, not inside
                         the homing loop, where X can reach the target)
          0x2F7E-0x2F8B  q2 = vy / (0xB0 - Y);  C02A = vy (0x2F88)
          0x2F8F-0x2F93  cp d / jp z,0x2F50 / jp c,0x2F2E
          0x2F50         +0x00 = 0x17, +0x01 = 0  (promote, f1 cleared)
          0x2F2E         vy += 0x20  (shared with 0x1B)
          0x2F96-0x2FA4  vx += 0xFFE0 (-0x20, the mirrored nudge)
        """
        self._eb_C027 = 0x50
        e = ((self.wx & 0xFF) - self._eb_target) & 0xFF
        # sub_03EEh is a 16-bit/8-bit restoring division whose quotient is
        # 0xFFFF for a zero divisor (emulated instruction-exact), so both
        # quotients below keep that 0xFFFF.  The 0x1C divisor is
        # (X - target) & 0xFF: it IS nonzero at state entry (the 0x16 promote
        # 0x2E24/0x2E2B requires X strictly right of the target), but the
        # 0x1C homing loop moves X every frame and can land exactly on the
        # target, and (0xB0 - Y) is 0 on the bar row, so both zero cases are
        # reachable inside the loop and must not be approximated.
        q1 = (((-self._eb_vx) & 0xFFFF) // e) & 0xFFFF if e else 0xFFFF
        d = (q1 >> 8) & 0xFF
        e = (0xB0 - (self.wy & 0xFF)) & 0xFF
        q2 = ((self._eb_vy & 0xFFFF) // e) & 0xFFFF if e else 0xFFFF
        self._eb_C028 = self._eb_vx
        self._eb_C02A = self._eb_vy
        a = (q2 >> 8) & 0xFF
        if a == d:                            # ROM 0x2F90 -> 0x2F50
            self.eyeball_state = self.EB_S17
            self._eb_f1 = 0
            return
        if a < d:                             # ROM 0x2F93 `jp c, 0x2F2E`
            self._eb_vy = (self._eb_vy + 0x0020) & 0xFFFF
            return
        self._eb_vx = (self._eb_vx + 0xFFE0) & 0xFFFF

    def _eb_h17(self):
        """ROM 0x2E30 (type 0x17): steep descent toward the bar."""
        self._eb_C027 = 0x50
        if not (self._eb_f1 & 0x01):
            # ROM 0x2E5E: reuse the 0x2D64/0x2D90 derivation with the target
            # +0x19 (bar edge + 8) and the bar row 0xB0.  No movement here.
            self._eb_f1 |= 0x01
            ph, vx, vy = self._eb_axis_vel(
                (self._eb_target - (self.wx & 0xFF)) & 0xFF,
                (0xB0 - (self.wy & 0xFF)) & 0xFF)
            self.eyeball_phase = ph & 0xFF
            self._eb_vx = vx & 0xFFFF
            self._eb_vy = vy & 0xFFFF
            return
        self.eyeball_phase = (self.eyeball_phase - 1) & 0xFF
        if self.eyeball_phase == 0:           # ROM 0x2E3F -> 0x2E55
            self.eyeball_state = self.EB_S18
            self._eb_f1 = 0
            return
        self._eb_C028 = self._eb_vx           # ROM 0x2E42-0x2E48
        # ROM 0x2E4E `ld l,(ix+0x14)` loads +0x14 into BOTH halves of HL, so
        # the per-frame vy register is (vy_high << 8) | vy_high - with
        # vy = 0x0200 that is 0x0202, i.e. 2.0078 px/f, not 2.0.  Measured
        # k10 f2209 Y 131.93 = 129.91 + 0x0202 (a plain 0x0200 gives 131.91).
        hi = (self._eb_vy >> 8) & 0xFF
        self._eb_C02A = (hi << 8) | hi

    def _init_eyeball_bite(self):
        """ROM 0x2ECB (type 0x18 init): +0x16 = (min(C048,8)+1)/2+1, or the
        fixed 0x10 on the bonus branch (0x2ED8, game state 0xC016 == 0x86);
        +0x1D = 0x0A.  Measured shoot3 k10 (C048=3): phase 3 -> two bites then
        a despawn on the third tick (f2242/2252/2262)."""
        mgr = self.manager
        if mgr is not None and getattr(mgr, 'bonus_round', False):
            phase = 0x10                         # ROM 0x2ED8/0x2EDF
        else:
            total = mgr.eyeballs_total if mgr is not None else 0
            phase = ((min(total, 8) + 1) >> 1) + 1
        self.eyeball_phase = phase & 0xFF
        self._eb_bite_timer = C.EYEBALL_S18_BITE_FRAMES      # 0x0A

    def _eb_h18(self):
        """ROM 0x2E82 (type 0x18): sit on the TIME bar and bite it."""
        self._eb_C027 = 0x50
        if not (self._eb_f1 & 0x01):
            # ROM 0x2ECB: X = *(0xC044)+8 (the LIVE right edge), Y = 0xB0,
            # phase = (min(C048,8)+1)/2+1, +0x1D = 0x0A.  No movement.
            self.wx = (self.manager.bar_end_x() if self.manager else 0) & 0xFF
            self.wy = C.EYEBALL_BAR_Y
            self._init_eyeball_bite()
            self._eb_f1 |= 0x01
            return
        self._eb_bite_timer = (self._eb_bite_timer - 1) & 0xFF
        if self._eb_bite_timer != 0:          # ROM 0x2E91 `ret nz`
            return
        self.eyeball_phase = (self.eyeball_phase - 1) & 0xFF
        if self.eyeball_phase == 0:
            # ROM 0x2EBB -> 0x050F: C047--, C041++, type 0, +0xB = 0xE0 and
            # both sub-pixel fractions cleared (measured k10 f2262: X 146
            # unchanged, Y 224, +8/+0xA = 0).
            if self.manager is not None:
                self.manager.despawn_eyeball(self)
            self.wy = 0xE0
            self._eb_xf = self._eb_yf = 0
            return
        self._eb_bite_timer = C.EYEBALL_S18_BITE_FRAMES          # 0x0A
        # ROM 0x2EA3-0x2EA8: refuse the bite when the bar pointer is at the
        # last biteable cell.  (0xC016 == 0x86 is the bonus-round branch,
        # 0x2EB2 -> 0x3955, owned by the bonus-round work.)
        if self.manager is not None and \
                self.manager.bar_ptr_low() == C.EYEBALL_BAR_PTR_MIN:
            return
        self._eb_C028 = 0xFF00                # ROM 0x2EA9-0x2EAC (X -= 1)
        if self.manager is not None:
            self.manager.bite_timer()         # ROM 0x2EAF -> 0x149B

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

        The Y byte is returned raw (mod 256, not mod 224): ROM sub_049dh keeps
        the object row in a 256-byte field with its own 0xE0/0x20 bias, so a
        spawn with SAT Y >= 0xE0 (measured k8: 229) is stored and drawn as
        that raw byte and only lands on a real row on the first move."""
        if self.state == self.EYEBALL:
            return (int(self.wx) % SAT_WRAP, int(self.wy) % SAT_WRAP)
        return super().screen_pos(cam, vscroll)

    # ------------------------------------------------------------------ draw
    def draw(self, surf, cam, spr_pal, vscroll=C.VSCROLL_Y):
        if self.state == Enemy.COLLECTED:
            return
        if self.state == self.EYEBALL:
            # eyeball bug: 8x8 sprite, 2-frame ROM animation (the pattern
            # table at ROM 0x2DBF holds the bytes 0x0C / 0x0D, advanced every
            # 5 frames by sub_061C).  Measured shoot3 slot 51: f2159 0x0C,
            # f2164 0x0D, f2169 0x0C, ...  The old code drew a fixed 0x0C.
            # (The old-old code drew BG tile 0x6D, a red square.)
            x, y = self.screen_pos(cam, vscroll)
            surf.blit(atlas.sprite_pattern(self._eb_pat, spr_pal), (x, y + 1))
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
        # ROM 0xC016 == 0x86 is the bonus round; the type-0x18 init (0x2ECB)
        # takes its 0x2ED8 branch there (fixed bite phase 0x10 instead of
        # (min(C048,8)+1)/2+1).  Normal play leaves this False.
        self.bonus_round = False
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
            # ROM 0x077D-0x0783: the direction toggle 0xC043 increments
            # ONCE per tick, before the DJNZ batch loop, and `and 1` becomes
            # the DIR bit every copy of the batch stores into +0x17
            # (sub_079CH 0x079F `ld (iy+017h),h`).  The whole group therefore
            # faces the same way during the 16-frame emerge and beyond -- a
            # per-copy alternating variant would split the group in the
            # horizontal drift (native round-2/round-11: all four copies
            # carry +0x17 = 0x21 at spawn).
            variant = self.spawns
            self.spawns += 1
            for i in range(batch):
                # Per-copy ordinal: the Z80 B loop counter runs from the
                # batch size down to 1, so the first-spawned copy gets
                # ordinal `batch` and the last gets 1.  TIMER_B is
                # (batch - ordinal)*4 + 1 -> 1, 5, 9, 13 for a batch of 4
                # (native round-2/round-11 object dumps).
                ordinal = batch - i
                copy_timer_b = (batch - ordinal) * 4 + 1
                m = DiceMonster(die, self, variant=variant,
                                spawn_batch=ordinal,
                                timer_b=copy_timer_b)
                self.enemies.enemies.append(m)
                die.pips -= 1              # ROM sub_079CH: dec (ix+0)/copy
                self.budget -= 1           # ROM 0x0792: dec (hl)/copy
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
        self.eyeballs_alive += 1                     # ROM 0xC047
        self.eyeballs_total += 1                     # ROM 0xC048
        if bonus:                                    # ROM 0xC016 == 0x86
            self.bonus_round = True
        # ROM 0x2D3D/0x2D42: SAT X = (C022 + objX) & 0xFF, SAT Y = the same
        # byte add on C023.  The engine camera is cam = -C022 (the world blits
        # at -cam), so the object's SCREEN bytes are
        #     screenX = (wx - cam) & 0xFF   screenY = (wy - vscroll) & 0xFF
        # Using the raw world position here (the pre-merge bug) only happened
        # to work for a camera at 0 / vscroll 16.
        sx = (int(monster.wx) - int(self.cam)) % SAT_WRAP
        sy = (int(monster.wy) - int(self.vscroll)) % SAT_WRAP
        # ROM 0x2D4E-0x2D5F: signed byte differences from the screen centre.
        ph, vx, vy = DiceMonster._eb_axis_vel((0x80 - sx) & 0xFF,
                                              (0x80 - sy) & 0xFF)
        monster.eyeball_phase = ph & 0xFF
        monster._eb_vx = vx & 0xFFFF
        monster._eb_vy = vy & 0xFFFF
        # ROM 0x2D20 only rewrites the integer bytes +9/+0xB - the 8.8
        # sub-pixel fractions at +8/+0xA survive the switch and keep carrying
        # in the fly-away (measured k8: +8 = 0x40 at f2389, and the X step
        # lands on f2393/f2396, not f2392/f2395).  The shrunk monster's wx/wy
        # are floats in this engine, so their fractional part IS the ROM's
        # +8/+0xA bytes - carry them verbatim.
        monster._eb_xf = int(round(
            (monster.wx - int(monster.wx)) * 256)) & 0xFF
        monster._eb_yf = int(round(
            (monster.wy - int(monster.wy)) * 256)) & 0xFF
        # ROM 0x2D43/0x2D4B store the SAT bytes back into +9/+0xB: from here on
        # the object position IS the screen position (see screen_pos), so the
        # fly-away runs in screen space and the sprite writer adds cam back.
        # +0xB keeps the RAW SAT Y byte - sub_049dh applies its 0xE0/0x20 row
        # bias on the first moving frame (measured k8: SAT Y 229 at f2389 ->
        # 195 on the first moving frame f2390).
        monster.wx = sx
        monster.wy = sy
        # reset the rest of the eyeball record the way 0x1EC4/0x2D20 leave it
        monster._eb_f1 = 0
        monster._eb_f2 = 0
        monster._eb_target = 0
        monster._eb_bite_timer = 0
        monster._eb_anim_frame = 0
        monster._eb_anim_timer = 0
        monster._eb_anim_reload = 0
        monster._eb_anim_frames = 0
        monster._eb_C028 = monster._eb_C02A = monster._eb_C027 = 0
        monster._eb_pat = C.EYEBALL_PATTERNS[0]
        die = monster.die
        die.collected += 1
        if die.collected >= die.required:
            die.done = True
        self.events.append((self.frame, 'eyeball die=%d' % die.index))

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

    def bar_ptr_low(self):
        """Low byte of the ROM TIME-bar pointer 0xC044 (ROM 0x2EA3).

        The bar is built in sub_145fh as 7 (X, pattern) pairs at 0xC680+2k
        (X = 0x68+8k = 104+8k), so the pointer for the rightmost visible cell
        is 0xC680 + 2*slot with slot = (bar_px - 1) // 8.  0x149B steps the
        pointer back 2 when a cell is eaten, so the low byte is
        0x80 + 2*slot.  The type-0x18 handler (0x2EA3) refuses to bite when
        that byte is 0x82 (slot 1, the last biteable cell)."""
        if self.hud is not None:
            slot = (self.hud.bar_px - 1) // 8
            return (0x80 + 2 * slot) & 0xFF
        return 0x8C                            # full bar: 7th cell (slot 6)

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
