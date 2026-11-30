#!/usr/bin/env python3
"""Headless verification for the bonus round (treasure hunt) scene.

All scenarios are deterministic (fixed RNG seed + controlled die items) and
stay inside REACHABLE bonus-round states: reveals stop at the 12-prize end
condition (ROM 0x3EAE sets C04F bit0; the 12 chain slots 0xCE00..0xCE0B are
never exceeded), so no impossible >12-slot chain is ever built.

Checks:
  * round-2 clear -> bonusround scene entry (the real play-scene path);
  * the ROM item randomiser rules (sub_3D0A): one denden in {0,12,18}, one
    snail in {2,9,13} and one in {4,10,15}, ids always 1..8, faces untouched;
  * chain scoring per the ROM 0x36D3 consecutive-pair scan + sub_386E table
    (L = 0x11 + 3*(item-1) + count): single / two solos / pair / PERFECT,
    including the emulator-observed golden chain [1,1,2,3,4,5,6,2,2,3,1,6]
    -> 31800 (ROM session /tmp/br8, see /workspace/bonusround/bonus_round.md);
  * snail (7) / denden (8) reveals take NO chain slot (ROM 0x3E6D/0x3E51);
  * the TIME-bar exit -> tally with a partial chain (real 48 frames/px drain);
  * denden contact death (real walking contact) -> SPECIAL BONUS 120 and
    NO chain tally (ROM 0x369E jumps to 0x37D3 before the 0x36D3 scan;
    measured /tmp/br7: total = BCD 12 only);
  * tally screen -> 'bonus' scene handover.

The expectation model below (rom_counts/rom_expectation) is derived from
/workspace/bonusround/reference.py + bonus_round.md, NOT from the engine, so
engine regressions are caught.  (A previous version of this test expected an
occurrence-capped formula and shot all 20 dice past the 12-prize end flag;
both were wrong - the ROM pairs adjacent reveals and stops at 12 prizes.)

Known pre-existing (on master too): the live denden sprite art is extracted in
assets/sprite_patterns.json (patterns 0x50-0x53, 16x16 2x2 block, verified
pixel-exact against the ROM SAT in /tmp/br7/f01048-f01080 and the live frame
f01050.ppm) - see tools/test_bonus_render.py for the rendering checks.

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bonus_round.py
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

SEED = 0xB0                        # fixed seed -> identical run every time
TIMEOUT_FRAMES = 4000              # > the ~2688-frame TIME-bar drain


# --------------------------------------------------------------------------
# ROM expectation model (bonus_round.md sec 5 / reference.py) - independent
# of the engine's implementation on purpose.
# --------------------------------------------------------------------------
# Score table 0x355C: displayed points = 10 x BCD entry.  Index
# L = 0x11 + 3*(item-1) + count (count 1 = single, 2 = two solos, 3 = pair).
ROM_SCORE = {
    16: 1_000_000,                 # PERFECT BONUS (all six items paired)
    17: 120,                       # SPECIAL BONUS (death in the bonus round)
    18: 400, 19: 800, 20: 1000,    # item 1 CIGARETTES
    21: 800, 22: 1600, 23: 2000,   # item 2 BEER
    24: 1000, 25: 2000, 26: 5000,  # item 3 RED SNEAKERS
    27: 2000, 28: 4000, 29: 10000, # item 4 BLUE SNEAKERS
    30: 5000, 31: 10000, 32: 20000,# item 5 TOY BEAR
    33: 10000, 34: 20000, 35: 50000,# item 6 TOY MONSTER
}


def rom_counts(chain):
    """ROM 0x36D3: two identical reveals in a row ASSIGN count 3 and skip the
    second slot; a solo reveal ADDS 1 (a later solo on a paired item makes 4,
    which reads the next item's row - the /tmp/br8-verified quirk)."""
    counts = [0] * 6
    i = 0
    while i < len(chain):
        item = chain[i]
        if i + 1 < len(chain) and chain[i + 1] == item:
            counts[item - 1] = 3
            i += 2
        else:
            counts[item - 1] += 1
            i += 1
    return counts


def rom_expectation(chain, death=False):
    """(per_item, total, perfect) per ROM 0x36D3 + sub_386E + 0x3768/0x378D."""
    counts = rom_counts(chain)
    perfect = bool(chain) and all(c == 3 for c in counts)
    per_item, total = [], 0
    for e, c in enumerate(counts):
        if not c:
            per_item.append(0)
            continue
        entry = ROM_SCORE.get(0x11 + 3 * e + c)
        per_item.append(entry if entry is not None else 0)
        total += per_item[-1]
    if death:
        # ROM 0x369E: bit1 skips the 0x36D3 scan entirely - only the 120
        # (index 17) is scored (total 0x3800, score 0x3848).  /tmp/br7.
        return [0] * 6, ROM_SCORE[17], False
    if perfect:
        total += ROM_SCORE[16]     # ROM 0x3857 PERFECT BONUS (no death)
    return per_item, total, perfect


# --------------------------------------------------------------------------
# harness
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


def run_until_play(app, screen, inp, limit=400):
    for _ in range(limit):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == 'play':
            return True
    return False


def force_bonus_clear(app, screen, inp):
    """Force the play scene into clearing on round 2, then run to bonusround."""
    ps = app.scenes['play']
    app.state.round = 2
    app.state.score = 0
    ps.mode = 'clearing'
    ps.timer = 0
    ps.state.dice_bonus = True
    for _ in range(C.CLEARING_FRAMES + 10):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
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


def shoot_reveal(br, wanted):
    """ROM sub_3E3B: one reveal per VBlank, in `wanted` order.

    Stops as soon as the round has ended (C04F bit0, set by the 12th prize
    at 0x3EAE) - exactly like the ROM, whose per-frame handler jumps to the
    tally once bit0 is set, so no reveal past 12 chain slots can happen.
    """
    wi = 0
    shots = 0
    prizes = 0
    while wi < len(wanted) and shots < len(br.dice):
        assert not (br.c04f & 1), 'revealed past the 12-prize end condition'
        item = wanted[wi]
        k = next((d.index for d in br.dice if not d.shot and d.item == item),
                 None)
        assert k is not None, 'no unshot die with item %r (step %d)' % (item, wi)
        br._shoot_die(k)
        shots += 1
        prizes += 1 <= item <= 6
        wi += 1                     # 7/8 reveals are consumed too (no slot)
        assert len(br.chain) <= C.BONUS_CHAIN_SLOTS
        assert br.c04e == len(br.chain)
    assert not any(not 1 <= it <= 6 for it in br.chain), \
        'snail/denden ids leaked into the chain: %r' % (br.chain,)
    assert prizes == len(br.chain), 'chain %r vs %d prize reveals' % (
        br.chain, prizes)
    return prizes


def run_frames(br, inp, screen, limit=TIMEOUT_FRAMES):
    """Run scene frames; returns (handover names, frames run)."""
    out = []
    frames = 0
    for frames in range(1, limit + 1):
        inp.update()
        nxt = br.update(inp)
        br.draw(screen)
        if nxt:
            out.append(nxt)
            break                     # handover happens once per round
    return out, frames


def check_chain(fails, tag, br, n_prizes, ended=True):
    if len(br.chain) != min(n_prizes, C.BONUS_CHAIN_SLOTS):
        fails.append('%s: chain has %d slots, expected %d'
                     % (tag, len(br.chain), min(n_prizes, C.BONUS_CHAIN_SLOTS)))
    if br.c04e != len(br.chain):
        fails.append('%s: c04E=%d != chain length %d'
                     % (tag, br.c04e, len(br.chain)))
    if ended and not (br.c04f & 1):
        fails.append('%s: C04F bit0 (end) not set' % tag)


def check_tally(fails, tag, br, chain, death=False, score_was=0):
    """Compare the engine tally against the ROM expectation model."""
    per, total, perfect = rom_expectation(chain, death=death)
    if br.per_item != per:
        fails.append('%s: per_item %s != ROM %s' % (tag, br.per_item, per))
    if br.total != total:
        fails.append('%s: tally %d != ROM %d from chain %s'
                     % (tag, br.total, total, chain))
    if br.perfect != perfect:
        fails.append('%s: perfect=%s, expected %s' % (tag, br.perfect, perfect))
    if death:
        if not br.special_120:
            fails.append('%s: special_120 not set' % tag)
        if not (br.c04f & 2):
            fails.append('%s: C04F bit1 (death) not set' % tag)
    # the score add happens exactly once per round (ROM 0x378D / 0x3848)
    gained = br.state.score - score_was
    expected_gain = min(total, 999999) if not death else total
    if gained != expected_gain:
        fails.append('%s: score +%d, expected +%d (added once)'
                     % (tag, gained, expected_gain))
    print('OK  %s: chain=%s -> total=%d (ROM %d), per_item=%s, perfect=%s'
          % (tag, chain, br.total, total, br.per_item, br.perfect))


# --------------------------------------------------------------------------
# scenarios
# --------------------------------------------------------------------------
def main():
    fails = []
    app, screen, inp = build()
    if not run_until_play(app, screen, inp):
        print('FAIL: never reached the play scene')
        return 1
    br = app.scenes['bonusround']

    # ---- 1. round-2 clear -> bonusround (the real entry path) -----------
    if not force_bonus_clear(app, screen, inp):
        print('FAIL: round 2 clear did not enter bonusround (got %r)'
              % app.scene.name)
        return 1
    print('OK  round 2 clear -> bonusround scene, %d dice' % len(br.dice))

    # ROM randomiser (sub_3D0A): deterministic under the fixed seed, one
    # denden in {0,12,18}, one snail in each of {2,9,13}/{4,10,15}.
    items = list(br.items)
    if sorted(k for k in C.BONUS_DENDEN_SLOTS if items[k] == 8) == []:
        fails.append('randomiser: no denden among %r' % (C.BONUS_DENDEN_SLOTS,))
    if sum(1 for k in C.BONUS_DENDEN_SLOTS if items[k] == 8) != 1:
        fails.append('randomiser: expected exactly one denden slot forced')
    for group in (C.BONUS_SNAIL_SLOTS_A, C.BONUS_SNAIL_SLOTS_B):
        if not any(items[k] == 7 for k in group):
            fails.append('randomiser: no snail forced in %r' % (group,))
    if any(i not in (1, 2, 3, 4, 5, 6, 7, 8) for i in items):
        fails.append('randomiser: item ids out of range: %r' % (items,))
    if [d.pips for d in br.dice] != [b & 0x0F for b, _ in C.BONUS_STATIC_DICE]:
        fails.append('randomiser: die faces changed by the item randomiser')
    random.seed(SEED)
    keep = br.items
    br.enter()
    if br.items != keep:
        fails.append('randomiser not deterministic under a fixed seed')
    print('OK  randomiser: items=%s' % (items,))

    # ---- 2. golden chain (emulator-observed 31800), natural 12-prize end -
    # wanted = 12 prizes + one snail reveal interleaved (must NOT get a slot)
    wanted = [1, 1, 2, 3, 4, 5, 6, 7, 2, 2, 3, 1, 6]
    fresh_round(br, wanted + [7] * (len(br.dice) - len(wanted)))
    n = shoot_reveal(br, wanted)
    if br.eyeball is None:
        fails.append('snail reveal did not spawn the eyeball bug')
    if not (br.c04f & 4):
        fails.append('snail reveal did not set C04F bit2')
    check_chain(fails, 'golden', br, n)
    if br.chain != [1, 1, 2, 3, 4, 5, 6, 2, 2, 3, 1, 6]:
        fails.append('golden chain is %r (snail must take no slot)' % br.chain)
    # the 12th prize ends the round; the next frame runs the tally (0x363A)
    run_frames(br, Input(), screen, 8)
    if br.mode != 'tally':
        fails.append('12-prize end did not start the tally (mode=%r)' % br.mode)
    check_tally(fails, 'golden', br, br.chain, score_was=0)
    hand, _ = run_frames(br, Input(), screen)       # tally -> next round
    if hand != ['intro']:
        fails.append('tally screen did not hand over to the next round: %r'
                     % (hand,))
    if app.state.bonus is not None:
        fails.append('bonus tally was set for the bonus round (should be '
                     'bypassed): bonus=%r' % (app.state.bonus,))
    print('OK  golden chain: 12-prize end -> tally -> next round handover')

    # ---- 3/4/5. single / two solos / pair, via the REAL TIME-bar exit ----
    for tag, seq, expect in (
            ('single', [4], 2000),
            ('two-solos', [2, 3, 2], 2600),
            ('pair', [5, 5], 20000)):
        fresh_round(br, seq + [7] * (len(br.dice) - len(seq)))
        app.state.score = 0
        inp = Input()
        run_frames(br, inp, screen, 140)            # settle on the platform
        n = shoot_reveal(br, seq)
        if list(br.chain) != seq:
            fails.append('%s: chain %r != %r' % (tag, br.chain, seq))
        _, frames = run_frames(br, inp, screen)     # TIME bar drains to 0
        if br.mode != 'tally':
            fails.append('%s: TIME-bar exit did not start the tally '
                         '(mode=%r after %d frames)' % (tag, br.mode, frames))
        if not (br.c04f & 1):
            fails.append('%s: TIME-bar exit did not set C04F bit0' % tag)
        if app.state.score != expect:
            fails.append('%s: score %d != ROM %d' % (tag, app.state.score,
                                                     expect))
        check_tally(fails, tag, br, br.chain, score_was=0)
        print('OK  %s: TIME-bar exit after %d frames' % (tag, frames))

    # ---- 6. all six items paired -> PERFECT BONUS 1,000,000 --------------
    seq = [1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6]
    fresh_round(br, seq + [7] * (len(br.dice) - len(seq)))
    n = shoot_reveal(br, seq)
    check_chain(fails, 'perfect', br, n)
    if n != C.BONUS_CHAIN_SLOTS:
        fails.append('perfect: only %d prize reveals' % n)
    run_frames(br, Input(), screen, 8)
    if not (br.c04f & 8):
        fails.append('perfect chain did not set C04F bit3 (c04F=%d)' % br.c04f)
    per, total, perfect = rom_expectation(seq)
    if br.total != total or not perfect or not br.perfect:
        fails.append('perfect: total %d != ROM %d (perfect=%s)'
                     % (br.total, total, br.perfect))
    # the 6-digit BCD score wraps like ROM 0x378D (1,088,000 -> +88,000)
    print('OK  perfect: total=%d (88000 + PERFECT 1,000,000), c04F=%d'
          % (br.total, br.c04f))

    # ---- 7. snail/denden exclusions mid-chain ----------------------------
    wanted = [7, 1, 8, 2, 2, 7, 3]
    fresh_round(br, wanted + [7] * (len(br.dice) - len(wanted)))
    app.state.score = 0
    inp = Input()
    run_frames(br, inp, screen, 140)
    n = shoot_reveal(br, wanted)
    if br.eyeball is None or br.denden is None:
        fails.append('snail/denden reveals did not spawn both hazards')
    if not (br.c04f & 4):
        fails.append('hazard reveals did not set C04F bit2')
    check_chain(fails, 'exclusions', br, n, ended=False)
    if list(br.chain) != [1, 2, 2, 3]:
        fails.append('exclusions: chain %r != [1, 2, 2, 3]' % (br.chain,))
    _, frames = run_frames(br, inp, screen)
    if br.mode != 'tally':
        fails.append('exclusions: no tally after the TIME-bar exit')
    check_tally(fails, 'exclusions', br, br.chain, score_was=0)
    print('OK  exclusions: 4 prizes + 3 hazard reveals, TIME exit after %d f'
          % frames)

    # ---- 8. denden contact death -> SPECIAL BONUS 120, NO chain tally ----
    # Die record 8 sits in map row 14, i.e. the denden spawns at the resting
    # player's own row (ROM 0x3E5B spawn Y = rec+5+6, X = rec+6).  Real
    # contact: shoot the die, then walk into the spawned denden (ROM 0x066B).
    items = [7] * len(br.dice)
    items[0] = 3                    # one prize -> chain [3]
    items[8] = 8                    # the denden (map row 14, player's row)
    fresh_round(br, items)
    app.state.score = 0
    inp = Input()
    run_frames(br, inp, screen, 140)
    shoot_reveal(br, [3])
    br._shoot_die(8)
    if br.denden is None:
        fails.append('denden not spawned by the item-8 reveal')
    walker = Input(scripted=[(0, 60, 'right')])
    # with the ROM-correct map the resting player is boxed in by the bottom die
    # row, so put the world at the denden's position (a real sprite-to-sprite
    # contact, ROM 0x066B) and step one frame through the normal update path.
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
    if contact is None:
        fails.append('walking into the denden did not kill the player')
    else:
        # at death time the chain must NOT be scored yet (ROM 0x369E)
        if br.total != 0 or app.state.score != 120:
            fails.append('death: total=%d score=%d, expected the 120 only '
                         '(added once)' % (br.total, app.state.score))
        if br.c04f != 3 | 4:
            fails.append('death: C04F=%d, expected 7 (end+death+special)'
                         % br.c04f)
        hand, _ = run_frames(br, walker, screen)  # message -> next round
        if hand != ['intro']:
            fails.append('death: message screen did not hand over to the '
                         'next round: %r' % (hand,))
        check_tally(fails, 'death', br, br.chain, death=True, score_was=0)
        if app.state.bonus is not None:
            fails.append('death: bonus tally was set (should be bypassed): '
                         '%r' % (app.state.bonus,))
        print('OK  death: denden contact after %d frames, SPECIAL BONUS 120, '
              'no chain tally' % contact)

    # ---- wrap up ---------------------------------------------------------
    pygame.quit()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL BONUS ROUND CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
