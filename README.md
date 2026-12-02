# Teddy Boy — Modern Edition

A faithful, reverse-engineered reimplementation of Sega's 1985 Master System
game **Teddy Boy** (arcade original: *Teddy Boy Blues*), written in Python on
SDL2 (pygame-ce).  Original 256×192 pixel art and gameplay, modern
presentation: integer scaling, CRT scanlines, gamepad support, particles,
chiptune music/SFX (pure-Python SN76489) and a persistent high score.

![gameplay](verification/play_vs_emulator.png)

## How to run

```bash
pip install -r requirements.txt      # pygame-ce + numpy (audio)
./run.sh                             # or: python3 main.py
python3 main.py --scale 3 --crt      # window options
python3 main.py --fullscreen --mute
```

The window opens at 4× integer scale (1024×768).  Everything is rendered into
an internal 256×192 framebuffer (exactly the SMS resolution) and blitted with
nearest-neighbour scaling.

### Command-line cheats

```bash
python3 main.py --level 7             # start on round 7 (1-101)
python3 main.py --infinite-lives      # deaths / time-ups never cost a life
python3 main.py --level 51 --infinite-lives
```

`--level N` skips the title screen and enters the normal round card → play
flow with `state.round = N` (the card is drawn, `play.enter()` loads the level
for that round, the HUD shows `ROUND N`).  `N` must be inside the game's real
round range, 1–`ROUNDS_MAX` (101); anything else is rejected by argparse with
the valid range in the message.  Rounds above 50 reuse the wrapped 1–50 level
data, exactly like normal play.

`--infinite-lives` keeps the normal death / time-up animation and the round
restart, but the lives counter never decreases and the run never reaches game
over because of a lost life.  Scoring, extra lives, enemies, bonus/dice state
and round progression are untouched — and it is **not** invulnerability:
touching an unshrunk enemy still kills you and restarts the round.

Both flags are per-run only; they are never written to
`~/.teddyboy/options.json`.  Without them gameplay is unchanged (title screen,
3 lives, game over on the last life).

```bash
SDL_VIDEODRIVER=dummy python3 tools/test_cli_options.py    # cheat test suite
```

### Headless / testing

```bash
SDL_VIDEODRIVER=dummy python3 tools/replay.py 1500 /tmp/out script.txt --shot 100 --trace
```

`script.txt` uses the same format as the emulator harness: lines of
`from to button`, e.g. `30 34 start`, `200 700 right`, `300 304 a`
(`a` = SMS button 1 = jump, `b` = button 2 = shoot).
`--trace` writes `trace.json` with the per-frame camera / player-Y / enemy
positions for comparison against the emulator, and `--shot N` saves a PNG every
N frames.  Compare with:

```bash
python3 tools/compare_emu.py /tmp/out/trace.json /path/to/emulator_dumps 1
```

## Controls

| Action | Keyboard | Gamepad |
|---|---|---|
| Walk | ← → / A D | D-pad / left stick |
| Jump (button 1) | Z / Space | B / cross |
| Shoot (button 2) | X | A / circle |
| Slow fall / Fast fall | ↑ / ↓ | D-pad Up / Down |
| Start | Enter | Start |
| Pause | Esc / P | — |
| Mute | M | — |
| CRT scanlines | F2 | — |
| Fullscreen | F11 | — |
| Scale −/+ | − / + | — |

**Pause scope:** P (or Esc) toggles the pause overlay on the active gameplay
scenes — `play`, `bonus` (round-clear tally) and `bonusround` (treasure
hunt).  Title, the round-intro card and game-over never pause.  While paused
the simulation is fully frozen (camera, player, enemies, dice scheduler,
TIME bar, animations, scoring and scene transitions) and the soundtrack is
paused without restarting the track.  Muting (M) during a pause only lowers
the volume, so unmute resumes the same track position.  Input is
edge-triggered, so holding P cannot oscillate the pause; keys pressed while
paused do not queue actions on resume.

## Audio

All music and SFX are rendered from the ROM's own PSG data and shipped as
OGG files (`assets/audio/`); the engine only plays files — there is no
synth/fallback path.  Mixer: `pygame.mixer.init(44100, -16, 2)`; songs play
via `mixer.music` (title/gameplay loop seamlessly, loop points measured from
the ROM's driver: in-game theme 1024 frames = 17.09 s, round-clear jingle
768 frames = 12.82 s, title theme 488-frame one-shot that the game
re-triggers), SFX via cached `mixer.Sound`s.  `M` still mutes.

* Title screen → title theme (ROM code 0x95); round intro → round-start
  jingle 0x89 (a different 2-note slide per round, 12 variants shipped) +
  0x8B tick + 0x8D chord; gameplay → in-game theme 0x81 + pickup/kill/death
  SFX; round clear / bonus → 0x92; game over → 0x93.  Full
  scene → code → file table: `audio/FIX_NOTES.md`, machine-readable map:
  `assets/audio/audio_map.json`.  Verify headlessly with
  `SDL_AUDIODRIVER=dummy python3 tools/verify_audio.py` (band test +
  playback of all 34 files).

