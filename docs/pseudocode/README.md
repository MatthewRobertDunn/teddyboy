# Teddy Boy (SMS, 1985) — enemy pseudocode: index

Four static-analysis modules describe the whole enemy subsystem of the arcade ROM
`Teddy Boy (USA, Europe).sms` (32 768 B, CRC32 `2728FAA3`, no mapper, ROM at
0x0000–0x7FFF, 8 KB RAM at 0xC000–0xDFFF):

| module | file | covers |
|---|---|---|
| **core** | [`enemy-core.md`](enemy-core.md) | 12-record object array, per-frame update/dispatch, state table, shared helpers (integration, SAT, animation, probes, hit tests), fixed-point/wrap rules |
| **locomotion** | [`enemy-locomotion.md`](enemy-locomotion.md) | the hatched walker (state 5): walk step, ground/edge/wall/ceiling probes, jump table, airborne physics, landing, re-jump |
| **lifecycle** | [`enemy-combat-lifecycle.md`](enemy-combat-lifecycle.md) | damage → shrink → collect/timeout → eyeball bug, the bullet, TIME-bar drain, score |
| **spawn** | [`enemy-spawn-species.md`](enemy-spawn-species.md) | round load, RLE map, entity records, `ENTITY_TYPE_TABLE`, spawn scheduler, slot allocator, species handlers, per-round art |

## Reading order

1. **`enemy-core.md` §5 (units and wrapping)** — everything else assumes it.
2. **`enemy-core.md` §1–§4** — the array, the record layout, the dispatch table, the helpers.
3. **`enemy-spawn-species.md` §1–§4** — where records and their contents come from.
4. **`enemy-locomotion.md`** — one concrete handler end-to-end (state 5).
5. **`enemy-combat-lifecycle.md`** — the state machine that leaves the walker.
6. The **address index** and **open-gaps** section of each module for lookups and caveats:
   `enemy-core.md` §7 / §9, `enemy-locomotion.md` Appendix B / Appendix C,
   `enemy-combat-lifecycle.md` §12.1 / §13, `enemy-spawn-species.md` §14 / §15.

Each module is self-contained; cross-references between them are explicit (`file.md §n`).

## Confidence tags

| tag | meaning |
|---|---|
| `[STATIC]` | read directly from the instruction stream / ROM data bytes; every claim cites its address |
| `[EMULATOR-CONFIRMED]` | a static reading additionally checked against a RAM/VRAM frame dump (`/workspace/d_play/fNNNNN.bin`, `/workspace/dyn/*`) |
| `[PARTIAL]` | structure proven, some field semantics still open (spawn module only) |
| `[UNKNOWN]` | not resolved statically; listed in the module's open-gaps section |

**Static analysis is the source of truth.** The emulator is used only as a
validation/ambiguity resolver: it confirms values that the code leaves open at runtime
(record contents, tick cadence, observed pixel motion) and it is never used to invent
structure. Nothing is promoted from `[UNKNOWN]` to `[STATIC]` without a cited instruction.
Claims that only a dump can settle are tagged `[EMULATOR-CONFIRMED]` and the module says so
at the point of use.

## Common notation

Sources of truth (read-only): `/workspace/analysis/disasm/teddyboy.asm` (z80dasm 1.1.6
linear sweep, origin 0), `/workspace/analysis/disasm/rom.bin`, and the supporting notes
`analysis/ram_map.json`, `analysis/rom_layout.md`, `analysis/mechanics.md`,
`analysis/level_data.json`, `analysis/tables.json`.

* **Addresses** are Z80 addresses; because there is no bank switching they are also ROM
  offsets (0x0000–0x7FFF) or RAM offsets (0xC000–0xDFFF).
* **`IX`** always points at the base of a 0x30-byte **object record**.
  **`IY`** points at either another object record or a 0x10-byte **entity record**
  (`0xCB82 + 16k`).
* **Fixed point**: positions (`+0x08/+0x09` X, `+0x0A/+0x0B` Y) are 8.8 *little-endian*
  (fraction first); velocities (`+0x12/+0x13` dx, `+0x14/+0x15` dy) are 8.8 *big-endian*
  (pixel byte first). `0x0100` = 1.0 px/frame in both.
* **Wrap**: X mod 256 px (32 map columns), Y mod `0xE0` = 224 px (28 map rows); the SAT
  writers add a −0x20 (4-row) bias, so map rows 0–3 sit above the visible playfield.
* **Three numbers that all look like "type"** (see `enemy-spawn-species.md` §1):
  **entity type** (`etype`, level-data byte 0 low nibble, 1–6) selects 3×3 block art and the
  hatch count; **species** (level-data byte 0 high nibble, 1–8) selects the behaviour set and
  is latched into object `+0x11`; **object state** (`+0x00`) is the dispatch index into
  `OBJECT_JUMPTABLE` and *becomes* the species number after hatching.

