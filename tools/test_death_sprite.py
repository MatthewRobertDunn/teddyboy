"""Focused headless test for player death/hurt/float sprite art.

Verifies that the death/float states compose from atlas sprite patterns
(not extracted PNGs), producing correctly-palette'd frames with no
rainbow/corrupt-block artifacts.

Also generates before/after PNGs for visual comparison.
"""
import os
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ['SDL_AUDIODRIVER'] = 'dummy'

import pygame
pygame.init()
pygame.display.set_mode((1, 1))

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from game.player import Player
from game import atlas
from game import constants as C


def compose_sprite(patterns, spr_pal):
    """Compose a 16x24 sprite from VRAM pattern tuples (same as player.draw)."""
    img = pygame.Surface((16, 24), pygame.SRCALPHA)
    for row in range(3):
        for col in range(2):
            img.blit(atlas.sprite_pattern(patterns[row * 2 + col], spr_pal),
                     (col * 8, row * 8))
    return img


def get_gameplay_palette():
    """Get the gameplay sprite palette."""
    bg_pal, spr_pal = atlas.gameplay_palette()
    return spr_pal


def check_frame_artifacts(img, expected_palette):
    """Check for common corruption artifacts in a sprite surface.

    The key artifact is colors that don't match the SMS sprite palette,
    which indicates the wrong palette was used during extraction.
    """
    issues = []
    w, h = img.get_size()
    if w != 16 or h != 24:
        issues.append(f'Wrong size: {w}x{h}, expected 16x24')

    # Count non-transparent pixels and collect colors
    colors = set()
    non_transparent = 0
    for y in range(h):
        for x in range(w):
            r, g, b, a = img.get_at((x, y))
            if a > 0:
                non_transparent += 1
                colors.add((r, g, b))

    if non_transparent == 0:
        issues.append('Fully transparent (no visible pixels)')

    # Check that all colors match the expected SMS sprite palette
    # (allowing for slight rounding differences in the DAC simulation)
    palette_set = set(expected_palette)
    off_palette = []
    for (r, g, b) in colors:
        # Check exact match first
        if (r, g, b) in palette_set:
            continue
        # Check near match (within 10 per channel for DAC rounding)
        near_match = False
        for (pr, pg, pb) in palette_set:
            if abs(r - pr) <= 10 and abs(g - pg) <= 10 and abs(b - pb) <= 10:
                near_match = True
                break
        if not near_match:
            off_palette.append((r, g, b))

    if off_palette:
        issues.append(f'Colors not in SMS sprite palette: {off_palette[:5]}')

    return issues


