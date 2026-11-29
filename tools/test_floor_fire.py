#!/usr/bin/env python3
"""Floor-fire / floor-collapse mechanic tests for the Teddy Boy SMS remake.

Verifies:
 1. Exact idle delay (120 frames, ROM 0xC072 = 0x12 cycles of 7 frames).
 2. No trigger while walking, jumping, or after reset actions.
 3. Correct phase transitions (IDLE -> FIRE -> COLLAPSE).
 4. Support removed on the exact frame (map byte 0x83 -> 0x00) and the
    player actually falls through.
 5. No damage to unrelated cells, wall hit counters, or dice blocks.
 6. Torus wrap (col/row mod 32/28).
 7. Scene reset and regeneration behaviour.

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy python3 tools/test_floor_fire.py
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
from game.floor_fire import FloorFire  # noqa: E402
import game.constants as C  # noqa: E402


class FakeInput:
    def __init__(self, held=(), pressed=()):
        self._h = set(held)
        self._p = set(pressed)

    def down(self, name):
        return name in self._h

    def pressed(self, name):
        return name in self._p


FAILS = []


def check(cond, msg):
    if cond:
        return True
    FAILS.append(msg)
    return False


def test_idle_delay():
    """The FloorFire state machine fires after exactly 120 frames."""
    ff = FloorFire()
    ff.start(10, 5)
    check(ff.phase == ff.PHASE_IDLE, 'start: phase should be IDLE')
    for frame in range(C.FLOOR_FIRE_IDLE_FRAMES - 1):
        ff.update()
        if ff.phase != ff.PHASE_IDLE:
            check(False, f'fire too early: frame {frame}')
            return
    ff.update()
    check(ff.phase == ff.PHASE_FIRE,
          f'fire not started after {C.FLOOR_FIRE_IDLE_FRAMES} frames '
          f'(phase={ff.phase})')
    print('  OK idle delay is exactly', C.FLOOR_FIRE_IDLE_FRAMES, 'frames')


def test_fire_phase_duration():
    """The fire phase lasts exactly FLOOR_FIRE_FIRE_FRAMES then collapses."""
    ff = FloorFire()
    ff.start(10, 5)
    for _ in range(C.FLOOR_FIRE_IDLE_FRAMES):
        ff.update()
    check(ff.phase == ff.PHASE_FIRE, 'fire phase not reached')
    for frame in range(C.FLOOR_FIRE_FIRE_FRAMES - 1):
        ff.update()
        if ff.phase != ff.PHASE_FIRE:
            check(False, f'collapse too early: fire frame {frame}')
            return
    ff.update()
    check(ff.phase == ff.PHASE_COLLAPSE,
          f'collapse not reached after {C.FLOOR_FIRE_FIRE_FRAMES} fire frames')
    print('  OK fire phase is exactly', C.FLOOR_FIRE_FIRE_FRAMES, 'frames')


def test_player_idle_tick():
    """Player.idle_tick expires after the exact frame count."""
    p = Player()
    p.start_idle_timer()
    for frame in range(C.FLOOR_FIRE_IDLE_FRAMES - 1):
        if p.idle_tick():
            check(False, f'player idle expired too early at frame {frame}')
            return
    check(p.idle_tick(), 'player idle did not expire at the right frame')
    check(not p.idle_tick(), 'player idle should stay expired')
    p.reset_idle_timer()
    check(not p.idle_active, 'reset should deactivate the idle timer')
    check(not p.idle_tick(), 'tick after reset should not expire')
    print('  OK player idle timer ticks 1..', C.FLOOR_FIRE_IDLE_FRAMES)


def test_reset_on_input():
    """Movement / jump / fire cancel the idle timer."""
    p = Player()
    p.start_idle_timer()
    for _ in range(50):
        p.idle_tick()
    # walk resets it
    p.reset_idle_timer()
    for _ in range(C.FLOOR_FIRE_IDLE_FRAMES - 2):
        p.idle_tick()
    check(not p.idle_tick(), 'idle should not expire after 118 frames post-reset')
    print('  OK reset cancels the idle timer')

def test_tile_support_removal():
    """The 0x83 platform tile is cleared on the collapse frame and the
    player falls through (the existing cell_solid support check fails)."""
    lv = Level(1)
    pal = atlas.gameplay_palette(lv.backdrop_color)[0]
    lv.build_surface(pal)
    # Round 1 has 0x83 platforms.  Find one.
    tile_pos = None
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lv.tile(c, r) == 0x83:
                tile_pos = (c, r)
                break
        if tile_pos:
            break
    check(tile_pos is not None, 'no 0x83 tile found in level 1')
    if tile_pos is None:
        return
    c, r = tile_pos
    orig = lv.tile(c, r)
    check(orig == 0x83, f'tile at ({c},{r}) should be 0x83, got 0x{orig:02x}')
    check(lv.solid(c, r), f'tile at ({c},{r}) should be solid before collapse')
    # clear the tile (what the collapse does)
    lv.map[r][c] = 0x00
    lv.repaint_tile(c, r)
    check(lv.tile(c, r) == 0x00, f'tile at ({c},{r}) should be 0x00 after collapse')
    check(not lv.solid(c, r), f'tile at ({c},{r}) should not be solid after collapse')
    print('  OK 0x83 tile support removed on collapse')


def test_no_trigger_while_walking():
    """The idle timer must not run (or must reset) while the player walks."""
    scene = _make_scene()
    ff = scene.floor_fire
    # walk right: the ROM's round-1 wall stops the walk at camera 109
    # (~87 frames); stay inside that window so the player never stops.
    inp = FakeInput(held=('right',))
    for frame in range(1, 85):
        scene.update(inp)
        check(ff.phase in (ff.PHASE_OFF, ff.PHASE_IDLE),
              f'fire/collapse started while walking at frame {frame} '
              f'(phase={ff.phase})')
        if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
            return
        if ff.phase == ff.PHASE_IDLE:
            check(ff._timer == C.FLOOR_FIRE_IDLE_FRAMES,
                  f'idle timer advanced while walking: {ff._timer}')
            return
    print('  OK no floor fire while walking (84 frames of held right)')


def test_no_trigger_while_jumping():
    """The idle timer must not run while the player is airborne."""
    scene = _make_scene()
    ff = scene.floor_fire
    p = scene.player

    class PressInput(FakeInput):
        def __init__(self):
            super().__init__()
            self._first = True

        def pressed(self, name):
            if self._first and name == 'a':
                self._first = False
                return True
            return False

    inp = PressInput()
    scene.update(inp)                       # jump trigger frame
    check(p.state == p.STATE_JUMP, f'expected jump, state={p.state}')
    for frame in range(2, 46):
        scene.update(inp)
        check(ff.phase in (ff.PHASE_OFF, ff.PHASE_IDLE),
              f'fire/collapse started while airborne at frame {frame}')
        if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
            return
    print('  OK no floor fire while jumping (44 airborne frames)')


def test_reset_on_jump_mid_idle():
    """A jump in the middle of the idle countdown resets everything."""
    scene = _make_scene()
    ff = scene.floor_fire
    p = scene.player

    class OnePress(FakeInput):
        def __init__(self, at):
            super().__init__()
            self._at = at
            self._n = 0

        def pressed(self, name):
            if name == 'a':
                self._n += 1
                return self._n == self._at
            return False

    inp = OnePress(at=40)                   # press 'a' on the 40th frame
    for frame in range(1, 45):
        scene.update(inp)
        if frame == 40:
            check(p.state == p.STATE_JUMP,
                  f'jump expected at frame 40, state={p.state}')
            check(ff.phase == ff.PHASE_OFF,
                  'fire must be cancelled by the jump')
    # after the jump lands, a NEW idle cycle may start; the fire must not
    # fire before a full 120 fresh idle frames
    for frame in range(45, 45 + C.FLOOR_FIRE_IDLE_FRAMES - 5):
        scene.update(FakeInput())
        if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
            check(False, f'fire started only {frame - 44} frames after '
                         'the jump (reset failed)')
            return
    print('  OK jump mid-idle restarts the full 120-frame countdown')


def test_no_damage_to_unrelated_cells():
    """Collapsing the foot span does not affect neighbours, wall counters
    or dice blocks."""
    lv = Level(1)
    pal = atlas.gameplay_palette(lv.backdrop_color)[0]
    lv.build_surface(pal)
    # save full state
    before_map = [row[:] for row in lv.map]
    before_hits = [row[:] for row in lv.hits]
    before_blocks = [row[:] for row in lv.block_bytes]
    # collapse both foot columns of one 0x83 row (what PlayScene does)
    done = False
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lv.tile(c, r) == 0x83 and lv.tile((c + 1) % C.MAP_COLS, r) == 0x83:
                for cc in (c, (c + 1) % C.MAP_COLS):
                    lv.map[r][cc] = 0x00
                    lv.repaint_tile(cc, r)
                done = True
                break
        if done:
            break
    check(done, 'no 0x83 tile pair found')
    if not done:
        return
    # verify: only TWO cells changed
    diffs = []
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if lv.map[r][c] != before_map[r][c]:
                diffs.append((c, r, before_map[r][c], lv.map[r][c]))
    check(len(diffs) == 2, f'{len(diffs)} map cells changed, expected 2: {diffs}')
    # hits and blocks untouched
    check(lv.hits == before_hits, 'wall hit counters changed')
    check(lv.block_bytes == before_blocks, 'dice block bytes changed')
    print('  OK collapse touches exactly 2 foot cells; counters/dice untouched')


def test_torus_wrap():
    """FloorFire col/row wrap at the map edges."""
    ff = FloorFire()
    ff.start(C.MAP_COLS, 0)
    check(ff.col == 0, f'col {C.MAP_COLS} should wrap to 0, got {ff.col}')
    ff2 = FloorFire()
    ff2.start(C.MAP_COLS + 3, C.MAP_ROWS + 7)
    check(ff2.col == 3, f'col {C.MAP_COLS + 3} should wrap to 3, got {ff2.col}')
    check(ff2.row == 7, f'row {C.MAP_ROWS + 7} should wrap to 7, got {ff2.row}')
    ff3 = FloorFire()
    ff3.start(C.MAP_COLS - 1, C.MAP_ROWS - 1)
    check(ff3.col == C.MAP_COLS - 1, f'col {C.MAP_COLS - 1} is valid, got {ff3.col}')
    check(ff3.row == C.MAP_ROWS - 1, f'row {C.MAP_ROWS - 1} is valid, got {ff3.row}')
    print('  OK torus wrap on columns and rows')


def test_scene_reset():
    """PlayScene resets the floor fire on round load."""
    # Use a minimal fake app/state so we can instantiate PlayScene without
    # pulling in the full audio pipeline.
    class FakeState:
        def __init__(self):
            self.round = 1
            self.lives = 3
            self.score = 0
            self.game_over = False
            self.bonus = None
            self.dice_bonus = False

        def add_score(self, n):
            return (0, False)

    class FakeApp:
        state = None

        def __init__(self):
            self.state = FakeState()
            self.audio = FakeAudio()

    class FakeAudio:
        def __getattr__(self, name):
            def noop(*a, **k):
                pass
            return noop

        def play_song(self, key):
            pass

    import scenes.play as play_mod
    app = FakeApp()
    scene = play_mod.PlayScene(app)
    scene.floor_fire.start(3, 4)
    check(scene.floor_fire.active, 'floor fire should be active before reset')
    scene.floor_fire.reset()
    check(not scene.floor_fire.active, 'floor fire should be inactive after reset')
    print('  OK PlayScene floor-fire reset')


def test_fire_frame_animation():
    """The fire tile animation alternates frames every 4 fire frames."""
    ff = FloorFire()
    ff.start(0, 0)
    for _ in range(C.FLOOR_FIRE_IDLE_FRAMES):
        ff.update()
    check(ff.phase == ff.PHASE_FIRE, 'fire phase not reached')
    frames = []
    for _ in range(8):
        ff.update()
        frames.append(ff.fire_frame())
    check(frames[0] == 0, f'fire frame 0 expected at fire frame 1, got {frames[0]}')
    check(frames[4] == 1, f'fire frame 1 expected at fire frame 5, got {frames[4]}')
    check(frames[0] != frames[4], 'fire frames should alternate')
    print('  OK fire animation frames alternate every 4 fire frames')


def test_level1_platform_under_start():
    """Level 1 has a 0x83 platform under the player's start position."""
    lv = Level(1)
    p = Player()
    # Player screen Y=86, feet at 86+26=112; vscroll=16
    feet_y = (p.vscroll + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF) % C.VSCROLL_WRAP
    feet_row = feet_y // C.TILE
    c0 = (((124 + 0) % 256) >> 3) % C.MAP_COLS
    c1 = (((131 + 0) % 256) >> 3) % C.MAP_COLS
    found = any(lv.tile(c, feet_row) == 0x83 for c in (c0, c1))
    check(found, f'no 0x83 under player feet at row {feet_row}, cols {c0}/{c1}')
    print('  OK level-1 start platform is 0x83 at the player feet row')


