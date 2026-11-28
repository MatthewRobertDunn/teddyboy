"""Scene base class + the game state that travels between scenes."""


class GameState:
    """Shared state (score, lives, round, options, high score).

    score/lives live in a game.scoring.Score instance so that every
    ``add_score()`` goes through the ROM's BCD add + extra-life rule
    (ROM 0x34CF/0x351C); plain attribute writes still work.
    """

    def __init__(self, opts):
        from game.scoring import Score
        self.opts = opts
        self.scorer = Score()
        self.round = 1
        self.top_score = 0
        self.players = 1
        self.two_player = False
        self.next_scene = None
        self.transition = None
        self.pending = {}          # extras handed to the next scene
        self.bonus = None
        self.game_over = False
        self.dice_bonus = False

    # score/lives delegate to the Score object (ROM BCD bookkeeping) ----
    @property
    def score(self):
        return self.scorer.score

    @score.setter
    def score(self, v):
        self.scorer.score = max(0, min(999999, int(v)))

    @property
    def lives(self):
        return self.scorer.lives

    @lives.setter
    def lives(self, v):
        self.scorer.lives = max(0, int(v))

    def add_score(self, amount):
        """Add points through the ROM score add (0x34CF): BCD add plus the
        extra-life rule (top byte >= 4 -> one extra life per round).
        Returns (points_gained, lives_gained)."""
        return self.scorer.add(amount)

    # ------------------------------------------------------------- helpers
    def goto(self, name, **pending):
        self.next_scene = name
        self.pending = pending


class Scene:
    """A screen.  update() may return the name of the next scene."""

    name = 'scene'

    def __init__(self, app):
        self.app = app
        self.state = app.state
        self.frame = 0

    def update(self, inp):
        self.frame += 1
        nxt = self.state.next_scene
        self.state.next_scene = None
        self.state.pending = {}
        return nxt

    def draw(self, surf):
        raise NotImplementedError

    # shared convenience ------------------------------------------------
    @property
    def audio(self):
        return self.app.audio
