# Teddy Boy — Modern Edition: final QA & verification report

Everything below was run independently against the emulator oracle
(Gearsystem libretro core via `/workspace/front2`, ROM
`/workspace/uploads/Teddy Boy (USA, Europe).sms`) during final packaging.

## 0. Jump implementation (verified frame-by-frame against the emulator)

The definitive jump spec is `/workspace/jumpdyn/answer.md` (+ the dynamic probe's
per-frame trace `jump_trace.csv`); the input mapping (button 1 = JUMP,
button 2 = SHOOT) is `/workspace/jump2/jump_trigger.md`.  All numbers below are
ROM addresses or measurements from `/workspace/jumpdyn/runs`.

### 0.1 Mechanics as implemented (`game/player.py`, `game/constants.py`)

* **State machine on the ROM's player record (RAM 0xC200):** 0 = standing,
  8 = grounded/walking, 9 = jump, 10 = falling (walked off a ledge / fell
  through a hole).  Death reuses the separate 0xC026 machine.
* **Trigger:** rising edge of pad button 1 (input name `a` = Z/Space/gamepad
  B/cross) only, only while `state < 9` (ROM 0x1834 `cp 9 / ret nc`) and only
  at the anchored screen Y `0x56` = 86 (ROM 0x1787-0x178C).  Airborne presses
  are dropped (no buffering); holding through landing is not a new edge
  (measured c2_double / e7_uphold_b).  The held L/R is latched at the press
  frame (ROM 0x1842-0x1850).
* **The sprite never moves during a jump** — screen Y stays 86, X stays 120.
  The jump moves the WORLD: the vertical camera byte (RAM 0xC023 / VDP reg 9)
  is advanced every frame by the integer part (floor) of the signed 8.8
  velocity accumulator, wrapping **mod 224** (28 name-table rows; the level
  surface this engine renders is 256×224 = the 24 map rows + the ROM's 4
  pre-wrapped rows, verified against the emulator nametable).
* **Constants:** initial velocity 0xFD20 = −2.875 px/f (ROM 0x1A05/0x1A01),
  gravity +0x20 = +0.125 px/f² (ROM 0x1A32-0x1A3E), descent clamp 4/5/6 px/f
  for Up/none/Down held (ROM 0x1A20-0x1A2B — only engages on long falls; the
  normal jump peaks at 3.5 px/f), landing selects state 8 (ROM 0x1AA2),
  head-hit zeroes the accumulator and flips the phase (ROM 0x1AFD-0x1B0E).
* **Frame pipeline (exactly as measured):** trigger frame = accumulator set,
  NO scroll advance (vscroll stays 16 on the press frame); every later frame =
  `acc += 0x20` → on the negative→positive wrap the phase flips and the low
  byte zeroes (this single rule produces the measured 8-frame apex hang with
  no special-case timer) → descent clamp → `vscroll += floor(acc) mod 224` →
  ascent: ceiling cell solid ⇒ `acc = 0`, phase = descent; descent: feet cell
  solid ⇒ land (state 8) and snap vscroll to the solid row boundary.
* **Collision cells (ROM sub_0630 + the DE offsets at 0x1874/0x1A60/0x1ADC):**
  row = `((vscroll + D) mod 224) >> 3` with D = 0x5E (94, head+8) for the
  ceiling test and 0x70 (112 = feet = 86 + 26) for landing/support; columns =
  `((124 + cam) mod 256) >> 3` and `((131 + cam) mod 256) >> 3` (the 12 px
  collision box edges).  Solidity = map byte & 0x80 — including the entity-
  block bytes (the dice cube writes bytes like 0x90/0x92 into the ROM's map
  array; the walk_b bump hit dice byte 0x92), reproduced via
  `Level.block_bytes`.
* **State 10 (falling):** entered by the grounded support check (ROM
  sub_186Dh, the same feet cells) when no solid tile is under the feet;
  the accumulator is re-initialised to +2.875 px/f on the frame after the
  transition (measured 0x02E0 at c5_walkL f534); the same
  gravity/advance/landing pipeline; falls wrap on the 224 px torus and land
  on the first solid row (measured: two 32 px falls, landings at vscroll 48
  and 80).  There is no pit death in this path.
* **Horizontal during a jump:** paused while rising AND at the apex
  (`floor(vel) < 1`), resumed with the fall at the walk speed in the LATCHED
  direction (measured walk_b: the camera freezes at the press value until the
  fall's first ±1 px step; measured c5_walkL: horizontal motion resumes only
  during the fall).
* **Death float unchanged** (and still the only sprite-Y mover): 5 px per
  8 frames = 0.625 px/f upward after enemy contact.

### 0.2 Verification numbers (engine vs emulator, frame-by-frame)

`tools/test_jump.py` replays the engine's state machine against
`jump_trace.csv` and checks the derived behaviours headlessly:

