#!/usr/bin/env python3
"""Player JUMP SPRITE (the ROM's airborne pose) - native-backed tests.

Bug 6: the ROM draws a distinct player sprite while the player is airborne
(jump state 9 / fall state 10) and the Python engine never showed it: it
kept drawing the standing/walking frames, so a jump looked like a slide.

ROM ground truth (static disassembly + emulator captures of
"Teddy Boy (USA, Europe).sms" with the headless runner /workspace/front2;
each dump = VRAM(16K) + CRAM(32) + VDP regs(16) + RAM(8K)):

* The player's 2x3 sprite block (SAT slots 7-12) is drawn from the ROM's
  per-object animation script at 0x1909.  The script header is [2, 3, 2]
  (2 columns x 3 rows, facing stride 2) followed by four blocks of six
  pattern numbers:

      block 0 = 21 23 25 27 29 31   standing, facing LEFT
      block 1 = 33 35 37 39 41 43   running,  facing LEFT
      block 2 = 24 22 28 26 32 30   standing, facing RIGHT
      block 3 = 36 34 40 38 44 42   running,  facing RIGHT

  The block written to the SAT is ix+4 + 2*ix+7 (l05ebh 0x05EB): ix+4 is
  the pose byte (0 = standing, 1 = running) and ix+7 the facing byte
  (0 = left, 1 = right).  SMS sprites cannot be flipped, so the ROM keeps
  separate art per facing - the engine must not mirror at runtime.
* ix+4 / ix+5 / ix+2 are the animation state of object 0xC200 and
  sub_057fh (0x057F) dispatches on ix+2 & 3:
    0 = hold     (state 0 standing: the pose is frozen)
    1 = walk     (ix+5 counts down every frame; at 0 ix+4 toggles and ix+5
                  reloads from ix+6 = 3 -> the walk pose alternates every
                  3 frames, measured walk_b f448-f459)
    3 = airborne (l1b14h 0x1B22/0x1B26 writes ix+2 = 3 and ix+4 = 1 EVERY
                  airborne frame, so the RUNNING block is frozen for the
                  whole jump and fall - this is the ROM's "jumping sprite")
* The state-9 init (0x1A13/0x1A17) writes ix+4 = 1, but the script reload
  that follows in sub_057fh (0x0597) resets ix+4 = 0, so the TRIGGER frame
  still shows the standing block; the running block starts on the next
  airborne frame.
* The ROM copies the shadow OAM to VRAM in the same VBlank as the game
  update, but the emulator's SAT dump lags the RAM object record by one
  frame: the SAT at frame N shows the pose written by the update of frame
  N-1 (c1_b500: RAM ix+4 = 1 from f501 on, SAT = running block from f502
  on).  The engine draws in the same frame it updates, so its pose is one
  frame ahead of the ROM's *dump* while being identical to the ROM's
  object record - the tests compare against both.

Emulator runs used here (read-only):
  /workspace/jumpdyn/runs/c1_b500  standing jump, facing LEFT, full 48-frame
                                   arc (jump at f500, landing at f548)
  /workspace/jumpdyn/runs/walk_b   jump while walking RIGHT (jump at f460,
                                   landing at f480)
  /workspace/d_idle                jump with framebuffer PPMs (f850-f906)

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_jump_sprite.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

from game import atlas  # noqa: E402
from game.level import Level  # noqa: E402
from game.player import Player  # noqa: E402
import game.constants as C  # noqa: E402

C1 = '/workspace/jumpdyn/runs/c1_b500'      # standing jump, facing left
WALKB = '/workspace/jumpdyn/runs/walk_b'    # jump while walking right
DIDLE = '/workspace/d_idle'                 # jump with PPM framebuffers

# The ROM animation script at 0x1909 (header + the four 6-tile blocks).
ROM_SCRIPT_1909 = [
    2, 3, 2,
    21, 23, 25, 27, 29, 31,
    33, 35, 37, 39, 41, 43,
    24, 22, 28, 26, 32, 30,
    36, 34, 40, 38, 44, 42,
]
BLOCK_STAND_LEFT = (21, 23, 25, 27, 29, 31)
BLOCK_RUN_LEFT = (33, 35, 37, 39, 41, 43)
BLOCK_STAND_RIGHT = (24, 22, 28, 26, 32, 30)
BLOCK_RUN_RIGHT = (36, 34, 40, 38, 44, 42)

# Emulator ground truth: (frame, object state, pose byte ix+4, SAT patterns).
# Read straight out of the dumps; only the frames where something changes
# are listed (the run is otherwise constant).
C1_TRACE = [
    (494, 0, 0, BLOCK_STAND_LEFT),
    (500, 9, 0, BLOCK_STAND_LEFT),      # jump trigger
    (501, 9, 1, BLOCK_STAND_LEFT),      # running pose selected ...
    (502, 9, 1, BLOCK_RUN_LEFT),        # ... and drawn from here on
    (548, 8, 1, BLOCK_RUN_LEFT),        # landing frame
    (549, 8, 0, BLOCK_RUN_LEFT),        # state-8 init (script reload)
    (550, 8, 1, BLOCK_STAND_LEFT),
    (551, 8, 1, BLOCK_RUN_LEFT),
    (553, 8, 0, BLOCK_RUN_LEFT),
    (554, 0, 0, BLOCK_STAND_LEFT),
]
WALKB_TRACE = [
    (455, 8, 1, BLOCK_RUN_RIGHT),
    (457, 8, 0, BLOCK_STAND_RIGHT),
    (460, 9, 0, BLOCK_RUN_RIGHT),       # jump trigger (walking right)
    (461, 9, 1, BLOCK_STAND_RIGHT),
    (462, 9, 1, BLOCK_RUN_RIGHT),       # right-facing running block
    (480, 8, 1, BLOCK_RUN_RIGHT),       # landing frame
    (481, 8, 0, BLOCK_RUN_RIGHT),
    (482, 8, 1, BLOCK_STAND_RIGHT),
    (483, 8, 1, BLOCK_RUN_RIGHT),
    (485, 8, 0, BLOCK_RUN_RIGHT),
]


# --------------------------------------------------------------- emulator I/O
def load_dump(path):
    """(vram, cram, regs, ram) of a front2 dump."""
    with open(path, 'rb') as f:
        d = f.read()
    return d[:16384], d[16384:16416], d[16416:16432], d[16432:16432 + 8192]


def sat_player(vram):
    """The player block (SAT slots 7-12): (Y list, X list, pattern tuple).

    SAT layout measured from the dumps: Y at 0x3F00+slot, attribute at
    0x3F40+slot, X at 0x3F80+2*slot and the pattern number at
    0x3F80+2*slot+1.
    """
    Y = [vram[0x3F00 + s] for s in range(7, 13)]
    X = [vram[0x3F80 + 2 * s] for s in range(7, 13)]
    P = tuple(vram[0x3F80 + 2 * s + 1] for s in range(7, 13))
    return Y, X, P


def obj_pose(ram):
    """The ROM player object 0xC200: (state, pose byte ix+4, facing ix+7)."""
    return ram[0x200], ram[0x204], ram[0x207]


def decode_tile(vram, patbase, tile):
    """8x8 list of rows of palette indices (0 = transparent) for a tile."""
    addr = (patbase + (tile & 0x1FF) * 32) & 0x3FFF
    rows = []
    for y in range(8):
        b = [vram[addr + y * 4 + i] for i in range(4)]
        px = []
        for x in range(8):
            sh = 7 - x
            nib = ((b[0] >> sh) & 1) | (((b[1] >> sh) & 1) << 1) | \
                  (((b[2] >> sh) & 1) << 2) | (((b[3] >> sh) & 1) << 3)
            px.append(nib)
        rows.append(px)
    return rows


def rom_block_image(vram, regs, pats, spr_pal):
    """Compose the 16x24 block from the ROM's own VRAM (sprite patterns)."""
    # SMS VDP R6 bit 2 selects the sprite pattern generator base
    # (0 -> VRAM 0x0000, 1 -> VRAM 0x2000); this ROM writes R6 = 0xFB.
    patbase = ((regs[6] >> 2) & 1) * 0x2000
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    for i, tile in enumerate(pats):
        t = pygame.Surface((8, 8), pygame.SRCALPHA)
        for y, row in enumerate(decode_tile(vram, patbase, tile)):
            for x, ci in enumerate(row):
                if ci:
                    t.set_at((x, y), spr_pal[ci])
        img.blit(t, ((i % 2) * 8, (i // 2) * 8))
    return img


def engine_block(p, spr_pal):
    """The engine's own render of the player's current pose."""
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    name = p.sprite_name()
    for i in range(6):
        img.blit(atlas.sprite_pattern(name[i], spr_pal),
                 ((i % 2) * 8, (i // 2) * 8))
    return img


def cram_rgb(cram):
    return [((v & 3) * 85, ((v >> 2) & 3) * 85, ((v >> 4) & 3) * 85)
            for v in cram]


def read_ppm(path):
    with open(path, 'rb') as f:
        assert f.readline().strip() == b'P6'
        line = f.readline()
        while line.startswith(b'#'):
            line = f.readline()
        w, h = map(int, line.split())
        f.readline()
        return w, h, f.read()


# --------------------------------------------------------------- the harness
class FakeInput:
    def __init__(self, held=()):
        self._h = set(held)

    def down(self, name):
        return name in self._h

    def pressed(self, name):
        return False


def simulate_jump(frames, held=(), facing_left=True):
    """Run the player through a jump and return the per-frame pose list.

    Mirrors the ROM frame order of tools/test_jump.py: the trigger frame
    (jump() + the first update_vertical) is step 0, i.e. ROM frame 500 of
    run c1_b500.
    """
    lv = Level(1)
    p = Player()
    p.facing_left = facing_left
    inp = FakeInput(held)
    p.jump(inp)
    p.update_vertical(lv, inp, 0)
    p.update_anim()
    out = [(p.state, p.pose, p.sprite_name())]
    for _ in range(frames - 1):
        p.update_vertical(lv, inp, 0)
        p.update_anim()
        out.append((p.state, p.pose, p.sprite_name()))
    return out


# ------------------------------------------------------------------- tests
def test_rom_script_blocks():
    """The engine's pose tuples are the ROM's script blocks (no new art)."""
    errs = []
    blocks = [tuple(ROM_SCRIPT_1909[3 + 6 * i:9 + 6 * i]) for i in range(4)]
    if blocks[0] != BLOCK_STAND_LEFT or blocks[1] != BLOCK_RUN_LEFT:
        errs.append('ROM script block 0/1 changed: %s' % (blocks,))
    if blocks[2] != BLOCK_STAND_RIGHT or blocks[3] != BLOCK_RUN_RIGHT:
        errs.append('ROM script block 2/3 changed: %s' % (blocks,))
    if Player.LEFT_WALK_B != BLOCK_STAND_LEFT:
        errs.append('LEFT_WALK_B %s != ROM standing-left %s'
                    % (Player.LEFT_WALK_B, BLOCK_STAND_LEFT))
    if Player.LEFT_WALK_A != BLOCK_RUN_LEFT:
        errs.append('LEFT_WALK_A %s != ROM running-left %s'
                    % (Player.LEFT_WALK_A, BLOCK_RUN_LEFT))
    if Player.RIGHT_WALK_B != BLOCK_STAND_RIGHT:
        errs.append('RIGHT_WALK_B %s != ROM standing-right %s'
                    % (Player.RIGHT_WALK_B, BLOCK_STAND_RIGHT))
    if Player.RIGHT_WALK_A != BLOCK_RUN_RIGHT:
        errs.append('RIGHT_WALK_A %s != ROM running-right %s'
                    % (Player.RIGHT_WALK_A, BLOCK_RUN_RIGHT))
    # the running block must differ from the standing block (that is the
    # whole point of the jump sprite)
    if BLOCK_RUN_LEFT == BLOCK_STAND_LEFT:
        errs.append('the ROM running and standing blocks are identical')
    return errs


def test_jump_frame_selection():
    """State 9 draws the RUNNING block; the trigger frame keeps standing."""
    errs = []
    seq = simulate_jump(50)
    if seq[0][2] != BLOCK_STAND_LEFT:
        errs.append('trigger frame draws %s, expected the standing block %s'
                    % (seq[0][2], BLOCK_STAND_LEFT))
    air = [s for s in seq if s[0] == Player.STATE_JUMP]
    if not air:
        errs.append('the simulated jump never entered state 9')
    for st, pose, name in air[1:]:
        if name != BLOCK_RUN_LEFT:
            errs.append('airborne frame draws %s, expected %s'
                        % (name, BLOCK_RUN_LEFT))
            break
    if len(air) != 48:
        errs.append('airborne frame count %d (expected 48)' % len(air))
    # the running block must be held (never alternate) through the arc
    names = set(n for _, _, n in air[1:])
    if names != {BLOCK_RUN_LEFT}:
        errs.append('the jump pose is not frozen: %s' % names)
    return errs


def test_fall_frame_selection():
    """State 10 (falling off a ledge) uses the same running block."""
    errs = []
    lv = Level(1)
    p = Player()
    p.facing_left = True
    p.state = Player.STATE_FALL
    p.fsub = 0
    inp = FakeInput()
    p.update_vertical(lv, inp, 0)          # fall init frame
    p.update_anim()
    if p.sprite_name() != BLOCK_STAND_LEFT:
        errs.append('fall init frame draws %s, expected the standing block'
                    % (p.sprite_name(),))
    for _ in range(3):
        p.update_vertical(lv, inp, 0)
        p.update_anim()
    if p.state != Player.STATE_FALL:
        return errs                                # landed, nothing to check
    if p.sprite_name() != BLOCK_RUN_LEFT:
        errs.append('falling frame draws %s, expected %s'
                    % (p.sprite_name(), BLOCK_RUN_LEFT))
    return errs


def test_facing():
    """Left and right jumps use their own (unmirrored) ROM block."""
    errs = []
    seq_l = simulate_jump(20, facing_left=True)
    seq_r = simulate_jump(20, facing_left=False)
    if seq_l[5][2] != BLOCK_RUN_LEFT:
        errs.append('left jump draws %s, expected %s'
                    % (seq_l[5][2], BLOCK_RUN_LEFT))
    if seq_r[5][2] != BLOCK_RUN_RIGHT:
        errs.append('right jump draws %s, expected %s'
                    % (seq_r[5][2], BLOCK_RUN_RIGHT))
    # the standing blocks are per-facing too (no runtime mirroring)
    if seq_l[0][2] != BLOCK_STAND_LEFT:
        errs.append('left standing draws %s' % (seq_l[0][2],))
    if seq_r[0][2] != BLOCK_STAND_RIGHT:
        errs.append('right standing draws %s' % (seq_r[0][2],))
    return errs


def test_timing_vs_emulator():
    """The engine's pose byte matches the emulator frame by frame."""
    errs = []
    if not os.path.isdir(C1):
        print('  (skip: %s not readable)' % C1)
        return errs
    seq = simulate_jump(60)
    bad = []
    for k in range(60):
        frame = 500 + k
        path = os.path.join(C1, 'f%05d.bin' % frame)
        if not os.path.exists(path):
            continue
        vram, cram, regs, ram = load_dump(path)
        st, rom_pose, facing = obj_pose(ram)
        # the airborne state must match exactly; after the landing the ROM
        # drops to state 0 once ix+4 is back to 0 (the engine keeps the
        # grounded state - a pre-existing walk/stand difference, not the
        # jump pose), so only the pose byte is compared there
        if st == Player.STATE_JUMP and seq[k][0] != st:
            bad.append('f%d state %d != ROM %d' % (frame, seq[k][0], st))
        if seq[k][1] != rom_pose:
            bad.append('f%d pose %d != ROM ix+4 %d'
                       % (frame, seq[k][1], rom_pose))
        # the ROM's facing byte ix+7 (0 = left, 1 = right) must agree with
        # the block the engine picked
        want = BLOCK_RUN_LEFT if facing == 0 else BLOCK_RUN_RIGHT
        if seq[k][2] not in (want, BLOCK_STAND_LEFT, BLOCK_STAND_RIGHT):
            bad.append('f%d pose block %s does not match the ROM facing %d'
                       % (frame, list(seq[k][2]), facing))
        if len(bad) > 4:
            break
    if bad:
        errs.extend(bad)
    return errs


def test_embedded_ground_truth():
    """The traces embedded above still match the emulator dumps."""
    errs = []
    for run, trace, label in ((C1, C1_TRACE, 'c1_b500'),
                              (WALKB, WALKB_TRACE, 'walk_b')):
        if not os.path.isdir(run):
            print('  (skip: %s not readable)' % run)
            continue
        for frame, st, pose, pats in trace:
            path = os.path.join(run, 'f%05d.bin' % frame)
            if not os.path.exists(path):
                errs.append('%s: f%05d.bin missing' % (label, frame))
                continue
            vram, cram, regs, ram = load_dump(path)
            got_st, got_pose, facing = obj_pose(ram)
            got_pats = sat_player(vram)[2]
            if got_st != st:
                errs.append('%s f%d state %d != %d' % (label, frame,
                                                       got_st, st))
            if got_pose != pose:
                errs.append('%s f%d ix+4 %d != %d' % (label, frame,
                                                      got_pose, pose))
            if got_pats != tuple(pats):
                errs.append('%s f%d SAT %s != %s' % (label, frame,
                                                    list(got_pats),
                                                    list(pats)))
    return errs


def test_sat_patterns_native():
    """The emulator's SAT shows the running block for the whole jump."""
    errs = []
    for run, first, last, run_block, stand_block, label in (
            (C1, 500, 549, BLOCK_RUN_LEFT, BLOCK_STAND_LEFT, 'c1_b500/left'),
            (WALKB, 460, 481, BLOCK_RUN_RIGHT, BLOCK_STAND_RIGHT,
             'walk_b/right')):
        if not os.path.isdir(run):
            print('  (skip: %s not readable)' % run)
            continue
        for frame in range(first, last + 1):
            path = os.path.join(run, 'f%05d.bin' % frame)
            if not os.path.exists(path):
                continue
            vram, cram, regs, ram = load_dump(path)
            Y, X, P = sat_player(vram)
            # The SAT lags the RAM object record by one frame, so the
            # running block starts one frame after the trigger frame
            # (c1_b500: trigger f500 -> running SAT from f502) and the
            # trigger frame + the frame after it still show the block that
            # was selected before the press.
            if frame <= first + 1:
                continue
            if P != run_block:
                errs.append('%s f%d SAT %s != the running block %s'
                            % (label, frame, list(P), list(run_block)))
                break
            if Y != [86, 86, 94, 94, 102, 102] or \
                    X != [120, 128, 120, 128, 120, 128]:
                errs.append('%s f%d moved the sprite: Y=%s X=%s'
                            % (label, frame, Y, X))
                break
    return errs


def test_transition_back_to_walk_stand():
    """After the landing the walk/stand cycle resumes, the pose is not
    stuck on the jump frame."""
    errs = []
    seq = simulate_jump(70)
    landed = next((k for k, s in enumerate(seq)
                   if k and s[0] == Player.STATE_GROUNDED), None)
    if landed is None:
        return ['the jump never landed']
    after = seq[landed + 1:]
    if not after:
        return ['no frames after the landing']
    # the frame right after the landing is the ROM's state-8 init: the
    # standing block (script reload -> ix+4 = 0)
    if after[0][2] != BLOCK_STAND_LEFT:
        errs.append('the frame after the landing draws %s, expected the '
                    'standing block %s' % (after[0][2], BLOCK_STAND_LEFT))
    # the walk cycle then resumes: 3 frames of the running block
    running = [i for i, s in enumerate(after) if s[2] == BLOCK_RUN_LEFT]
    if not running:
        errs.append('the walk cycle did not resume after the landing')
    elif running[0] != 1:
        errs.append('the walk cycle resumed after %d frames (expected 1)'
                    % running[0])
    # and the player ends up standing again
    if after[-1][2] != BLOCK_STAND_LEFT:
        errs.append('the player does not return to the standing block')
    return errs


def test_walk_cadence_native():
    """The walk pose alternates every 3 frames (ROM ix+5 reload 3)."""
    errs = []
    if not os.path.isdir(WALKB):
        print('  (skip: %s not readable)' % WALKB)
        return errs
    # the emulator's SAT blocks over the steady walk before the jump
    seq = []
    for frame in range(448, 460):
        path = os.path.join(WALKB, 'f%05d.bin' % frame)
        if not os.path.exists(path):
            continue
        vram, cram, regs, ram = load_dump(path)
        seq.append(sat_player(vram)[2])
    if len(seq) < 12:
        print('  (skip: walk_b frames not readable)')
        return errs
    changes = [i for i in range(1, len(seq)) if seq[i] != seq[i - 1]]
    gaps = sorted(set(changes[i] - changes[i - 1]
                      for i in range(1, len(changes))))
    if gaps != [3]:
        errs.append('the ROM walk pose changes every %s frames (expected 3)'
                    % gaps)
    if C.WALK_ANIM_INTERVAL != 3:
        errs.append('WALK_ANIM_INTERVAL is %d, expected 3'
                    % C.WALK_ANIM_INTERVAL)
    return errs


def test_pixel_exact_rendering():
    """The engine's jump frame is pixel-identical to the ROM's VRAM art."""
    errs = []
    pal = atlas.gameplay_palette()[1]
    cases = []
    for run, frames in ((C1, (495, 502, 510, 548)), (WALKB, (470,)),
                        (DIDLE, (860, 880, 900))):
        if not os.path.isdir(run):
            continue
        for f in frames:
            p = os.path.join(run, 'f%05d.bin' % f)
            if os.path.exists(p):
                cases.append(p)
    if not cases:
        print('  (skip: no emulator dumps readable)')
        return errs
    for path in cases:
        vram, cram, regs, ram = load_dump(path)
        Y, X, P = sat_player(vram)
        rom_img = rom_block_image(vram, regs, P, cram_rgb(cram)[16:32])
        # the engine renders exactly the same block from its atlas
        p = Player()
        p.facing_left = P[0] in (21, 33)
        p.pose = 1 if P[0] in (33, 36) else 0
        eng_img = engine_block(p, pal)
        for y in range(24):
            for x in range(16):
                a = tuple(eng_img.get_at((x, y)))
                b = tuple(rom_img.get_at((x, y)))
                if a != b:
                    errs.append('%s: engine pixel (%d,%d) %s != ROM VRAM %s'
                                % (os.path.basename(path), x, y, a, b))
                    break
            if errs:
                break
        if errs:
            break
    return errs


def test_native_framebuffer():
    """The jump frame matches the emulator's rendered framebuffer."""
    errs = []
    if not os.path.isdir(DIDLE):
        print('  (skip: %s not readable)' % DIDLE)
        return errs
    for frame in (860, 880, 900):
        binp = os.path.join(DIDLE, 'f%05d.bin' % frame)
        ppmp = os.path.join(DIDLE, 'f%05d.ppm' % frame)
        if not (os.path.exists(binp) and os.path.exists(ppmp)):
            print('  (skip: %s not readable)' % binp)
            return errs
        vram, cram, regs, ram = load_dump(binp)
        Y, X, P = sat_player(vram)
        # the ENGINE's own render of the pose the ROM has in the SAT here
        p = Player()
        p.facing_left = P[0] in (21, 33)
        p.pose = 1 if P[0] in (33, 36) else 0
        if p.sprite_name() != P:
            errs.append('f%05d: engine pose %s != SAT %s'
                        % (frame, p.sprite_name(), P))
            continue
        img = engine_block(p, atlas.gameplay_palette()[1])
        w, h, ppm = read_ppm(ppmp)
        mismatch = total = 0
        for y in range(24):
            for x in range(16):
                c = img.get_at((x, y))
                if c[3] == 0:
                    continue          # transparent: the background shows
                idx = ((Y[0] + 1 + y) * w + (X[0] + x)) * 3
                px = (ppm[idx], ppm[idx + 1], ppm[idx + 2])
                total += 1
                if (abs(c[0] - px[0]) > 12 or abs(c[1] - px[1]) > 12 or
                        abs(c[2] - px[2]) > 12):
                    mismatch += 1
        if mismatch:
            errs.append('f%05d: %d/%d px differ from the emulator frame'
                        % (frame, mismatch, total))
        else:
            print('  f%05d: %d/%d px identical to the emulator frame'
                  % (frame, total - mismatch, total))
    return errs


def test_death_art_preserved():
    """The ghost/death art is untouched by the jump pose."""
    errs = []
    if Player.DEATH_POSES != (C.PLAYER_PATTERNS_FLOAT_A,
                               C.PLAYER_PATTERNS_FLOAT_B,
                               C.PLAYER_PATTERNS_FLOAT_C):
        errs.append('the death poses changed')
    pal = atlas.gameplay_palette()[1]
    p = Player()
    p.state = Player.STATE_FLOAT
    p.float_timer = C.DEATH_POSE_FRAMES
    if p.sprite_name() != C.PLAYER_PATTERNS_FLOAT_B:
        errs.append('the float pose is not the ROM ghost block B')
    # the death pose must not be the jump block
    for pose in Player.DEATH_POSES:
        if pose in (BLOCK_RUN_LEFT, BLOCK_RUN_RIGHT):
            errs.append('a death pose equals the jump block')
    # and the ghost art is still the white rewritten copy
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    for i, pat in enumerate(C.PLAYER_PATTERNS_FLOAT_B):
        img.blit(atlas.death_pattern(pat, pal), ((i % 2) * 8, (i // 2) * 8))
    white = tuple(pal[4][:3])
    for y in range(24):
        for x in range(16):
            c = img.get_at((x, y))
            if c[3] > 0 and tuple(c[:3]) != white:
                errs.append('the ghost art is not white at (%d,%d)' % (x, y))
                break
        if errs:
            break
    return errs


def test_scene_draws_jump_frame():
    """The real PlayScene paints the jump frame (not the standing one)."""
    errs = []
    try:
        import main as game
        from input import Input
        from game.audio import Audio
        from scenes.play import PlayScene
    except Exception as exc:                        # pragma: no cover
        return ['cannot import the game: %s' % exc]
    pygame.init()
    app = game.App(dict(scale=1, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    app.state.round = 1
    app.set_scene('intro')
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    inp = Input(scripted=[(0, 4, 'start')])
    for _ in range(120):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == 'play':
            break
    ps = app.scenes['play']
    if not isinstance(ps, PlayScene) or ps.mode != 'play':
        return ['the play scene did not start']
    ps.enemies.enemies = []
    ps.enemies.groups = []
    ps.enemies.update = lambda level: None
    ps.dice.update = lambda: None
    ps.dice.round_clear = lambda: False
    # jump with the real scene
    inp = Input(scripted=[(0, 2, 'a')])
    seen = []
    for _ in range(90):
        inp.update()
        app.scene.update(inp)
        app.scene.draw(screen)
        seen.append((ps.player.state, ps.player.sprite_name()))
    air = [n for st, n in seen if st == Player.STATE_JUMP]
    if not air:
        return ['the real scene never jumped']
    if set(air[1:]) != {BLOCK_RUN_LEFT}:
        errs.append('the scene drew %s while airborne' % set(air[1:]))
    return errs


TESTS = [
    ('ROM animation-script blocks (no invented art)',
     test_rom_script_blocks),
    ('jump frame selection (state 9 -> running block)',
     test_jump_frame_selection),
    ('fall frame selection (state 10 -> running block)',
     test_fall_frame_selection),
    ('jump frame facing (left/right blocks)',
     test_facing),
    ('jump pose timing vs the emulator frame by frame',
     test_timing_vs_emulator),
    ('embedded emulator ground truth is still valid',
     test_embedded_ground_truth),
    ('native SAT patterns over the whole jump',
     test_sat_patterns_native),
    ('transition back to walking/standing',
     test_transition_back_to_walk_stand),
    ('native walk cadence (3 frames)',
     test_walk_cadence_native),
    ('pixel-exact jump frame vs the ROM VRAM',
     test_pixel_exact_rendering),
    ('native framebuffer equivalence',
     test_native_framebuffer),
    ('death/ghost art preserved',
     test_death_art_preserved),
    ('the real play scene draws the jump frame',
     test_scene_draws_jump_frame),
]


def main():
    failed = 0
    for name, fn in TESTS:
        errs = fn()
        if errs:
            failed += 1
            print('FAILED: %s' % name)
            for e in errs[:8]:
                print('  - %s' % e)
        else:
            print('PASS: %s' % name)
    if failed:
        print('%d/%d jump-sprite test groups FAILED' % (failed, len(TESTS)))
        return 1
    print('ALL JUMP SPRITE TESTS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
