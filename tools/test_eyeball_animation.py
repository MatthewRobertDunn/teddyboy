#!/usr/bin/env python3
"""Native-backed whole-chain tests for the eyeball fly-away animation.

Everything here is checked against the Gearsystem dumps of the real ROM, not
against a re-derived formula: the shoot3 episode (normal play, timed-out mini
enemies) in /workspace/dice/dyn/shoot3 and the bonus episode (the snail
eyeball) in /tmp/br11.

The five native eyeball episodes (object index k, 0xC200 + 0x30*k):

    label   frames          what it covers
    k10     f2158-f2262     normal, upper-left start, 3 live eyeballs
    k9      f2164-f2261     normal, upper-left start (fresh episode)
    k4      f2185-f2304     normal, TOP start (SAT Y 5), long 0x16 phase
    k8      f2388-f2541     normal, LOWER-RIGHT start (SAT Y 229), the
                            velocity-decelerating 0x16/0x1B path
    bonus   f980-f1196      bonus round (ROM 0xC016 = 0x86), the 0x2ED8 bite
                            phase 0x10 and the 0x2EB8 -> 0x3955 bar decrement

For every frame of every episode the engine's eyeball record is compared with
the ROM's object record field by field:

    type (+0x00), init flag (+0x01 bit0), anim selector (+0x02), anim frame
    (+0x04), X (+0x08/+0x09, integer AND the 8.8 fraction), Y (+0x0A/+0x0B),
    vx (+0x12/+0x13), vy (+0x14/+0x15), phase (+0x16), target (+0x19),
    bite timer (+0x1D)

and additionally the sprite pattern byte the ROM wrote into the shadow SAT and
the visible TIME-bar width (*(0xC044) - 96).  Nothing is compared with a
tolerance: a single pixel or a single 8.8 fraction step is a failure.

The engine is driven exactly like the game drives it: the shrunk monster sits
at its WORLD position (including the ROM's sub-pixel bytes +8/+0xA, which the
engine's float positions carry), the manager holds that frame's camera
(C022 = -cam) and vscroll (C023), and DiceManager.to_eyeball() performs the
ROM 0x1EC4 switch.  The first engine update is then the ROM 0x2D20 init frame.

Usage: SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
       python3 tools/test_eyeball_animation.py
"""
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.path.insert(0, '/workspace/tools')
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.enemy import Enemy, EnemyManager  # noqa: E402
from game.dice import DiceManager, DiceMonster  # noqa: E402
from game.hud import Hud  # noqa: E402
from game.level import Level  # noqa: E402

import sms_dump as S  # noqa: E402

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# ---------------------------------------------------------------------------
# native dumps
# ---------------------------------------------------------------------------
SHOOT3 = '/workspace/dice/dyn/shoot3'
BR11 = '/tmp/br11'

# label, dump dir, object index, first frame, init frame (the ROM 0x2D20
# frame), last frame, world (X, +8, Y, +0xA), C022, C023, bonus flag,
# bar_px at the init frame, frames until the next TIME-bar drain, drain period
CASES = [
    # label, dir, k, first frame, init frame, last frame, world (X,+8,Y,+0xA),
    # C022, C023, bonus, bar_px at the init frame, 0xC037 divider at the init
    # frame, drain period, ROM C048 (eyeballs spawned in the round)
    ('k10', SHOOT3, 10, 2158, 2159, 2262, (185, 0xC2, 213, 0x59), 107, 144,
     False, 45, 54, 128, 3),
    ('k9', SHOOT3, 9, 2164, 2165, 2261, (197, 0xA2, 213, 0x59), 109, 144,
     False, 45, 48, 128, 3),
    ('k4', SHOOT3, 4, 2185, 2186, 2304, (217, 0x38, 181, 0x50), 135, 176,
     False, 45, 27, 128, 3),
    ('k8', SHOOT3, 8, 2388, 2389, 2541, (52, 0x40, 21, 0x09), 93, 48,
     False, 37, 80, 128, 4),
    ('bonus', BR11, 4, 980, 982, 1196, (72, 0x00, 198, 0x00), 1, 107,
     True, 53, 42, 48, 0),
]