| check | result |
|---|---|
| clean arc f500-f548: state, vscroll AND velocity per frame vs `jump_trace.csv` | **49/49 frames match byte-for-byte (0 mismatches)** |
| fresh emulator run (`front2`, script `300 306 a` + `500 506 b`, trigger f500) vs the engine, 53 frames | **0 mismatches; max vscroll deviation 0 px; max velocity deviation 0.000 px/f** |
| apex height | **39 px** (vscroll 16 → 201 mod 224; ≈ 4.9 tiles) |
| airtime | **48 frames** (trigger f500 → landing f548; state 9 for f500-f547) |
| apex hold | **8 frames** (f520-f527, vscroll frozen at 201, vel 0.0→0.875) |
| vscroll deltas | rise −3×6, −2×8, −1×5 (−39 px); fall +1×8, +2×8, +3×4, landing +3 (+39 px) — identical to the ROM |
| sprite position during the 48 airborne frames | Y ∈ {86}, X ∈ {120} — never moves (ROM identical) |
| landing | state 9→8, vscroll restored to 16 (the exact row base) |
| ceiling bump (walk_b) | rise cut at **9 px** (vscroll 16→7), velocity zeroed, falls back to 16 — **exact** |
| fall clamps (Up/none/Down) | integer fall speed ≤ 4 / 5 / 6 px/f |
| no double jump | button 1 ignored on all 46 airborne frames; holding through landing does not re-jump |
| in-game jump (full `tools/replay.py` run, script `a` in play) | 49-frame arc identical to the ROM's canonical arc |

```bash
cd /workspace/teddyboy
printf '30 34 start\n200 204 start\n500 504 a\n' > /tmp/jump_script.txt
SDL_VIDEODRIVER=dummy python3 tools/replay.py 640 /tmp/jumpout /tmp/jump_script.txt --shot 0 --trace
python3 tools/test_jump.py          # all checks, uses /workspace/jumpdyn/jump_trace.csv
# fresh emulator oracle:
cd /workspace && mkdir -p /tmp/emu_jump && printf '300 306 a\n500 506 b\n' > /tmp/emu_jump_script.txt
./front2 "/workspace/uploads/Teddy Boy (USA, Europe).sms" 620 /tmp/emu_jump /tmp/emu_jump_script.txt 1 100
```

### 0.3 Input mapping as shipped

| ROM pad | engine name | keyboard | gamepad | action |
|---|---|---|---|---|
| Button 1 | `a` | Z / Space | B / cross | **JUMP** |
| Button 2 | `b` | X | A / circle | **SHOOT** |
| Up | `up` | ↑ | d-pad up | slow fall (clamp 4 px/f) |
| Down | `down` | ↓ | d-pad down | fast fall (clamp 6 px/f) |
| Left/Right | `left`/`right` | ←→ / A D | d-pad / stick | walk |
| Start | `start` | Enter | Start | start / pause |

The script format used by `tools/replay.py` (and the emulator harness) is
unchanged: `a` = button 1 = jump, `b` = button 2 = shoot.

### 0.4 Additional fixes landed with the jump rework

* **C1 (critical):** `Input.update` rebuilt the key set from the event queue
  only — pygame does not repeat KEYDOWN, so a real held keyboard key
  registered for exactly one frame (keyboard players could not walk).
  Fixed with a KEYDOWN/KEYUP hold latch plus a `pygame.key.get_pressed()`
  merge.  Regression test: `tools/test_input_hold.py` (1 KEYDOWN ⇒
  `down('right')` True for 10+ frames, edge fires once, KEYUP clears).
* **C3 (critical):** the pause scene was never registered (Esc/P silently
  did nothing).  Registered in `main.build_scenes`; `set_scene` stores
  `pause.under`.  Verified headlessly: play → pause → play.
* **M6/m6:** bonus/game-over/title now reset their wait/shown/counters in
  `enter()`, and `set_scene` calls `enter()` on every scene (previously the
  2nd+ bonus tally lasted 1 frame).  Verified: bonus re-entry wait = 180.
* **M2:** death float corrected to the measured 5 px / 8 frames = 0.625 px/f
  (was 4/3 px/f), using the previously-unused `DEATH_FLOAT_NUM/DEN`.
* **m1:** walk collision rows now sample the live vscroll
  (`rows(vscroll)`; rows 12-14 at rest as verified against d_scroll).
* **m2:** the +2,+1,+1,+1 walk cadence now advances only when a step is
  actually applied (no phase drift after wall contact).
* **m3:** bullet spawn corrected to the measured SAT values: Y = sprite top
  +12 (= 98) and the left-facing first bullet at x = sprite left + 4
  (= 124).
* **M8:** all vertical camera/vscroll wrap math uses 224 px (28 rows); the
  level surface is 256×224 with the ROM's pre-wrapped rows 24-27; the enemy
  world-Y lives in the same 224 px space; the 24-row collision projection is
  documented in DESIGN.md.
* **m4:** palette levels are now the exact SMS DAC steps `(v&3)*85`
  (0/85/170/255); previously the R/B maxima were 248 and G 252 (~3 % dark).


## 1. Headless smoke test

Script buttons use the **current** mapping: `a` = SMS button 1 = JUMP,
`b` = button 2 = SHOOT (in `front2`/emulator scripts the names are swapped:
front2 `b` = button 1 = jump, front2 `a` = button 2 = shoot — §0.3).