def test_death_states():
    """Test all death/hurt/float phases for correct art source and no artifacts."""
    spr_pal = get_gameplay_palette()
    p = Player()
    errors = []

    # Test STATE_HURT (hidden phase)
    p.state = Player.STATE_HURT
    p.float_timer = 0
    p.anim_index = 0
    p.walk_anim_frame = 0
    name = p.sprite_name()
    if not isinstance(name, tuple):
        errors.append(f'STATE_HURT: expected tuple, got {type(name).__name__}: {name}')
    else:
        img = compose_sprite(name, spr_pal)
        issues = check_frame_artifacts(img, spr_pal)
        if issues:
            errors.append(f'STATE_HURT frame 0: {"; ".join(issues)}')

    # Test STATE_FLOAT with anim_index=0 (pose A)
    p.state = Player.STATE_FLOAT
    p.float_timer = 0
    p.anim_index = 0
    name = p.sprite_name()
    if not isinstance(name, tuple):
        errors.append(f'STATE_FLOAT anim=0: expected tuple, got {type(name).__name__}: {name}')
    else:
        img = compose_sprite(name, spr_pal)
        issues = check_frame_artifacts(img, spr_pal)
        if issues:
            errors.append(f'STATE_FLOAT anim=0: {"; ".join(issues)}')

    # Test STATE_FLOAT with anim_index=1 (pose B)
    p.anim_index = 1
    name = p.sprite_name()
    if not isinstance(name, tuple):
        errors.append(f'STATE_FLOAT anim=1: expected tuple, got {type(name).__name__}: {name}')
    else:
        img = compose_sprite(name, spr_pal)
        issues = check_frame_artifacts(img, spr_pal)
        if issues:
            errors.append(f'STATE_FLOAT anim=1: {"; ".join(issues)}')

    # Verify the two death poses are different (animation)
    p.anim_index = 0
    name_a = p.sprite_name()
    p.anim_index = 1
    name_b = p.sprite_name()
    if name_a == name_b:
        errors.append('Death poses A and B are identical (no animation)')

    # Verify death uses LEFT-facing patterns (measured from emulator)
    if name_a != Player.LEFT_WALK_A:
        errors.append(f'Death pose A should be LEFT_WALK_A {Player.LEFT_WALK_A}, got {name_a}')
    if name_b != Player.LEFT_WALK_B:
        errors.append(f'Death pose B should be LEFT_WALK_B {Player.LEFT_WALK_B}, got {name_b}')

    # Verify walk/idle still works correctly
    p.state = Player.STATE_GROUNDED
    p.walk_anim_frame = 1
    p.facing_left = True
    p.anim_index = 0
    name = p.sprite_name()
    if name != Player.LEFT_WALK_A:
        errors.append(f'Walk left A should be {Player.LEFT_WALK_A}, got {name}')

    p.anim_index = 1
    name = p.sprite_name()
    if name != Player.LEFT_WALK_B:
        errors.append(f'Walk left B should be {Player.LEFT_WALK_B}, got {name}')

    p.facing_left = False
    p.anim_index = 0
    name = p.sprite_name()
    if name != Player.RIGHT_WALK_A:
        errors.append(f'Walk right A should be {Player.RIGHT_WALK_A}, got {name}')

    p.anim_index = 1
    name = p.sprite_name()
    if name != Player.RIGHT_WALK_B:
        errors.append(f'Walk right B should be {Player.RIGHT_WALK_B}, got {name}')

    # Verify draw() works for all states
    test_surface = pygame.Surface((256, 256))
    for state_name, state_val in [('HURT', Player.STATE_HURT),
                                   ('FLOAT', Player.STATE_FLOAT),
                                   ('GROUNDED', Player.STATE_GROUNDED)]:
        p.state = state_val
        p.walk_anim_frame = 1
        p.anim_index = 0
        try:
            p.draw(test_surface, spr_pal)
        except Exception as e:
            errors.append(f'draw() failed for {state_name}: {e}')

    if errors:
        print('FAILED:')
        for e in errors:
            print(f'  - {e}')
        return False
    else:
        print('ALL DEATH SPRITE TESTS PASSED')
        return True


def generate_pngs():
    """Generate before/after PNGs for visual comparison."""
    spr_pal = get_gameplay_palette()
    out_dir = '/tmp/death_sprite_comparison'
    os.makedirs(out_dir, exist_ok=True)

    p = Player()

    # Generate "after" (current fix) death float frames
    for anim in [0, 1]:
        p.state = Player.STATE_FLOAT
        p.anim_index = anim
        name = p.sprite_name()
        img = compose_sprite(name, spr_pal)
        path = os.path.join(out_dir, f'death_float_pose{anim}_after.png')
        pygame.image.save(img, path)
        print(f'Saved {path}')

    # Generate "after" hurt frame
    p.state = Player.STATE_HURT
    p.anim_index = 0
    name = p.sprite_name()
    img = compose_sprite(name, spr_pal)
    path = os.path.join(out_dir, 'death_hurt_after.png')
    pygame.image.save(img, path)
    print(f'Saved {path}')

    # Generate walk right for comparison
    p.state = Player.STATE_GROUNDED
    p.walk_anim_frame = 1
    p.facing_left = False
    p.anim_index = 0
    name = p.sprite_name()
    img = compose_sprite(name, spr_pal)
    path = os.path.join(out_dir, 'walk_right_A_after.png')
    pygame.image.save(img, path)
    print(f'Saved {path}')

    # Also save the old extracted PNGs as "before" for comparison
    for fname in ['player_21_22_23_24_25_26.png',
                  'player_27_28_29_30_31_32.png',
                  'player_33_34_35_36_37_38.png']:
        src = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          'assets', 'sprites', fname)
        if os.path.exists(src):
            dst = os.path.join(out_dir, fname.replace('.png', '_before.png'))
            pygame.image.save(pygame.image.load(src), dst)
            print(f'Saved {dst}')


if __name__ == '__main__':
    ok = test_death_states()
    generate_pngs()
    sys.exit(0 if ok else 1)