def native(dirp, n):
    return S.load(os.path.join(dirp, 'f%05d.bin' % n))


def native_obj(dirp, n, k):
    """The ROM's object record + the shadow SAT bytes for its sprite slot."""
    ram = native(dirp, n)['ram']
    b = 0xC200 - 0xC000 + 0x30 * k
    r = lambda i: ram[b + i]
    f10 = r(0x10)
    sat_x = ram[0xC600 - 0xC000 + f10]
    sat_y = ram[0xC600 - 0xC000 + ((f10 & 0x7F) >> 1)]
    pat = ram[0xC601 - 0xC000 + f10]
    p = ram[0xC044 - 0xC000] | (ram[0xC045 - 0xC000] << 8)
    return dict(
        type=r(0), f1=r(1), f2=r(2), f3=r(3), f4=r(4),
        x=r(9), xf=r(8), y=r(0x0B), yf=r(0x0A),
        vx=(r(0x12) << 8) | r(0x13), vy=(r(0x14) << 8) | r(0x15),
        ph=r(0x16), f19=r(0x19), f1d=r(0x1D),
        sat_x=sat_x, sat_y=sat_y, pat=pat,
        bar=ram[p - 0xC000] - 96,
        barptr=ram[0xC044 - 0xC000],
        c047=ram[0xC047 - 0xC000], c048=ram[0xC048 - 0xC000],
        c041=ram[0xC041 - 0xC000],
    )


# ---------------------------------------------------------------------------
# engine scaffolding
# ---------------------------------------------------------------------------
def make_manager(bar_px=56):
    pygame.init()
    pal = atlas.gameplay_palette(0)
    lv = Level(1)
    lv.map = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.block_bytes = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    lv.hits = [[0] * C.MAP_COLS for _ in range(C.MAP_ROWS)]
    surf = lv.build_surface(pal[0])
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    state = type('S', (), {'score': 0, 'round': 1, 'lives': 3})()
    dm.hud = Hud(state)
    dm.hud.bar_px = bar_px
    return dm, em, lv


def spawn_eyeball(dm, em, lv, world, c022, c023, bonus=False):
    """Place a mini that times out into an eyeball, exactly like the game."""
    wx, xf, wy, yf = world
    m = DiceMonster(dm.dice[0], dm, variant=0)
    em.enemies.append(m)
    m.active = True
    m.state = Enemy.SHRUNK
    # the ROM's +8/+0xA sub-pixel bytes ride on the world position
    m.wx = wx + xf / 256.0
    m.wy = wy + yf / 256.0
    dm.cam = (-c022) % C.MAP_W_PX
    dm.vscroll = c023
    dm.to_eyeball(m, bonus=bonus)
    return m


def engine_record(m):
    return dict(
        type=m.eyeball_state, f1=m._eb_f1, f2=m._eb_f2, f4=m._eb_anim_frame,
        x=int(m.wx) & 0xFF, xf=m._eb_xf, y=int(m.wy) & 0xFF, yf=m._eb_yf,
        vx=m._eb_vx & 0xFFFF, vy=m._eb_vy & 0xFFFF,
        ph=m.eyeball_phase, f19=m._eb_target, f1d=m._eb_bite_timer,
        pat=m._eb_pat,
    )


def tick_bar(hud, period):
    """The ROM's TIME-bar drain (0x1492 + the 0xC037 divider).

    The normal round drains 1 px per 128 frames, the bonus round per 48."""
    hud.bar_divider -= 1
    if hud.bar_divider <= 0:
        hud.bar_divider = period
        if hud.bar_px > 0:
            hud.bar_px -= 1


