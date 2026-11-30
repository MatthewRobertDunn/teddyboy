#!/usr/bin/env python3
"""Headless integration test: bonus round -> tally -> next round, driven
through the REAL App.set_scene transition (app scenes dict, app state).

The ROM flow (bonus_round.md sec 6 + teddyboy.asm 0x363A/0x369E/0x37CD):
  * normal end (12 prizes or TIME out): the 0x36D3 chain scan + 0x378D add
    the total to the score EXACTLY ONCE while the tally screen is up, then
    0x37CD sets C016 = 3 -> straight to the next round.  The per-item
    "BONUS GAME" screen is the only bonus-round screen; the round tally
    (TIME/ENEMIES/SPECIAL/TOTAL) is NOT shown and nothing is re-added
    (measured /tmp/br8: score C010..C012 = 31800 with C016 = 0x85).
  * denden death: 0x369E jumps to 0x37D3 BEFORE the 0x36D3 scan, so only the
    SPECIAL BONUS 120 (table index 17) is scored (measured /tmp/br7: total
    BCD 12 only), added once (0x3848), then 0x37CD -> next round.

So the engine must apply every category exactly once and go
BonusRoundScene -> intro (next round), with state.bonus untouched.

Scenarios: (a) golden 31800 chain, (b) partial chain via the real TIME-bar
exit, (c) denden death with a revealed prize = 120 only, (d) perfect chain
(88000 + PERFECT 1,000,000, BCD-wrapped by the 6-digit score, ROM 0x378D).
Also asserts the score does not change on a start press that skips the
tally screen, on a start held through it, or on a re-entry of the
bonusround scene (enter() resets the per-round state; the score must not be
re-added).

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bonus_handoff.py
"""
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
import game.constants as C  # noqa: E402

SEED = 0xB0
TIMEOUT_FRAMES = 4000              # > the ~2760-frame TIME-bar drain
# ROM 0x378D wraps the 3-byte BCD score: 1,088,000 -> +88,000
PERFECT_SCORE = 88000
# 12 prizes + one snail reveal interleaved (no chain slot): the ROM-verified
# golden chain (/tmp/br8), total 31800.
GOLDEN = [1, 1, 2, 3, 4, 5, 6, 7, 2, 2, 3, 1, 6]


# --------------------------------------------------------------------------
# harness (same deterministic 12-slot discipline as tools/test_bonus_round.py)
# --------------------------------------------------------------------------
def build():
    pygame.init()
    random.seed(SEED)              # the bonus item randomiser uses `random`
    app = game.App(dict(scale=2, crt=False, fullscreen=False, mute=True),
                   headless=True)
    app.audio = Audio()
    app.audio.muted = True
    app.build_scenes()
    screen = pygame.Surface((C.NATIVE_W, C.NATIVE_H))
    inp = Input(scripted=[(30, 34, 'start')])
    return app, screen, inp


def step_app(app, screen, inp):
    """One REAL App frame: update + set_scene handover + draw."""
    inp.update()
    nxt = app.scene.update(inp)
    if nxt and nxt in app.scenes:
        app.set_scene(nxt)
    app.scene.draw(screen)
    return nxt


def run_until_play(app, screen, inp, limit=400):
    for _ in range(limit):
        step_app(app, screen, inp)
        if app.scene.name == 'play':
            return True
    return False


def force_bonus_clear(app, screen, inp):
    """Round-2 clear -> the real play scene hands over to bonusround."""
    ps = app.scenes['play']
    app.state.round = 2
    app.state.score = 0
    ps.mode = 'clearing'
    ps.timer = 0
    ps.state.dice_bonus = True
    for _ in range(C.CLEARING_FRAMES + 10):
        step_app(app, screen, inp)
    return app.scene.name == 'bonusround'


def fresh_round(br, items):
    """Re-init the bonus round (what the app does on scene entry) and set
    controlled die items.  Item ids only - the ROM faces stay as they are."""
    random.seed(SEED)              # enter() runs the (seeded) randomiser
    br.enter()
    assert len(br.dice) == len(items)
    br.items = list(items)
    for die, item in zip(br.dice, items):
        die.item = item
    assert br.chain == [] and br.c04e == 0 and br.c04f == 0


