#!/usr/bin/env python3
"""LEVEL-2 VERTICAL WALL COLLISION tests: the ROM's sub_18a8h walk block test.

User-visible bug: on the second level you can walk through vertical walls.
Round 2's vertical structures are ALL 0x83 columns (col 12 rows 0-4, col 8
rows 4-7, col 4 rows 8-11, col 0 rows 12-15, col 26 rows 16-19, col 21 rows
20-23, col 16 rows 24-27).  The old engine's walk block test
(``level.solid(col, r) and not level.is_brick(col, r)``) exempted 0x83, so
every round-2 vertical wall was walk-through-able.  Round 1 has no 0x83
columns, which is why the bug was invisible there.

ROM evidence (sub_18a8h /workspace/analysis/disasm/teddyboy.asm 0x18A8 +
0x1AB8 + 0x1ACE):
* the walk block test probes ONE column - the leading edge of the 12 px
  collision box (screen x 131 walking right, screen x 124 walking left, the
  DE offsets 0x6083 / 0x607C) - with the plain ``bit 7,(hl)`` test on the
  map byte.  0x80-0x83, the wall-expansion 0x81/0x82 cells and the
  entity-block bytes ALL block.  There is NO 0x83 exemption.
* the probe rows are the two map rows covering screen y 96..111 (r =
  (vscroll + 0x60) mod 224 >> 3 and r+1).  The head band (y 86..95) is NOT
  probed, so 0x83 platform bricks at head height (round 1 row 12) still
  pass - that is what the old engine's 3-row window (sprite rows 12-14)
  wrongly blocked at cam 49 (round 1) - the "walks freely in the ROM"
  false-block case.
* a solid probe clears the pending scroll delta + the 8.8 walk accumulator
  (0xC212/0xC213) + the direction latch (0xC21F) at 0x1ACE (l1aceh), so the
  next free step restarts a fresh 5 px / 4 f cadence and an airborne jump
  loses its momentum on wall contact.

Exact failing round-2 coordinates (spawn = vscroll 16, cam 0, walk right):
  cam 125..132  probe col 0,  walk rows 14/15 = 0x83 -> the col-0 vertical
                wall.  The old engine walked straight through it.
  cam 61..68    probe col 24, walk rows 14/15 -> row 14 col 24 is not solid,
                so this is free (the old engine also passed) - kept as a
                traversal check.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_horizontal_collision.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import main as game  # noqa: E402
from input import Input  # noqa: E402
from game import atlas  # noqa: E402
from game.audio import Audio  # noqa: E402
from game.level import Level  # noqa: E402
from game.player import Player  # noqa: E402
from scenes.play import PlayScene  # noqa: E402
import game.constants as C  # noqa: E402

fails = []


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


def ok(msg):
    print('OK  ' + msg)


# ---------------------------------------------------------------------------
# harness: the real PlayScene driven by scripted input
# ---------------------------------------------------------------------------
def build_scene(round_number=1):
    pygame.init()
    app = game.App(dict(scale=1, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    app.state.round = round_number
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
    assert isinstance(ps, PlayScene) and ps.mode == 'play'
    # the collision tests need a player that survives: no enemy sprites, no
    # dice scheduler, no round-clear trigger (they own nothing in the walk
    # path)
    ps.enemies.enemies = []
    ps.enemies.groups = []
    ps.enemies.update = lambda level: None
    ps.dice.update = lambda: None
    ps.dice.round_clear = lambda: False
    return app, ps, screen


def walk_until_stop(ps, direction, max_frames=400):
    """Walk *direction* in the live scene until the walk returns 0 (blocked)
    or max_frames elapse.  Returns (frames_walked, cam, player)."""
    p = ps.player
    inp = Input(scripted=[(0, max_frames, 'right' if direction > 0 else 'left')])
    walked = 0
    prev_cam = ps.cam
    for _ in range(max_frames):
        inp.update()
        if inp.pressed('start'):
            break
        ps.update(inp)
        delta = ((ps.cam - prev_cam + 128) % 256) - 128
        prev_cam = ps.cam
        if delta != 0:
            walked += 1
            continue
        # the walk returned 0: blocked (or airborne pause, which cannot
        # happen here - the player stays grounded)
        break
    return walked, ps.cam, p


# ---------------------------------------------------------------------------
# 1. the round-2 vertical walls (the actual reported bug)
# ---------------------------------------------------------------------------
def test_level2_vertical_walls():
    ok('--- level 2: 0x83 vertical walls block from both sides ---')
    lvl = Level(2)
    p = Player()

    # Verify the map really has the 0x83 vertical walls the bug is about
    for col, rows in [(0, (12, 13, 14, 15)), (26, (16, 17, 18, 19)),
                      (21, (20, 21, 22, 23)), (16, (24, 25, 26, 27)),
                      (12, (0, 1, 2, 3)), (8, (4, 5, 6, 7)),
                      (4, (8, 9, 10, 11))]:
        for r in rows:
            if not lvl.is_brick(col, r):
                fail('level 2 map: expected 0x83 at col %d row %d' % (col, r))
                return
    ok('level 2 map: all 7 vertical walls are 0x83 columns')

    # walking right from spawn (vscroll 16, cam 0): the probe column starts
    # at 16 and advances.  The col-0 wall is probed at cam 125 (probe col 0,
    # rows 14/15 = 0x83).  The player MUST stop there.
    p.reset(86, facing_left=True)
    p.state = p.STATE_GROUNDED
    cam = 0
    first_block = None
    for _ in range(300):
        d = p.walk(lvl, 1, cam)
        if d == 0:
            first_block = cam
            break
        cam = (cam + d) % C.MAP_W_PX
    if first_block is None:
        fail('level 2 walk right: never blocked by the col-0 0x83 wall '
             '(300 free steps)')
        return
    # probe col 0 <=> (131 + cam) % 256 in [0, 7] <=> cam in [125, 132]
    if not (125 <= first_block <= 132):
        fail('level 2 walk right: blocked at cam %d (expected 125..132 at '
             'the col-0 0x83 wall)' % first_block)
        return
    ok('level 2 walk right: blocked at cam %d = the col-0 0x83 vertical '
       'wall (probe col 0 at rows 14/15)' % first_block)

    # walking left from spawn: the probe column starts at 15 and decreases.
    # The col-0 wall is probed from the LEFT side when the probe column
    # reaches col 31 wrapping to col 0 - walking left, the player reaches
    # the wall at the probe column 0 too (124 + cam wraps to 0..7 at
    # cam 132..139).
    p.reset(86, facing_left=True)
    p.state = p.STATE_GROUNDED
    cam = 0
    first_block = None
    for _ in range(300):
        d = p.walk(lvl, -1, cam)
        if d == 0:
            first_block = cam
            break
        cam = (cam + d) % C.MAP_W_PX
    if first_block is None:
        fail('level 2 walk left: never blocked (300 free steps)')
        return
    # probe col 0 walking left <=> (124 + cam) % 256 in [0, 7]
    # <=> cam in [132, 139]
    if not (132 <= first_block <= 139):
        fail('level 2 walk left: blocked at cam %d (expected 132..139 at '
             'the col-0 0x83 wall from the other side)' % first_block)
        return
    ok('level 2 walk left: blocked at cam %d = the same col-0 0x83 wall '
       'from the other side' % first_block)

    # no penetration: after the block, the walk stays 0 (the player cannot
    # walk through the wall by holding the direction)
    cam = first_block
    for _ in range(20):
        d = p.walk(lvl, -1, cam)          # keep walking LEFT (same direction)
        if d != 0:
            fail('level 2 walk left: wall penetration at cam %d (step %d px)'
                 % (cam, d))
            return
    ok('level 2 wall: 20 consecutive blocked left-steps (no penetration)')


# ---------------------------------------------------------------------------
# 2. all relevant heights: the block test is vscroll-aware
# ---------------------------------------------------------------------------
def test_level2_all_heights():
    ok('--- level 2: walls block at every vscroll where they cover the '
       'probe rows ---')
    lvl = Level(2)

    # The col-0 0x83 wall spans rows 12..15.  The walk probes rows
    # r, r+1 with r = ((vscroll + 0x60) mod 224) >> 3.  The wall must block
    # whenever rows r or r+1 is 12..15 AND the probe column is 0 - the
    # vscroll values whose probe rows touch the wall.  But it must NOT block
    # when the probe rows are above or below the wall (that is the old
    # engine's false-block case inverted).
    blocked_vs, free_vs = [], []
    for vscroll in range(0, C.VSCROLL_WRAP, 8):
        rows = [(vscroll + 0x60) % C.VSCROLL_WRAP // C.TILE,
                ((vscroll + 0x60) % C.VSCROLL_WRAP + C.TILE) // C.TILE % C.MAP_ROWS]
        touches = any(lvl.solid(0, r) for r in rows)
        p = Player()
        p.vscroll = vscroll
        p.state = p.STATE_GROUNDED
        p.walk_frac = 0
        p.air_dir = 0
        # probe col 0: cam 125 (right)
        d = p.walk(lvl, 1, 125)
        (blocked_vs if d == 0 else free_vs).append((vscroll, rows))
    if len(free_vs) == 0:
        fail('level 2 col-0 wall: blocked at EVERY vscroll (the head-band '
             'rows are being probed - the old engine bug)')
        return
    if len(blocked_vs) == 0:
        fail('level 2 col-0 wall: never blocked (0x83 exemption still '
             'active)')
        return
    ok('level 2 col-0 wall: blocked at %d vscroll values, free at %d '
       '(vscroll-aware, not a blanket block)'
       % (len(blocked_vs), len(free_vs)))

    # the same wall must block from the left too (probe col 0 at cam 132)
    p = Player()
    p.vscroll = 16                      # probe rows 14/15 = inside the wall
    p.state = p.STATE_GROUNDED
    d = p.walk(lvl, -1, 132)
    if d != 0:
        fail('level 2 col-0 wall: walking left at cam 132 not blocked')
        return
    ok('level 2 col-0 wall: walking left blocked at cam 132 (rows 14/15)')


# ---------------------------------------------------------------------------
# 3. valid corridors stay traversable (no false blocking)
# ---------------------------------------------------------------------------
def test_level1_cam49_false_block():
    """ROM l1aceh evidence: the old engine walk-blocks at cam 49 on round 1
    where the ROM walks freely.  Old engine window = sprite rows 12..14;
    ROM probe rows = 14..15.  Round 1 row 12 has 0x83 bricks at cols 18-22,
    so the old 3-row window hit col 22 at cam 49 while the ROM's lower
    2-row window did not."""
    ok('--- level 1: the old cam-49 false block is gone ---')
    lvl = Level(1)
    p = Player()

    # walk right from spawn and confirm no block up to cam 60
    p.reset(86, facing_left=True)
    p.state = p.STATE_GROUNDED
    cam = 0
    steps = 0
    for _ in range(200):
        d = p.walk(lvl, 1, cam)
        if d == 0:
            break
        cam = (cam + d) % C.MAP_W_PX
        steps += 1
    if steps < 48:
        fail('level 1 walk right: blocked after %d steps (cam %d) - the '
             'old cam-49 false block is still present' % (steps, cam))
        return
    # cam 49 is inside the walk (the player passed cam 49 without a stop)
    ok('level 1 walk right: %d free steps past cam 49 (ROM walks freely; '
       'the old sprite-row window falsely blocked at cam 49)' % steps)

    # ... and the walk DOES stop at the 0x80 wall (row 12 col 30, probe col
    # 30 <=> cam 109..116): the ROM also blocks there.
    cam = 0
    first_block = None
    for _ in range(300):
        d = p.walk(lvl, 1, cam)
        if d == 0:
            first_block = cam
            break
        cam = (cam + d) % C.MAP_W_PX
    if first_block is None or not (109 <= first_block <= 116):
        fail('level 1 walk right: blocked at %s (expected the row-12 col-30 '
             '0x80 wall at cam 109..116)'
             % (first_block if first_block is not None else 'never'))
        return
    ok('level 1 walk right: blocked at cam %d = the row-12 col-30 0x80 wall '
       '(probe col 30)' % first_block)


def test_round1_head_height_0x83_still_passes():
    """Round 1 row 12 has 0x83 bricks at cols 18-22 at HEAD height.  The
    ROM's probe rows (96..111) do not cover the head band, so a walking
    player passes under those bricks - the old engine's 3-row window wrongly
    blocked the walk there.  (A jump that rises INTO them does hit them via
    the ceiling test - that path is unchanged.)"""
    ok('--- level 1: 0x83 at head height still passes a grounded walk ---')
    lvl = Level(1)
    # row 12 cols 18-22 are 0x83
    for c in range(18, 23):
        if not lvl.is_brick(c, 12):
            fail('level 1 map: expected 0x83 at col %d row 12' % c)
            return
    # at vscroll 16 the probe rows are 14/15, which do NOT include row 12
    p = Player()
    if p.walk_rows(16) == [12, 13]:
        fail('probe rows at vscroll 16 are [12, 13] - the head band is '
             'being probed')
        return
    if lvl.solid(20, 12) and 12 in p.walk_rows(16):
        fail('the head-height 0x83 would block a grounded walk')
        return
    ok('probe rows at vscroll 16 are %s: head band (rows 12/13) not probed'
       % p.walk_rows(16))


# ---------------------------------------------------------------------------
# 4. ROM l1aceh: the blocked step clears the accumulator + latch
# ---------------------------------------------------------------------------
def test_l1aceh_clear():
    ok('--- ROM l1aceh 0x1ACE: a blocked step clears delta + accumulator + '
       'latch ---')
    lvl = Level(2)
    p = Player()
    p.reset(86, facing_left=True)
    p.state = p.STATE_GROUNDED
    # walk right to the col-0 wall (cam 125)
    cam = 0
    for _ in range(200):
        d = p.walk(lvl, 1, cam)
        if d == 0:
            break
        cam = (cam + d) % C.MAP_W_PX
    if d != 0:
        fail('l1aceh setup: not blocked at the wall')
        return
    # the latch is latched +1 and the accumulator is at some value; the
    # block must clear both
    if p.air_dir != 0 or p.walk_frac != 0 or p.pending_scroll != 0:
        fail('l1aceh: blocked step did not clear air_dir=%s walk_frac=%s '
             'pending_scroll=%s' % (p.air_dir, p.walk_frac, p.pending_scroll))
        return
    ok('l1aceh: air_dir=0, walk_frac=0, pending_scroll=0 after the block')
    # the next free step starts a fresh +2 cadence (ROM 0xC213 restart)
    p2 = Player()
    p2.reset(86, facing_left=True)
    p2.state = p2.STATE_GROUNDED
    d = p2.walk(lvl, 1, 0)
    if d != 2:
        fail('l1aceh: first step after a reset is %d (expected 2 - a fresh '
             'cadence)' % d)
        return
    ok('l1aceh: a fresh accumulator starts with the +2 px step')


# ---------------------------------------------------------------------------
# 5. end-to-end: the real PlayScene on round 2
# ---------------------------------------------------------------------------
def test_playscene_round2_no_penetration():
    ok('--- round 2 PlayScene: walking right is blocked by a wall, no '
       'penetration ---')
    app, ps, screen = build_scene(2)
    p = ps.player
    inp = Input(scripted=[(0, 300, 'right')])
    cams = [ps.cam]
    stop_cam = None
    for i in range(300):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        cams.append(ps.cam)
        # the walk stops (delta 0) while the player stays grounded: a wall
        # block.  (The player may also fall off a platform edge - that is a
        # state change, not a wall block; we only care about wall blocks.)
        if i > 0 and p.state == p.STATE_GROUNDED:
            delta = ((cams[-1] - cams[-2] + 128) % 256) - 128
            if delta == 0:
                stop_cam = ps.cam
                break
    if stop_cam is None:
        fail('round 2 PlayScene: never wall-blocked walking right (300 f)')
        return
    # verify the block is at a real solid probe cell (the ROM sub_18a8h
    # test), not a false block: the leading column at a walk-row must be
    # solid
    rows = p.walk_rows()
    col = p.walk_col(1, stop_cam)
    if not any(ps.level.solid(col, r) for r in rows):
        fail('round 2 PlayScene: stopped at cam %d but probe col %d rows %s '
             'is NOT solid (false block)' % (stop_cam, col, rows))
        return
    ok('round 2 PlayScene: wall-blocked at cam %d (probe col %d, rows %s '
       'solid)' % (stop_cam, col, rows))
    # holding right cannot walk through: the cam must stay put
    for _ in range(30):
        inp.update()
        app.scene.update(inp)
        app.scene.draw(screen)
    if ps.cam != stop_cam:
        fail('round 2 PlayScene: wall penetration (cam %d -> %d after 30 '
             'more right frames)' % (stop_cam, ps.cam))
        return
    ok('round 2 PlayScene: no penetration - cam stays %d for 30 frames'
       % stop_cam)


def test_playscene_round2_traverses_platforms():
    ok('--- round 2 PlayScene: open corridors stay traversable ---')
    app, ps, screen = build_scene(2)
    p = ps.player
    # walking RIGHT from spawn on round 2: the open floor at probe col 16
    # .. 20 is free (row 16 platform cols 5-20); the player should walk
    # freely for many frames before the first real obstacle.
    inp = Input(scripted=[(0, 40, 'right')])
    cams = [ps.cam]
    for _ in range(40):
        inp.update()
        app.scene.update(inp)
        app.scene.draw(screen)
        cams.append(ps.cam)
    deltas = [((b - a + 128) % 256) - 128
              for a, b in zip(cams, cams[1:])]
    moved = len([d for d in deltas if d != 0])
    # at least 30 of 40 frames must move (the first 36 px of cam are open
    # floor on round 2: probe col 16..20, no solids at rows 14/15)
    if moved < 30:
        fail('round 2 PlayScene: walking right only moved %d of %d frames '
             '(the open corridor is falsely blocked)' % (moved, len(deltas)))
        return
    ok('round 2 PlayScene: %d of %d right steps moved through the open '
       'corridor' % (moved, len(deltas)))


# ---------------------------------------------------------------------------
# 6. unit checks on the probe geometry (ROM sub_18a8h DE offsets)
# ---------------------------------------------------------------------------
def test_probe_geometry():
    ok('--- probe geometry: ROM sub_18a8h DE offsets 0x607C / 0x6083 ---')
    p = Player()
    # rows: r = ((vscroll + 0x60) mod 224) >> 3 and r+1 (mod 28)
    for vs, exp in [(16, [14, 15]), (0, [12, 13]), (8, [13, 14]),
                    (200, [9, 10]), (120, [27, 0])]:
        got = p.walk_rows(vs)
        if got != exp:
            fail('walk_rows(%d) = %s (expected %s)' % (vs, got, exp))
            return
    ok('walk_rows: r = ((vscroll + 0x60) mod 224) >> 3 and r+1 (2 rows, '
       'NOT the 3 sprite rows)')

    # columns: right = (0x83 + cam) mod 256 >> 3, left = (0x7C + cam) >> 3
    for cam, (rc, lc) in [(0, (16, 15)), (8, (17, 16)), (125, (0, 31)),
                          (132, (0, 0)), (109, (30, 29))]:
        if p.walk_col(1, cam) != rc:
            fail('walk_col right(%d) = %d (expected %d)'
                 % (cam, p.walk_col(1, cam), rc))
            return
        if p.walk_col(-1, cam) != lc:
            fail('walk_col left(%d) = %d (expected %d)'
                 % (cam, p.walk_col(-1, cam), lc))
            return
    ok('walk_col: right edge 0x83 (screen x 131), left edge 0x7C (screen '
       'x 124), evaluated at the frame-START camera')


def main():
    test_probe_geometry()
    test_level2_vertical_walls()
    test_level2_all_heights()
    test_level1_cam49_false_block()
    test_round1_head_height_0x83_still_passes()
    test_l1aceh_clear()
    test_playscene_round2_no_penetration()
    test_playscene_round2_traverses_platforms()
    print()
    if fails:
        print('%d FAILURE(S)' % len(fails))
        return 1
    print('ALL HORIZONTAL-COLLISION CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
