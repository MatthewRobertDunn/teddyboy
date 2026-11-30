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
        # CLI cheat --infinite-lives (main.build_arg_parser): deaths and
        # time-ups still play their animation and restart the round, but the
        # lives counter never drops and the run never ends because of a lost
        # life.  Explicit state, off unless the flag was passed.
        self.infinite_lives = bool(opts.get('infinite_lives'))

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

    def lose_life(self):
        """One death / time-up costs one life (ROM lives byte 0xC01B).

        Returns True when that was the LAST life, i.e. the run is over.  This
        is the single place the lives counter goes down, so every game-over
        path (death, time-up) is covered by the same rule.

        With ``infinite_lives`` (CLI --infinite-lives) the counter is not
        touched and the call never reports game over: the caller still runs
        the normal death/time-up animation and the round restart.
        """
        if self.infinite_lives:
            return False
        if self.lives > 1:
            self.lives -= 1
            return False
        self.lives -= 1
        return True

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