### Canonical field names

The four modules use these names; older/alternative aliases seen in engine code or earlier
notes are in brackets. Where a byte is reused per state, the alias is per state.

| offset | name | notes |
|---|---|---|
| `+0x00` | `STATE` | dispatch index, `& 0x3F`; 0 = free slot; 1–0x1C defined |
| `+0x01` | `FLAGS1` | bit0 initialised, bit2 landed, service next frame, bit4 touched-while-shrunk, bit5/6 per-state latches |
| `+0x02` | `ANIM_MODE` | bit0/1 anim direction, bit2 reload descriptor (also suppresses integration) |
| `+0x03` | `ANIM_STRIDE` | frames per pose / pose stride (descriptor byte 2) |
| `+0x04` | `ANIM_FRAME` | current frame index |
| `+0x05` / `+0x06` | `ANIM_TIMER` / `ANIM_RELOAD` | frame countdown / reload |
| `+0x07` | `POSE` | sprite-block selector; equals `+0x17` bit0 for the walker |
| `+0x08` / `+0x0A` | `X` / `Y` | 8.8 little-endian positions |
| `+0x0C` | `DESC_PTR` | sprite-descriptor pointer (`[cols][rows][stride][patterns…]`) |
| `+0x0E` / `+0x0F` | `SPR_COLS` / `SPR_ROWS` | sprite block size in 8×8 cells |
| `+0x10` | `SAT_SLOT` | `0x80` OR `2*first_shadow_sat_slot` (i.e. `0x80+2*slot`) |
| `+0x11` | `SPECIES` | species latch (also the 0x18BD "restore map cells" flag) |
| `+0x12` / `+0x14` | `VX` / `VY` | 8.8 big-endian velocities |
| `+0x16` | `TIMER16` | generic countdown (phase / life / aim frames) |
| `+0x17` | `FLAGS3` | bit0 direction, bit1 falling, bit2 no-ceiling-bounce, bit4 re-jump, bit5 no-probe, bit6 wall-hit/grounded, bit7 airborne |
| `+0x18` | `JUMP_B` | walker: probe counter of the last jump (1..5) |
| `+0x19` | `SCRATCH19` | per state: `TAKEOFF_Y` (walker), eyeball `TARGET_X`, helper timer |
| `+0x1A` / `+0x1B` / `+0x1C` / `+0x1E` | `BOX_L` / `BOX_U` / `BOX_D` / `BOX_R` | map-probe offsets (left / up / down / right) |
| `+0x1D` | `TIMER_B` | second countdown (shrink bounce / eyeball nibble period) |
| `+0x1F` | `SPAWN_REC` | spawn entity-record index (`<<4` → `0xCB83` group record) |
| `+0x20` | `SPAWN_BATCH` | copies in this spawn batch |
| `+0x21` | `BODY_ROW_SEL` | 0 → rising-probe body row 9, non-zero → 0 |

### Canonical globals

| addr | name | role |
|---|---|---|
| `0xC016` | `GAME_STATE` | low nibble = 0-based index into table `0x00C5`, bit7 = initialised (`0x82` round card, `0x83` play, `4` round clear, `5` player death, `0x86` game over) |
| `0xC020` / `0xC021` | `SCROLL_DX` / `SCROLL_DY` | per-frame scroll deltas, consumed and zeroed by `0x0434` |
| `0xC022` / `0xC023` | `HSCROLL` / `VSCROLL` | scroll accumulators = VDP registers 8/9 (`0x0464`) |
| `0xC024` / `0xC025` | `-HSCROLL` / `SPRITE_Y_BIAS` | `-0xC022` / `-(0xC023)-0x20` |
| `0xC026` | `VBLANK_ACTIONS` | action bitmask written by `0x0175`, cleared by VBlank `0x0159` |
| `0xC027` | `MOVEFLAGS` | bit6 screen-space + skip integration, bit4 integrate anyway, bit7 off-screen despawn test |
| `0xC028` / `0xC02A` | `DX_FRAME` / `DY_FRAME` | per-object deltas applied by `0x053D` / `0x049D` |
| `0xC030` / `0xC031` / `0xC037` | `TIME_COARSE` / `REFILL_COUNT` / `TIME_DIVIDER` | round timer, collect index, TIME-bar divider |
| `0xC041` / `0xC042` | `SPAWN_BUDGET` / `SPAWN_TICK` | spawn budget (also "resolved" count), spawn poll period |
| `0xC044` / `0xC046` | `TIME_BAR_PTR` / `BONUS_FLAG` | TIME-bar level pointer, bonus-tally flag |
| `0xC047` / `0xC048` | `EYEBALLS_ALIVE` / `EYEBALL_SPAWNS` | eyeball counters |
| `0xC080` / `0xC081` | `SFX` / `SFX_ARG` | sound request / argument |

