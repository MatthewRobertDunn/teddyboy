"""Focused headless test for the player death (hidden -> floating ghost).

Verified against the emulator oracle (Gearsystem via /workspace/front2, ROM
/workspace/uploads/Teddy Boy (USA, Europe).sms, trace /workspace/d_play):

* Death state machine 0xC026: 3 (play) -> 0 (hidden ~30 f) -> 1 (float).
  The hidden phase draws NOTHING (scenes/play.py skips the player blit while
  mode == 'dying' and state == STATE_HURT) - measured: no player sprite in
  the d_play PPMs during state 0.
* At the 0 -> 1 transition the ROM REWRITES VRAM sprite patterns 21-38 with
  the white ghost art (d_play f00868: VRAM 21-38 change; the new pixels use
  only sprite palette index 4 = white 0x3F).  During the float the SAT slots
  7-12 cycle (21..26) -> (27..32) -> (33..38) every 7 frames
  (d_play f869, f876, f883, ...).
* The engine composes the same three poses from atlas.death_pattern() (the
  death-time VRAM copies, atlas indices 77-94) with the gameplay sprite
  palette.  The composed poses are pixel-identical to visible emulator frames
  (0/130 px mismatch vs d_play/f00880.ppm pose B, f00980 pose A, f01640 pose
  C) and every opaque pixel is the SMS white (255,255,255).

This test checks: hidden vs visible phases through PlayScene.draw, all three
evidenced ghost poses and their order, actual rendered pixels (all white, in
palette), the atlas death copies against ROM VRAM ground truth embedded
below, native pixel equivalence to an emulator frame when /workspace/d_play
is readable, no alive/walk substitution, and the preserved death timing.
"""
import os
import sys

os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'

import pygame
pygame.init()
pygame.display.set_mode((1, 1))

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game.player import Player
from game import atlas
from game import constants as C
from scenes.play import PlayScene

# Ground truth: VRAM sprite patterns 21-38 as rewritten by the ROM at death
# time, decoded (bit-plane 4bpp, MSB = leftmost pixel) from the emulator dump
# /workspace/d_play/f00880.bin (float frame, 0xC026=1, sprite base 0x0000,
# 32 bytes per pattern).  Every pixel is 0 (transparent) or 4 (white).
ROM_DEATH_ROWS = {
    21: ['00000000', '00000000', '00000044', '00004400', '00040000', '00404400', '00440040', '04404404'],
    22: ['00000000', '00000000', '40444000', '04400400', '00040040', '04404040', '40044440', '04404400'],
    23: ['04040400', '04040400', '04044400', '00400004', '00400000', '00044000', '00004444', '00040400'],
    24: ['04040400', '04040400', '04440400', '00004000', '00004000', '00440000', '44400000', '04040000'],
    25: ['00404044', '00404000', '00404040', '00044004', '00004004', '00004444', '00040004', '00044444'],
    26: ['40404000', '00404000', '40404000', '00440000', '00400000', '44400000', '00040000', '44440000'],
    27: ['00000000', '00000044', '00004400', '00040000', '00404400', '00440040', '04404404', '04040400'],
    28: ['00000000', '40444000', '04400400', '00040040', '04404040', '40044440', '04404400', '04040400'],
    29: ['04040400', '04044400', '00400004', '00400000', '00044000', '00000444', '00444400', '44000400'],
    30: ['04040400', '04440400', '00004000', '00004000', '00440000', '44000000', '04444000', '04000440'],
    31: ['40044044', '04404000', '00004040', '00004004', '00004004', '00004444', '00040004', '00044444'],
    32: ['40440040', '00404400', '40400000', '00400000', '00400000', '44400000', '00040000', '44440000'],
    33: ['00000044', '00004400', '00040000', '00404400', '00440040', '00444404', '04040400', '04040400'],
    34: ['40444000', '04400400', '00040040', '04404040', '40044440', '04404400', '04040400', '04040400'],
    35: ['04044400', '04400004', '04400000', '40044000', '04004444', '00400400', '00040400', '00004044'],
    36: ['04440400', '00004400', '00004400', '00440440', '44400400', '04004000', '04040000', '40400000'],
    37: ['00004000', '00004040', '00004004', '00004004', '00004004', '00004444', '00040004', '00044444'],
    38: ['00400000', '40400000', '00400000', '00400000', '00400000', '44400000', '00040000', '44440000'],
}

DPLAY = '/workspace/d_play'


def spr_pal():
    return atlas.gameplay_palette()[1]


