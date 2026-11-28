"""Input abstraction: keyboard + gamepads, mapped onto an SMS pad.

Buttons: up/down/left/right, a (button 1 = JUMP), b (button 2 = SHOOT), start.
Edge detection happens here (pressed = went down this frame).

A scripted input source (same format as the emulator scripts: lines of
"from to button") can be supplied for headless replay testing.
"""
import pygame

from config import DEFAULT_KEYMAP


class Input:
    def __init__(self, scripted=None):
        self.keys = set()
        self._held = set()                  # KEYDOWN-latched physical keys
        self.prev = set()
        self.quit_event = False
        self._pad_prev = set()
        self.scripted = scripted            # list of (from, to, button)
        self.frame = 0
        self.keymap = {}
        for k, v in DEFAULT_KEYMAP.items():
            self.keymap[k] = [getattr(pygame, n) for n in v if hasattr(pygame, n)]
        self.keymap.setdefault('fullscreen', [pygame.K_F11])
        self.keymap.setdefault('crt', [pygame.K_F2])
        self.keymap.setdefault('scale_up', [pygame.K_PLUS, pygame.K_EQUALS])
        self.keymap.setdefault('scale_down', [pygame.K_MINUS])
        self.joysticks = []
        try:
            pygame.joystick.init()
        except Exception:
            pass
        self._scan_joysticks()

    def _scan_joysticks(self):
        """(Re)build the joystick list; called on init and on hot-plug
        (JOYDEVICEADDED/JOYDEVICEREMOVED)."""
        self.joysticks = []
        try:
            for i in range(pygame.joystick.get_count()):
                js = pygame.joystick.Joystick(i)
                js.init()
                self.joysticks.append(js)
        except Exception:
            pass

    # ------------------------------------------------------------ gamepads
    def _pad_buttons(self):
        out = set()
        for js in self.joysticks:
            try:
                if js.get_numaxes() >= 2:
                    x, y = js.get_axis(0), js.get_axis(1)
                    if x < -0.5: out.add("left")
                    if x > 0.5: out.add("right")
                    if y < -0.5: out.add("up")
                    if y > 0.5: out.add("down")
                num_hats = js.get_numhats()
                if num_hats:
                    for hat in range(num_hats):
                        hx, hy = js.get_hat(hat)
                        if hx < 0: out.add("left")
                        if hx > 0: out.add("right")
                        if hy < 0: out.add("down")
                        if hy > 0: out.add("up")
                n = js.get_numbuttons()
                if n > 0 and js.get_button(0): out.add("a")
                if n > 1 and js.get_button(1): out.add("b")
                if n > 9 and js.get_button(9): out.add("start")
            except Exception:
                pass
        return out

    # -------------------------------------------------------------- update
    def update(self):
        self.frame += 1
        self._pad_prev = self.pad if hasattr(self, 'pad') else set()
        self.prev = self.keys
        self.quit_event = False
        # Keyboard hold latch: pygame does not repeat KEYDOWN, so rebuilding
        # self.keys from the event queue alone made a real held key register
        # for exactly ONE frame (only scripted input and gamepads worked).
        # KEYDOWN latches the key until its KEYUP; get_pressed() additionally
        # catches keys already held before the game started (a no-op under
        # the dummy video driver, which always reports all-False).
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                self.quit_event = True
            elif event.type == pygame.JOYDEVICEADDED:
                # gamepad plugged in at runtime: re-scan the device list
                self._scan_joysticks()
            elif event.type == pygame.JOYDEVICEREMOVED:
                self._scan_joysticks()
            elif event.type == pygame.KEYDOWN:
                self._held.add(event.key)
            elif event.type == pygame.KEYUP:
                self._held.discard(event.key)
        held = pygame.key.get_pressed()
        polled = {code for codes in self.keymap.values()
                  for code in codes if held[code]}
        self.keys = self._held | polled
        self.pad = self._pad_buttons()
        if self.scripted:
            for (a, b, btn) in self.scripted:
                if a <= self.frame < b:
                    self.keys.add('script:' + btn)

    def down(self, name):
        for code in self.keymap.get(name, []):
            if code in self.keys:
                return True
        if name in self.pad:
            return True
        return ('script:' + name) in self.keys

    def pressed(self, name):
        """True only on the frame the button went down."""
        if not self.down(name):
            return False
        for code in self.keymap.get(name, []):
            if code in self.keys and code not in self.prev:
                return True
        if name in self.pad and name not in self._pad_prev:
            return True
        code = 'script:' + name
        return code in self.keys and code not in self.prev

    def any_pressed(self):
        for name in ("up", "down", "left", "right", "a", "b", "start",
                     "pause"):
            if self.pressed(name):
                return name
        return None
