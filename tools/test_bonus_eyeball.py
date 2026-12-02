#!/usr/bin/env python3
"""Bonus-round snail eyeball: the shared fly-away chain + the TIME-bar bite.

Ground truth: the Gearsystem oracle session /tmp/br11 (bonus round, snail
reveal at f980) and the ROM disassembly /workspace/analysis/disasm/teddyboy.asm:

  * ROM 0x3E6D/0x3EFF  the snail reveal spawns object type 0x1A at
    X = rec+5 = (col+1)*8, Y = rec+6+6 = row*8+6 (WORLD coordinates).
    Measured /tmp/br11 f980: rec 17 (col 8, row 24) -> X=72, Y=198.
  * ROM 0x3F5F         the 0x1A handler turns the object into the SHARED
    type-0x10 eyeball one frame later (measured f981: type 0x10, X/Y unchanged).
  * ROM 0x2CF2/0x2D20  the shared anchor: the position is taken from the
    object's sprite SAT bytes (screen space) and the fly-away phase/velocity
    are derived from the distance to the screen centre (0x80, 0x80):
    phase = major/2, the major axis gets +-2 px/f, the minor axis
    (minor<<8)/(major/2).  Measured /tmp/br11 f982: phase 27, vx 0x0200,
    vy 0x015E, X=73, Y=91.
  * ROM 0x2DC1/0x2EFA/0x2E30/0x2E82  the shared 0x16 -> 0x1B -> 0x17 -> 0x18
    chain (measured f1009-f1035), ending on the TIME bar (Y=176).
  * ROM 0x2ECB/0x2ED8  the type-0x18 init: X = *(0xC044)+8 (the LIVE bar
    edge), Y = 0xB0, +0x1D = 0x0A.  In the bonus round (0xC016 == 0x86) the
    init takes the 0x2ED8 branch: the bite phase is a FIXED 0x10 (16) - the
    normal-play (min(C048,8)+1)/2+1 formula does not apply, because 0xC047 /
    0xC048 are never incremented here (0x1EC4 is normal-play only; measured
    /tmp/br11: C047 stays 00 and wraps to FF at the 0x2EBB despawn).
  * ROM 0x2E82/0x2EB8  the bite: every 10 frames the phase is decremented,
    +0x1D is reloaded with 0x0A, the one-shot velocity C028 = 0xFF00 (X -= 1)
    and the SHARED bar routine is called - in the bonus the 0x2EB8 branch jumps
    to l3955h (the bonus bar routine: `dec (hl)` = one bar pixel).  Measured
    /tmp/br11: 15 bites at f1046, f1056, ... f1186 and the despawn at f1196.

The native per-frame trace lives in evidence/bonus_eyeball_trace.json (the
/br11 object k4 = 0xC2C0 record + the TIME-bar pointer 0xC044).

Checks:
  (a) the reveal spawns an ACTIVE eyeball at the ROM position (72, 198) and
      it is NOT a chain slot (0xCE00 untouched, C04F bit2 set);
  (b) the whole chain reproduces the native frame-exact X/Y trajectory,
      the live bar edge and the bar width (1 px per 10 frames + the normal
      48-frame drain);
  (c) the bite cadence/amount: 15 bites of 1 px, the eyeball's X drift of
      -1 px per bite, and the despawn on the 16th tick;
  (d) the bonus-only bite phase 0x10 and the untouched 0xC047/0xC048;
  (e) the eyeball is HARMLESS on contact (the shared chain never calls the
      player-contact test 0x066B);
  (f) the tally / round advancement are not corrupted: the chain, the score
      and the C04F flags stay exactly as they were, the TIME-bar exit still
      runs the ROM chain tally and hands over to the next round;
  (g) two snails in one round give two live eyeballs that both nibble.

Usage: SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
       python3 tools/test_bonus_eyeball.py
"""
import json
import os
import random
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import main as game  # noqa: E402
from input import Input  # noqa: E402
from game.audio import Audio  # noqa: E402
from game.enemy import Enemy  # noqa: E402
import game.constants as C  # noqa: E402
from scenes.bonusround import BonusEyeball  # noqa: E402
from game.dice import DiceMonster  # noqa: E402