```bash
cd /workspace/teddyboy
printf '120 126 a\n200 206 a\n300 500 right\n520 526 a\n' > /tmp/qa_script.txt
SDL_VIDEODRIVER=dummy python3 tools/replay.py 2000 /tmp/qa /tmp/qa_script.txt --shot 25 --trace
```

Result (re-run after the input remap): **no exceptions**, 2000 frames, scene
histogram `{'title': 324, 'intro': 242, 'play': 1134, 'gameover': 300}`
(title → round card → play → … → game over → title), 80 PNGs + `trace.json`
written. Trace: player screen X is always **120**, resting Y is **86**
(597/1134 play frames), the scripted `a` press produces exactly **48**
airborne frames (state 9) = the ROM's 48-frame airtime (§0), vscroll stays
16 while grounded, and the run now shows **three natural enemy-contact
deaths** (lives 3→2→1→0, states 0/1 = hidden/float) — the enemies patrol and
kill the idle player, which is the M1 acceptance behaviour (see §8).
`tools/replay.py --help` prints usage (argparse) and malformed script lines
are a hard error, not silently skipped.

## 2. Comparison against the emulator oracle

Reference capture with the same input script, aligned on gameplay start.
NOTE the button-name swap between the two harnesses: in `front2` scripts
`a` = SMS button 2 (SHOOT) and `b` = button 1 (JUMP), while in
`tools/replay.py` scripts `a` = button 1 (JUMP) and `b` = button 2 (SHOOT)
(§0.3) — a front2 `b` press is a replay `a` press and vice versa:

```bash
cd /workspace
printf '200 206 b\n336 342 b\n416 422 b\n516 716 right\n736 742 b\n' > /tmp/qa_emu_script.txt
./front2 "/workspace/uploads/Teddy Boy (USA, Europe).sms" 800 /tmp/qa_ref /tmp/qa_emu_script.txt 1 25
# game: same actions relative to its play start (loop frame 119)
cd /workspace/teddyboy && SDL_VIDEODRIVER=dummy python3 tools/replay.py 660 /tmp/qa_s /tmp/qa_script.txt --shot 1 --trace
```

Numbers (239 shared play-relative frames):