* **Jump** — SMS Button 1 (Z/Space/gamepad B) while grounded: state 8→9,
  velocity 0xFD20 = −2.875 px/f, gravity +0.125 px/f², apex 39 px at ~23 f
  with the measured 8-frame apex hang, airtime 48 f, landing back to state 8.
  The sprite stays at screen (120, 86); the WORLD scrolls vertically
  (vscroll mod 224).  Up/Down clamp the fall to 4/6 px/f (default 5).
  Verified frame-by-frame against the emulator (VERIFICATION.md §0).

## What a user sees

1. **Title** — `1UP/TOP/2UP` HUD rows, the TEDDY BOY logo (ROM tiles 352–380),
    `PUSH 1PLAY START BUTTON / OR / PUSH 2PLAY START BUTTON`, `© SEGA 1985`,
    with the ROM's colour cycling and blinking prompt.  (Attract-demo
    playback is not wired up yet — the title idles; see TODO.)
2. **Round card** — `TOP / ROUND / REMAIN`, `1UP` score, three life icons and
   `PLAYER 1 GAME START`, on the ROM's round-intro palette.  A press (or ~2 s)
   starts the round.
3. **Gameplay** — the 32×24 tile playfield scrolls right (and left) as a
   torus; the player is locked to screen X=120.  Rainbow brick platforms,
   `333` blocks with dice faces, walking enemies, the TIME bar draining at the
   bottom and a readable HUD strip on top.
4. **Round clear** — shoot an enemy to shrink it, touch the shrunk one to
   collect it; when every group is collected the round ends and the bonus
   tally is shown (every 4th round in the ROM).
5. **Death** — touching an unshrunk enemy hides the player for ~30 frames and
   then floats it off the top of the screen at 0.625 px/frame; a life is lost
   and the round card returns.  With 0 lives the game-over screen appears and
   the high score is saved (with `--infinite-lives` the animation and the
   restart are the same, but the life is never spent).

## Reverse engineering — what is faithful

Every tunable lives in `game/constants.py` with its source (ROM address or a
measurement from per-frame emulator dumps).  Highlights:

* **Jump mechanics** (see VERIFICATION.md §0 for the full table): rising edge
  of button 1 while grounded (state < 9 and object Y == 0x56, ROM 0x1834/
  0x1787); the 8.8 fixed-point velocity accumulator starts at 0xFD20
  (ROM 0x1A05/0x1A01 = −2.875 px/f) with +0x20 gravity (ROM 0x1A32-0x1A3E =
  +0.125 px/f²); the vertical camera (RAM 0xC023 / VDP reg 9) advances by
  `floor(accumulator)` each frame wrapping mod 224, so the 8-frame apex hang
  and the 48-frame airtime fall out of the fixed-point pipeline exactly as
  measured; airborne states cannot retrigger (no double jump, no buffering);
  head hits zero the velocity (ROM 0x1AFD-0x1B0E); the sprite never moves —
  the world scrolls.
* **Walk = 1.25 px/frame** with the measured period-4 pattern `+2,+1,+1,+1`
  (camera RAM 0xC024).  Screen X is hard-locked to 120 (SAT slots 7–12).
* **Collision box 12 px wide, 26 px tall** — measured from the block points
  (walking right stops at camera = 109, left at camera = 51 in round 1; this
  engine reproduces 108/51, 1 px off on the right because the ROM checks its
  4.4 fixed-point accumulator).
* **Gravity** 0x08 (4.4 fixed = 0.5 px/f²) and terminal velocity 0xE0
  (14 px/f) from ROM 0x2FFE/0x3000; falling off the bottom wraps (torus) and
  `Y < 10` is a pit death (ROM 0x053D).
* **Breakable tiles**: a bullet that reaches a solid map tile dies
  (ROM 0x1BB2, entity type 0x0D, SFX 0x87) and wears the tile down — the ROM
  counts hits per tile at map_ptr+0x400 (0x80–0x82 wall blocks) and after
  **3 hits** the tile becomes its broken byte 0x06 (nametable 0x106, SFX
  0x8E; measured in `d_play` f00597/635/726 and a fresh `front2` capture).
  This engine also lets the 0x83 platform bricks break (superset of the ROM,
  which excludes 0x83 at ROM 0x1C1E); dice/entity-block bytes
  (`Level.block_bytes`) stay solid and unbreakable.
* **Bullets**: button 2 (input `b`, X) fires in the facing direction,
  5 px/frame, 24-frame life, 8×8 pattern 2 (measured, SAT slot 13); the
  bullet's map cell is baked at the fire frame like the ROM
  (entity y = 0x62 + vscroll).
* **Death**: enemy contact → state 0xC026 3 → 0 (hidden ~30 f) → 1 (float up,
  −1,−1,0 repeating = 0.625 px/frame).
