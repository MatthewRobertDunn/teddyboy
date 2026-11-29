"""Teddy Boy - Modern Edition. Entry point: window, main loop, scene manager.

Reverse-engineered reimplementation of Sega's 1985 Master System game
"Teddy Boy" (arcade original: Teddy Boy Blues). Python + SDL2 (pygame-ce).

Run:  python3 main.py            (windowed 4x)
      python3 main.py --scale 3 --crt --fullscreen
      SDL_VIDEODRIVER=dummy python3 tools/replay.py ...
"""
import json
import os
import sys

import pygame

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import config
from input import Input


# ------------------------------------------------------------------ options
def load_options():
    opts = {"scale": config.DEFAULT_SCALE, "crt": config.CRT_DEFAULT,
            "fullscreen": config.FULLSCREEN_DEFAULT, "mute": False}
    try:
        with open(os.path.join(config.USER_DIR, "options.json")) as f:
            opts.update(json.load(f))
    except Exception:
        pass
    return opts


def save_options(opts):
    try:
        os.makedirs(config.USER_DIR, exist_ok=True)
        with open(os.path.join(config.USER_DIR, "options.json"), "w") as f:
            json.dump(opts, f)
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
        self.set_scene('title')

    def set_scene(self, name):
        if name == 'pause':
            # remember what we paused so the pause scene can resume it
            self.scenes['pause'].under = self.scene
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


def main():
    argv = sys.argv[1:]
    opts = load_options()
    while argv:
        a = argv.pop(0)
        if a == '--scale' and argv:
            opts['scale'] = int(argv.pop(0))
        elif a == '--crt':
            opts['crt'] = True
        elif a == '--fullscreen' or a == '-f':
            opts['fullscreen'] = True
        elif a == '--mute':
            opts['mute'] = True
        elif a == '--windowed':
            opts['fullscreen'] = False
        elif a in ('--help', '-h'):
            print(__doc__)
            return
    run(opts)


if __name__ == "__main__":
    main()