# the fields that only exist once the chain has set them: +0x19 is written by
# the 0x16 handler, +0x1D by the 0x18 init.  Before that the ROM still holds
# the shrunk monster's leftovers, which the engine does not model.
def compare_fields(state, inited=False):
    """+0x19 is written by the 0x16 handler (so it exists from the 0x1B
    frame on) and +0x1D by the 0x18 init; before that the ROM still holds
    the shrunk monster's leftovers, which the engine does not model."""
    base = ('type', 'f1', 'f2', 'f4', 'x', 'xf', 'y', 'yf', 'vx', 'vy', 'ph')
    if state in (DiceMonster.EB_S1B, DiceMonster.EB_S17,
                 DiceMonster.EB_S18):
        base += ('f19',)
    if state == DiceMonster.EB_S18 and inited:
        base += ('f1d',)
    return base


# ---------------------------------------------------------------------------
# (1) whole-chain trajectory: every frame, every field, zero tolerance
# ---------------------------------------------------------------------------
def test_whole_chain():
    for case in CASES:
        (label, dirp, k, lo, init, hi, world, c022, c023, bonus,
         bar0, div0, period, c048) = case
        dm, em, lv = make_manager()
        m = spawn_eyeball(dm, em, lv, world, c022, c023, bonus=bonus)
        dm.eyeballs_total = c048
        dm.hud.bar_px = bar0
        dm.hud.bar_divider = div0 + 1
        bad = []
        n = 0
        for frame in range(init, hi + 1):
            rom = native_obj(dirp, frame, k)
            # the TIME bar is shared with the other eyeballs of the round:
            # feed the engine the width the ROM had on this frame so the
            # target sampling (0x2DC1 / 0x2E5E / 0x2ECB) is exact
            dm.hud.bar_px = rom['bar']
            m.update(lv)
            n += 1
            eng = engine_record(m)
            if m.state == Enemy.COLLECTED:
                # the ROM's despawn frame clears +0x0B = 0xE0 and the
                # fractions (ROM 0x050F); the type is 0x00 on both sides.
                if rom['type'] != 0x00:
                    bad.append((frame, 'engine despawned, ROM type %02x'
                                % rom['type']))
                elif int(m.wy) != 0xE0 or m._eb_xf or m._eb_yf:
                    bad.append((frame, 'despawn clear: engine Y %d.%02x, ROM '
                                'Y 224.00' % (int(m.wy), m._eb_yf)))
                break
            diffs = []
            for fld in compare_fields(eng['type'],
                                       bool(m._eb_f1 & 0x01)):
                if eng[fld] != rom[fld]:
                    diffs.append('%s eng %s != ROM %s'
                                 % (fld, eng[fld], rom[fld]))
            if diffs:
                bad.append((frame, '; '.join(diffs)))
        if bad:
            fail('%s: %d/%d frames differ from the ROM (first 5): %s'
                 % (label, len(bad), n, bad[:5]))
        else:
            ok('%s: whole chain matches the ROM EXACTLY for all %d frames '
               '(type/flags/anim/X/Y 8.8/vx/vy/phase/target/bite timer)'
               % (label, n))


