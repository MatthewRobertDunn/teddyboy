#!/usr/bin/env python3
"""Headless regression test: a single KEYDOWN must hold (C1).

pygame does not repeat KEYDOWN, so Input.update() must merge the polled
keyboard state (pygame.key.get_pressed()) - previously a real held key
registered for exactly one frame and keyboard players could not walk.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402
import config  # noqa: E402
from input import Input  # noqa: E402


def main():
    pygame.init()
    pygame.display.set_mode((64, 64))
    inp = Input()
    # post ONE keydown for 'right', then never touch the event queue again
    pygame.event.post(pygame.event.Event(
        pygame.KEYDOWN, key=getattr(pygame, config.DEFAULT_KEYMAP['right'][0])))
    inp.update()
    assert inp.down('right'), 'right not seen on the keydown frame'
    first = inp.pressed('right')
    for f in range(10):
        inp.update()
        if not inp.down('right'):
            print('FAIL: down("right") lost on frame %d (held key must '
                  'register every frame)' % (f + 2))
            return 1
        if inp.pressed('right'):
            print('FAIL: pressed("right") re-fired on frame %d (edge only '
                  'on the down frame)' % (f + 2))
            return 1
    # release: post KEYUP
    pygame.event.post(pygame.event.Event(
        pygame.KEYUP, key=getattr(pygame, config.DEFAULT_KEYMAP['right'][0])))
    inp.update()
    inp.update()
    if inp.down('right'):
        print('FAIL: down("right") still True after KEYUP')
        return 1
    print('OK: 1 KEYDOWN -> down("right") True for %d frames, edge fired '
          '%s, KEYUP clears' % (11, first))
    pygame.quit()
    return 0


if __name__ == '__main__':
    sys.exit(main())
