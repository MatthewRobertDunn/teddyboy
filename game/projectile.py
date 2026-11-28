"""Bullets (measured: A fires, 8x8 sprite pattern 2, 5 px/frame, 24 frames)."""
import game.constants as C
from game import atlas


class Bullet:
    def __init__(self, x, y, dx, wy=None):
        self.x = x                    # screen x (the world scrolls under it)
        self.y = y                    # screen y
        # world (name-table) y, baked in at spawn exactly like the ROM
        # (0x1BCD: entity y = 0x62 + vscroll at the fire frame) so the bullet
        # keeps testing the same map row even while the world scrolls
        self.wy = y if wy is None else wy
        self.dx = dx
        self.life = C.BULLET_LIFE
        self.dead = False

    def update(self):
        self.x = (self.x + self.dx) % C.MAP_W_PX
        self.life -= 1
        if self.life <= 0:
            self.dead = True

    def rect(self):
        return (self.x, self.y, C.BULLET_SIZE, C.BULLET_SIZE)

    def draw(self, surf, spr_pal):
        surf.blit(atlas.sprite_pattern(C.BULLET_PATTERN, spr_pal),
                  (int(self.x), int(self.y) + 1))   # +1: SMS sprite Y rule


class BulletManager:
    def __init__(self):
        self.bullets = []

    def fire(self, x, y, dx, wy=None):
        if len(self.bullets) < 4:
            self.bullets.append(Bullet(x, y, dx, wy))

    def update(self):
        for b in self.bullets:
            b.update()
        self.bullets = [b for b in self.bullets if not b.dead]

    def draw(self, surf, spr_pal):
        for b in self.bullets:
            b.draw(surf, spr_pal)
