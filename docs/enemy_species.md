# Teddy Boy SMS — Enemy Species & Movement Catalog

**ROM:** `Teddy Boy (USA, Europe).sms` (CRC32 2728FAA3, 32 KB)
**Base commit:** `d1d4ec6` on branch `research-enemy-species`
**Method:** static disassembly (`/workspace/analysis/disasm/teddyboy.asm`),
emulator frame dumps (`/workspace/front2`, traces `/tmp/enemy_jump1`,
`/tmp/species_traces`), level data (`assets/levels.json`).

> Naming policy: the ROM contains **no name strings** for enemies. All names
> below are descriptive (prefixed `species_N`); no official names are invented.

---

## 1. Two-layer type system (important)

The ROM distinguishes **entity types** (level placement) from **enemy species**
(object behaviour). Do not confuse them.

| Layer | Field | Range | Meaning |
|---|---|---|---|
| Entity type | `levels.json` `entities[].type` (low nibble of ROM entity byte) | 0–15 | What is placed in the map: dice-block classes 0–6, special entities 7–15 |
| Enemy species | die record `0xCB82+16k+2`, copied to object `+0x11` at hatch (`sub_079ch`, 0x079C) | 1–7 (8→7 remap at 0x07B0) | Which monster hatches and how it moves |

Previous work proved the *object bytes* of a species-5/type-0x01 object are **not**
the engine `etype`; this catalog keeps the layers separate.

---

## 2. Entity classes spawnable from `assets/levels.json` (102 rounds)

16 distinct entity types appear. Types **0–6** are dice blocks (3×3 nametable
blocks, handlers in `ENTITY_TYPE_TABLE` at ROM 0x0CEE, 7 entries). Types **7–15**
appear from round 4 onward and are **not** in that 7-entry table — they are
direct/special entities whose ROM handlers were not fully traced (see §6).

| Entity type | Class | Spawns | Rounds | Example spawn (round, col, row, hi) |
|---|---|---|---|---|
| 0 | dice block | 285 | 36 | (4, 5, 304, 0) |
| 1 | dice block | 584 | 56 | (3, 19, 10, 5) |
| 2 | dice block | 460 | 53 | (4, 3, 29, 8) |
| 3 | dice block | 348 | 49 | (3, 2, 24, 2) |
| 4 | dice block | 496 | 81 | (1, 3, 5, 5) |
| 5 | dice block | 253 | 48 | (4, 3, 325, 0) |
| 6 | dice block | 279 | 71 | (2, 21, 17, 5) |
| 7 | special | 149 | 34 | (4, 3, 1037, 1) |
| 8 | special | 158 | 33 | (6, 5, 22, 5) |
| 9 | special | 97 | 25 | (4, 3, 148, 1) |
| 10 | special | 114 | 35 | (4, 2, 16, 5) |
| 11 | special | 54 | 26 | (4, 2, 928, 10) |
| 12 | special | 89 | 30 | (13, 3, 108, 0) |
| 13 | special | 64 | 24 | (6, 5, 116, 2) |
| 14 | special | 75 | 23 | (4, 10, 172, 2) |
| 15 | special | 449 | 27 | (4, 1, 220, 1) |

`hi_nibble` = required pip count of the die block (high nibble of the entity
byte; see ROM 0x0BF6–0x0C2D decoding into die record +7).

---

## 3. Enemy species (hatched monsters, object field `+0x11`)

Hatch path (ROM `sub_079ch` @ 0x079C): die record species → object `+0x11`;
object state set to `0x11` (emerging wobble, 16 frames, 8×8 blob, SAT pattern
0x14), then promotes to its species and enters the shared state-5 walker.

| Species | Descriptive name | Sprite patterns (2×3 = 16×24 px) | Observed |
|---|---|---|---|
| 1 | `species_1` | 0x3B 0x39 / 0x3F 0x3D / 0x43 0x41 | ✅ /tmp/enemy_jump1 f00688–f02500 |
| 2 | `species_2` | 0x38 0x3A / 0x3C 0x3E / 0x40 0x42 | ✅ /tmp/enemy_jump1 f01500 |
| 3 | `species_3` | 0x47 0x45 / 0x4B 0x49 / 0x4F 0x4D | ✅ /tmp/enemy_jump1 f02000 |
| 4 | `species_4` | not yet captured | ❌ UNKNOWN |
| 5 | `species_5` | not yet captured | ❌ UNKNOWN |
| 6 | `species_6` | not yet captured | ❌ UNKNOWN |
| 7 | `species_7` | not yet captured (species 8 remaps to 7) | ❌ UNKNOWN |

Special non-species object types (shared lifecycle, not movement species):

| Object type | Meaning | ROM code |
|---|---|---|
| 0x11 | emerging blob (16 f wobble) | `sub_079ch` |
| 0x0F | shrunk (shot) — bounces ±2 px/f, 840 f lifetime | 0x1D69 / 0x1DC6 |
| 0x10 | eyeball bug — flies away ~104 f then despawns | 0x1EC4 |

