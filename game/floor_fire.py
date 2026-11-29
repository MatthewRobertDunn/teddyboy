"""Floor-fire / floor-collapse state machine (ROM-derived).

The ROM's idle timer (RAM 0xC072 = 0x12, 7-frame animation cycle) triggers
a tile-clearing routine at PLAYER_TILE_COLLISION (0x3074) that zeroes the
0x83 platform tile under the player's feet when the timer expires.  The user
reports a fire animation phase between idle expiry and collapse; this module
models that with a 30-frame fire phase.

State machine (per player, per tile):
    IDLE  -> (timer expires) -> FIRE -> (after N frames) -> COLLAPSE
    Any reset condition cancels the timer and returns to IDLE.

The module is intentionally side-effect free: it reports state transitions
and the caller (PlayScene) applies the map/repaint/collision changes.
"""
import game.constants as C


class FloorFire:
    """Per-player floor-fire state machine.

    Usage:
        ff = FloorFire()
        ff.start(col, row)          # called when the player is grounded on 0x83
        ff.update()                 # call every frame while active
        if ff.phase == 'fire':
            level.map[ff.row][ff.col] = C.FLOOR_FIRE_MAP_BYTE
            level.repaint_tile(ff.col, ff.row)
        elif ff.phase == 'collapse':
            level.map[ff.row][ff.col] = 0x00
            level.repaint_tile(ff.col, ff.row)
            # player falls (existing physics takes over)
    """

    PHASE_OFF = 0        # not active
    PHASE_IDLE = 1       # timer running
    PHASE_FIRE = 2       # fire animation
    PHASE_COLLAPSE = 3   # tile cleared, player falls

    def __init__(self):
        self.phase = self.PHASE_OFF
        self.col = 0
        self.row = 0
        self._timer = 0
        self._fire_timer = 0

    @property
    def active(self):
        return self.phase != self.PHASE_OFF

    @property
    def igniting(self):
        """True on the frame the fire phase starts (for SFX)."""
        return self.phase == self.PHASE_FIRE and self._fire_timer == 0

    @property
    def collapsing(self):
        """True on the frame the collapse happens (for SFX + collision removal)."""
        return self.phase == self.PHASE_COLLAPSE

    def start(self, col, row):
        """Start the idle timer for the tile at (col, row).

        Only call this when the player is grounded on a 0x83 tile.
        """
        self.col = col % C.MAP_COLS
        self.row = row % C.MAP_ROWS
        self.phase = self.PHASE_IDLE
        self._timer = C.FLOOR_FIRE_IDLE_FRAMES
        self._fire_timer = 0

    def reset(self):
        """Cancel the floor-fire timer entirely."""
        self.phase = self.PHASE_OFF
        self._timer = 0
        self._fire_timer = 0

    def update(self):
        """Advance the state machine by one frame.

        Returns True if the state changed this frame (caller should check
        for transitions).
        """
        changed = False
        if self.phase == self.PHASE_IDLE:
            self._timer -= 1
            if self._timer <= 0:
                self.phase = self.PHASE_FIRE
                self._fire_timer = 0
                changed = True
        elif self.phase == self.PHASE_FIRE:
            self._fire_timer += 1
            if self._fire_timer >= C.FLOOR_FIRE_FIRE_FRAMES:
                self.phase = self.PHASE_COLLAPSE
                changed = True
        elif self.phase == self.PHASE_COLLAPSE:
            # collapse is a one-frame state; the caller handles the
            # map change and then calls reset()
            self.reset()
        return changed

    def fire_frame(self):
        """Return 0 or 1 for the fire animation frame index (2-frame cycle)."""
        if self.phase != self.PHASE_FIRE:
            return 0
        return (self._fire_timer // 4) % 2