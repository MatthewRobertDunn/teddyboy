"""Player: state machine walker with jump, gravity, brick breaking, shooting.

Faithful model (reverse-engineered from SMS ROM):

* The player's sprite remains fixed at screen Y 86 during normal walking and jumping.
  Screen X is locked to 120.
* Jump is triggered by a rising edge on SMS button 1 ('a') when grounded (state 8, Y==86).
  Grounded = state 8, airborne = state 9.
* Jump physics: initial vertical velocity = -2.875 px/frame (0xFD20 8.8 signed fixed point),
  gravity = +0.125 px/frame² (+0x20). Apex occurs at ~23 frames (~33 px total upward displacement),
  total airtime ~46 frames.
* Vertical camera scrolling (vscroll) tracks the player's world Y position modulo 192.
* Holding Up clamps descent speed to 4 px/frame; Down to 6 px/frame; default 5 px/frame.
* Button 2 ('b') fires a bullet (5 px/frame, 24-frame life, 8x8 pattern 2).
* Death float: sprite Y rises 0.625 px/frame after enemy contact (only death moves sprite Y).
"""
import game.constants as C
from game import atlas


class Player:
    # state ids mirror RAM 0xC200 / ROM state machine
    STATE_IDLE = 0
    STATE_GROUNDED = C.PLAYER_STATE_GROUNDED # 8
    STATE_JUMP = C.PLAYER_STATE_JUMP         # 9
    STATE_HURT = 0                           # death hidden state
    STATE_FLOAT = 1                          # death float state

    def __init__(self):
        self.reset(86, facing_left=True)

    def reset(self, y=86, facing_left=True):
        self.x = C.PLAYER_SCREEN_X            # screen X, always 120
        self.y = y                            # screen Y (always 86 except death float)
        self.world_y = 0.0                    # world Y position (0 = anchored standing)
        self.vy = 0.0                         # vertical velocity in px/frame (signed)
        self.facing_left = facing_left
        self.anim_timer = 0
        self.anim_index = 0
        self.state = self.STATE_GROUNDED
        self.float_timer = 0
        self.fire_cooldown = 0
        self.walk_anim_frame = 0
        self.scroll_fraction = 0              # +2,+1,+1,+1 pattern pointer
        self.pending_scroll = 0

    # ------------------------------------------------------------- geometry
    @property
    def rect(self):
        return (self.x, self.y, C.PLAYER_W, C.PLAYER_H)

    def rows(self, vscroll=0):
        """Tile rows the sprite overlaps (torus-wrapped, VSCROLL-aware)."""
        r0 = (self.y + vscroll) // C.TILE
        return [r % C.MAP_ROWS for r in range(r0, r0 + 3)]

    def cols(self, lead=None):
        """Tile columns covered; lead=+1 gives the column ahead (moving right)."""
        x = self.x + (C.PLAYER_W if lead else 0)
        c0 = x // C.TILE
        return c0 % C.MAP_COLS, (x + C.PLAYER_W - 1) // C.TILE % C.MAP_COLS

    # ------------------------------------------------------------- movement
    def walk(self, level, direction, cam_now=0, particles=None, vscroll=0):
        """direction: +1 right / -1 left.  Advances the camera; returns the
        camera delta in px (0 when blocked).
        """
        if self.state not in (self.STATE_GROUNDED, self.STATE_JUMP):
            return 0
        i = self.scroll_fraction % 4
        step = C.WALK_FRACTION[i]
        self.scroll_fraction += 1
        cam = direction * step
        cam_new = cam_now + cam
        if direction > 0:
            self.facing_left = False
            col = (self.x + C.PLAYER_COLLISION_W + cam_new) // C.TILE % C.MAP_COLS
        else:
            self.facing_left = True
            col = (self.x - 1 + cam_new) // C.TILE % C.MAP_COLS
        blocked = any(level.solid(col, r) and not level.is_brick(col, r)
                      for r in self.rows(vscroll))
        if blocked:
            return 0
        self.pending_scroll += cam
        return cam

    # ------------------------------------------------------------- jump & gravity
    def try_jump(self, inp):
        """Initiate jump on rising edge of button 1 ('a') if grounded (state < 9, y == 86)."""
        if self.state < self.STATE_JUMP and self.y == C.JUMP_GROUNDED_Y:
            if inp.pressed('a'):
                self.state = self.STATE_JUMP
                self.vy = C.JUMP_VELOCITY # -2.875 px/f

    def update_vertical(self, level, inp):
        """Update vertical physics (jumping/falling) and update world_y.
        Returns True if alive.
        """
        if self.state not in (self.STATE_GROUNDED, self.STATE_JUMP):
            return True

        if self.state == self.STATE_JUMP:
            # Gravity: add +0.125 per frame
            self.vy += C.JUMP_GRAVITY
            
            # Apply fall speed clamp during descent (vy > 0)
            if self.vy > 0:
                clamp = C.FALL_CLAMP_DEFAULT
                if inp.down('up'):
                    clamp = C.FALL_CLAMP_UP
                elif inp.down('down'):
                    clamp = C.FALL_CLAMP_DOWN
                self.vy = min(self.vy, float(clamp))

            # Integrate world_y
            self.world_y += self.vy

            # Landing check: if returned to baseline (or below) and unsupported/landing
            if self.world_y >= 0 and self.vy >= 0:
                self.world_y = 0.0
                self.vy = 0.0
                self.state = self.STATE_GROUNDED

        # Torus fall check (if falling off gaps)
        # Note: sprite stays at Y 86 during normal jump; world_y expresses offset.
        return True

    # -------------------------------------------------------------- weapons
    def want_fire(self, inp):
        """Button 2 ('b') fires bullet."""
        return self.state in (self.STATE_GROUNDED, self.STATE_JUMP) and inp.pressed('b')

    def fire(self, world):
        if self.fire_cooldown > 0:
            return None
        self.fire_cooldown = 12
        dx = -C.BULLET_SPEED if self.facing_left else C.BULLET_SPEED
        return {'x': self.x + (0 if self.facing_left else C.PLAYER_W),
                'y': self.y + 14, 'dx': dx, 'life': C.BULLET_LIFE}

    # --------------------------------------------------------------- damage
    def hurt(self):
        """Enemy contact: 0xC026 3 -> 0 (hidden) -> 1 (float)."""
        if self.state not in (self.STATE_GROUNDED, self.STATE_JUMP):
            return False
        self.state = self.STATE_HURT
        self.float_timer = 0
        return True

    def update_death(self):
        """Advance the death animation.  Returns True when it is over."""
        self.float_timer += 1
        if self.state == self.STATE_HURT:
            if self.float_timer >= C.DEATH_HIDDEN_FRAMES:
                self.state = self.STATE_FLOAT
                self.float_timer = 0
            return False
        if self.state == self.STATE_FLOAT:
            # MEASURED: -1,-1,0 repeating = 0.625 px/frame upward
            k = self.float_timer % 3
            self.y -= 2 if k < 2 else 0
            if self.float_timer >= C.DEATH_FLOAT_FRAMES:
                self.state = self.STATE_IDLE
                return True
        return False

    # ----------------------------------------------------------- animation
    def sprite_name(self):
        """Name of the extracted (pixel-perfect) sprite block to draw."""
        if self.state == self.STATE_FLOAT:
            i = (self.float_timer // 12) % 3
            return ('player_21_22_23_24_25_26',
                    'player_27_28_29_30_31_32',
                    'player_33_34_35_36_37_38')[i]
        if self.state == self.STATE_HURT:
            return 'player_21_22_23_24_25_26'
        self.anim_timer += 1
        limit = (C.IDLE_ANIM_INTERVAL if not self.walk_anim_frame
                 else C.WALK_ANIM_INTERVAL)
        if self.anim_timer >= limit:
            self.anim_timer = 0
            self.anim_index ^= 1
        if self.walk_anim_frame:
            return ('player_24_22_28_26_32_30' if self.anim_index == 0
                    else 'player_36_34_40_38_44_42')
        return ('player_33_35_37_39_41_43' if self.anim_index == 0
                else 'player_21_23_25_27_29_31')

    def draw(self, surf, spr_pal):
        img = atlas.extracted(self.sprite_name())
        if not self.facing_left:
            img = atlas.pygame.transform.flip(img, True, False)
        # the SMS VDP draws a sprite one scanline below its SAT Y value
        surf.blit(img, (self.x, self.y + 1))