## Object array and record layout (summary)

12 records, stride **0x30**, base **0xC200** (`OBJECT_UPDATE` 0x18E8). Slots:
**0 = player** (states 0x08–0x0B), **1–3 = bullets** (states 0x0C–0x0E; the scanners start at
`0xC230`, which is slot 1), **4–11 = monsters** (the allocator starts at slot 3 and advances
before testing, so 0xC2C0 = slot 4 is the first candidate). Record fields: see the table
above and `enemy-core.md` §1.2.

```text
+0x00 STATE       +0x01 FLAGS1      +0x02 ANIM_MODE   +0x03 ANIM_STRIDE
+0x04 ANIM_FRAME  +0x05 ANIM_TIMER  +0x06 ANIM_RELOAD +0x07 POSE
+0x08 X (8.8 LE)  +0x0A Y (8.8 LE)  +0x0C DESC_PTR    +0x0E SPR_COLS
+0x0F SPR_ROWS    +0x10 SAT_SLOT    +0x11 SPECIES     +0x12 VX (8.8 BE)
+0x14 VY (8.8 BE) +0x16 TIMER16     +0x17 FLAGS3      +0x18 JUMP_B
+0x19 SCRATCH19   +0x1A BOX_L       +0x1B BOX_U       +0x1C BOX_D
+0x1D TIMER_B     +0x1E BOX_R       +0x1F SPAWN_REC   +0x20 SPAWN_BATCH
+0x21 BODY_ROW_SEL                    (0x22..0x2F unused)
```

## Handler map — `OBJECT_JUMPTABLE` at 0x1945 (28 words, index = state−1)

| state | handler | role | module |
|---|---|---|---|
| 0x01 | 0x28BE | species-1 walker (body sub-dispatch 0x28D1) | `enemy-spawn-species.md` §10, `enemy-combat-lifecycle.md` §3 |
| 0x02 | 0x2367 | species-2 walker (random turn `ld a,r`) | `enemy-spawn-species.md` §10 |
| 0x03 | 0x2198 | species-3 walker | `enemy-spawn-species.md` §10 |
| 0x04 | 0x25A2 | species-4 walker (0x25CC table on `+0x17 & 7`) | `enemy-spawn-species.md` §10 |
| 0x05 | 0x2020 | **species-5 walker** — the one locomotion documents | `enemy-locomotion.md` §6–§15 |
| 0x06 | 0x2285 | species-6 walker (group spawn band 0xD000) | `enemy-spawn-species.md` §7.3, §10 |
| 0x07 | 0x2424 | species-7 walker (group spawn band 0xD000) | `enemy-spawn-species.md` §7.3, §10 |
| 0x08 | 0x197D | player idle/stand | `enemy-core.md` §3.1 |
| 0x09 | 0x19F2 | player jump/rise (VY=0xFD20) | `enemy-core.md` §3.1 |
| 0x0A | 0x1B3B | player fall/descend (VY=0x02E0) | `enemy-core.md` §3.1 |
| 0x0B | 0x1B56 | player death float (VY=0xFF60) | `enemy-core.md` §3.1 |
| 0x0C | 0x1BB2 | **bullet** (flight + 3-hit tile damage) | `enemy-combat-lifecycle.md` §5.1 |
| 0x0D | 0x1CA5 | bullet stuck in a brick | `enemy-combat-lifecycle.md` §5.1, `enemy-core.md` §3.1 |
| 0x0E | 0x1CE0 | destroyed-brick marker (map restore) | `enemy-core.md` §4.10 |
| **0x0F** | **0x1DC6** | **shrunk body** (SHRINK_INIT 0x1D94) | `enemy-combat-lifecycle.md` §6 |
| **0x10** | **0x2CF2** | eyeball launch | `enemy-combat-lifecycle.md` §8.1 |
| 0x11 | 0x1CF2 | **emerge/hatch** (16 frames → state := species) | `enemy-spawn-species.md` §9, `enemy-locomotion.md` §11.1 |
| 0x12 | 0x2C2A | eyeball burst helper (→ state 0x01) | `enemy-combat-lifecycle.md` §8.7 |
| 0x13 | 0x2C81 | eyeball burst helper (→ state 0x14) | `enemy-combat-lifecycle.md` §8.7 |
| 0x14 | 0x2CB8 | eyeball burst helper (→ state 0x01 / 0x13) | `enemy-combat-lifecycle.md` §8.7 |
| 0x15 | 0x2847 | walker variant (state 0x15) | `enemy-core.md` §3.1 |
| **0x16** | **0x2DC1** | eyeball aim at the TIME bar | `enemy-combat-lifecycle.md` §8.2 |
| **0x17** | **0x2E30** | eyeball dash | `enemy-combat-lifecycle.md` §8.4 |
| **0x18** | **0x2E82** | eyeball feeds on the TIME bar | `enemy-combat-lifecycle.md` §8.5 |
| 0x19 | 0x3F01 | contact hazard (can force game over) | `enemy-core.md` §3.1 |
| 0x1A | 0x3F58 | immediately becomes state 0x10 | `enemy-core.md` §3.1 |
| **0x1B** | **0x2EFA** | eyeball homing | `enemy-combat-lifecycle.md` §8.3 |
| 0x1C | 0x2F59 | eyeball homing, mirrored X | `enemy-combat-lifecycle.md` §8.3 |

