"""Audio: thin wrapper over the extracted PSG player (audio/psg.py+player.py).

* Songs/SFX are rendered with the pure-Python SN76489 into a pygame Sound
  (cached, so repeated SFX are cheap) and played through the mixer.
* If numpy/the PSG module is unavailable, or the mixer cannot start (e.g.
  SDL_VIDEODRIVER=dummy with no audio), everything degrades to a silent
  no-op and the game keeps running.

SFX ids map to the ROM's one-shot codes written to RAM 0xC080
(dispatch table 0x4D7C): 0x82 jump/land, 0x84/85/88 pickups, 0x86 death,
0x87 round clear, 0x89 round start, 0x8B hurt, 0x8E title.
"""
import os
import sys
import threading

import pygame

import game.constants as C

_AUDIO_DIR = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), 'audio')

SFX_CODES = {
    'jump': 0x82, 'land': 0x83, 'pickup1': 0x84, 'pickup2': 0x85,
    'death': 0x86, 'round_clear': 0x87, 'pickup3': 0x88,
    'round_start': 0x89, 'extra_life': 0x8A, 'hurt': 0x8B,
    'title': 0x8E,
}


class Audio:
    def __init__(self):
        self.enabled = False
        self.muted = False
        self._player = None
        self._sounds = {}
        self._songs = {}
        self._rendering = set()
        self._current = None
        try:
            pygame.mixer.init(frequency=22050, size=-16, channels=1,
                              buffer=1024)
            self.enabled = True
        except Exception:
            self.enabled = False
        if self.enabled:
            try:
                sys.path.insert(0, _AUDIO_DIR)
                from player import Player, SONG_NAMES  # noqa: E402
                self._song_names = SONG_NAMES
                self._player = Player()
            except Exception as e:                 # pragma: no cover
                print('audio: PSG player unavailable (%s)' % e)
                self._player = None

    # ---------------------------------------------------------------- API
    def play_song(self, name):
        if self.muted or not self.enabled:
            return
        key = name if isinstance(name, str) else C.__dict__.get(name, name)
        if self._current == key or key in self._rendering:
            return
        self.stop_music()
        # the pure-Python PSG render of a full song takes seconds; do it in
        # the background so the game never freezes on a scene change
        self._rendering.add(key)

        def _go():
            try:
                snd = self._render_song(key)
                if snd is not None and not self.muted and self.enabled:
                    self._current = key
                    self._channel = snd.play(loops=-1, fade_ms=200)
            finally:
                self._rendering.discard(key)

        threading.Thread(target=_go, daemon=True).start()

    def play_sfx(self, name):
        if self.muted or not self.enabled:
            return
        snd = self._sounds.get(name)
        if snd is None:
            snd = self._render_sfx(name)
            self._sounds[name] = snd
        if snd is not None:
            snd.play()

    def stop_music(self):
        if self.enabled:
            pygame.mixer.stop()
        self._current = None

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            self.stop_music()
        return self.muted

    # ------------------------------------------------------------ internals
    def _render_song(self, name):
        if self._player is None:
            return None
        key = ('song', name)
        if key not in self._songs:
            try:
                data = self._player.render_song(
                    self._song_names.index(name)
                    if isinstance(name, str) else int(name), seconds=8.0)
                self._songs[key] = self._make_sound(data)
            except Exception as e:                 # pragma: no cover
                print('audio: song render failed (%s)' % e)
                self._songs[key] = None
        return self._songs[key]

    def _render_sfx(self, name):
        if self._player is None:
            return None
        code = SFX_CODES.get(name)
        if code is None:
            return None
        key = ('sfx', name)
        if key not in self._sounds:
            try:
                data = self._player.render_sfx(code, seconds=0.5)
                self._sounds[key] = self._make_sound(data)
            except Exception as e:                 # pragma: no cover
                print('audio: sfx render failed (%s)' % e)
                self._sounds[key] = None
        return self._sounds.get(key)

    def _make_sound(self, data):
        if data is None:
            return None
        import numpy as np
        arr = np.asarray(data, dtype=np.float32)
        arr = np.clip(arr, -1.0, 1.0)
        pcm = (arr * 16000).astype(np.int16)
        return pygame.sndarray.make_sound(pcm)
