"""Audio: plays the ROM-accurate rendered sound set from assets/audio/.

Every song and every SFX of the original ROM's PSG driver (SN76489, port
0x7F, dispatch table 0x4D7C/0x4DA8, codes 0x81-0x96) was captured from the
actual sound-driver code running in an emulator and is shipped as OGG Vorbis
(44100 Hz stereo) in assets/audio/songs + assets/audio/sfx.  This module is
file playback only - there is no synthesiser/fallback path: if a file is
missing, the sound is silently skipped (one log line).

Song/SFX -> ROM code mapping lives in assets/audio/audio_map.json (see
audio/FIX_NOTES.md for the full scene -> code -> file table).
"""
import json
import os

import pygame

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_AUDIO_DIR = os.path.join(_ROOT, 'assets', 'audio')
_MAP_PATH = os.path.join(_AUDIO_DIR, 'audio_map.json')

# engine name -> ROM SFX code (see audio_map.json "engine_names" for files)
SFX_CODES = {
    'jump': '0x85', 'land': '0x8A', 'pickup1': '0x84', 'pickup2': '0x88',
    'pickup3': '0x87', 'death': '0x8E', 'round_clear': '0x92',
    'round_start': '0x89', 'extra_life': '0x82', 'hurt': '0x8B',
    'title': '0x95',
}
# songs loop seamlessly (the ROM driver loops them via its E5 stream jumps)
LOOPING_SONGS = {'title', 'gameplay'}


def _init_mixer():
    # 44100 Hz matches the rendered files exactly (no resampling artefacts);
    # stereo, 16-bit signed, small buffer for low latency SFX.
    try:
        pygame.mixer.pre_init(frequency=44100, size=-16, channels=2, buffer=512)
        if pygame.get_init():
            pygame.mixer.quit()
        pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
        return True
    except Exception as e:                                  # pragma: no cover
        print('audio: mixer unavailable (%s)' % e)
        return False


class Audio:
    """File playback: music via pygame.mixer.music, SFX via Sound channels."""

    def __init__(self):
        self.enabled = _init_mixer()
        self.muted = False
        self._map = {}
        self._sounds = {}          # key -> pygame.mixer.Sound
        self._missing = set()
        self._current = None
        if self.enabled:
            try:
                with open(_MAP_PATH) as f:
                    self._map = json.load(f)
            except Exception as e:                          # pragma: no cover
                print('audio: audio_map.json missing (%s)' % e)

    # ------------------------------------------------------------------ API
    def play_song(self, name):
        """Start a song by engine name ('title'/'gameplay'/'bonus')."""
        if self.muted or not self.enabled:
            return
        key = name if isinstance(name, str) else str(name)
        if self._current == ('song', key):
            return
        path = self._resolve_song(key)
        if path is None:
            return
        try:
            pygame.mixer.music.load(path)
            loops = -1 if key in LOOPING_SONGS else 0
            pygame.mixer.music.play(loops)
            self._current = ('song', key)
        except Exception as e:                              # pragma: no cover
            self._warn(path, e)

    def play_round_start(self, rnd=1):
        """Round-start jingle; the ROM plays a different variant per round."""
        self.stop_music()
        idx = ((int(rnd) - 1) % 12) + 1
        self._play_sfx_file('sfx/round_start_%d.ogg' % idx)

    def play_sfx(self, name):
        """Play a one-shot SFX by engine name or ROM code ('0x86')."""
        if self.muted or not self.enabled:
            return
        code = SFX_CODES.get(name, name)
        if str(code) == '0x89':                 # per-round round-start jingle
            self.play_round_start()
            return
        path = self._map.get('codes', {}).get(str(code)) \
            if not str(code).startswith('sfx/') else str(code)
        if path is None:
            path = self._map.get('engine_names', {}).get(name)
        if path is None:
            self._warn('sfx:%s' % name, 'no mapping')
            return
        self._play_sfx_file(path)

    def stop_music(self):
        if self.enabled:
            try:
                pygame.mixer.music.stop()
                pygame.mixer.music.unload()
            except Exception:
                pass
        self._current = None

    def toggle_mute(self):
        self.muted = not self.muted
        if self.muted:
            self.stop_music()
            pygame.mixer.stop()
        return self.muted

    # ------------------------------------------------------------- internals
    def _resolve_song(self, key):
        files = {
            'title': 'songs/music_title.ogg',
            'gameplay': 'songs/music_game.ogg',
            'bonus': 'songs/music_bonus.ogg',
            'round_clear': 'songs/music_bonus.ogg',
        }
        path = files.get(key)
        if path is None:
            path = self._map.get('engine_names', {}).get(key)
        if path is None:
            self._warn('song:%s' % key, 'no mapping')
            return None
        full = os.path.join(_AUDIO_DIR, path)
        if not os.path.isfile(full):
            self._warn(full, 'missing file')
            return None
        return full

    def _play_sfx_file(self, rel):
        full = os.path.join(_AUDIO_DIR, rel)
        snd = self._sounds.get(rel)
        if snd is None:
            if not os.path.isfile(full):
                self._warn(full, 'missing file')
                self._sounds[rel] = False
                return
            try:
                snd = pygame.mixer.Sound(full)
            except Exception as e:                          # pragma: no cover
                self._warn(full, e)
                self._sounds[rel] = False
                return
            self._sounds[rel] = snd
        if snd:
            snd.play()

    def _warn(self, what, e):
        if what in self._missing:
            return
        self._missing.add(what)
        print('audio: skipping %s (%s)' % (what, e))
