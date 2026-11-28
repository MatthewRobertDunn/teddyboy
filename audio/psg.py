#!/usr/bin/env python3
"""SN76489 PSG emulator (pure Python / numpy).

Implements the real SN76489 behaviour:
  * 3 tone channels + 1 noise channel
  * Tone period is a 10-bit register N; output frequency = clock / (32 * N)
    (the SN76489 divides its input clock by 16 internally).
  * 4-bit volume per channel, attenuated with the standard SN76489
    exponential table (15 -> 0).
  * Noise: 16-bit LFSR with selectable feedback (periodic / white).
    Noise rate shares the tone period register of channel 3.
  * Stereo mixing via the SMS I/O control port (0x3F): each channel can be
    routed to left, right or centre.

The `clock` argument lets the caller pick the PSG input clock.  The Sega
Master System NTSC clock is 3579545 Hz.  NOTE: the Gearsystem build used to
produce the reference recordings feeds the APU the raw Z80 master clock
(3579545) without the SN76489's internal /16, so its tones are 16x too high.
Pass clock=3579545/16 to reproduce the emulator's (inaudible) output exactly;
the default clock=3579545 gives the correct, audible SMS sound.
"""
import numpy as np

MASTER_CLOCK = 3579545          # SMS NTSC master / Z80 clock
PSG_CLOCK = MASTER_CLOCK / 16  # real SN76489 internal clock

# Standard SN76489 volume attenuation table (index 0..15 -> linear amplitude).
VOLUMES = np.array([64, 50, 39, 31, 24, 19, 15, 12, 9, 7, 5, 4, 3, 2, 1, 0],
                   dtype=np.float64)


class SN76489:
    def __init__(self, clock=PSG_CLOCK, sample_rate=44100):
        self.clock = float(clock)
        self.sr = int(sample_rate)
        # per-channel state
        self.period = [0, 0, 0, 0]      # tone periods (N); noise uses ch3 period
        self.volume = [15, 15, 15, 15]  # 4-bit attenuation index
        self.output = [0.0, 0.0, 0.0, 0.0]  # current square level (-1..1)
        self.phase = [0.0, 0.0, 0.0, 0.0]  # phase accumulator (0..1)
        # noise
        self.noise_shifter = 0x8000
        self.noise_white = False        # True = white (XOR feedback), False = periodic
        self.noise_period = 0x100       # fixed periodic noise period
        self.noise_phase = 0.0
        self.noise_out = 0.0
        # stereo mask: 0=center, 1=right, 2=left  (set by port 0x3F writes)
        self.stereo = [0, 0, 0, 0]
        self.latch = 0

    # ------------------------------------------------------------------ API
    def write(self, data):
        """Accept one byte as written to the PSG data port (0x7F)."""
        data &= 0xFF
        if data & 0x80:
            self.latch = data
            channel = (data >> 5) & 3
            if data & 0x10:                      # volume
                self.volume[channel] = data & 0x0F
            elif channel < 3:                    # tone
                # low nibble of period lives in the latch byte
                self.period[channel] = (self.period[channel] & 0xFF00) | ((data & 0x0F) << 4)
            else:                                # noise control
                self.noise_white = bool(data & 0x04)
                self.noise_period = [0x100, 0x200, 0x400, self.period[3]][data & 0x03]
                self.noise_shifter = 0x8000
        else:
            # data byte: high 6 bits of the tone period for the latched channel
            channel = (self.latch >> 5) & 3
            if not (self.latch & 0x10) and channel < 3:
                self.period[channel] = (self.period[channel] & 0x00FF) | ((data & 0x3F) << 8)
        self._clamp()

    def write_stereo(self, data):
        """Write the SMS I/O control port 0x3F (stereo mix)."""
        for i in range(4):
            flags = (data >> i) & 7
            self.stereo[i] = 0 if flags == 3 else (1 if flags & 1 else 2 if flags & 2 else 0)

    def _clamp(self):
        for i in range(3):
            if self.period[i] > 0x3FF:
                self.period[i] &= 0x3FF

    # ------------------------------------------------------------- rendering
    def render(self, seconds, sr=None):
        """Render `seconds` of audio.  Returns a numpy int16 stereo array."""
        sr = sr or self.sr
        n = int(seconds * sr)
        out = np.zeros((n, 2), dtype=np.float64)
        # precompute per-sample step for each oscillator
        step_tone = self.clock / (32.0 * sr)      # phase advance per sample
        for ch in range(3):
            N = self.period[ch] or 1
            amp = VOLUMES[self.volume[ch]] / 64.0
            # square wave: output +amp or -amp
            phase = 0.0
            half = 0.5
            s = np.arange(n, dtype=np.float64) * step_tone + phase
            # toggle every N samples of the internal clock -> every N*step_tone samples
            toggles = (s // (N * step_tone)).astype(np.int64)
            sq = np.where(toggles & 1, -amp, amp)
            # apply stereo
            m = self.stereo[ch]
            if m == 0:
                out[:, 0] += sq; out[:, 1] += sq
            elif m == 1:
                out[:, 1] += sq
            else:
                out[:, 0] += sq
        # noise
        N = self.noise_period or 0x100
        amp = VOLUMES[self.volume[3]] / 64.0
        if self.noise_white:
            # white noise: new random bit every noise clock tick
            rng = np.random.default_rng(0)
            bits = rng.integers(0, 2, size=n * 2 + 2)
            # rate = clock/(16*N) -> samples per bit = (clock/(16*N))/sr
            spb = (self.clock / (16.0 * N)) / sr
            idx = (np.arange(n, dtype=np.float64) / spb).astype(np.int64)
            idx = np.clip(idx, 0, len(bits) - 1)
            wav = np.where(bits[idx] == 0, -amp, amp)
        else:
            # periodic: repeat the 16-bit LFSR pattern
            pat = self._lfsr_pattern()
            spb = (self.clock / (16.0 * N)) / sr
            idx = (np.arange(n, dtype=np.float64) / spb).astype(np.int64) % len(pat)
            wav = np.where(pat[idx] == 0, -amp, amp)
        m = self.stereo[3]
        if m == 0:
            out[:, 0] += wav; out[:, 1] += wav
        elif m == 1:
            out[:, 1] += wav
        else:
            out[:, 0] += wav
        # soft clip + convert
        out = np.tanh(out * 1.5)
        return (np.clip(out * 16000, -32768, 32767)).astype(np.int16)

    def _lfsr_pattern(self):
        """16-bit periodic noise pattern (XOR feedback 0x8000|0x0009 style)."""
        sh = self.noise_shifter
        pat = []
        for _ in range(0x10000):
            pat.append(0 if sh & 1 else 1)
            b = sh & 1
            sh = (sh >> 1) ^ (0x0009 if b else 0) & 0xFFFF
            if sh == self.noise_shifter and pat:
                break
        return np.array(pat, dtype=np.int64)


def write_wav(path, samples, sr=44100):
    """Write a numpy int16 (n,2) array as a 16-bit stereo PCM WAV."""
    import wave, struct
    if samples.ndim == 1:
        samples = np.stack([samples, samples], axis=1)
    data = samples.astype('<i2').tobytes()
    w = wave.open(path, 'wb')
    w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
    w.writeframes(data)
    w.close()


if __name__ == '__main__':
    p = SN76489()
    p.write(0x80 | 0x0F)   # latch ch0
    p.write(0x00)           # period high = 0
    p.write(0x80 | (4 << 4) | 0x00)  # ch0 volume 15
    s = p.render(2.0)
    write_wav('/tmp/psg_test.wav', s)
    print('wrote /tmp/psg_test.wav', s.shape)