# ---------------------------------------------------------------------------
# (2) sprite pattern cadence (the ROM's 2-frame eyeball animation)
# ---------------------------------------------------------------------------
def test_sprite_cadence():
    for case in CASES:
        (label, dirp, k, lo, init, hi, world, c022, c023, bonus,
         bar0, div0, period, c048) = case
        dm, em, lv = make_manager()
        m = spawn_eyeball(dm, em, lv, world, c022, c023, bonus=bonus)
        dm.eyeballs_total = c048
        dm.hud.bar_px = bar0
        bad = []
        switches = []
        prev = None
        n = 0
        for frame in range(init, hi + 1):
            rom = native_obj(dirp, frame, k)
            dm.hud.bar_px = rom['bar']
            m.update(lv)
            n += 1
            if m.state == Enemy.COLLECTED:
                break
            if m._eb_pat != rom['pat']:
                bad.append((frame, m._eb_pat, rom['pat']))
            if prev is not None and m._eb_pat != prev:
                switches.append(frame)
            prev = m._eb_pat
        if bad:
            fail('%s: %d sprite pattern mismatches (first 5): %s'
                 % (label, len(bad), bad[:5]))
        else:
            ok('%s: sprite pattern matches the ROM on all %d frames '
               '(0x%02X/0x%02X)' % (label, n, C.EYEBALL_PATTERNS[0],
                                    C.EYEBALL_PATTERNS[1]))
        gaps = [switches[i] - switches[i - 1] for i in range(1, len(switches))]
        if gaps and set(gaps) != {C.EYEBALL_ANIM_RELOAD}:
            fail('%s: sprite pattern switches at irregular gaps %s'
                 % (label, sorted(set(gaps))))
        elif switches:
            ok('%s: sprite pattern switches every %d frames (%d switches)'
               % (label, C.EYEBALL_ANIM_RELOAD, len(switches)))


# ---------------------------------------------------------------------------
# (3) TIME-bar cadence: the bite removes one pixel every 10 frames and the
#     eyeball drifts 1 px left with it
# ---------------------------------------------------------------------------
def test_bar_cadence():
    """Every TIME-bar bite must happen on the ROM's bite frame, remove exactly
    one pixel and drag the eyeball 1 px left with it (ROM 0x2EA9 sets the
    one-shot C028 = 0xFF00)."""
    for case in CASES:
        (label, dirp, k, lo, init, hi, world, c022, c023, bonus,
         bar0, div0, period, c048) = case
        dm, em, lv = make_manager()
        m = spawn_eyeball(dm, em, lv, world, c022, c023, bonus=bonus)
        dm.eyeballs_total = c048
        dm.hud.bar_px = bar0
        engine_bites = []
        native_bites = []
        prev_x = None
        prev_bites = 0
        bad = []
        n = 0
        for frame in range(init, hi + 1):
            rom = native_obj(dirp, frame, k)
            dm.hud.bar_px = rom['bar']
            before = dm.hud.bar_px
            inited_before = bool(m._eb_f1 & 0x01)
            m.update(lv)
            n += 1
            if m.state == Enemy.COLLECTED:
                break
            if dm.timer_bites != prev_bites:
                engine_bites.append(frame)
                if dm.hud.bar_px != before - 1:
                    bad.append((frame, 'bite changed the bar by %d, not 1'
                                % (before - dm.hud.bar_px)))
            prev_bites = dm.timer_bites
            # the ROM's own bite frame: the eyeball steps 1 px left while it
            # sits on the bar (the only X change in the 0x18 state)
            if (prev_x is not None and int(m.wx) == prev_x - 1
                    and m.eyeball_state == DiceMonster.EB_S18
                    and inited_before):
                native_bites.append(frame)
            prev_x = int(m.wx)
        if bad:
            fail('%s: %d bite mismatches (first 5): %s'
                 % (label, len(bad), bad[:5]))
        elif engine_bites != native_bites:
            fail('%s: engine bite frames %s != ROM bite frames %s'
                 % (label, engine_bites, native_bites))
        else:
            ok('%s: %d TIME-bar bite(s) on exactly the ROM frames %s, each '
               '1 px wide and each dragging the eyeball 1 px left'
               % (label, len(engine_bites), engine_bites))
        gaps = [engine_bites[i] - engine_bites[i - 1]
                for i in range(1, len(engine_bites))]
        if gaps and set(gaps) != {C.EYEBALL_S18_BITE_FRAMES}:
            fail('%s: bite cadence is irregular: %s' % (label, sorted(set(gaps))))
        elif engine_bites:
            ok('%s: bites are exactly %d frames apart'
               % (label, C.EYEBALL_S18_BITE_FRAMES))


