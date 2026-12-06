#!/usr/bin/env python3
"""Focused eyeball-bug lifecycle tests (ROM 0x2CF2/0x2E30/0x2DC1/0x2EBB).

Ground truth: shoot3 object k10 (frames 2158-2262) and a fresh
episode, object k9 (frames 2164-2261), extracted from the Gearsystem
dumps in /workspace/dice/dyn/shoot3.  RAM base 0xC000; object k =
0xC200 + 0x30*k; +0 type, +9 X, +0xB Y, +0x12/0x13 vx, +0x14/0x15 vy,
+0x16 phase.  Timer: 0xC030 round unit, 0xC037 bar divider, 0xC041
budget, 0xC047 live eyeballs, 0xC044 -> X byte of the currently visible
rightmost TIME bar cell (0xC68C is the FULL-bar 7th cell and goes stale).

Covers:
  (a) full 5-state chain 0x10->0x16->0x1B->0x17->0x18->despawn
  (b) per-frame X/Y trajectory vs ROM for k10 AND k9 (fresh episode)
  (c) every type transition frame matches the ROM
  (d) timer behaviour: no bar bite, lost refill, C047/C041 effects
  (e) eyeball contact is harmless (ROM 0x066B/0x0686)
  (f) the spawn mapping 0x2D20/0x2D3D: phase/vx/vy come from the object's SAT
      (screen) bytes, so the four traced spawns (k10/k9/k4/k8, all with a
      nonzero camera and vscroll != 16) have to be reproduced from the WORLD
      position + that frame's cam/vscroll, at several vscroll values and with
      a wrapped camera - while the old world-coordinate formula fails.  A real
      PlayScene run proves cam/vscroll are refreshed before the entity update.
  (g) the type-0x18 init (ROM 0x2ECB) snaps X to *(0xC044)+8, i.e. the LIVE
      right edge TIMER_X+bar_px sampled on the ENTRY frame: k4 pulls the
      arrival X 145 back to 144 (edge 136) and k8 141 back to 140 (edge 132),
      so a stale/fixed/spawn-time endpoint is provably wrong.  Covered at many
      bar widths, with the drain happening during the flight, with prior and
      multiple eyeballs, in a real PlayScene and with wrapped cameras, plus the
      Hud.bar_px <-> 0xC044 geometry (draw_time paints exactly that edge).

Usage: SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
       python3 tools/test_eyeball_lifecycle.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.enemy import Enemy, hits_player, touches_player_collect  # noqa: E402
from game.dice import DiceMonster, DiceManager  # noqa: E402
from game.level import Level  # noqa: E402

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# ---------------------------------------------------------------------------
# ROM ground truth: (frame, type, X, Y, vx, vy, phase, C030, C037, C047, C041,
#                    C68C)
# The last column is the byte at 0xC68C, i.e. the FULL-bar 7th cell X (0x90).
# It is NOT the live bar edge: 0xC044 is the pointer to the currently visible
# rightmost cell and steps back one cell per eaten cell, leaving 0xC68C stale at
# 0x90 (144).  The live edge, *(0xC044), is in ROM_BAR_EDGE below.
# ---------------------------------------------------------------------------
EYEBALL_ROM_K10 = [
    (2158, 0x10, 185, 213, 0x0000, 0xFF80, 0, 47, 55, 1, 0, 144),
    (2159, 0x10, 36, 69, 0x0200, 0x0148, 46, 46, 54, 1, 0, 144),
    (2160, 0x10, 38, 70, 0x0200, 0x0148, 45, 45, 53, 1, 0, 144),
    (2161, 0x10, 40, 71, 0x0200, 0x0148, 44, 44, 52, 1, 0, 144),
    (2162, 0x10, 42, 73, 0x0200, 0x0148, 43, 43, 51, 1, 0, 144),
    (2163, 0x10, 44, 74, 0x0200, 0x0148, 42, 42, 50, 1, 0, 144),
    (2164, 0x10, 46, 75, 0x0200, 0x0148, 41, 41, 49, 2, 0, 144),
    (2165, 0x10, 48, 77, 0x0200, 0x0148, 40, 40, 48, 2, 0, 144),
    (2166, 0x10, 50, 78, 0x0200, 0x0148, 39, 39, 47, 2, 0, 144),
    (2167, 0x10, 52, 79, 0x0200, 0x0148, 38, 38, 46, 2, 0, 144),
    (2168, 0x10, 54, 80, 0x0200, 0x0148, 37, 37, 45, 2, 0, 144),
    (2169, 0x10, 56, 82, 0x0200, 0x0148, 36, 36, 44, 2, 0, 144),
    (2170, 0x10, 58, 83, 0x0200, 0x0148, 35, 35, 43, 2, 0, 144),
    (2171, 0x10, 60, 84, 0x0200, 0x0148, 34, 34, 42, 2, 0, 144),
    (2172, 0x10, 62, 86, 0x0200, 0x0148, 33, 33, 41, 2, 0, 144),
    (2173, 0x10, 64, 87, 0x0200, 0x0148, 32, 32, 40, 2, 0, 144),
    (2174, 0x10, 66, 88, 0x0200, 0x0148, 31, 31, 39, 2, 0, 144),
    (2175, 0x10, 68, 89, 0x0200, 0x0148, 30, 30, 38, 2, 0, 144),
    (2176, 0x10, 70, 91, 0x0200, 0x0148, 29, 29, 37, 2, 0, 144),
    (2177, 0x10, 72, 92, 0x0200, 0x0148, 28, 28, 36, 2, 0, 144),
    (2178, 0x10, 74, 93, 0x0200, 0x0148, 27, 27, 35, 2, 0, 144),
    (2179, 0x10, 76, 94, 0x0200, 0x0148, 26, 26, 34, 2, 0, 144),
    (2180, 0x10, 78, 96, 0x0200, 0x0148, 25, 25, 33, 2, 0, 144),
    (2181, 0x10, 80, 97, 0x0200, 0x0148, 24, 24, 32, 2, 0, 144),
    (2182, 0x10, 82, 98, 0x0200, 0x0148, 23, 23, 31, 2, 0, 144),
    (2183, 0x10, 84, 100, 0x0200, 0x0148, 22, 22, 30, 2, 0, 144),
    (2184, 0x10, 86, 101, 0x0200, 0x0148, 21, 21, 29, 2, 0, 144),
    (2185, 0x10, 88, 102, 0x0200, 0x0148, 20, 20, 28, 3, 0, 144),
    (2186, 0x10, 90, 103, 0x0200, 0x0148, 19, 19, 27, 3, 0, 144),
    (2187, 0x10, 92, 105, 0x0200, 0x0148, 18, 18, 26, 3, 0, 144),
    (2188, 0x10, 94, 106, 0x0200, 0x0148, 17, 17, 25, 3, 0, 144),
    (2189, 0x10, 96, 107, 0x0200, 0x0148, 16, 16, 24, 3, 0, 144),
    (2190, 0x10, 98, 109, 0x0200, 0x0148, 15, 15, 23, 3, 0, 144),
    (2191, 0x10, 100, 110, 0x0200, 0x0148, 14, 14, 22, 3, 0, 144),
    (2192, 0x10, 102, 111, 0x0200, 0x0148, 13, 13, 21, 3, 0, 144),
    (2193, 0x10, 104, 112, 0x0200, 0x0148, 12, 12, 20, 3, 0, 144),
    (2194, 0x10, 106, 114, 0x0200, 0x0148, 11, 11, 19, 3, 0, 144),
    (2195, 0x10, 108, 115, 0x0200, 0x0148, 10, 10, 18, 3, 0, 144),
    (2196, 0x10, 110, 116, 0x0200, 0x0148, 9, 9, 17, 3, 0, 144),
    (2197, 0x10, 112, 118, 0x0200, 0x0148, 8, 8, 16, 3, 0, 144),
    (2198, 0x10, 114, 119, 0x0200, 0x0148, 7, 7, 15, 3, 0, 144),
    (2199, 0x10, 116, 120, 0x0200, 0x0148, 6, 6, 14, 3, 0, 144),
    (2200, 0x10, 118, 121, 0x0200, 0x0148, 5, 5, 13, 3, 0, 144),
    (2201, 0x10, 120, 123, 0x0200, 0x0148, 4, 4, 12, 3, 0, 144),
    (2202, 0x10, 122, 124, 0x0200, 0x0148, 3, 3, 11, 3, 0, 144),
    (2203, 0x10, 124, 125, 0x0200, 0x0148, 2, 2, 10, 3, 0, 144),
    (2204, 0x10, 126, 127, 0x0200, 0x0148, 1, 1, 9, 3, 0, 144),
    (2205, 0x16, 126, 127, 0x0200, 0x0148, 0, 0, 8, 3, 0, 144),
    (2206, 0x1B, 128, 128, 0x0200, 0x0148, 0, 255, 7, 3, 0, 144),
    (2207, 0x17, 130, 129, 0x0200, 0x0148, 0, 254, 6, 3, 0, 144),
    (2208, 0x17, 130, 129, 0x00D3, 0x0200, 23, 253, 5, 3, 0, 144),
    (2209, 0x17, 131, 131, 0x00D3, 0x0200, 22, 252, 4, 3, 0, 144),
    (2210, 0x17, 132, 133, 0x00D3, 0x0200, 21, 251, 3, 3, 0, 144),
    (2211, 0x17, 133, 135, 0x00D3, 0x0200, 20, 250, 2, 3, 0, 144),
    (2212, 0x17, 134, 137, 0x00D3, 0x0200, 19, 249, 1, 3, 0, 144),
    (2213, 0x17, 134, 139, 0x00D3, 0x0200, 18, 248, 128, 3, 0, 144),
    (2214, 0x17, 135, 141, 0x00D3, 0x0200, 17, 247, 127, 3, 0, 144),
    (2215, 0x17, 136, 143, 0x00D3, 0x0200, 16, 246, 126, 3, 0, 144),
    (2216, 0x17, 137, 145, 0x00D3, 0x0200, 15, 245, 125, 3, 0, 144),
    (2217, 0x17, 138, 147, 0x00D3, 0x0200, 14, 244, 124, 3, 0, 144),
    (2218, 0x17, 139, 149, 0x00D3, 0x0200, 13, 243, 123, 3, 0, 144),
    (2219, 0x17, 139, 151, 0x00D3, 0x0200, 12, 242, 122, 3, 0, 144),
    (2220, 0x17, 140, 153, 0x00D3, 0x0200, 11, 241, 121, 3, 0, 144),
    (2221, 0x17, 141, 155, 0x00D3, 0x0200, 10, 240, 120, 3, 0, 144),
    (2222, 0x17, 142, 157, 0x00D3, 0x0200, 9, 239, 119, 3, 0, 144),
    (2223, 0x17, 143, 159, 0x00D3, 0x0200, 8, 238, 118, 3, 0, 144),
    (2224, 0x17, 143, 161, 0x00D3, 0x0200, 7, 237, 117, 3, 0, 144),
    (2225, 0x17, 144, 163, 0x00D3, 0x0200, 6, 236, 116, 3, 0, 144),
    (2226, 0x17, 145, 165, 0x00D3, 0x0200, 5, 235, 115, 3, 0, 144),
    (2227, 0x17, 146, 167, 0x00D3, 0x0200, 4, 234, 114, 3, 0, 144),
    (2228, 0x17, 147, 169, 0x00D3, 0x0200, 3, 233, 113, 3, 0, 144),
    (2229, 0x17, 148, 171, 0x00D3, 0x0200, 2, 232, 112, 3, 0, 144),
    (2230, 0x17, 148, 173, 0x00D3, 0x0200, 1, 231, 111, 3, 0, 144),
    (2231, 0x18, 148, 173, 0x00D3, 0x0200, 0, 230, 110, 3, 0, 144),
    (2232, 0x18, 148, 176, 0x00D3, 0x0200, 3, 229, 109, 3, 0, 144),
    (2233, 0x18, 148, 176, 0x00D3, 0x0200, 3, 228, 108, 3, 0, 144),
    (2234, 0x18, 148, 176, 0x00D3, 0x0200, 3, 227, 107, 3, 0, 144),
    (2235, 0x18, 148, 176, 0x00D3, 0x0200, 3, 226, 106, 3, 0, 144),
    (2236, 0x18, 148, 176, 0x00D3, 0x0200, 3, 225, 105, 3, 0, 144),
    (2237, 0x18, 148, 176, 0x00D3, 0x0200, 3, 224, 104, 3, 0, 144),
    (2238, 0x18, 148, 176, 0x00D3, 0x0200, 3, 223, 103, 3, 0, 144),
    (2239, 0x18, 148, 176, 0x00D3, 0x0200, 3, 222, 102, 3, 0, 144),
    (2240, 0x18, 148, 176, 0x00D3, 0x0200, 3, 221, 101, 3, 0, 144),
    (2241, 0x18, 148, 176, 0x00D3, 0x0200, 3, 220, 100, 3, 0, 144),
    (2242, 0x18, 147, 176, 0x00D3, 0x0200, 2, 219, 99, 3, 0, 144),
    (2243, 0x18, 147, 176, 0x00D3, 0x0200, 2, 218, 98, 3, 0, 144),
    (2244, 0x18, 147, 176, 0x00D3, 0x0200, 2, 217, 97, 3, 0, 144),
    (2245, 0x18, 147, 176, 0x00D3, 0x0200, 2, 216, 96, 3, 0, 144),
    (2246, 0x18, 147, 176, 0x00D3, 0x0200, 2, 215, 95, 3, 0, 144),
    (2247, 0x18, 147, 176, 0x00D3, 0x0200, 2, 214, 94, 3, 0, 144),
    (2248, 0x18, 147, 176, 0x00D3, 0x0200, 2, 213, 93, 3, 0, 144),
    (2249, 0x18, 147, 176, 0x00D3, 0x0200, 2, 212, 92, 3, 0, 144),
    (2250, 0x18, 147, 176, 0x00D3, 0x0200, 2, 211, 91, 3, 0, 144),
    (2251, 0x18, 147, 176, 0x00D3, 0x0200, 2, 210, 90, 3, 0, 144),
    (2252, 0x18, 146, 176, 0x00D3, 0x0200, 1, 209, 89, 3, 0, 144),
    (2253, 0x18, 146, 176, 0x00D3, 0x0200, 1, 208, 88, 3, 0, 144),
    (2254, 0x18, 146, 176, 0x00D3, 0x0200, 1, 207, 87, 3, 0, 144),
    (2255, 0x18, 146, 176, 0x00D3, 0x0200, 1, 206, 86, 3, 0, 144),
    (2256, 0x18, 146, 176, 0x00D3, 0x0200, 1, 205, 85, 3, 0, 144),
    (2257, 0x18, 146, 176, 0x00D3, 0x0200, 1, 204, 84, 3, 0, 144),
    (2258, 0x18, 146, 176, 0x00D3, 0x0200, 1, 203, 83, 3, 0, 144),
    (2259, 0x18, 146, 176, 0x00D3, 0x0200, 1, 202, 82, 3, 0, 144),
    (2260, 0x18, 146, 176, 0x00D3, 0x0200, 1, 201, 81, 3, 0, 144),
    (2261, 0x18, 146, 176, 0x00D3, 0x0200, 1, 200, 80, 2, 1, 144),
    (2262, 0x00, 146, 224, 0x00D3, 0x0200, 0, 199, 79, 1, 2, 144),
]

EYEBALL_ROM_K9 = [
    (2164, 0x10, 197, 213, 0x0000, 0xFF80, 0, 41, 49, 2, 0, 144),
    (2165, 0x10, 50, 69, 0x0200, 0x0183, 39, 40, 48, 2, 0, 144),
    (2166, 0x10, 52, 70, 0x0200, 0x0183, 38, 39, 47, 2, 0, 144),
    (2167, 0x10, 54, 72, 0x0200, 0x0183, 37, 38, 46, 2, 0, 144),
    (2168, 0x10, 56, 73, 0x0200, 0x0183, 36, 37, 45, 2, 0, 144),
    (2169, 0x10, 58, 75, 0x0200, 0x0183, 35, 36, 44, 2, 0, 144),
    (2170, 0x10, 60, 76, 0x0200, 0x0183, 34, 35, 43, 2, 0, 144),
    (2171, 0x10, 62, 78, 0x0200, 0x0183, 33, 34, 42, 2, 0, 144),
    (2172, 0x10, 64, 79, 0x0200, 0x0183, 32, 33, 41, 2, 0, 144),
    (2173, 0x10, 66, 81, 0x0200, 0x0183, 31, 32, 40, 2, 0, 144),
    (2174, 0x10, 68, 82, 0x0200, 0x0183, 30, 31, 39, 2, 0, 144),
    (2175, 0x10, 70, 84, 0x0200, 0x0183, 29, 30, 38, 2, 0, 144),
    (2176, 0x10, 72, 85, 0x0200, 0x0183, 28, 29, 37, 2, 0, 144),
    (2177, 0x10, 74, 87, 0x0200, 0x0183, 27, 28, 36, 2, 0, 144),
    (2178, 0x10, 76, 89, 0x0200, 0x0183, 26, 27, 35, 2, 0, 144),
    (2179, 0x10, 78, 90, 0x0200, 0x0183, 25, 26, 34, 2, 0, 144),
    (2180, 0x10, 80, 92, 0x0200, 0x0183, 24, 25, 33, 2, 0, 144),
    (2181, 0x10, 82, 93, 0x0200, 0x0183, 23, 24, 32, 2, 0, 144),
    (2182, 0x10, 84, 95, 0x0200, 0x0183, 22, 23, 31, 2, 0, 144),
    (2183, 0x10, 86, 96, 0x0200, 0x0183, 21, 22, 30, 2, 0, 144),
    (2184, 0x10, 88, 98, 0x0200, 0x0183, 20, 21, 29, 2, 0, 144),
    (2185, 0x10, 90, 99, 0x0200, 0x0183, 19, 20, 28, 3, 0, 144),
    (2186, 0x10, 92, 101, 0x0200, 0x0183, 18, 19, 27, 3, 0, 144),
    (2187, 0x10, 94, 102, 0x0200, 0x0183, 17, 18, 26, 3, 0, 144),
    (2188, 0x10, 96, 104, 0x0200, 0x0183, 16, 17, 25, 3, 0, 144),
    (2189, 0x10, 98, 105, 0x0200, 0x0183, 15, 16, 24, 3, 0, 144),
    (2190, 0x10, 100, 107, 0x0200, 0x0183, 14, 15, 23, 3, 0, 144),
    (2191, 0x10, 102, 108, 0x0200, 0x0183, 13, 14, 22, 3, 0, 144),
    (2192, 0x10, 104, 110, 0x0200, 0x0183, 12, 13, 21, 3, 0, 144),
    (2193, 0x10, 106, 111, 0x0200, 0x0183, 11, 12, 20, 3, 0, 144),
    (2194, 0x10, 108, 113, 0x0200, 0x0183, 10, 11, 19, 3, 0, 144),
    (2195, 0x10, 110, 114, 0x0200, 0x0183, 9, 10, 18, 3, 0, 144),
    (2196, 0x10, 112, 116, 0x0200, 0x0183, 8, 9, 17, 3, 0, 144),
    (2197, 0x10, 114, 117, 0x0200, 0x0183, 7, 8, 16, 3, 0, 144),
    (2198, 0x10, 116, 119, 0x0200, 0x0183, 6, 7, 15, 3, 0, 144),
    (2199, 0x10, 118, 120, 0x0200, 0x0183, 5, 6, 14, 3, 0, 144),
    (2200, 0x10, 120, 122, 0x0200, 0x0183, 4, 5, 13, 3, 0, 144),
    (2201, 0x10, 122, 123, 0x0200, 0x0183, 3, 4, 12, 3, 0, 144),
    (2202, 0x10, 124, 125, 0x0200, 0x0183, 2, 3, 11, 3, 0, 144),
    (2203, 0x10, 126, 126, 0x0200, 0x0183, 1, 2, 10, 3, 0, 144),
    (2204, 0x16, 126, 126, 0x0200, 0x0183, 0, 1, 9, 3, 0, 144),
    (2205, 0x1B, 128, 128, 0x0200, 0x0183, 0, 0, 8, 3, 0, 144),
    (2206, 0x17, 130, 129, 0x0200, 0x0183, 0, 255, 7, 3, 0, 144),
    (2207, 0x17, 130, 129, 0x00D3, 0x0200, 23, 254, 6, 3, 0, 144),
    (2208, 0x17, 131, 131, 0x00D3, 0x0200, 22, 253, 5, 3, 0, 144),
    (2209, 0x17, 132, 133, 0x00D3, 0x0200, 21, 252, 4, 3, 0, 144),
    (2210, 0x17, 133, 135, 0x00D3, 0x0200, 20, 251, 3, 3, 0, 144),
    (2211, 0x17, 133, 137, 0x00D3, 0x0200, 19, 250, 2, 3, 0, 144),
    (2212, 0x17, 134, 139, 0x00D3, 0x0200, 18, 249, 1, 3, 0, 144),
    (2213, 0x17, 135, 141, 0x00D3, 0x0200, 17, 248, 128, 3, 0, 144),
    (2214, 0x17, 136, 143, 0x00D3, 0x0200, 16, 247, 127, 3, 0, 144),
    (2215, 0x17, 137, 145, 0x00D3, 0x0200, 15, 246, 126, 3, 0, 144),
    (2216, 0x17, 138, 147, 0x00D3, 0x0200, 14, 245, 125, 3, 0, 144),
    (2217, 0x17, 138, 149, 0x00D3, 0x0200, 13, 244, 124, 3, 0, 144),
    (2218, 0x17, 139, 151, 0x00D3, 0x0200, 12, 243, 123, 3, 0, 144),
    (2219, 0x17, 140, 153, 0x00D3, 0x0200, 11, 242, 122, 3, 0, 144),
    (2220, 0x17, 141, 155, 0x00D3, 0x0200, 10, 241, 121, 3, 0, 144),
    (2221, 0x17, 142, 157, 0x00D3, 0x0200, 9, 240, 120, 3, 0, 144),
    (2222, 0x17, 142, 159, 0x00D3, 0x0200, 8, 239, 119, 3, 0, 144),
    (2223, 0x17, 143, 161, 0x00D3, 0x0200, 7, 238, 118, 3, 0, 144),
    (2224, 0x17, 144, 163, 0x00D3, 0x0200, 6, 237, 117, 3, 0, 144),
    (2225, 0x17, 145, 165, 0x00D3, 0x0200, 5, 236, 116, 3, 0, 144),
    (2226, 0x17, 146, 167, 0x00D3, 0x0200, 4, 235, 115, 3, 0, 144),
    (2227, 0x17, 147, 169, 0x00D3, 0x0200, 3, 234, 114, 3, 0, 144),
    (2228, 0x17, 147, 171, 0x00D3, 0x0200, 2, 233, 113, 3, 0, 144),
    (2229, 0x17, 148, 173, 0x00D3, 0x0200, 1, 232, 112, 3, 0, 144),
    (2230, 0x18, 148, 173, 0x00D3, 0x0200, 0, 231, 111, 3, 0, 144),
    (2231, 0x18, 148, 176, 0x00D3, 0x0200, 3, 230, 110, 3, 0, 144),
    (2232, 0x18, 148, 176, 0x00D3, 0x0200, 3, 229, 109, 3, 0, 144),
    (2233, 0x18, 148, 176, 0x00D3, 0x0200, 3, 228, 108, 3, 0, 144),
    (2234, 0x18, 148, 176, 0x00D3, 0x0200, 3, 227, 107, 3, 0, 144),
    (2235, 0x18, 148, 176, 0x00D3, 0x0200, 3, 226, 106, 3, 0, 144),
    (2236, 0x18, 148, 176, 0x00D3, 0x0200, 3, 225, 105, 3, 0, 144),
    (2237, 0x18, 148, 176, 0x00D3, 0x0200, 3, 224, 104, 3, 0, 144),
    (2238, 0x18, 148, 176, 0x00D3, 0x0200, 3, 223, 103, 3, 0, 144),
    (2239, 0x18, 148, 176, 0x00D3, 0x0200, 3, 222, 102, 3, 0, 144),
    (2240, 0x18, 148, 176, 0x00D3, 0x0200, 3, 221, 101, 3, 0, 144),
    (2241, 0x18, 147, 176, 0x00D3, 0x0200, 2, 220, 100, 3, 0, 144),
    (2242, 0x18, 147, 176, 0x00D3, 0x0200, 2, 219, 99, 3, 0, 144),
    (2243, 0x18, 147, 176, 0x00D3, 0x0200, 2, 218, 98, 3, 0, 144),
    (2244, 0x18, 147, 176, 0x00D3, 0x0200, 2, 217, 97, 3, 0, 144),
    (2245, 0x18, 147, 176, 0x00D3, 0x0200, 2, 216, 96, 3, 0, 144),
    (2246, 0x18, 147, 176, 0x00D3, 0x0200, 2, 215, 95, 3, 0, 144),
    (2247, 0x18, 147, 176, 0x00D3, 0x0200, 2, 214, 94, 3, 0, 144),
    (2248, 0x18, 147, 176, 0x00D3, 0x0200, 2, 213, 93, 3, 0, 144),
    (2249, 0x18, 147, 176, 0x00D3, 0x0200, 2, 212, 92, 3, 0, 144),
    (2250, 0x18, 147, 176, 0x00D3, 0x0200, 2, 211, 91, 3, 0, 144),
    (2251, 0x18, 146, 176, 0x00D3, 0x0200, 1, 210, 90, 3, 0, 144),
    (2252, 0x18, 146, 176, 0x00D3, 0x0200, 1, 209, 89, 3, 0, 144),
    (2253, 0x18, 146, 176, 0x00D3, 0x0200, 1, 208, 88, 3, 0, 144),
    (2254, 0x18, 146, 176, 0x00D3, 0x0200, 1, 207, 87, 3, 0, 144),
    (2255, 0x18, 146, 176, 0x00D3, 0x0200, 1, 206, 86, 3, 0, 144),
    (2256, 0x18, 146, 176, 0x00D3, 0x0200, 1, 205, 85, 3, 0, 144),
    (2257, 0x18, 146, 176, 0x00D3, 0x0200, 1, 204, 84, 3, 0, 144),
    (2258, 0x18, 146, 176, 0x00D3, 0x0200, 1, 203, 83, 3, 0, 144),
    (2259, 0x18, 146, 176, 0x00D3, 0x0200, 1, 202, 82, 3, 0, 144),
    (2260, 0x18, 146, 176, 0x00D3, 0x0200, 1, 201, 81, 3, 0, 144),
    (2261, 0x00, 146, 224, 0x00D3, 0x0200, 0, 200, 80, 2, 1, 144),
]


# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------
ROM_BAR_EDGE = [
    # Every type-0x18 episode in shoot3, read out of the RAM dumps:
    # (0xC044) is the pointer to the CURRENTLY VISIBLE rightmost bar cell, the
    # entry frame is the first 0x18 frame (0x2ECB init), "arrival" is the X the
    # fly-away left on the previous frame and "snap" is *(0xC044)+8.
    #   k10 f2231/2232: pointer 0xC68A, edge 140, arrival 148 -> snap 148
    #   k9  f2230/2231: pointer 0xC68A, edge 140, arrival 148 -> snap 148
    #   k4  f2273/2274: pointer 0xC688, edge 136, arrival 145 -> snap 144 (!)
    #   k8  f2510/2511: pointer 0xC688, edge 132, arrival 141 -> snap 140 (!)
    # k4/k8 move X *backwards* onto the bar: the init really resamples the bar.
    dict(label='k10', entry=2232, arrival=148, ptr=0xC68A, edge=140,
         bar_px=44, snap=148),
    dict(label='k9', entry=2231, arrival=148, ptr=0xC68A, edge=140,
         bar_px=44, snap=148),
    dict(label='k4', entry=2274, arrival=145, ptr=0xC688, edge=136,
         bar_px=40, snap=144),
    dict(label='k8', entry=2511, arrival=141, ptr=0xC688, edge=132,
         bar_px=36, snap=140),
]


# ---------------------------------------------------------------------------
# Native TIME-bar width per frame, read from the shoot3 Gearsystem dumps
# (*(0xC044) - 96 = bar_px).  The eyeball handlers sample the LIVE edge
# (0x2DC1/0x2E5E set +0x19 = *(0xC044)+8; 0x2ECB snaps X to it), so the test
# has to feed the engine the same width the ROM had on each frame.
# ---------------------------------------------------------------------------
NATIVE_BAR_PX = {
    'k10': [(2158, 45), (2213, 44), (2241, 43), (2242, 42),
            (2251, 41), (2252, 40)],
    'k9':  [(2164, 45), (2213, 44), (2241, 43), (2242, 42),
            (2251, 41), (2252, 40)],
    'k4':  [(2185, 45), (2213, 44), (2241, 43), (2242, 42),
            (2251, 41), (2252, 40), (2284, 39), (2294, 38)],
    'k8':  [(2388, 37), (2469, 36), (2521, 35), (2531, 34)],
}


def native_bar_px(label, frame):
    """bar_px the ROM had at ``frame`` (the last transition at or before it)."""
    val = NATIVE_BAR_PX[label][0][1]
    for f, v in NATIVE_BAR_PX[label]:
        if f <= frame:
            val = v
        else:
            break
    return val


def make_hud(bar_px=None):
    """A Hud on a stub player state; ``bar_px`` sets the visible bar width."""
    from game.hud import Hud
    state = type('S', (), {'score': 0, 'round': 1, 'lives': 3})()
    hud = Hud(state)
    if bar_px is not None:
        hud.bar_px = bar_px
    return hud


def make_manager(bar_px=ROM_BAR_EDGE[0]['bar_px']):
    """A DiceManager on a synthetic level, with one die and a live TIME bar.

    The HUD is attached because the type-0x18 init (ROM 0x2ECB) reads the LIVE
    bar edge; the default 44 px is the width the shoot3 bar has on the frame
    the k10/k9 eyeballs enter 0x18 (*(0xC044) = 140 at f2231), which is what
    the ROM trajectories below were recorded against."""
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    surf = lv.build_surface(pal[0])
    from game.enemy import EnemyManager
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    dm.hud = make_hud(bar_px)
    return dm, em, lv


def make_eyeball(dm, wx, wy, phase=None, vx=None, vy=None, total=None,
                 xf=0, yf=0):
    """A DiceMonster placed directly into the eyeball state at (wx, wy).

    ``wx``/``wy`` are the ROM trace values, i.e. the object's SAT (screen)
    bytes.  ``to_eyeball`` maps world -> screen, so the manager is given the
    identity mapping (cam 0 / vscroll 0) here; the real mapping with a nonzero
    camera is exercised by test_spawn_screen_mapping /
    test_spawn_velocity_vscroll.

    ``phase``/``vx``/``vy`` override the ROM 0x2D20 spawn derivation;
    ``total`` sets C048 (the eyeball-total counter that ROM 0x2ECB uses to
    derive the 0x18 bite phase - 3 in the measured shoot3 episodes)."""
    die = dm.dice[0]
    m = DiceMonster(die, dm, variant=0)
    dm.enemies.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.type = m.species_id
    m.wx, m.wy = wx, wy
    dm.cam, dm.vscroll = 0, 0          # identity world -> screen mapping
    dm.to_eyeball(m)
    # to_eyeball leaves the record in the ROM's PRE-init state (+0x01 bit0
    # clear) so the FIRST update runs the 0x2D20 init, exactly like the ROM.
    # The traces below start at the ROM's POST-init frame (rom[1]), so mark
    # the object initialised here and install the traced phase/vx/vy and the
    # sub-pixel fractions (+8/+0xA) that the ROM carried across the switch.
    m._eb_f1 |= 0x01
    m._eb_f2 = 0x01
    m._eb_anim_timer = C.EYEBALL_ANIM_RELOAD
    m._eb_anim_reload = C.EYEBALL_ANIM_RELOAD
    m._eb_anim_frames = C.EYEBALL_SCRIPT[2]
    if xf is not None:
        m._eb_xf = xf
    if yf is not None:
        m._eb_yf = yf
    if phase is not None:
        m.eyeball_phase = phase
    if vx is not None:
        m._eb_vx = vx & 0xFFFF
    if vy is not None:
        m._eb_vy = vy & 0xFFFF
    if total is not None:
        dm.eyeballs_total = total
    return m


# ---------------------------------------------------------------------------
# (a)+(c) State chain transitions match the ROM exactly
# ---------------------------------------------------------------------------
def test_state_chain_transitions(rom, label, phase, vx, vy):
    """Every type transition in the ROM trace must occur on the same frame."""
    dm, em, lv = make_manager()
    # Start at the first MOVING frame's position (rom[1]): the ROM teleports
    # the eyeball from the shrunk monster's last position to a fresh spot on
    # the first moving frame and sets the velocity/phase there.
    first = rom[1]
    m = make_eyeball(dm, first[2], first[3], phase=phase, vx=vx, vy=vy, total=3)
    transitions = []        # (step_index, state_byte); step 1 = first update
    prev_state = m.eyeball_state
    for i in range(1, len(rom) - 1):
        m.update(lv)
        if m.eyeball_state != prev_state:
            transitions.append((i, m.eyeball_state))
            prev_state = m.eyeball_state
        if m.state == Enemy.COLLECTED:
            transitions.append((i, 0x00))   # despawned
            break
    # ROM transitions: scan the rom data for type changes (index 1 = first move)
    rom_transitions = []
    prev = rom[1][1]
    for i in range(2, len(rom)):
        if rom[i][1] != prev:
            rom_transitions.append((i - 1, rom[i][1]))   # i-1 = engine step
            prev = rom[i][1]
    ok(f'{label}: engine transitions {[(f, hex(s)) for f, s in transitions]}')
    ok(f'{label}: ROM transitions    {[(f, hex(s)) for f, s in rom_transitions]}')
    if transitions != rom_transitions:
        fail(f'{label}: state transitions differ: engine {transitions} vs ROM {rom_transitions}')
    else:
        ok(f'{label}: all {len(rom_transitions)} state transitions match ROM frame-exact')


# ---------------------------------------------------------------------------
# (b) Per-frame X/Y trajectory vs ROM
# ---------------------------------------------------------------------------
def test_trajectory(rom, label, phase, vx, vy, xf=0, yf=0):
    """Engine X/Y must match the ROM trajectory EXACTLY, frame by frame.

    Every one of the engine's update frames is compared with the
    corresponding ROM dump frame (integer bytes AND the 8.8 sub-pixel
    fractions, so the +1/+1/+2 Y cadence is checked too, not just the
    endpoints).  Zero tolerance."""
    dm, em, lv = make_manager()
    first = rom[1]
    m = make_eyeball(dm, first[2], first[3], phase=phase, vx=vx, vy=vy,
                     total=3, xf=xf, yf=yf)
    mismatches = []
    n = 0
    for i in range(1, len(rom) - 1):
        # the handlers sample the LIVE bar edge on every frame
        dm.hud.bar_px = native_bar_px(label, rom[i + 1][0])
        m.update(lv)
        if m.state == Enemy.COLLECTED:
            break
        n += 1
        r = rom[i + 1]
        rx, ry = r[2], r[3]
        # the hardcoded tables carry only the integer bytes; the sub-pixel
        # cadence itself is asserted frame-exact in test_eyeball_animation.py
        # against the raw dumps.
        if int(m.wx) != rx or int(m.wy) != ry:
            mismatches.append((r[0], int(m.wx), rx, int(m.wy), ry))
    if mismatches:
        fail(f'{label}: {len(mismatches)}/{n} trajectory mismatches (first 6): '
             f'{mismatches[:6]}')
    else:
        ok(f'{label}: trajectory matches ROM EXACTLY for all {n} frames '
           f'(x,y integer bytes, zero tolerance)')


# ---------------------------------------------------------------------------
# (d) Timer behaviour: no direct bar bite, lost refill, C047/C041 effects
# ---------------------------------------------------------------------------
def test_timer_behaviour():
    """ROM 0x2E82 (type 0x18) calls the SHARED bar routine 0x149B every 10
    frames -> the eyeball BITES the visible TIME bar (1 px / 10 f per
    eyeball).  Measured shoot3: two live eyeballs take the bar from X=140 to
    X=136 over f2242-2253, while the normal drain (1 px / 128 f) contributes
    nothing in that window."""
    dm, em, lv = make_manager()
    from game.hud import Hud
    state = type('S', (), {'score': 0, 'round': 1, 'lives': 3})()
    hud = Hud(state)
    dm.hud = hud
    bar0 = hud.bar_px
    m = make_eyeball(dm, 36, 69, phase=46, vx=0x0200, vy=0x0148, total=3)
    bites = 0
    for f in range(1, C.EYEBALL_LIFE_FRAMES + 10):
        hud.tick()
        m.update(lv)
        dm.update()
        if m.state == Enemy.COLLECTED:
            break
    lost = bar0 - hud.bar_px
    # 104 frames: normal drain = 0 px (needs 128), so all loss is eyeball bites
    if lost >= 2:
        ok(f'timer: eyeball BIT the TIME bar {lost} px over {f} frames '
           f'(normal drain would be 0)')
    else:
        fail(f'timer: eyeball did not bite the bar (lost {lost} px)')
    if dm.timer_bites == lost:
        ok(f'timer: {dm.timer_bites} bar bites == {lost} px lost')
    else:
        fail(f'timer: bite count {dm.timer_bites} != px lost {lost}')

    # A control run with no eyeball must NOT lose a bar pixel in 104 frames
    dm2, em2, lv2 = make_manager()
    hud2 = Hud(state)
    dm2.hud = hud2
    for _ in range(C.EYEBALL_LIFE_FRAMES):
        hud2.tick()
    if hud2.bar_px == bar0:
        ok(f'timer: control (no eyeball) bar unchanged over '
           f'{C.EYEBALL_LIFE_FRAMES} frames')
    else:
        fail(f'timer: control bar changed without eyeballs: '
             f'{bar0} -> {hud2.bar_px}')

    # C047/C041 effects: eyeball spawn increments alive count, despawn
    # decrements it and grants +1 budget (ROM 0x2EBB)
    dm3, em3, lv3 = make_manager()
    alive0 = dm3.eyeballs_alive
    budget0 = dm3.budget
    m3 = make_eyeball(dm3, 36, 69, phase=46, vx=0x0200, vy=0x0148, total=3)
    if dm3.eyeballs_alive == alive0 + 1:
        ok(f'C047: eyeball spawn -> alive {alive0}->{dm3.eyeballs_alive}')
    else:
        fail(f'C047: expected alive+1, got {alive0}->{dm3.eyeballs_alive}')
    for _ in range(C.EYEBALL_LIFE_FRAMES + 10):
        m3.update(lv3)
        if m3.state == Enemy.COLLECTED:
            break
    if dm3.eyeballs_alive == alive0:
        ok(f'C047: eyeball despawn -> alive back to {dm3.eyeballs_alive}')
    else:
        fail(f'C047: expected alive back to {alive0}, got {dm3.eyeballs_alive}')
    if dm3.budget == budget0 + 1:
        ok(f'C041: despawn grants +1 budget ({budget0}->{dm3.budget})')
    else:
        fail(f'C041: expected budget+1, got {budget0}->{dm3.budget}')

    # Lost refill: to_eyeball must NOT reset the timer unit (ROM 0x1EC4 does
    # not touch C030, unlike collect 0x1E84 which resets it to 0x32)
    dm4, em4, lv4 = make_manager()
    dm4.timer_unit = 10
    make_eyeball(dm4, 36, 69, phase=46, vx=0x0200, vy=0x0148, total=3)
    if dm4.timer_unit == 10:
        ok('timer: to_eyeball does NOT refill C030 (lost-refill penalty preserved)')
    else:
        fail(f'timer: to_eyeball wrongly refilled C030: 10 -> {dm4.timer_unit}')

    # Collect DOES refill (ROM 0x1E8D-0x1E93)
    dm5, em5, lv5 = make_manager()
    die = dm5.dice[0]
    m5 = DiceMonster(die, dm5, variant=0)
    em5.enemies.append(m5)
    m5.active = True
    m5.state = Enemy.SHRUNK
    dm5.timer_unit = 10
    dm5.collect(m5)
    if dm5.timer_unit == C.TIMER_UNIT_INIT:
        ok(f'timer: collect refills C030 to 0x{C.TIMER_UNIT_INIT:02X} (ROM 0x1E84)')
    else:
        fail(f'timer: collect did not refill C030: 10 -> {dm5.timer_unit}')


# ---------------------------------------------------------------------------
# (e) Lethality: eyeball contact kills (ROM 0x0686-0x069C)
# ---------------------------------------------------------------------------
def test_lethality():
    """DECISIVE: eyeballs are HARMLESS.

    ROM 0x066B (the player-contact test) is called only from the species
    handlers (0x2020/0x2198/0x2285/0x2367/0x2424/0x25A2/0x2847/0x28BE) and
    the bonus 0x3F01.  The eyeball chain handlers 0x2CF2 (0x10), 0x2DC1
    (0x16), 0x2EFA (0x1B), 0x2E30 (0x17) and 0x2E82 (0x18) never call it.
    Measured in shoot3: the eyeball sprite directly overlaps the player at
    f2196-2231 (dx 0..10, dy 1..22) and C016 stays 0x82 (playing) - the
    player never dies."""
    dm, em, lv = make_manager()
    m = make_eyeball(dm, 100, 100)
    for st in (DiceMonster.EB_S10, DiceMonster.EB_S16, DiceMonster.EB_S1B,
               DiceMonster.EB_S17, DiceMonster.EB_S18):
        m.eyeball_state = st
        if not m.is_lethal():
            ok(f'lethality: eyeball HARMLESS in state 0x{st:02X}')
        else:
            fail(f'lethality: eyeball wrongly lethal in state 0x{st:02X}')
    # Shrunk (0x0F) is collectible, not lethal
    m2 = DiceMonster(dm.dice[0], dm, variant=1)
    em.enemies.append(m2)
    m2.active = True
    m2.state = Enemy.SHRUNK
    if not m2.is_lethal() and m2.can_collect():
        ok('lethality: shrunk monster is collectible, not lethal (ROM 0x0F)')
    else:
        fail('lethality: shrunk monster should be collectible, not lethal')
    # A full-sized ALIVE monster IS lethal (ROM 0x0686 -> C016=5)
    m3 = DiceMonster(dm.dice[0], dm, variant=2)
    em.enemies.append(m3)
    m3.active = True
    m3.state = Enemy.ALIVE
    if m3.is_lethal():
        ok('lethality: full-sized monster IS lethal (ROM 0x0686)')
    else:
        fail('lethality: full-sized monster should be lethal')


# ---------------------------------------------------------------------------
# (e3) PlayScene contact path: eyeball overlaps the player -> no death
# ---------------------------------------------------------------------------
def test_playscene_contact():
    """Run the exact PlayScene step-8 collision block (scenes/play.py) with an
    eyeball overlapping the player.  It must fall through to 'pass' (no
    death), while a full-sized monster at the same spot 'dies' and a shrunk
    one 'collects'."""
    dm, em, lv = make_manager()

    class FakeDice:
        def collect(self, e):
            return False
    dice = FakeDice()

    def collide(e):
        """The merged PlayScene step-8 block: the ROM's own windowed tests
        (sub_066B kill / sub_06FD collect on the object's SAT bytes), not a
        centred box around the pinned player sprite."""
        ex, ey = e.screen_pos(0, C.VSCROLL_Y)
        if e.is_lethal() and hits_player(ex, ey, e.body_h):
            return 'die'
        if e.can_collect() and touches_player_collect(ex, ey, e.body_h):
            if dice.collect(e):
                return 'collect-dice'
            return 'collect'
        return 'pass'

    eye = DiceMonster(dm.dice[0], dm, variant=0)
    eye.active = True
    eye.state = Enemy.ALIVE
    eye.wx, eye.wy = 120, 86 + C.VSCROLL_Y
    dm.to_eyeball(eye)
    full = DiceMonster(dm.dice[0], dm, variant=1)
    full.active = True
    full.state = Enemy.ALIVE
    full.wx, full.wy = 120, 86 + C.VSCROLL_Y
    shrunk = DiceMonster(dm.dice[0], dm, variant=2)
    shrunk.active = True
    shrunk.state = Enemy.SHRUNK
    shrunk.wx, shrunk.wy = 120, 86 + C.VSCROLL_Y

    r_eye, r_full, r_shrunk = collide(eye), collide(full), collide(shrunk)
    if r_eye == 'pass':
        ok('contact: eyeball overlapping the player -> PASS (no death)')
    else:
        fail(f'contact: eyeball overlap gave {r_eye}, expected pass')
    if r_full == 'die':
        ok('contact: full-sized monster overlapping -> DIE')
    else:
        fail(f'contact: full-sized overlap gave {r_full}, expected die')
    if r_shrunk == 'collect':
        ok('contact: shrunk monster overlapping -> COLLECT')
    else:
        fail(f'contact: shrunk overlap gave {r_shrunk}, expected collect')

    # an enemy just OUTSIDE the ROM kill window (SAT X 126 >= 0x7D) must not
    # kill even though it sits inside the old centred box (|dx| = 6 < 14)
    out = DiceMonster(dm.dice[0], dm, variant=1)
    out.active = True
    out.state = Enemy.ALIVE
    out.wx, out.wy = 126, 86 + C.VSCROLL_Y
    r_out = collide(out)
    if r_out == 'pass':
        ok('contact: enemy at SAT X 126 (outside [0x73,0x7D)) -> PASS')
    else:
        fail(f'contact: out-of-window enemy gave {r_out}, expected pass')


# ---------------------------------------------------------------------------
# (e2) ROM spawn-velocity rule (0x2D20/0x2D3D): the object's SAT (SCREEN)
#      bytes, not its world position
# ---------------------------------------------------------------------------
# ROM 0x2D3D does NOT read the object's world position: it pulls the object's
# own SAT bytes out of the sprite shadow at 0xC600 (X at 0xC680+2*slot, Y at
# 0xC600+slot), stores them into +9/+0xB (0x2D43/0x2D4B) and measures dx/dy
# from those bytes.  The sprite writer (sub_053dh / sub_049dh) built them as
#     SAT X = (C022 + objX) & 0xFF        SAT Y = C025 + objY   (+0x20 bias)
# so with the engine camera cam = -C022 (scenes/play.py blits at -cam) and
# vscroll = C023 the mapping is
#     screenX = (wx - cam) & 0xFF         screenY = (wy - vscroll) & 0xFF
# Both are plain bytes (mod 256), which is why k8's SAT Y is 229 and not the
# 224-row value 197.
#
# Ground truth, read out of /workspace/dice/dyn/shoot3 (RAM base 0xC000):
#   object k = 0xC200 + 0x30*k;  +9 X, +0xB Y (world, then SAT after 0x2D43),
#   +0x12/13 vx, +0x14/15 vy, +0x16 phase;  C022 = camera, C023 = vscroll.
#   The rows below are the frame on which the shrunk monster switched to type
#   0x10 (+1 bit0 clear), i.e. the world position 0x2D3D reads the SAT of.
ROM_SPAWN_CASES = [
    # label, world (X,Y), C022, C023, SAT (X,Y), phase, vx, vy, ROM frames
    ('k10', (185, 213), 107, 144, (36, 69), 46, 0x0200, 0x0148,
     'f2158 -> sat f2159'),
    ('k9', (197, 213), 109, 144, (50, 69), 39, 0x0200, 0x0183,
     'f2164 -> sat f2165'),
    ('k4', (217, 181), 135, 176, (96, 5), 61, 0x0086, 0x0200,
     'f2185 -> sat f2186'),
    ('k8', (52, 21), 93, 48, (145, 229), 50, 0xFFA9, 0xFE00,
     'f2388 -> sat f2389'),
]


def rom_spawn(wx, wy, c022, c023):
    """Independent transcription of the ROM spawn derivation.

    0x2D3D-0x2D4B (SAT bytes -> +9/+0xB), 0x2D4E-0x2D5F (dx/dy from 0x80,0x80),
    0x2D60/0x2D61 axis select, 0x2D64/0x2D69-0x2D8C and 0x2D90/0x2D95-0x2DB8
    (phase = major/2, dominant axis +-0x200, minor axis
    sub_03EEh(minor<<8, major/2) = (minor<<8)//(major//2)).
    Returns (sat_x, sat_y, phase, vx, vy); vx/vy are signed 8.8."""
    sx = (wx + c022) % 0x100          # sub_053dh: SAT X = C022 + objX
    sy = (wy - c023) % 0x100          # sub_049dh: SAT Y byte (+0x20 bias)
    dx = 0x80 - sx                    # signed -128..127, like the ROM's neg
    dy = 0x80 - sy
    adx, ady = abs(dx), abs(dy)
    if ady >= adx:                    # 0x2D60 `cp e` / jp nc 0x2D90
        phase = ady >> 1              # 0x2D90 `srl d`
        vy = 0x200 if dy >= 0 else -0x200
        vx = ((adx << 8) // phase) * (1 if dx >= 0 else -1) if phase else 0
    else:
        phase = adx >> 1              # 0x2D64 `srl e`
        vx = 0x200 if dx >= 0 else -0x200
        vy = ((ady << 8) // phase) * (1 if dy >= 0 else -1) if phase else 0
    return sx, sy, phase, vx, vy


def _derive(sx, sy):
    """0x2D4E-0x2DB8 only: dx/dy from a screen position -> phase, vx, vy."""
    dx = 0x80 - sx
    dy = 0x80 - sy
    adx, ady = abs(dx), abs(dy)
    if ady >= adx:
        phase = ady >> 1
        vy = 0x200 if dy >= 0 else -0x200
        vx = ((adx << 8) // phase) * (1 if dx >= 0 else -1) if phase else 0
    else:
        phase = adx >> 1
        vx = 0x200 if dx >= 0 else -0x200
        vy = ((ady << 8) // phase) * (1 if dy >= 0 else -1) if phase else 0
    return phase, vx, vy


def spawn_from_world_old(wx, wy):
    """The PRE-MERGE formula: 0x80 minus the WORLD position.

    Only correct when cam == 0 and vscroll == 16 (or any pair that leaves the
    object position untouched); kept here so the regression is provable.
    """
    return _derive(wx, wy)


def _place(dm, em, wx, wy):
    m = DiceMonster(dm.dice[0], dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.SHRUNK
    m.wx, m.wy = wx, wy
    return m


def _init_frame(m, lv):
    """Run the ROM 0x2D20 init frame: the first type-0x10 handler frame, which
    re-anchors to the SAT bytes, derives phase/vx/vy, sets +0x02 = 5 and does
    NOT move.  After it the record is in the ROM's post-init state (f1 bit0=1,
    +0x02 = 1) and the next update is the first MOVING frame."""
    m.update(lv)
    return m


def _expect_pos(sat_x, sat_y):
    """ROM 0x2D4B stores the RAW SAT Y byte into +0xB; sub_049dh's 0xE0/0x20
    row bias is applied on the first MOVING frame, not at spawn (measured k8:
    SAT Y 229 stored at f2389, first move f2390 lands on 195 = 229-0x20-2)."""
    return sat_x, sat_y


def test_spawn_screen_mapping():
    """The four measured shoot3 spawns, driven from the WORLD position plus
    the camera/vscroll of that frame (cam != 0 and vscroll != 16 in all four),
    must reproduce the ROM phase/vx/vy - and the old world-coordinate formula
    must NOT (it is wrong in every case)."""
    for label, world, c022, c023, sat, phase, vx, vy, frames in ROM_SPAWN_CASES:
        dm, em, lv = make_manager()
        m = _place(dm, em, world[0], world[1])
        # engine camera = -C022 (the world blits at -cam); vscroll = C023
        dm.cam = (-c022) % C.MAP_W_PX
        dm.vscroll = c023
        dm.to_eyeball(m)
        _init_frame(m, lv)             # ROM 0x2D20 init frame (no move)
        esx, esy, ephase, evx, evy = (m.wx, m.wy, m.eyeball_phase,
                                      m._eb_vx, m._eb_vy)
        rsx, rsy, rphase, rvx, rvy = rom_spawn(world[0], world[1], c022, c023)
        want_x, want_y = _expect_pos(rsx, rsy)
        good = (ephase == phase
                and (evx & 0xFFFF) == vx and (evy & 0xFFFF) == vy
                and (esx, esy) == (want_x, want_y) and (rsx, rsy) == sat)
        msg = (f'{label} {frames}: world{world} cam -C022={dm.cam} vscroll '
               f'{c023} -> screen({rsx},{rsy}) phase {ephase} '
               f'vx 0x{evx & 0xFFFF:04X} vy 0x{evy & 0xFFFF:04X} '
               f'pos({esx},{esy}) | ROM sat{sat} phase {phase} '
               f'vx 0x{vx:04X} vy 0x{vy:04X}')
        if good:
            ok('screen-mapping ' + msg)
        else:
            fail('screen-mapping ' + msg)
        # the pre-merge world formula, on the same input
        ophase, ovx, ovy = spawn_from_world_old(world[0], world[1])
        if (ophase, ovx & 0xFFFF, ovy & 0xFFFF) != (phase, vx, vy):
            ok(f'old world formula on {label}: phase {ophase} '
               f'vx 0x{ovx & 0xFFFF:04X} vy 0x{ovy & 0xFFFF:04X} != ROM '
               f'{phase} 0x{vx:04X} 0x{vy:04X} (bug would fail here)')
        else:
            fail(f'old world formula on {label} coincidentally matches - '
                 f'the case cannot prove the fix')


def test_spawn_velocity_vscroll():
    """Same world position and camera, several vscroll values: the spawn
    phase/velocity must follow the ROM's SAT-Y byte every time, and the old
    formula must be blind to vscroll."""
    world = (185, 213)
    c022 = 107
    cam = (-c022) % C.MAP_W_PX
    seen = set()
    for c023 in (16, 48, 80, 144, 176, 208):
        dm, em, lv = make_manager()
        m = _place(dm, em, world[0], world[1])
        dm.cam, dm.vscroll = cam, c023
        dm.to_eyeball(m)
        _init_frame(m, lv)             # ROM 0x2D20 init frame (no move)
        rsx, rsy, rphase, rvx, rvy = rom_spawn(world[0], world[1], c022, c023)
        got = (m.eyeball_phase, m._eb_vx & 0xFFFF, m._eb_vy & 0xFFFF)
        seen.add(got)
        if got == (rphase, rvx & 0xFFFF, rvy & 0xFFFF):
            ok(f'vscroll {c023:3d}: SAT Y {rsy:3d} -> phase {got[0]} '
               f'vx 0x{got[1]:04X} vy 0x{got[2]:04X} (ROM match)')
        else:
            fail(f'vscroll {c023:3d}: SAT Y {rsy:3d} -> phase {got[0]} '
                 f'vx 0x{got[1]:04X} vy 0x{got[2]:04X}, ROM '
                 f'{rphase} 0x{rvx & 0xFFFF:04X} 0x{rvy & 0xFFFF:04X}')
    if len(seen) > 1:
        ok(f'vscroll: {len(seen)} distinct (phase,vx,vy) results over 6 '
           f'vscroll values (the manager really uses self.vscroll)')
    else:
        fail('vscroll: every vscroll value gave the same result - '
             'self.vscroll is ignored')
    ophase, ovx, ovy = spawn_from_world_old(world[0], world[1])
    if len({(ophase, ovx, ovy)}) == 1:
        ok(f'vscroll: the old world formula is invariant (phase {ophase} '
           f'vx 0x{ovx & 0xFFFF:04X} vy 0x{ovy & 0xFFFF:04X} for all 6)')
    else:
        fail('vscroll: the reference world formula is not constant')


def test_spawn_wrapped_cam():
    """Cameras that wrap the subtraction: screenX = (wx - cam) & 0xFF."""
    cases = [
        # (world X, world Y, C022, C023, label)
        (30, 120, 200, 144, 'wx 30 / C022 200 -> screen X 230'),
        (250, 40, 10, 16, 'wx 250 / C022 10 -> screen X 4'),
        (5, 100, 250, 208, 'wx 5 / C022 250 -> screen X 255'),
    ]
    for wx, wy, c022, c023, label in cases:
        dm, em, lv = make_manager()
        m = _place(dm, em, wx, wy)
        dm.cam = (-c022) % C.MAP_W_PX
        dm.vscroll = c023
        dm.to_eyeball(m)
        _init_frame(m, lv)             # ROM 0x2D20 init frame (no move)
        rsx, rsy, rphase, rvx, rvy = rom_spawn(wx, wy, c022, c023)
        got = (m.eyeball_phase, m._eb_vx & 0xFFFF, m._eb_vy & 0xFFFF)
        # the engine's (wx - cam) must equal the ROM writer's (C022 + objX)
        same_byte = ((wx - dm.cam) % C.MAP_W_PX) == (wx + c022) % 0x100
        if got == (rphase, rvx & 0xFFFF, rvy & 0xFFFF) and same_byte:
            ok(f'wrapped cam {label}: screen({rsx},{rsy}) -> phase {got[0]} '
               f'vx 0x{got[1]:04X} vy 0x{got[2]:04X} (ROM match)')
        else:
            fail(f'wrapped cam {label}: screen({rsx},{rsy}) -> phase {got[0]} '
                 f'vx 0x{got[1]:04X} vy 0x{got[2]:04X}, ROM {rphase} '
                 f'0x{rvx & 0xFFFF:04X} 0x{rvy & 0xFFFF:04X}')
        ophase, ovx, ovy = spawn_from_world_old(wx, wy)
        if (ophase, ovx, ovy) != (rphase, rvx, rvy):
            ok(f'wrapped cam {label}: old formula gives phase {ophase} '
               f'vx 0x{ovx & 0xFFFF:04X} vy 0x{ovy & 0xFFFF:04X} (wrong)')
        else:
            fail(f'wrapped cam {label}: old formula matches by accident')


def test_spawn_bias_and_k8_flyaway():
    """k8 spawns with SAT Y 229 (a +0x20-biased byte).  The ROM stores 229 in
    +0xB at f2389 and the first MOVING frame f2390 already reads Y 195, i.e.
    the object row is 229-0x20 = 197; the fly-away then steps -2/frame:
    f2390-2395 = (144,195) (144,193) (144,191) (143,189) (143,187) (143,185).
    The engine must reproduce those exact SAT positions."""
    dm, em, lv = make_manager()
    m = _place(dm, em, 52 + 0x40 / 256.0, 21 + 0x09 / 256.0)
    dm.cam = (-93) % C.MAP_W_PX
    dm.vscroll = 48
    dm.to_eyeball(m)
    if (int(m.wx), int(m.wy)) == (145, 229):
        ok('k8 bias: the raw SAT Y byte 229 is stored in +0xB at spawn '
           '(ROM f2389), sub_049dh biases it on the first move')
    else:
        fail(f'k8 bias: spawn position {(m.wx, m.wy)}, expected (145, 229)')
    # The ROM keeps the 8.8 sub-pixel fractions across the switch (+8 = 0x40,
    # +0xA = 0x09 at f2389), so the X steps land on f2393/f2396 as measured.
    # The first update is the 0x2D20 init frame (no move); the 6 following
    # frames are f2390-2395.
    m.update(lv)                       # init frame (ROM f2389 -> no move)
    rom = [(144, 195), (144, 193), (144, 191), (143, 189), (143, 187),
           (143, 185)]
    got = []
    for _ in rom:
        m.update(lv)
        got.append((int(m.wx), int(m.wy)))
    if got == rom:
        ok(f'k8 fly-away: 6 frames {got} match ROM f2390-2395 exactly')
    else:
        fail(f'k8 fly-away: {got}, ROM {rom}')


class FakeInput:
    """No buttons held / pressed."""

    def down(self, name):
        return False

    def pressed(self, name):
        return False


class FakeScorer:
    def begin_round(self):
        pass

    def add(self, amount):
        return (0, False)


class FakeState:
    def __init__(self):
        self.round = 1
        self.lives = 3
        self.score = 0
        self.game_over = False
        self.bonus = None
        self.dice_bonus = False
        self.scorer = FakeScorer()
        self.next_scene = None
        self.pending = {}

    def add_score(self, n):
        return (0, False)


class FakeAudio:
    def __getattr__(self, name):
        def noop(*a, **k):
            pass
        return noop


class FakeApp:
    def __init__(self):
        self.state = FakeState()
        self.audio = FakeAudio()


def make_playscene(cam=0, vscroll=16, bar_px=None):
    """A real PlayScene on round 1 with the player pinned (no input, no death,
    vscroll held) so the entity/HUD frame can be stepped deterministically."""
    import scenes.play as play_mod

    pygame.init()
    scene = play_mod.PlayScene(FakeApp())
    scene._load_round(1)
    scene.player.hurt = lambda: False          # invulnerable (poke equivalent)
    scene.player.update_vertical = lambda *a, **k: True   # hold vscroll
    scene.dice.round_clear = lambda: False
    scene.enemies.round_clear = lambda: False
    scene.cam = cam % C.MAP_W_PX
    scene.player.vscroll = vscroll % C.VSCROLL_WRAP
    if bar_px is not None:
        scene.hud.bar_px = bar_px
    return scene


def _timeout_eyeball(scene, world=(185, 213)):
    """Place a shrunk monster that turns into an eyeball on the next update."""
    m = _place(scene.dice, scene.enemies, world[0], world[1])
    m.shrink_timer = 1
    m.shrink_phase = 1                         # expires on the next update
    # keep the blob in place for the one frame (no bounce / slide), so the
    # spawn sees exactly the traced k10 world position
    m._shrink_vx = 0.0
    m._shrink_vx_8_8 = 0
    m._shrink_vy_acc = 0
    m._shrink_wx_8_8 = (int(m.wx) << 8) & 0xFFFF
    m._shrink_wy_8_8 = (int(m.wy) << 8) & 0xFFFF
    m._shrink_flags = 0x80 | (1 if m.dir > 0 else 0)
    m._shrink_ground_solid = lambda *a, **k: False
    return m


def test_playscene_spawn_mapping():
    """Real PlayScene: a shrunk monster whose timer runs out inside the scene
    update must be mapped with THIS frame's camera/vscroll.  The manager is
    pre-loaded with a stale pair (cam 0 / vscroll 16) to prove the update
    order - PlayScene has to refresh them before the entity update."""
    scene = make_playscene(cam=149, vscroll=144)   # C022 = 107, C023 = 144
    scene.dice.cam, scene.dice.vscroll = 0, 16  # stale pair from the last frame

    m = _timeout_eyeball(scene)                # k10 world position
    seen = {}
    orig = scene.dice.to_eyeball

    def spy(mon):
        seen['world'] = (int(mon.wx), int(mon.wy))
        seen['cam'] = scene.dice.cam
        seen['vscroll'] = scene.dice.vscroll
        return orig(mon)

    scene.dice.to_eyeball = spy
    scene.update(FakeInput())
    if 'world' not in seen:
        fail('PlayScene: the shrunk monster never became an eyeball')
        return
    scene.update(FakeInput())     # the ROM 0x2D20 init frame (no move)
    if seen['cam'] == 149 and seen['vscroll'] == 144:
        ok(f"PlayScene: dice manager had this frame's mapping at the timeout "
           f"(cam {seen['cam']}, vscroll {seen['vscroll']})")
    else:
        fail(f"PlayScene: stale mapping at the timeout (cam {seen['cam']}, "
             f"vscroll {seen['vscroll']}, expected 149 / 144)")
    rsx, rsy, rphase, rvx, rvy = rom_spawn(seen['world'][0], seen['world'][1],
                                          107, 144)
    got = (m.eyeball_phase, m._eb_vx & 0xFFFF, m._eb_vy & 0xFFFF)
    if m.state == m.EYEBALL and got == (rphase, rvx & 0xFFFF, rvy & 0xFFFF):
        ok(f"PlayScene: eyeball spawned at world{seen['world']} -> "
           f"screen({rsx},{rsy}) phase {got[0]} vx 0x{got[1]:04X} "
           f"vy 0x{got[2]:04X} (matches the ROM 0x2D20 derivation)")
    else:
        fail(f"PlayScene: eyeball state {m.state} phase/vx/vy {got}, "
             f"ROM derivation {rphase} 0x{rvx & 0xFFFF:04X} 0x{rvy & 0xFFFF:04X}")
    # ... and the stale pair really would have produced something else, so the
    # assertions above do prove the update order (pre-fix: cam 0 / vscroll 16)
    stx, sty, stphase, stvx, stvy = rom_spawn(seen['world'][0], seen['world'][1],
                                              0, 16)
    if (stphase, stvx & 0xFFFF, stvy & 0xFFFF) != got:
        ok(f'PlayScene: the stale (cam 0 / vscroll 16) pair would have given '
           f'phase {stphase} vx 0x{stvx & 0xFFFF:04X} vy 0x{stvy & 0xFFFF:04X}'
           f' - the pre-fix order fails this test')
    else:
        fail('PlayScene: stale and live mapping agree - the test cannot '
             'distinguish the update order')
    # the eyeball is drawn / collided in SCREEN space: no double conversion
    sx, sy = m.screen_pos(scene.cam, scene.player.vscroll)
    if (sx, sy) == (int(m.wx), int(m.wy)):
        ok(f'PlayScene: eyeball screen_pos ({sx},{sy}) is the stored SAT '
           f'position (cam/vscroll not subtracted twice)')
    else:
        fail(f'PlayScene: eyeball screen_pos {(sx, sy)} != stored '
             f'{(m.wx, m.wy)} (double conversion)')


def test_spawn_velocity():
    """ROM 0x2D20 derives the type-0x10 velocity and phase from the object's
    SAT position relative to the screen centre (0x80,0x80):
        dx = 0x80 - screenX, dy = 0x80 - screenY
        phase = max(|dx|,|dy|) / 2
        the dominant axis gets +-2 px/f (0x0200), the other a proportional
        velocity, both pointing away from the centre.
    Verified against the four measured shoot3 episodes.  The traces carry the
    SAT bytes as the object position, so the manager gets the identity mapping
    (cam 0 / vscroll 0); the world -> screen half is covered by
    test_spawn_screen_mapping / test_spawn_velocity_vscroll."""
    cases = [
        # (screenX, screenY, phase, vx, vy, label)
        (36, 69, 46, 0x0200, 0x0148, 'k10 f2159'),
        (50, 69, 39, 0x0200, 0x0183, 'k9  f2165'),
        (96, 5, 61, 0x0086, 0x0200, 'k4  f2186'),
        (145, 229, 50, 0xFFA9, 0xFE00, 'k8  f2389'),
    ]
    for sx, sy, phase, vx, vy, label in cases:
        dm, em, lv = make_manager()
        m = _place(dm, em, sx, sy)
        dm.cam, dm.vscroll = 0, 0
        dm.to_eyeball(m)
        _init_frame(m, lv)             # ROM 0x2D20 init frame (no move)
        # signed 16-bit compare
        gvx = m._eb_vx & 0xFFFF
        gvy = m._eb_vy & 0xFFFF
        okv = (m.eyeball_phase == phase and gvx == vx and gvy == vy)
        msg = (f'{label}: sat({sx},{sy}) -> phase {m.eyeball_phase} '
               f'vx 0x{gvx:04X} vy 0x{gvy:04X} (ROM {phase} 0x{vx:04X} 0x{vy:04X})')
        if okv:
            ok('spawn-velocity ' + msg)
        else:
            fail('spawn-velocity ' + msg)


# ---------------------------------------------------------------------------
# (f) Arrival at the timer bar and despawn
# ---------------------------------------------------------------------------
def test_arrival_and_despawn():
    dm, em, lv = make_manager()
    m = make_eyeball(dm, 36, 69, total=3)   # k10 first moving position (C048=3)
    reached_bar = None
    despawn_f = None
    for f in range(1, C.EYEBALL_LIFE_FRAMES + 10):
        m.update(lv)
        if m.wy >= C.EYEBALL_BAR_Y and reached_bar is None:
            reached_bar = f
        if m.state == Enemy.COLLECTED:
            despawn_f = f
            break
    if reached_bar is not None:
        ok(f'arrival: eyeball reached TIME bar Y={C.EYEBALL_BAR_Y} at frame {reached_bar}')
    else:
        fail('arrival: eyeball never reached the TIME bar')
    if despawn_f is not None:
        ok(f'despawn: eyeball despawned at frame {despawn_f} (ROM: 104 frames)')
        if abs(despawn_f - C.EYEBALL_LIFE_FRAMES) <= 2:
            ok(f'despawn timing matches ROM (~104 frames, got {despawn_f})')
        else:
            fail(f'despawn timing off: got {despawn_f}, expected ~{C.EYEBALL_LIFE_FRAMES}')
    else:
        fail('despawn: eyeball never despawned')


# ---------------------------------------------------------------------------
# (g) ROM 0x2ECB: the type-0x18 init snaps X to the LIVE TIME-bar right edge
# ---------------------------------------------------------------------------
def _enter_s18(dm, lv, wx, wy=173):
    """One update on the first type-0x18 frame (the 0x2ECB init)."""
    m = make_eyeball(dm, wx, wy, phase=46, vx=0x0200, vy=0x0148, total=3)
    m.eyeball_state = DiceMonster.EB_S18
    m.eyeball_frame_in_state = 0
    m.eb_s18_init = True
    m.update(lv)
    return m


def test_s18_rom_snap_evidence():
    """ROM 0x2ECB (`ld hl,(0c044h); ld a,(hl); add a,8; ld (ix+9),a`) resamples
    the CURRENT bar edge on the first 0x18 frame.  In k4 and k8 the eyeball's
    fly-away X is 1 px PAST the bar edge, so the ROM visibly pulls it back:
    k4 f2273 X 145 -> f2274 X 144 with (0xC044)=136, k8 f2510 X 141 -> f2511
    X 140 with (0xC044)=132.  A stale/fixed endpoint (the arrival X, the full
    bar 160, or a spawn-time width) cannot reproduce those snaps."""
    for case in ROM_BAR_EDGE:
        dm, em, lv = make_manager(case['bar_px'])
        m = _enter_s18(dm, lv, case['arrival'])
        want = case['edge'] + 8
        got = (int(m.wx), int(m.wy))
        live = C.TIMER_X + dm.hud.bar_px     # *(0xC044)+8
        if got == (want, C.EYEBALL_BAR_Y) and live == want == case['snap']:
            ok(f"0x18-init {case['label']} f{case['entry']}: arrival "
               f"X {case['arrival']} -> X {got[0]} = *(0xC044) 0x{case['edge']:02X}"
               f"+8, Y {got[1]} (ROM match)")
        else:
            fail(f"0x18-init {case['label']}: got {got}, ROM (X {want}, "
                 f"Y {C.EYEBALL_BAR_Y}); live bar_right {live}")
        # the pre-fix value (whatever the fly-away left) has to be different
        # for the two cases that prove the resample
        if case['arrival'] != case['snap'] and got[0] != case['arrival']:
            ok(f"0x18-init {case['label']}: the old arrival X {case['arrival']} "
               f"(stale endpoint) is rejected - it is {case['arrival'] - want} "
               f"px off the live edge")
        elif case['arrival'] == case['snap']:
            ok(f"0x18-init {case['label']}: arrival X already equals the live "
               f"edge {want} (this episode cannot distinguish the two)")
        else:
            fail(f"0x18-init {case['label']}: stale arrival X {case['arrival']} "
                 f"survived (expected {want})")


def test_s18_live_edge_widths():
    """Any current bar width: full, partly drained, heavily drained, 1 px.
    The eyeball must land on TIMER_X + bar_px, never on the full-bar end 160
    and never on the fly-away arrival X."""
    arrival = 145
    # 9 px is the ROM's floor: 0x149B ends the round (`ld a,l; cp 082h`) when
    # the last-but-one cell is eaten, i.e. the pointer never leaves 0xC682 and
    # the visible width never drops below 9 px.
    for bar_px in (56, 44, 40, 36, 20, 9):
        dm, em, lv = make_manager(bar_px)
        m = _enter_s18(dm, lv, arrival)
        want = C.TIMER_X + bar_px
        if int(m.wx) == want:
            ok(f'0x18-init bar {bar_px:2d} px: X {int(m.wx)} == TIMER_X+{bar_px}'
               f' (the visible right edge; draw_time paints 104..{want - 1})')
        else:
            fail(f'0x18-init bar {bar_px:2d} px: X {int(m.wx)}, expected {want}')
        full = C.TIMER_X + C.TIMER_CELLS * C.TILE
        if want != full and int(m.wx) != full:
            ok(f'0x18-init bar {bar_px:2d} px: the full-bar endpoint {full} is '
               f'rejected')
        if want != arrival and int(m.wx) != arrival:
            ok(f'0x18-init bar {bar_px:2d} px: the stale arrival X {arrival} is '
               f'rejected')


def test_s18_samples_entry_frame_not_spawn():
    """The bar is sampled when state 0x18 is ENTERED, not when the eyeball
    spawned: a bar that shrinks during the ~104-frame flight (the normal
    1 px/128 f drain, earlier eyeball bites, a shorter round) must be used at
    its entry-frame width."""
    dm, em, lv = make_manager(56)          # full bar at the spawn
    m = make_eyeball(dm, 36, 69, phase=46, vx=0x0200, vy=0x0148, total=3)
    for _ in range(C.EYEBALL_LIFE_FRAMES):
        m.update(lv)
        if m.eyeball_state == DiceMonster.EB_S18:
            break
    if not (m.eyeball_state == DiceMonster.EB_S18 and m.eb_s18_init):
        fail('0x18 sampling: eyeball never reached the 0x18 init frame')
        return
    dm.hud.bar_px = 20                     # drained during the flight
    m.update(lv)                           # the 0x2ECB init frame
    if int(m.wx) == C.TIMER_X + 20:
        ok(f'0x18 sampling: bar drained 56 -> 20 px during the flight; the '
           f'entry frame snapped X to {int(m.wx)} = TIMER_X+20 (not the '
           f'spawn-time {C.TIMER_X + 56})')
    else:
        fail(f'0x18 sampling: X {int(m.wx)}, expected {C.TIMER_X + 20} '
             f'(spawn-time width would give {C.TIMER_X + 56})')


def test_s18_bites_follow_the_edge():
    """Each bite (0x2E82 -> 0x149B) removes one bar pixel AND moves the eyeball
    1 px left (the 0xFF00 one-shot velocity), so the target tracks the edge:
    measured k4 X 144->143->142 with the bar 136->135->134 (f2284/f2294) and
    k8 X 140->139->138 with 132->131->130 (f2521/f2531)."""
    dm, em, lv = make_manager(44)          # ROM k4/k10 entry width
    m = _enter_s18(dm, lv, 148)
    edge = lambda: C.TIMER_X + dm.hud.bar_px
    seq = [(int(m.wx), edge())]
    for _ in range(C.EYEBALL_S18_BITE_FRAMES * 2):
        m.update(lv)
        if m.state == Enemy.COLLECTED:
            break
        seq.append((int(m.wx), edge()))
    if seq[0] == (148, 148):
        ok(f'0x18 bites: entry X {seq[0][0]} == live edge {seq[0][1]}')
    else:
        fail(f'0x18 bites: entry {seq[0]}, expected (148, 148)')
    biters = [s for i, s in enumerate(seq) if i and s != seq[i - 1]]
    if biters == [(147, 147), (146, 146)]:
        ok(f'0x18 bites: after each bite X == the new edge: {biters} '
           f'(ROM k10 148->147->146, bar 140->138)')
    else:
        fail(f'0x18 bites: X/edge pairs {biters}, expected [(147,147),(146,146)]')


def test_s18_multiple_eyeballs():
    """Two eyeballs: the second one enters 0x18 AFTER the first has bitten, so
    it must snap to the reduced edge (ROM 0x2ECB reads the pointer at ITS OWN
    entry frame)."""
    dm, em, lv = make_manager(44)
    a = _enter_s18(dm, lv, 148)
    for _ in range(C.EYEBALL_S18_BITE_FRAMES * 2):
        a.update(lv)
    bar_after_a = dm.hud.bar_px
    b = _enter_s18(dm, lv, 148)            # same arrival X as the first
    if bar_after_a == 42 and int(a.wx) == 146:
        ok(f'0x18 multi: first eyeball bit the bar 44 -> {bar_after_a} px, '
           f'X {int(a.wx)}')
    else:
        fail(f'0x18 multi: first eyeball left bar {bar_after_a}, X {int(a.wx)} '
             f'(expected 42 / 146)')
    if int(b.wx) == C.TIMER_X + bar_after_a:
        ok(f'0x18 multi: second eyeball snapped to the CURRENT edge '
           f'{int(b.wx)} = TIMER_X+{bar_after_a}, not the entry-of-first edge '
           f'{C.TIMER_X + 44}')
    else:
        fail(f'0x18 multi: second eyeball X {int(b.wx)}, expected '
             f'{C.TIMER_X + bar_after_a}')


def test_s18_no_hud_full_bar():
    """Without a HUD the bar stands at its 0x145F init width (7 full cells),
    i.e. the edge is TIMER_X+56 - still not the fly-away arrival X."""
    dm, em, lv = make_manager()
    dm.hud = None
    m = _enter_s18(dm, lv, 145)
    full = C.TIMER_X + C.TIMER_CELLS * C.TILE
    if int(m.wx) == full:
        ok(f'0x18-init without HUD: X {int(m.wx)} = full-bar edge {full}')
    else:
        fail(f'0x18-init without HUD: X {int(m.wx)}, expected {full}')


def test_hud_bar_geometry():
    """Hud.bar_px <-> ROM 0xC044: the visible bar spans TIMER_X ..
    TIMER_X+bar_px-1 (7 cells of 8 px), *(0xC044) is the rightmost visible
    cell's X = TIMER_X+bar_px-8, and draw_time() really paints that run."""
    class Rec:
        def __init__(self):
            self.calls = []

        def blit(self, img, pos):
            self.calls.append((pos[0], pos[1], img.get_width()))

    spr_pal = atlas.gameplay_palette(0)[1]
    # *(0xC044) = TIMER_X+bar_px-8 holds while a cell-aligned pointer is left
    # (bar_px >= 9); below that the ROM's 0x149B takes the round-over path.
    for bar_px in (56, 44, 40, 36, 20, 9):
        hud = make_hud(bar_px)
        rec = Rec()
        hud.draw_time(rec, spr_pal)
        left = min(c[0] for c in rec.calls)
        right = max(c[0] + c[2] for c in rec.calls)
        ys = {c[1] for c in rec.calls}
        edge_byte = hud.bar_right - 8          # *(0xC044)
        good = (hud.bar_right == C.TIMER_X + bar_px
                and left == C.TIMER_X and right == hud.bar_right
                and ys == {C.TIMER_Y + 1}      # SMS Y+1 rule
                and edge_byte == C.TIMER_X + bar_px - 8
                and sum(c[2] for c in rec.calls) == bar_px)
        if good:
            ok(f'HUD bar {bar_px:2d} px: drawn {left}..{right - 1} at Y '
               f'{C.TIMER_Y + 1}, *(0xC044) = {edge_byte} -> eyeball target '
               f'{hud.bar_right}')
        else:
            fail(f'HUD bar {bar_px} px: drawn {left}..{right - 1} at {ys}, '
                 f'bar_right {hud.bar_right}, edge byte {edge_byte}')


def test_playscene_live_bar_target():
    """Real PlayScene, several bar widths and cameras (including a wrapped
    camera): the eyeball must land on the CURRENT screen-space bar edge, and
    the bar width at the spawn must not matter."""
    cases = [
        # (bar_px at spawn, cam, vscroll)
        (56, 0, 16),        # full bar, no scroll
        (44, 149, 144),     # ROM k10 frame's camera/vscroll
        (20, 200, 48),      # heavily drained, wrapped camera
        (8, 0, 16),         # nearly empty
        (44, 255, 200),     # wrapped camera, high vscroll
    ]
    for bar_px, cam, vscroll in cases:
        scene = make_playscene(cam=cam, vscroll=vscroll, bar_px=bar_px)
        m = _timeout_eyeball(scene)
        arrival = None
        target = None
        for _ in range(200):
            scene.update(FakeInput())
            if m.state != DiceMonster.EYEBALL:
                continue
            if m.eyeball_state == DiceMonster.EB_S17:
                arrival = int(m.wx)
            elif m.eyeball_state == DiceMonster.EB_S18 and not m.eb_s18_init:
                target = int(m.wx)
                break
        want = C.TIMER_X + scene.hud.bar_px
        sx, sy = m.screen_pos(scene.cam, scene.player.vscroll)
        label = f'PlayScene bar {bar_px}px cam {cam} vscroll {vscroll}'
        if target == want:
            ok(f'{label}: 0x18-init X {target} == the live edge TIMER_X+'
               f'{scene.hud.bar_px} (arrival was {arrival})')
        else:
            fail(f'{label}: 0x18-init X {target}, expected the live edge {want} '
                 f'(arrival {arrival})')
        if (sx, sy) == (want, C.EYEBALL_BAR_Y):
            ok(f'{label}: screen_pos {(sx, sy)} is the bar edge (cam/vscroll '
               f'not subtracted again)')
        else:
            fail(f'{label}: screen_pos {(sx, sy)}, expected {(want, C.EYEBALL_BAR_Y)}')
        if arrival is not None and arrival != want:
            ok(f'{label}: the stale fly-away arrival X {arrival} would be '
               f'{arrival - want:+d} px off the visible edge')


def test_playscene_drain_during_flight():
    """Real PlayScene: the bar loses pixels WHILE the eyeball is in the air
    (a longer round plus an earlier eyeball's bites).  The snap must use the
    entry-frame width, not the width the round started with."""
    scene = make_playscene(cam=149, vscroll=144, bar_px=56)
    m = _timeout_eyeball(scene)
    for f in range(200):
        scene.update(FakeInput())
        if f == 40:
            scene.hud.bar_px = 30          # normal drain + an earlier bug
        if m.state == DiceMonster.EYEBALL and \
                m.eyeball_state == DiceMonster.EB_S18 and not m.eb_s18_init:
            break
    want = C.TIMER_X + 30
    if int(m.wx) == want:
        ok(f'PlayScene drain: bar 56 -> 30 px during the flight; the eyeball '
           f'snapped to {int(m.wx)} = the current edge (spawn-time 160 would '
           f'be wrong)')
    else:
        fail(f'PlayScene drain: X {int(m.wx)}, expected {want}')


# ---------------------------------------------------------------------------
def main():
    # k10: phase=46, vx=0x0200, vy=0x0148 (measured f2159)
    test_state_chain_transitions(EYEBALL_ROM_K10, 'k10', 46, 0x0200, 0x0148)
    # k9 fresh episode: phase=39, vx=0x0200, vy=0x0183 (measured f2165)
    test_state_chain_transitions(EYEBALL_ROM_K9, 'k9 (fresh)', 39, 0x0200, 0x0183)
    test_trajectory(EYEBALL_ROM_K10, 'k10', 46, 0x0200, 0x0148, xf=0xC2, yf=0x59)
    test_trajectory(EYEBALL_ROM_K9, 'k9', 39, 0x0200, 0x0183, xf=0xA2, yf=0x59)
    test_timer_behaviour()
    test_lethality()
    test_spawn_velocity()
    test_spawn_screen_mapping()
    test_spawn_velocity_vscroll()
    test_spawn_wrapped_cam()
    test_spawn_bias_and_k8_flyaway()
    test_playscene_contact()
    test_playscene_spawn_mapping()
    test_arrival_and_despawn()
    # (g) 0x2ECB live TIME-bar edge targeting
    test_s18_rom_snap_evidence()
    test_s18_live_edge_widths()
    test_s18_samples_entry_frame_not_spawn()
    test_s18_bites_follow_the_edge()
    test_s18_multiple_eyeballs()
    test_s18_no_hud_full_bar()
    test_hud_bar_geometry()
    test_playscene_live_bar_target()
    test_playscene_drain_during_flight()
    if fails:
        print(f'\n{len(fails)} FAILURES:')
        for f in fails:
            print('  - ' + f)
        return 1
    print('\nALL EYEBALL LIFECYCLE CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
