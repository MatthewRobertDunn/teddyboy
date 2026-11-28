"""Attract-mode demo player.

ROM 0x403B holds a recorded input script (demo_input @0x3FFD reads pairs of
(duration, button-mask) starting at 0x403C; the stream ends where the data
degenerates at ROM 0x4288).  Button bits (measured against RAM 0xC002 during
gameplay): 0=up, 1=down, 2=left, 3=right, 4=button 1, 5=button 2.

The engine's input names are 'a' = SMS button 1 = JUMP and 'b' = button 2 =
SHOOT (config.DEFAULT_KEYMAP), so the ROM masks map as
BTN_JUMP = 0x10 (bit 4, button 1) and BTN_SHOOT = 0x20 (bit 5, button 2).
The recorded demo script contains mask 0x14 = left + button 1 = left + JUMP,
so the old names (which called bit 5 'a') fired the gun instead of jumping.
"""
import game.constants as C

BTN_UP, BTN_DOWN, BTN_LEFT, BTN_RIGHT = 1, 2, 4, 8
BTN_JUMP = 16      # SMS button 1 (ROM pad bit 4) - engine input name 'a'
BTN_SHOOT = 32     # SMS button 2 (ROM pad bit 5) - engine input name 'b'


class DemoInput:
    """Replays the ROM demo script; mimics demo_input @0x3FFD."""

    def __init__(self):
        from game import atlas
        pairs = [tuple(p) for p in atlas.rom_data()['demo_input_script']]
        self.script = pairs
        self.pair = 0
        self.frames_left = pairs[0][0] if pairs else 0
        self.mask = pairs[0][1] if pairs else 0
        self.prev_mask = 0
        self.done = len(pairs) == 0

    def _down(self, bit):
        return bool(self.mask & bit)

    def down(self, name):
        if self.done:
            return False
        return {'up': self._down(BTN_UP), 'down': self._down(BTN_DOWN),
                'left': self._down(BTN_LEFT), 'right': self._down(BTN_RIGHT),
                'a': self._down(BTN_JUMP), 'b': self._down(BTN_SHOOT),
                'start': False}[name]

    def pressed(self, name):
        """True on the frame the bit turned on (buttons_new in the ROM)."""
        bit = {'up': BTN_UP, 'down': BTN_DOWN, 'left': BTN_LEFT,
               'right': BTN_RIGHT, 'a': BTN_JUMP, 'b': BTN_SHOOT,
               'start': 0}[name]
        if not bit or self.done:
            return False
        return (self.mask & bit) and not (self.prev_mask & bit)

    def any_pressed(self):
        for n in ('up', 'down', 'left', 'right', 'a', 'b'):
            if self.pressed(n):
                return n
        return None

    def update(self):
        """Advance one frame."""
        if self.done:
            return
        self.prev_mask = self.mask
        self.frames_left -= 1
        if self.frames_left <= 0:
            self.pair += 1
            if self.pair >= len(self.script):
                self.done = True
                return
            dur, mask = self.script[self.pair]
            self.frames_left = dur
            self.mask = mask


class NullInput:
    """Input stub that does nothing (used when the demo is disabled)."""

    def down(self, name):
        return False

    def pressed(self, name):
        return False

    def any_pressed(self):
        return None

    def update(self):
        pass
