"""Teddy Boy - Modern Edition. Entry point: window, main loop, scene manager.

Reverse-engineered reimplementation of Sega's 1985 Master System game
"Teddy Boy" (arcade original: Teddy Boy Blues). Python + SDL2 (pygame-ce).

Run:  python3 main.py            (windowed 4x)
      python3 main.py --scale 3 --crt --fullscreen
      python3 main.py --level 7 --infinite-lives    (CLI cheats)
      SDL_VIDEODRIVER=dummy python3 tools/replay.py ...
"""
import argparse
import json
import os
import sys

import pygame

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
import game.constants as C
from input import Input


# ------------------------------------------------------------------ options
def load_options():
    opts = {"scale": config.DEFAULT_SCALE, "crt": config.CRT_DEFAULT,
            "fullscreen": config.FULLSCREEN_DEFAULT, "mute": False}
    try:
        with open(os.path.join(config.USER_DIR, "options.json")) as f:
            saved = json.load(f)
        # only the presentation keys are read back - a stale cheat key in the
        # file (or one written by an older build) must not resurrect itself
        for k in config.PERSISTED_OPTIONS:
            if k in saved:
                opts[k] = saved[k]
    except Exception:
        pass
    return opts


def save_options(opts):
    try:
        os.makedirs(config.USER_DIR, exist_ok=True)
        with open(os.path.join(config.USER_DIR, "options.json"), "w") as f:
            # never persist --level / --infinite-lives: cheats are per-run
            json.dump({k: opts[k] for k in config.PERSISTED_OPTIONS
                       if k in opts}, f)
    except Exception:
        pass


def load_high_score():
    try:
        with open(os.path.join(config.USER_DIR, "highscore.json")) as f:
            return int(json.load(f).get("top", 0))
    except Exception:
        return 0


def save_high_score(v):
    try:
        os.makedirs(config.USER_DIR, exist_ok=True)
        with open(os.path.join(config.USER_DIR, "highscore.json"), "w") as f:
            json.dump({"top": int(v)}, f)
    except Exception:
        pass


# ---------------------------------------------------------------------- CLI
def round_arg(text):
    """argparse type for --level: a round number the game can actually load.

    The level data holds rounds 1..ROUNDS_MAX (game/constants.py) and the ROM's
    own round-advance check ends the run at ROUNDS_MAX + 1, so anything outside
    1..ROUNDS_MAX is rejected here instead of failing later in Level().
    """
    try:
        n = int(text)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            '%r is not a round number (expected an integer 1-%d)'
            % (text, C.ROUNDS_MAX))
    if not 1 <= n <= C.ROUNDS_MAX:
        raise argparse.ArgumentTypeError(
            'round %d out of range (the game has rounds 1-%d)'
            % (n, C.ROUNDS_MAX))
    return n


def build_arg_parser():
    """The command line: the presentation flags plus the two cheats."""
    ap = argparse.ArgumentParser(
        prog='main.py',
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--scale', type=int, metavar='N', default=None,
                    help='window scale factor (default: saved, %d)'
                         % config.DEFAULT_SCALE)
    ap.add_argument('--crt', action='store_true', default=None,
                    help='CRT scanline overlay')
    ap.add_argument('-f', '--fullscreen', action='store_true', default=None,
                    help='start fullscreen')
    ap.add_argument('--windowed', action='store_true',
                    help='start windowed (wins over --fullscreen)')
    ap.add_argument('--mute', action='store_true', help='start muted')
    ap.add_argument('--level', type=round_arg, metavar='N', default=None,
                    help='start directly at round N (1-%d): skips the title '
                         'screen and enters the normal round card -> play '
                         'flow' % C.ROUNDS_MAX)
    ap.add_argument('--infinite-lives', action='store_true',
                    help='cheat: a death or a time-up never costs a life and '
                         'never ends the run (the death animation and the '
                         'round restart are unchanged; enemies still kill)')
    return ap


# --------------------------------------------------------------------- app
class App:
    """Owns the window, the shared game state and the scene stack."""

    def __init__(self, opts, headless=False):
        self.opts = opts
        self.headless = headless
        self.audio = None                     # set up in run()
        from scenes import GameState
        self.state = GameState(opts)
        self.state.top_score = load_high_score()
        # --level N (see build_arg_parser): the round to boot into, or None
        # for the normal title-screen start.  GameState owns the other cheat
        # (infinite_lives), so both flags are explicit state - never a global.
        self.start_level = opts.get('level')
        self._title_pal_i = 0
        self._pal_cache = {}
        self.scenes = None
        self.scene = None

    # -------------------------------------------------------------- scenes
    def build_scenes(self):
        from scenes.title import TitleScene
        from scenes.intro import IntroScene
        from scenes.play import PlayScene
        from scenes.bonus import BonusScene
        from scenes.bonusround import BonusRoundScene   # BONUSROUND
        from scenes.gameover import GameOverScene
        from scenes.pause import PauseScene
        self.scenes = {
            'title': TitleScene(self),
            'intro': IntroScene(self),
            'play': PlayScene(self),
            'bonus': BonusScene(self),
            'bonusround': BonusRoundScene(self),      # BONUSROUND
            'gameover': GameOverScene(self),
            'pause': PauseScene(self),
        }
        self.scene = self.scenes['title']
        # the boot scene must run its enter() too: every other scene entry
        # goes through set_scene() -> enter(), but the very first one was only
        # assigned, so TitleScene.enter() never ran and the title song
        # (ROM 0x95 @0x0826, fired when the real ROM sets its title state up)
        # was never requested at startup - the game began silent.  run() has
        # already created app.audio (and the mixer) before build_scenes(), so
        # the request reaches the mixer.
        if self.start_level:
            # --level N: no title screen.  Arm the round and enter the normal
            # round-card -> play flow, so intro.enter() and play.enter() run
            # exactly as after a death/clear (play.enter() then loads the
            # level for state.round instead of being handed a round).
            self.state.round = int(self.start_level)
            self.set_scene('intro')
        else:
            self.set_scene('title')

    def set_scene(self, name):
        prev = self.scene
        if name == 'pause':
            # remember what we paused so the pause scene can resume it
            self.scenes['pause'].under = prev
            # freeze the soundtrack without restarting the track
            self.audio.pause_music()
        elif prev is not None and prev.name == 'pause':
            # leaving the pause overlay: resume the song from its cursor and
            # put the frozen scene straight back - its per-round state is
            # still live, so re-entering it (enter() reloads the round)
            # would throw the pause away instead of resuming from it.
            self.audio.resume_music()
            self.scene = self.scenes[name]
            return
        self.scene = self.scenes[name]
        # every scene re-initialises its per-entry state through enter()
        enter = getattr(self.scene, 'enter', None)
        if enter:
            enter()

    # ------------------------------------------------------------ palettes
    def palette(self, name):
        if name == 'title':
            return self.title_palette()
        from game import atlas
        if name not in self._pal_cache:
            self._pal_cache[name] = atlas.state_palette(name)
        return self._pal_cache[name]

    def title_palette(self):
        from game import atlas
        names = ['title', 'title_alt', 'title', 'title_flash_3f']
        name = names[self._title_pal_i % len(names)]
        if name not in self._pal_cache:
            try:
                self._pal_cache[name] = atlas.state_palette(name)
            except Exception:
                self._pal_cache[name] = atlas.state_palette('title')
        return self._pal_cache[name]

    def cycle_title_palette(self):
        self._title_pal_i += 1

    def save_high_score(self):
        save_high_score(self.state.top_score)