def enter_bonus(app, br, items):
    """Enter the bonus round through the REAL app transition and set
    controlled die items (fresh_round re-runs enter() with the fixed seed)."""
    app.set_scene('bonusround')
    fresh_round(br, items)


def shoot_reveal(br, wanted):
    """ROM sub_3E3B: one reveal per shot, in `wanted` order.  Reveals stop at
    the 12-prize end condition (C04F bit0, ROM 0x3EAE) and snail/denden ids
    (7/8) never enter the 12 chain slots."""
    wi = 0
    while wi < len(wanted):
        assert not (br.c04f & 1), 'revealed past the 12-prize end condition'
        item = wanted[wi]
        k = next((d.index for d in br.dice
                  if not d.shot and d.item == item), None)
        assert k is not None, 'no unshot die with item %r (step %d)' % (
            item, wi)
        br._shoot_die(k)
        wi += 1                     # 7/8 reveals are consumed too (no slot)
        assert len(br.chain) <= C.BONUS_CHAIN_SLOTS
        assert br.c04e == len(br.chain)
    assert all(1 <= it <= 6 for it in br.chain), \
        'snail/denden ids leaked into the chain: %r' % (br.chain,)
    return len(br.chain)


def idle_input():
    inp = Input()
    inp.update()
    return inp


def settle(br, screen, frames=140):
    """Idle frames so the player lands on the platform before shooting."""
    inp = idle_input()
    for _ in range(frames):
        br.update(inp)
        br.draw(screen)


def expect(cond, fails, msg):
    if not cond:
        fails.append(msg)


def hand_to_next(app, screen, br, tag, fails, want_score):
    """Run the tally/message screen to its REAL handover via app.set_scene;
    assert the handover name and that the score does not change."""
    hand = None
    for _ in range(C.BONUS_TALLY_FRAMES + 2):
        hand = step_app(app, screen, Input())
        if hand:
            break
    expect(hand == 'intro', fails,
           '%s: tally handover was %r, expected intro' % (tag, hand))
    expect(app.state.score == want_score, fails,
           '%s: score %d after the handover, expected %d (added once)'
           % (tag, app.state.score, want_score))
    expect(app.scene.name == 'intro', fails,
           '%s: scene %s after the handover, expected intro'
           % (tag, app.scene.name))
    return hand


def card_to_play(app, screen, tag, fails, want_score):
    """Run the intro card to the next play round; assert the final score."""
    for _ in range(C.CARD_DURATION + 2):
        step_app(app, screen, Input())
    expect(app.scene.name == 'play', fails,
           '%s: scene %s after the intro card, expected play'
           % (tag, app.scene.name))
    expect(app.state.score == want_score, fails,
           '%s: final score %d, expected %d (double add!)'
           % (tag, app.state.score, want_score))


