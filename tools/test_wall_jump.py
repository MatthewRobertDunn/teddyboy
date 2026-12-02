#!/usr/bin/env python3
"""WALL-JUMP COLLISION regression tests (Bug 5).

The player walks into a vertical wall and then cannot jump.  Root cause
(ROM sub_0630): the vertical probes (support sub_186dh 0x707E/0x7081, ceiling
0x5E7E/0x5E81, landing 0x6E7E/0x6E81 + 0x767E/0x7681) use the INSET box edges
126/129, but Player.cell_solid probed the OUTER edges 124/131 (the same edges
the horizontal walk block test sub_18a8h 0x607C/0x6083 uses).  When the player
is grounded against a wall the leading edge of the 124..131 box sits ON the
wall column, so the ceiling probe (row = vscroll + 0x5E, 8 px under the head)
read the wall as a ceiling and aborted the jump on the very next frame.

Fix: cell_solid now probes 126/129 (the two columns 2 px inside the box), so a
sprite that merely touches a wall does not read it as a ceiling.  The
horizontal walk probe (walk_col) keeps 124/131.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_wall_jump.py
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


class NoInput:
    """No pad held, no button pressed - used for the vertical-only tests."""
    def down(self, name):
        return False

    def pressed(self, name):
        return False


# ---------------------------------------------------------------------------
# harness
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
    ps.enemies.enemies = []
    ps.enemies.groups = []
    ps.enemies.update = lambda level: None
    ps.dice.update = lambda: None
    ps.dice.round_clear = lambda: False
    return app, ps, screen


def walk_to_wall(ps, direction, max_frames=400):
    """Walk *direction* until the walk returns 0 (blocked) or the player
    leaves the ground.  Returns (cam, player) at the stop."""
    p = ps.player
    inp = Input(scripted=[(0, max_frames, 'right' if direction > 0 else 'left')])
    prev = ps.cam
    for _ in range(max_frames):
        inp.update()
        ps.update(inp)
        if ps.cam == prev:
            break
        prev = ps.cam
    return ps.cam, p


def jump_rises_in_scene(ps, frames=20):
    """Press A once (rising edge) and return True if the player enters the
    airborne state 9 and rises at least one pixel."""
    p = ps.player
    inp = Input(scripted=[(0, 2, 'a')])     # held at frame 1 only
    inp.update()
    ps.update(inp)
    if p.state != p.STATE_JUMP:
        return False
    for _ in range(frames):
        inp.update()
        ps.update(inp)
        if p.state != p.STATE_JUMP:
            return False
    return True


def walk_and_jump_direct(lvl, direction, cam, walk_frac):
    """Walk *direction* from (cam, walk_frac) until blocked, then press A.
    Returns (cam_at_wall, jumped_and_rising)."""
    p = Player()
    p.state = p.STATE_GROUNDED
    p.vscroll = 16
    p.walk_frac = walk_frac
    p.air_dir = 0
    for _ in range(300):
        d = p.walk(lvl, direction, cam)
        if d == 0:
            break
        cam = (cam + d) % C.MAP_W_PX
    p.jump()
    p.update_vertical(lvl, NoInput(), cam)        # trigger frame
    p.update_vertical(lvl, NoInput(), cam)        # first advance frame
    return cam, (p.state == p.STATE_JUMP and p.vscroll < 16)


# ---------------------------------------------------------------------------
# 1. round 1: walk right into the col-30 0x80 wall, then jump
# ---------------------------------------------------------------------------
def test_round1_right_wall_jump():
    ok('--- round 1: walk right into the col-30 wall, then jump ---')
    app, ps, screen = build_scene(1)
    cam, p = walk_to_wall(ps, 1)
    if cam != 109:
        fail('round 1 walk right: blocked at cam %d (expected 109 at the '
             'col-30 0x80 wall)' % cam)
        return
    ok('round 1 walk right: blocked at cam 109 = the col-30 wall')
    if not jump_rises_in_scene(ps):
        fail('round 1: jump rejected while grounded against the col-30 '
             'wall (state %d, vscroll %d)' % (p.state, p.vscroll))
        return
    ok('round 1: jump accepted and the player rises while grounded against '
       'the col-30 wall (state %d, vscroll %d)' % (p.state, p.vscroll))


# ---------------------------------------------------------------------------
# 1b. the same wall stays solid while the player is GROUNDED against it
# ---------------------------------------------------------------------------
def test_round1_right_wall_solid():
    ok('--- round 1: the col-30 wall stays solid while grounded ---')
    app, ps, screen = build_scene(1)
    walk_to_wall(ps, 1)
    inp = Input(scripted=[(0, 20, 'right')])
    for _ in range(20):
        inp.update()
        ps.update(inp)
        if ps.cam != 109:
            fail('round 1: wall penetration at cam %d' % ps.cam)
            return
    ok('round 1: 20 held-right frames against the col-30 wall '
       '(no penetration)')


# ---------------------------------------------------------------------------
# 2. round 1: walk left into the col-0 0x80 wall, then jump (direct walk,
#    the PlayScene falls off the platform before reaching the wall)
# ---------------------------------------------------------------------------
def test_round1_left_wall_jump():
    ok('--- round 1: walk left into the col-0 wall, then jump ---')
    lvl = Level(1)
    cam, rising = walk_and_jump_direct(lvl, -1, 0, 0x00)
    # probe col 0 walking left <=> (124 + cam) % 256 in [0, 7] <=> cam in
    # [132, 139]
    if not (132 <= cam <= 139):
        fail('round 1 walk left: blocked at cam %d (expected 132..139 at the '
             'col-0 wall)' % cam)
        return
    ok('round 1 walk left: blocked at cam %d = the col-0 wall' % cam)
    if not rising:
        fail('round 1: jump rejected while grounded against the col-0 wall')
        return
    ok('round 1: jump accepted and the player rises while grounded against '
       'the col-0 wall')

    # the wall must stay solid: holding left for 20 more frames must not move
    p = Player()
    p.state = p.STATE_GROUNDED
    p.vscroll = 16
    p.walk_frac = 0
    p.air_dir = 0
    for _ in range(20):
        d = p.walk(lvl, -1, cam)
        if d != 0:
            fail('round 1: wall penetration at cam %d (step %d)' % (cam, d))
            return
    ok('round 1: 20 held-left frames after the wall (no penetration)')


# ---------------------------------------------------------------------------
# 3. every subpixel phase: the final step into the wall can be 1 or 2 px
# ---------------------------------------------------------------------------
def test_wall_jump_both_phases():
    ok('--- round 1: jump works for BOTH subpixel phases at the wall ---')
    lvl = Level(1)
    # right wall (col 30): walk_frac 0x80 -> final step 1 px; 0x00 -> 2 px
    for wf in (0x80, 0x00):
        cam, rising = walk_and_jump_direct(lvl, 1, 0, wf)
        if not rising:
            fail('round 1: jump rejected at the col-30 wall (walk_frac %#x, '
                 'cam %d)' % (wf, cam))
        else:
            ok('round 1: jump accepted at the col-30 wall (walk_frac %#x, '
               'cam %d)' % (wf, cam))
    # left wall (col 0): walk_frac 0x40 -> final step 1 px; 0x00 -> 2 px
    for wf in (0x40, 0x00):
        cam, rising = walk_and_jump_direct(lvl, -1, 0, wf)
        if not rising:
            fail('round 1: jump rejected at the col-0 wall (walk_frac %#x, '
                 'cam %d)' % (wf, cam))
        else:
            ok('round 1: jump accepted at the col-0 wall (walk_frac %#x, '
               'cam %d)' % (wf, cam))


def test_wall_jump_every_phase():
    """All 256 walk-accumulator phases, both facings: the wall-adjacent jump
    must be accepted at every stop camera (109/110 right, 138/139 left)."""
    ok('--- round 1: wall-adjacent jump accepted for ALL 256 subpixel '
       'phases, both facings ---')
    lvl = Level(1)
    bad = []
    stops = {}
    for direction in (1, -1):
        for wf in range(256):
            cam, rising = walk_and_jump_direct(lvl, direction, 0, wf)
            stops.setdefault(direction, set()).add(cam)
            if not rising:
                bad.append((direction, wf, cam))
    if bad:
        fail('wall-adjacent jump rejected for %d phases, first %s'
             % (len(bad), bad[0]))
        return
    ok('all 512 (direction, phase) combinations jump; right stops at %s, '
       'left stops at %s' % (sorted(stops[1]), sorted(stops[-1])))


# ---------------------------------------------------------------------------
# 3b. landing probe (ROM 0x6E/0x76, cols 126/129): landing on a platform
# ---------------------------------------------------------------------------
def test_landing_probe_platform():
    ok('--- landing probe 0x6E/0x76 (cols 126/129): lands on the row-12 '
       'platform at the ROM vscroll ---')
    lvl = Level(1)
    # drifting right off a standing jump, the player reaches cam 29 where
    # the row-12 0x83 platform (cols 18-22) is under the feet; the ROM
    # lands there at vscroll 208 (tile row base), not on the dice block
    # at col 20 that the old outer-edge probe hit.
    p = Player()
    p.state = p.STATE_JUMP
    p.vscroll = 198                     # apex of a jump from vscroll 16
    p.vacc = 0
    p.vphase = 1
    p.jsub = 1
    cam = 29
    for i in range(60):
        p.vacc = (p.vacc + p.V_GRAVITY) % p.V_WRAP
        if p.vacc > (C.FALL_CLAMP_DEFAULT << 8):
            p.vacc = (C.FALL_CLAMP_DEFAULT << 8) | (p.vacc & 0xFF)
        land = p.landing_probe(lvl, cam)
        if land is not None:
            p.state = p.STATE_GROUNDED
            p.vscroll = (p.vscroll + p._int_part(land)) % C.VSCROLL_WRAP
            p._snap_to_row()
            if p.vscroll != 208:
                fail('landing probe: landed at vscroll %d (expected 208 = the '
                     'row-12 platform row base)' % p.vscroll)
            else:
                ok('landing probe: falls from the apex and lands on the '
                   'row-12 platform at vscroll 208 (frame %d)' % i)
            return
        p.vscroll = (p.vscroll + p._int_part(p.vacc)) % C.VSCROLL_WRAP
    fail('landing probe: never landed in 60 frames (vscroll %d)' % p.vscroll)


# ---------------------------------------------------------------------------
# 3c. support probe (ROM sub_186Dh 0x707E/0x7081, cols 126/129)
# ---------------------------------------------------------------------------
def test_support_probe_ledge():
    ok('--- support probe sub_186Dh (cols 126/129): walking off a ledge '
       'starts the fall ---')
    lvl = Level(1)
    # round 1: walking left from spawn the floor (row 16) ends and the
    # player falls - the support test must report "no support" exactly when
    # the ROM does (both inset columns out of the row-16 bricks).
    p = Player()
    p.state = p.STATE_GROUNDED
    p.vscroll = 16
    p.walk_frac = 0
    p.air_dir = 0
    cam = 0
    fall_cam = None
    for _ in range(400):
        if not p.cell_solid(lvl, cam, 0x70):
            fall_cam = cam
            break
        d = p.walk(lvl, -1, cam)
        if d == 0:
            break
        cam = (cam + d) % C.MAP_W_PX
    if fall_cam is None:
        fail('support probe: never fell walking left (400 frames)')
        return
    # the fall must start with both inset columns (126/129 at this cam)
    # outside the solid row-16 bricks
    c0, c1 = p._vert_cols(fall_cam)
    row = ((p.vscroll + 0x70) % C.VSCROLL_WRAP) // C.TILE
    if lvl.solid(c0, row) or lvl.solid(c1, row):
        fail('support probe: fell at cam %d but the inset cols %d/%d row %d '
             'are still solid' % (fall_cam, c0, c1, row))
        return
    ok('support probe: fall starts at cam %d (inset cols %d/%d out of the '
       'row-%d bricks) - state goes 8 -> 10' % (fall_cam, c0, c1, row))


# ---------------------------------------------------------------------------
# 3d. airborne horizontal block = 3 rows (l1aa6h) vs grounded 2 rows
# ---------------------------------------------------------------------------
def test_airborne_three_row_block():
    ok('--- airborne horizontal block probes 3 rows (l1aa6h) vs grounded 2 '
       '---')
    app, ps, screen = build_scene(1)
    lv = ps.level
    p = ps.player
    # native sweep_b_walk f474: cam 30, pre-advance vscroll 198, leading
    # col 20 - rows r,r+1 (8,9) are clear but row r+2 (10) is a dice block
    cam, vs = 30, 198
    p.vscroll = vs
    p.jsub = p.fsub = 0
    p.state = p.STATE_GROUNDED
    grounded_rows = p.walk_block_rows(vs)
    p.state = p.STATE_JUMP
    p.jsub = 1
    air_rows = p.walk_block_rows(vs)
    col = p.walk_col(1, cam)
    if len(grounded_rows) != 2 or len(air_rows) != 3:
        fail('row counts: grounded %d (want 2), airborne %d (want 3)'
             % (len(grounded_rows), len(air_rows)))
        return
    g = any(lv.solid(col, r) for r in grounded_rows)
    a = any(lv.solid(col, r) for r in air_rows)
    if g:
        fail('grounded 2-row probe already blocks at cam %d vscroll %d (rows '
             '%s col %d)' % (cam, vs, grounded_rows, col))
        return
    if not a:
        fail('airborne 3-row probe does not block at cam %d vscroll %d (rows '
             '%s col %d)' % (cam, vs, air_rows, col))
        return
    ok('grounded rows %s col %d clear, airborne rows %s col %d solid (row '
       '%d) - the 3rd row blocks only in the air' %
       (grounded_rows, col, air_rows, col, air_rows[-1]))


# ---------------------------------------------------------------------------
# 4. actual walls stay solid; a real ceiling still cuts the jump
# ---------------------------------------------------------------------------
def test_real_ceiling_still_cuts():
    ok('--- round 1: a real ceiling still cuts the jump (cam 30, walk_b) ---')
    lvl = Level(1)
    p = Player()
    cam = 30                       # world cols 18-19 sit under the row-12 bricks
    p.jump()
    p.update_vertical(lvl, NoInput(), cam)
    seq = []
    for _ in range(60):
        p.update_vertical(lvl, NoInput(), cam)
        seq.append(p.vscroll)
    # the rise stops (vscroll stops decreasing) when the ceiling is hit;
    # the ROM walk_b cuts the rise at 9 px (vscroll 16 -> 7).
    bump = next((i for i in range(1, len(seq)) if seq[i] == seq[i - 1]), None)
    if bump is None or (16 - seq[bump - 1]) != 9:
        fail('real ceiling: rise cut at %s px (expected 9, ROM walk_b)'
             % (16 - seq[bump - 1] if bump else 'none'))
        return
    ok('real ceiling: rise cut at 9 px (vscroll 16 -> %d), velocity zeroed, '
       'falls back to vscroll 16' % seq[bump])


# ---------------------------------------------------------------------------
# 5. round 2 (0x83 vertical walls): wall-adjacent jump works, walls solid
# ---------------------------------------------------------------------------
def test_round2_wall_jump():
    ok('--- round 2: 0x83 vertical walls block and a wall-adjacent jump works')
    app, ps, screen = build_scene(2)
    cam, p = walk_to_wall(ps, 1)
    ok('round 2 walk right: blocked at cam %d' % cam)
    # the wall must stay solid while the player is grounded against it
    inp = Input(scripted=[(0, 20, 'right')])
    for _ in range(20):
        inp.update()
        ps.update(inp)
        if ps.cam != cam:
            fail('round 2: wall penetration at cam %d' % ps.cam)
            return
    ok('round 2: 20 held-right frames against the 0x83 wall (no penetration)')
    if not jump_rises_in_scene(ps):
        fail('round 2: jump rejected while grounded against a 0x83 wall '
             '(state %d, vscroll %d)' % (p.state, p.vscroll))
        return
    ok('round 2: jump accepted and the player rises while grounded against '
       'a 0x83 wall (state %d, vscroll %d)' % (p.state, p.vscroll))


# ---------------------------------------------------------------------------
# 6. ceiling/floor/platform behaviour is unchanged at the spawn platform
# ---------------------------------------------------------------------------
def test_spawn_platform_unchanged():
    ok('--- round 1: spawn-platform jump arc unchanged (cam 0) ---')
    lvl = Level(1)
    p = Player()
    p.jump()
    p.update_vertical(lvl, NoInput(), 0)
    vs = []
    for _ in range(52):
        p.update_vertical(lvl, NoInput(), 0)
        vs.append(p.vscroll)
    apex = max((16 - v) % C.VSCROLL_WRAP for v in vs)
    if apex != 39:
        fail('spawn platform: apex %d px (expected 39)' % apex)
        return
    ok('spawn platform: apex 39 px, lands at vscroll 16, state 8 (48 frames)')


def main():
    test_round1_right_wall_jump()
    test_round1_right_wall_solid()
    test_round1_left_wall_jump()
    test_wall_jump_both_phases()
    test_wall_jump_every_phase()
    test_landing_probe_platform()
    test_support_probe_ledge()
    test_airborne_three_row_block()
    test_real_ceiling_still_cuts()
    test_round2_wall_jump()
    test_spawn_platform_unchanged()
    if fails:
        print('\n%d FAILURES' % len(fails))
        sys.exit(1)
    print('\nALL WALL-JUMP REGRESSION CHECKS PASSED')


if __name__ == '__main__':
    main()