---

## 4. Movement — shared state-5 walker (ROM l2020h + l1ef4h)

**All hatched walkers (species 1–7) share one handler.** Verified frame-exact
in `/tmp/enemy_jump1` (2500 frames, round 1, species 1):

- **Horizontal:** exactly ±1 px/frame (16-bit accumulator at `ix+0x12/0x13`;
  walker sets `0x0100`/`0xFF00`). Direction bit = `ix+0x17` bit 0.
- **Vertical:** 8.8 fixed-point accumulator at `ix+0x14/0x15`; gravity
  `+0x30` per frame inside `l1ef4h` (0x1EF4); airborne = `ix+0x17` bit 7;
  landed = `ix+0x01` bit 2; wall-hit = `ix+0x17` bit 6; bounce = bit 4.
- **Jump trigger:** ground/ledge probe at `l2094h` (0x2094) scans rows
  `b = 1..5` (probe row stored at `ix+0x18`); on trigger, velocity is loaded
  from the 5-entry table at `l2119h` (0x2119) and `ix+0x19` stores ground Y.
- **Landing/direction turn:** `l2060h` (0x2060) clears landed flag, reads the
  Z80 `R` register (`and 3`) to choose whether to reverse; on reverse it flips
  `ix+0x17` bit 0, writes `ix+0x07`, and zeroes the horizontal accumulator.
- **Wall probe in air:** `l2123h` (0x2123) scans 4 columns; if a solid tile is
  found the enemy turns (jumps back the other way) — this is the observed
  "hop up through a wall opening" behaviour.
- **Spawn init:** `l2155h` (0x2155) sets `ix+0x02 = 5`, initial direction from
  `ix+0x17` bit 0, velocity ±1.

Observed in trace (frames 689–718): walk right at +1 px/f, fall +1..+2 px/f,
turn at a wall (flags 0x07→0x06), jump arc up to −3 px/f, land, resume walk
left at −1 px/f.

---

## 5. Current engine (`game/enemy.py`, `game/dice.py`) vs ROM

| Behaviour | ROM | Engine status |
|---|---|---|
| State-5 walk ±1 px/f | l2020h | ✅ implemented, verified vs /tmp/enemy_jump1 |
| Jump arc (ledge/wall trigger, 5-entry velocity table, gravity 0x30) | l2094h/l2123h/l2119h/l1ef4h | ✅ implemented for engine walkers **except etype 15** (per recent branch); evidence is round-1 species-1 only |
| Direction turn at walls via R-register | l2060h | ✅ (injectable rng) |
| Hatch: 16 f emerging blob → species | sub_079ch | ✅ dice.py `EMERGING` |
| Shot → shrink 0x0F (±2 px/f, 840 f) → collect/eyeball 0x10 | 0x1D69/0x1DC6/0x1E84/0x1EC4 | ✅ |
| Per-species speed differences | unknown | ⚠️ placeholder `ENEMY_SPEED` — no evidence any species differs |
| etype 15 "vertical" mover | — | ⚠️ placeholder `vertical=(etype==15)`, `vspeed=8/60`; the ROM's 8 px/f vertical mover seen in mechanics.md is a *different object class*, not yet mapped |
| Species 4–7 distinct movement | — | ❌ UNKNOWN — no trace captured; may share l2020h |
| Entity types 7–15 behaviour | — | ❌ UNKNOWN — not in ENTITY_TYPE_TABLE; handlers not traced |

---

## 6. Unknowns / blockers

1. **Species 4–7 movement:** no emulator trace reaches a round where they
   hatch (round 1 only exercises species 1). Blocker: need to navigate RAM to a
   later round (e.g. round 4+) without modifying the ROM.
2. **Entity types 7–15:** the ROM `ENTITY_TYPE_TABLE` (0x0CEE) has only 7
   entries (types 0–6). Types 7–15 read past the table; their handlers are
   unidentified. Blocker: need to trace `sub_0cbdh` dispatch for type ≥ 7.
3. **Per-species speeds:** no evidence any species moves at other than ±1 px/f;
   the 8 px/f vertical mover in `mechanics.md` belongs to a different object
   table (0xC230 region), not the state-5 walkers.
4. **etype 15** in the engine is a *placeholder* for "one enemy moves
   vertically"; the ROM mapping for entity type 15 is not verified.

---

## 7. Artifacts

- `assets/enemy_contact_sheet.png` — indexed sprite contact sheet (patterns
  0x14, 0x38–0x4F highlighted), generated by `tools/extract_enemy_sprites.py`.
- `evidence/enemy_evidence_matrix.json` — machine-readable type/handler/trace
  matrix with per-species status.
- Traces: `/tmp/enemy_jump1` (2500 f), `/tmp/species_traces` (1200 f),
  `/tmp/enemy_trace3` (1500 f).
