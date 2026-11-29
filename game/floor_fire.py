"""Floor-fire / floor-collapse state machine, traced from the ROM.

ROM sequence (all in the player update dispatcher RAM 0xC070, sub_2FA7h):

    entry countdown (state 1, 0x2FB9)
        C072 counts down 255 -> 0 over 256 frames.  A horizontal camera move
        resets it (0x2FC0-0x2FCC): A = (C073 - C022 + 0x10) & 0xFF >= 0x20,
        i.e. the countdown survives cam_ref-16 .. cam_ref+15 - 16 px one way
        and 17 px the other (measured with camera pokes on the round-1
        countdown and in the /tmp/ffx_walkL walk trace); vertical motion does
        not, so a standing jump (or a shot) leaves the countdown running.
        Measured in /tmp/ff_fire and /tmp/ff_jump2 (jump held f501-f547) and
        in /tmp/ff_jump and /tmp/ff_fire2 (shot at f500-f506): C072
        decrements every frame straight through both, and the fire still
        starts on the same frame f691.  On expiry the ROM scans DOWN the feet
        column (0x2FD5-0x300E, 28 rows, two columns per row, the feet column
        and the one to its right, wrapping at 32) for the first tile in
        0x80..0x83, stores that cell - 1 in RAM 0xC074 and switches to
        state 2.  No tile found -> state 1 is kept and the countdown restarts.
    idle / FIRE (state 2, 0x302C PLAYER_ANIM_IDLE)
        C071 is a 7-frame cycle; every 7 frames C072 decrements from 0x12.
        PLAYER_DRAW (0x303E) writes the fire tile 0x0E/0x0F (C072 bit 0) to
        the three nametable cells at 0xC074..+2.  With the nametable's 0x100
        base that is the red/yellow puff art, tiles 0x10E / 0x10F, which the
        ROM already holds in its pattern table (and assets/bg_patterns.json).
        Total 1 + 17*7 = 120 frames.  Input does not cancel this state.
    collapse (state 3, 0x3065 PLAYER_ANIM_TICK + 0x3074 PLAYER_TILE_COLLISION)
        for C071 = 1,2,3 the tile at 0xC074 is processed by the ROM's
        tile-collision routine (Level.fire_clear_cell) and 0xC074 advances
        one cell.  On the 4th tick the ROM returns to state 1, so the
        countdown restarts and the whole cycle can repeat - measured: the
        first fire (round 1 row 16, 0x83 platform) drops the player onto the
        row-20 0x80 wall top and the second fire clears that wall column
        (C074 0xCA8E..0xCA90, f1191-f1194).

The module is side-effect free: it only tracks the phase / timers and reports
what the caller (PlayScene) should draw, scan or clear.
"""
import game.constants as C