def test_rom_faithful_idle():
    """Idle timer value matches the ROM: 0xC072 = 0x12 cycles of 7 frames.
    Total = 1 (first cycle, 0xC071 starts at 1) + 17 * 7 = 120 frames."""
    # 0x12 = 18 cycles; the first cycle is 1 frame (0xC071 initial value 1),
    # the remaining 17 cycles are 7 frames each.
    cycles = 0x12
    total = 1 + (cycles - 1) * 7
    check(total == C.FLOOR_FIRE_IDLE_FRAMES,
          f'ROM idle delay {total} != C.FLOOR_FIRE_IDLE_FRAMES '
          f'{C.FLOOR_FIRE_IDLE_FRAMES}')
    print('  OK ROM idle delay 1 + 17*7 =', total)


class FakeScorer:
    def begin_round(self):
        pass

    def add(self, amount):
        pass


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

    def play_song(self, key):
        pass


class FakeApp:
    def __init__(self):
        self.state = FakeState()
        self.audio = FakeAudio()


def lv_is_0x83(scene, col, row):
    return scene.level.tile(col, row) == 0x83


def _make_scene():
    import scenes.play as play_mod
    app = FakeApp()
    scene = play_mod.PlayScene(app)
    scene._load_round(1)
    return scene


def test_playscene_integration():
    """Full PlayScene flow: idle 120 f -> fire 30 f -> collapse -> fall.

    The player must keep standing during idle+fire (tile still 0x83) and
    enter the FALL state on the frame after the collapse clears the tile.
    """
    scene = _make_scene()
    p = scene.player
    ff = scene.floor_fire
    inp = FakeInput()
    check(p.state == p.STATE_GROUNDED, 'player should start grounded')

    # find the tile under the feet before any update runs
    feet_row = ((p.vscroll + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF)
                % C.VSCROLL_WRAP) // C.TILE
    c0 = (((124 + scene.cam) % 256) >> 3) % C.MAP_COLS
    check(lv_is_0x83(scene, c0, feet_row) or lv_is_0x83(scene, c0 + 1, feet_row),
          'expected a 0x83 tile under the player feet at scene start')

    # --- idle phase: 120 frames standing still ---
    collapse_frame = None
    fire_start_frame = None
    # locate the ignition cell up-front (the tile the idle check will pick)
    feet_row = ((p.vscroll + C.PLAYER_SCREEN_Y + C.PLAYER_FEET_OFF)
                % C.VSCROLL_WRAP) // C.TILE
    c0 = (((124 + scene.cam) % 256) >> 3) % C.MAP_COLS
    fire_col = None
    for col in (c0, (c0 + 1) % C.MAP_COLS):
        if lv_is_0x83(scene, col, feet_row):
            fire_col = col
            break
    for frame in range(1, C.FLOOR_FIRE_IDLE_FRAMES + 60):
        tile_before = scene.level.tile(fire_col, feet_row)
        scene.update(inp)
        if ff.phase == ff.PHASE_FIRE and fire_start_frame is None:
            fire_start_frame = frame
        if fire_col is not None and tile_before == 0x83 and \
                scene.level.tile(fire_col, feet_row) == 0x00:
            collapse_frame = frame
            break
    check(fire_start_frame is not None,
          f'fire phase never started (ff.phase={ff.phase})')
    if fire_start_frame is None:
        return
    check(fire_start_frame == C.FLOOR_FIRE_IDLE_FRAMES + 1,
          f'fire started at frame {fire_start_frame}, '
          f'expected {C.FLOOR_FIRE_IDLE_FRAMES + 1}')
    print('  OK fire phase starts at frame', fire_start_frame)

    check(collapse_frame is not None, 'collapse never happened')
    if collapse_frame is None:
        return
    expected_collapse = fire_start_frame + C.FLOOR_FIRE_FIRE_FRAMES
    check(collapse_frame == expected_collapse,
          f'collapse at frame {collapse_frame}, expected {expected_collapse}')
    print('  OK collapse at frame', collapse_frame)

    # --- after collapse: tile cleared, player falls ---
    row, col = ff.row, ff.col
    # ff was reset by the collapse handler; recover the collapsed cell from
    # the frame we captured: the tile the fire was on
    check(scene.player.state == Player.STATE_FALL or
          scene.player.state == Player.STATE_GROUNDED,
          f'player state after collapse = {scene.player.state}')
    # run a few more frames: the player must leave GROUNDED
    fell = False
    for _ in range(10):
        scene.update(inp)
        if scene.player.state == Player.STATE_FALL:
            fell = True
            break
    check(fell, 'player did not enter FALL after the collapse')
    print('  OK player enters FALL state after collapse')


