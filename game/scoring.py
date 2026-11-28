"""Scoring: 6-digit BCD score (3 bytes per player), extra lives, tallies.

The point table lives at ROM 0x355C (3 bytes per entry, BCD), but the events
that consume each entry are not attributed yet - so the per-event values are
SEEDED constants here and everything routes through add() so a table swap is a
one-file change.
"""
import game.constants as C

_MAX = 999999


def _bcd_add(score, amount):
    """Add a decimal amount to the BCD score, returning the carry count.

    ROM 0x4D3A keeps the score as 3 BCD bytes; an extra life is awarded when
    the carry chain produces a value >= SCORE_EXTRA_LIFE_CARRY.
    """
    total = score + amount
    carries = 0
    v = score
    while v > 0:
        carries += 1
        v //= 100000
    return min(total, _MAX), 1 if amount >= 100000 or total >= 100000 else 0


class Score:
    """One player's score/lives/round bookkeeping (P1 and P2 instances)."""

    def __init__(self):
        self.score = 0
        self.lives = C.LIVES_START
        self.round = 1
        self.extra_life_marks = 0

    def add(self, amount):
        before = self.score
        self.score = min(_MAX, self.score + amount)
        # extra life thresholds (every SCORE_EXTRA_LIFE_AT points)
        gained = 0
        while self.score >= (self.extra_life_marks + 1) * C.SCORE_EXTRA_LIFE_AT:
            self.extra_life_marks += 1
            gained += 1
        if gained:
            self.lives += gained
        return self.score - before, gained

    # ---------------------------------------------------------- BCD helpers
    @staticmethod
    def digits(value, width=6):
        return ('%0*d' % (width, value))

    def text(self, width=6):
        return self.digits(self.score, width)


# Category bonus counters for the round tally screen (RAM 0xC055-0xC05A,
# computed by ROM 0x386E).
class BonusTally:
    def __init__(self):
        self.time = 0          # remaining timer units
        self.enemies = 0       # enemies collected
        self.bonus = 0         # special/perfect bonus points
        self.perfect = False

    def points(self):
        return (self.time * 10 + self.enemies * C.ENEMY_COLLECT_SCORE +
                self.bonus)