## Shared-helper map

| routine | address | documented in |
|---|---|---|
| `OBJECT_UPDATE` (12-slot loop) | 0x18E8 | `enemy-core.md` §2.1 |
| `jump_table_dispatch` | 0x058D | `enemy-core.md` §2.2 |
| `physics_and_sat` | 0x0471 | `enemy-core.md` §4.1, `enemy-locomotion.md` §13 |
| integrate Y / write SAT Y | 0x049D / 0x04BB | `enemy-core.md` §4.2, §4.4 |
| integrate X / write SAT X | 0x053D / 0x055B | `enemy-core.md` §4.3, §4.4 |
| animator / shape reload / patterns | 0x057F / 0x0597 / 0x05EB | `enemy-core.md` §4.5, `enemy-locomotion.md` §13.1 |
| map probe | 0x0630 / 0x0646 | `enemy-core.md` §4.6, `enemy-locomotion.md` §4.1, `enemy-combat-lifecycle.md` §4.1 |
| player hit test | 0x066B | `enemy-core.md` §4.7, `enemy-combat-lifecycle.md` §4.3 |
| bullet hit test | 0x069D | `enemy-core.md` §4.7, `enemy-combat-lifecycle.md` §4.2 |
| collect-window test | 0x06FD | `enemy-core.md` §4.7, `enemy-combat-lifecycle.md` §4.4 |
| walk step / gravity + probes | 0x1EF4 | `enemy-core.md` §4.8, `enemy-locomotion.md` §12, `enemy-combat-lifecycle.md` §6.4 |
| despawn | 0x050F | `enemy-core.md` §4.4, `enemy-combat-lifecycle.md` §4.5 |
| deferred map restore | 0x18BD / 0x30B2 | `enemy-core.md` §4.10 |
| spawn scheduler / round-clear check | 0x071D / 0x073C | `enemy-spawn-species.md` §7, `enemy-combat-lifecycle.md` §4.9 |
| slot allocator / object init | 0x07D3 / 0x079C | `enemy-spawn-species.md` §8, `enemy-core.md` §1.1 |
| `SCORE_ADD` | 0x34CF | `enemy-combat-lifecycle.md` §4.7 |
| `TIME_BAR_DRAIN` / divider | 0x149B / 0x1488 | `enemy-combat-lifecycle.md` §4.8 |
| RLE decode / marker scan / entity copy | 0x0B77 / 0x0BB1 / 0x0BE4 | `enemy-spawn-species.md` §3.1–§3.2 |
| `ENTITY_SPAWN` / `ENTITY_PLACE` | 0x0CBD / 0x0D1F | `enemy-spawn-species.md` §3.5, §5.2 |

## Known conflicts and open items (cross-module)

These are the residual `[UNKNOWN]`/`[PARTIAL]` items that span more than one module; each is
also listed in the owning module's gaps section.

1. **Sprite scripts in RAM 0xD200–0xD328.** Every monster's descriptor pointer is a RAM
   address, produced (almost certainly) by the per-round art loader 0x1572 whose `0x15D4`
   descriptor packing is still undecoded — `enemy-spawn-species.md` §13.3, §15 and
   `enemy-locomotion.md` Appendix C.
2. **`0x1D69` reads `(iy+0x17)`**, which is only a live bullet byte at nine of its twelve
   call sites — `enemy-core.md` §9 gap 2.
3. **Player states 0x09 vs 0x0A** differ only in the initial `VY` sign and the direction bit;
   which input selects which is not established — `enemy-core.md` §9 gap 7.
4. **`+0x11` is reused** as species latch, shrink pose selector and map-restore flag —
   `enemy-combat-lifecycle.md` §13 gap 2.
5. **`+0x01` bits 3/5/6 and `+0x02` bit 7** are timers/latches whose owners are the
   lifecycle states — `enemy-core.md` §9 gap 1.
6. **Species 1–4, 6, 7** are `[STATIC]` only: no capture reaches rounds other than 1 —
   `enemy-spawn-species.md` §10, §15.
