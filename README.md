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
   the high score is saved.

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
* **Bricks break after 3 hits** (ROM 0x1BB2, hit counter at map_ptr+0x400);
  0x80–0x82 are unbreakable walls, 0x83 is the brick.
* **Bullets**: button A fires in the facing direction, 5 px/frame, 24-frame
  life, 8×8 pattern 2 (measured, SAT slot 13).
* **Death**: enemy contact → state 0xC026 3 → 0 (hidden ~30 f) → 1 (float up,
  −1,−1,0 repeating = 0.625 px/frame).
* **Timer bar**: 7 sprites at Y=176, X=104..152, patterns 5–11, the rightmost
  cell shrinks 1 px per ~120 frames ⇒ ~128 s per round; coarse unit counter
  starts at 0x32 (ROM 0x1E90).
* **Level data**: all 101 rounds from `analysis/level_data.json` (identical
  tile layouts and entity placement), solidity = `map_byte & 0x80`
  (0x80–0x83), tile = `map_byte | 0x100`, entity 3×3 blocks from ROM 0x529D.
* **Round flow**: title → attract demo (ROM 0x403C input script, 294 recorded
  pairs) → round card → play → round advance (round > 50 wraps to 1–50 with a
  different backdrop byte) → bonus tally every 4th round → continue/game over.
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
* **Score values** are SEEDED (`game/scoring.py`); the ROM's point table is at
  0x355C (3 BCD bytes/entry) but the events that consume each entry are not
  attributed yet — swap the constants once that lands.
* **Shrink/collect art** uses the small effect sprite (pattern 20) until the
  real shrink frames are confirmed.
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
  script but is not yet connected to drive gameplay from the title.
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
    assets/            extracted atlases (bg/sprite patterns, glyphs),
                       levels.json, rom_data.json, sprites/player_*.png
    audio/             pure-Python SN76489 PSG player: psg.py, player.py,
                       music.json
    tools/             replay.py (headless scripted runner), compare_emu.py
    verification/      replay vs emulator comparison PNG + summary
    VERIFICATION.md    final QA report (what was tested, numbers, TODOs)

## Credits

* Reverse engineering: ROM layout, level data, mechanics, assets, audio and
  jump analysis were produced by the analysis agents in `/workspace/analysis`,
  `/workspace/assets`, `/workspace/audio` and `/workspace/jump`.
* Emulator oracle: Gearsystem libretro core + `/workspace/front2`.
* This implementation: Python 3.13 + pygame-ce 2.5.8 (SDL 2.32).
