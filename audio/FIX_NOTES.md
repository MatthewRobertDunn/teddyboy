# Teddy Boy (SMS 1985) — audio fix notes (music & SFX)

Shipped audio: **34 OGG Vorbis files** (44100 Hz stereo, q5) in
`assets/audio/songs` + `assets/audio/sfx`, all rendered from the ROM's own
PSG data.  The engine (`game/audio.py`) is **file playback only** — the old
pure-Python synth path was deleted; there is no fallback.

## 1. Root causes of the wrong-sounding music (the remake's engine)

The old path had **three stacked bugs**, any one of which makes it sound
nothing like the SMS:

1. **The songs were never played at all.**  `audio/player.py:render_song()`
   ignored the ROM data and cycled an 8-note arpeggio built from the note
   table (`order = [1,5,9,13,17,21,25,29]`), and `render_sfx()` played a
   generic 24-frame noise burst for every effect.  `audio/music.json` contains
   only metadata (tables/addresses), no note streams.
2. **The PSG emulator itself was broken.**  `audio/psg.py` latched tone
   periods wrong (`(data & 0x0F) << 4` instead of `data & 0x0F`), and
   `render()` ignored the chip clock entirely — it toggled every N *output
   samples*, so every frequency was `sample_rate/(2N)` (43 Hz for N=512)
   instead of `3579545/(32N)` (218 Hz).
3. **The engine mangled the render.**  `game/audio.py:_make_sound()` fed
   int16 samples into `np.clip(data, -1, 1) * 16000`, i.e. it hard-clipped
   every sample to a full-scale square, and it initialised a **22050 Hz mono**
   mixer for stereo data.

## 2. Where the audio comes from now

* The ROM's sound driver (tick 0x4D3A, SFX dispatch 0x4D7C/0x4DA8, stream
  interpreter 0x500B) is real code, so the sounds were captured by **running
  it**: a /tmp copy of the Gearsystem libretro core was instrumented to log
  every PSG register write `(frame, cycle-in-frame, value)` (env
  `GS_PSG_LOG`), and a small frontend (RAM-poke + WAV recorder) triggers each
  of the 22 codes `0x81`..`0x96` in isolation (all 26 of the game's own
  `ld (0xC080),a` sites are redirected to dead RAM in a /tmp ROM copy, so the
  pokes are the only sound source).
* A controlled experiment (period N=15 through the core) proved the emulator's
  blargg `Sms_Apu` core already produces the correct SN76489 pitch
  (f = clock/(32·N)); `audio.md`'s "16× too high" claim is wrong (the
  reference WAVs in `/workspace/audio/ref` are dominated by ultrasonic
  aliases + frame-synced buzz from that capture path — not usable as pitch
  ground truth).
* The **shipped files are rendered from those register-write logs** with the
  same blargg core the emulator uses (`Sms_Snd_Emu`/`Blip_Buffer`,
  `clock_rate=3579545`, `bass_freq(100)`), 44100 Hz.  Rationale: the
  emulator's own WAV path produced a frame-synced buzz (FFT 30-90 Hz band
  0.02-0.026, a 59.92 Hz line 2-4× stronger than the music, 8-18 kHz band
  0.37-0.44) because of its frontend audio callback; the write-log render has
  no such defect (30-90 Hz 0.001-0.032, no isolated 59.9 Hz line).  The write
  log *is* the emulator's driver timeline, so this is still a render of the
  ROM's data — verified per §4.
