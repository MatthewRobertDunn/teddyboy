# Teddy Boy — Modern Edition: final QA & verification report

Everything below was run independently against the emulator oracle
(Gearsystem libretro core via `/workspace/front2`, ROM
`/workspace/uploads/Teddy Boy (USA, Europe).sms`) during final packaging.

## 1. Headless smoke test

```bash
cd /workspace/teddyboy
printf '120 126 a\n200 206 a\n300 500 right\n520 526 a\n' > /tmp/qa_script.txt
SDL_VIDEODRIVER=dummy python3 tools/replay.py 2000 /tmp/qa /tmp/qa_script.txt --shot 25 --trace
```

Result: **no exceptions**, 2000 frames, scene histogram
`{'title': 29, 'intro': 220, 'play': 1751}` (title → round card → play, one
death/respawn cycle), 80 PNGs + `trace.json` written. Trace: player screen X
is always **120**, resting Y is **86** (1572/1751 play frames), camera deltas
`{0: 1736, 1: 9, 2: 4}` (the `+2,+1,+1,+1` walk pattern), player state
`{3: 1541, 1: 180, 0: 30}` (one enemy-contact death → float → respawn), lives
3→2, score 0→50. Same result after the packaging cleanup.

## 2. Comparison against the emulator oracle

Reference capture with the same input script, aligned on gameplay start
(ROM: `a` on the title at frame 200 → card 204 → play at 336; note the SMS
START button does nothing on the ROM title, button A starts it):

```bash
cd /workspace
printf '200 206 a\n336 342 a\n416 422 a\n516 716 right\n736 742 a\n' > /tmp/qa_emu_script.txt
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
* numpy hidden: `audio: PSG player unavailable (no numpy)` → silent no-op.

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
* **Shrink/collect art** uses the effect sprite (pattern 20) as a placeholder.
* **Sprite flicker** (ROM round-robins the SAT over 4 VRAM buffers) is not
  emulated — all entities draw every frame.
* **Attract demo**: the ROM demo-input replay (`game/attract_demo.py`) exists
  but is not wired to drive gameplay from the title screen.
* **Level data** uses the extracted 24-row map; the ROM nametable is 32×28
  (rows 24–27 are not in `assets/levels.json`).
* The semi-transparent **HUD strip on top during play** is an intentional
  modern addition — the ROM scrolls its HUD rows off-screen (vscroll=16) and
  shows no text HUD while playing.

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
  (the `+2,+1,+1,+1` walk pattern), player state `{3: 1541, 1: 180, 0: 30}`
  (one enemy-contact death → float → respawn), lives 3→2, score 0→50, and
  **all four enemies are still present in every play frame** (dice persist).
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
