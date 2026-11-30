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
    """A camera move past cam_ref-16 .. cam_ref+15 restarts the countdown.

    ROM 0x2FB9-0x2FC6: A = (C073 - C022 + 0x10) & 0xFF, and A >= 0x20
    restarts the countdown (C073 = C022, C072 = 0).  C022 is the ROM's
    hscroll byte, i.e. -cam, so (C073 - C022) is (cam - cam_ref): the
    no-reset window is cam_ref-16 .. cam_ref+15 - 16 px one way and 17 px
    the other, asymmetrically.

    MEASURED on the emulator (/tmp/front2_poke, round-1 countdown, C022
    poked at f600 and read at f601; C073 = 0):
        C022 0x10 (cam_ref-16) -> no reset, C072 90 -> 89
        C022 0x11 (cam_ref-17) -> reset, C072 = 0
        C022 0xF1 (cam_ref+15) -> no reset, C072 90 -> 89
        C022 0xF0 (cam_ref+16) -> reset, C072 = 0
    and in the poke-free walk trace /tmp/ffx_walkL (script "500 530 left"):
    walking left raises C022 1,2,3,5,...,15,16,17 and the countdown restarts
    only at C022 17 (f514), i.e. at cam -17, not at cam -16.
    """
    ff = FloorFire()
    ff.start(cam=0)
    check(ff.update(0) == ff.EV_NONE, 'a still camera must not reset')
    check(ff.update(241) == ff.EV_NONE, '15 px back must NOT reset')
    check(ff.update(240) == ff.EV_NONE,
          '16 px back must NOT reset (ROM: C022 0x10 keeps counting)')
    check(ff.update(239) == ff.EV_RESET, '17 px back must reset (cam_ref-17)')
    check(ff.cam_ref == 239, 'C073 must latch the camera after a reset')
    check(ff._entry_timer == C.FLOOR_FIRE_ENTRY_FRAMES,
          'a reset must restore the full 256-frame countdown')
    ff = FloorFire()
    ff.start(cam=0)
    check(ff.update(15) == ff.EV_NONE, '15 px forward must NOT reset')
    check(ff.update(16) == ff.EV_RESET,
          '16 px forward must reset (ROM: C022 0xF0 restarts it)')
    check(ff.cam_ref == 16, 'C073 must latch the forward camera too')
    # the same window across the 0xFF -> 0x00 wrap
    ff = FloorFire()
    ff.start(cam=250)
    check(ff.update(234) == ff.EV_NONE, 'wrap: 16 px back must NOT reset')
    check(ff.update(233) == ff.EV_RESET, 'wrap: 17 px back must reset')
    ff = FloorFire()
    ff.start(cam=250)
    check(ff.update(9) == ff.EV_NONE, 'wrap: 15 px forward must NOT reset')
    check(ff.update(10) == ff.EV_RESET, 'wrap: 16 px forward must reset')
    print('  OK camera reset threshold: cam_ref-16 .. cam_ref+15 '
          '(ROM 0x2FC0-0x2FCC, incl. wrap)')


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


