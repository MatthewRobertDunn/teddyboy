"""Scoring: 6-digit BCD score (3 bytes per player), extra lives, tallies.

ROM 0x34CF (`score_add`) adds a 3-byte BCD value from the point table at ROM
0x355C to the player's 3-byte BCD score with `daa` after every byte.  After
the add, the *top byte* of the result is compared with 4 (ROM 0x351C): if it
is >= SCORE_EXTRA_LIFE_CARRY an extra life is granted (lives byte at
0xC01B/0xC01D, SFX 0x90), guarded by a one-shot flag so it fires at most once
per round.  Everything here routes through Score.add() so the rule is live.
"""
import game.constants as C

_MAX = 999999          # 6 BCD digits


def bcd_add(score, amount):
    """ROM 0x34CF BCD add: returns (new_score, top_byte).

    The score is a 6-digit decimal number whose digits are the ROM's 3 BCD
    bytes, so the add is done digit-wise with a decimal carry (exactly the
    ROM's `adc` + `daa` chain).  ``top_byte`` is the high byte of the result,
    i.e. its two most significant digits (the 10^4/10^5 pair); the ROM grants
    an extra life when it is >= 4 (ROM 0x351C).
    """
    a = '%06d' % (int(score) % 1000000)
    b = '%06d' % (int(amount) % 1000000)
    carry = 0
    out = ''
    for i in range(5, -1, -1):
        d = int(a[i]) + int(b[i]) + carry
        if d >= 10:
            d -= 10
            carry = 1
        else:
            carry = 0
        out = str(d) + out
    return min(int(out), _MAX), int(out[:2])


def table_points(index):
    """Points for score-table entry ``index`` (ROM 0x355C, 3 BCD bytes per
    entry; decomp 0x34E1: 'value 1 = 10 points' -> points = 10 x BCD value)."""
    from game import atlas
    tbl = atlas.rom_data()['score_table']
    entry = tbl[3 * index:3 * index + 3]
    v = 0
    for i, b in enumerate(entry):
        v |= (b & 0xFF) << (8 * i)
    dec = 0
    for shift in range(0, 24, 4):
        dec += ((v >> shift) & 0xF) * (10 ** (shift // 4))
    return dec * 10


# Known event -> score-table index (ROM 0x355C).  The full event attribution
# is still SEEDED; the two measured ones (manual p.8: shooting a monster =
# 10 points, collecting it = 200) land exactly on table entries 1 and 3.
SCORE_EVENTS = {
    'shoot': 1,        # 10 points
    'collect': 3,      # 200 points
}


def event_points(name, fallback):
    """Points for an event: the ROM table entry when it is attributed, else
    the SEEDED fallback constant."""
    from game import atlas
    idx = SCORE_EVENTS.get(name)
    tbl = atlas.rom_data()['score_table']
    if idx is not None and 3 * idx + 3 <= len(tbl):
        return table_points(idx)
    return fallback


class Score:
    """One player's score/lives bookkeeping (P1 and P2 instances)."""

    def __init__(self):
        self.score = 0
        self.lives = C.LIVES_START
        self.round = 1
        self.extra_life_guard = False      # ROM round_flags bit 1 (one-shot)

    def begin_round(self):
        """New round: re-arm the one-shot extra-life flag (ROM round_flags)."""
        self.extra_life_guard = False

    def add(self, amount):
        """ROM 0x34CF: BCD add + extra-life rule.

        Returns (points_gained, lives_gained).
        """
        before = self.score
        self.score, top = bcd_add(self.score, amount)
        gained = self.score - before
        lives = 0
        if top >= C.SCORE_EXTRA_LIFE_CARRY and not self.extra_life_guard:
            self.extra_life_guard = True
            self.lives += 1
            lives = 1
        return gained, lives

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
