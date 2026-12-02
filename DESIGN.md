# Teddy Boy — Modern Edition (design spec)

A faithful, reverse-engineered reimplementation of Sega's 1985 Master System game
"Teddy Boy" (port of the arcade "Teddy Boy Blues"), written in Python on SDL2
(pygame-ce). Original 256x192 pixel art and gameplay, modern presentation.

## Source of truth
- ROM analysed: /workspace/uploads/Teddy Boy (USA, Europe).sms
- Analysis outputs: /workspace/analysis/ (rom_layout.md, ram_map.json,
  mechanics.md, tables.json; the extracted level data is levels.json),
  /workspace/assets/ (the pattern/glyph atlas JSON), /workspace/audio/
  (psg.py, player.py, music.json)
- Emulator oracle: /workspace/gs (Gearsystem libretro core) + /workspace/front2
  for frame-accurate reference captures.

## Tech
- Python 3.13, pygame-ce 2.5.8 (SDL 2.32). No other hard deps (numpy ok).
- Fixed 60 Hz timestep, decoupled render. Internal framebuffer 256x192, drawn to a
  scaled window (default 4x = 1024x768) with nearest-neighbour integer scaling.
- All game logic in pixel units of the original; no floats drift.
- Vertical world metrics: the ROM's name table is 28 rows (224 px) and the
  vertical camera byte (RAM 0xC023 / VDP reg 9) wraps mod 224.  This engine
  renders a 256x224 level surface: the 24 extracted map rows plus the ROM's
  4 pre-wrapped rows (rows 24-27 = a repeat of rows 0-3), so the on-screen
  wrap matches the ROM exactly.  All vscroll/camera wrap math uses 224; the
  collision grid is the 24-row projection (row % 24), which is exact for
  every solid row - see VERIFICATION.md "Jump implementation".

## Project layout
    teddyboy/
      main.py            entry point, window, main loop, scene manager
      config.py          constants: scale, colors, paths, options
      input.py           keyboard + gamepad mapping (SMS pad: dpad, button 1 = JUMP
                         = engine input 'a', button 2 = SHOOT = engine input 'b',
                         Start)
      scenes/
        __init__.py      Scene base + GameState (score/lives via game/scoring.Score)
        title.py         attract/title screen (renders the demo player), 1P/2P, hi-score
        intro.py         "ROUND n / REMAIN / PLAYER 1 GAME START" card
        play.py          gameplay scene (level, player, enemies, projectiles, HUD)
        bonus.py         round-clear tally (time/pts/special/perfect bonus)
        gameover.py      game over + hi-score entry if applicable
      game/
        level.py         level load from assets/levels.json (101 rounds), tile
                         collision grid
        player.py        physics + state machine + jump (8.8 fixed-point
                         velocity accumulator driving vscroll) + shooting
        enemy.py         enemy types, AI, spawn/despawn
        projectile.py    bullets
        hud.py           TOP / 1UP / 2UP / ROUND / REMAIN / TIME
        particles.py     modern juice: landing dust, muzzle flash, pop, shake
        audio.py         thin wrapper over audio/player.py (songs + sfx), mute
      assets/            the extracted asset pack copied from /workspace/assets
                         (bg_patterns*.json, sprite_patterns.json, glyphs.json,
                         enemy_sprite_atlas.png + enemy_sprite_banks.json,
                         levels.json, rom_data.json, palettes.json; every sprite
                         block is composed at runtime, there are no PNG crops -
                         the one PNG, the enemy atlas, stores SMS palette
                         indices only, 139 unique 8x8 tiles instead of 4,646
                         per-round copies);
                         the background patterns are split per ROM pattern set
                         ("banks"): bg_patterns.json is the boot set whose
                         tiles 352-380 are the TEDDY BOY title logo and
                         bg_patterns_bonus.json is the bonus-round reload of
                         tiles 352-375 (the six item icons) - see
                         atlas.BG_BANK_DEFAULT / atlas.BG_BANK_BONUS;
                         there is no assets.py - game/atlas.py loads the JSON
                         directly.  The pack was produced by the analysis agents
                         (no in-repo build script; tools/build_assets.py does not
                         exist in this repo).
      tools/
        replay.py        headless runner (argparse): SDL_VIDEODRIVER=dummy,
                         scripted input, dumps frames + trace.json to compare
                         against the emulator reference (compare_emu.py)
    README.md
    requirements.txt
    run.sh