# ---------------------------------------------------------------- scanlines
def build_scanlines(w, h):
    s = pygame.Surface((w, h), pygame.SRCALPHA)
    for y in range(0, h, 3):
        s.fill((0, 0, 0, 55), (0, y, w, 1))
    return s


def draw_crt(win, scanlines, w, h):
    win.blit(scanlines, (0, 0))
    vig = pygame.Surface((w, h), pygame.SRCALPHA)
    pygame.draw.rect(vig, (0, 0, 0, 45), (0, 0, w, h), 6)
    win.blit(vig, (0, 0))


# ------------------------------------------------------------------ main
def run(opts=None, headless=False, max_frames=None, scripted=None):
    opts = opts or load_options()
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy' if headless else '')
    pygame.init()
    pygame.display.set_caption("Teddy Boy - Modern Edition")
    if headless:
        w = h = None
        win = None
        screen = pygame.Surface((config.NATIVE_W, config.NATIVE_H))
    else:
        flags = pygame.SCALED
        if opts["fullscreen"]:
            flags |= pygame.FULLSCREEN
        w = config.NATIVE_W * opts["scale"]
        h = config.NATIVE_H * opts["scale"]
        win = pygame.display.set_mode((w, h), flags, vsync=True)
        screen = pygame.Surface((config.NATIVE_W, config.NATIVE_H))
    scanlines = None if headless else build_scanlines(w, h)
    inp = Input(scripted=scripted)
    app = App(opts, headless=headless)
    from game.audio import Audio
    app.audio = Audio()
    app.audio.muted = bool(opts.get('mute'))
    app.build_scenes()

    clock = pygame.time.Clock()
    frames = 0
    running = True
    while running:
        inp.update()
        if inp.quit_event:
            break
        if not headless and inp.pressed('fullscreen'):
            opts['fullscreen'] = not opts['fullscreen']
            pygame.display.toggle_fullscreen()
        if inp.pressed('crt'):
            opts['crt'] = not opts['crt']
        if inp.pressed('scale_down') or inp.pressed('scale_up'):
            step = -1 if inp.pressed('scale_down') else 1
            i = config.SCALE_OPTIONS.index(opts['scale']) \
                if opts['scale'] in config.SCALE_OPTIONS else 2
            opts['scale'] = config.SCALE_OPTIONS[max(0, min(
                len(config.SCALE_OPTIONS) - 1, i + step))]
        # scene transition
        nxt = app.scene.update(inp)
        if nxt and nxt in app.scenes:
            app.set_scene(nxt)
        app.scene.draw(screen)
        if not headless:
            win.blit(pygame.transform.scale(
                screen, (config.NATIVE_W * opts['scale'],
                         config.NATIVE_H * opts['scale'])), (0, 0))
            if opts.get('crt'):
                draw_crt(win, scanlines, w, h)
            pygame.display.flip()
            clock.tick(config.FPS)
        frames += 1
        if max_frames and frames >= max_frames:
            break
    save_options(opts)
    app.save_high_score()
    pygame.quit()
    return frames


def main(argv=None):
    """Parse the command line over the saved options and run the game."""
    argv = sys.argv[1:] if argv is None else argv
    args = build_arg_parser().parse_args(argv)
    opts = load_options()
    # command line wins over the saved presentation options; a flag that was
    # not given leaves the saved value alone (argparse default None)
    if args.scale is not None:
        opts['scale'] = args.scale
    if args.crt is not None:
        opts['crt'] = args.crt
    if args.fullscreen is not None:
        opts['fullscreen'] = args.fullscreen
    if args.windowed:
        opts['fullscreen'] = False
    if args.mute:
        opts['mute'] = True
    # cheats: explicit, inspectable options read by App (level) and GameState
    # (infinite_lives).  They are stripped again by save_options(), so they
    # never become the default for the next launch.
    opts['level'] = args.level
    opts['infinite_lives'] = bool(args.infinite_lives)
    run(opts)


if __name__ == "__main__":
    main()