* Levels are as captured — no per-file normalisation (song RMS 3091-4584,
  SFX 1273-4584, full-scale ≈ 9280, so music sits ~7 dB below SFX peaks,
  matching the ROM's own mix).

## 3. Scene → code → file table (what the ROM actually does)

Game state RAM 0xC016 low nibble selects the scene handler
(dispatch table 0xC5, `and 0xF`); SFX/music codes are written to RAM 0xC080
(bit 7 set = pending) and dispatched through 0x4D54 → jump table 0x4DA8
(parameter table 0x4D7C).  All observations below are from live RAM dumps of
real play sessions (`/workspace/d_play`, /tmp capture dumps) plus the
disassembly:

| Scene (C016&0xF) | Code | File | Evidence |
|---|---|---|---|
| 1 title | **0x95** | songs/music_title.ogg | `ld a,0x95` @0x0826 in the title handler; C080=0x95 observed at frame 80 with channel streams 0x47FA/0x482D/0x4873/0x48B8 (= 0x95's template) |
| 1→2 attract demo | none (SFX only: 0x85,0x86,0x87,0x88,0x8A,0x8B,0x8E,0x94) | sfx_85/86/87/88/8A/8B/8E/94.ogg | 25 s attract capture fired only those codes |
| 3 round intro card | 0x8B every 40 frames (tick), 0x89 (round jingle), 0x8D (chord), 0x86/0x88/0x8E | sfx_8B/round_start_N/sfx_8D/... | observed: 0x8B at frames 466/506/546/... (Δ40); 0x8D+0x84 at state 5 entry |
| 5 gameplay | **0x81** (in-game music, loops) + SFX 0x84/0x86/0x87/0x88/0x8E | songs/music_game.ogg | fired @0x0E9D in the round-setup routine; live channel streams 0x4A87.. seen through intro+play; stream self-loops (E5 → 0x49FC) |
| 4/6 round clear → bonus tally | **0x92** (loops) | songs/music_bonus.ogg | fired @0x393B in the round-clear/next-round setup; stream self-loops (E5 → 0x46FE) |
| game over / continue | 0x93 (jingle), 0x8E (death, 3× = 3 lives) | sfx_93.ogg, sfx_8E.ogg | 0x8E fired 3× per session (one per life); 0x93 @0x363C |
| per-round variation | 0x89 with C081 = round 1..12 | sfx/round_start_1..12.ogg | `ld a,0x89` @0x1E96 then C081=(round counter); the jingle is a 2-note slide whose bytes come from the song-table pointer itself, so all 12 variants differ (verified: 12 distinct captures) |

Engine name mapping (assets/audio/audio_map.json → `game/audio.py`):
`title`→music_title (loops), `gameplay`→music_game (loops),
`bonus`/`round_clear`→music_bonus, `round_start`→round_start_N (N = round,
wraps 1..12), `jump`→0x85, `land`→0x8A, `pickup1`→0x84, `pickup2`→0x88,
`pickup3`→0x87, `death`→0x8E, `hurt`→0x8B, `extra_life`→0x82.
Every `play_song`/`play_sfx` call site in `scenes/` resolves to an existing
file (checked by tools/verify_audio.py).

Code inventory: **all 22 codes 0x81-0x96 captured, none silent**
(non-mute write spans 3..548 frames each; full table in
assets/audio/audio_map.json `sfx`).

## 4. Verification numbers

* **Pitch spot-check vs the ROM tables** (note table 0x51EB, 48×2-byte
  periods; A2..F#5 chromatic, e.g. NOTE[32]=171 → 654.2 Hz):
  title song ch0 stream byte 0xA0 → index 32 → NOTE[32]=171; the driver's
  envelope adds a pitch offset on top (first written period 160 = 699.1 Hz,
  converging onto the note — the ROM's pitch-scoop, which the old engine
  could never produce).  Song 0x81 ch1: written periods 336/352/448
  (332.9/317.8/249.7 Hz) hugging NOTE[20]=342/NOTE[18]=383 — the driver's
  vibrato around the table values.
* **Loop lengths** (measured from the per-frame period/volume timeline,
  exact integer-frame matches): 0x81 = **1024 frames = 17.09 s** (665/665
  frames identical), 0x92 = **768 frames = 12.82 s** (925/925 identical),
  0x95 = one-shot 488 frames = 8.15 s (the ROM re-triggers it on the title
  screen; the engine loops the file).  music_game.ogg/music_bonus.ogg are cut
  to exactly one loop, frame-aligned, seam states identical → no click.
* **Title song vs the user's reference recording**
  (`/workspace/uploads/01 - Title Screen.flac`, verification only — never
  shipped, nothing derived from it): duration 8.21 s vs our 8.36 s (loop +
  tails); dominant spectral peaks per 1.5 s window — ref {579,729} /
  {487,648,730,815} / {435,546} Hz vs ours {435,546,649} / {577,729} /
  {548,649} — the same pitch clusters (the tune's phase differs by ~0.3 s
  because the ref starts mid-loop).  Band energies (8192-pt Hann, 6 s):
  ref low30-90 0.008 / mid200-4k 0.594 / hi8-18k 0.186 — ours 0.011 / 0.675 /
  0.122.  Our 8-18 kHz band is the PSG's own square-harmonics + noise
  percussion (the real console's recording has *more* of it), not the
  constant buzz the first capture path had (hi 0.44, 59.9 Hz line 2-4× the
  music).
* **All 33 shipped files** pass `tools/verify_audio.py` (headless
  SDL_AUDIODRIVER=dummy): decode, mixer playback, duration and the band test
  (hi ≤ 0.20, lo ≤ 0.035, mid ≥ 0.45).  Per-file numbers are printed by the
  tool; before the fix 0/33 passed (hi 0.37-0.59).

## 5. Music trigger lifecycle (cold-start fix, 2026-11)

Symptom: no music at all when the app was launched, although gameplay and
title-re-entry music played.

Root cause: `App.build_scenes()` only *assigned* the boot scene
(`self.scene = self.scenes['title']`) and never ran its `enter()`; every
other scene entry goes through `set_scene()` -> `enter()`.  The title song is
requested by `TitleScene.enter()` (the ROM's own hook: `ld a,0x95 /
ld (0xC080),a` @0x0826 while the title state C016&F=1 sets up; observed live
at emulator frame 80 of a cold boot), so on a cold boot nothing ever
requested it.  Fix: `build_scenes()` now boots the title scene through
`set_scene('title')`, so the track is loaded and started looping before the
first frame (audio is initialised before `build_scenes()` in `run()`).

Round song placement (ROM-accurate, unchanged files): the round intro card is
the ROM's round setup, where 0x81 (`songs/music_game.ogg`) is requested
(`ld a,0x81 / ld (0xC080),a` @0x0E9D) and streams through the card AND
gameplay (states 3/5), re-fired on every round.  `IntroScene.enter()` now
calls `play_song('gameplay', restart=True)`; `PlayScene.enter()`'s request is
then a no-op, so the music no longer starts late (after the card) and does
not restart at play entry.  The round-start jingle 0x89 (0x1E96, C081=round)
is layered over the still-streaming song in the ROM, so the card's jingle no
longer stops the music (`play_round_start(round, stop=False)`).

Supporting fixes in `game/audio.py`: `play_round_start()` honours the mute
gate (it bypassed it when called directly); `play_song()` remembers the last
requested song and `toggle_mute()` resumes it on unmute (a scene change no
longer has to happen before sound returns); `toggle_mute()` no longer calls
`pygame.mixer.stop()` when the mixer failed to init.  Mapping table for the
hook points: `assets/audio/audio_map.json -> "engine_hooks"`.

Regression test: `tools/test_music.py` (SDL dummy drivers, recorded mixer) -
cold start plays `music_title.ogg` looping at frame 0, the round song starts
at the card and is loaded exactly once through intro -> play, the jingle does
not stop it, muted mode touches nothing, a missing file stays silent, and
title re-entry after game over re-requests the title song.

## 6. Engine wiring (file playback only)

* `game/audio.py`: `pygame.mixer.pre_init(44100, -16, 2, 512)` +
  `pygame.mixer.init(frequency=44100, size=-16, channels=2, buffer=1024)`
  (files are 44100 → no resampling artefacts).  Music:
  `pygame.mixer.music.load(...)` + `play(loops=-1)` for the two looping
  songs; SFX: `pygame.mixer.Sound(...).play()` with a per-file cache.
  No synth, no fallback: a missing file logs one line
  (`audio: skipping <file> (missing file)`) and the game moves on.
* Old synth deleted: `audio/psg.py`, `audio/player.py`, `audio/music.json`
  removed; `game/audio.py` no longer imports them.
* Levels: no per-file gain; the files' own RMS (music 3091-4584 vs SFX
  1273-4584) is the ROM's mix.

## 7. What could not be verified

* The exact moment the ROM stops 0x92 (round-clear) is set by game flow, not
  the driver; the engine plays it as a one-shot in the bonus scene.
* The game-over scene stops the in-game music and plays the 0x93 jingle
  (one-line hook in scenes/gameover.py; the ROM stops the music on the
  state change too).
* Codes 0x8F/0x90/0x91/0x96 fire in states we could not reach by scripting
  (bonus tally/game-over paths need a full cleared round); their captures come
  from direct driver invocation, which is byte-identical input to the driver
  but not observed in a live session.  Their trigger sites are listed in
  audio_map.json.
* The user reference FLAC was used only as a listening/pitch check.
