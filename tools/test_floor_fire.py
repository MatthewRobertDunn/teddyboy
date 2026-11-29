#!/usr/bin/env python3
"""Floor-fire / floor-collapse tests for the Teddy Boy SMS remake.

Every assertion below is derived from the frame-by-frame ROM trace in
/tmp/ff_run3 (a poke-assisted idle run that survives the round-1 enemies;
the poke zeroes the enemy object-state bytes, exactly like the invulnerable
player here).  Measured timeline:

    f436  entry countdown starts  (C070=1, C072=255)
    f691  idle / FIRE starts      (C070=2, C071=1, C072=0x12, C074=0xCA0E)
    f692  first fire tile drawn   (nametable tile 0x10F at cols 14,15,16)
    f811  idle expires            (C070=3, C071=0, C072=0)
    f812  first of 3 cells clear  (0xCA0E -> 0x00)
    f814  third cell clears, player enters FALL (C200=10)
    f825  player lands on the next platform (vscroll 48)

The fire art is the ROM's own nametable tiles 0x10E / 0x10F (red/yellow
puff), written by PLAYER_DRAW 0x303E with the tile value 0x0E/0x0F selected
by C072 bit 0.  They are already in assets/bg_patterns.json
(vram_tile_number 0x10E / 0x10F), so nothing is synthesised.

Scope note: the ROM's entry scan accepts 0x80-0x83 and its second fire (on
round 1 row 20) clears a 0x80 wall column through the wall-break path.  Per
the task's "walls immune / do not mutate 0x80-82" constraint the engine only
ignites the 0x83 platform under the feet; the wall-break case is deliberately
out of scope and is reported, not implemented.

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


class PressInput(FakeInput):
    """Fires a single button press on an exact frame number."""

    def __init__(self, button, at, held=()):
        super().__init__(held=held)
        self._button = button
        self._at = at
        self._n = 0

    def pressed(self, name):
        if name == self._button:
            self._n += 1
            return self._n == self._at
        return False


class HoldInput(FakeInput):
    """Holds a direction for a frame window."""

    def __init__(self, direction, start, end):
        super().__init__()
        self._d = direction
        self._s = start
        self._e = end
        self.frame = 0

    def down(self, name):
        return name == self._d and self._s <= self.frame < self._e


FAILS = []


def check(cond, msg):
    if cond:
        return True
    FAILS.append(msg)
    return False


# --------------------------------------------------------------- fakes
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


def _make_scene():
    """Real PlayScene on round 1 with the enemies neutralised.

    The ROM trace needed the same trick (poke the enemy object-state bytes to
    0) because the round-1 enemies kill a stationary player at ~f715, well
    before the 256-frame countdown completes.
    """
    import scenes.play as play_mod
    scene = play_mod.PlayScene(FakeApp())
    scene._load_round(1)
    scene.player.hurt = lambda: False       # invulnerable (poke equivalent)
    scene.dice.round_clear = lambda: False
    scene.enemies.round_clear = lambda: False
    return scene


# ------------------------------------------------------------- pure state
def test_state_machine_timing():
    """ENTRY = 256 f, FIRE = 120 f, COLLAPSE = 3 f (ROM 0x2FB9/0x302C/0x3065)."""
    ff = FloorFire()
    ff.start()
    check(ff.phase == ff.PHASE_ENTRY, 'start should arm the entry countdown')
    for frame in range(C.FLOOR_FIRE_ENTRY_FRAMES - 1):
        ff.update(False)
        if ff.phase != ff.PHASE_ENTRY:
            check(False, f'fire too early at entry frame {frame}')
            return
    check(ff.update(False) and ff.phase == ff.PHASE_FIRE,
          'ENTRY -> FIRE not reached after 256 frames')
    # the transition frame itself draws no tile (ROM f691 -> f692)
    check(ff.fire_tile() is None, 'transition frame must not draw a tile')
    fire_frames = 0
    while ff.phase == ff.PHASE_FIRE:
        fire_frames += 1
        ff.update(False)
    check(fire_frames == C.FLOOR_FIRE_IDLE_FRAMES,
          f'FIRE ran {fire_frames} frames, expected 120')
    check(ff.phase == ff.PHASE_COLLAPSE, 'FIRE did not advance to COLLAPSE')
    collapse_frames = 0
    while ff.phase == ff.PHASE_COLLAPSE:
        collapse_frames += 1
        ff.update(False)
    check(collapse_frames == C.FLOOR_FIRE_CELLS,
          f'COLLAPSE ran {collapse_frames} frames, expected 3')
    check(ff.phase == ff.PHASE_OFF, 'COLLAPSE did not finish')
    print('  OK ENTRY=256 FIRE=120 COLLAPSE=3 frames')


def test_c072_and_art():
    """C072 decrements every 7 frames and toggles tiles 0x10F/0x10E."""
    ff = FloorFire()
    ff.start()
    for _ in range(C.FLOOR_FIRE_ENTRY_FRAMES):
        ff.update(False)
    check(ff.phase == ff.PHASE_FIRE, 'not in FIRE phase')
    check(ff.fire_tile() is None, 'transition frame has no tile')
    seen = []
    while ff.phase == ff.PHASE_FIRE:
        ff.update(False)
        if ff.phase == ff.PHASE_FIRE:
            seen.append((ff.c072(), ff.fire_tile()))
    # c072 must go 17,17,17,17,17,17,17,16,... and the tile must follow bit 0
    first7 = seen[:7]
    check(all(c == 17 for c, _ in first7),
          f'first 7 fire frames should be c072=17, got {[c for c,_ in first7]}')
    check(all(t == 0x10F for _, t in first7),
          f'c072=17 must draw 0x10F, got {[hex(t) for _,t in first7]}')
    check(seen[7][0] == 16 and seen[7][1] == 0x10E,
          f'frame 8 should be c072=16 tile 0x10E, got {seen[7]}')
    # every value in the tile set is a ROM tile present in the atlas
    tiles = {t for _, t in seen}
    check(tiles == {0x10E, 0x10F}, f'unexpected fire tiles {tiles}')
    pal = atlas.gameplay_palette(Level(1).backdrop_color)[0]
    for t in (0x10E, 0x10F):
        surf = atlas.bg_tile(t, pal)
        # the art must not be the blank fallback (all backdrop colour)
        bg = surf.get_at((0, 0))[:3]
        check(any(surf.get_at((x, y))[:3] != bg
                  for y in range(8) for x in range(8)),
              f'tile 0x{t:03X} is blank in the atlas')
    print('  OK C072 7-frame cadence + ROM tiles 0x10E/0x10F present')


def test_walk_resets_entry():
    """A horizontal step restarts the 256-frame entry countdown (ROM 0x2FC0)."""
    ff = FloorFire()
    ff.start()
    for _ in range(200):
        ff.update(False)
    check(ff._entry_timer < C.FLOOR_FIRE_ENTRY_FRAMES, 'timer did not count')
    ff.update(True)
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES,
          f'walk did not reset the timer ({ff._entry_timer})')
    check(ff.phase == ff.PHASE_ENTRY, 'walk must not start the fire')
    print('  OK walking restarts the 256-frame entry countdown')


def test_wrap_and_cells():
    """FloorFire col/row wrap and the 3-cell span."""
    ff = FloorFire()
    ff.start()
    ff.set_cell(C.MAP_COLS + 3, C.MAP_ROWS + 7)
    check(ff.col == 3, f'col wrap failed: {ff.col}')
    check(ff.row == 7, f'row wrap failed: {ff.row}')
    ff.set_cell(C.MAP_COLS - 1, 0)
    check(ff.cells() == [(C.MAP_COLS - 1, 0), (0, 0), (1, 0)],
          f'cell span/wrap wrong: {ff.cells()}')
    print('  OK 3-cell span and torus wrap')


# ----------------------------------------------------------- scene tests
def _run_to_fire(scene, limit=400):
    """Run a PlayScene until the fire starts; return the frame number."""
    ff = scene.floor_fire
    inp = FakeInput()
    for frame in range(1, limit):
        scene.update(inp)
        if ff.phase == ff.PHASE_FIRE:
            return frame
    return None


def test_playscene_full_cycle():
    """Real PlayScene: 256 f idle -> fire -> 120 f -> collapse -> real fall."""
    scene = _make_scene()
    ff = scene.floor_fire
    p = scene.player
    inp = FakeInput()
    fire_frame = collapse_frame = fall_frame = land_frame = None
    prev = ff.phase
    for frame in range(1, 700):
        scene.update(inp)
        if ff.phase != prev:
            if ff.phase == ff.PHASE_FIRE and fire_frame is None:
                fire_frame = frame
            if ff.phase == ff.PHASE_COLLAPSE and collapse_frame is None:
                collapse_frame = frame
            prev = ff.phase
        if fall_frame is None and p.state == p.STATE_FALL:
            fall_frame = frame
        if fall_frame is not None and p.state == p.STATE_GROUNDED:
            land_frame = frame
            break
    check(fire_frame == C.FLOOR_FIRE_ENTRY_FRAMES + 1,
          f'fire at f{fire_frame}, expected f{C.FLOOR_FIRE_ENTRY_FRAMES + 1}')
    check(collapse_frame == fire_frame + C.FLOOR_FIRE_IDLE_FRAMES,
          f'collapse at f{collapse_frame}, expected '
          f'f{fire_frame + C.FLOOR_FIRE_IDLE_FRAMES}')
    check(fall_frame is not None, 'player never entered FALL')
    check(land_frame is not None, 'player never landed')
    check(land_frame - fall_frame <= 15,
          f'fall lasted {land_frame - fall_frame} frames (expected ~11)')
    print(f'  OK fire f{fire_frame} -> collapse f{collapse_frame} -> '
          f'fall f{fall_frame} -> land f{land_frame}')


def test_playscene_fire_cells_and_walls():
    """The collapse clears exactly the 3 0x83 cells; 0x80 walls are immune."""
    scene = _make_scene()
    ff = scene.floor_fire
    before = [row[:] for row in scene.level.map]
    fire_frame = _run_to_fire(scene)
    check(fire_frame is not None, 'fire never started')
    if fire_frame is None:
        return
    col, row = ff.col, ff.row
    # run through the collapse
    inp = FakeInput()
    for _ in range(C.FLOOR_FIRE_IDLE_FRAMES + 10):
        scene.update(inp)
    cells = [(col + i) % C.MAP_COLS for i in range(C.FLOOR_FIRE_CELLS)]
    # the three fire cells were 0x83 and are now 0x00
    for c in cells:
        check(before[row][c] == 0x83,
              f'fire cell ({c},{row}) was 0x{before[row][c]:02X}, not 0x83')
        check(scene.level.tile(c, row) == 0x00,
              f'fire cell ({c},{row}) not cleared')
    # no OTHER map cell changed, and the hit counters / block bytes are intact
    diffs = [(r, c, before[r][c], scene.level.map[r][c])
             for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if before[r][c] != scene.level.map[r][c]]
    check(len(diffs) == C.FLOOR_FIRE_CELLS,
          f'{len(diffs)} cells changed, expected 3: {diffs}')
    # every 0x80 wall in the map is untouched
    walls_before = sum(1 for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
                       if before[r][c] == 0x80)
    walls_after = sum(1 for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
                      if scene.level.map[r][c] == 0x80)
    check(walls_before == walls_after,
          f'wall count changed {walls_before} -> {walls_after}')
    check(all(scene.level.hits[r][c] == 0
              for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)),
          'wall hit counters changed')
    print('  OK exactly 3 platform cells cleared, walls/counters untouched')


def test_fire_art_on_surface():
    """The fire is painted onto level_surface at the 3 world cells with the
    ROM tile, and removed again by the collapse."""
    scene = _make_scene()
    ff = scene.floor_fire
    fire_frame = _run_to_fire(scene)
    check(fire_frame is not None, 'fire never started')
    if fire_frame is None:
        return
    col, row = ff.col, ff.row
    pal = scene.pal[0]
    # let the first animated tile be painted
    inp = FakeInput()
    scene.update(inp)
    tile = ff.fire_tile()
    check(tile in (0x10E, 0x10F), f'unexpected fire tile {tile}')
    art = atlas.bg_tile(tile, pal)
    ok = True
    for i in range(C.FLOOR_FIRE_CELLS):
        c = (col + i) % C.MAP_COLS
        for y in range(8):
            for x in range(8):
                if (scene.level_surface.get_at((c * 8 + x, row * 8 + y))[:3]
                        != art.get_at((x, y))[:3]):
                    ok = False
    check(ok, 'level_surface does not show the ROM fire tile at the cells')
    # after the collapse the surface shows the cleared map (no fire left):
    # no cell may still match the fire tile on all 64 pixels
    for _ in range(C.FLOOR_FIRE_IDLE_FRAMES + 10):
        scene.update(inp)
    for i in range(C.FLOOR_FIRE_CELLS):
        c = (col + i) % C.MAP_COLS
        same = all(
            scene.level_surface.get_at((c * 8 + x, row * 8 + y))[:3]
            == art.get_at((x, y))[:3]
            for y in range(8) for x in range(8))
        check(not same, f'fire art still painted at cell ({c},{row})')
    print('  OK fire art painted at the 3 cells and removed on collapse')


def test_walking_no_trigger():
    """While the camera is actually moving the countdown stays reset (ROM
    0x2FC0-0x2FCC).  Round 1 has a wall that stops the walk at cam 109, after
    which the ROM countdown resumes - so the assertion is scoped to the
    moving frames, exactly like the ROM."""
    scene = _make_scene()
    ff = scene.floor_fire
    inp = HoldInput('right', 1, 200)
    moved = 0
    for frame in range(1, 200):
        inp.frame = frame
        cam0 = scene.cam
        scene.update(inp)
        if scene.cam != cam0:
            moved += 1
            if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
                check(False, f'fire started while the camera moved at f{frame}')
                return
    check(moved > 40, f'walk barely moved the camera ({moved} frames)')
    print(f'  OK no fire over {moved} moving-camera frames')


def test_jumping_no_trigger():
    """A jump restarts the entry countdown (task: jumping no trigger)."""
    scene = _make_scene()
    ff = scene.floor_fire
    # run 200 frames of the countdown, then jump
    inp = FakeInput()
    for _ in range(200):
        scene.update(inp)
    check(ff.phase == ff.PHASE_ENTRY, 'not in entry phase before jump')
    # jump: 'a' is the engine's jump button (rising edge)
    jump_inp = PressInput('a', 1)
    scene.update(jump_inp)
    check(scene.player.state == scene.player.STATE_JUMP,
          f'jump did not start (state={scene.player.state})')
    # the floor fire must be disarmed while airborne
    check(ff.phase in (ff.PHASE_OFF, ff.PHASE_ENTRY),
          f'fire kept running during the jump (phase={ff.phase})')
    # stay airborne/land and verify the fire does not trigger before a fresh
    # 256-frame countdown
    for frame in range(1, C.FLOOR_FIRE_ENTRY_FRAMES - 10):
        scene.update(FakeInput())
        if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
            check(False, f'fire triggered {frame} frames after the jump')
            return
    print('  OK jump restarts the countdown (no fire before a fresh 256 f)')


def test_damage_resets():
    """Death stops the floor fire (the round/scene resets)."""
    scene = _make_scene()
    ff = scene.floor_fire
    inp = FakeInput()
    for _ in range(100):
        scene.update(inp)
    check(ff.phase == ff.PHASE_ENTRY, 'not in entry phase')
    scene.player.hurt = lambda: True
    scene._die()
    check(scene.mode == 'dying', 'death did not switch mode')
    # the floor fire is not advanced while dying
    phase_before = ff.phase
    for _ in range(5):
        scene.update(inp)
    check(ff.phase == phase_before,
          'floor fire advanced while dying')
    print('  OK death stops the floor fire')


def test_scene_reset():
    """Reloading the round clears the floor fire and restores the platform."""
    scene = _make_scene()
    ff = scene.floor_fire
    _run_to_fire(scene)
    check(ff.active, 'fire should be active')
    scene._load_round(1)
    check(not ff.active, 'round reload did not reset the floor fire')
    # the platform under the spawn point is back to 0x83
    check(scene.level.tile(15, 16) == 0x83,
          'round reload did not restore the platform')
    print('  OK round reload resets the floor fire')


def main():
    pygame.init()
    print('Floor-fire tests:')
    test_state_machine_timing()
    test_c072_and_art()
    test_walk_resets_entry()
    test_wrap_and_cells()
    test_playscene_full_cycle()
    test_playscene_fire_cells_and_walls()
    test_fire_art_on_surface()
    test_walking_no_trigger()
    test_jumping_no_trigger()
    test_damage_resets()
    test_scene_reset()
    if FAILS:
        print(f'\n{len(FAILS)} FAILURES:')
        for f in FAILS:
            print('  -', f)
        return 1
    print('\nAll floor-fire tests passed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