def main():
    fails = []
    app, screen, inp = build()
    if not run_until_play(app, screen, inp):
        print('FAIL: never reached the play scene')
        return 1
    if not force_bonus_clear(app, screen, inp):
        print('FAIL: round 2 clear did not enter bonusround (got %r)'
              % app.scene.name)
        return 1
    br = app.scenes['bonusround']
    print('OK  round 2 clear -> bonusround scene (round=%d, score=%d)'
          % (app.state.round, app.state.score))

    # ================================================== (a) golden 31800
    # 12 prizes + one snail reveal interleaved (no chain slot), natural
    # 12-prize end -> tally -> intro -> play.  ROM /tmp/br8: total 31800.
    enter_bonus(app, br, GOLDEN + [7] * (len(br.dice) - len(GOLDEN)))
    app.state.score = 0
    shoot_reveal(br, GOLDEN)
    expect(br.chain == [1, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 6], fails,
           'golden: chain %r' % (br.chain,))
    expect(app.state.score == 0, fails,
           'golden: score %d already changed before the tally (must be 0)'
           % app.state.score)
    step1 = br.update(idle_input())                # 12th prize -> tally
    expect(step1 is None and br.mode == 'tally', fails,
           'golden: 12-prize end did not start the tally (step=%r mode=%r)'
           % (step1, br.mode))
    expect(app.state.score == 31800 and br.total == 31800, fails,
           'golden: after the tally score=%d total=%d, expected 31800/31800'
           % (app.state.score, br.total))
    for _ in range(10):                            # tally frames tick
        step_app(app, screen, idle_input())
    expect(app.scene.name == 'bonusround' and app.state.score == 31800,
           fails, 'golden: score drifted on the tally screen (%s, %d)'
           % (app.scene.name, app.state.score))
    hand_to_next(app, screen, br, 'golden', fails, 31800)
    expect(app.state.bonus is None, fails,
           'golden: state.bonus was set (%r) - the round tally must be '
           'bypassed' % (app.state.bonus,))
    expect(app.state.round == 3, fails,
           'golden: round %d after the handover, expected 3' % app.state.round)
    card_to_play(app, screen, 'golden', fails, 31800)
    print('OK  (a) golden: 31800 added once -> intro (round 3) -> play')

    # ============== (b) partial chain via the REAL TIME-bar exit
    enter_bonus(app, br, [4] + [7] * (len(br.dice) - 1))
    app.state.score = 0
    settle(br, screen)
    shoot_reveal(br, [4])
    expect(br.chain == [4], fails, 'partial: chain %r' % (br.chain,))
    frames = 0
    while frames < TIMEOUT_FRAMES and br.mode != 'tally':
        step_app(app, screen, Input())             # real 48 frames/px drain
        frames += 1
    expect(br.mode == 'tally', fails,
           'partial: TIME-bar exit did not start the tally (mode=%r after '
           '%d frames)' % (br.mode, frames))
    expect(br.c04f & 1, fails,
           'partial: TIME-bar exit did not set C04F bit0')
    expect(app.state.score == 2000 and br.total == 2000, fails,
           'partial: after the tally score=%d total=%d, expected 2000/2000'
           % (app.state.score, br.total))
    hand_to_next(app, screen, br, 'partial', fails, 2000)
    card_to_play(app, screen, 'partial', fails, 2000)
    print('OK  (b) partial chain: TIME exit after %d frames, 2000 added once'
          % frames)

    # ==================== (c) denden death with a revealed prize = 120 only
    items = [7] * len(br.dice)
    items[0] = 3                    # one prize -> chain [3]
    items[8] = 8                    # the denden (map row 14 = player's row)
    enter_bonus(app, br, items)
    app.state.score = 0
    settle(br, screen)
    shoot_reveal(br, [3])
    br._shoot_die(8)
    expect(br.denden is not None, fails, 'death: denden not spawned')
    walker = Input(scripted=[(0, 60, 'right')])
    # the denden sits on the die that was just broken; with the ROM map the
    # resting player is boxed in by the bottom die row, so move the world so
    # the denden is at the player's sprite (a real sprite-to-sprite contact,
    # ROM 0x066B) and step one frame through the normal update path.
    br.cam = (br.denden[0] - br.player.x) % C.MAP_W_PX
    br.player.vscroll = (br.denden[1] - br.player.y) % C.VSCROLL_WRAP
    contact = None
    for f in range(120):
        walker.update()
        br.update(walker)
        br.draw(screen)
        if br.death:
            contact = f
            break
    expect(contact is not None, fails,
           'death: contact with the denden did not kill the player')
    expect(app.state.score == 120 and br.total == 0, fails,
           'death: at contact score=%d total=%d, expected 120/0 '
           '(the 120 added once, chain not scored)' % (app.state.score,
                                                       br.total))
    for _ in range(10):                            # message frames tick
        step_app(app, screen, walker)
    expect(app.state.score == 120, fails,
           'death: score %d on the message screen, expected 120'
           % app.state.score)
    hand_to_next(app, screen, br, 'death', fails, 120)
    expect(br.total == 120 and br.special_120, fails,
           'death: total=%d special_120=%s, expected 120/True'
           % (br.total, br.special_120))
    expect(not any(br.per_item), fails,
           'death: per-item values %s must stay 0 (ROM 0x369E skips the '
           'chain scan)' % (br.per_item,))
    expect(app.state.bonus is None, fails,
           'death: state.bonus was set (%r) - must be bypassed'
           % (app.state.bonus,))
    card_to_play(app, screen, 'death', fails, 120)
    print('OK  (c) death: SPECIAL BONUS 120 only -> intro -> play')

    # ==================================== (d) perfect chain -> BCD-wrapped
    seq = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
    enter_bonus(app, br, seq + [7] * (len(br.dice) - len(seq)))
    app.state.score = 0
    shoot_reveal(br, seq)
    expect(not (br.c04f & 8), fails,
           'perfect: C04F bit3 set before the tally scan')
    br.update(idle_input())                        # 12th prize -> tally
    expect(br.mode == 'tally' and (br.c04f & 8), fails,
           'perfect: tally=%r c04F=%d (bit3 must be set)' % (br.mode,
                                                             br.c04f))
    expect(br.total == 1088000, fails,
           'perfect: total %d, expected 1088000' % br.total)
    expect(app.state.score == PERFECT_SCORE, fails,
           'perfect: score %d, expected %d (ROM 0x378D BCD wrap)'
           % (app.state.score, PERFECT_SCORE))
    hand_to_next(app, screen, br, 'perfect', fails, PERFECT_SCORE)
    card_to_play(app, screen, 'perfect', fails, PERFECT_SCORE)
    print('OK  (d) perfect: 1,088,000 total, BCD-wrapped to %d, added once'
          % PERFECT_SCORE)

    # ================= no double add: start skips the tally screen
    enter_bonus(app, br, GOLDEN + [7] * (len(br.dice) - len(GOLDEN)))
    app.state.score = 0
    shoot_reveal(br, GOLDEN)
    br.update(idle_input())                        # -> tally, 31800 added
    expect(app.state.score == 31800, fails,
           'skip: after the tally score %d, expected 31800'
           % app.state.score)
    skip = step_app(app, screen, Input(scripted=[(0, 10 ** 6, 'start')]))
    expect(skip == 'intro' and app.state.score == 31800, fails,
           'skip: start press gave %r score %d, expected intro/31800'
           % (skip, app.state.score))
    print('OK  skip: a start press during the tally does not re-add')

    # ================= no double add: start held through the tally screen
    enter_bonus(app, br, GOLDEN + [7] * (len(br.dice) - len(GOLDEN)))
    app.state.score = 0
    shoot_reveal(br, GOLDEN)
    br.update(idle_input())                        # -> tally, 31800 added
    held = None
    held_inp = Input(scripted=[(0, 10 ** 6, 'start')])
    for _ in range(10):
        held = step_app(app, screen, held_inp)
        if held:
            break
    expect(held == 'intro' and app.state.score == 31800, fails,
           'held: %r score %d, expected intro/31800'
           % (held, app.state.score))
    print('OK  held: a start held through the tally does not re-add')

    # ================= no double add: re-entry of the bonusround scene
    enter_bonus(app, br, GOLDEN + [7] * (len(br.dice) - len(GOLDEN)))
    app.state.score = 0
    shoot_reveal(br, GOLDEN)
    br.update(idle_input())                        # -> tally, 31800 added
    expect(app.state.score == 31800, fails,
           're-entry: after the tally score %d, expected 31800'
           % app.state.score)
    app.set_scene('bonusround')                    # re-enter mid-tally
    expect(br.total == 0 and br.chain == [] and br.mode == 'play', fails,
           're-entry: enter() did not reset (total=%d chain=%r mode=%r)'
           % (br.total, br.chain, br.mode))
    expect(app.state.score == 31800, fails,
           're-entry: score %d changed on scene re-entry, expected 31800'
           % app.state.score)
    fresh_round(br, GOLDEN + [7] * (len(br.dice) - len(GOLDEN)))
    settle(br, screen)
    shoot_reveal(br, GOLDEN)                       # full tally again
    br.update(idle_input())
    expect(br.mode == 'tally' and app.state.score == 63600, fails,
           're-entry: second round tally mode=%r score %d, expected '
           'tally/63600 (31800 + 31800, once each)' % (br.mode,
                                                       app.state.score))
    hand_to_next(app, screen, br, 're-entry', fails, 63600)
    print('OK  re-entry: a re-entered bonusround scene scores once per round')

    # ------------------------------------------------------------------
    pygame.quit()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL BONUS HANDOFF CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