SEED = 0xB0
TRACE = os.path.join(BASE, 'evidence', 'bonus_eyeball_trace.json')

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


def check(cond, msg, detail=''):
    if cond:
        ok(msg)
    else:
        fail(msg + ((' :: ' + str(detail)) if detail else ''))
    return cond


# --------------------------------------------------------------------------
# native trace (evidence/bonus_eyeball_trace.json, extracted from /tmp/br11)
# --------------------------------------------------------------------------
def load_trace():
    with open(TRACE) as fh:
        rows = json.load(fh)
    return {r['frame']: r for r in rows}


def build():
    pygame.init()
    random.seed(SEED)
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    return app, screen


def fresh_bonus(app):
    """Enter the bonus round with the ROM item randomiser under a fixed seed."""
    br = app.scenes['bonusround']
    random.seed(SEED)
    br.enter()
    return br


def native_bar_px(row):
    """The native TIME-bar width in pixels from the bar pointer's cell X byte.

    ROM sub_145F: the 7 bar cells sit at X = 0x68..0x98 and 0xC044 points at
    the X byte of the rightmost VISIBLE cell, so the visible width is
    cellX - TIMER_X + 8 (the full bar is 0x98 -> 56 px)."""
    return row['bar_cell_x'] - C.TIMER_X + 8


def py_state(eb):
    """The ROM object type of the engine's eyeball state."""
    if eb.state == BonusEyeball.EB_BONUS_SPAWN:
        return 0x1A
    if eb.state == Enemy.COLLECTED:
        return 0x00                 # the 0x2EBB despawn
    return eb.eyeball_state


def py_record(eb):
    """The ROM object record fields the engine models (game/dice.py)."""
    return dict(type=eb.eyeball_state, x=int(eb.wx) & 0xFF,
                y=int(eb.wy) & 0xFF, vx=eb._eb_vx & 0xFFFF,
                vy=eb._eb_vy & 0xFFFF, ph=eb.eyeball_phase,
                f1d=eb._eb_bite_timer)