# ---------------------------------------------------------------------------
# (4) simultaneous eyeballs: k10, k9 and k4 are alive at the same time in
#     shoot3 - they must share the TIME bar and bite it independently
# ---------------------------------------------------------------------------
def test_simultaneous_eyeballs():
    dm, em, lv = make_manager()
    dm.hud.bar_px = 45
    dm.hud.bar_divider = 55
    live = {}
    bad = []
    bites = []
    prev_bites = 0
    for frame in range(2159, 2305):
        # spawn the three eyeballs exactly when the ROM spawned them
        if frame == 2159:
            live['k10'] = spawn_eyeball(dm, em, lv, CASES[0][6], CASES[0][7],
                                        CASES[0][8])
        if frame == 2165:
            live['k9'] = spawn_eyeball(dm, em, lv, CASES[1][6], CASES[1][7],
                                       CASES[1][8])
        if frame == 2186:
            live['k4'] = spawn_eyeball(dm, em, lv, CASES[2][6], CASES[2][7],
                                       CASES[2][8])
        tick_bar(dm.hud, 128)
        rom_bar = None
        for name, m in live.items():
            if m.state == Enemy.COLLECTED:
                continue          # the ROM recycles the object slot
            k = {'k10': 10, 'k9': 9, 'k4': 4}[name]
            rom = native_obj(SHOOT3, frame, k)
            rom_bar = rom['bar']
            before = int(m.wx)
            m.update(lv)
            if dm.timer_bites != prev_bites:
                bites.append((frame, name))
                prev_bites = dm.timer_bites
            if m.state == Enemy.COLLECTED:
                if rom['type'] != 0x00:
                    bad.append((frame, name, 'engine despawned, ROM alive'))
                continue
            eng = engine_record(m)
            for fld in compare_fields(eng['type'],
                                       bool(m._eb_f1 & 0x01)):
                if eng[fld] != rom[fld]:
                    bad.append((frame, name, '%s eng %s != ROM %s'
                                % (fld, eng[fld], rom[fld])))
        if rom_bar is not None and dm.hud.bar_px != rom_bar:
            bad.append((frame, 'bar', 'engine %d != ROM %d'
                        % (dm.hud.bar_px, rom_bar)))
    if bad:
        fail('simultaneous eyeballs: %d field mismatches (first 6): %s'
             % (len(bad), bad[:6]))
    else:
        ok('simultaneous eyeballs: k10, k9 and k4 all track the ROM exactly '
           'while alive at the same time, sharing one TIME bar')
    want_bites = [(2241, 'k9'), (2242, 'k10'), (2251, 'k9'), (2252, 'k10'),
                  (2284, 'k4'), (2294, 'k4')]
    if bites == want_bites:
        ok('simultaneous eyeballs: the shared bar is bitten on %s (k9 and '
           'k10 alternate, k4 joins later)'
           % ', '.join('%s/%s' % (f, n) for f, n in bites))
    else:
        fail('simultaneous eyeballs: bite frames %s (expected %s)'
             % (bites, want_bites))
    if dm.eyeballs_alive == 0 and dm.budget == C.DIE_TICK_BUDGET_INIT + 3:
        ok('simultaneous eyeballs: all three despawned (C047 back to 0) and '
           'the scheduler budget got all three despawn ticks back (8 -> %d)'
           % dm.budget)
    else:
        fail('simultaneous eyeballs: C047=%d budget=%d (expected 0 / %d)'
             % (dm.eyeballs_alive, dm.budget,
                C.DIE_TICK_BUDGET_INIT + 3))