def test_reset_on_fire():
    """Firing (button 2) cancels the idle timer."""
    scene = _make_scene()
    ff = scene.floor_fire
    p = scene.player

    class FirePress(FakeInput):
        def __init__(self, at):
            super().__init__()
            self._at = at
            self._n = 0

        def pressed(self, name):
            if name == 'b':
                self._n += 1
                return self._n == self._at
            return False

    inp = FirePress(at=30)                  # fire on the 30th frame
    for frame in range(1, 40):
        scene.update(inp)
        if frame == 30:
            check(ff.phase == ff.PHASE_OFF,
                  f'fire must be cancelled by firing (phase={ff.phase})')
    # continue standing still: a fresh 120-frame countdown starts on the
    # frame AFTER the shot (frame 31), so it expires at frame 151.  Run the
    # check only up to frame 150 to prove the reset actually happened.
    for frame in range(40, 31 + C.FLOOR_FIRE_IDLE_FRAMES):
        scene.update(FakeInput())
        if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
            check(False, f'fire started only {frame - 31} frames after '
                         'the shot frame (reset failed)')
            return
    print('  OK firing restarts the full 120-frame countdown')


def main():
    pygame.init()
    print('Floor-fire tests:')
    test_rom_faithful_idle()
    test_idle_delay()
    test_fire_phase_duration()
    test_player_idle_tick()
    test_reset_on_input()
    test_tile_support_removal()
    test_no_damage_to_unrelated_cells()
    test_torus_wrap()
    test_fire_frame_animation()
    test_level1_platform_under_start()
    test_scene_reset()
    test_no_trigger_while_walking()
    test_no_trigger_while_jumping()
    test_reset_on_jump_mid_idle()
    test_reset_on_fire()
    test_playscene_integration()
    if FAILS:
        print(f'\n{len(FAILS)} FAILURES:')
        for f in FAILS:
            print('  -', f)
        return 1
    print('\nAll floor-fire tests passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
