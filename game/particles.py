"""Particles / screen shake (modern presentation juice; not in the original)."""
import random

import pygame


class Particle:
    __slots__ = ('x', 'y', 'vx', 'vy', 'life', 'max_life', 'color', 'size')

    def __init__(self, x, y, vx, vy, life, color, size=1):
        self.x, self.y = x, y
        self.vx, self.vy = vx, vy
        self.life = self.max_life = life
        self.color = color
        self.size = size


class Particles:
    def __init__(self):
        self.items = []
        self.shake = 0
        self.flash = 0

    def _spawn(self, x, y, n, colors, speed, life, size=1):
        for _ in range(n):
            a = random.uniform(0, 6.283)
            s = random.uniform(0.2, speed)
            self.items.append(Particle(x, y, s * 3 * (a and 1) * a, 0,
                                       life, random.choice(colors), size))

    # ------------------------------------------------------------ emitters
    def dust(self, x, y):
        """Landing dust."""
        for _ in range(8):
            self.items.append(Particle(
                x + random.uniform(-6, 6), y,
                random.uniform(-0.4, 0.4), random.uniform(-0.6, -0.1),
                random.randint(8, 16), (248, 252, 248), 1))

    def muzzle(self, x, y):
        self.flash = 3
        for _ in range(5):
            self.items.append(Particle(
                x, y, random.uniform(-1.5, 1.5), random.uniform(-0.5, 0.5),
                random.randint(4, 8), (248, 252, 0), 1))

    def pop(self, x, y):
        self.shake = max(self.shake, 4)
        for _ in range(14):
            self.items.append(Particle(
                x + 8, y + 12, random.uniform(-1.6, 1.6),
                random.uniform(-1.6, 1.0), random.randint(10, 22),
                random.choice([(248, 0, 0), (248, 252, 0), (0, 252, 0)]), 2))

    def brick(self, col, row):
        self.shake = max(self.shake, 3)
        for _ in range(10):
            self.items.append(Particle(
                col * 8 + 4, row * 8 + 4, random.uniform(-1.2, 1.2),
                random.uniform(-1.6, -0.2), random.randint(10, 20),
                random.choice([(248, 252, 248), (0, 252, 248)]), 1))

    def collect(self, x, y):
        for _ in range(10):
            self.items.append(Particle(
                x + 8, y + 12, random.uniform(-1, 1), random.uniform(-1.4, -0.2),
                random.randint(12, 24), (248, 252, 0), 1))

    # ------------------------------------------------------------- update
    def update(self):
        for p in self.items:
            p.x += p.vx
            p.y += p.vy
            p.vy += 0.06
            p.life -= 1
        self.items = [p for p in self.items if p.life > 0]
        if self.shake:
            self.shake -= 1
        if self.flash:
            self.flash -= 1

    def draw(self, surf):
        for p in self.items:
            surf.fill(p.color, (int(p.x), int(p.y), p.size, p.size))
        if self.flash:
            overlay = pygame.Surface(surf.get_size(), pygame.SRCALPHA)
            overlay.fill((255, 255, 255, 40))
            surf.blit(overlay, (0, 0))

    @property
    def offset(self):
        if not self.shake:
            return (0, 0)
        return (random.randint(-2, 2), random.randint(-2, 2))
