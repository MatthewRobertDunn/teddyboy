# Teddy Boy SMS — Enemy Species & Entity-Type Catalog

**ROM:** `Teddy Boy (USA, Europe).sms` (CRC32 2728FAA3, 32 KB) — **never modified**
**Branch:** `research-enemy-species` (based on `d1d4ec6`)
**Method:** static disassembly (`/workspace/analysis/disasm/teddyboy.asm`),
Gearsystem-based headless emulator with RAM pokes, level data decoded from the
ROM entity streams, frame dumps analysed by `tools/enemy_species_scan.py`, and
sprite art decoded from live VRAM/CRAM (`tools/capture_enemy_sprite_frames.py`,
`tools/extract_enemy_sprites.py`, see §7).

> Naming policy: the ROM contains **no name strings** for enemies. All names are
> descriptive (`species_N`); no official names are invented.

---

## 0. What this document corrects

Four claims in the previous revision of this file were wrong and are fixed here:

| Old claim | Verified fact |
|---|---|
| "Round 1 exercises species 1; species 1–3 were captured in `/tmp/enemy_jump1`" | Round 1 contains **only species 5**. `enemy_jump1`'s enemies are species 5 (`object+0x11 = 0x05`), and the pattern set quoted there (3B 39 / 3F 3D / 43 41) is species **5**'s 2×3 body, not species 1's. |
| "All hatched walkers (species 1–7) share the state-5 handler `l2020h`" | Only **species 5** runs `l2020h`. `OBJECT_JUMPTABLE` (ROM 0x1945) gives each species its own handler because a hatched walker's state *is* its species (0x1D39: `object+0x00 = object+0x11`). |
| "`/tmp/enemy_trace3` has no active enemy objects" | That trace has objects 4–10 active from frame 466: state `0x11` (emerging) → state 5 (walker), species 5; 994 frames with at least one live object. |
| "Entity types 7–15 appear from round 4 onward" | The level entity byte is `(species<<4) \| type`. Types 7–15 **never occur**: `assets/levels.json` over-parsed past the entity-count byte and turned trailing level bytes into fake entities. See §2. |

---

## 1. Three layers that must not be confused

| Layer | Where | Range | Meaning |
|---|---|---|---|
| Entity type | low nibble of the level entity byte, `record+0` at `0xCB82+0x10k` | 0–6 | dice-block class, indexes `ENTITY_TYPE_TABLE` (ROM 0x0CEE, 7 entries) |
| Enemy species | high nibble of the same byte → `record+2` → object `+0x11` at hatch | 1–8 (8 remaps to 7 at ROM 0x07B0) | which monster hatches out of the die |
| Object state | object `+0x00`, dispatched through `OBJECT_JUMPTABLE` (ROM 0x1945) | 0–0x3F | *what the object is doing now* |

Object states `0x0F` (shrunk), `0x10` (eyeball), `0x11` (emerging) are **not**
entity types and **not** species. A hatched walker's state equals its species
(1…7), so "species" and "state" coincide only after hatching.

Level entity record format (decoded from the RLE streams, verified byte-exactly
against emulator RAM):

```
count (1 byte)
count × { entity byte = (species<<4)|type, pos_lo, pos_hi }   ; pos = row*32 + col
```

Round 1: `04 | 54 A3 00 | 54 33 01 | 54 A3 02 | 54 33 03` → four **type 4 /
species 5** dice at (3,5) (19,9) (3,21) (19,25) — identical to the records the
emulator holds at `0xCB82` and to the blocks drawn in the playfield.

---

## 2. Entity types 0–15: resolution

`sub_0CBD` (ENTITY_SPAWN) walks the spawn list and does
`hl = ENTITY_TYPE_TABLE + 2*type`, then `call sub_0D1F` with the 9-byte 3×3 tile
block at that pointer.

| Type | Class | Handler | Spawnable |
|---|---|---|---|
| 0 | dice block (blank 3×3 block, `l0CFC` path) | 0x529D | yes |
| 1 | dice block | 0x52A6 | yes |
| 2 | dice block | 0x52AF | yes |
| 3 | dice block | 0x52B8 | yes |
| 4 | dice block | 0x52C1 | yes |
| 5 | dice block | 0x52CA | yes |
| 6 | dice block | 0x52D3 | yes |
| 7–15 | **invalid / unused** | `ENTITY_TYPE_TABLE[7..15]` reads past the table into code bytes at 0x0CFC–0x0D0D, yielding bogus "pointers" 0x0301, 0xD503, 0x57CD, 0xE10D, 0x030E, 0x0306, 0xCDC5, 0x0C82, 0x7A21 | **no** |