* **Timer bar**: 7 sprites at Y=176, X=104..152, patterns 5–11, the rightmost
  cell shrinks 1 px per 128 frames (ROM divider 0xC037 = 0x80, measured
  frame-exact in the dice sessions) ⇒ 56 px × 128 f = ~120 s per round; the
  coarse 0xC030 unit counter starts at 0x32 (ROM 0x1E90) and feeds the bonus
  tally.
* **Level data**: all 101 rounds from `assets/levels.json` (identical
  tile layouts and entity placement), solidity = `map_byte & 0x80`
  (0x80–0x83), tile = `map_byte | 0x100`, entity 3×3 blocks from ROM 0x529D.
* **Round flow**: title → attract demo (ROM 0x403C input script, 294 recorded
  pairs, rendered on the title screen) → round card (REMAIN shows the reserve
  lives, the icon row the total) → play → round advance (round > 50 wraps to
  1–50 with a different backdrop byte) → bonus tally every 4th round with the
  points scored → continue/game over.
* **Palettes**: the ROM's base CRAM (0x0EDD) with the per-round backdrop byte
  (0x0FC4+round) written into CRAM[0], exactly as the game does.
* **Win condition** (ROM 0x071D): every enemy-spawn group's collected count
  must reach its required count and every completion flag must be set.

## Placeholder / TODO (kept isolated, swap-ready)

* **Enemy behaviour table** — types 0–6 place a 3×3 BG block and hatch one
  walker; types 7–15 spawn as sprite enemies.  Patrol = walk until a wall or a
  missing platform, then turn; one type (15) moves vertically.  Speeds,
  hatch delays and the shrink animation length are SEEDED in
  `game/constants.py` (flagged there).  `game/enemy.py` is structured so a
  real per-type table can replace `Enemy.update()` wholesale.
* **Scoring** routes through `game/scoring.py`: ROM 0x34CF BCD add with the
  extra-life rule (result top byte >= 4 -> one extra life per round, ROM
  0x351C) and the point table at ROM 0x355C (`rom_data['score_table']`,
  3 BCD bytes/entry, points = 10 × entry; the measured monster shoot=10 /
  collect=200 land on entries 1/3).  Per-event values remain SEEDED where the
  ROM event attribution is still open.
* **Shrink/collect art** uses the ROM's own per-species 8x8 mini (descriptor
  `0x2016`, pose = species-1, giving patterns `11 0F 10 12 14 0E 13`), which is
  the same tile the 16-frame hatch shows.  Verified pixel-exact against the
  emulator framebuffer for all seven species in both states.
* **Title colour cycling** cycles three extracted palette states rather than
  the ROM's exact flash sequence (`assets/palettes.json` has the full set).
* **2P mode** is accepted on the title screen but not implemented (the ROM's
  2P path is untested).
* **Sprite flicker** (the ROM round-robins the SAT across 4 VRAM buffers) is
  deliberately not emulated — all entities draw every frame.
* **Wall-cap decoration tiles** (0x102/0x104/0x106… that the ROM draws around
  wall cells) are not reproduced; only the platform top edges above solid
  rows are (measured from the emulator nametable).
* **Attract mode**: `game/attract_demo.py` replays the ROM's demo input
  script (button masks renamed to BTN_JUMP=0x10/BTN_SHOOT=0x20 to match
  engine `a`=button 1=jump, `b`=button 2=shoot) and the title screen renders
  the demo player it drives.
* Level data uses the extracted 24-row map; the ROM's nametable is 32×28.

## Verification

Final QA results (headless smoke test, emulator-oracle comparison numbers,
list of fixed bugs and remaining TODOs, zip acceptance test) are in
[VERIFICATION.md](VERIFICATION.md).

## Layout

    main.py            entry point, window, main loop, scene manager
    config.py          scale, colours, paths, key map
    input.py           keyboard + gamepad + scripted input
    scenes/            title, intro, play, bonus, gameover, pause
    game/              constants, atlas, level, player, enemy, projectile,
                       hud, particles, scoring, audio, attract_demo
    assets/            extracted atlases (bg/sprite patterns, glyphs,
                       enemy_sprite_atlas.png + enemy_sprite_banks.json),
                       levels.json, rom_data.json, palettes.json (all sprite
                       art is composed at runtime; the enemy atlas PNG holds
                       palette indices, not colours)
    audio/             FIX_NOTES.md - how the shipped audio was produced,
                       root causes of the old wrong sound, verification
    assets/audio/      the shipped sound set (OGG): songs/ + sfx/ +
                       audio_map.json (ROM code -> file mapping)
    tools/             replay.py (headless scripted runner), compare_emu.py
    verification/      replay vs emulator comparison PNG + summary
    VERIFICATION.md    final QA report (what was tested, numbers, TODOs)

## Credits

* Reverse engineering: ROM layout, level data, mechanics, assets, audio and
  jump analysis were produced by the analysis agents in `/workspace/analysis`,
  `/workspace/assets`, `/workspace/audio` and `/workspace/jump`.
* Emulator oracle: Gearsystem libretro core + `/workspace/front2`.
* This implementation: Python 3.13 + pygame-ce 2.5.8 (SDL 2.32).
