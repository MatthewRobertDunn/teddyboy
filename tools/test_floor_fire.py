#!/usr/bin/env python3
"""Floor-fire / floor-collapse tests for the Teddy Boy SMS remake.

Every assertion is derived from the ROM disassembly (analysis/disasm/
teddyboy.asm, routines 0x2FA7/0x2FB9/0x302C/0x303E/0x3065/0x3074/0x30B2/
0x30CB/0x0C82/0x0D2B) and from the frame-by-frame emulator traces in
/tmp/ff_run3 (idle, 1500 frames), /tmp/ff_fire and /tmp/ff_jump2 (standing
jump held f501-f547) and /tmp/ff_jump and /tmp/ff_fire2 (shot at f500-f506).
The runs poke the enemy object-state bytes to 0, exactly like the invulnerable
player here, because round-1 enemies kill a stationary player at ~f715.

Measured ROM timeline (/tmp/ff_run3); engine frame = ROM frame - 435:

    f436  entry countdown starts   (C070=1, C072=255)
    f691  idle / FIRE starts       (C070=2, C071=1, C072=0x12, C074=0xCA0E)
    f692  first fire tile drawn    (nametable 0x10F at row 16 cols 14,15,16)
    f804  last fire tile drawn     (C072=1 -> 0x10F)
    f811  idle expires             (C070=3, C071=0, C072=0 - no tile drawn)
    f812  first of 3 cells cleared (0xCA0E 0x83 -> 0x00, sub_30CB 2x2)
    f814  third cell cleared, player enters FALL
    f825  player lands on the row-20 0x80 wall top (vscroll 16 -> 48)
    f1071 second fire starts       (C074=0xCA8E = row 20 col 14, all 0x80)
    f1191 second idle expires
    f1192 second collapse starts   (0xCA8E -> 0x00 + 3-cell wall clear)
    f1194 the row-20 wall column is gone

The fire art is the ROM's own nametable tiles 0x10E / 0x10F (red/yellow
puff), written by PLAYER_DRAW 0x303E with the tile value 0x0E/0x0F selected
by C072 bit 0.  They are already in assets/bg_patterns.json
(vram_tile_number 0x10E / 0x10F), so nothing is synthesised.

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

# engine frame == ROM frame - ROM_OFFSET (the ROM's round-1 entry countdown
# starts at f436; the engine's frame 1 is the first countdown frame)
ROM_OFFSET = 435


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


def _make_scene(round_number=1):
    """Real PlayScene with the enemies neutralised.

    The ROM traces needed the same trick (poke the enemy object-state bytes
    to 0) because the round-1 enemies kill a stationary player at ~f715,
    well before the 256-frame countdown completes.
    """
    import scenes.play as play_mod
    scene = play_mod.PlayScene(FakeApp())
    scene._load_round(round_number)
    scene.player.hurt = lambda: False       # invulnerable (poke equivalent)
    scene.dice.round_clear = lambda: False
    scene.enemies.round_clear = lambda: False
    return scene


def _run(scene, frames, inp=None):
    inp = inp or FakeInput()
    for _ in range(frames):
        scene.update(inp)


def _cells(scene, rows, cols=range(12, 19)):
    """(map byte, rendered tile & 0xFF) for a slice of the playfield."""
    lv = scene.level
    return {r: [(lv.map[r][c], lv.cell_tile(c, r) & 0xFF) for c in cols]
            for r in rows}


# ------------------------------------------------------------- pure state
def test_state_machine_timing():
    """ENTRY = 256 f, FIRE = 120 f (17 draws), COLLAPSE = 3 clears + 1 tick.

    ROM 0x2FB9 (C072 255 -> 0), 0x302C (C072 0x12, 7-frame cycle), 0x3065
    (C071 1,2,3 clear; 4 returns to state 1)."""
    ff = FloorFire()
    ff.start()
    check(ff.phase == ff.PHASE_ENTRY, 'start should arm the entry countdown')
    events = [ff.update(0) for _ in range(C.FLOOR_FIRE_ENTRY_FRAMES)]
    check(events[:-1] == [ff.EV_NONE] * (C.FLOOR_FIRE_ENTRY_FRAMES - 1),
          'the entry countdown must do nothing before it expires')
    check(events[-1] == ff.EV_SCAN,
          f'entry must expire on frame 256 with a scan, got {events[-1]}')
    check(ff.phase == ff.PHASE_ENTRY,
          'the scan event must not change the phase by itself')
    ff.set_cell(14, 16)
    check(ff.phase == ff.PHASE_FIRE, 'set_cell must enter the FIRE phase')
    check(ff.fire_tile() is None, 'transition frame must not draw a tile')
    draws = 0
    fire_frames = 0
    while ff.phase == ff.PHASE_FIRE:
        fire_frames += 1
        if ff.update(0) == ff.EV_TILE:
            draws += 1
    check(fire_frames == C.FLOOR_FIRE_IDLE_FRAMES,
          f'FIRE ran {fire_frames} frames, expected 120')
    check(draws == 17, f'FIRE drew {draws} times, expected 17 (1 + 7*16)')
    check(ff.phase == ff.PHASE_COLLAPSE, 'FIRE did not advance to COLLAPSE')
    clears = []
    done = 0
    while ff.phase == ff.PHASE_COLLAPSE:
        ev = ff.update(0)
        if ev == ff.EV_CLEAR:
            clears.append(ff.collapse_cell())
        elif ev == ff.EV_DONE:
            done += 1
        else:
            check(False, f'unexpected collapse event {ev!r}')
            return
    check(clears == [(14, 16), (15, 16), (16, 16)],
          f'collapse cleared {clears}, expected the 3 fire cells in order')
    check(done == 1, 'the collapse must end with one return tick (C071 = 4)')
    check(ff.phase == ff.PHASE_ENTRY,
          'the collapse must return to the entry countdown (ROM 0x306E)')
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES,
          'the new countdown must be a full 256 frames')
    print('  OK ENTRY=256 FIRE=120 (17 draws) COLLAPSE=3 cells -> ENTRY')


def test_c072_and_art():
    """C072 decrements every 7 frames and toggles tiles 0x10F/0x10E."""
    ff = FloorFire()
    ff.start()
    for _ in range(C.FLOOR_FIRE_ENTRY_FRAMES):
        ff.update(0)
    ff.set_cell(14, 16)
    check(ff.fire_tile() is None, 'transition frame has no tile')
    seen = []
    while ff.phase == ff.PHASE_FIRE:
        ff.update(0)
        if ff.phase == ff.PHASE_FIRE:
            seen.append((ff.c072(), ff.fire_tile()))
    first7 = seen[:7]
    check(all(c == 17 for c, _ in first7),
          f'first 7 fire frames should be c072=17, got {[c for c, _ in first7]}')
    check(all(t == 0x10F for _, t in first7),
          f'c072=17 must draw 0x10F, got {[hex(t) for _, t in first7]}')
    check(seen[7][0] == 16 and seen[7][1] == 0x10E,
          f'frame 8 should be c072=16 tile 0x10E, got {seen[7]}')
    check(seen[-1][0] == 1 and seen[-1][1] == 0x10F,
          f'the last fire frame must be c072=1/0x10F, got {seen[-1]}')
    tiles = {t for _, t in seen}
    check(tiles == {0x10E, 0x10F}, f'unexpected fire tiles {tiles}')
    pal = atlas.gameplay_palette(Level(1).backdrop_color)[0]
    for t in (0x10E, 0x10F):
        surf = atlas.bg_tile(t, pal)
        bg = surf.get_at((0, 0))[:3]
        check(any(surf.get_at((x, y))[:3] != bg
                  for y in range(8) for x in range(8)),
              f'tile 0x{t:03X} is blank in the atlas')
    print('  OK C072 7-frame cadence + ROM tiles 0x10E/0x10F present')


def test_camera_reset_threshold():
    """A >= 16 px camera move restarts the countdown (ROM 0x2FC0-0x2FCC).

    The ROM test is A = (C073 - cam + 0x10) & 0xFF >= 0x20, so the no-reset
    window is cam in [C073-15, C073+16]: 16 px one way and 17 px the other
    trip it."""
    ff = FloorFire()
    ff.start(cam=0)
    check(ff.update(0) == ff.EV_NONE, 'a still camera must not reset')
    check(ff.update(241) == ff.EV_NONE, '15 px back must NOT reset')
    check(ff.update(240) == ff.EV_RESET, '16 px back must reset (C073-16)')
    check(ff.cam_ref == 240, 'C073 must latch the camera after a reset')
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES,
          'a reset must restore the full 256-frame countdown')
    ff = FloorFire()
    ff.start(cam=0)
    check(ff.update(15) == ff.EV_NONE, '15 px forward must NOT reset')
    check(ff.update(16) == ff.EV_NONE, '16 px forward must NOT reset')
    check(ff.update(17) == ff.EV_RESET, '17 px forward must reset (C073+17)')
    print('  OK camera reset threshold: 16/17 px (ROM 0x2FC0-0x2FCC)')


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


def test_scan_finds_walls():
    """The entry scan accepts 0x80-0x83 and stores the cell - 1 (0x2FDB).

    The ROM walks DOWN the feet column (28 rows, two columns per row) and
    stops on the first byte with bit 7 set that is below 0x84."""
    scene = _make_scene()
    lv = scene.level
    scene.player.vscroll = 16
    scene.cam = 0
    # round 1 at the spawn: row 16 is 0x83 -> the fire starts one cell left
    cell = scene._floor_fire_cell(0)
    check(cell == (14, 16), f'platform scan gave {cell}, expected (14, 16)')
    # row 20 of round 1 is the 0x80 wall top (cols 14,15,16): the scan starts
    # in column 15 (screen x 124) and finds the 0x80 there
    scene.player.vscroll = 48
    cell = scene._floor_fire_cell(0)
    check(cell == (14, 20), f'wall scan gave {cell}, expected (14, 20)')
    check(lv.map[20][15] == 0x80 and lv.map[20][14] == 0x80,
          'round 1 row 20 cols 14/15 must be the 0x80 wall top')
    # the 0x81/0x82 cells are wall too (the ROM stores them; the engine
    # derives them, so the scan has to read the effective byte)
    check(lv.eff_tile(15, 21) == 0x81 and lv.eff_tile(15, 22) == 0x82,
          'the cells under a 0x80 must scan as 0x81/0x82')
    # a 0x83 column (round 2) is found as well
    scene.level = Level(2)
    check(scene._floor_fire_cell(0) is not None,
          'the round-2 0x83 staircase must be a valid fire target')
    print('  OK entry scan accepts 0x80/0x81/0x82/0x83, stores cell-1')


# ----------------------------------------------------------- scene tests
def _cycle(scene, limit=800):
    """Run the scene and record the frames of every floor-fire event."""
    ff = scene.floor_fire
    out = {'aim': [], 'expire': [], 'clear': [], 'done': [],
           'fall': [], 'land': []}
    prev_phase = ff.phase
    prev_state = scene.player.state
    prev_step = ff.collapse_step
    for frame in range(1, limit):
        scene.update(FakeInput())
        if ff.phase != prev_phase:
            if ff.phase == ff.PHASE_FIRE:
                out['aim'].append((frame, ff.col, ff.row))
            elif ff.phase == ff.PHASE_COLLAPSE:
                out['expire'].append(frame)
            elif ff.phase == ff.PHASE_ENTRY and \
                    prev_phase == ff.PHASE_COLLAPSE:
                out['done'].append(frame)
            prev_phase = ff.phase
            prev_step = ff.collapse_step
        if ff.phase == ff.PHASE_COLLAPSE and ff.collapse_step != prev_step:
            out['clear'].append(frame)
            prev_step = ff.collapse_step
        if scene.player.state != prev_state:
            if scene.player.state == scene.player.STATE_FALL:
                out['fall'].append(frame)
            elif scene.player.state == scene.player.STATE_GROUNDED:
                out['land'].append(frame)
            prev_state = scene.player.state
    return out


def test_playscene_platform_fire():
    """Real PlayScene, 0x83 platform: 256 f -> fire -> 120 f -> collapse."""
    scene = _make_scene()
    before = [row[:] for row in scene.level.map]
    cyc = _cycle(scene, 400)
    check(cyc['aim'] and cyc['aim'][0] == (256, 14, 16),
          f'first aim {cyc["aim"][:1]}, expected f256 at (14, 16)')
    check(cyc['expire'] == [376],
          f'idle expired at {cyc["expire"]}, want f376 (ROM f811)')
    check(cyc['clear'] == [377, 378, 379],
          f'cells cleared at {cyc["clear"]}, want f377/378/379 (ROM f812-814)')
    check(cyc['fall'] and cyc['fall'][0] == 379,
          f'fall started at {cyc["fall"]}, want f379 (ROM f814)')
    check(cyc['land'] and cyc['land'][0] == 390,
          f'landed at {cyc["land"]}, want f390 (ROM f825, 11 fall frames)')
    check(cyc['done'] == [380],
          f'back to ENTRY at {cyc["done"]}, want f380 (ROM f815)')
    # exactly the 3 platform cells changed, and they are 0x00 now
    diffs = [(r, c, before[r][c], scene.level.map[r][c])
             for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if before[r][c] != scene.level.map[r][c]]
    check(diffs == [(16, 14, 0x83, 0x00), (16, 15, 0x83, 0x00),
                    (16, 16, 0x83, 0x00)],
          f'map diff {diffs}, expected exactly the 3 platform cells')
    # the ROM's decoration pass values (f812-f814) for rows 15/16
    got = _cells(scene, (15, 16))
    want = {15: [(0, 0x03), (0, 0x01), (0, 0x00), (0, 0x00), (0, 0x02),
                 (0, 0x03), (0, 0x03)],
            16: [(0x83, 0x83), (0x83, 0x83), (0, 0x00), (0, 0x00),
                 (0, 0x04), (0x83, 0x83), (0x83, 0x83)]}
    check(got == want,
          f'row 15/16 tiles {got} do not match the ROM f814 map {want}')
    print('  OK 0x83 fire f256 -> collapse f377-379 -> fall f379 -> land f390')


def test_playscene_wall_fire():
    """Real PlayScene, traced second fire: the row-20 0x80 wall top.

    ROM f1071 aims at C074 = 0xCA8E (row 20, col 14); f1192-f1194 clear the
    whole 3-cell wall column through the 0x80 branch of 0x3074 and re-decorate
    rows 19-22 cols 13-14."""
    scene = _make_scene()
    before = [row[:] for row in scene.level.map]
    hits_before = [row[:] for row in scene.level.hits]
    cyc = _cycle(scene, 1100)
    check(len(cyc['aim']) == 3, f'aims {cyc["aim"]}, expected three fires')
    if len(cyc['aim']) < 3:
        return
    check(cyc['aim'][0] == (256, 14, 16), f'first aim {cyc["aim"][0]}')
    check(cyc['aim'][1] == (636, 14, 20),
          f'second aim {cyc["aim"][1]}, expected f636 at (14, 20) '
          f'(ROM f1071)')
    # the cycle keeps repeating: 256 frames after the collapse returns to
    # state 1 the next fire starts on the platform the player fell onto
    check(cyc['aim'][2] == (1016, 14, 24),
          f'third aim {cyc["aim"][2]}, expected f1016 at (14, 24)')
    check(cyc['expire'] == [376, 756],
          f'idle expiry frames {cyc["expire"]}, want [376, 756]')
    check(cyc['clear'] == [377, 378, 379, 757, 758, 759],
          f'clear frames {cyc["clear"]}, want 377-379 and 757-759 '
          f'(ROM f812-814 / f1192-1194)')
    check(cyc['done'] == [380, 760], f'return-to-entry frames {cyc["done"]}')
    check(cyc['fall'] == [379, 759], f'fall frames {cyc["fall"]}')
    check(cyc['land'] == [390, 770], f'land frames {cyc["land"]}')
    # map diff: the three 0x80 wall tops of row 20 (the only wall cells in
    # the footprint) plus the 3 platform cells from the first fire
    diffs = [(r, c, before[r][c], scene.level.map[r][c])
             for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
             if before[r][c] != scene.level.map[r][c]]
    check(diffs == [(16, 14, 0x83, 0x00), (16, 15, 0x83, 0x00),
                    (16, 16, 0x83, 0x00),
                    (20, 14, 0x80, 0x00), (20, 15, 0x80, 0x00),
                    (20, 16, 0x80, 0x00)],
          f'map diff {diffs}, expected the 3 platform + 3 wall cells only')
    # every other wall in round 1 is untouched
    walls_before = {(r, c) for r in range(C.MAP_ROWS)
                    for c in range(C.MAP_COLS) if before[r][c] == 0x80}
    walls_after = {(r, c) for r in range(C.MAP_ROWS)
                   for c in range(C.MAP_COLS) if scene.level.map[r][c] == 0x80}
    check(walls_before - walls_after == {(20, 14), (20, 15), (20, 16)},
          f'unrelated walls changed: {sorted(walls_before ^ walls_after)}')
    check(scene.level.hits == hits_before,
          'the floor fire must not touch the bullet hit counters')
    # the ROM's decoration pass values at f1194: the whole block is empty
    got = _cells(scene, (19, 20, 21, 22))
    want = {r: [(0, 0x00)] * 7 for r in (19, 20, 21, 22)}
    check(got == want,
          f'rows 19-22 after the wall fire {got}, expected the ROM f1194 '
          f'all-zero block {want}')
    print('  OK 0x80 wall fire f636 -> collapse f757-759, wall column cleared')


def test_fire_art_on_surface():
    """The fire tiles are painted on the 3 cells and repainted one cell per
    collapse frame, exactly like the ROM's nametable.

    ROM /tmp/ff_run3 row 16 cols 13..17: f811 183 10F 10F 10F 183, f812
    183 104 10F 10F 183, f813 183 100 104 10F 183, f814 183 100 100 104 183.
    """
    scene = _make_scene()
    ff = scene.floor_fire
    pal = scene.pal[0]
    art = [atlas.bg_tile(t, pal) for t in (0x10E, 0x10F)]

    def is_fire(col, row):
        return any(all(
            scene.level_surface.get_at((col * 8 + x, row * 8 + y))[:3]
            == a.get_at((x, y))[:3]
            for y in range(8) for x in range(8)) for a in art)

    _run(scene, 256)
    check(ff.phase == ff.PHASE_FIRE, 'fire should be aimed at f256')
    _run(scene, 1)
    tile = ff.fire_tile()
    check(tile == 0x10F, f'first fire tile {tile}, expected 0x10F (C072=17)')
    for col in (14, 15, 16):
        check(is_fire(col, 16), f'fire art missing at ({col},16)')
    check(not is_fire(13, 16), 'fire art leaked to (13,16)')
    check(not is_fire(17, 16), 'fire art leaked to (17,16)')
    # staged repaint: the ROM only redraws the block's two columns per frame
    _run(scene, 376 - 257)
    check(ff.phase == ff.PHASE_COLLAPSE, 'collapse should start at f376')
    _run(scene, 1)                       # f377 = ROM f812
    check(not is_fire(14, 16) and is_fire(15, 16) and is_fire(16, 16),
          'f377 must repaint only the first fire cell (ROM f812)')
    _run(scene, 1)                       # f378 = ROM f813
    check(not is_fire(14, 16) and not is_fire(15, 16) and is_fire(16, 16),
          'f378 must repaint the second fire cell (ROM f813)')
    _run(scene, 1)                       # f379 = ROM f814
    check(not any(is_fire(c, 16) for c in (14, 15, 16)),
          'f379 must repaint the third fire cell (ROM f814)')
    print('  OK fire art painted on the 3 cells, repainted one cell per frame')


def test_standing_jump_entry():
    """A standing jump does not disturb the entry countdown.

    /tmp/ff_fire and /tmp/ff_jump2 hold jump at f501-f547 and C072 keeps
    counting down (191 -> 143) with no reset; the fire still starts at f691.
    """
    scene = _make_scene()
    inp = PressInput('a', 100)
    jumped = False
    airborne_frames = 0
    for _ in range(300):
        scene.update(inp)
        if scene.player.state == scene.player.STATE_JUMP:
            jumped = True
        if scene.player.airborne():
            airborne_frames += 1
    check(jumped, 'the jump never started')
    check(airborne_frames >= 20,
          f'the player was only airborne for {airborne_frames} frames')
    check(scene.floor_fire.phase == scene.floor_fire.PHASE_FIRE,
          'the fire must still start on its own frame after a jump '
          f'(phase {scene.floor_fire.phase})')
    # a jump must not shift the aim frame: still f256
    scene2 = _make_scene()
    inp2 = PressInput('a', 100)
    aim = None
    for frame in range(1, 300):
        scene2.update(inp2)
        if scene2.floor_fire.phase == scene2.floor_fire.PHASE_FIRE:
            aim = frame
            break
    check(aim == 256, f'with a jump at f100 the fire aimed at f{aim}, '
                      f'expected f256')
    print('  OK standing jump during ENTRY keeps the 256 f countdown')


def test_standing_jump_fire():
    """A jump during FIRE does not cancel it (the handler ignores the pad)."""
    scene = _make_scene()
    ff = scene.floor_fire
    _run(scene, 299)
    check(ff.phase == ff.PHASE_FIRE, 'not in the fire phase at f299')
    inp = PressInput('a', 1)
    _run(scene, 100, inp)
    check(ff.phase in (ff.PHASE_COLLAPSE, ff.PHASE_ENTRY),
          f'fire did not run to completion (phase {ff.phase})')
    check([scene.level.map[16][c] for c in (14, 15, 16)] == [0, 0, 0],
          'the fire cells were not cleared after a mid-fire jump')
    print('  OK jump during FIRE does not cancel the fire')


def test_shot_does_not_reset():
    """Shooting does not reset the countdown (/tmp/ff_jump: shot f500-f506,
    C072 keeps counting, the fire still starts at f691)."""
    scene = _make_scene()
    ff = scene.floor_fire
    inp = PressInput('b', 100)
    _run(scene, 100, inp)
    check(ff.phase == ff.PHASE_ENTRY, 'shot must not cancel the countdown')
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES - 100,
          f'countdown value {ff._entry_timer}, expected '
          f'{C.FLOOR_FIRE_ENTRY_FRAMES - 100}')
    _run(scene, 160)
    check(ff.phase == ff.PHASE_FIRE,
          'the fire must still start 256 frames after the round load')
    print('  OK shot during ENTRY keeps the countdown')


def test_walking_no_trigger():
    """While the camera is moving the countdown keeps restarting (ROM
    0x2FC0-0x2FCC).  Round 1 has a wall that stops the walk, after which the
    countdown resumes - the assertion is scoped to the moving frames, exactly
    like the ROM."""
    scene = _make_scene()
    ff = scene.floor_fire
    inp = HoldInput('right', 1, 400)
    moved = 0
    resets = 0
    prev_timer = ff._entry_timer
    for frame in range(1, 400):
        inp.frame = frame
        cam0 = scene.cam
        scene.update(inp)
        if scene.cam != cam0:
            moved += 1
            if ff.phase in (ff.PHASE_FIRE, ff.PHASE_COLLAPSE):
                check(False, f'fire started while the camera moved at f{frame}')
                return
        if ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES and \
                prev_timer != C.FLOOR_FIRE_ENTRY_FRAMES:
            resets += 1
        prev_timer = ff._entry_timer
    check(moved > 40, f'walk barely moved the camera ({moved} frames)')
    check(resets > 0, 'the >= 16 px camera reset never fired while walking')
    print(f'  OK no fire over {moved} moving-camera frames ({resets} resets)')


def test_bullet_rules_unchanged():
    """Bullets still need 3 hits on a wall and 0x83 stays bullet-immune."""
    pal = atlas.gameplay_palette(Level(1).backdrop_color)[0]
    lv = Level(1)
    lv.build_surface(pal)
    check(lv.breakable(15, 20), 'a 0x80 wall must stay breakable by bullets')
    check(lv.breakable(15, 21), 'the 0x81 cell must stay breakable')
    check(lv.breakable(15, 22), 'the 0x82 cell must stay breakable')
    check(not lv.breakable(15, 16), '0x83 must stay bullet-immune')
    check(not lv.hit_tile(15, 16), 'a bullet must not damage a 0x83 platform')
    check(not lv.hit_tile(15, 20), 'one hit must not break a wall')
    check(lv.map[20][15] == 0x80, 'a wall must survive one bullet hit')
    check(not lv.hit_tile(15, 21), 'two hits must not break a wall')
    check(lv.hit_tile(15, 22), 'the third hit must break the wall')
    check(lv.map[20][15] == 0x00, 'the broken wall must be cleared')
    # the floor fire clears a wall immediately, with no hit counter involved
    lv2 = Level(1)
    lv2.build_surface(pal)
    lv2.fire_clear_cell(14, 20)
    check(lv2.map[20][14] == 0x00 and lv2.map[20][15] == 0x80,
          'the fire must clear only its own wall cell')
    check(all(lv2.hits[r][c] == 0 for r in range(C.MAP_ROWS)
              for c in range(C.MAP_COLS)),
          'the fire must not touch the hit counters')
    print('  OK bullets: 3 hits per wall, 0x83 immune, fire needs no hits')


def test_wall_branch_variants():
    """The 0x81/0x82 half of the 0x3074 dispatch (ROM 0x3096-0x30B0).

    PLAYER_TILE_MOVE subtracts 0x80 to get the number of rows to walk UP to
    the real 0x80 and clears the column from there, so igniting the middle
    (0x81) or the bottom (0x82) of a wall removes the same 3-cell column as
    igniting the top.  Round 1's row-20 wall is 0x80/0x81/0x82 at rows
    20/21/22, cols 14-16."""
    pal = atlas.gameplay_palette(Level(1).backdrop_color)[0]
    for row, label in ((20, '0x80 top'), (21, '0x81 middle'),
                       (22, '0x82 bottom')):
        lv = Level(1)
        lv.build_surface(pal)
        check(lv.eff_tile(15, row) == {20: 0x80, 21: 0x81, 22: 0x82}[row],
              f'({15},{row}) should read as the {label} wall cell')
        lv.fire_clear_cell(15, row)
        check([lv.map[r][15] for r in (20, 21, 22)] == [0, 0, 0],
              f'igniting the {label} at (15,{row}) must clear the whole '
              f'column: {[lv.map[r][15] for r in (20, 21, 22)]}')
        # the neighbouring wall column (col 16) is untouched
        check(lv.map[20][16] == 0x80 and lv.eff_tile(16, 21) == 0x81,
              f'igniting the {label} must not touch the col-16 wall')
        # the 2x4 block redraw puts the left-side caps on col 15
        check([lv.cell_tile(15, r) & 0xFF for r in (20, 21, 22)] ==
              [0x06, 0x06, 0x04],
              f'block decoration after the {label} fire: '
              f'{[hex(lv.cell_tile(15, r) & 0xFF) for r in (20, 21, 22)]}')
    print('  OK 0x81/0x82 fire targets walk up to the real 0x80 and clear')


def test_level2_collision():
    """Level-2 0x83 vertical walls still block the walk (c36148d)."""
    lvl = Level(2)
    p = Player()
    p.reset(86, facing_left=True)
    p.state = p.STATE_GROUNDED
    cam = 0
    blocked = None
    for _ in range(300):
        d = p.walk(lvl, 1, cam)
        if d == 0:
            blocked = cam
            break
        cam = (cam + d) % C.MAP_W_PX
    check(blocked is not None, 'level 2: the col-0 0x83 wall never blocked')
    check(blocked is not None and 125 <= blocked <= 132,
          f'level 2: blocked at cam {blocked}, expected 125..132')
    print(f'  OK level 2: 0x83 wall still blocks at cam {blocked}')


def test_damage_resets():
    """Death stops the floor fire (ROM C070 = 0 in 0x31CC/0x32BE/0x3FA6)."""
    scene = _make_scene()
    ff = scene.floor_fire
    _run(scene, 100)
    check(ff.phase == ff.PHASE_ENTRY, 'not in entry phase')
    scene.player.hurt = lambda: True
    scene._die()
    check(scene.mode == 'dying', 'death did not switch mode')
    check(not ff.active, 'death must disarm the floor fire (C070 = 0)')
    _run(scene, 5)
    check(not ff.active, 'the floor fire must stay off while dying')
    print('  OK death disarms the floor fire')


def test_scene_reset():
    """Reloading the round re-arms the countdown and restores the platform."""
    scene = _make_scene()
    ff = scene.floor_fire
    _run(scene, 260)
    check(ff.phase == ff.PHASE_FIRE, 'fire should be burning')
    scene._load_round(1)
    check(ff.phase == ff.PHASE_ENTRY,
          'round reload must re-arm the entry countdown (ROM 0x0EA3)')
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES,
          'round reload must restore the full countdown')
    check(scene.level.tile(15, 16) == 0x83,
          'round reload did not restore the platform')
    print('  OK round reload re-arms the countdown and restores the map')


def main():
    pygame.init()
    print('Floor-fire tests:')
    test_state_machine_timing()
    test_c072_and_art()
    test_camera_reset_threshold()
    test_wrap_and_cells()
    test_scan_finds_walls()
    test_playscene_platform_fire()
    test_playscene_wall_fire()
    test_fire_art_on_surface()
    test_standing_jump_entry()
    test_standing_jump_fire()
    test_shot_does_not_reset()
    test_walking_no_trigger()
    test_bullet_rules_unchanged()
    test_wall_branch_variants()
    test_level2_collision()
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