Evidence that 7–15 are unreachable:

* Every level entity stream (rounds 1–100 decoded from the ROM) and every
  emulator spawn list (50 rounds, `0xCB82` records) contains only low nibbles
  0–6. There is no separate "direct entity" dispatch: dice classes 0–6 are the
  only placed objects; everything else that moves is an *object* created at
  runtime (hatch, shrink, eyeball, player).
* If a type ≥ 7 record were ever injected, `sub_0D1F` would `ldir` 0x303 bytes
  from those code addresses into the playfield. No such write is observed, and
  there is no 9-byte sprite block there.
* A mid-round poke of a spawn-list type byte to 7 (`/tmp/sp/t7`) changes
  nothing — ENTITY_SPAWN only runs during the round load, so the bad path cannot
  even be reached by poking at gameplay time.
* The engine's `etype == 15` "vertical mover" placeholder therefore maps to **no
  ROM entity**. The ROM's only vertical movers are object behaviours (the
  arcing species 2/3/6/7 movement and the shrunk-enemy bounce), not level
  entities.

**Correction to `assets/levels.json`:** its `entities[]` arrays are over-parsed.
Round 4 lists 40 entities; the real count byte is 4 (type 4/species 6 at (2,12),
type 6/species 4 at (26,7) and (26,17), type 4/species 6 at (2,22)). Statistics
derived from that array (spawn counts per type, "types 7–15 appear from round
4") are artefacts. The real records are a prefix of the list, so per-round
species coverage is still readable once the count byte is respected.

---

## 3. Species 1–7: verified sprite sets and movement

All numbers below come from 50 poked round loads (rounds 1–50), 1300 frames
each, from the 0xC200 object records and the 0xC600 sprite staging, aggregated
in `evidence/enemy_species_traces.json`.

Sprite geometry is read from the object itself: the draw routine `sub_04BBH`
writes `object+0x0F` rows × 2 columns of 8-px sprites starting at slot
`(object+0x10 & 0x7E) >> 1`. Species 5 is the only **2×3 (16×24 px)** walker;
species 1–4, 6, 7 are **2×2 (16×16 px)**.

| Species | State | Handler | Sprite | Body patterns (row-major, most frequent set) | vx (8.8) | Observed px/frame | f17 bit7 / bit6 |
|---|---|---|---|---|---|---|---|
| 1 | 1 | `0x28BE` | 16×16 | 38 39 / 3A 3B | ±0x0100 | dx −2/−1/0/+1/+2; period −2,−1,−1,−1 ⇒ ≈1.25 | 0.0 % / 0.0 % |
| 2 | 2 | `0x2367` | 16×16 | 43 41 / 47 45 | ±0x0200 | dx ±2 (2.0 px/f) | 95.8 % / 32.6 % |
| 3 | 3 | `0x2198` | 16×16 | 48 4A / 4C 4E | ±0x0080 | dx ±1 every other frame (0.5) | 73.5 % / 5.0 % |
| 4 | 4 | `0x25A2` | 16×16 | 3B 39 / 3F 3D | 0x0000 (~81 % of frames), ±0x0100 otherwise | dx 0 (81 %), ±1 (18 %) | 12.4 % / 22.7 % |
| 5 | 5 | `0x2020` = `l2020h` | 16×24 | 3B 39 / 3F 3D / 43 41 | ±0x0100 | dx ±1 (1.0 px/f) | 62.7 % / 20.4 % |
| 6 | 6 | `0x2285` | 16×16 | 38 3A / 3C 3E | ±0x0140 | dx 1,1,1,2 pattern (1.25) | 95.8 % / 0.0 % |
| 7 | 7 | `0x2424` | 16×16 | 43 41 / 47 45 | ±0x0130 | dx 1,1,2 pattern (≈1.19) | 67.5 % / 23.6 % |

`f17` = object `+0x17`: bit7 is the airborne flag set by `l1EF4H` for the
state-5 walker (so for species 5, 62.7 % of frames are airborne); the other
handlers reuse the same bit inside their own state machines, so those
percentages are *flag* statistics, not proven physical air time. Landing events
(bit7 1→0 while the same slot+species stays live): sp3 177, sp4 54, sp5 837,
sp7 384; sp1/sp2/sp6 never deassert bit7 once asserted in these traces.

**Full per-species sprite set lists** (all animation/facing variants observed,
with frame counts) are in `evidence/enemy_species_traces.json` →
`species.N.sprite_sets`. Every set is drawn from the 0x38–0x67 block, and
several species reuse the same 4-pattern tuples (e.g. `38 3A 3C 3E` appears for
species 2, 4, 6 and 7). Sprites alone are therefore **not** a species
fingerprint — the species field (`object+0x11`, i.e. the die's high nibble) is.

Two sprite caveats verified while rebuilding the contact sheet:

* The IDs above are **SAT/VRAM pattern numbers**, not indices into
  `assets/sprite_patterns.json`. The atlas is not VRAM-ordered (atlas index 48
  holds VRAM pattern 0x38, index 51 holds 0x3B, ...).
* The art behind a pattern number is **re-placed per round**: the 0x30–0x67 bank
  is static inside a round (checked at frames 480–840 in rounds 1, 2, 16 and 27)
  but the numeric mapping differs between rounds (e.g. VRAM 0x38 holds the blue
  round-1 walker and, in round 16, whatever that round's descriptor sequence
  loads there - a different species' chunk).  This is a per-round VRAM
  *placement* rule, not different per-round artwork: every species draws one and
  the same artwork in every round that loads it (all 50 rounds verified in
  `tools/test_enemy_banks.py`).  `sprite_patterns.json` stores only the round-1
  variant per VRAM number, so it cannot be used as a per-species source. See §7.

### Behaviour differences that matter

* **Species 5 is the only `l2020h` walker** and the only 16×24 sprite: walks at
  ±1 px/f, jumps from ledges/walls (`l2094h`/`l2123h`), gravity 0x30/frame in
  `l1EF4H`, 837 landings in the traces. This is the behaviour the engine already
  implements.
* **Species 2 and 6 barely touch the ground** (bit7 ≈96 % of frames): continuous
  arc/bounce at 2.0 and 1.25 px/f. Species 6 never raises the wall flag;
  species 2 does (32.6 %).
* **Species 1 is a pure horizontal slider**: bit7 and bit6 are never set, no
  landing events, y only drifts ±1 (terrain following); ≈1.25 px/f.
* **Species 4 is a slow ground walker**: vx 0 on ~81 % of frames with occasional
  ±1 px steps, wall flag 22.7 %, no jumps.
* **Species 3 is a slow hopper**: 0.5 px/f, 73.5 % bit7, 177 landings.
* **Species 7 is a medium walker** (≈1.19 px/f, 23.6 % wall flag, 384 landings)
  whose pattern set equals species 2's — 2 and 7 are art variants of each other
  with different speeds.

Hatch prerequisites (all species): a die block of the matching species must be
shot down; `sub_071DH` runs every 0x28 frames and only spawns when a free object
slot exists and `0xC041 >= required`; `sub_079CH` then sets `object+0x00 = 0x11`
and `object+0x11 = species`.

The emerge (`0x1CF2`) is a **ballistic launch**, not a wobble: the init frame
sets `FLAGS3` bit 5 (so the shared flight body `l1EF4H` skips every probe),
`VX = ±0x0100` from the DIR bit (`0x1CFC`/`0x1D05`), `VY = 0xFE80` = −1.5 px/f
(`0x1D12`), `TIMER16 (+0x16) = 0x10` (`0x1D0E`) and the one-tile descriptor
`0x2016` with `POSE = species-1` (`0x1D15`/`0x1D21`).  Each of the 16 countdown
frames (`0x1D33`) adds `+0x30` gravity and then moves the object by the new
`VX`/`VY` (`sub_0471H`), so the blob steps ±1 px sideways and returns to the
hatch Y.  The frame `TIMER16` reaches 0 (`0x1D39`) promotes `+0x11` into
`+0x00`, sets `POSE = DIR bit` and does **not** move; the sprite pattern is only
rewritten by the species handler's animation reload on the next frame, so the
promotion frame still shows the species' `0x2016` egg (native
`/tmp/sp/g_r11` f00484 egg 0x13 → f00485 state 7 with 0x13 → f00486 the 0x3B..
walker block; all seven species confirmed in `evidence/enemy_emerge_promotion.json`).

---

## 4. Object states (not species, not entity types)

| State | Handler | Meaning |
|---|---|---|
| 0x11 | 0x1CF2 | emerging 16-frame ballistic launch (species' 0x2016 egg, pose = species-1) |
| 1–7 | 0x28BE/0x2367/0x2198/0x25A2/0x2020/0x2285/0x2424 | hatched walkers, one handler per species |
| 0x0B | — | player-side helper object that mirrors species 5 (not an enemy) |
| 0x0F | 0x1DC6 | shrunk enemy: per-species 0x2016 mini (pose = species-1), ±2 px/f bounce, 840-frame lifetime |
| 0x10 | 0x2CF2 | eyeball that flies away and despawns |

---

## 5. Engine status (`game/enemy.py`, `game/dice.py`) vs ROM

This branch (`feat-enemy-species-core`) establishes the shared enemy-species
foundation and implements **one** missing species (3) end-to-end.  The
remaining five are deliberately left for follow-up per-species agents; the
dispatch table is the extension point.

### 5.1 Shared architecture (`game/enemy.py`)

Post-emerge dispatch now follows `OBJECT_JUMPTABLE` (0x1945): a hatched
monster's object state *is* its species (0x1D39), so `Enemy._update_alive`
routes state 1..7 to a per-species handler:

```
Enemy.SPECIES_HANDLERS = {3: 'species3', 5: 'species5'}   # game/constants.py
missing species -> species-5 walker (documented fallback)
```

Species 8 remaps to 7 at hatch (0x07B0).  Spawn, the 16-frame emerging blob,
the shrink bounce, collect and the eyeball chain are shared and never
rewritten per species.  Each handler only supplies the live behaviour.

The old single-walker assumption, the `etype == 15` "vertical mover"
placeholder and the comments claiming every walker uses 0x2020 are gone.
`EnemyManager` no longer invents direct-spawn enemies from the level entity
list: types 0-6 are dice blocks (owned by `DiceManager`) and types 7-15 are
invalid shipped data, so the hatched monsters are the only enemies.

### 5.2 Species 3 pilot (handler 0x2198)

Fully decoded and implemented in `Enemy._update_species3`:

* **init 0x2250**: `+0x1C = 0x10`, `ANIM_TIMER/RELOAD = 0x12`, script
  `0xD2EA`, `ANIM_MODE = 5`, `FLAGS3 |= 4` (no ceiling bounce), `VX = ±0x0080`
  (0.5 px/frame, 8.8 big-endian at 0x2273/0x2277 or 0x227C/0x2280).
* **hit reaction 0x221C**: each shot sets `FLAGS1` bit3, clears bit2, bumps
  `TIMER16` and picks a pose from the 0x224C table `(2,3,4,4)`; `TIMER_B =
  0x28`, `ANIM_TIMER = 5`, `ANIM_RELOAD = 1`.  The 8th hit (`TIMER16 == 8`)
  shrinks (0x222E → 0x1D69).  `TIMER16` resets when `TIMER_B` expires
  (0x21D0).
* **hit-reaction hold 0x21ED**: first probe `(Y+0x12, X+4)`; solid → hold
  still.  Otherwise the ROM runs a second probe `(Y+0x12, X+0x0C)` whose
  result it then discards (0x2209 `rlca` is overwritten by 0x220a), sets
  `FLAGS3 = 0x82` and falls from rest through `l1EF4H`, with `DX` cancelled
  (0x2215).
* **fall-through 0x2032**: when `FLAGS1` bit3 is clear the monster runs the
  *shared* walker body (the same code species 5 uses): ground/edge probes at
  `(Y + body_h + 4, X+5/X+10)`, wall probes, ledge hop `b=5`, wall jump
  `b=4..1`, gravity 0x30, landing turn (1 in 4) and re-jump.  Species 3's
  `body_h = 0x10` (vs species 5's 0x17) makes its ground and feet probes
  shallower and its sprite block 16×16 (2 rows) instead of 16×24 (3 rows).

Frame-exact: `tools/test_enemy_species.py` replays a real round-11 trace
(`evidence/species3_pilot_trace.json`, object slot 8, f527-f646) and matches
X, Y and the 8.8 `vy` on every frame (120 frames: two b=5 ledge hops and a
long shaft fall capped at `0x04D0`).

### 5.3 Per-round enemy art

The ROM reloads the enemy sprite bank every round (loader 0x1572).  Section
13.3 left the descriptor packing open; `tools/extract_enemy_banks.py` finishes
it: the VDP address is set once at 0x0700 (sprite pattern 0x38), the
per-round pointer table (0x0F5F + 2·round) selects a descriptor sequence
(0x15D4 + 8·(count−1)), and each 0x20-byte source chunk is written to pattern
`0x38+2k` (raw) and `0x39+2k` (bit-reversed).  The tool writes the compact
pair `assets/enemy_sprite_atlas.png` (139 unique 8x8 tiles as SMS colour
indices, one species row-band per species) + `assets/enemy_sprite_banks.json`
(per-round bank -> atlas-tile mapping and scripts; 50 rounds, 51-100 wrap to
1-50).  The 4,646 per-round pattern slots are covered by those 139 tiles
(245 distinct payloads before the horizontal bit-reversed copies are folded).

`game/atlas.py` gains `enemy_pattern(round, pattern, pal)` /
`enemy_block(round, patterns, pal)` and the species-3 draw path uses them.
Validated **pixel-for-pixel** against the native emulator framebuffer crops:
species 3 round 11 (196 opaque px, 0 mismatches) and species 5 round 27 (198
opaque px, 0 mismatches).  The ARTWORK is shared: each species renders one and
the same pixels in every round that loads it (all 9 scripts × all 50 rounds
verified against the ROM, `tools/test_enemy_banks.py`).  What differs per
round is the numeric VRAM layout - round 11 and round 10 resolve the same
pattern numbers (199 px of a composed block differ) to different descriptor
chunks, which is exactly what the ROM/native SAT needs and what proves the
per-round bank placement is wired.

**Coverage caveat**: the species→pattern-number map is taken from the
evidence capture (round 11 for species 3, round 27 for species 5).  A round
whose descriptor sequence places different chunks at those pattern numbers
renders those chunks — which is the actual ROM VRAM state; since every
species' artwork is round-invariant, the composed block is still that
species' intended art.  The interface (`atlas.enemy_pattern` /
`enemy_block`) is the narrow extension point; no all-round species-art
selector is claimed.

### 5.4 Status table

| Behaviour | ROM | Engine |
|---|---|---|
| State-5 walk ±1 px/f, ledge/wall jump, gravity 0x30, R-register turn | `l2020h`/`l1EF4H`/`l2094h`/`l2123h`/`l2119h` | ✅ implemented, frame-exact vs traces (species 5, unchanged) |
| Hatch: 16 f emerging blob → species | `sub_079CH` | ✅ |
| Shot → shrink 0x0F → collect/eyeball 0x10 | 0x1D69/0x1DC6/0x1E84/0x2CF2 | ✅ shared |
| Species 3 handler (slow hopper, 8-shot shrink) | 0x2198 / 0x221C / 0x21ED | ✅ implemented, frame-exact round-11 trace |
| Species 1/2/4/6/7 handlers | 0x28BE/0x2367/0x25A2/0x2285/0x2424 | ⏳ not implemented; dispatch falls back to the species-5 walker. Each is one `SPECIES_HANDLERS` entry + one `_update_speciesN` method. |
| Enemy sprite art in rounds > 1 | 0x30–0x67 bank reloaded per round (§7) | ✅ species 3 uses the per-round bank (round 11/27 validated); species 5 keeps its exact round-1 art |
| `etype == 15` vertical mover | — | ✅ removed; types 7-15 spawn nothing |

---

## 6. How to reproduce (no ROM modification)

```
# 1. headless runner that dumps VRAM+CRAM+regs+RAM per frame and applies RAM pokes
#    (front2.c + poke patch; the ROM file is only read)
front2_poke "Teddy Boy (USA, Europe).sms" 1300 OUTDIR script.txt 1 30 pokes.txt

# script.txt        poke.txt
# 300 306 a         302 303 C016 82     ; state 2 + bit7 -> round-load routine 0x3FCD
#                   302 500 C018 04     ; round index read at 0x0E2D -> 0xC018

# 2. summarise the dumps
python3 tools/enemy_species_scan.py --plan                     # prints the recipe above
python3 tools/enemy_species_scan.py --scan 4:OUTDIR --out evidence/enemy_species_traces.json
```

Notes: the poke must land **before** the first round load (frame ~302). Poking
`0xC018` after the round is up does nothing, because the level-pointer offset
`0xC052` is only recomputed inside the round-load routine (observed: `0xC052`
stayed `0x0002` and the map stayed round 1). Indices 51–102 wrap to rounds 1–52
because the loader does `cp 0x33 / sub 0x32`.

Trace directories used for this revision (1300 frames each, one dump per frame):

```
/tmp/sp/g_r<N>   N = 1..50   round-N load, map verified against levels.json rows
/tmp/sp/g_r<N>   N = 51..102 wrap check: 51 -> round 1, 52 -> round 2
/tmp/sp/t7                   mid-round poke of a spawn-list type byte: no effect,
                             proving ENTITY_SPAWN only runs at round load
/tmp/enemy_trace3            re-analysed: objects 4-10, state 0x11 -> 5, species 5
```

Round-load verification: for rounds 1–50 the emulated playfield (`0xC800`) was
compared cell-by-cell with `assets/levels.json` rows and matched except for the
cells the entity blocks overwrite; rounds 51+ match round-1/round-2 maps instead,
as predicted by the loader's wrap rule.

---

## 7. Sprite extraction / contact sheet correction

`docs/images/enemy_contact_sheet.png` was visibly wrong (red/green/yellow/cyan
stripes) and has been rebuilt from real emulator frames. Two independent bugs
caused that, plus one asset limitation.

**7.1 Palette (the stripes).** The old extractor parsed CRAM as big-endian
16-bit words with 5-bit channels (`r=(word>>0)&0x1F`, `g=(word>>5)&0x1F`,
`b=(word>>10)&0x1F`, each ×8) and applied the **background** half (CRAM[0..15])
to sprite patterns. The SMS CRAM layout is one byte per colour: bits 0–1 red,
2–3 green, 4–5 blue; sprite colours are CRAM[16..31]. The DAC levels are
0/85/170/255 and the emulator framebuffer is RGB565, so the exact conversion is

```
r = ((v & 3) * 85) >> 3 << 3
g = (((v >> 2) & 3) * 85) >> 2 << 2
b = (((v >> 4) & 3) * 85) >> 3 << 3
```

This is the same as `tools/sms_dump.py:palette()` and
`game/atlas.py:palette_rgb()`. The 15 non-transparent sprite colours are
identical in all 50 rounds; only index 0 (the backdrop) changes per round.

**7.2 Pattern indexing / atlas loss.** The old sheet used the trace's pattern
IDs directly as `assets/sprite_patterns.json` atlas indices (`tiles[str(p)]`)
and labelled the top grid by atlas index. The atlas is not VRAM-ordered
(atlas index 48 = VRAM 0x38, 51 = 0x3B, 60 = 0x43, ...). Worse, it stores only
one art variant per VRAM number (round 1) and has no entries at all
for VRAM patterns 0x50–0x67, while the enemy bank is re-placed per round (the
species' artwork is shared across rounds; the numeric VRAM placement is not).
Cross-check of the 30 pattern blobs used by the seven representative strips:
**5 match the atlas, 25 differ, 0 are absent**.

**7.3 Rebuild.** `tools/capture_enemy_sprite_frames.py` records one real
emulator frame per species that displays its most frequent sprite set, with:

* the 32-byte VRAM blobs for every 8×8 tile in the SAT block,
* that frame's 32 CRAM bytes,
* the SAT slot base, row count, pattern IDs and screen position,
* a 16 × (8×rows) crop of the emulator framebuffer.

`tools/extract_enemy_sprites.py` then decodes the 4bpp bitplanes, derives the
sprite palette from CRAM, composes the block in SAT row-major order
(TL,TR,BL,BR,...) and validates every opaque pixel against the crop. (The RAM
staging and the framebuffer are sampled a little apart inside a frame, so a
moving sprite is shifted by its per-frame step; `validation.crop_offset` records
the shift. The pixel pattern still matches exactly.)

| Species | Frame | Patterns (SAT order) | Opaque px | Mismatches |
|---|---|---|---|---|
| 1 | round 16, f900 | 38 39 / 3A 3B | 138 | 0 |
| 2 | round 6, f630 | 43 41 / 47 45 | 158 | 0 |
| 3 | round 11, f780 | 48 4A / 4C 4E | 196 | 0 |
| 4 | round 46, f690 | 3B 39 / 3F 3D | 181 | 0 |
| 5 | round 27, f510 | 3B 39 / 3F 3D / 43 41 | 198 | 0 |
| 6 | round 2, f690 | 38 3A / 3C 3E | 179 | 0 |
| 7 | round 11, f540 | 43 41 / 47 45 | 124 | 0 |

Every representative blob is present verbatim in the ROM: 12 raw and 18
bit-reversed per byte (species 2/4/5/7), recorded per pattern in
`evidence/enemy_sprite_frames.json` (`rom_offset`, `rom_transform`).

Artifacts:

* `docs/images/enemy_contact_sheet.png` — seven species strips, each decoded panel
  next to its emulator crop, labelled with species, handler, size, round/frame
  and pattern IDs.
* `evidence/enemy_sprite_frames.json` — raw blobs, CRAM, SAT geometry,
  validation and ROM offsets.
* `evidence/species_frames/sp<N>_r<R>_f<F>.png` — the emulator crops.

Reproduce:

```
python3 tools/capture_enemy_sprite_frames.py \
    --dumps /tmp/sp --out evidence/enemy_sprite_frames.json   # needs the §6 dumps
python3 tools/extract_enemy_sprites.py                          # writes the sheet
```

Both tools are deterministic (byte-identical JSON / PNG on re-run).

---

## 8. Remaining evidence-backed unknowns

1. **Exact per-frame step of species 1 and 6.** Their `vx` is a constant 8.8
   value (±0x0100, ±0x0140) but the observed x-deltas follow a 4-frame pattern
   (−2,−1,−1,−1 and 1,1,1,2). The extra 0.25 px/f comes from a second
   accumulator that is not `+0x12/+0x13`; the code that updates it in handlers
   0x28BE and 0x2285 has not been isolated. Blocker: those handlers are only
   reachable in rounds 16/35/39/45 (sp1) and 2/4/5/8/9/… (sp6) — reachable, but
   the sandbox has only frame-level RAM dumps, no instruction tracer, so the
   inner accumulator cannot be followed per instruction.
2. **Meaning of `f17` bit7 for species 1–4, 6, 7.** Verified as "airborne" only
   for the state-5 walker (set/cleared by `l1EF4H`). For the other handlers the
   same bit is part of their private flag byte; the percentages above are flag
   statistics, not proven airborne time.
3. **Per-species shot counts (type-nibble consumption).** The low nibble is
   decremented at hatch (`sub_079CH`), but which die class consumes how many
   shots is a gameplay rule outside this branch's scope and was not traced.
4. **ROM source/encoding of the per-round enemy sprite bank.** *Resolved*
   (`feat-enemy-species-core`, asset modernized in
   `modernize-sprite-assets`): `tools/extract_enemy_banks.py` decodes the
   loader 0x1572 - the per-round pointer table 0x0F5F selects a descriptor
   sequence (0x15D4 + 8·(count−1)), the VDP address is set once at 0x0700
   (pattern 0x38), and each 0x20-byte source chunk goes to pattern 0x38+2k
   (raw) and 0x39+2k (bit-reversed).  Written as the compact pair
   `assets/enemy_sprite_atlas.png` (every unique 8x8 tile once, SMS colour
   indices) + `assets/enemy_sprite_banks.json` (per-round bank/script
   manifest) for rounds 1-50 (51-100 wrap).  Validated byte-exactly against
   the evidence ROM offsets and the native VRAM/RAM dumps for all 50 rounds;
   only 139 distinct payloads cover the 4,646 pattern slots.
5. **Engine enemy art for rounds > 1.** *Resolved for species 3*:
   `game/atlas.py` now has `enemy_pattern` / `enemy_block` backed by the
   per-round bank, and the species-3 draw path uses it (round 11/27 native
   crops pixel-exact).  Species 5 keeps its exact round-1 art (identical in
   every round).  The species→pattern-number map is still taken from the
   evidence capture, so a round that loads a different descriptor sequence
   renders whatever the ROM VRAM holds at those pattern numbers; since every
   species' artwork is round-invariant that block is still the species'
   intended art.  The species-specific selector for all
   50 rounds is not claimed.  Species 1/2/4/6/7 remain unimplemented.
