#!/usr/bin/env python3
"""Headless checks for the bonus-tally cadence and scoring (review M4/M5/m9).

Forces round clears at several round numbers and asserts:
  * the tally screen is entered only when round % BONUS_SCREEN_EVERY == 0,
    otherwise the round advances straight to the intro card;
  * the round advances exactly once per clear on BOTH paths;
  * the clearing pause lasts CLEARING_FRAMES (90, not 45 - m9);
  * BonusTally.points() are added to the score exactly once per tally;
  * a second bonus screen lasts its full wait (180 f, not 1 f - M6).

Usage:  SDL_VIDEODRIVER=dummy python3 tools/test_bonus.py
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


def build():
    pygame.init()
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


def run_until(app, screen, inp, name, limit=400):
    for _ in range(limit):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if app.scene.name == name:
            return True
    return False


def force_clear(app, screen, inp, frames):
    """Put the play scene into 'clearing' and run `frames` frames.
    Returns (scene names seen, frames spent in each)."""
    ps = app.scenes['play']
    ps.mode = 'clearing'
    ps.timer = 0
    hist = {}
    for _ in range(frames):
        inp.update()
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
        hist[app.scene.name] = hist.get(app.scene.name, 0) + 1
    return hist


def main():
    fails = []
    app, screen, inp = build()
    if not run_until_play(app, screen, inp):
        print('FAIL: never reached the play scene')
        return 1
    ps = app.scenes['play']

    # ---- round 3 (not divisible by 4): straight to intro, round +1 ------
    app.state.round = 3
    app.state.score = 0
    before = app.state.round
    hist = force_clear(app, screen, inp, C.CLEARING_FRAMES + 30)
    if 'bonus' in hist:
        fails.append('round 3 entered the bonus scene (should only be every '
                     '%dth round)' % C.BONUS_SCREEN_EVERY)
    if app.scene.name != 'intro':
        fails.append('round 3 clear ended in %r, expected intro' % app.scene.name)
    if app.state.round != before + 1:
        fails.append('round advanced %d -> %d (expected exactly +1)'
                     % (before, app.state.round))
    # the frame that triggers the transition is counted in the next scene,
    # so the pause is CLEARING_FRAMES frames in total
    if hist.get('play', 0) not in (C.CLEARING_FRAMES - 1, C.CLEARING_FRAMES):
        fails.append('clearing pause lasted %d frames, expected %d (m9)'
                     % (hist.get('play', 0), C.CLEARING_FRAMES))
    if app.state.score != 0:
        fails.append('non-bonus round changed the score (%d)' % app.state.score)
    print('OK  round 3 clear: no bonus screen, clearing=%d f, round %d -> %d, '
          'scene intro' % (hist.get('play', 0), before, app.state.round))

    # ---- round 4 (divisible by 4): bonus screen, points scored once -------
    run_until(app, screen, inp, 'play')
    app.state.round = 4
    app.state.score = 0
    ps.state.bonus = None
    hist = force_clear(app, screen, inp, C.CLEARING_FRAMES + 30)
    if app.scene.name != 'bonus':
        fails.append('round 4 clear ended in %r, expected bonus' % app.scene.name)
    else:
        bonus = app.state.bonus
        pts = bonus.points() if bonus else 0
        # run the bonus scene to completion
        wait_frames = 0
        while app.scene.name == 'bonus' and wait_frames < 400:
            inp.update()
            nxt = app.scene.update(inp)
            if nxt and nxt in app.scenes:
                app.set_scene(nxt)
            app.scene.draw(screen)
            wait_frames += 1
        if app.state.score != pts:
            fails.append('bonus points not scored once: score=%d expected=%d'
                         % (app.state.score, pts))
        total = wait_frames + hist.get('bonus', 0)
        if total < 170:
            fails.append('bonus screen lasted only %d frames (M6: must be '
                         'its full wait of 180)' % total)
        if app.state.round != 5:
            fails.append('bonus path advanced round to %d, expected 5'
                         % app.state.round)
        print('OK  round 4 clear: bonus screen %d f (full 180 f wait), score '
              '0 -> %d (BonusTally.points()=%d, added once), round 4 -> %d'
              % (total, app.state.score, pts, app.state.round))

    # ---- second bonus tally (round 8) still lasts its full wait ----------
    run_until(app, screen, inp, 'play')
    app.state.round = 8
    app.state.score = 0
    ps.state.bonus = None
    hist = force_clear(app, screen, inp, C.CLEARING_FRAMES + 30)
    if app.scene.name != 'bonus':
        fails.append('round 8 clear ended in %r, expected bonus' % app.scene.name)
    else:
        wait_frames = 0
        while app.scene.name == 'bonus' and wait_frames < 400:
            inp.update()
            nxt = app.scene.update(inp)
            if nxt and nxt in app.scenes:
                app.set_scene(nxt)
            app.scene.draw(screen)
            wait_frames += 1
        total2 = wait_frames + hist.get('bonus', 0)
        if total2 < 170:
            fails.append('2nd bonus screen lasted only %d frames' % total2)
        if app.state.round != 9:
            fails.append('2nd bonus path advanced round to %d, expected 9'
                         % app.state.round)
        print('OK  round 8 clear: 2nd bonus screen %d f (full wait), round 8 -> %d'
              % (total2, app.state.round))

    pygame.quit()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL BONUS CADENCE/SCORING CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