def compose_block(p, pal, death=True):
    """Render the player's 16x24 block exactly like Player.draw does."""
    name = p.sprite_name()
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    for row in range(3):
        for col in range(2):
            vn = name[row * 2 + col]
            tile = (atlas.death_pattern(vn, pal) if death
                    else atlas.sprite_pattern(vn, pal))
            img.blit(tile, (col * 8, row * 8))
    return img


def block_pixels(img):
    """16x24 list of (r,g,b,a)."""
    return [[img.get_at((x, y))[:] for x in range(16)] for y in range(24)]


def test_atlas_death_copies_match_rom():
    """atlas.death_pattern() pixels == the ROM's death-time VRAM patterns."""
    errs = []
    import json
    d = atlas._json('sprite_patterns.json')
    for vn, rows in ROM_DEATH_ROWS.items():
        idx = atlas._SPR_DEATH_INDEX[vn]
        got = d['tiles'][str(idx)]['pixels']
        if got != rows:
            errs.append(f'pattern {vn} (atlas {idx}) != ROM VRAM: {got} != {rows}')
        # rendered surface: transparent at 0, palette colour elsewhere
        pal = spr_pal()
        s = atlas.death_pattern(vn, pal)
        for y in range(8):
            for x in range(8):
                i = int(rows[y][x], 16)
                c = s.get_at((x, y))
                if i == 0 and c[3] != 0:
                    errs.append(f'pat {vn} ({x},{y}) should be transparent')
                if i != 0 and tuple(c[:3]) != tuple(pal[i]):
                    errs.append(f'pat {vn} ({x},{y}) colour {c[:3]} != pal[{i}]')
    return errs


def test_hidden_vs_visible_phases():
    """PlayScene.draw must not blit the player while hidden, must blit the
    white ghost while floating."""
    errs = []
    pal = spr_pal()
    bg_pal = atlas.gameplay_palette()[0]

    class Stub:
        def __init__(self, **kw):
            self.__dict__.update(kw)

        def draw(self, *a, **k):
            pass

        def draw_time(self, *a, **k):
            pass

    def make_scene(mode, pstate):
        ps = object.__new__(PlayScene)
        ps.pal = (bg_pal, pal)
        ps.level_surface = pygame.Surface((256, 224))
        ps.level_surface.fill(bg_pal[0])
        ps.particles = Stub(offset=(0, 0))
        ps.enemies = Stub()
        ps.bullets = Stub()
        ps.hud = Stub()
        ps.cam = 0
        ps.mode = mode
        ps.player = Player()
        ps.player.state = pstate
        ps.player.float_timer = 0
        ps.player.vscroll = C.VSCROLL_Y
        return ps

    surf = pygame.Surface((256, 192))

    # hidden phase: dying + STATE_HURT -> player rect untouched
    surf.fill((0, 0, 0))
    ps = make_scene('dying', Player.STATE_HURT)
    ps.draw(surf)
    for y in range(87, 87 + 24):
        for x in range(120, 136):
            if tuple(surf.get_at((x, y))) != (0, 0, 0, 255):
                errs.append(f'hidden phase drew at ({x},{y})')
                break

    # visible float: dying + STATE_FLOAT -> white ghost pixels appear
    surf.fill((0, 0, 0))
    ps = make_scene('dying', Player.STATE_FLOAT)
    ps.player.float_timer = 7          # pose B = patterns 27-32
    ps.draw(surf)
    opaque = 0
    white = spr_pal()[4]
    for y in range(87, 87 + 24):
        for x in range(120, 136):
            c = surf.get_at((x, y))
            if tuple(c[:3]) != (0, 0, 0):
                opaque += 1
                if tuple(c[:3]) != tuple(white[:3]):
                    errs.append(f'float pixel ({x},{y}) {c[:3]} not white {white[:3]}')
    if opaque == 0:
        errs.append('visible float drew no pixels')

    # normal play still draws the (non-death) player
    surf.fill((0, 0, 0))
    ps = make_scene('play', Player.STATE_GROUNDED)
    ps.draw(surf)
    n = sum(1 for y in range(87, 111) for x in range(120, 136)
            if tuple(surf.get_at((x, y))[:3]) != (0, 0, 0))
    if n == 0:
        errs.append('play mode drew no player pixels')
    return errs


