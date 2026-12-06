#!/usr/bin/env python3
"""Player-vs-enemy contact (ROM sub_066B / 0x066B) regression tests.

Bug: a player jumping beneath a platform was killed by an enemy standing on
the platform above his head.  The engine's contact test was a centred box
(|dx| < 14 and |dy| < 22); the ROM's is a windowed test on the object's
shadow-SAT bytes:

    0x0671/0x0673  SAT X >= 0x73            (115)
    0x0674/0x0676  SAT X <  0x7D            (125)
    0x067C/0x067E  SAT Y <  0x63            (99)
    0x067F..0x0685 SAT Y + (ix+0x1C) >= 0x5F (95)

(ix+0x1C) is the object's BODY_H: 0x17 for the 16x24 walker, 0x10 for the
16x16 species, 0x0D for species 1, 0x09 for a shrunk body.

The paired COLLECT decision is a second, separate ROM window, sub_06FD
(0x06FD, called from the shrink handler 0x1DCD): SAT X in [0x75, 0x83) =
[117, 131), SAT Y < 0x6E = 110, SAT Y + (ix+0x1C) >= 0x5A = 90, with
(ix+0x1C) = 9 for the shrunk body (SHRINK_INIT 0x1DB5).

Because the object's own height is added to its TOP, an enemy standing on a
platform above the player's head can never reach the [95, 99) band: the head
probe (0x1ADC-0x1B0E, cell offset 0x5E = the row containing screen y 94)
stops the ascent with the platform's top row at screen 94 at the deepest, so
the enemy's bottom row is at most 93 < 95.  The fix therefore needs no
platform-occlusion rule at all - only the ROM's own geometry.

Covers:
  * the ROM window itself, on both 16x16 (BODY_H 0x10 / 0x0D) and 16x24
    (BODY_H 0x17) bodies, at every edge;
  * the real play scene: jump under a platform with a full-sized enemy on it
    -> no death (enemy on the left and on the right of the window, both
    facings, both shapes);
  * the real play scene: stand under the platform (no jump) -> no death;
  * a full-sized enemy dropping past the player's head from the platform
    above -> still kills once its body reaches the band (top contact);
  * a full-sized enemy on the player's own floor -> still kills (side);
  * a shrunk body overlapping the player -> collected, never lethal;
  * an eyeball bug overlapping the player -> harmless (ROM 0x2CF2..0x2E82
    never call 0x066B).

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_player_enemy_contact.py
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
import game.constants as C  # noqa: E402
from game.enemy import Enemy, hits_player, touches_player_collect  # noqa: E402
from scenes.play import PlayScene  # noqa: E402

FAILS = []


def ok(msg):
    print('  \u2713 ' + msg)


def fail(msg):
    print('  \u2717 ' + msg)
    FAILS.append(msg)


def check(cond, msg):
    (ok if cond else fail)(msg)


# ---------------------------------------------------------------------------
# 1. the ROM window itself (sub_066B)
# ---------------------------------------------------------------------------
def test_rom_window():
    print('\n1. sub_066B window (0x0671..0x0685)')

    # 16x24 walker: BODY_H = 0x17 (0x2155)
    bd = 0x17
    check(hits_player(0x78, 0x56, bd),
          '16x24 same level (SAT 120,86) -> HIT')
    check(hits_player(0x73, 95 - bd, bd),
          '16x24 X=0x73 (115), Y=BODY_H threshold -> HIT')
    check(not hits_player(0x72, 86, bd),
          '16x24 X=0x72 (114) -> no hit (0x0673 ret c)')
    check(not hits_player(0x7D, 86, bd),
          '16x24 X=0x7D (125) -> no hit (0x0676 ret nc)')
    check(not hits_player(0x78, 0x63, bd),
          '16x24 Y=0x63 (99) -> no hit (0x067E ret nc)')
    check(not hits_player(0x78, 94 - bd, bd),
          '16x24 Y+BODY_H=94 -> no hit (0x0685 ret c)')
    check(hits_player(0x78, 95 - bd, bd),
          '16x24 Y+BODY_H=95 -> hit')
    # the jump-under-platform geometry: the head probe leaves the enemy's
    # bottom row at <= 93, i.e. SAT Y = 93 - BODY_H = 70 for the walker
    check(not hits_player(0x78, 93 - bd, bd),
          '16x24 overhead (bottom row 93, the ceiling-stop maximum) -> no hit')

    # 16x16 species: BODY_H = 0x10 (0x2250/0x233F/0x2565/0x23E8)
    bd = 0x10
    check(hits_player(0x78, 0x56, bd), '16x16 same level -> HIT')
    check(not hits_player(0x78, 94 - bd, bd),
          '16x16 Y+BODY_H=94 -> no hit')
    check(hits_player(0x78, 95 - bd, bd), '16x16 Y+BODY_H=95 -> hit')
    check(not hits_player(0x78, 93 - bd, bd),
          '16x16 overhead (bottom row 93) -> no hit')

    # species 1 BODY_H = 0x0D (0x2BEE)
    check(hits_player(0x78, 95 - 0x0D, 0x0D), 'species 1 (0x0D) threshold -> hit')
    check(not hits_player(0x78, 94 - 0x0D, 0x0D),
          'species 1 (0x0D) one row short -> no hit')

    # vertical wrap: a SAT Y >= 0x63 (the enemy wrapped above the playfield)
    # can never kill, whatever its height
    for wrapped in (0x63, 0xC0, 0xD8, 0xDF):
        check(not hits_player(0x78, wrapped, 0x17),
              'wrapped SAT Y 0x%02X -> no hit' % wrapped)

    print('\n1b. sub_06FD collect window (0x0705..0x0719), shrunk BODY_H = 9')
    bd = 9                                    # ROM 0x1DB5
    check(touches_player_collect(0x78, 0x56, bd),
          'shrunk at the player\'s level (SAT 120,86) -> COLLECT')
    check(touches_player_collect(0x75, 0x6D, bd),
          'X=0x75 (117), Y=0x6D (109) -> COLLECT')
    check(not touches_player_collect(0x74, 0x56, bd),
          'X=0x74 (116) -> no collect (0x0707 ret c)')
    check(not touches_player_collect(0x83, 0x56, bd),
          'X=0x83 (131) -> no collect (0x070A ret nc)')
    check(not touches_player_collect(0x78, 0x6E, bd),
          'Y=0x6E (110) -> no collect (0x0712 ret nc)')
    check(not touches_player_collect(0x78, 0x59 - bd, bd),
          'Y+BODY_H=0x59 (89) -> no collect (0x0719 ret c)')
    check(touches_player_collect(0x78, 0x5A - bd, bd),
          'Y+BODY_H=0x5A (90) -> COLLECT')
    for wrapped in (0x6E, 0xC0, 0xD8, 0xDF):
        check(not touches_player_collect(0x78, wrapped, bd),
              'wrapped SAT Y 0x%02X -> no collect' % wrapped)
    # the jump-under-platform overhead case for a shrunk blob on row 11:
    # the ceiling stop leaves its SAT Y at 79, and 79 + 9 = 88 < 90
    check(not touches_player_collect(0x78, 79, bd),
          'shrunk overhead after the ceiling stop (SAT Y 79, +9 = 88) -> no collect')


# ---------------------------------------------------------------------------
# 2. the real play scene
# ---------------------------------------------------------------------------
def build_app():
    pygame.init()
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    return app


def setup_play(app, round_number=1):
    app.state.round = round_number
    app.set_scene('intro')
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    inp = Input(scripted=[(30, 34, 'start')])
    for _ in range(60):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == 'play':
            break
    return app.scenes['play'], screen


def place_enemy(ps, species, box_d, wx, wy, freeze=False):
    """Spawn a full-sized, active enemy at an exact world position.

    flags1 bit0 is set so the species handler skips its one-time init (the
    walker's 0x2155 ``Y -= 8``), which would otherwise move the fixture.
    ``freeze`` stubs the per-frame update so the enemy keeps the exact
    position the case wants (the walker otherwise steps 1 px/frame).
    """
    e = ps.enemies.spawn(etype=7, col=wx // C.TILE, row=wy // C.TILE,
                         variant=0, species=species)
    e.round = ps.state.round
    e.active = True
    e.state = Enemy.ALIVE
    e.flags1 = 0x01
    e.flags3 = 0
    # the skipped species init is what sets (ix+0x1C) in the ROM; replicate it
    e.body_h = box_d
    e.wx = float(wx)
    e.wy = float(wy)
    e.dir = 1
    e._vy_acc = 0
    e.airborne = False
    e.hatch_frame_pending = False
    e.pose = 0
    e.timer = 0
    e.anim = 0
    e._jump_row = 0
    e._jump_b = 0
    e._takeoff_y = 0
    e._sp4_timer_b = 0
    e._sp4_dy_8_8 = 0
    e._sp4_dx_8_8 = 0
    e.cam = ps.cam
    if freeze:
        e.update = lambda level: None
    return e


def poke_platform(ps, row, cols=range(12, 20)):
    """A solid platform row (0x83 = the platform brick; 0x80 would expand
    into the two rows below it, ROM 0x0BB1)."""
    for c in cols:
        ps.level.map[row][c] = 0x83
    ps.level.build_surface(ps.pal[0])


def run_frames(app, ps, screen, inp, frames, jump_at=None):
    """Drive the play scene; return True as soon as the player dies."""
    for f in range(frames):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if ps.mode == 'dying':
            return True
        if ps.mode != 'play':
            break
    return False


def test_scene_jump_under_platform():
    print('\n2. play scene: jump beneath a platform (both shapes, both sides)')
    # Round 1 (species 5, the 16x24 walker) and round 2 (species 1/6, 16x16).
    # The platform row sits just above the head, so the ascent's head probe
    # (0x5E -> the row containing screen y 94) stops the jump with the
    # platform's top row at screen 89..94 and the enemy's bottom row at 88..93
    # - two rows short of the ROM's 95 threshold.  The OLD centred box
    # (|dx| < 14, |dy| < 22) fired in most of these cases: that is the bug.
    # (row, species, BODY_H, sprite height, wx, old box fired?)
    cases = [
        (12, 5, 0x17, 24, 116, True),
        (12, 5, 0x17, 24, 120, True),
        (12, 5, 0x17, 24, 124, True),
        (11, 5, 0x17, 24, 116, False),   # walker's top lands 23 px above 86
        (11, 5, 0x17, 24, 124, False),
        (11, 6, 0x10, 16, 116, True),
        (11, 6, 0x10, 16, 124, True),
        (12, 6, 0x10, 16, 116, True),
        (12, 6, 0x10, 16, 124, True),
        (11, 1, 0x0D, 16, 116, True),
        (11, 1, 0x0D, 16, 124, True),
        (12, 1, 0x0D, 16, 116, True),
        (12, 1, 0x0D, 16, 124, True),
    ]
    for row, species, box_d, h, wx, old_fires in cases:
        app = build_app()
        ps, screen = setup_play(app, 1 if species == 5 else 2)
        poke_platform(ps, row)
        e = place_enemy(ps, species, box_d, wx, row * C.TILE - h, freeze=True)
        inp = Input(scripted=[(0, 3, 'a')])
        old_hit_frames = rom_hit_frames = 0
        died = False
        vscroll0 = ps.player.vscroll
        moved = False
        for f in range(40):
            inp.update()
            nxt = app.scene.update(inp)
            if nxt:
                app.set_scene(nxt)
            app.scene.draw(screen)
            if ps.player.vscroll != vscroll0:
                moved = True
            ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
            if abs(ex - ps.player.x) < 14 and abs(ey - ps.player.y) < 22:
                old_hit_frames += 1
            if hits_player(ex, ey, box_d):
                rom_hit_frames += 1
            if ps.mode == 'dying':
                died = True
                break
            if ps.mode != 'play':
                break
        ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
        label = ('rnd %d sp%d (BODY_H 0x%02X) row %d wx %d: enemy SAT (%d,%d), '
                 'old box %d f, ROM window %d f'
                 % (1 if species == 5 else 2, species, box_d, row, wx, ex, ey,
                    old_hit_frames, rom_hit_frames))
        if died:
            fail(label + ' -> the player DIED')
            continue
        if rom_hit_frames:
            fail(label + ' -> ROM window says HIT but the player lived')
            continue
        if not moved:
            fail(label + ' -> the jump never happened (no ceiling stop)')
            continue
        if old_fires and not old_hit_frames:
            fail(label + ' -> the old box never fired: not a regression case')
            continue
        ok(label + ' -> no death' + (' (the old box fired)' if old_fires
                                     else ' (old box never fired)'))
        pygame.quit()


def test_scene_stand_under_platform():
    print('\n3. play scene: standing beneath a platform (no jump)')
    for rnd, species, box_d, h in ((1, 5, 0x17, 24), (2, 6, 0x10, 16)):
        app = build_app()
        ps, screen = setup_play(app, rnd)
        poke_platform(ps, 11)
        e = place_enemy(ps, species, box_d, 120, 11 * C.TILE - h)
        inp = Input(scripted=[])
        died = run_frames(app, ps, screen, inp, 30)
        ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
        label = 'rnd %d sp%d standing under the platform (SAT %d,%d)' % (
            rnd, species, ex, ey)
        if died:
            fail(label + ' -> the player DIED')
        elif hits_player(ex, ey, box_d):
            fail(label + ' -> no death but the ROM window says HIT')
        else:
            ok(label + ' -> no death')
        pygame.quit()


def test_scene_legit_contacts():
    print('\n4. play scene: legitimate side / head-band contacts still kill')
    cases = [
        # (label, species, box_d, wx, wy, expect_death)
        ('16x24 side contact (same floor)', 5, 0x17, 120,
         C.VSCROLL_Y + 86, True),
        ('16x24 side contact at X=0x73', 5, 0x17, 115, C.VSCROLL_Y + 86, True),
        ('16x24 side contact at X=0x7C', 5, 0x17, 124, C.VSCROLL_Y + 86, True),
        ('16x24 just outside the X window (0x7D)', 5, 0x17, 125,
         C.VSCROLL_Y + 86, False),
        ('16x24 just outside the X window (0x72)', 5, 0x17, 114,
         C.VSCROLL_Y + 86, False),
        ('16x24 top contact (bottom row 95)', 5, 0x17, 120,
         C.VSCROLL_Y + 95 - 0x17, True),
        ('16x24 one row too high (bottom row 94)', 5, 0x17, 120,
         C.VSCROLL_Y + 94 - 0x17, False),
        ('16x16 side contact (same floor)', 6, 0x10, 120,
         C.VSCROLL_Y + 86, True),
        ('16x16 top contact (bottom row 95)', 6, 0x10, 120,
         C.VSCROLL_Y + 95 - 0x10, True),
        ('16x16 one row too high (bottom row 94)', 6, 0x10, 120,
         C.VSCROLL_Y + 94 - 0x10, False),
    ]
    for label, species, box_d, wx, wy, expect in cases:
        app = build_app()
        ps, screen = setup_play(app, 1 if species == 5 else 2)
        place_enemy(ps, species, box_d, wx, wy, freeze=True)
        inp = Input(scripted=[])
        died = run_frames(app, ps, screen, inp, 3)
        check(died == expect,
              '%s -> %s' % (label, 'died' if died else 'no death'))
        pygame.quit()


def test_scene_shrunk_and_eyeball():
    print('\n5. play scene: shrunk body is collected, eyeball is harmless')
    # A shrunk body (ROM state 0x0F, BODY_H 0x09 at 0x1DB5) overlapping the
    # player must be collected, never lethal.
    app = build_app()
    ps, screen = setup_play(app, 1)
    e = place_enemy(ps, 5, 0x17, 120, C.VSCROLL_Y + 86)
    e.state = Enemy.SHRUNK
    e.body_h = 0x09
    # seed the 8.8 shrink state so _update_shrunk probes at the right world
    # position (normally done by Enemy._begin_shrink / DiceMonster._begin_shrink)
    e._shrink_wx_8_8 = (int(e.wx) << 8) & 0xFFFF
    e._shrink_wy_8_8 = (int(e.wy) << 8) & 0xFFFF
    e._shrink_vx_8_8 = 0
    e._shrink_vy_acc = 0
    e._shrink_flags = 0x80 | (1 if e.dir > 0 else 0)
    inp = Input(scripted=[])
    died = run_frames(app, ps, screen, inp, 2)
    check(not died, 'shrunk body overlapping the player -> no death')
    check(e.state == Enemy.COLLECTED, 'shrunk body overlapping -> collected')
    pygame.quit()

    # ... and an eyeball bug is harmless even with a direct overlap
    # (measured: shoot3 f2196-2231, C016 stays 0x82).
    from game.dice import DiceMonster
    app = build_app()
    ps, screen = setup_play(app, 1)
    dm = ps.dice
    m = DiceMonster(dm.dice[0], dm, variant=0)
    ps.enemies.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 120.0, float(C.VSCROLL_Y + 86)
    dm.to_eyeball(m)
    inp = Input(scripted=[])
    died = run_frames(app, ps, screen, inp, 5)
    check(not died, 'eyeball bug overlapping the player -> no death (0x2CF2..)')
    pygame.quit()



# ---------------------------------------------------------------------------
def place_shrunk(ps, wx, wy, freeze=True):
    """A shrunk body (ROM state 0x0F, (ix+0x1C) = 9 per 0x1DB5) at wx/wy."""
    e = place_enemy(ps, 5, C.SHRUNK_BODY_D, wx, wy, freeze=freeze)
    e.state = Enemy.SHRUNK
    e.body_h = C.SHRUNK_BODY_D
    return e


def test_scene_collect_window():
    print('\n6. play scene: 0x06FD collect window (legit collect stays, '
          'overhead/wide-box collect goes)')
    # (a) legitimate collections at the player's level still happen
    for wx in (117, 120, 130):
        app = build_app()
        ps, screen = setup_play(app, 1)
        e = place_shrunk(ps, wx, C.VSCROLL_Y + 86)
        inp = Input(scripted=[])
        died = run_frames(app, ps, screen, inp, 3)
        ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
        check(not died and e.state == Enemy.COLLECTED,
              'shrunk at SAT X=%d (SAT %d,%d) -> collected, no death' % (wx, ex, ey))
        pygame.quit()

    # (b) horizontally outside the 0x06FD window: the old centred box
    # (|dx| < 14 -> X in [107,133]) collected these, the ROM does not
    for wx in (110, 131):
        app = build_app()
        ps, screen = setup_play(app, 1)
        e = place_shrunk(ps, wx, C.VSCROLL_Y + 86)
        inp = Input(scripted=[])
        run_frames(app, ps, screen, inp, 3)
        ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
        check(e.state != Enemy.COLLECTED,
              'shrunk at SAT X=%d (SAT %d,%d) -> NOT collected (0x0705/0x0708)'
              % (wx, ex, ey))
        pygame.quit()

    # (c) overhead: a shrunk blob standing on the platform above the head
    # while the player jumps under it.  Row 11 stops the ascent at
    # vscroll 1, leaving the blob at SAT Y 79 (79 + 9 = 88 < 0x5A); the old
    # box fired (|79-86| = 7 < 22) and collected it, the ROM does not.
    app = build_app()
    ps, screen = setup_play(app, 1)
    poke_platform(ps, 11)
    e = place_shrunk(ps, 120, 11 * C.TILE - 8)
    inp = Input(scripted=[(0, 3, 'a')])
    old_fired = collected = died = False
    vscroll0 = ps.player.vscroll
    moved = False
    for f in range(40):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if ps.player.vscroll != vscroll0:
            moved = True
        ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
        if abs(ex - ps.player.x) < 14 and abs(ey - ps.player.y) < 22:
            old_fired = True
        if e.state == Enemy.COLLECTED:
            collected = True
        if ps.mode == 'dying':
            died = True
            break
        if ps.mode != 'play':
            break
    ex, ey = e.screen_pos(ps.cam, ps.player.vscroll)
    check(moved, 'overhead shrunk blob: the jump happened (ceiling stop)')
    check(old_fired,
          'overhead shrunk blob: the OLD box fired (SAT %d,%d) - a real '
          'regression case' % (ex, ey))
    check(not collected and not died,
          'overhead shrunk blob at SAT (%d,%d): NOT collected, player alive '
          '(0x06FD: %d + 9 = %d < 0x5A)' % (ex, ey, ey, ey + 9))
    pygame.quit()

    # (d) the dice path: a shrunk DiceMonster overlapping the player is
    # collected through DiceManager.collect (ROM 0x1E84) and scores
    from game.dice import DiceMonster
    app = build_app()
    ps, screen = setup_play(app, 1)
    dm = ps.dice
    m = DiceMonster(dm.dice[0], dm, variant=0)
    ps.enemies.enemies.append(m)
    m.active = True
    m.state = Enemy.ALIVE
    m.wx, m.wy = 120.0, float(C.VSCROLL_Y + 86)
    m._begin_shrink(shot_dir=1)
    check(m.body_h == C.SHRUNK_BODY_D,
          'shrink init sets (ix+0x1C) = 9 (ROM 0x1DB5)')
    score0 = app.state.score
    inp = Input(scripted=[])
    died = run_frames(app, ps, screen, inp, 3)
    check(not died and m.state == Enemy.COLLECTED and app.state.score > score0,
          'shrunk die monster at SAT (120,86) -> collected via 0x1E84, +score, '
          'no death')
    pygame.quit()


# ---------------------------------------------------------------------------
def main():
    print('Player-vs-enemy contact (ROM sub_066B, 0x066B)')
    test_rom_window()
    test_scene_jump_under_platform()
    test_scene_stand_under_platform()
    test_scene_legit_contacts()
    test_scene_shrunk_and_eyeball()
    test_scene_collect_window()
    print('')
    if FAILS:
        print('%d FAILURE(S):' % len(FAILS))
        for f in FAILS:
            print('  - ' + f)
        return 1
    print('All player-enemy contact tests passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())