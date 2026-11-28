"""Teddy Boy - Modern Edition. Runtime configuration."""
import os

# Internal SMS-native framebuffer (the game is designed for this)
NATIVE_W, NATIVE_H = 256, 192

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ASSETS_DIR = os.path.join(BASE_DIR, "assets")
AUDIO_DIR = os.path.join(os.path.dirname(BASE_DIR), "audio")
USER_DIR = os.path.join(os.path.expanduser("~"), ".teddyboy")

FPS = 60

# Window / presentation defaults
DEFAULT_SCALE = 4           # 1024x768
SCALE_OPTIONS = [2, 3, 4, 5, 6]
CRT_DEFAULT = False
FULLSCREEN_DEFAULT = False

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