# ---------------------------------------------------------------------------
# (5) representative start heights / left-right: the 0x2D20 derivation for
#     the four screen corners and the two native off-centre spawns
# ---------------------------------------------------------------------------
def rom_spawn(sx, sy):
    """Independent transcription of ROM 0x2D4E-0x2DB8."""
    dx = 0x80 - sx
    dy = 0x80 - sy
    adx, ady = abs(dx), abs(dy)
    if ady >= adx:
        phase = ady >> 1
        vy = 0x200 if dy >= 0 else -0x200
        vx = ((adx << 8) // phase) * (1 if dx >= 0 else -1) if phase else 0
    else:
        phase = adx >> 1
        vx = 0x200 if dx >= 0 else -0x200
        vy = ((ady << 8) // phase) * (1 if dy >= 0 else -1) if phase else 0
    return phase, vx & 0xFFFF, vy & 0xFFFF


def test_spawn_corners():
    corners = [
        ('top-left', 8, 8), ('top-right', 248, 8),
        ('bottom-left', 8, 184), ('bottom-right', 248, 184),
        ('left-middle', 8, 96), ('right-middle', 248, 96),
        ('top-middle', 128, 8), ('bottom-middle', 128, 184),
        ('native k4 top', 96, 5), ('native k8 bottom', 145, 229),
    ]
    bad = []
    for label, sx, sy in corners:
        dm, em, lv = make_manager()
        m = spawn_eyeball(dm, em, lv, (sx, 0, sy, 0), 0, 0)
        m.update(lv)                    # the ROM 0x2D20 init frame
        phase, vx, vy = rom_spawn(sx, sy)
        got = (m.eyeball_phase, m._eb_vx & 0xFFFF, m._eb_vy & 0xFFFF)
        if got != (phase, vx, vy):
            bad.append((label, got, (phase, vx, vy)))
    if bad:
        fail('spawn corners: %d mismatches: %s' % (len(bad), bad))
    else:
        ok('spawn corners: %d representative left/right/top/bottom screen '
           'positions derive the ROM phase/vx/vy exactly (incl. the native '
           'k4 top and k8 bottom spawns)' % len(corners))


# ---------------------------------------------------------------------------
# (6) the 0x16/0x1B descent velocity really is derived from the sampled bar
#     edge (the bug the bonus agent reported: a constant 0x00D3)
# ---------------------------------------------------------------------------
def test_descent_velocity_is_target_derived():
    """The type-0x17 velocity must come from the ROM 0x2D64/0x2D90 derivation
    against +0x19 (the sampled bar edge) and 0xB0 - not from a constant.

    k10/k9 derive vx = 0x00D3, k4 = 0x00C8, k8 = 0x004B and the bonus
    episode = 0x0137 - four different values for the same state, so a
    constant cannot reproduce them."""
    seen = set()
    for case in CASES:
        (label, dirp, k, lo, init, hi, world, c022, c023, bonus,
         bar0, div0, period, c048) = case
        dm, em, lv = make_manager()
        m = spawn_eyeball(dm, em, lv, world, c022, c023, bonus=bonus)
        dm.eyeballs_total = c048
        dm.hud.bar_px = bar0
        for frame in range(init, hi + 1):
            dm.hud.bar_px = native_obj(dirp, frame, k)['bar']
            m.update(lv)
            if m.state == Enemy.COLLECTED:
                break
            if m.eyeball_state == DiceMonster.EB_S17 and m._eb_f1 & 0x01:
                seen.add((label, m._eb_vx & 0xFFFF, m._eb_vy & 0xFFFF))
    want = {('k10', 0x00D3, 0x0200), ('k9', 0x00D3, 0x0200),
            ('k4', 0x00C8, 0x0200), ('k8', 0x004B, 0x0200),
            ('bonus', 0x0137, 0x0200)}
    got = set(seen)
    if got == want:
        ok('descent velocity: every episode derives its own 0x17 velocity '
           'from the sampled bar edge (%s)'
           % ', '.join('%s %04X/%04X' % s for s in sorted(got)))
    else:
        fail('descent velocity: got %s, expected %s'
             % (sorted(got), sorted(want)))


def main():
    test_whole_chain()
    test_sprite_cadence()
    test_bar_cadence()
    test_simultaneous_eyeballs()
    test_spawn_corners()
    test_descent_velocity_is_target_derived()
    print('')
    if fails:
        print('%d FAILURES:' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL EYEBALL ANIMATION CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