| metric | game | emulator | diff |
|---|---|---|---|
| player screen X | 120 (always) | 120 (SAT 0xC684) | **0 px** |
| resting player Y (RAM 0xC607) | 86 (most common) | 86 (most common) | **0 px** |
| camera during right-hold, play-rel 180–192 | 2,3,4,5,7,…,17 | 2,3,4,5,7,…,17 | **0 px** (identical `+2,+1,+1,+1` deltas) |
| right-walk wall block | cam **108** | cam **109** | 1 px (ROM's 4.4 fixed-point accumulator, documented) |
| mean camera diff over all 239 shared frames | — | — | 5.6 px (diverges only after the game's player dies at cam 17 — placeholder enemy AI, see TODOs) |

* The camera scroll now matches the emulator **pixel-exactly** while both runs
  share the same world state; the earlier brick-chewing stall at cam 13–16 is
  gone (the ROM does not block on 0x83 bricks — verified in `d_scroll`: cam
  0→109 uninterrupted and the row-12 bricks are still intact in the nametable
  at cam 100).
* `python3 tools/compare_emu.py <trace.json> /tmp/qa_ref 1` (and against
  `/workspace/d_play`) runs clean and reports emulator Y=86 / game Y=86.
* Rendered frames, same play-relative frame, diff excluding the modern
  top HUD strip: **12.3 % of pixels** (was 16.8 % before the fixes below).
  Remaining diff = wall-cap decoration tiles the ROM draws around walls (TODO),
  enemy positions (placeholder AI), and an 8-frame timer offset between the
  two captures. The player sprite art itself is **pixel-perfect**: 0 of 161
  opaque pixels differ from the emulator frame showing the same pose (the SMS
  VDP draws sprites one line below the SAT Y — now reproduced).
* Level tiles: the base map matches the emulator nametable on **all solid
  cells**; the 3×3 entity blocks (dice/"333", ROM 0x529D) are now drawn at
  round load and cleared when their enemy hatches; platform top-edge tiles
  (0x03, or 0x01 at a run's right end, in blank cells above solid cells) are
  now drawn, matching the round-1 nametable.
* Title and round-card text now match the ROM nametable cell-for-cell
  (positions measured from the dumps: labels row 0 / values row 1 on the
  title; TOP@16 ROUND@104 REMAIN@176, values @72/@136, icons @176+, PLAYER 1
  GAME START@56,136 on the card).

## 3. `main.py` headless start/stop and audio

```bash
SDL_VIDEODRIVER=dummy python3 -c '…post pygame.QUIT after N seconds; main.run()…'
```
→ starts, runs, saves options/high score, `pygame.quit()`, **exit code 0**
(95–192 frames depending on run length). One benign SDL warning under the
dummy driver ("no fast renderer available") — does not affect anything.

Audio degradation, all verified:
* dummy audio driver: mixer starts, songs render (background thread) and play,
  SFX play, mute (M) works;
* bogus audio driver: `pygame.mixer.init` fails → silent no-op, game runs and
  exits cleanly;
* numpy hidden: (obsolete) the audio stack no longer needs numpy.
* Files missing: `audio: skipping <file> (missing file)` → silent no-op.

## 3b. Audio rework (rendered ROM sound set)

The original engine's audio was wrong for three stacked reasons (see
`audio/FIX_NOTES.md` §1): the song renderer never played the ROM's streams
(an 8-note arpeggio from the note table), the PSG model decoded periods wrong
and ignored the chip clock (43 Hz instead of 218 Hz for N=512), and the mixer
conversion hard-clipped every sample to full scale on a 22050 Hz mono mixer.

The shipped audio now comes from the ROM's own sound driver, captured as a
PSG register-write log while the real driver code runs in an instrumented
Gearsystem core, and rendered with that same core (blargg `Sms_Snd_Emu`,
clock 3579545, bass_freq 100).  Everything is played back as OGG files
(`assets/audio/`, 34 files, 1.16 MB) — **no synthesiser/fallback path**.

Verification numbers (full detail in `audio/FIX_NOTES.md`):

* Pitch spot-check against the ROM note table 0x51EB: title ch0 stream byte
  0xA0 → NOTE[32]=171 (654.2 Hz); the driver's envelope writes 160 (699.1 Hz)
  at note onset and converges onto the note (the ROM's pitch scoop — the old
  engine could not produce any of this).
* Loop points measured from the driver's own timeline: in-game music 0x81 =
  1024 frames = 17.09 s (665/665 frames identical), round-clear 0x92 = 768
  frames = 12.82 s (925/925 identical); title 0x95 = 488-frame one-shot that
  the game re-triggers.  Files are cut exactly to one loop (no seam click).
* Per-round round-start jingles: 12 distinct captures (0x89 + C081 = round).
* Title theme vs the user's reference recording (verification only): ref
  peaks {579,729}/{487,648,730,815}/{435,546} Hz vs ours
  {435,546,649}/{577,729}/{548,649} — same pitch clusters; band energies
  (30-90 Hz / 200-4 kHz / 8-18 kHz): ref 0.008/0.594/0.186, ours
  0.011/0.675/0.122.
* `tools/verify_audio.py` (SDL_AUDIODRIVER=dummy): **33/33 shipped files
  pass** decode + playback + band test; the first capture path (emulator WAV
  callback) failed 33/33 with a frame-synced buzz (30-90 Hz band 0.02-0.026,
  59.9 Hz line 2-4× the music, 8-18 kHz 0.37-0.44) and was replaced by the
  write-log render.
* Scene walk smoke test with audio live (SDL dummy driver, 1100 frames,
  title → intro → play): no exceptions; every `play_song`/`play_sfx` call
  site resolves to an existing file.

## 4. Bugs found and fixed during QA

1. `Player.walk()` blocked on 0x83 bricks (3-hit chew at cam 13–16). ROM
   sails past them — now only 0x80–0x82 block horizontal movement.
2. All sprites were drawn 1 px too high (SMS VDP renders a sprite at SAT Y+1).
   Fixed for player, enemies, bullet and the TIME bar → player sprite now
   pixel-perfect vs the emulator.
3. `enemy_a/b.png` were mis-extracted (solid opaque lower half / head-only).
   Enemies are now composed at runtime from the ROM sprite patterns 68–79
   (`atlas.sprite_block`); the broken PNGs were deleted.
4. `Enemy.hatch_timer` was initialised to 0 (hatch_delay never used) → enemies
   hatched on frame 1. Fixed; hatch delay seeded to the measured 16–32 f.
5. Entity 3×3 BG blocks were never drawn; now drawn at round load and cleared
   on hatch (ROM behaviour).
6. Title screen: logo was 29 tiles in a single 8 px row → now the ROM's 17×4
   tile block at (56,32); HUD was one row → now the ROM's two rows; menu text
   x 24→32; copyright rendered the wrong glyph (`chr(0x5C)`) → proper `©` at
   x=80; removed the non-ROM "PRESS START"/"DEMO" hint at y=182.
7. Round card: 8 px x-offsets and icon positions fixed to the ROM nametable.
8. HUD TIME bar: removed the extra "TIME" text label (ROM draws only the 7
   cells at X=104..152, Y=176).
9. `play.py` compared `self.state != 'dying'` (a GameState object to a string —
   always true) → `self.mode != 'dying'`; the player was drawn during the
   hidden death frames.
10. `tools/replay.py` trace dumped the GameState object as `player_state` →
    now `ps.player.state` (int, mirrors RAM 0xC026).
11. `game/audio.py` referenced `self._player.SONG_NAMES` (module-level
    constant) → every song render failed; fixed, and song rendering now runs
    in a background thread (the pure-Python PSG needs ~1 s per second of
    audio; synchronous rendering froze the title for ~12 s). `play_song` is
    now wired to the title/gameplay scenes (it was dead code).
12. `requirements.txt`: added `numpy` (required by `audio/psg.py`).

## 5. Remaining TODOs (deliberately not fixed)

* **Placeholder enemy behaviour table** (seeded speeds/hatch/patrol) — the
  main remaining gameplay divergence: enemy positions differ, so the player's
  first enemy contact happens at a different camera position than the ROM.
* **Seeded score values** (ROM point table 0x355C not yet attributed).
* **Wall-cap decoration grid**: the ROM also draws cap tiles (0x102/0x104/0x106…)
  around wall cells; only the above-solid platform edges are reproduced.
* **Title colour cycling** approximates the ROM's CRAM flash with three
  extracted palette states.
* **2P mode** accepted on the title but not implemented.
* **Shrink/collect art** is the ROM's own per-species 8x8 mini (descriptor
  `0x2016`, pose = species-1 → patterns `11 0F 10 12 14 0E 13`), shared with
  the 16-frame hatch tile.  Native per-species SAT + framebuffer evidence:
  `evidence/enemy_mini_sprites.json` (see `tools/test_enemy_mini_sprites.py`).
* **Sprite flicker** (ROM round-robins the SAT over 4 VRAM buffers) is not
  emulated — all entities draw every frame.
* **Attract demo**: the ROM demo-input replay (`game/attract_demo.py`) exists
  but is not wired to drive gameplay from the title screen.
* **Level data** uses the extracted 24-row map; the ROM nametable is 32×28
  (rows 24–27 are not in `assets/levels.json`).
* The semi-transparent **HUD strip on top during play** is an intentional
  modern addition — the ROM scrolls its HUD rows off-screen (vscroll=16) and
  shows no text HUD while playing.
* Enemy patrol freeze (M1), bonus cadence/scoring (M4/M5) and brick-break
  wiring (M7) were fixed by the follow-up agent (see §8); the TIME bar rate
  (M3) is owned by the dice agent (128 f/px, ROM divider 0xC037).

## 6. Bug fixes (round-1 report)

All four round-1 bugs were reproduced headlessly, fixed and re-verified
against the emulator oracle (`/workspace/front2` + `tools/sms_dump.py`).

### 6.1 Bug 1 — corrupt enemy sprites
**Root cause:** `game/atlas.py:sprite_pattern()` looked up the sprite atlas by
*atlas index* (`tiles[str(pattern)]`), but `sprite_patterns.json` is not indexed
by `vram_tile_number` — atlas index 68 holds VRAM pattern 75, index 3 holds
pattern 2, etc.  Every enemy/bullet/timer tile was therefore the wrong graphic.
**Fix:** added `_build_spr_index()` (mirrors the already-correct `_build_bg_index`
for the BG atlas): maps VRAM pattern number → atlas index from each entry's
`vram_tile_number`, first-copy-wins (the 24 junk re-extractions at indices 74-97
duplicate earlier patterns and are skipped), plus a 5-entry override for the
duplicated in-range patterns where the *second* copy is the real art
(`{24:26, 36:39, 61:54, 75:69, 76:70}`).  After the fix **all 70 used patterns
(0-45, 56-79) render pixel-identical to the emulator VRAM** (verified against
`d_play/f00618`).

Bug 1 also had a second half in `game/constants.py`: `ENEMY_WALK_A` was the
ascending sequence `(68,70,72,74,76,78)` instead of the measured 2×3 block
`(59,57,63,61,67,65)`.  Both enemy walk frames were read straight off the
emulator sprite attribute table (f00618 = frame A, f00628 = frame B); frame B
`(71,69,75,73,79,77)` was already correct.

### 6.2 Bug 2 — left and right both move right
**Root cause:** `scenes/play.py:_update_play()` left branch computed
`self.cam = (self.cam - d) % C.MAP_W_PX`, but `Player.walk()` already returns a
*SIGNED* delta (`-step` when walking left), so subtracting it added it and the
world scrolled right for both inputs.  **Fix:** `self.cam = (self.cam + d) % C.MAP_W_PX`
(same as the right branch).

### 6.3 Bug 3 — wrong bullet sprite
**Root cause:** same atlas-index bug as 6.1 — the bullet fired pattern 2
(VRAM) but drew atlas index 2 (VRAM 1, a white "+"-shaped cross).  **Fix:** the
vram→atlas index map makes the bullet render the real 4×1 black dash (VRAM
pattern 2), pixel-identical to the emulator's bullet in `d_play/f00580`.

### 6.4 Bug 4 — dice disappear when the player moves and never come back
**Root cause:** `Enemy.update()` called `level.redraw_rect(col,row,3,3)` when
an enemy hatched, repainting the nine cells of the 3×3 block from the bare map
byte.  That erased the dice faces *and* the platform edge tiles around them,
and because `level.surface` is only rebuilt on a round reload they never came
back (all four round-1 dice were gone ~16 frames into play).  **Fix:** the
block is no longer cleared on hatch — the dice are drawn once at round load by
`level.draw_block()` and stay.  Two related renderer hardenings:
* `Level.cell_tile()` factors out the base-tile + platform-edge-decoration
  logic and is now used by both `build_surface()` and `repaint_tile()`, so any
  future tile repaint is faithful (no more edge-tile notches).
* `Level.draw_block()` wraps each of the nine cells individually on the
  32×24 torus (`(col+i%3)%32`, `(row+i//3)%24`) instead of clipping a block
  placed against the right/bottom edge.

### 6.5 Verification
```bash
cd /workspace/teddyboy
# left/right now go the right way
SDL_VIDEODRIVER=dummy python3 tools/replay.py 340 /tmp/out_left /tmp/s_left.txt --shot 1 --trace
# enemies + dice + bullet at frame 180
SDL_VIDEODRIVER=dummy python3 tools/replay.py 260 /tmp/out_fire /tmp/s_fire.txt --shot 1 --trace
# full smoke test (unchanged verified behaviour)
SDL_VIDEODRIVER=dummy python3 tools/replay.py 2000 /tmp/qa /tmp/qa_script.txt --shot 25 --trace
```
* **Before/after comparison sheet** (same script, frame 180, 3× zoom):
  * full frame — `cmp_full.png` (before: brown/cyan blob enemies, no dice,
    notched platforms; after: blue/orange teddy enemies, four dice cubes,
    intact platforms);
  * enemy crop — `cmp_enemy.png` (before: scattered orange fragments; after:
    blue body, orange face, red bits, matching the reference photo);
  * bullet crop — `cmp_bullet.png` (before: white "+" cross; after: black 4×1
    dash, matching the emulator's bullet).
* Previously-verified behaviour still holds after the fixes: scene histogram
  `{'title': 29, 'intro': 220, 'play': 1751}`, player screen X always **120**,
  resting Y **86** (1572/1751 play frames), camera deltas `{0: 1736, 1: 9, 2: 4}`
  (the `+2,+1,+1,+1` walk pattern; the cadence now advances only on applied
  steps, m2), player state `{8/9/10}` (grounded/jump/fall on the ROM's 0xC200
  record) + `{0: 30, 1: 180}` for the one enemy-contact death → float →
  respawn, lives 3→2, and **all four enemies are still present in every play
  frame** (dice persist).
* `python3 tools/compare_emu.py /tmp/qa/trace.json /tmp/qa_ref 1` runs clean.

## 7. Zip acceptance test

```bash
cd /workspace && python3 -c "import zipfile,os; z=zipfile.ZipFile('teddyboy_final.zip','w',zipfile.ZIP_DEFLATED)
for r,d,f in os.walk('teddyboy'):
    d[:]=[x for x in d if x!='__pycache__']
    for fn in f: z.write(os.path.join(r,fn), os.path.join(r,fn))
z.close()"
rm -rf /tmp/zt && unzip -q /workspace/teddyboy_final.zip -d /tmp/zt
printf '175 181 a\n30 34 start\n200 204 start\n' > /tmp/zt_script.txt
cd /tmp/zt/teddyboy && SDL_VIDEODRIVER=dummy python3 tools/replay.py 600 /tmp/zt_out /tmp/zt_script.txt --shot 30
```
→ runs from inside the unzipped copy with no files outside the zip (47 files,
`teddyboy/` at top level, no `__pycache__`): frames + scene histogram printed,
PNGs written.  The zip was rebuilt after the bug fixes and the acceptance test
passes on the new zip.

## 8. Review-fix verification (M1, M4, M5, M7, m5/m6/m9/m10/m12/m13/m14, nits)

All runs headless (`SDL_VIDEODRIVER=dummy`, pygame-ce 2.5.8 / SDL 2.32.10 /
Python 3.13.18), round 1, from a fresh boot with the auto-start script
(`30 34 start`, `200 204 start` → play from loop frame 159).

### 8.1 M1 — enemies patrol and kill the idle player (acceptance)

```bash
SDL_VIDEODRIVER=dummy python3 tools/replay.py 3400 /tmp/noinput /tmp/s_none.txt --shot 0 --trace
```

* 3400 frames, no input, **no exceptions**; scene histogram
  `{'title': 1576, 'intro': 390, 'play': 1134, 'gameover': 300}`.
* Enemy screen positions are no longer frozen: 127 / 87 / 47 / 7 distinct
  positions per hatched monster over the run (x ranges e.g. 31–143).
* **3 natural deaths** without any scripted input: lives 3 → 2 (frame 667)
  → 1 (frame 1175) → 0 → game over. Player state machine shows the ROM's
  0xC026 sequence 8 → 0 (hidden ~30 f) → 1 (float) per death.
* Fix: `game/enemy.py` — on a wall hit the enemy now flips direction AND
  re-tests the other side before moving (previously it flipped every frame
  and never moved when walled on both sides); the foot/support row is
  computed in world space without the double `+VSCROLL_Y`; the support range
  is `sorted((c0, col))` so it is never empty when walking left.

### 8.2 M7 — brick breaking, engine vs a fresh emulator capture

Engine (`/tmp/brick_engine.py` equivalent, script: walk right to cam 12,
jump, fire while vscroll ∈ {1, 222} so the bullet flies along map row 12):
shots at loop frames 244 / 285 / 298 → `Level.hits[12][19]` 1 → 2 → reset 0,
`map[12][19]` 0x83 → **0x06**, `solid(19,12)` False, `cell_tile` = **0x106**,
`particles.brick()` + SFX 0x87/0x88/0x8E fired.

Emulator (fresh capture `/tmp/emu_brick2`,
`./front2 "…sms" 800 out script 1 0`, script `300 306 a`, `440 520 right`,
jump `560 562 b`, shots `565 566 a`, `603 604 a`, `620 622 b`, `625 626 a`):
bullet (entity type 0x0C) at world (224, 99) → hits the 0x80 wall at (30,12)
at f00569/f00607/f00629; counter at **map_ptr+0x400 = RAM 0xCC00+12*32+30**
goes 1 → 2 → (3 → reset 0), map byte (30,12) 0x80 → **0x06**, nametable
(30,12) 0x180 → **0x106**, bullet entity → type 0x0E.

**Diff:** none in behaviour — both engines count 3 hits per tile in a
map+0x400-style counter, reset it on break, write map byte 0x06 (nametable
0x106) and clear solidity. The only intentional divergence: the ROM damages
only 0x80–0x82 (ROM 0x1C1E `cp 0x83; ret nc` excludes 0x83), while this engine
also lets the 0x83 platform bricks break (the advertised "bricks break after
3 hits"); hits on the 0x81/0x82 tiles below a wall are attributed to the wall
top in the ROM (column walk) — our extracted map has single-tile walls, so
the hit lands on the wall tile directly. Dice/entity-block bytes
(`Level.block_bytes`, 0x9x) stay solid and unbreakable in both.

### 8.3 M4/M5/m9 — bonus cadence, scoring, clearing length

`SDL_VIDEODRIVER=dummy python3 tools/test_bonus.py` (new):
* round 3 clear → **no** bonus screen, clearing pause 90 f, round 3 → 4,
  straight to `intro`, score unchanged;
* round 4 clear → bonus screen **181 f** (full 180 f wait), score 0 → **1300**
  = `BonusTally.points()` added **once**, round 4 → 5;
* round 8 clear → 2nd bonus screen also **181 f** (not 1 f), round 8 → 9;
* round advances exactly once per clear on both paths.
* `ALL BONUS CADENCE/SCORING CHECKS PASSED`.

### 8.4 Regression gates

* `tools/test_jump.py` — ALL JUMP VERIFICATION CHECKS PASSED (49/49 frames
  byte-identical to `jump_trace.csv`, apex 39 px, airtime 48 f, clamps 4/5/6,
  no double jump).
* `tools/test_input_hold.py` — OK (1 KEYDOWN holds 11+ frames, edge once).
* `tools/replay.py 2000 … --trace` — no exceptions, 2000+ frames, X always
  120, resting Y 86 (597/1134), scenes title → intro → play.
* Timer bar (M3) is owned by the dice agent (128 f/px); `game/hud.py` was not
  touched by this pass and the HUD still renders/ticks in every run above.

### 8.5 Minors / nits landed with these fixes

* m5: `game/attract_demo.py` masks renamed `BTN_JUMP=16`/`BTN_SHOOT=32`
  (`'a'`→BTN_JUMP, `'b'`→BTN_SHOOT; the ROM demo script's 0x14 = left+jump)
  and `scenes/title.py` now **renders** the demo player it drives (verified:
  demo strip pixels change and demo_x moves 40 → 198 over frames 600–760).
* m6: `TitleScene.enter()` now resets the scene frame counter as well (the
  attract delay is measured from it, so without the reset the demo
  re-triggered instantly on every game-over → title revisit; verified:
  `title.frame` = 0 after `set_scene('title')`); m9: the `clearing` double
  timer increment removed — pause is 90 f.
* m10: fresh-boot `front2` dump (card at f00310, lives byte 0xC01B = 3, icon
  row = 3 teddies) shows REMAIN digit **1**; the digit never tracks lives in
  any captured card (stays 1 as 0xC01B goes 3→2→1→0) while the icons do —
  `scenes/intro.py` now prints the reserve `lives-1` in the digit cell and
  keeps the icon row on the total.
* m12: `tools/replay.py` uses argparse (`--help` prints usage), malformed
  script lines raise instead of being skipped, dead `save_options`
  monkeypatch removed; `tools/compare_emu.py` parses frame names of any
  length (`f100000.bin`).
* m13: `requirements.txt` pins `pygame-ce==2.5.8`; numpy commented out as
  optional (audio/psg.py only; without it audio silently no-ops).
* m14: `game/atlas.py` logs once per key (warnings module) whenever a
  file/pattern/glyph lookup falls back to a blank surface.
* nits: byte-identical `EnemyManager.__init__` branches collapsed,
  dead `EnemyManager.hit_test` and `Player.cols` deleted (no callers),
  `game/scoring.py` `_bcd_add` replaced by a correct ROM 0x34CF `bcd_add`,
  the `Score` class is now the live scoring path (extra life when the BCD
  result's top byte ≥ 4, one-shot per round, ROM 0x351C) wired through
  `GameState.add_score()` + `rom_data['score_table']` (`table_points`),
  `Player.sprite_name()` no longer mutates timers during draw (new
  `update_anim()` called from `PlayScene.update`), `particles.py` dead
  `_spawn` removed and the magic RGB literals replaced by named SMS-DAC
  constants, `input.py` hat loop rewritten as a plain `if` and joysticks
  are re-scanned on JOYDEVICEADDED/REMOVED, `config.py` `AUDIO_DIR` (outside
  the repo, unused) deleted, and `NATIVE_W/H` + `DEFAULT_SCALE`/`FPS` now
  have one source of truth (`game/constants.py`, re-exported by `config.py`).
* docs: README's `verification/play_vs_emulator.png` is now committed
  (.gitignore keeps generated verification output out but un-ignores the
  screenshot); `game/atlas.py`'s docstring now explains the real VRAM-base
  swap (R4=0xFF → BG at 0x2000, sprites at 0x0000) and that the atlas FILES
  are named correctly — do not "fix" them; DESIGN.md no longer references
  the non-existent `assets/level_data.json`, `assets/animations.json`,
  `assets/assets.py` or `tools/build_assets.py`.
* assets: the obsolete pre-rendered `assets/sprites/player_*.png` crops (two
  of them visibly corrupt: `player_27_28_29_30_31_32.png`,
  `player_33_34_35_36_37_38.png`) and the dead `atlas.extracted()` loader
  (`_png_cache`, `SPRITES_DIR`) are gone.  Nothing has called `extracted()`
  since 16d9380 (death/walk art moved to `atlas.sprite_pattern()` /
  `atlas.death_pattern()`); `tools/package.py` no longer requires or ships
  `assets/sprites/` (now a `DEAD_PREFIXES` exclusion), README/DESIGN no longer
  list the folder, and `tools/test_assets.py` guards that every runtime-loaded
  atlas file exists, no code references the removed directory/loader and the
  packaged manifest stays free of it.

### 9. Per-screen background pattern banks (title logo vs bonus item icons)

The bonus-rendering merge exposed a real ROM behaviour the asset pack had
collapsed: the emulator reloads part of the background pattern table per
screen.  VRAM `0x2000+352*8` — nametable tiles **352-375** — holds the right
part of the TEDDY BOY title logo on the title screen and the six 2x2 item
icons on the bonus round (`assets/bg_patterns.json` had been overwritten with
the bonus art, so the merged title rendered the icons for a 2685 px logo
diff; master's file had the logo, which broke the bonus icons for the same
tile numbers).

`assets/bg_patterns.json` (boot set, logo 352-380) and
`assets/bg_patterns_bonus.json` (bonus reload of 352-375) are now two
`atlas` **banks** (`BG_BANK_DEFAULT` / `BG_BANK_BONUS`); every drawing caller
names the bank of its screen — title logo / gameplay playfield + HUD / dice
blocks / floor fire = default, bonus-round playfield + item icons / tally /
SPECIAL / PERFECT = bonus — and surfaces are cached per
`(bank, tile, palette)`.  Tiles the bonus bank does not override fall back to
the default bank (the ROM only rewrites that block).  Audited
`atlas.bg_tile` callers: `scenes/title.py` (logo), `scenes/play.py`
(floor-fire tiles), `scenes/bonusround.py` (`_blit` + tally icons),
`game/level.py` (`build_surface`/`paint_cell`/`draw_block` via
`Level(index, bg_bank=…)`) and `game/dice.py` (die blocks via
`DiceManager(…, bg_bank=…)`); `scenes/intro.py`, `gameover.py`, `pause.py`
and `bonus.py` draw only font glyphs/sprites, which are bank-independent.

Verification (`tools/test_bg_banks.py`, 31 checks, all passing):

* title logo (17x4 tiles at 56,32) vs the ROM frame — **0 px differ**
  (`tools/reference/title_rom.png`, from `d_title/f00100.ppm`; the earlier
  `f00080` frame is mid-draw, only 11 of 32 logo rows on screen).  The whole
  screen matches apart from the documented HUD-score/copyright rows, i.e.
  master's title rendering is restored exactly (129 px outside the logo).
* bonus tally vs the ROM frame — still **0/49152 px**; all six item icons at
  their ROM slots pixel-exact; the 24 icon tiles still match the ROM VRAM
  (`tools/test_bonus_render.py` md5 unchanged); SPECIAL/PERFECT unchanged.
* bank isolation asserted directly: the 24 shared tile numbers render
  differently in the two banks, tiles outside 352-375 resolve identically,
  the cache is keyed per bank, an unknown bank raises `ValueError`, the
  bonus playfield icon is the bonus-bank art, and no round nametable
  references 352-375 (so the gameplay playfield is byte-identical under
  either bank).
* the old single-mapping atlas would fail both ways: forcing the boot set on
  the bonus tally breaks 907 px (confined to the six 16x16 icon slots), and
  forcing the bonus set on the title breaks 2685 px of the logo.