def test_all_evidenced_poses_and_order():
    """sprite_name() cycles the three evidenced death poses in SAT order,
    each held DEATH_POSE_FRAMES frames."""
    errs = []
    p = Player()
    p.state = Player.STATE_FLOAT
    expected = [C.PLAYER_PATTERNS_FLOAT_A, C.PLAYER_PATTERNS_FLOAT_B,
                C.PLAYER_PATTERNS_FLOAT_C]
    for t in range(0, 3 * C.DEATH_POSE_FRAMES + 3):
        p.float_timer = t
        want = expected[(t // C.DEATH_POSE_FRAMES) % 3]
        got = p.sprite_name()
        if got != want:
            errs.append(f'float_timer={t}: pose {got} != {want}')
    # the two user-confirmed ghost poses, in evidenced order (B then C)
    p.float_timer = C.DEATH_POSE_FRAMES
    if p.sprite_name() != (27, 28, 29, 30, 31, 32):
        errs.append('pose at t=7 should be (27..32)')
    p.float_timer = 2 * C.DEATH_POSE_FRAMES
    if p.sprite_name() != (33, 34, 35, 36, 37, 38):
        errs.append('pose at t=14 should be (33..38)')
    # every pose renders, all opaque pixels are palette white, poses differ
    pal = spr_pal()
    white = tuple(spr_pal()[4][:3])
    seen = {}
    for i, pose in enumerate(expected):
        p.float_timer = i * C.DEATH_POSE_FRAMES
        img = compose_block(p, pal)
        px = block_pixels(img)
        opaque = sum(1 for row in px for c in row if c[3] > 0)
        if opaque == 0:
            errs.append(f'pose {pose} renders fully transparent')
        for row in px:
            for c in row:
                if c[3] > 0 and tuple(c[:3]) != white:
                    errs.append(f'pose {pose} non-white pixel {c[:3]}')
                if c[3] > 0 and tuple(c[:3]) not in {tuple(q[:3]) for q in pal}:
                    errs.append(f'pose {pose} off-palette pixel {c[:3]}')
        seen[pose] = tuple(tuple(c) for row in px for c in row)
    if len(set(seen.values())) != 3:
        errs.append('the three death poses do not animate (identical bitmaps)')
    return errs


def test_no_alive_walk_substitution():
    """Death poses must not be any walk/idle pose, and must render
    differently from the walk art."""
    errs = []
    pal = spr_pal()
    walk_idle = {Player.RIGHT_WALK_A, Player.RIGHT_WALK_B,
                 Player.LEFT_WALK_A, Player.LEFT_WALK_B,
                 C.PLAYER_PATTERNS_IDLE_A, C.PLAYER_PATTERNS_IDLE_B}
    for pose in Player.DEATH_POSES:
        if pose in walk_idle:
            errs.append(f'death pose {pose} is a walk/idle tuple')
    # rendered death block vs rendered walk block must differ
    p = Player()
    p.state = Player.STATE_FLOAT
    p.float_timer = C.DEATH_POSE_FRAMES
    death_px = tuple(c for row in block_pixels(compose_block(p, pal)) for c in row)
    p2 = Player()
    p2.state = Player.STATE_GROUNDED
    p2.walk_anim_frame = 1
    p2.facing_left = True
    p2.anim_index = 0
    walk_px = tuple(c for row in block_pixels(compose_block(p2, pal, death=False))
                    for c in row)
    if death_px == walk_px:
        errs.append('death render is identical to walk render')
    return errs


def test_death_timing_preserved():
    """hidden ~DEATH_HIDDEN_FRAMES then float 5px/8f for DEATH_FLOAT_FRAMES."""
    errs = []
    p = Player()
    p.state = Player.STATE_HURT
    p.float_timer = 0
    p.y = 86
    for _ in range(C.DEATH_HIDDEN_FRAMES - 1):
        if p.update_death():
            errs.append('death finished during hidden phase')
    if p.state != Player.STATE_HURT:
        errs.append('hidden phase ended early')
    p.update_death()
    if p.state != Player.STATE_FLOAT:
        errs.append('did not enter float after hidden frames')
    y0 = p.y
    for _ in range(C.DEATH_FLOAT_DEN):
        p.update_death()
    if y0 - p.y != C.DEATH_FLOAT_NUM:
        errs.append(f'float moved {y0 - p.y} px per {C.DEATH_FLOAT_DEN} f, '
                    f'expected {C.DEATH_FLOAT_NUM}')
    done = False
    for _ in range(C.DEATH_FLOAT_FRAMES):
        if p.update_death():
            done = True
            break
    if not done:
        errs.append('float did not finish within DEATH_FLOAT_FRAMES')
    return errs


def test_native_pixel_equivalence_to_emulator_frame():
    """Compose pose B from the emulator dump's own VRAM+CRAM and compare to
    the emulator's rendered PPM at the player position: must be 0 mismatch."""
    binp = os.path.join(DPLAY, 'f00880.bin')
    ppmp = os.path.join(DPLAY, 'f00880.ppm')
    if not (os.path.exists(binp) and os.path.exists(ppmp)):
        print('  (skip: %s not readable)' % DPLAY)
        return []
    errs = []
    with open(binp, 'rb') as f:
        d = f.read()
    vram, cram, regs = d[:16384], d[16384:16416], d[16416:16432]
    reg5 = regs[5]
    sat = (reg5 << 7) & 0x3F00
    sat2 = sat + 0x80
    pats = tuple(vram[sat2 + s * 2 + 1] for s in range(7, 13))
    satY, satX = vram[sat + 7], vram[sat2 + 7 * 2]
    if pats != (27, 28, 29, 30, 31, 32):
        errs.append(f'unexpected SAT pose in f00880: {pats}')

    def cram_rgb(c):
        return [((v & 3) * 85, ((v >> 2) & 3) * 85, ((v >> 4) & 3) * 85)
                for v in c]

    spr = cram_rgb(cram[16:32])
    # decode the ROM's own death patterns and render the pose
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    for row in range(3):
        for col in range(2):
            vn = pats[row * 2 + col]
            addr = vn * 32
            tile = pygame.Surface((8, 8), pygame.SRCALPHA)
            for r in range(8):
                b = vram[addr + r * 4: addr + r * 4 + 4]
                for x in range(8):
                    i = (((b[0] >> (7 - x)) & 1) |
                         (((b[1] >> (7 - x)) & 1) << 1) |
                         (((b[2] >> (7 - x)) & 1) << 2) |
                         (((b[3] >> (7 - x)) & 1) << 3))
                    if i:
                        tile.set_at((x, r), spr[i])
            img.blit(tile, (col * 8, row * 8))
    # engine's render of the same pose via atlas.death_pattern
    p = Player()
    p.state = Player.STATE_FLOAT
    p.float_timer = C.DEATH_POSE_FRAMES
    eng = compose_block(p, spr)
    for y in range(24):
        for x in range(16):
            if tuple(img.get_at((x, y))) != tuple(eng.get_at((x, y))):
                errs.append(f'engine != ROM-VRAM render at ({x},{y})')
    # compare ROM render to the actual emulator framebuffer (PPM) at SAT Y+1
    with open(ppmp, 'rb') as f:
        f.readline()
        w, h = map(int, f.readline().split())
        f.readline()
        ppm = f.read()
    mismatch = 0
    total = 0
    for y in range(24):
        for x in range(16):
            c = img.get_at((x, y))
            if c[3] == 0:
                continue                      # transparent: background shows
            idx = ((satY + 1 + y) * w + (satX + x)) * 3
            px = (ppm[idx], ppm[idx + 1], ppm[idx + 2])
            total += 1
            if (abs(c[0] - px[0]) > 12 or abs(c[1] - px[1]) > 12 or
                    abs(c[2] - px[2]) > 12):
                mismatch += 1
    if mismatch:
        errs.append(f'{mismatch}/{total} px differ from emulator frame f00880')
    print(f'  emulator-frame check: {mismatch}/{total} mismatch '
          f'(SAT Y={satY}, X={satX})')
    return errs


def main():
    tests = [
        ('atlas death copies == ROM VRAM', test_atlas_death_copies_match_rom),
        ('hidden vs visible phases (PlayScene.draw)', test_hidden_vs_visible_phases),
        ('all evidenced poses, order, white render', test_all_evidenced_poses_and_order),
        ('no alive/walk substitution', test_no_alive_walk_substitution),
        ('death timing preserved', test_death_timing_preserved),
        ('native pixel equivalence to emulator frame',
         test_native_pixel_equivalence_to_emulator_frame),
    ]
    failed = 0
    for name, fn in tests:
        errs = fn()
        if errs:
            failed += 1
            print(f'FAILED: {name}')
            for e in errs[:10]:
                print(f'  - {e}')
        else:
            print(f'PASS: {name}')
    if failed:
        print(f'{failed}/{len(tests)} death-sprite test groups FAILED')
        return False
    print('ALL DEATH SPRITE TESTS PASSED')
    return True


if __name__ == '__main__':
    sys.exit(0 if main() else 1)
