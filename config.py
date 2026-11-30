"""Teddy Boy - Modern Edition. Runtime configuration.

The framebuffer size and the presentation defaults live in
game/constants.py (the single source of truth) and are re-exported here so
both `config.NATIVE_W` and `game.constants.NATIVE_W` keep working.
"""
import os

from game.constants import (NATIVE_W, NATIVE_H, DEFAULT_SCALE, FPS)  # noqa: F401

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
USER_DIR = os.path.join(os.path.expanduser("~"), ".teddyboy")

# Window / presentation defaults (SCALE_OPTIONS etc. stay here: they are pure
# runtime UI config, not game constants)
SCALE_OPTIONS = [2, 3, 4, 5, 6]
CRT_DEFAULT = False
FULLSCREEN_DEFAULT = False

# The only keys saved to / restored from ~/.teddyboy/options.json.  The
# command-line cheats (--level / --infinite-lives) are deliberately NOT in this
# list: a cheat passed once must never come back as the default on the next
# launch, so it only lives on the opts dict of that single run.
PERSISTED_OPTIONS = ("scale", "crt", "fullscreen", "mute")

# Palette of the SMS (2 bits per channel) - exact values used by the original DAC
SMS_LEVELS = (0x00, 0x55, 0xAA, 0xFF)

# Key bindings (pygame key constants are resolved in input.py)
DEFAULT_KEYMAP = {
    "up":    ["K_UP", "K_w"],
    "down":  ["K_DOWN", "K_s"],
    "left":  ["K_LEFT", "K_a"],
    "right": ["K_RIGHT", "K_d"],
    "a":     ["K_z", "K_SPACE"],   # JUMP (button 1)
    "b":     ["K_x"],              # SHOOT (button 2)
    "start": ["K_RETURN", "K_KP_ENTER"],
    "pause": ["K_ESCAPE", "K_p"],
    "mute":  ["K_m"],
}
