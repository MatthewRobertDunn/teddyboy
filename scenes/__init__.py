"""Scene base class + the game state that travels between scenes."""


class GameState:
    """Shared state (score, lives, round, options, high score)."""

    def __init__(self, opts):
        self.opts = opts
        self.round = 1
        self.lives = 3
        self.score = 0
        self.top_score = 0
        self.players = 1
        self.two_player = False
        self.next_scene = None
        self.transition = None
        self.pending = {}          # extras handed to the next scene
        self.bonus = None
        self.game_over = False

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
