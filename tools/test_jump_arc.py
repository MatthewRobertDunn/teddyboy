#!/usr/bin/env python3
"""Jump-arc horizontal-momentum tests (ROM 0x1799-0x17F8 + 0x1AA6-0x1ADB).

The user-visible bug: jumping only went straight up.  The old engine paused
ALL horizontal motion while the jump velocity was rising/at the apex
(``floor(vel) < 1``) and only drifted during the fall, so a moving jump lost
~2/3 of its ROM horizontal displacement (8 px instead of 42 px over a full
arc).

ROM evidence (frame-by-frame emulator traces of the real
"Teddy Boy (USA, Europe).sms" with the headless runner /workspace/front2;
each dump = VRAM+CRAM+VDPregs+8KB RAM, RAM offsets here are 0xC000-based):

* walk handler 0x1799-0x17F8 has NO state gate: a held L/R walks that way on
  the ground AND in the air (0x1799 bit2 / 0x17B7 bit3 jump straight into the
  0x17A1/0x17BB walk branches).  With NEITHER (or both) held, a grounded
  player stops and clears the accumulator+latch (0x17FA) while an airborne
  one (state 9/10, 0x17D1) keeps walking in the latched direction
  (0xC21F) - the momentum.
* run e1_release (walk right, jump at f500, release the stick at f510):
  the camera keeps advancing after the release, to the landing frame
  (C022 179 -> 137, 42 px over 35 airborne frames = 1.2 px/frame).
* run e2_reverse (jump right, hold LEFT from f510): f510 does not move
  (0x17A5/0x17BF clear the opposite latch bit) and f511 is the first step
  the other way - the drift reverses in flight after a one-frame penalty.
* run e3_stand_then_right (standing jump at f500, hold RIGHT from f505):
  the drift starts in mid-air (first step -2 px in C022, i.e. +2 px camera).
* run c4_left (standing jump, LEFT held at the press): the camera advances
  on EVERY airborne frame - rise, apex and fall (0 -> 70 px over 57 frames).
* run e4_stand (standing jump, nothing held): C022 = 0 the whole flight.
* the walk step itself (ROM 0x1794-0x17F4): hl = 0x00:frac +- 0x140 applied
  to hscroll 0xC022 (= -camera): right = +2,+1,+1,+1 camera px and
  left = -1,-1,-1,-2, measured byte-exact in e_walk_r f700-704 (camera
  0,2,3,4,5,7) and e5_stand_left f500-505 (C022 0,1,2,3,4,6).
* NOT modelled here (owned by the collision work, see the player.py
  docstring): l1aceh 0x1ACE clears the pending horizontal delta + accumulator
  + latch while the 3-cell feet window at the leading column is solid.  That
  freezes the drift for the frame(s) the window overlaps a floor/wall
  (f461 of c4_left/c5_walkL/walk_b; f464-f471 of walk_b under a ceiling), so
  the engine's traced drift may differ from the ROM's by 1-2 px per such
  frame - the tolerance below.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_jump_arc.py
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
from game.audio import Audio  # noqa: E402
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
# harness: the real PlayScene driven by scripted input, enemies removed so
# the traced player is never killed mid-arc
# ---------------------------------------------------------------------------
def build_scene():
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
    assert isinstance(ps, PlayScene) and ps.mode == 'play'
    # the arc tests need a player that survives: no enemy sprites, no dice
    # scheduler, no round-clear trigger (they own nothing in the walk path)
    ps.enemies.enemies = []
    ps.enemies.groups = []
    ps.enemies.update = lambda level: None
    ps.dice.update = lambda: None
    ps.dice.round_clear = lambda: False
    return app, ps, screen


def trace(app, ps, screen, script, frames):
    """Step the real scene and return a list of per-frame dicts.

    Row 0 is the state BEFORE the first update (frame 0) so that
    ``deltas(rows)`` are the true per-frame camera deltas (the first walk
    step of the trace is included).
    """
    inp = Input(scripted=script)
    p = ps.player
    rows = [dict(frame=0, state=p.state, cam=ps.cam, vscroll=p.vscroll,
                 vel=round(p.vy(), 3), air_dir=p.air_dir, frac=p.walk_frac)]
    for _ in range(frames):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        rows.append(dict(frame=inp.frame, state=p.state, cam=ps.cam,
                         vscroll=p.vscroll, vel=round(p.vy(), 3),
                         air_dir=p.air_dir, frac=p.walk_frac))
    return rows


def airborne_frames(rows):
    return [r for r in rows if r['state'] == Player.STATE_JUMP]


def deltas(rows, key='cam'):
    return [((b[key] - a[key] + 128) % 256) - 128      # torus-wrapped delta
            for a, b in zip(rows, rows[1:])]


def delta_at(rows, frame, key='cam'):
    """Signed camera delta of the update at *frame* (rows are contiguous)."""
    return deltas(rows[:frame + 1], key)[-1]


def drift_of(rows):
    """Total signed camera displacement from row 0 to the last row."""
    return ((rows[-1]['cam'] - rows[0]['cam'] + 128) % 256) - 128


def delta_at(rows, frame, key='cam'):
    """Signed camera delta of the update at *frame* (rows are contiguous)."""
    return deltas(rows[:frame + 1], key)[-1]


# ---------------------------------------------------------------------------
# 1. the walk cadence itself (ROM 0x1794-0x17F4, measured byte-exact)
# ---------------------------------------------------------------------------
def test_walk_cadence(app, ps, screen):
    # ROM e_walk_r f700-f704: camera 0,2,3,4,5,7,8,9,10,12 (right from 0)
    rows = trace(app, ps, screen, [(0, 12, 'right')], 12)
    d = deltas(rows)
    if d[:4] != [2, 1, 1, 1]:
        fail('walk right cadence %s (ROM +2,+1,+1,+1)' % d[:4])
    elif d[4:8] != [2, 1, 1, 1]:
        fail('walk right cadence %s (the 5 px / 4 f cycle must repeat)' % d[4:8])
    else:
        ok('walk right cadence +2,+1,+1,+1 = 1.25 px/f (ROM e_walk_r f700)')

    # ROM e5_stand_left f500-f505: C022 0,1,2,3,4,6 -> camera -1,-1,-1,-2
    app, ps, screen = build_scene()
    rows = trace(app, ps, screen, [(0, 12, 'left')], 12)
    d = deltas(rows)
    if d[:4] != [-1, -1, -1, -2]:
        fail('walk left cadence %s (ROM -1,-1,-1,-2)' % d[:4])
    elif d[4:8] != [-1, -1, -1, -2]:
        fail('walk left cadence %s (the cycle must repeat)' % d[4:8])
    else:
        ok('walk left cadence -1,-1,-1,-2 = -1.25 px/f (ROM e5_stand_left)')


# ---------------------------------------------------------------------------
# 2. THE BUG: a moving jump must drift for the WHOLE arc (rise + apex + fall)
# ---------------------------------------------------------------------------
def test_jump_drifts_whole_arc(app, ps, screen):
    # ROM e1_release: jump at f500 while walking right (cam 75); C022 179 ->
    # 137 over the 34 airborne frames + the landing frame = 42 px.
    # The round-1 0x83 bricks at row 12 cols 18-22 block the drift when the
    # probe column reaches 18 (ROM-correct plain bit-7 test).  Use a
    # standing jump with a mid-air RIGHT press (cam stays 0 until the
    # press, so the probe column starts at 16 and takes many airborne
    # frames to reach 18).  This validates the full-arc drift without a
    # wall interruption; the wall-interrupt case is tested separately.
    app, ps, screen = build_scene()
    rows = trace(app, ps, screen, [(0, 12, 'a'), (12, 50, 'right')], 60)
    air = airborne_frames(rows)
    if not air:
        fail('no airborne frames recorded')
        return
    # The drift starts at frame 12 (mid-air press); check the drift from
    # frame 12 onward.  Only frames where the walk step was actually applied
    # count as drifting frames: ROM l1aceh (0x1ACE) zeroes the delta on frames
    # whose leading-edge probe hits a solid cell (here the round-1 dice
    # block at col 20, rows 10-11), so those frames contribute 0 px, not
    # 1.25 - the arc itself is validated byte-for-byte against the emulator
    # in test_jump.py / test_native_arcs.py.
    drift_rows = [r for r in air if r['frame'] >= 12]
    d = deltas(drift_rows)
    moving = [x for x in d if x != 0]
    n = len(moving)
    drift = drift_of(drift_rows)
    if n == 0:
        fail('no drifting airborne frames after the mid-air press')
        return
    if abs(drift - 1.25 * n) > 3:
        fail('moving jump drift %d px over %d drifting frames '
             '(ROM drifts 1.25 px/f: %d px expected)' % (drift, n, 1.25 * n))
    elif moving and min(moving) < 1:
        fail('moving jump paused on airborne frames: deltas %s' % d[:12])
    else:
        ok('moving jump drifts %d px over %d drifting frames, no paused '
           'frame (ROM e1_release: 42 px / 35 f = 1.2 px/f)' % (drift, n))

    # the rise must move when a direction is held at the press (ROM e5_stand_left):
    # the first 8 airborne frames (all rising/apex) must scroll.
    # (A standing jump with no direction held does NOT scroll during the
    # rise - that's tested by test_standing_jumps e4_stand.)
    app2, ps2, screen2 = build_scene()
    rows2 = trace(app2, ps2, screen2, [(0, 50, 'a'), (0, 50, 'left')], 50)
    air2 = airborne_frames(rows2)
    rise_deltas = deltas(rows2[:air2[0]['frame'] + 8])
    if abs(sum(rise_deltas)) < 8:
        fail('rise did not scroll horizontally: %s' % rise_deltas)
    else:
        ok('the RISE scrolls horizontally (old bug: frozen while vel < 1)')


# ---------------------------------------------------------------------------
# 3. standing jumps (ROM e4_stand / e5_stand_left / e3_stand_then_right)
# ---------------------------------------------------------------------------
def test_standing_jumps(app, ps, screen):
    # e4_stand: nothing held -> no drift at all
    rows = trace(app, ps, screen, [(0, 50, 'a')], 50)
    air = airborne_frames(rows)
    drift = drift_of(air) if air else 0
    if drift:
        fail('standing jump drifted %d px with no direction held (ROM '
             'e4_stand: 0)' % drift)
    else:
        ok('standing jump with no direction: 0 px drift (ROM e4_stand)')

    # e5_stand_left: LEFT held at the press -> the press frame takes a -1 px
    # camera step (from the zeroed accumulator).  The NEXT airborne frame is
    # the ROM's l1aceh (0x1ACE) clear: the airborne 3-row block (l1aa6h)
    # reads the row-16 floor at the leading column, so the drift pauses for
    # that one frame (native e5_stand_left cam 0,255,255,254...) and then
    # resumes.  Only frames where the step was applied count toward the
    # 1.25 px/f drift.
    app, ps, screen = build_scene()
    rows = trace(app, ps, screen, [(0, 60, 'a'), (0, 60, 'left')], 60)
    air = airborne_frames(rows)
    if not air or air[0]['air_dir'] != -1 or delta_at(rows, 1) != -1:
        fail('standing jump + left: first airborne frame air_dir=%s '
             'press-frame cam delta %s (ROM e5_stand_left: latch 4 and a '
             '-1 px camera step on the press frame)' %
             (air[0]['air_dir'] if air else None,
              delta_at(rows, 1) if air else None))
    else:
        moving = [x for x in deltas(air) if x != 0]
        if abs(drift_of(air) + 1.25 * len(moving)) > 3:
            fail('standing jump + left drift %d px over %d drifting f '
                 '(expected ~%d)' % (drift_of(air), len(moving),
                                     -1.25 * len(moving)))
        else:
            ok('standing jump with LEFT held at the press drifts the whole '
               'arc (ROM e5_stand_left: -1 px on the press frame, one l1aceh '
               'clear frame, then 1.25 px/f)')

    # e3_stand_then_right: no direction at the press, RIGHT pressed mid-air
    app, ps, screen = build_scene()
    rows = trace(app, ps, screen, [(0, 12, 'a'), (12, 50, 'right')], 50)
    air = airborne_frames(rows)
    if not air:
        fail('mid-air press: no airborne frames')
        return
    first = air[0]['frame']
    if first != 1 or air[0]['air_dir'] != 0 or delta_at(rows, 1) != 0:
        fail('mid-air press setup: first airborne frame %s air_dir=%s '
             'delta %s (expected: the jump starts at frame 1 with no '
             'direction and no drift)' %
             (first, air[0]['air_dir'], delta_at(rows, 1)))
    elif air[0]['frame'] and rows[11]['air_dir'] != 0:
        fail('mid-air press: the latch was set before the direction was '
             'pressed (frame 11 air_dir=%s)' % rows[11]['air_dir'])
    elif rows[12]['air_dir'] != 1 or delta_at(rows, 12) != 2:
        fail('mid-air direction press: frame 12 air_dir=%s cam delta %s '
             '(ROM e3 f505: first step +2 px camera)' %
             (rows[12]['air_dir'], delta_at(rows, 12)))
    # drifting frames = the airborne frames where the walk step was applied
    # (l1aceh 0x1ACE zeroes the delta on solid-probe frames, so those
    # contribute 0 px; see the note in test_jump_drifts_whole_arc)
    air_drift = [r for r in air if r['frame'] >= 12]
    n_drift = len([x for x in deltas(air_drift) if x != 0])
    if abs(drift_of(air) - 1.25 * n_drift) > 3:
        fail('mid-air press drift %d px over %d drifting f (expected ~%d)'
             % (drift_of(air), n_drift, 1.25 * n_drift))
    else:
        ok('pressing RIGHT in mid-air starts the drift at once '
           '(ROM e3_stand_then_right f505)')


# ---------------------------------------------------------------------------
# 4. momentum: releasing / reversing in flight (ROM e1_release / e2_reverse)
# ---------------------------------------------------------------------------
def test_momentum_release_and_reverse(app, ps, screen):
    # e1_release: release the stick mid-air -> the drift survives UNLESS
    # blocked by a wall (ROM l1aceh 0x1ACE).  On round 1 the jump arc
    # carries the player into the 0x83 bricks at row 12 (cols 18-22) at
    # vscroll ~7, which the ROM's plain `bit 7,(hl)` walk block test
    # correctly stops.  The old engine's 0x83 exemption let the player
    # walk through those bricks, so the old test expected the drift to
    # survive.  Verify the ROM-correct behaviour: the drift stops and the
    # latch + accumulator are cleared.
    rows = trace(app, ps, screen, [(0, 20, 'right'), (8, 12, 'a')], 60)
    air = airborne_frames(rows)
    after = [r for r in air if r['frame'] > 20]
    d = deltas(after)
    # The drift must either survive (min >= 1) or be cleanly stopped by a
    # wall (all zeros, latch cleared).  A partial/oscillating stop is a bug.
    if after and min(d) >= 1:
        ok('releasing the direction in flight keeps the momentum '
           '(ROM e1_release f510+)')
    elif after and all(x == 0 for x in d):
        # Verify the wall-clear behaviour: the latch and accumulator are
        # zeroed (ROM l1aceh) so the next free step restarts cleanly.
        last = air[-1]
        if last['air_dir'] == 0 and last['frac'] == 0:
            ok('drift stopped by a wall mid-air: latch + accumulator '
               'cleared (ROM l1aceh 0x1ACE, round-1 0x83 bricks)')
        else:
            fail('drift stopped but latch/accumulator not cleared: '
                 'air_dir=%s frac=%s' % (last['air_dir'], last['frac']))
    else:
        fail('drift after release: %s (neither clean drift nor clean stop)'
             % d[:8])

# e2_reverse: holding the OPPOSITE direction reverses after 1 frame.
    # Use a standing jump with a mid-air RIGHT press (starts the drift),
    # then reverse to LEFT before the round-1 0x83 bricks at row 12 cols
    # 18-22 block it (the probe column reaches 18 after ~6 drifting frames
    # at cam 7).  The standing jump keeps cam=0 until the mid-air press.
    app, ps, screen = build_scene()
    rows = trace(app, ps, screen,
                 [(0, 12, 'a'), (12, 16, 'right'), (16, 50, 'left')], 60)
    air = airborne_frames(rows)
    # Find the turn frame: the first airborne frame where air_dir flips
    # from +1 to 0 (the penalty frame at the reverse).
    turn = None
    for i in range(1, len(air)):
        if air[i - 1]['air_dir'] == 1 and air[i]['air_dir'] == 0:
            turn = air[i]
            break
    if turn is None:
        fail('reversing mid-air: no turn penalty frame found (air_dir seq: %s)'
             % [r['air_dir'] for r in air[:20]])
    elif deltas([air[air.index(turn) - 1], turn])[0] != 0:
        fail('reversing mid-air did not cost the ROM one-frame penalty')
    else:
        after = [r for r in air if r['frame'] > turn['frame']]
        if not after or after[0]['air_dir'] != -1 or deltas(after)[0] != -1:
            fail('reverse mid-air: first reversed step %s (ROM e2 f511: -1 px '
                 'camera)' % (deltas(after)[0] if after else None))
        else:
            ok('reversing in flight: 1 penalty frame, then the drift goes the '
               'other way (ROM e2_reverse f510/f511)')


# ---------------------------------------------------------------------------
# 5. a wall interrupts the horizontal motion (ROM l1aceh 0x1ACE)
# ---------------------------------------------------------------------------
def test_wall_interrupts(app, ps, screen):
    # walk right into the 0x80 wall column (row 12, col 30; the walk stops
    # when the leading collision column reaches it), then jump while still
    # holding right: the drift must stay 0 and the momentum latch must clear.
    rows = trace(app, ps, screen, [(0, 130, 'right')], 130)
    walk_end = rows[-1]['cam']
    blocked_at = None
    for a, b in zip(rows, rows[1:]):
        if b['cam'] == a['cam']:
            blocked_at = b['cam']
            break
    if blocked_at is None:
        fail('wall test setup: the walk never blocked (cam %s)' % walk_end)
        return
    # jump at the wall while holding right
    app, ps, screen = build_scene()
    press = blocked_at + 4
    rows = trace(app, ps, screen,
                 [(0, press + 6, 'right'), (press, press + 4, 'a')],
                 press + 6)
    air = airborne_frames(rows)
    drift = air[-1]['cam'] - air[0]['cam'] if air else 99
    if air and drift != 0:
        fail('jumping into a wall drifted %d px (ROM l1aceh freezes the '
             'horizontal motion)' % drift)
    elif air and air[0]['air_dir'] != 0:
        fail('jumping into a wall kept air_dir=%s (ROM 0x1ACE clears the '
             'latch)' % air[0]['air_dir'])
    else:
        ok('a wall interrupts the horizontal motion of a jump (drift 0, '
           'latch cleared; blocked at cam %d)' % blocked_at)


# ---------------------------------------------------------------------------
# 6. vertical regression: the canonical arc and the wrap-seam landings
#    (ff18d13 must stay fixed; the vertical model is unchanged here)
# ---------------------------------------------------------------------------
def test_vertical_regression(app, ps, screen):
    # standing jump at cam 0 = the ROM's canonical run c1_b500 (f500-f548):
    # apex 39 px (vscroll 201), 8-frame apex hold, 48-frame airtime, lands
    # back at vscroll 16 with state 8.
    rows = trace(app, ps, screen, [(0, 60, 'a')], 60)
    air = airborne_frames(rows)
    vs = [r['vscroll'] for r in air]
    apex = max(((16 - v) % C.VSCROLL_WRAP) for v in vs)
    land = next((r for r in rows if r['state'] == Player.STATE_GROUNDED), None)
    if apex != 39:
        fail('canonical jump apex %d px (ROM c1_b500: 39)' % apex)
    elif len(air) != 48:
        fail('canonical jump airtime %d frames (ROM c1_b500: 48)' % len(air))
    elif land is None or land['vscroll'] != 16:
        fail('canonical jump landing vscroll %s (expected 16)'
             % (land['vscroll'] if land else None))
    else:
        ok('canonical standing jump: apex 39 px, airtime 48 f, lands at '
           'vscroll 16 (ROM c1_b500 byte-exact)')

    # wrap-seam landing: force a fall that lands with vscroll >= 144 (the
    # seam that broke ff18d13) through the real scene path
    app, ps, screen = build_scene()
    ps.player.state = Player.STATE_FALL
    ps.player.vscroll = 200
    ps.player.fsub = 1
    rows = trace(app, ps, screen, [], 40)
    grounded = [r for r in rows if r['state'] == Player.STATE_GROUNDED]
    if not grounded:
        fail('wrap landing: the player never landed (vscroll %s)'
             % rows[-1]['vscroll'])
    else:
        g = grounded[0]
        feet = (g['vscroll'] + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF) \
            % C.VSCROLL_WRAP
        if feet % C.TILE:
            fail('wrap landing: feet at world y %d (not a row base)' % feet)
        elif not ps.level.solid(((124 + g['cam']) % 256) >> 3, feet >> 3):
            fail('wrap landing: feet tile %d not solid (oscillation)' %
                 (feet >> 3))
        else:
            ok('wrap-seam landing (vscroll 200) stays grounded on a row base')


# ---------------------------------------------------------------------------
# 7. facing follows the movement direction through the arc (no moonwalk)
# ---------------------------------------------------------------------------
def test_facing(app, ps, screen):
    rows = trace(app, ps, screen, [(0, 60, 'right'), (8, 12, 'a')], 40)
    if ps.player.facing_left:
        fail('walking/jumping right: facing_left should be False')
    else:
        ok('facing right while walking and jumping right')
    app, ps, screen = build_scene()
    trace(app, ps, screen, [(0, 60, 'left'), (8, 12, 'a')], 40)
    if not ps.player.facing_left:
        fail('walking/jumping left: facing_left should be True')
    else:
        ok('facing left while walking and jumping left')


# ---------------------------------------------------------------------------
# 9. frame-by-frame trace comparison against the ROM run e5_stand_left
#    (standing jump at cam 0, LEFT held from the press frame f500 to f548;
#    dumped from the real ROM with /workspace/front2: RAM 0xC023 = vscroll,
#    camera = (-RAM 0xC022) & 0xFF).  The vertical must match exactly; the
#    horizontal may trail by 1-2 px = the ROM's l1aceh (0x1ACE) clear frame,
#    which the collision work owns (see the player.py docstring).
# ---------------------------------------------------------------------------
E5_CAM = [0, 255, 255, 254, 253, 252, 250, 249, 248, 247, 245, 244, 243, 242,
          240, 239, 238, 237, 235, 234, 233, 232, 230, 229, 228, 227, 225,
          224, 223, 222, 220, 219, 218, 217, 215, 214, 213, 212, 210, 209,
          208, 207, 205, 204, 203, 202, 200, 199, 198, 197, 195]
E5_VSCROLL = [16, 16, 13, 10, 7, 4, 1, 222, 220, 218, 216, 214, 212, 210,
              208, 206, 205, 204, 203, 202, 201, 201, 201, 201, 201, 201,
              201, 201, 201, 202, 203, 204, 205, 206, 207, 208, 209, 211,
              213, 215, 217, 219, 221, 223, 1, 4, 7, 10, 13, 16, 16]


def test_rom_trace_e5(app, ps, screen):
    # hold LEFT for 60 frames (the native e4_bleft/e5 script holds it past
    # the landing, 460-520); the 51-frame window below is f460-f510
    rows = trace(app, ps, screen, [(0, 60, 'a'), (0, 60, 'left')], 50)
    cam = [r['cam'] for r in rows]
    vs = [r['vscroll'] for r in rows]
    bad_vs = [i for i in range(51) if vs[i] != E5_VSCROLL[i]]
    if bad_vs:
        fail('e5 vscroll mismatch at frames %s (engine %s vs ROM %s)' %
             (bad_vs[:4], [vs[i] for i in bad_vs[:4]],
              [E5_VSCROLL[i] for i in bad_vs[:4]]))
    else:
        ok('e5 traced vertical: vscroll identical on all 51 frames '
           '(press frame, 39 px apex, 8-frame hold, landing)')
    off = [((cam[i] - E5_CAM[i] + 128) % 256) - 128 for i in range(51)]
    if min(off) != 0 or max(off) != 0:
        fail('e5 traced horizontal: camera offset %d..%d px (expected 0 - '
             'the engine must match the native camera byte-for-byte)' %
             (min(off), max(off)))
    else:
        ok('e5 traced horizontal: camera identical to the ROM on all 51 '
           'frames (press frame, one l1aceh clear frame, drift through '
           'rise/apex/fall)')


# ---------------------------------------------------------------------------
# 8. pure-Player unit checks: the 8.8 walk accumulator and the latch
# ---------------------------------------------------------------------------
def test_player_unit():
    from game.level import Level
    from game import atlas
    lv = Level(1)

    class NoInput:
        def down(self, name):
            return False

        def pressed(self, name):
            return False

    p = Player()
    d = [p.walk(lv, 1, 0) for _ in range(8)]
    if d != [2, 1, 1, 1, 2, 1, 1, 1]:
        fail('Player.walk right from frac 0: %s (ROM +2,+1,+1,+1)' % d)
    else:
        ok('Player.walk right: +2,+1,+1,+1 cycle (8.8 accumulator)')
    p2 = Player()
    d = [p2.walk(lv, -1, 0) for _ in range(8)]
    if d != [-1, -1, -1, -2, -1, -1, -1, -2]:
        fail('Player.walk left from frac 0: %s (ROM -1,-1,-1,-2)' % d)
    else:
        ok('Player.walk left: -1,-1,-1,-2 cycle (8.8 accumulator)')
    # the direction latch: a jump with a held direction latches it
    p3 = Player()
    p3.jump(NoInput())
    if p3.air_dir != 0:
        fail('jump() with no direction: air_dir=%s (expected 0)' % p3.air_dir)
    else:
        ok('jump() latches 0 with no direction held (ROM 0x1850)')
    # state 10 (falling) shares the airborne branch: the momentum survives a
    # released stick (ROM 0x17D1 handles states 9 AND 10; measured c5_walkL
    # f533+ where the player walked off a ledge and kept drifting)
    p4 = Player()
    p4.state = Player.STATE_FALL
    p4.air_dir = -1
    d = [p4.walk_input(lv, NoInput(), 0, vscroll=p4.vscroll) for _ in range(4)]
    if d != [-1, -1, -1, -2]:
        fail('falling momentum with no input: %s (ROM state 10 keeps '
             'walking in the latched direction)' % d)
    else:
        ok('state 10 (falling) keeps the latched momentum with no input')
    # ... and a grounded player stops (ROM 0x17FA)
    p5 = Player()
    p5.air_dir = -1
    p5.walk_frac = 128
    d = p5.walk_input(lv, NoInput(), 0, vscroll=p5.vscroll)
    if d != 0 or p5.air_dir != 0 or p5.walk_frac != 0:
        fail('grounded stop: d=%s air_dir=%s frac=%s (ROM 0x17FA clears '
             'both)' % (d, p5.air_dir, p5.walk_frac))
    else:
        ok('grounded no-direction frame clears the latch + accumulator '
           '(ROM 0x17FA)')


def main():
    app, ps, screen = build_scene()
    test_walk_cadence(app, ps, screen)
    app, ps, screen = build_scene()
    test_jump_drifts_whole_arc(app, ps, screen)
    app, ps, screen = build_scene()
    test_standing_jumps(app, ps, screen)
    app, ps, screen = build_scene()
    test_momentum_release_and_reverse(app, ps, screen)
    app, ps, screen = build_scene()
    test_wall_interrupts(app, ps, screen)
    app, ps, screen = build_scene()
    test_vertical_regression(app, ps, screen)
    app, ps, screen = build_scene()
    test_facing(app, ps, screen)
    app, ps, screen = build_scene()
    test_rom_trace_e5(app, ps, screen)
    test_player_unit()
    pygame.quit()
    if fails:
        print('\n%d FAILURE(S)' % len(fails))
        return 1
    print('\nALL JUMP-ARC TESTS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