def test_scan_camera_sign():
    """The entry scan reads the map column at (124 + cam) mod 256, not -cam.

    ROM sub_0630 (0x0630-0x0642) does `ld hl,(0xC022) ... sub l`, i.e. the
    column is ((E - C022) mod 256) >> 3 with E = 124 (0x2FD2: DE = 0x727C),
    and the scan tests the feet column FIRST and the one to its right second
    (0x2FDB reads (hl), 0x2FF1 reads (hl + 1)).  The engine camera is
    m = -C022 (RAM 0xC024, see Player.walk_col), so the column is
    ((124 + m) mod 256) >> 3.

    MEASURED (/tmp/front2_poke, round-1 countdown, C022+C073 poked from
    f500 so the scan at f691 runs at a nonzero camera; C074 is the stored
    cell = the found cell - 1):
        cam   16, vscroll 16 -> C074 = 0xCA10 = row 16 col 16
        cam  248, vscroll 16 -> C074 = 0xCA0D = row 16 col 13   (wrapped)
        cam  100, vscroll 16 -> C074 = 0xCA1B = row 16 col 27
        cam   36, vscroll 16 -> C074 = 0xCA13 = row 16 col 19   (pair 20/21)
        cam   60, vscroll 16 -> C074 = 0xCA16 = row 16 col 22   (pair 23/24)
        cam   92, vscroll 16 -> C074 = 0xCA1A = row 16 col 26   (pair 27/28)
        cam  124, vscroll 16 -> C074 = 0xCA1E = row 16 col 30   (pair 31/0)
        cam  156, vscroll 48 -> C074 = 0xCA82 = row 20 col 2
        cam  188, vscroll 80 -> C074 = 0xCB06 = row 24 col 6
    The minus form ((124 - m) & 0xFF) >> 3 would have stored cols 12, 15,
    2, 20, 23, 27, 31, 3 and 7 for those cameras.
    """
    scene = _make_scene()
    measured = [(16, 16, 0xCA10), (248, 16, 0xCA0D), (100, 16, 0xCA1B),
                (36, 16, 0xCA13), (60, 16, 0xCA16), (92, 16, 0xCA1A),
                (124, 16, 0xCA1E), (156, 48, 0xCA82), (188, 80, 0xCB06)]
    for cam, vscroll, c074 in measured:
        scene.player.vscroll = vscroll
        want = ((c074 - 0xC800) % 32, (c074 - 0xC800) // 32)
        got = scene._floor_fire_cell(cam)
        check(got == want,
              f'cam {cam} vscroll {vscroll}: scan gave {got}, ROM C074 '
              f'{c074:#06x} says {want}')
        plus = (((C.FLOOR_FIRE_SCAN_X + cam) & 0xFF) >> 3) % C.MAP_COLS
        minus = (((C.FLOOR_FIRE_SCAN_X - cam) & 0xFF) >> 3) % C.MAP_COLS
        check(plus != minus,
              f'cam {cam}: the two signs must disagree, else the test is '
              f'vacuous')
    # two-column order: the LEFT column of the pair is the one that is found
    # (and stored as found-1), so cam 36 -> (19,16) and not (20,16);
    # cam 124 wraps the second column (31 -> 0) and still stores 30.
    scene.player.vscroll = 16
    check(scene._floor_fire_cell(36) == (19, 16),
          'cam 36 must find the left column of the 20/21 pair')
    check(scene._floor_fire_cell(124) == (30, 16),
          'cam 124 must find col 31 before the wrapped col 0')
    print('  OK entry scan column = (124 + cam) >> 3, left column first '
          '(9 poked ROM cameras)')


def test_scan_all_cameras():
    """Every camera byte 0..255 gives the ROM's C074 target cell.

    Reference: the ROM scan (0x2FD2-0x301D) - start at the feet row, walk 28
    rows down testing the feet column then the column to its right (wrapping
    at 32), stop on the first 0x80..0x83 byte of the expanded map and store
    that cell - 1 (same row)."""
    scene = _make_scene()
    lv = scene.level
    scene.player.vscroll = 16
    start_row = ((16 + C.FLOOR_FIRE_SCAN_Y) % C.VSCROLL_WRAP) // C.TILE

    def rom_scan(cam):
        start_col = (((C.FLOOR_FIRE_SCAN_X + cam) & 0xFF) >> 3) % C.MAP_COLS
        for i in range(C.MAP_ROWS):
            row = (start_row + i) % C.MAP_ROWS
            for dc in (0, 1):
                col = (start_col + dc) % C.MAP_COLS
                t = lv.eff[row][col]
                if 0x80 <= t <= C.FLOOR_FIRE_MAX_TILE:
                    return ((col - 1) % C.MAP_COLS, row)
        return None

    bad = []
    differ = 0
    for cam in range(256):
        want = rom_scan(cam)
        got = scene._floor_fire_cell(cam)
        if got != want:
            bad.append((cam, got, want))
        plus = (((C.FLOOR_FIRE_SCAN_X + cam) & 0xFF) >> 3) % C.MAP_COLS
        minus = (((C.FLOOR_FIRE_SCAN_X - cam) & 0xFF) >> 3) % C.MAP_COLS
        if plus != minus:
            differ += 1
    check(not bad, f'{len(bad)} cameras disagree with the ROM scan: {bad[:4]}')
    check(differ > 200,
          f'the two sign conventions must differ for most cameras '
          f'(only {differ}/256)')
    print(f'  OK all 256 camera bytes match the ROM scan '
          f'({differ} of them differ from the -cam form)')


def _rom_expand(raw):
    """Reference implementation of ROM 0x0BB1 (marker scan) for one map."""
    eff = [row[:] for row in raw]
    for r in range(C.MAP_ROWS):
        for c in range(C.MAP_COLS):
            if eff[r][c] == 0x80:
                eff[(r + 1) % C.MAP_ROWS][c] = 0x81
                eff[(r + 2) % C.MAP_ROWS][c] = 0x82
    return eff


def test_effective_map_matches_rom():
    """Level.eff is the ROM's post-0x0BB1 map for every shipped cell.

    ROM 0x0BB1 walks the map once from row 0 and, for every 0x80, writes
    0x81 one row down and 0x82 two rows down (wrapping at 28 rows),
    unconditionally - so a 0x83 (or another 0x80) underneath is overwritten
    and a marker 1-2 rows under another marker never expands.
    """
    rounds = atlas.levels()
    check(len(rounds) >= 100, f'only {len(rounds)} rounds loaded')
    bad = []
    under, over = [], []
    for rec in rounds:
        raw = rec['rows']
        eff = _rom_expand(raw)
        lv = Level(rec['index'])
        for r in range(C.MAP_ROWS):
            for c in range(C.MAP_COLS):
                if lv.eff[r][c] != eff[r][c]:
                    bad.append((rec['index'], c, r, lv.eff[r][c], eff[r][c]))
                # what the old raw-first _eff returned
                b = raw[r][c]
                old = b
                if b == 0x00:
                    a1 = raw[(r - 1) % C.MAP_ROWS][c]
                    a2 = raw[(r - 2) % C.MAP_ROWS][c]
                    old = 0x82 if a2 == 0x80 else (0x81 if a1 == 0x80 else 0)
                if old != eff[r][c]:
                    rec_ = (rec['index'], c, r, b, old, eff[r][c])
                    (over if old > eff[r][c] else under).append(rec_)
    check(not bad, f'{len(bad)} cells disagree with the ROM expansion: '
                   f'{bad[:6]}')
    # the three mismatch families of the old raw-first _eff (26 cells):
    #  * 22 cells whose raw byte is 0x83 but which the expansion turns into
    #    0x81/0x82 (rounds 34/84 (13,14)x(22,5,18) and 47/97 (15,16)x17,
    #    34/84 (30,23)) - the old view returned the 0x83
    #  * 2 cells the old view invented an expansion for because a 0x80 two
    #    rows above had itself been destroyed (rounds 43/93 (29,4)) - the ROM
    #    sees 0x00 there (round 101 no longer exercises this: it is the ROM map
    #    for level 1, which has no destroyed marker at (15,10)/(15,11))
    #  * 2 cells holding a raw 0x80 that the expansion overwrote to
    #    0x81 - the old view returned the raw 0x80
    buried = [x for x in over if x[3] == 0x83]
    phantom = [x for x in over if x[3] == 0x00]
    check(len(buried) == 22,
          f'{len(buried)} buried-0x83 cells, expected 22: {buried[:6]}')
    check(len(phantom) == 2,
          f'{len(phantom)} phantom-expansion cells, expected 2: '
          f'{phantom[:6]}')
    check(len(under) == 2,
          f'{len(under)} overwritten-0x80 cells, expected 2: {under[:6]}')
    check(len(under) + len(over) == 26,
          f'{len(under) + len(over)} raw-view mismatches, expected 26')
    for rnd, c, r, raw_b, old, new in under + over:
        lv = Level(rnd)
        check(lv.eff_tile(c, r) == new,
              f'round {rnd} ({c},{r}): eff_tile {lv.eff_tile(c, r)} != {new}')
    # emulator cross-check for round 1 (/tmp/ffx_base/f00450.bin, the ROM's
    # RAM map at 0xC800 once the round has loaded): the 12 0x80 markers, the
    # 0x81 one row below and the 0x82 two rows below each of them
    lv1 = Level(1)
    rom80 = [(14, 4), (15, 4), (16, 4), (0, 12), (30, 12), (31, 12),
             (14, 20), (15, 20), (16, 20), (0, 25), (30, 25), (31, 25)]
    for c, r in rom80:
        check(lv1.eff[r][c] == 0x80,
              f'round 1 ({c},{r}) must be the 0x80 marker, got '
              f'{lv1.eff[r][c]:#04x}')
        check(lv1.eff[(r + 1) % C.MAP_ROWS][c] == 0x81,
              f'round 1 ({c},{r + 1}) must be 0x81, got '
              f'{lv1.eff[(r + 1) % C.MAP_ROWS][c]:#04x}')
        check(lv1.eff[(r + 2) % C.MAP_ROWS][c] == 0x82,
              f'round 1 ({c},{r + 2}) must be 0x82, got '
              f'{lv1.eff[(r + 2) % C.MAP_ROWS][c]:#04x}')
    walls = sum(1 for r in range(C.MAP_ROWS) for c in range(C.MAP_COLS)
                if lv1.eff[r][c] in (0x80, 0x81, 0x82))
    check(walls == 36,
          f'round 1 must have exactly the ROM\'s 36 wall cells, got {walls}')
    # the case the review named: round 34 cols 13/14 row 22 (a raw 0x83
    # under the row-20 0x80) must read 0x82, not 0x83
    lv34 = Level(34)
    check(lv34.map[22][13] == 0x83 and lv34.eff[22][13] == 0x82,
          f'round 34 (13,22): raw {lv34.map[22][13]:#04x} -> '
          f'eff {lv34.eff[22][13]:#04x}, expected 0x83 -> 0x82')
    check(lv34.map[22][14] == 0x83 and lv34.eff[22][14] == 0x82,
          'round 34 (14,22) must expand to 0x82 as well')
    check(lv34.eff[23][30] == 0x81,
          f'round 34 (30,23) must read 0x81, got {lv34.eff[23][30]:#04x}')
    # a marker destroyed by the marker one row above it never expands
    lv43 = Level(43)
    check(lv43.map[2][29] == 0x80 and lv43.eff[2][29] == 0x81,
          'round 43 (29,2): the raw 0x80 is overwritten by the row-1 '
          f'marker, expected 0x81, got {lv43.eff[2][29]:#04x}')
    check(lv43.map[4][29] == 0x00 and lv43.eff[4][29] == 0x00,
          'round 43 (29,4) must be empty (the destroyed marker does not '
          f'expand), got {lv43.eff[4][29]:#04x}')
    print(f'  OK effective map = ROM 0x0BB1 on all {len(rounds)} rounds '
          f'({len(under) + len(over)} cells fixed: {len(buried)} buried '
          f'0x83, {len(phantom)} phantom, {len(under)} overwritten 0x80)')


def test_nametable_matches_rom_map():
    """cell_tile() draws exactly the ROM's map byte (or its decoration).

    ROM 0x0E68 copies the expanded+decorated map array to the name table
    (tile = map byte | 0x100), so the engine's tile must be the eff byte when
    it is nonzero and the 0x0C7A decoration tile otherwise (neighbour code
    bits: 2 = below, 1 = below-right, 0 = right).
    """
    deco = [0x00, 0x04, 0x02, 0x06, 0x01, 0x05, 0x03, 0x05]
    bad = []
    rounds = atlas.levels()
    for rec in rounds:
        lv = Level(rec['index'])
        for r in range(C.MAP_ROWS):
            for c in range(C.MAP_COLS):
                e = lv.eff[r][c]
                if e:
                    want = C.NAMETABLE_TILE_BASE | e
                else:
                    below = lv.eff[(r + 1) % C.MAP_ROWS][c] >= 0x80
                    br = lv.eff[(r + 1) % C.MAP_ROWS][
                        (c + 1) % C.MAP_COLS] >= 0x80
                    right = lv.eff[r][(c + 1) % C.MAP_COLS] >= 0x80
                    code = (below << 2) | (br << 1) | right
                    want = C.NAMETABLE_TILE_BASE | deco[code]
                got = lv.cell_tile(c, r)
                if got != want:
                    bad.append((rec['index'], c, r, got, want))
    check(not bad, f'{len(bad)} cells render the wrong nametable tile: '
                   f'{bad[:6]}')
    # the 22 hidden-expansion cells draw the 0x81/0x82 wall tiles, not 0x83
    lv34 = Level(34)
    check(lv34.cell_tile(13, 22) & 0xFF == 0x82 and
          lv34.cell_tile(14, 22) & 0xFF == 0x82,
          'round 34 (13/14,22) must draw the 0x82 wall tile')
    # a destroyed marker cell falls back to the decoration tile
    lv43 = Level(43)
    check(lv43.cell_tile(29, 4) & 0xFF == 0x04,
          f'round 43 (29,4) must draw the decoration tile, got '
          f'{lv43.cell_tile(29, 4) & 0xFF:#04x}')
    print(f'  OK nametable/decoration matches the ROM map on all '
          f'{len(rounds)} rounds')


def test_fire_clear_matches_rom():
    """fire_clear_cell() clears exactly what ROM 0x3074/0x30B2 clears.

    Reference: dispatch on the EXPANDED byte at the cell (0x3078/0x3095):
    0x80/0x81/0x82 walk up (t-0x80) rows and sub_30B2 zeroes the three cells
    of that column top-to-bottom unconditionally; 0x83 and anything below
    0x80 zero just the one cell (0x307C).  Exhaustive over every cell of the
    rounds with hidden-expansion / destroyed-marker cells (34, 43, 47, 84,
    93, 97, 101) plus round 1 (the normal sequences) and round 2 (0x83).
    """
    rounds = (1, 2, 34, 43, 47, 84, 93, 97, 101)
    bad = []
    pal = atlas.gameplay_palette(Level(1).backdrop_color)[0]
    for rnd in rounds:
        lv = Level(rnd)
        lv.build_surface(pal)
        base = [row[:] for row in lv.map]
        base_eff = _rom_expand(base)
        for r in range(C.MAP_ROWS):
            for c in range(C.MAP_COLS):
                lv.map = [row[:] for row in base]
                lv.eff = [row[:] for row in base_eff]
                t = base_eff[r][c]
                want = {}
                if 0x80 <= t <= 0x82:
                    top = (r - (t - 0x80)) % C.MAP_ROWS
                    for k in (0, 1, 2):
                        want[(top + k) % C.MAP_ROWS] = 0x00
                else:
                    want[r] = 0x00
                lv.fire_clear_cell(c, r)
                for rr in range(C.MAP_ROWS):
                    exp = want.get(rr, base[rr][c])
                    if lv.map[rr][c] != exp:
                        bad.append((rnd, c, r, rr, lv.map[rr][c], exp))
                if (c + r) % 97 == 0 and lv.eff != _rom_expand(lv.map):
                    bad.append((rnd, c, r, 'eff out of sync', 0, 0))
    check(not bad, f'{len(bad)} cells cleared differently from the ROM: '
                   f'{bad[:8]}')
    def fresh(rnd):
        lvl = Level(rnd)
        lvl.build_surface(pal)
        return lvl

    # the hidden-expansion cells are inside the cleared column
    lv = fresh(34)
    lv.fire_clear_cell(13, 20)
    check([lv.map[r][13] for r in (20, 21, 22)] == [0, 0, 0],
          f'round 34 (13,20) fire: column is '
          f'{[lv.map[r][13] for r in (20, 21, 22)]}, expected all zero')
    check(lv.eff_tile(13, 21) == 0x00 and lv.eff_tile(13, 22) == 0x00,
          'the cleared column must also disappear from the expanded view')
    # igniting the buried 0x83 cell directly walks up to the same column
    lv = fresh(34)
    lv.fire_clear_cell(13, 22)
    check([lv.map[r][13] for r in (20, 21, 22)] == [0, 0, 0],
          f'round 34 (13,22) fire (expanded 0x82): column is '
          f'{[lv.map[r][13] for r in (20, 21, 22)]}, expected all zero')
    # normal round-1 sequences still clear exactly their own column
    lv = fresh(1)
    lv.fire_clear_cell(14, 16)
    check([lv.map[16][c] for c in (14, 15, 16)] == [0, 0x83, 0x83],
          f'round 1 (14,16) 0x83 fire must clear only its own cell, got '
          f'{[lv.map[16][c] for c in (14, 15, 16)]}')
    lv = fresh(1)
    lv.fire_clear_cell(14, 20)
    check([lv.map[r][14] for r in (20, 21, 22)] == [0, 0, 0] and
          lv.map[20][15] == 0x80,
          'round 1 (14,20) wall fire must clear only its own column')
    print('  OK fire_clear_cell matches ROM 0x3074/0x30B2 on 9 rounds '
          '(every cell of the 7 affected maps)')


def main():
    pygame.init()
    print('Floor-fire tests:')
    test_state_machine_timing()
    test_c072_and_art()
    test_camera_reset_threshold()
    test_wrap_and_cells()
    test_scan_finds_walls()
    test_scan_camera_sign()
    test_scan_all_cameras()
    test_effective_map_matches_rom()
    test_nametable_matches_rom_map()
    test_fire_clear_matches_rom()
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