class FloorFire:
    """Per-player floor-fire / collapse state machine."""

    PHASE_OFF = 0        # not active
    PHASE_ENTRY = 1      # entry countdown (no visible fire)
    PHASE_FIRE = 2       # visible fire (3 animated nametable cells)
    PHASE_COLLAPSE = 3   # tile clearing, player falls

    # update() events
    EV_NONE = ''
    EV_RESET = 'reset'          # countdown restarted by a camera move
    EV_SCAN = 'scan'            # countdown expired: caller scans + aims
    EV_TILE = 'tile'            # fire tile changed: caller repaints
    EV_CLEAR = 'clear'          # collapse step: caller clears that cell
    EV_DONE = 'done'            # collapse finished: back to state 1

    def __init__(self):
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self):
        """Cancel the whole mechanic (ROM C070 = 0, e.g. on death)."""
        self.phase = self.PHASE_OFF
        self.col = 0                 # start column of the 3 cells (C074)
        self.row = 0
        self.cam_ref = 0             # ROM 0xC073, camera of the last check
        self._entry_timer = 0
        self._fire_frames = 0
        self.collapse_step = 0

    @property
    def active(self):
        return self.phase != self.PHASE_OFF

    def start(self, cam=0):
        """Enter the entry countdown (ROM round start: C070 = C00F = 1)."""
        self.phase = self.PHASE_ENTRY
        self.cam_ref = cam % C.MAP_W_PX
        self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
        self._fire_frames = 0
        self.collapse_step = 0

    def set_cell(self, col, row):
        """Aim the fire (ROM 0xC074): the cell the entry scan found, minus one.

        Also enters the FIRE phase (ROM 0x301D: C070 = 2, C071 = 1,
        C072 = 0x12), so the caller only calls it when the scan found a
        tile."""
        self.phase = self.PHASE_FIRE
        self.col = col % C.MAP_COLS
        self.row = row % C.MAP_ROWS
        self._fire_frames = 0
        self.collapse_step = 0

    # --------------------------------------------------------------- counters
    def c072(self):
        """Current ROM C072 value during the FIRE phase (0 at expiry)."""
        if self.phase != self.PHASE_FIRE or self._fire_frames <= 0:
            return 0
        return max(0, 0x12 - (1 + (self._fire_frames - 1)
                              // C.FLOOR_FIRE_ANIM_FRAMES))

    def fire_tile(self):
        """Nametable tile to draw during FIRE (0x10E/0x10F), or None."""
        if self.phase != self.PHASE_FIRE:
            return None
        c = self.c072()
        if c <= 0:
            return None
        return C.FLOOR_FIRE_TILE_B if (c & 1) else C.FLOOR_FIRE_TILE_A

    # --------------------------------------------------------------- advance
    def update(self, cam=None):
        """Advance one frame; returns one of the EV_* events.

        ``cam`` is the horizontal camera byte the ROM compares with C073
        (0x2FC0-0x2FCC); it only matters during the entry countdown.
        """
        if self.phase == self.PHASE_ENTRY:
            if cam is not None:
                # ROM 0x2FB9-0x2FC6: A = (C073 - C022 + 0x10) & 0xFF, and the
                # countdown restarts when A >= 0x20.  C022 is the ROM's
                # hscroll byte, i.e. -cam, so (C073 - C022) is (cam -
                # cam_ref): the no-reset window is cam_ref-16 .. cam_ref+15.
                # MEASURED (round-1 countdown, poke + walk traces): 16 px in
                # the -cam direction does NOT reset, 17 px does; 15 px in the
                # +cam direction does NOT reset, 16 px does.
                diff = ((cam % C.MAP_W_PX) - self.cam_ref + 0x10) & 0xFF
                if diff >= 0x20:
                    # moved past the window: C073 = C022, C072 = 0
                    self.cam_ref = cam % C.MAP_W_PX
                    self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
                    return self.EV_RESET
            self._entry_timer -= 1
            if self._entry_timer <= 0:
                # C072 hit 0: the caller scans and calls set_cell(), or the
                # countdown simply restarts (ROM 0x3010 is a plain ret)
                self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
                return self.EV_SCAN
            return self.EV_NONE

        if self.phase == self.PHASE_FIRE:
            prev = self.fire_tile()
            self._fire_frames += 1
            if self.c072() <= 0:
                # C072 reached 0: C070 = 3, C071 = 0, C072 = 0.  The first
                # tile clear only runs on the NEXT frame (ROM f811 sets the
                # state, f812 is the first collision).
                self.phase = self.PHASE_COLLAPSE
                self.collapse_step = 0
                return self.EV_NONE
            return self.EV_TILE if self.fire_tile() != prev else self.EV_NONE

        if self.phase == self.PHASE_COLLAPSE:
            if self.collapse_step < C.FLOOR_FIRE_CELLS:
                self.collapse_step += 1
                return self.EV_CLEAR       # clear cells[collapse_step - 1]
            # C071 = 4: back to state 1 with C072 = 0 (0x306E-0x3073)
            self.phase = self.PHASE_ENTRY
            self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
            self.collapse_step = 0
            return self.EV_DONE

        return self.EV_NONE

    # ------------------------------------------------------------- helpers
    def cells(self):
        """The three (col, row) cells the fire spans (ROM 0xC074..+2)."""
        return [((self.col + i) % C.MAP_COLS, self.row % C.MAP_ROWS)
                for i in range(C.FLOOR_FIRE_CELLS)]

    def collapse_cell(self):
        """The (col, row) cell the current collapse step clears.

        ROM 0x3065-0x3094: the collision runs on C074 and only THEN advances
        the pointer, so step 1 (C071 = 1) clears C074 itself, step 2 clears
        C074 + 1 and step 3 clears C074 + 2."""
        return ((self.col + self.collapse_step - 1) % C.MAP_COLS,
                self.row % C.MAP_ROWS)