## Faithfulness requirements (from /workspace/analysis/mechanics.md)
- Player: walk speed, acceleration, jump velocity/gravity/airtime, fall cap,
  tile collision rules, 8px grid, one-way platforms if any — use the measured
  constants verbatim.
- Enemies: types, spawn points/timers, patrol behaviour, shrink-on-hit states,
  collectible state, respawn rules.
- Projectiles: speed, range, cooldown, what they hit.
- Scoring: exact point values, HUD updates, extra life threshold if any.
- Round flow: title -> intro card (needs a press) -> play -> clear condition ->
  bonus tally -> next round; death -> lose life -> respawn or game over -> title.
- Level data: all rounds from assets/levels.json, identical tile layouts and
  entity placement. Palette per round from assets/palettes.json + the
  per-round backdrop byte in assets/rom_data.json.
- Sprites/tiles: use the ripped atlas (assets/*.json via game/atlas.py);
  animation frame order and cadence are the measured pattern blocks in
  game/constants.py (PLAYER_PATTERNS_*/ENEMY_WALK_*, ANIM intervals) -
  there is no assets/animations.json.

## Modern presentation (the "modern version" part)
- Integer-scaled crisp pixels, optional scanline/CRT shader toggle, fullscreen.
- Widescreen: 4:3 playfield centred with a decorative animated border.
- 60 fps smooth animation, particle effects (dust, sparks, screen shake).
- Gamepad support (SDL_Joystick via pygame), remappable keys, pause (P/Esc).
- Persistent high score (JSON in user dir), options menu, mute (M).
- Chiptune music + SFX via the extracted PSG data (audio/player.py).
- No network, no telemetry.

## Pause (P / Esc)

The pause overlay is a thin scene (`scenes/pause.py`) drawn on top of a
frozen gameplay scene.  Pressing P (or Esc) in `play`, `bonus` or
`bonusround` switches to the pause scene; pressing P again (or Start)
returns to the under scene.  Title, intro and game-over never pause.

* **Freeze:** the under scene's `update()` is not called while the pause
  scene is active, so every simulated value (camera, player, enemies, dice
  scheduler, TIME bar, animations, scoring, scene transitions) stays
  byte-identical to the frame the pause was requested on.  The pause check
  runs *before* `super().update()` and `timer += 1` in `play.py`,
  `bonus.py` and `bonusround.py`, so the pause frame itself does not
  advance the frame counter or the timer.
* **Audio:** `Audio.pause_music()` / `resume_music()` call
  `mixer.music.pause()` / `unpause()` — the OGG track stays loaded and
  resumes from its cursor instead of restarting.  Mute (M) during a pause
  is special-cased: `toggle_mute()` only sets the music volume to 0/1 and
  never calls `stop_music()`, so pause → M → M → resume continues from the
  same track position.  Mute outside a pause keeps the classic
  stop/restart behaviour.
* **Input:** edge-triggered via `Input.pressed()` (the same mechanism as
  jump/shoot).  Holding P across the pause boundary cannot re-trigger the
  edge; keys pressed while paused do not queue jump/shot/movement on
  resume because `pressed()` only fires on the down→up transition.
* **Resume:** `App.set_scene()` detects the pause→scene transition and
  skips `enter()` (which would reload the round), so the live scene object
  is restored with all of its state intact.
* **Tests:** `tools/test_pause.py` (13 checks) covers P press/hold/release/
  re-press, full simulation freeze and exact resume, audio pause/resume
  including pause→M→M→resume (real `Audio` + recording mixer), active-scene
  scope, a seeded P-less replay pinned **byte-for-byte** to the explicit
  golden baseline `verification/replay_baseline.json` (captured at public
  master `2dc671d`, `tools/replay.py --seed 20240517`, 600 frames, sha256
  `ed3fd2d3…`; the file carries the full provenance - the digest moved from
  `db29a8b3…` @ `c4e54ea` solely through the intentional native-ROM
  contact-window fixes `9ced695`/`6747e7c`, never through pause handling),
  and a pause/resume episode inside that same seeded replay whose
  post-resume frames are byte-identical to the P-less run shifted by the
  pause window.

## Verification
- tools/replay.py must reproduce the emulator's behaviour for a fixed input
  script: compare rendered frames against /workspace/d_* reference frames
  (allow small diffs from particles; compare tilemap + sprite positions).
- A headless smoke test must run the title -> intro -> play flow without error.

## Deliverable
- Zip of the teddyboy/ directory (self-contained, assets included), sent to the
  user, plus README with controls and how to run.
