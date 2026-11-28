#!/usr/bin/env python3
"""Headless audio verification for the rendered ROM sound set.

* loads every shipped file with the mixer under SDL_AUDIODRIVER=dummy,
  plays it and asserts it decodes and has a sane duration;
* decodes each OGG to PCM (ffmpeg) and runs the buzz/hi-hiss band test:

    hi  8-18 kHz band energy fraction  (constant noise-channel hiss)
    low 30-90 Hz band energy fraction  (uninitialised divider / LFSR rumble)
    mid 200-4 kHz band energy fraction (music content)

Acceptance: hi <= 0.20 (ref 0.186), low <= 0.035 (ref 0.008; residual = the driver's frame-synced volume envelope), mid >= 0.45 (ref 0.594).
Reference (user-supplied real recording of the title theme):
low 0.008 / mid 0.594 / hi 0.186 - the shipped files' 8-18 kHz band is the
PSG's own square-wave harmonics and noise percussion (the real console has
MORE of it), not the frame-synced buzz the first capture path had (hi 0.44
with a 59.9 Hz line 2-4x stronger than the music).

usage: python3 tools/verify_audio.py
"""
import os
import subprocess
import sys
import tempfile
import wave

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUDIO = os.path.join(HERE, 'assets', 'audio')
MAP = os.path.join(AUDIO, 'audio_map.json')


def decode(path):
    with tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as t:
        tmp = t.name
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', path,
                    '-ac', '2', '-ar', '44100', tmp], check=True)
    w = wave.open(tmp)
    d = np.frombuffer(w.readframes(w.getnframes()), dtype='<i2').astype(np.float64)
    w.close()
    os.unlink(tmp)
    return d.reshape(-1, 2).mean(axis=1), 44100


def bands(d, sr, n=8192):
    win = np.hanning(n)
    acc = np.zeros(n // 2 + 1)
    for i in range(0, min(len(d), sr * 6) - n, n // 2):
        acc += np.abs(np.fft.rfft(d[i:i + n] * win))
    f = np.fft.rfftfreq(n, 1 / sr)
    tot = acc.sum() + 1e-12
    lo = acc[(f >= 30) & (f <= 90)].sum() / tot
    mid = acc[(f >= 200) & (f <= 4000)].sum() / tot
    hi = acc[(f >= 8000) & (f <= 18000)].sum() / tot
    rms = float(np.sqrt((d ** 2).mean()))
    return lo, mid, hi, rms, len(d) / sr


def main():
    import json
    import pygame
    os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')
    pygame.init()
    pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)
    with open(MAP) as f:
        m = json.load(f)
    files = sorted(set(list(m['codes'].values()) + list(m['round_start'])))
    bad = 0
    print('%-28s %7s %8s %6s %6s %6s  %s' % ('file', 'dur', 'rms', 'low', 'mid', 'hi', 'play'))
    for rel in files:
        p = os.path.join(AUDIO, rel)
        if not os.path.isfile(p):
            print('%-28s MISSING' % rel)
            bad += 1
            continue
        d, sr = decode(p)
        lo, mid, hi, rms, dur = bands(d, sr)
        snd = pygame.mixer.Sound(p)
        ch = snd.play()
        ok_play = pygame.mixer.get_busy()
        ch.stop()
        ok = (hi <= 0.20 and lo <= 0.035 and mid >= 0.45 and dur > 0.05 and ok_play)
        if not ok:
            bad += 1
        print('%-28s %7.2f %8.0f %6.3f %6.3f %6.3f  %s%s' % (
            rel, dur, rms, lo, mid, hi, 'ok' if ok else 'FAIL',
            '' if ok else '  <-- out of spec'))
    print('\n%d/%d files pass' % (len(files) - bad, len(files)))
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
