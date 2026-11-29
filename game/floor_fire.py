"""Floor-fire / floor-collapse state machine, traced from the ROM.

ROM sequence (all in the player update dispatcher RAM 0xC070):

    entry countdown (0x2FB9, state 1)
        C072 counts down 255 -> 0 over 256 frames.  A horizontal camera move
        of >= 16 px resets it; vertical motion does not.  On expiry the ROM
        scans the feet column for the first tile < 0x84, stores cell - 1 in
        RAM 0xC074 and switches to state 2.
    idle / FIRE (0x302C PLAYER_ANIM_IDLE, state 2)
        C071 is a 7-frame cycle; every 7 frames C072 decrements from 0x12.
        PLAYER_DRAW (0x303E) writes the fire tile 0x0E/0x0F (C072 bit 0) to
        the three nametable cells at 0xC074..+2.  With the nametable's 0x100
        base that is the red/yellow puff art, tiles 0x10E / 0x10F, which the
        ROM already holds in its pattern table (and assets/bg_patterns.json).
        Total 1 + 17*7 = 120 frames.  Input does not cancel this state.
    collapse (0x3065 PLAYER_ANIM_TICK + 0x3074 PLAYER_TILE_COLLISION, state 3)
        for C071 = 1,2,3 the tile at 0xC074 is cleared (0x83 -> 0x00) and
        0xC074 advances one cell.  The feet lose support and the existing
        FALL physics takes over.

The module is side-effect free: it only tracks the phase / timers and reports
what the caller (PlayScene) should draw or clear.
"""
import game.constants as C


class FloorFire:
    """Per-player floor-fire / collapse state machine."""

    PHASE_OFF = 0        # not active
    PHASE_ENTRY = 1      # entry countdown (no visible fire)
    PHASE_FIRE = 2       # visible fire (3 animated nametable cells)
    PHASE_COLLAPSE = 3   # tile clearing, player falls

    def __init__(self):
        self.reset()

    # ------------------------------------------------------------------ state
    def reset(self):
        """Cancel the whole mechanic."""
        self.phase = self.PHASE_OFF
        self.col = 0                 # start column of the 3 fire cells
        self.row = 0
        self._entry_timer = 0
        self._fire_frames = 0
        self.collapse_step = 0

    @property
    def active(self):
        return self.phase != self.PHASE_OFF

    def start(self):
        """Begin the entry countdown (ROM 0x2FB9)."""
        self.phase = self.PHASE_ENTRY
        self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
        self._fire_frames = 0
        self.collapse_step = 0

    def set_cell(self, col, row):
        """Set the 3-cell fire span start (ROM 0xC074).  Called by the caller
        on the ENTRY -> FIRE transition, using the current feet position."""
        self.col = col % C.MAP_COLS
        self.row = row % C.MAP_ROWS

    # --------------------------------------------------------------- counters
    def c072(self):
        """Current ROM C072 value during the FIRE phase (0 at expiry)."""
        if self.phase != self.PHASE_FIRE or self._fire_frames <= 0:
            return 0
        return max(0, 0x12 - (1 + (self._fire_frames - 1) // C.FLOOR_FIRE_ANIM_FRAMES))

    def fire_tile(self):
        """Nametable tile to draw during FIRE (0x10E/0x10F), or None."""
        if self.phase != self.PHASE_FIRE:
            return None
        c = self.c072()
        if c <= 0:
            return None
        return C.FLOOR_FIRE_TILE_B if (c & 1) else C.FLOOR_FIRE_TILE_A

    # --------------------------------------------------------------- advance
    def update(self, walked=False):
        """Advance one frame.

        ``walked`` is True when the player moved horizontally this frame; it
        only matters during the entry countdown (ROM 0x2FC0-0x2FCC resets
        C072 on a >= 16 px camera move).  Returns True on a phase transition.
        """
        if self.phase == self.PHASE_ENTRY:
            if walked:
                self._entry_timer = C.FLOOR_FIRE_ENTRY_FRAMES
                return False
            self._entry_timer -= 1
            if self._entry_timer <= 0:
                self.phase = self.PHASE_FIRE
                self._fire_frames = 0
                return True
            return False

        if self.phase == self.PHASE_FIRE:
            self._fire_frames += 1
            if self.c072() <= 0:
                # C072 reached 0: the tile clear runs next (0x3065/0x3074)
                self.phase = self.PHASE_COLLAPSE
                self.collapse_step = 0
                return True
            return False

        if self.phase == self.PHASE_COLLAPSE:
            self.collapse_step += 1
            if self.collapse_step >= C.FLOOR_FIRE_CELLS:
                self.phase = self.PHASE_OFF
                return True
            return False

        return False

    # ------------------------------------------------------------- helpers
    def cells(self):
        """The three (col, row) cells the fire spans (ROM 0xC074..+2)."""
        return [((self.col + i) % C.MAP_COLS, self.row % C.MAP_ROWS)
                for i in range(C.FLOOR_FIRE_CELLS)]