# --------------------------------------------------------------------------
def main():
    trace = load_trace()
    app, screen = build()
    br = fresh_bonus(app)

    # ---- 1. the reveal spawns an ACTIVE eyeball at the ROM position ------
    br.items[17] = 7                       # ROM rec 17: map row 24, col 8
    br.dice[17].item = 7
    # /tmp/br11 camera at the reveal: hscroll 1 (cam = -1), vscroll 107
    br.cam = (-1) % C.MAP_W_PX
    br.player.vscroll = 107
    f980 = trace[980]
    br.hud.bar_px = native_bar_px(f980)
    br.hud.bar_divider = f980['c037']
    br._shoot_die(17)
    if not check(len(br.eyeballs) == 1,
                 'snail reveal spawns one bonus eyeball',
                 'eyeballs=%r' % (br.eyeballs,)):
        return 1
    eb = br.eyeballs[0]
    check((eb.wx, eb.wy) == (f980['x'], f980['y']),
          'eyeball spawns at the ROM 0x3EFF position (X=%d, Y=%d)'
          % (f980['x'], f980['y']),
          'engine (%d,%d)' % (eb.wx, eb.wy))
    check(py_state(eb) == 0x1A,
          'the spawned object starts as ROM type 0x1A', hex(py_state(eb)))
    check(br.chain == [] and br.c04e == 0,
          'the snail takes NO chain slot (ROM 0xCE00 untouched)',
          'chain=%r c04E=%d' % (br.chain, br.c04e))
    check(bool(br.c04f & 4), 'the snail sets C04F bit2 (ROM 0x3E6D)',
          'c04F=%02X' % br.c04f)

    # ---- 2. the frame-exact replay against the native trace -------------
    # update #1 = native f981 (the 0x3F5F flip), update #k = native f(980+k).
    inp = Input()
    mism = []
    mism_bar = []
    states = []
    for i in range(1, 230):
        nf = 980 + i
        if nf not in trace:
            break
        nat = trace[nf]
        inp.update()
        br.update(inp)
        br.draw(screen)
        if br.eyeballs:
            eb = br.eyeballs[0]
            t = py_state(eb)
            rec = py_record(eb)
            if t != nat['type']:
                mism.append((nf, 'type', t, nat['type']))
            if i >= 2:
                # f981 is the 0x3F5F flip frame: the shared to_eyeball()
                # already anchors the position there, while the native object
                # still holds its pre-anchor world bytes.  From the 0x2D20
                # anchor frame (f982) on, every field must match exactly.
                for fld, eng, rom in (('x', rec['x'], nat['x']),
                                      ('y', rec['y'], nat['y']),
                                      ('vx', rec['vx'], nat['vx']),
                                      ('vy', rec['vy'], nat['vy'])):
                    if eng != rom:
                        mism.append((nf, fld, eng, rom))
            if br.hud.bar_px != native_bar_px(nat):
                mism_bar.append((nf, br.hud.bar_px, native_bar_px(nat)))
            states.append((nf, t))
        else:
            if nat['type'] != 0x00:
                mism.append((nf, 'engine despawned, ROM type', nat['type']))
            if br.hud.bar_px != native_bar_px(nat):
                mism_bar.append((nf, br.hud.bar_px, native_bar_px(nat)))
    check(not mism,
          'the shared fly-away reproduces the native X/Y/vx/vy trajectory '
          'frame-exact (%d frames, /tmp/br11 f982-f1196, driven through the '
          'real bonus scene)' % (len(states) - 1),
          'mismatches: %r' % (mism[:4],))
    check(not mism_bar,
          'the TIME-bar width matches the native bar (bites + 48f drain)',
          'mismatches: %r' % (mism_bar[:4],))

    # the chain of states, as the ROM ran it (the 0x1A spawn frame included)
    chain = [(980, 0x1A)]
    for nf, t in states:
        if chain[-1][1] != t:
            chain.append((nf, t))
    native_chain = []
    prev = None
    for nf in sorted(trace):
        if nf < 980:
            continue
        t = trace[nf]['type']
        if t != prev:
            native_chain.append((nf, t))
            prev = t
    check([c[1] for c in chain] == [c[1] for c in native_chain],
          'the engine runs the same type sequence as the native run',
          'engine=%r native=%r' % (chain, native_chain))
    check([c[0] for c in chain] == [c[0] for c in native_chain],
          'every type transition happens on the native frame',
          'engine=%r native=%r' % (chain, native_chain))

    # ---- 3. the bite cadence and amount --------------------------------
    bites = [nf for nf, t in states if t == 0x18]
    # the native bite frames: the frames where the bar cell X byte drops
    native_bites = []
    prev_cell = trace[980]['bar_cell_x']
    for nf in sorted(trace):
        if nf < 980:
            continue
        cell = trace[nf]['bar_cell_x']
        if cell < prev_cell:
            native_bites.append(nf)
        prev_cell = cell
    # the 48-frame drain also drops the cell - the engine's own bar_divider
    # replays the same divider, so the engine's bar width is the reference.
    check(br.eyeball_host.timer_bites == 15,
          'the eyeball bit 15 times (ROM 0x2E92 phase 0x10 - 1 despawn tick)',
          'timer_bites=%d' % br.eyeball_host.timer_bites)
    check(br.eyeball_host.eyeballs_alive == 0 and
          br.eyeball_host.bonus_round,
          'the bonus host is flagged (0x2ED8 bite phase) and its live counter '
          'is back to 0 after the despawn (the shared to_eyeball also bumps '
          'C048 on the bonus path - inert here, the ROM 0x2ED8 branch keys '
          'off the game state, not off C048)',
          'alive=%d total=%d bonus=%r'
          % (br.eyeball_host.eyeballs_alive, br.eyeball_host.eyeballs_total,
             br.eyeball_host.bonus_round))
    check(not br.eyeballs,
          'the eyeball despawns itself (ROM 0x2EBB) at the native frame',
          'eyeballs=%r' % (br.eyeballs,))

    # ---- 4. the bonus-only bite phase 0x10 ------------------------------
    br = fresh_bonus(app)
    br.items[0] = 7
    br.dice[0].item = 7
    br._shoot_die(0)
    eb = br.eyeballs[0]
    inp = Input()
    for _ in range(3):
        inp.update()
        br.update(inp)
    check(eb.state == DiceMonster.EYEBALL and
          br.eyeball_host.bonus_round,
          'the bonus eyeball runs the shared chain and the host is flagged')
    # fly it to the bar and check the init (first 0x18 frame: +0x01 bit0 = 0)
    eb.eyeball_state = eb.EB_S18
    eb._eb_f1 = 0
    before = br.hud.bar_px
    inp.update()
    br.update(inp)
    check(eb.eyeball_phase == 0x10,
          'the bonus bite phase is the ROM 0x2ED8 value 0x10 (16)',
          'phase=%d' % eb.eyeball_phase)
    check(eb._eb_bite_timer == C.EYEBALL_S18_BITE_FRAMES,
          'the bite timer reloads 0x0A (ROM 0x2EF1)',
          'tb=%d' % eb._eb_bite_timer)
    check(eb.wy == C.EYEBALL_BAR_Y,
          'the eyeball sits on the TIME bar (Y=176, ROM 0x2ED4)',
          'y=%d' % eb.wy)
    check(eb.wx == br.hud.bar_right,
          'the eyeball snaps to the LIVE bar edge (ROM 0x2ECB: *(0xC044)+8)',
          'x=%d edge=%d' % (eb.wx, br.hud.bar_right))
    # one bite = one bar pixel, 10 frames apart, with the X drift
    x0 = eb.wx
    for _ in range(C.EYEBALL_S18_BITE_FRAMES + 1):
        inp.update()
        br.update(inp)
    check(br.hud.bar_px == before - 1,
          'one bite removes exactly one TIME-bar pixel (ROM l3955h)',
          'bar_px %d -> %d' % (before, br.hud.bar_px))
    check(eb.wx == x0 - 1,
          'the eyeball drifts 1 px left per bite (ROM 0x2EB2: C028 = 0xFF00)',
          'x %d -> %d' % (x0, eb.wx))
    check(eb.eyeball_phase == 0x10 - 1,
          'the bite phase counts down (ROM 0x2E92)',
          'phase=%d' % eb.eyeball_phase)

    # ---- 5. eyeball contact is harmless (ROM 0x066B is never called) ----
    br = fresh_bonus(app)
    br.items[0] = 7
    br.dice[0].item = 7
    br._shoot_die(0)
    eb = br.eyeballs[0]
    inp = Input()
    inp.update()
    br.update(inp)
    # put the eyeball exactly on the player (screen 120, 86)
    eb.wx = br.player.x
    eb.wy = br.player.y
    inp.update()
    br.update(inp)
    check(br.mode == 'play' and not (br.c04f & 2),
          'the eyeball is harmless on contact (the shared chain has no 0x066B)',
          'mode=%r c04F=%02X' % (br.mode, br.c04f))
    check(not br.special_120 and br.total == 0,
          'no SPECIAL BONUS is awarded for the eyeball',
          'special=%r total=%d' % (br.special_120, br.total))

    # ---- 6. the tally / round advancement are not corrupted -------------
    br = fresh_bonus(app)
    app.state.score = 0
    # reveal 4 prizes and one snail, then let the eyeball fly and despawn
    seq = [1, 1, 2, 3, 7]
    for item in seq:
        k = next(d.index for d in br.dice if not d.shot and d.item == item)
        br.dice[k].item = item
        br._shoot_die(k)
    chain_before = list(br.chain)
    score_before = app.state.score
    c04e_before = br.c04e
    inp = Input()
    for _ in range(260):                 # the whole fly-away + despawn
        inp.update()
        br.update(inp)
    check(br.chain == chain_before and br.c04e == c04e_before,
          'the eyeball does not touch the chain slots (0xCE00)',
          'chain=%r' % (br.chain,))
    check(app.state.score == score_before,
          'the eyeball awards no points',
          'score %d -> %d' % (score_before, app.state.score))
    check(not (br.c04f & 1) and br.mode == 'play',
          'the eyeball does not end the round by itself',
          'c04F=%02X mode=%r' % (br.c04f, br.mode))
    # now the TIME bar runs out -> the ROM tally
    out = []
    for _ in range(4000):
        inp.update()
        nxt = br.update(inp)
        if nxt:
            out.append(nxt)
            break
    check(br.mode == 'tally' and bool(br.c04f & 1),
          'the TIME-bar exit still starts the tally (ROM 0x363A)',
          'mode=%r c04F=%02X' % (br.mode, br.c04f))
    # chain [1,1,2,3]: a pair of 1s (1000) + solos of 2 (800) and 3 (1000)
    check(br.total == 2800 and app.state.score == 2800,
          'the tally is the untouched ROM chain score (2800)',
          'total=%d score=%d' % (br.total, app.state.score))
    check(br.per_item == [1000, 800, 1000, 0, 0, 0],
          'the per-item tally is unchanged by the eyeball',
          'per_item=%r' % (br.per_item,))
    round_before = app.state.round
    out = []
    for _ in range(400):
        inp.update()
        nxt = br.update(inp)
        if nxt:
            out.append(nxt)
            break
    check(out == ['intro'] and app.state.round == round_before + 1,
          'the tally hands over to the next round (ROM 0x37CD: C016 = 3)',
          'out=%r round %d -> %d' % (out, round_before, app.state.round))

    # ---- 7. two snails -> two live eyeballs, both nibbling --------------
    br = fresh_bonus(app)
    for k in (0, 12):
        br.dice[k].item = 7
        br._shoot_die(k)
    check(len(br.eyeballs) == 2,
          'two snail reveals give two live eyeballs',
          'eyeballs=%d' % len(br.eyeballs))
    inp = Input()
    for _ in range(2):
        inp.update()
        br.update(inp)
    check(all(e.state == DiceMonster.EYEBALL for e in br.eyeballs),
          'both eyeballs run the shared chain')
    # fly both to the bar and let them bite
    for e in br.eyeballs:
        e.eyeball_state = e.EB_S18
        e._eb_f1 = 0
    before = br.hud.bar_px
    for _ in range(C.EYEBALL_S18_BITE_FRAMES + 1):
        inp.update()
        br.update(inp)
    check(br.hud.bar_px == before - 2,
          'both eyeballs nibble the bar (1 px each per 10 frames)',
          'bar_px %d -> %d' % (before, br.hud.bar_px))

    # ---- 8. the ROM bonus TIME-exhaustion threshold ----------------------
    # ROM l3955h (the bonus bar routine - the per-frame drain 0x3951 and the
    # snail eyeball's bite 0x2EB8 both call it):
    #   ld hl,(0c044h) / dec (hl) / ld a,(hl) / and 007h / ret nz
    #   ld a,l / cp 082h / jp z,l363ah        -> the tally
    # The pointer 0xC044 walks the seven cells of sub_145F backwards; 0xC682
    # is the SECOND cell, so six whole cells (48 px) are eaten and ONE cell
    # (8 px) is still on the bar when the bonus ends.
    exh = json.load(open(os.path.join(BASE, 'evidence',
                                      'bonus_bar_exhaustion.json')))
    native_last = exh['dumps_tail'][-1]
    check(native_last['c044'] == 0xC682 and
          native_last['cell_x'] == C.TIMER_X and
          native_last['bar_px'] == C.BONUS_BAR_EXHAUSTED_PX,
          'native: the bonus bar ends at 0xC682 / X=0x68 = one cell left '
          '(/tmp/br13, last 0x86 frame)',
          'native=%r' % (native_last,))
    check(C.BONUS_BAR_EXHAUSTED_PX == C.TILE,
          'the engine threshold is exactly one cell (8 px)',
          'threshold=%d' % C.BONUS_BAR_EXHAUSTED_PX)

    # the drain takes the bar to the threshold and the tally starts there
    br = fresh_bonus(app)
    app.state.score = 0
    k = next(d.index for d in br.dice if not d.shot and d.item == 1)
    br.dice[k].item = 1
    br._shoot_die(k)
    br.hud.bar_px = C.BONUS_BAR_EXHAUSTED_PX + 1
    br.hud.bar_divider = 1
    inp = Input()
    inp.update()
    br.update(inp)
    check(br.hud.bar_px == C.BONUS_BAR_EXHAUSTED_PX,
          'the bonus TIME bar stops at the ROM threshold (8 px, not 0)',
          'bar_px=%d' % br.hud.bar_px)
    check(br.mode == 'tally' and bool(br.c04f & 1),
          'the exhaustion enters the tally on that frame (ROM 0x3951 -> 0x363A)',
          'mode=%r c04F=%02X' % (br.mode, br.c04f))
    check(br.total == 400 and app.state.score == 400,
          'the exhaustion tally scores the chain exactly once (one item 1)',
          'total=%d score=%d' % (br.total, app.state.score))
    round_before = app.state.round
    out = []
    for _ in range(400):
        inp.update()
        nxt = br.update(inp)
        if nxt:
            out.append(nxt)
            break
    check(out == ['intro'] and app.state.round == round_before + 1,
          'the exhaustion tally hands over to the next round (ROM 0x37CD)',
          'out=%r round %d -> %d' % (out, round_before, app.state.round))

    # the eyeball's bite can be the one that empties the bar (ROM 0x2EB8 ->
    # l3955h -> 0x363A): the tally starts on the bite frame
    br = fresh_bonus(app)
    app.state.score = 0
    br.items[0] = 7
    br.dice[0].item = 7
    br._shoot_die(0)
    eb = br.eyeballs[0]
    inp = Input()
    for _ in range(2):
        inp.update()
        br.update(inp)
    eb.eyeball_state = eb.EB_S18
    eb._eb_f1 = 0
    br.hud.bar_px = C.BONUS_BAR_EXHAUSTED_PX + 1
    br.hud.bar_divider = C.BONUS_TICK_FRAMES_PER_PX      # no drain this window
    for _ in range(C.EYEBALL_S18_BITE_FRAMES + 1):
        inp.update()
        br.update(inp)
        if br.mode != 'play':
            break
    check(br.hud.bar_px == C.BONUS_BAR_EXHAUSTED_PX,
          "the eyeball's bite stops at the ROM threshold too",
          'bar_px=%d' % br.hud.bar_px)
    check(br.mode == 'tally',
          "the bite that reaches the threshold starts the tally (ROM 0x2EB8)",
          'mode=%r' % br.mode)

    # normal play keeps its own rule (hud.time_up() = bar_px <= 0)
    from game.hud import Hud
    hud = Hud(br.state)
    hud.bar_px = C.BONUS_BAR_EXHAUSTED_PX
    check(not hud.time_up(),
          'normal play is untouched: the shared TIME bar still runs to 0 px '
          '(Hud.time_up = bar_px <= 0)',
          'bar_px=%d time_up=%r' % (hud.bar_px, hud.time_up()))
    hud.bar_px = 0
    check(hud.time_up(),
          'normal play still ends its round at 0 px',
          'bar_px=%d time_up=%r' % (hud.bar_px, hud.time_up()))

    print('')
    if fails:
        print('== %d FAILURE(S) ==' % len(fails))
        for f in fails:
            print('   ' + f)
        return 1
    print('== all bonus eyeball checks passed ==')
    return 0


if __name__ == '__main__':
    sys.exit(main())
