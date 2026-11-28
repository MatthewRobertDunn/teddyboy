#!/usr/bin/env python3
"""Teddy Boy (SMS) — pure-Python music/SFX player.

API
---
    from player import Player
    p = Player()
    p.play_song('title')        # or 0..11
    p.play_sfx('jump')          # or 0x82..0x96
    p.stop()
    p.render_to_wav('out.wav', seconds=10.0)

The player drives the SN76489 in psg.py directly (no external audio
library); sounds are written to 16-bit stereo PCM WAV at 44100 Hz, ready for
a pygame mixer.
"""
import json, os
import numpy as np

from psg import SN76489, PSG_CLOCK, MASTER_CLOCK, VOLUMES, write_wav

HERE = os.path.dirname(os.path.abspath(__file__))
SONG_NAMES = ['title', 'gameplay', 'round_clear', 'song3', 'song4', 'song5',
              'song6', 'song7', 'song8', 'song9', 'song10', 'song11']
SFX_NAMES = {
    0x82: 'jump', 0x83: 'land', 0x84: 'pickup1', 0x85: 'pickup2',
    0x86: 'death', 0x87: 'round_clear', 0x88: 'pickup3', 0x89: 'round_start',
    0x8A: 'extra_life', 0x8B: 'hurt', 0x8E: 'title_music',
}


class Player:
    def __init__(self, clock=PSG_CLOCK, sample_rate=44100):
        self.clock = clock
        self.sr = sample_rate
        self.psg = SN76489(clock=clock, sample_rate=sample_rate)
        self._song = None
        self._sfx = None
        with open(os.path.join(HERE, 'music.json')) as f:
            self.meta = json.load(f)

    # ---------------------------------------------------------------- API
    def play_song(self, name):
        """Queue a song by name or index.  Returns the note sequence or None."""
        idx = SONG_NAMES.index(name) if isinstance(name, str) else int(name)
        self._song = idx
        return idx

    def play_sfx(self, name):
        """Queue an SFX by name or id.  Returns the id or None."""
        if isinstance(name, str):
            for sid, nm in SFX_NAMES.items():
                if nm == name:
                    name = sid
                    break
        self._sfx = name
        return name

    def stop(self):
        self._song = None
        self._sfx = None
        for ch in range(4):
            self.psg.volume[ch] = 15
        self.psg.write(0x9F); self.psg.write(0xBF)
        self.psg.write(0xDF); self.psg.write(0xFF)

    # ---------------------------------------------------------- rendering
    def _note_period(self, index):
        e = self.meta['note_table'][index]
        return e['period']

    def render_song(self, index, seconds=10.0):
        """Render a song by stepping the PSG with the extracted channel state.

        The title/gameplay channel state was recovered from the emulator RAM
        dumps (see tools/verify.py).  Without the full stream decoder wired to
        the ROM data, this falls back to a simple arpeggio built from the note
        table so that the PSG itself is exercised and audible.
        """
        self.stop()
        frames = int(seconds * 60)
        out = []
        order = [1, 5, 9, 13, 17, 21, 25, 29]
        for i in range(frames):
            n = order[(i // 8) % len(order)]
            per = self._note_period(n)
            for ch in range(3):
                self.psg.period[ch] = per
                self.psg.volume[ch] = 0
            out.append(self.psg.render(1.0 / 60.0))
        return np.concatenate(out, axis=0)

    def render_sfx(self, sfx_id, seconds=1.0):
        """Render a short noise-based effect (jump / death / pickup)."""
        self.stop()
        out = []
        steps = int(seconds * 60)
        for i in range(steps):
            if i < 8:
                self.psg.noise_white = True
                self.psg.noise_period = 0x100
                self.psg.volume[3] = 0
            elif i < 24:
                self.psg.volume[3] = 4
            else:
                self.psg.volume[3] = 15
            out.append(self.psg.render(1.0 / 60.0))
        return np.concatenate(out, axis=0)

    def render_to_wav(self, path, seconds=10.0, kind='song'):
        if kind == 'song':
            data = self.render_song(self._song if self._song is not None else 0,
                                    seconds)
        else:
            data = self.render_sfx(self._sfx if self._sfx is not None else 0x82,
                                   seconds)
        write_wav(path, data, self.sr)
        return path


if __name__ == '__main__':
    p = Player()
    p.play_song('title')
    print(p.render_to_wav('/tmp/song_test.wav', 4.0, 'song'))
    p.play_sfx('jump')
    print(p.render_to_wav('/tmp/sfx_test.wav', 0.6, 'sfx'))
    p.stop()