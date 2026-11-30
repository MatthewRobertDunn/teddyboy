# Enemy combat lifecycle — damage, shrink, collect, eyeball bug (Teddy Boy, SMS)

Static documentation of the **enemy damage → shrink → collect / timeout → eyeball-bug** state
machine, derived from the ROM itself. One module of the four-part `docs/pseudocode` set
(`enemy-core.md` / `enemy-locomotion.md` / `enemy-spawn-species.md` / **lifecycle**);
start at the index in `docs/pseudocode/README.md`.

* ROM: `Teddy Boy (USA, Europe).sms`, 32 768 B, CRC32 `2728FAA3`, mapped 0x0000–0x7FFF.
* Primary source: `/workspace/analysis/disasm/teddyboy.asm` (z80dasm linear sweep) cross-checked
  byte-for-byte against `/workspace/analysis/disasm/rom.bin`.
* Supporting: `/workspace/analysis/ram_map.json`, `/workspace/analysis/rom_layout.md`,
  `/workspace/analysis/tables.json`, `/workspace/analysis/mechanics.md`.
* Emulator dumps (`/workspace/d_play`, `/workspace/dyn/*`) were used **only** where noted, and
  every such claim is marked `[EMULATOR-CONFIRMED]`. Prior trace summaries were *not* used as
  code truth.

Tag legend

| tag | meaning |
|---|---|
| `[STATIC]` | read directly from the disassembly/ROM bytes; every instruction address cited |
| `[EMULATOR-CONFIRMED]` | a static reading that was additionally checked against a RAM/VRAM dump |
| `[UNKNOWN]` | not resolved statically; explicitly listed in §13 |

Because the ROM has no bank switching, every address below is simultaneously a ROM offset and a
Z80 address; `0xC000–0xDFFF` is RAM. `IX` always points at a 0x30-byte *object record*
(§2), `IY` at a 0x30-byte record of a second array or at the 0x10-byte *spawn-group record*.

---

## 1. Overview

Three independent state machines are documented here.

### 1.1 Damage / shrink (`state 0x0F`, handler `0x1DC6`)

```
walking enemy (any state that calls BULLET_HIT_TEST 0x069D)
   │  bullet record (state 0x0C) overlaps  →  handler jumps to ENEMY_SHOT 0x1D69
   ▼
ENEMY_SHOT 0x1D69  ──►  state := 0x0F, flags := 0, sprite slot cleared,
                        VX := ±2.0, facing copied, 0xC02A := 0x0400
   ▼
SHRINK_INIT 0x1D94 (first frame only: +0x01 bit0 == 0)
   phase timer +0x16 := 4, bounce timer +0x1D := 120, score += table[1],
   collision box := (+0x1A,+0x1B,+0x1C,+0x1E) = (1,0,9,6)   [0x1DB1-0x1DB9],
   VY := 0xFD80 (−2.5 px/f), descriptor := 0x2016, pose := +0x11−1
   ▼
SHRINK_UPDATE 0x1DC6 (every frame)
   ├─ COLLECT_WINDOW_TEST 0x06FD says "player is touching"  ──► SHRINK_COLLECT 0x1E84
   ├─ +0x1D expires (120 f) → +0x1D := 240, +0x16−−
   │      └─ +0x16 == 0  ───────────────────────────────────► SHRINK_TIMEOUT 0x1EC4
   └─ otherwise SHRINK_PHYSICS 0x1DE5 → SHARED_PHYSICS 0x1EF4 → bounce/wall logic
```

### 1.2 Collect vs timeout (the only two exits from `state 0x0F`)

| exit | handler | state after | HUD TIME bar | score | counters | object |
|---|---|---|---|---|---|---|
| **collect** (player touches shrunk enemy) | `0x1E84` | — (despawns) | **refilled**: `0xC030 := 0x32`, `0xC031++` | `+= table[0xC031+6]` | `0xC041++`, `0xC042 := 0x1E`, group count++ | `DESPAWN 0x050F` |
| **timeout** (≈ 4×120 = 480 f untouched) | `0x1EC4` | **`0x10`** (eyeball spawn) | untouched | none | `0xC047++`, `0xC048++`, group count++ | stays alive, morphs |

### 1.3 Eyeball bug (`0x10 → 0x16 → 0x1B → 0x17 → 0x18 → despawn`)

```
0x10 EYEBALL_SPAWN   0x2CF2   flies off the shrunk body for +0x16 frames, then → 0x16
0x16 EYEBALL_AIM     0x2DC1   locks on to the tip of the HUD TIME bar, computes
                              an integer velocity (vx = ±2, vy = 2·|dy|/|dx|),
                              +0x16 := |dx|/2, then → 0x1B (or 0x1C if vx < 0)
0x1B EYEBALL_HOMING  0x2EFA   per-frame re-aim, switches to → 0x17 when the
                              X and Y distance are equal (aligned)
0x1C (mirror of 0x1B) 0x2F59  same, negative X
0x17 EYEBALL_DASH    0x2E30   flies straight for +0x16 frames → 0x18
0x18 EYEBALL_FEED    0x2E82   every 10 frames ( +0x1D ) calls TIME_BAR_DRAIN 0x149B,
                              i.e. **it eats the HUD TIME bar**; when +0x16 life
                              expires → EYEBALL_DESPAWN 0x2EBB
0x2EBB               despawn: 0xC047−−, 0xC041++, DESPAWN 0x050F
```

---

## 2. Object model

### 2.1 The record array

`OBJECT_UPDATE` (`0x18E8`) walks **12 records** starting at `0xC200`, stride **0x30**:

```
0x18E8  ld ix,0xC200
0x18EC  ld b,0x0C
0x18EE  ld a,(ix+0x00) ; and 0x3F ; jr z,next   ; state 0 = free slot
0x18F5  dec a
0x18F7  ld hl,0x1945   ; OBJ_JUMPTABLE
0x18FA  call 0x058D    ; generic table jump:  HL += 2*(state-1) ; jp (HL)
0x18FD  call 0x0471    ; per-object: apply 0xC027/0xC028/0xC02A, build sprites
0x1901  add ix,0x30 ; djnz 0x18EE
```
`[STATIC]`

Record `k` = `0xC200 + 0x30*k`, `k = 0…11`. `k = 0` is the **player** (round load does
`ld a,8 / ld (0xC200),a` at `0x0E7C`, and `ld a,0x8E / ld (0xC210),a` at `0x0E85`
sets the player's sprite-slot byte, §2.3). Records 1…11 are enemies / bullets / effects.

`0xC230` and `0xC290` are **not** separate arrays — they are slots 1 and 3 of this same
12×0x30 array. The constants appear in the code because the two scanners start there:
the bullet-hit test `0x069D` starts at slot 1 (`ld iy,0xC230 / ld b,3`, so slots 1–3 = the
three bullets) and the spawn allocator `0x07D3` starts at slot 3 and *advances before
testing* (`ld iy,0xC290 / add iy,0x30`), so the first monster slot it can hand out is slot 4
(`0xC2C0`). Slot assignment therefore is: 0 = player, 1–3 = bullets, 4–11 = monsters
`[STATIC 0x069D, 0x07CC/0x07D3, 0x18BD]`.

### 2.2 Record fields (verified from every `(ix+n)` access in the lifecycle code)

| off | name | meaning | evidence |
|---|---|---|---|
| +0x00 | `TYPE` | dispatch index; `& 0x3F`; 0 = free | `0x18F1` |
| +0x01 | `FLAGS` | bit0 = *initialised* (init runs while clear), bit1…bit6 object specific, bit4 = "touched while shrunk" | `0x1DC6`, `0x0698` |
| +0x02 | `ANIM` | animation/sub-state selector; bit2 = "reload descriptor", low 2 bits = anim branch | `0x057F`–`0x0596` |
| +0x03 | `ANIM_N` | animation frame count (index into the anim table) | `0x05EE`, `0x05CF` |
| +0x04 | `ANIM_F` | animation frame counter | `0x05F4`, `0x05AF` |
| +0x05/+0x06 | `ANIM_TICK` / `ANIM_RELOAD` | frame delay counter / reload value | `0x061C`–`0x0626` |
| +0x07 | `POSE` | anim pose selector (added to the pattern address) | `0x05EB` |
| +0x08/+0x09 | `X` (16-bit) | X position, 8.8 fixed point; +0x09 = integer pixel | `0x053D`, `0x055B` |
| +0x0A/+0x0B | `Y` (16-bit) | Y position, 8.8 fixed point; +0x0B = integer pixel | `0x049D`–`0x04B8` |
| +0x0C/+0x0D | `DESC_PTR` | pointer to the current sprite-descriptor triple | `0x059B`–`0x05B7` |
| +0x0E/+0x0F | `SPR_COLS` / `SPR_ROWS` | sprite block size in cells (shrunk body and eyeball = 1/1 → 8×8) | `0x05A1`–`0x05A7`, `0x04E2`, `0x04C7` |
| +0x10 | `SLOT` | sprite slot: bit7 = 8×16 flag, bits 1-6 = `slot*2` (player = `0x8E` → slot 7) | `0x0E87`, `0x04BB`, `0x066B` |
| +0x11 | `SPECIES` | species latch written by the spawner (`0x07B8`), promoted into `+0x00` at hatch (`0x1D3C`); the 0x18BD pass also uses `+0x11 != 0` as a "restore map cells" flag | `0x07B8`, `0x1D3C`, `0x18CC`, `0x1D21` |
| +0x12/+0x13 | `VX` (8.8) | X velocity; +0x12 = **high** byte, +0x13 = low byte | `0x1D6F`, `0x1E50` |
| +0x14/+0x15 | `VY` (8.8) | Y velocity; +0x14 = **high** byte, +0x15 = low byte | `0x1D28`, `0x1F16` |
| +0x16 | `TIMER_A` | generic countdown (phase / life / aim frames) | `0x1D33`, `0x2E92` |
| +0x17 | `DIRFLAGS` | bit0 = direction (0 = left, 1 = right); bit1 = "moving"; bit2 = "reverse VY"; bit5 = "no terrain probes"; bit6 = "grounded"; bit7 = "airborne" | `0x1E38`, `0x1F21`, `0x1FC1` |
| +0x18 | `SCRATCH18` | random/derived offset used by AI tables | `0x2B04` |
| +0x19 | `TARGET_X` | eyeball target X (`0x2DD9`/`0x2ED1`) and the 0x12/0x13/0x14 helper countdown; the walker uses the same byte as `TAKEOFF_Y` (`0x2115`) | `0x2E5E`, `0x2115` |
| +0x1A | `BOX_L` | map-probe X offset (left edge); shrink body = **1** (`0x1DB1`), hatch = 5 (`0x1D53`) | `0x1F93`, `0x1DB1` |
| +0x1B | `BOX_U` | map-probe Y offset (up); shrink body = 0 (`0x1DAD`) | `0x06BC`, `0x1DAD` |
| +0x1C | `BOX_D` | map-probe Y offset (down) / collision height; shrink body = **9** (`0x1DB5`), hatch = 0x0F (`0x1D4F`) | `0x067F`, `0x1DB5` |
| +0x1D | `TIMER_B` | second countdown (bounce / nibble period) | `0x1DD5`, `0x2E8E` |
| +0x1E | `BOX_R` | map-probe X offset (right edge); shrink body = **6** (`0x1DB9`), hatch = 0x0A (`0x1D57`) | `0x1F9E`, `0x1DB9` |
| +0x1F | `SPAWN_REC` | spawn entity-record index (written `0x07A2`); `<<4` → group record at `0xCB83 + 16*g` | `0x1EA3`, `0x22A7` |
| +0x20 | `SPAWN_BATCH` | copies in this spawn batch (written `0x07A7`) | `0x22A3`, `0x2326` |
| +0x21 | `BODY_ROW_SEL` | 0 → rising-probe body row 9, non-zero → 0; set to 1 by SHRINK_INIT `0x1DA9`, cleared by `0x050F`/`0x0520` | `0x1FCC`, `0x1DA9`, `0x2AF1` |

### 2.3 Sprite slot encoding

`+0x10` is **not** a plain slot number. `0x0E85` writes `0x8E` for the player, and the sprite
code normalises it two ways:

```
Y      of slot s : 0xC600 + ((+0x10 & 0x7E) >> 1)      ; 0x04BB: and 0x7E / rrca
X,pat  of slot s : 0xC680 + 2*s  = 0xC680 + (+0x10 & 0x7E)
```
so bit7 is a spare flag, bit0 is unused and bits 1-6 hold `slot*2`. `[STATIC]`

### 2.4 Global RAM touched by this module

| addr | name | meaning |
|---|---|---|
| `0xC016` | `GAME_STATE` | low nibble = 0-based index into table `0x00C5`; `0x82` = round card, `0x83` = play, `4` = round clear, `5` = player death, `0x86` = game-over screen |
| `0xC020/0xC021` | `SCROLL_DX/SCROLL_DY` | per-frame scroll deltas, consumed and zeroed by `0x0434` |
| `0xC022/0xC023` | `HSCROLL/VSCROLL` | world scroll accumulators = VDP registers 8/9 (`0x0464`) |
| `0xC025` | `SPRITE_Y_BIAS` | `-(0xC023) - 0x20`, added to every sprite Y |
| `0xC027` | `MOVEFLAGS` | per-object render/move flags for this frame: bit6 = screen-space (SAT uses the raw coordinate) **and** skip integration, bit4 = integrate anyway, bit7 = enable the off-screen despawn test |
| `0xC028/0xC029` | `DX_FRAME` | X delta applied by `0x053D` (alias `VX_FRAME` in older notes) |
| `0xC02A/0xC02B` | `DY_FRAME` | Y delta applied by `0x049D` (alias `VY_FRAME` in older notes) |
| `0xC030` | `TIME_COARSE` | round timer, coarse unit; set to `0x32` (50) at round load (`0x1E90`) and on **collect** |
| `0xC031` | `REFILL_COUNT` | incremented on every collect (`0x1E93`); also the collect-score index |
| `0xC037` | `TIME_DIVIDER` | 16-bit divider for the normal TIME drain (init `0x80`, `0x1481`) |
| `0xC041` | `SPAWN_BUDGET` | remaining spawns / enemies resolved: `dec` per spawned monster (`0x0792`), `inc` on collect (`0x1E87`) and on eyeball despawn (`0x2EC2`); the spawn scheduler checks it against the batch size at `0x076C` |
| `0xC042` | `SPAWN_TICK` | frames to the next spawn tick; `dec` at `0x0720`, reload `0x28` (`0x0722`), `0x1E` on collect (`0x1E8B`) |
| `0xC044/0xC045` | `TIME_BAR_PTR` | pointer to the current TIME-bar level byte (`0x147E`) |
| `0xC046` | `BONUS_FLAG` | set when the round is over but the bonus tally must run (`0x075A`) |
| `0xC047` | `EYEBALLS_ALIVE` | eyeballs alive (`++` at `0x1ECC`, `−−` at `0x2EBE`) |
| `0xC048` | `EYEBALL_SPAWNS` | eyeball spawn counter (`++` at `0x1ED1`), drives eyeball life (`0x2EE1`) |
| `0xC080` | `SFX` | sound-effect request byte |
| `0xC081` | `SFX_ARG` | sound-effect argument (refill count) |

---

## 3. Dispatch table (OBJ_JUMPTABLE, `0x1945`)

28 little-endian words, index = `state − 1`. `[STATIC]` (decoded from the ROM bytes; the linear
disassembler decodes this range as garbage because it is data).

| state | handler | role (this document) |
|---|---|---|
| 0x01 | `0x28BE` | walker AI (calls PLAYER_HIT/BULLET_HIT) |
| 0x02 | `0x2367` | walker AI (random jump) |
| 0x03 | `0x2198` | walker AI |
| 0x04 | `0x25A2` | walker AI |
| 0x05 | `0x2020` | walker AI |
| 0x06 | `0x2285` | walker AI (group counter) |
| 0x07 | `0x2424` | walker AI |
| 0x08 | `0x197D` | **player** idle/stand (X=0x78, Y=0x56) |
| 0x09 | `0x19F2` | player jump/rise (VY=0xFD20) |
| 0x0A | `0x1B3B` | player fall/descend (VY=0x02E0) |
| 0x0B | `0x1B56` | player **death float** (VY=0xFF60, despawns at the bottom) |
| 0x0C | `0x1BB2` | **bullet** (damages tiles / walls) |
| 0x0D | `0x1CA5` | block-break / debris |
| 0x0E | `0x1CE0` | debris |
| **0x0F** | **`0x1DC6`** | **shrunk enemy (shrink animation)** |
| **0x10** | **`0x2CF2`** | **eyeball: spawn/launch** |
| 0x11 | `0x1CF2` | **emerge/hatch** (16 frames, then state := species) |
| 0x12 | `0x2C2A` | eyeball helper (aim, uses `0x3172`) |
| 0x13 | `0x2C81` | eyeball helper |
| 0x14 | `0x2CB8` | eyeball helper |
| 0x15 | `0x2847` | walker AI with group counting |
| **0x16** | **`0x2DC1`** | **eyeball: aim at the TIME bar** |
| **0x17** | **`0x2E30`** | **eyeball: straight dash** |
| **0x18** | **`0x2E82`** | **eyeball: feed on the TIME bar** |
| 0x19 | `0x3F01` | (score/round-clear helper; outside this module) |
| 0x1A | `0x3F58` | (score/round-clear helper; outside this module) |
| **0x1B** | **`0x2EFA`** | **eyeball: homing** |
| 0x1C | `0x2F59` | eyeball: homing, negative X |

---

## 4. Shared helper routines

### 4.1 `MAP_PROBE 0x0646` — the collision primitive

`[STATIC]` — in `DE` = (y, x) pixel, `BC` = (y_offset, x_offset).
Returns **`HL` = `0xC800 + 32*row`** (start of that map row) and **`E` = column** (0…31);
callers therefore read `(HL)` = map byte `[row][0]` and use `E` when they need the column.

```
col  = (((DE.lo + c) & 0xFF) >> 3) & 0x1F          ; 0x0647-0x064F
y    = DE.hi + b                                    ; 0x0650-0x0651
if y >= 0xE0:                                       ; 0x0652-0x065D
    y += (0xE0 if b < 0 else 0x20)                  ; vertical torus wrap (mod 224)
row  = (y & 0xF8) >> 3                              ; 0x065F-0x0665
HL   = 0xC800 + 32*row                              ; 0x0666-0x0668
```
A map byte is **solid** when `bit 7` is set (`0x80…0x83`); `0x84+` is not solid
(`0x1C1E cp 0x83 / ret nc`). `[STATIC]`, consistent with `rom_layout.md`.

### 4.2 `BULLET_HIT_TEST 0x069D` — enemy ↔ bullet overlap

`[STATIC]` — called by every enemy AI handler **before** its own movement. Scans the three
bullet slots (`0xC230`, `0xC260`, `0xC290`) for `state == 0x0C` and returns **`B != 0` when a
bullet overlaps this object, `B = 0` when none does** (the value returned on a hit is the
remaining loop count 3/2/1; the loop only leaves B = 0 when it runs out):

```
0x069D  iy = 0xC230 ; b = 3 ; de = 0x30
loop:   if (iy+0x00) != 0x0C: next
        dx = (iy+0x09) - (ix+0x09)              ; 0x06AD-0x06B3
        if dx < 0 or dx >= 8: next              ; bullet X must be 0..7 px right of the object
        y1 = (ix+0x0B) + (ix+0x1B) + 4          ; 0x06B9-0x06C2
        y2 = (iy+0x0B)                          ; bullet Y
        wrap both into 0x00..0xDF (add 0x40 / 0x20 when >= 0xC0)   ; 0x06C6-0x06D6
        if y2 + 6 < y1: next                    ; 0x06D7-0x06DB
        if y1 + (ix+0x1C) - (ix+0x1B) - 4 < y2 - 5: next           ; 0x06DD-0x06E8
        hit: (iy+0x00) := 0x0E ; res 0,(iy+0x01) ; SFX 0x8A ; ret (B = 3/2/1 != 0)
```
Every caller tests it the same way — `call 0x069D / ld a,b / or a / jp nz,0x1D69` — so
`B != 0` means "I was hit". The bullet record itself is not removed here; the enemy handler's
jump to `ENEMY_SHOT 0x1D69` turns *the enemy* into the shrunk body and `0x0523` blanks its
old sprite block.

### 4.3 `PLAYER_HIT_TEST 0x066B` — enemy ↔ player contact (kills the player)

`[STATIC]`. Uses the **sprite shadow table**, not the record, for the player's position:

```
0x066B  L = (ix+0x10)                        ; 0x8E for the player → 0xC68E = player X byte
        A = (0xC68E)
        if A < 0x73 or A >= 0x7D: return     ; player X must be 0x73..0x7C (115..124)
        L = (ix+0x10) & 0x7F >> 1            ; slot
        A = (0xC600 + slot)                  ; player sprite Y (0x56 = 86 standing)
        if A >= 0x63: return                 ; player must be higher than 99
        A += (ix+0x1C)                       ; enemy's collision height
        if A < 0x5F: return                  ; vertical overlap test
        if (ix+0x00) == 0x0F:                ; *** SHRUNK ENEMY EXCLUSION ***
            set 4,(ix+0x01) ; return         ; 0x0698 — flags "touched while shrunk", no kill
        GAME_STATE := 5 ; SFX 0x8D ; return  ; 0x068D-0x0694 → player death
```
* Only the **player's own record** (`ix = 0xC200`) ever reaches the kill branch; the
  `state == 0x0F` branch at `0x0686` exists so that a *shrunk* body reported by this test is
  flagged (`+0x01` bit4) instead of killing the player.
* Callers: `0x202F 0x21B0 0x22A0 0x2376 0x243F 0x25B9 0x2856 0x28C5 0x2C31 0x2C81 0x2CB8 0x3F14`
  — i.e. every enemy AI handler plus the eyeball helpers. The shrink handler `0x1DC6` does **not**
  call it: a shrunk body can never kill you.

### 4.4 `COLLECT_WINDOW_TEST 0x06FD` — player ↔ shrunk-enemy overlap

`[STATIC]`, called only from `0x1DCD`. Returns **`B = 0` when the player is touching**, else 1:

```
b = 1
A = (0xC680 + 2*slot)               ; shrunk body's own sprite X   (0x06FF-0x0704)
if A < 0x75 or A >= 0x83: return    ; X must be 0x75..0x82         (0x0705-0x070A)
A = (0xC600 + slot)                 ; shrunk body's own sprite Y   (0x070B-0x070F)
if A >= 0x6E: return                ; Y must be < 0x6E             (0x0710-0x0712)
A += (ix+0x1C)                      ; +0x1C = 9 for the shrink body
if A < 0x5A: return                 ; Y+0x1C >= 0x5A               (0x0713-0x0719)
b = 0                               ; touching
```

### 4.5 `DESPAWN 0x050F` — universal object kill

`[STATIC]`:
```
0x050F  (ix+0x0B) := 0xE0        ; park the sprite off-screen
        (ix+0x00) := 0          ; free the record
        (ix+0x01) := 0
        (ix+0x08) := 0
        (ix+0x0A) := 0
        (ix+0x21) := 0
        then blank the sprite block:  (ix+0x0F) rows × (ix+0x0E) consecutive Y bytes
        starting at 0xC600 + slot, row pitch 0x20 (0x0523-0x053C)
```

### 4.6 `SPRITE_BUILD 0x057F` / `0x05EB` — descriptor → shadow SAT

`[STATIC]`. Called from `0x0471` for every live object every frame.
* `+0x02` bit2 → reload the descriptor: `+0x0E := (HL)`, `+0x0F := (HL+1)`, `+0x03 := (HL+2)`,
  `+0x04 := 0`, `+0x0C/+0x0D := HL+3` (`0x0597`–`0x05B7`), then `set 0,(ix+0x01)` (mark initialised).
* `+0x02 & 3` selects an animation branch through the word table `0x062A`
  (`0x05C7` = "frame −1", `0x05D6` = "frame +1"), driven by `+0x05`/`+0x06`.
* `0x05EB`: `E := +0x07`, `L := +0x03`, `C := +0x04 + f(+0x03)`, then
  `f(+0x0E,+0x0F)` and a second `f()` combine to give `HL = base pattern address`;
  `HL += (+0x0C,+0x0D)`; then the loop `0x0614` copies `B` bytes with stride 2 into
  `0xC681 + 2*slot`, i.e. the **pattern column of the shadow SAT**.
* `f()` = `0x03E1`: an 8×8→16-bit multiply, `HL := L * E` (8-step `add hl,hl` / conditional
  `add hl,de`; `0x03E1`–`0x03ED`). `0x03EE` is the companion 17-step restoring divide,
  `HL := HL / E` (`0x03EE`–`0x0401`).

### 4.7 `SCORE_ADD 0x34CF`

`[STATIC]`: `A := (0xC016); if A == 0x82: return` (no score on the round card), and
`L == 0` also returns without adding anything (`0x34E4 or a / ret z`), so table index 0 is
unused.
`BC := 0xC010` (`0xC013` in 2P, selected by `0xC001` bit0), `DE := 0x355C` (point table),
`HL := 0x355C + 3*L`; then three `add a,(hl) / daa` steps — a 3-byte BCD add into the score
accumulator. Carry out sets `0xC001` bit1 (extra-life request) and writes `0x99` into `0xC00A`.
The point table is 3 BCD bytes per entry; the lifecycle uses index **1** (shot) and index
**`0xC031 + 6`** (collect). `[STATIC]`

### 4.8 `TIME_BAR_DRAIN 0x149B` and its divider

`[STATIC]`:
```
0x1492  if (0xC046) != 0: return                ; bonus tally running
0x1497  call 0x1488                             ; divider: dec 16-bit 0xC037,
                                                ; reload 0x80 when it hits 0; return NZ if not expired
0x149B  HL := (0xC044)                          ; current bar level byte
        dec (HL)                                ; one pixel of TIME consumed
        if (HL) < 0x71: SFX 0x94                ; 0x14A3-0x14AB  (bar low warning)
        if ((HL) & 7) != 0: return              ; only every 8th pixel…
        if L == 0x82: → 0x14C7 (round-clear check 0x073C; if it reports "over" → GAME_STATE := 5)
        SFX 0x94
        hide that bar sprite: (0xFF80 + bar_ptr) with its low byte halved := 0xE0
                                                    ; 0x14B7-0x14BE
        (0xC044) -= 2                           ; 0x14C1-0x14C3  rewind the bar pointer
```
So one TIME pixel = `0x80` frames normally, and **the eyeball calls `0x149B` directly**
(§8.5), bypassing `0x1488`, once every 10 frames.

### 4.9 `SPAWN_SCHEDULER / ROUND_CLEAR_CHECK 0x071D`

`[STATIC]`: `0xC042−−`; when it reaches 0 → `0xC042 := 0x28`; walk the spawn list at `0xCB82`
(0x10-byte records) and test each record's `+8` done flag at `0xCB8A`; if any is still 0 the
round is not clear. If it is clear and `0xC047 == 0` (no eyeballs alive) set
`GAME_STATE := 4` (round clear, `0x0752`), otherwise set `0xC046 := 1` (bonus tally,
`0x0758`). The `0x076D` budget check belongs to the **spawn scheduler** (§4.9 is the
round-clear check; `enemy-spawn-species.md` §7 has the scheduler).

---

## 5. Shot detection and the transition into the shrink state

### 5.1 The bullet (`state 0x0C`, handler `0x1BB2`)

`[STATIC]`
```
0x1BB2  if (+0x01 bit0) == 0:                       ; INIT
            0xC027 := 0x20 ; set 2,(ix+0x02)
            +0x0C/+0x0D := 0x1939        ; descriptor (0x1BC1/0x1BC5)
            y := 0x62 + (0xC023)         ; vscroll  (0x1BC9-0x1BCF)
            if carry or y >= 0xE0: y += 0x20          ; 0x1BD0-0x1BD6
            +0x0B := y
            x := 0x7C − (0xC022)         ; camera X  (0x1BDB-0x1BDE)
            +0x09 := x
            +0x07 := 0 ; SFX 0x86 ; return
        else:                                          ; FLIGHT
            0xC027 := 0x84
            c := 2 ; if (+0x17 bit1): c := 5           ; +0x17 bit1 set = moving RIGHT
            d := +0x0B ; e := +0x09
            call MAP_PROBE (b=3, c)                    ; 0x1C01
            if (HL) bit7 == 0:                         ; not solid
                if (+0x17 bit1): (0xC028) := 0x0500    ; vx = +5.0
                else:            (0xC028) := 0xFB00    ; vx = −5.0
                return
            ; --- solid cell hit ---
            +0x00 := 0x0D ; +0x01 := 0 ; SFX 0x87      ; 0x1C08-0x1C12
            if GAME_STATE == 0x86 (demo): jp 0x1C6C
            call 0x1C1E                                ; tile damage (below)
0x1C1E  if (HL) >= 0x83: return                        ; only 0x80..0x82 are breakable
        a = (HL) − 0x80 ; if carry: return
        if a != 0:                                         ; 0x1C26-0x1C36
            repeat a times: HL = (HL − 0xC820 < 0) ? HL + 0xCB80 − 0xC800 : HL + 0xC800 − 0xC820
        ; HL now = 0xC800 + (map byte − 0x80)*0x20  → the per-tile hit counter block
0x1C38  SFX 0x88
        inc (HL) ; if (HL) < 3: return                  ; 1st/2nd hit
        (HL) := 0 ; +0x00 := 0x0E ; SFX 0x8E            ; 3rd hit: tile destroyed
        +0x12/+0x13 := DE  (x-velocity from the probe)
        inc (ix+0x11)                                   ; "tile destroyed" counter
```
`[STATIC]`; the "3 hits per tile" rule and the hit-counter block at `map_ptr + 0x400` match
`rom_layout.md` and the repo-root `README.md`. For `0x81`/`0x82` the counter base is walked 1/2 map rows
upwards first (0x1C26–0x1C36, `-0x20` with a `+0x360` wrap), so strictly it is
`(cell - (byte-0x80)*0x20) + 0x400`.

### 5.2 `ENEMY_SHOT 0x1D69` — the transition every enemy shares

Jumped to (never called) from the AI handlers. All twelve sites: `0x202C 0x222E 0x233C
0x2373 0x254D 0x255E 0x25B2 0x299C 0x29F5 0x2BC1 0x2BEB 0x2C39`. Nine are
`call 0x069D ; ld a,b ; or a ; jp nz,0x1D69` (bullet hit). Three are not bullet-driven and
therefore reach `0x1D69` with `IY` *not* pointing at a bullet: `0x233C` and `0x2BEB` are
unconditional (`jp 0x1D69`), and `0x222E`/`0x254D` jump on their own counters
(`0x222E`: `+0x16 == 8`; `0x254D`: the species-7 `0xD000` band loop with `b == 0`). The
`(iy+0x17)` read at `0x1D7A` is only meaningful at the nine bullet sites.

`[STATIC]`
```
0x1D69  (0xC02A) := 0x0400          ; DY_FRAME = +4.0  → the corpse pops *up*? no: see note
        (0xC028) := 0x0400          ; DX_FRAME = +4.0
        +0x00 := 0x0F               ; *** state := SHRINK ***
        +0x01 := 0x00               ; clear flags → the shrink INIT will run next frame
        a := (iy+0x17) >> 1 & 1     ; facing of the *bullet* (iy = 0xC230 record)
        de := (a ? 0x0200 : 0xFE00) ; vx = +2.0 or −2.0
        a := a | 0x80
        +0x17 := a                  ; direction bit + "airborne" bit7
        +0x12/+0x13 := DE           ; VX = ±2.0
        return
```
Note: `0xC02A`/`0xC028` are the *frame* delta globals and are re-cleared at the end of
`0x0471` (`0x048B-0x0491`), so the `0x0400` writes only survive for the transition frame.
The `VX` written into `+0x12/+0x13` (±2.0) is what the shrink body actually uses.

### 5.3 Spawn coordinates baked at the fire frame (player / bullet)

Both spawn sites use the same idiom — `ld bc,(0xC022)` loads `B = (0xC023)` (vscroll) and
`C = (0xC022)` (camera X):

```
player   0x1B7C  +0x0B := 0x56 + (0xC023)   ; player standing Y + vscroll (state 0x0B init)
         0x1B8E  +0x09 := 0x78 − (0xC022)   ; player's locked screen X 120 − camera
bullet   0x1BC9  +0x0B := 0x62 + (0xC023)
         0x1BDB  +0x09 := 0x7C − (0xC022)
```
so the *map-space* Y of a freshly spawned object is fixed at fire time and only the X tracks the
camera. `[STATIC]`

---

## 6. Shrink animation, update and physics (`state 0x0F`)

### 6.1 `SHRINK_INIT 0x1D94` (runs once, while `+0x01` bit0 is clear)

`[STATIC]`
```
0x1D94  +0x16 := 4                    ; phase length: 4 bounces/timeouts
        +0x1D := 0x78                 ; 120-frame sub-timer
        l := 1 ; call SCORE_ADD 0x34CF ; score += table[1]   (the "shot" award)
        +0x00 := 0x0F
        +0x01 := 0
        +0x21 := 1                    ; 0x1DA9
        +0x1B := 0                    ; 0x1DAD  BOX_U = 0
        +0x1A := 1                    ; 0x1DB1  BOX_L = 1
        +0x1C := 9                    ; 0x1DB5  BOX_D = 9
        +0x1E := 6                    ; 0x1DB9  BOX_R = 6
        call SPRITE_CLEAR 0x0523      ; blank the old 2x3 sprite block
        HL := 0xFD80                  ; VY = −2.5 px/frame
        → 0x1D15
0x1D15  +0x02 := 4                    ; anim state
        +0x0C/+0x0D := 0x2016         ; sprite descriptor 0x2016
        +0x07 := (ix+0x11) − 1        ; pose = species−1 (same latch the emerge used)
        +0x14/+0x15 := HL             ; VY = 0xFD80
        +0x13 := 0
        return
```

### 6.2 `SHRINK_UPDATE 0x1DC6` — the per-frame entry

`[STATIC]`
```
0x1DC6  if (+0x01 bit0) == 0: jp SHRINK_INIT
0x1DCD  call COLLECT_WINDOW_TEST 0x06FD
0x1DD0  if B == 0: jp SHRINK_COLLECT 0x1E84     ; player is touching
0x1DD5  +0x1D−−
0x1DD8  if +0x1D != 0: jp SHRINK_PHYSICS 0x1DE5
0x1DDB  +0x1D := 0xF0                            ; 240
0x1DDF  +0x16−−
0x1DE2  if +0x16 == 0: jp SHRINK_TIMEOUT 0x1EC4
        fall through to SHRINK_PHYSICS
```

### 6.3 `SHRINK_PHYSICS 0x1DE5`

`[STATIC]`
```
0x1DE5  call SHARED_PHYSICS 0x1EF4               ; gravity, ground, walls
0x1DE8  b := +0x17
0x1DEB  if (b bit7) != 0: jp 0x1E57              ; still airborne → wall bounce only
        ; --- landed: bounce / decay ---
0x1DEF  v  := (+0x14,+0x15)                      ; VY
        HL := (v >> 1) + (v >> 2)                ; = 0.75 * v      (0x1DF5-0x1DFE)
        if HL.hi != 0 or (HL.lo bit7) != 0: jp 0x1E2C   ; |0.75 v| >= 0x80 → bounce
        ; --- velocity too small: settle ---
0x1E07  probe the map at (X+4, Y−2)              ; 0x0646 with bc = 0xFE04 (b=0xFE, c=4)
        +0x12 := 0 ; +0x13 := 0                  ; VX := 0
        if solid: +0x12 := (b & 1)*2 − 1         ; ±1 px/f nudge out of the wall
        HL := 0x0080                             ; bounce impulse 0x80
0x1E2C  DE := HL
        +0x14/+0x15 := −DE                       ; VY := −0.75 v  (or −0x80)
        +0x17 := (b | 0x80) & 0xFD               ; airborne, clear "moving"
0x1E40  vx := (+0x12,+0x13) ; vx := (vx>>1)+(vx>>2)   ; VX := 0.75 vx   (0x1E41-0x1E54)
0x1E57  if (b bit6) == 0: return                 ; not grounded → done
        ; --- grounded: reflect off the wall ---
0x1E5A  HL := −(+0x12,+0x13) ; +0x12/+0x13 := HL ; VX := −VX
        +0x17 := b XOR 1                          ; toggle the facing bit
        return
```
The 8×8 body therefore behaves like a bouncing ball: `VY := −0.75·VY` on every floor contact,
`VX := 0.75·VX` at the same moment and `VX := −VX` when it is pushed into a wall.
`0x1E50` is the label for the "VX decay" step and `0x1E57` for the wall reflection.

### 6.4 `SHARED_PHYSICS 0x1EF4` (used by the shrink body and by the walkers)

`[STATIC]`
```
0x1EF4  (0xC028) := (+0x12,+0x13)                ; hand VX to the renderer
0x1EFD  HL := (+0x14,+0x15) ; c := +0x17         ; VY, flags
0x1F06  or a ; adc HL,0x0030                     ; *** gravity: VY += 0x30 (0.1875 px/f²) ***
0x1F0C  if HL == 0: set 1,c                      ; 0x1F10
        if carry:  set 1,c                       ; sign bit of the result
0x1F12  if (c bit1) == 0: jp 0x1F1B
0x1F16  if HL.hi >= 0x05: jp 0x1F21               ; clamp |VY| < 5.0
0x1F1B  +0x14/+0x15 := HL                        ; store VY
0x1F21  res 6,c ; +0x17 := c ; (0xC02A) := HL    ; clear "grounded"
0x1F29  if (c bit5) != 0: return                 ; "no terrain probes" flag
0x1F2C  d := +0x0B ; e := +0x09                  ; object Y, X
0x1F33  if (c bit1) == 0: jp 0x1FCC              ; not moving → horizontal wall probe
        ; --- moving: 4 corner probes around the body ---
0x1F38  a := +0x1C + d ; probe (x, a)            ; 0x0646 with c = +0x1A
0x1F45  if solid: jp 0x1F7E                      ; ceiling hit → VY := 0
0x1F4B  probe (x, a) with c = +0x1E              ; 0x0646
0x1F51  if solid: jp 0x1F7E
0x1F55  probe (x+8, a) with c = +0x1E
0x1F5D  if solid: jp 0x1F6D
0x1F61  probe (x+8, a) with c = +0x1A
0x1F69  if not solid: jp 0x1F89                  ; free → ground scan
0x1F6D  a := d+1 ; cpl ; and 7 ; HL := (0xC02A) ; inc H
        if H >= a: jp 0x1F89                     ; don't push into the wall
0x1F7B  H := a ; 0x1F80: HL.lo := 0 ; (0xC02A) := HL ; res 7,(ix+0x17)
0x1F89  ; --- ground scan: probe downwards ---
        b := 9 ; if (+0x0F) == 1: b := 8          ; rows to scan
        c := (+0x1A) − 2 ; if (+0x17 bit0): c := (+0x1E) + 2
        call 0x0646
0x1FA6  loop b times:  if (HL) bit7 != 0 → 0x1FC1 (grounded)
                       a += 8 ; HL += 0x20 (next map row, torus-wrapped)
0x1FC1  set 6,(ix+0x17) ; (0xC028) := 0 ; return ; *** grounded, stop horizontal motion ***
0x1FCC  ; --- not moving: horizontal wall probe ---
        b := 9 ; if (+0x21) != 0: b := 0
        probe with c := (+0x1A) ; if solid → 0x1FEF
        probe with c := (+0x1E) ; if not solid → 0x1F89
0x1FEF  HL := (0xC02A) ; DE := 0 ; (0xC02A) := 0
0x1FFA  HL := HL − DE (sign-extended) → VY := −VY
0x2001  if (+0x17 bit2): HL := 0                  ; "reverse VY" flag → kill VY
0x2008  +0x14/+0x15 := HL
0x200E  +0x17 := a XOR 2                          ; toggle the horizontal-bounce flag
        → 0x1F89
```
For the shrink body the collision box comes from its own `+0x1A/+0x1B/+0x1C/+0x1E`
= `(1, 0, 9, 6)` (set by SHRINK_INIT at `0x1DAD`–`0x1DB9`; the `(5,0,15,10)` set belongs to
the *hatch* code at `0x1D4B`–`0x1D57`, not to the shrink body), and because its descriptor
`0x2016` gives `+0x0F = 1` (one sprite row) the ground scan runs **8** rows
(`0x1F8C dec a / 0x1F92 dec b`).

### 6.5 Integration into the world (applies to the shrink body and the eyeballs alike)

`[STATIC]` — the position update is *not* in the handlers, it is in the shared renderer
`0x0471 → 0x049D/0x053D`, driven by the velocity globals:

```
0x049D  Y16 += (0xC02A)                     ; (ix+0x0A/+0x0B)
        if Y16.hi >= 0xE0:                  ; torus wrap mod 224
            Y16.hi += (0x20 if (0xC02A) bit7 clear else 0xE0)
0x053D  X16 += (0xC028)                     ; (ix+0x08/+0x09)
        if (0xC027) bit7 and (0xC022) + X16.hi + 5 < 0x0A: jp DESPAWN
0x04BB  sprite Y = Y16.hi + (0xC025)        ; per row, stride 8, (ix+0x0F) rows
0x055B  sprite X = X16.hi + (0xC022)        ; per column, stride 2, (ix+0x0E) columns
0x0488  (0xC02A) := 0 ; (0xC028) := 0 ; (0xC027) := 0     ; consumed
```

---

## 7. Player collect vs non-collect timeout

### 7.1 `SHRINK_COLLECT 0x1E84`

`[STATIC]`
```
0x1E84  (0xC041)++                        ; resolved-enemy counter
0x1E88  (0xC042) := 0x1E                  ; 30
0x1E8D  (0xC030) := 0x32                  ; *** HUD/round timer refilled to 50 ***
0x1E92  (0xC031)++                        ; refill counter → also the score index
0x1E94  SFX := 0x89
0x1E99  (0xC081) := (0xC031)              ; SFX argument
0x1E9D  l := (0xC031) + 6 ; call SCORE_ADD ; score += table[0xC031+6]
0x1EA3  HL := 0xCB83 + 16*(+0x1F)          ; this object's spawn-group record
0x1EB1  (HL)++                            ; collected count
        if (HL) == (HL+6):                ; reached the group requirement
            (HL+7) := 1                   ; group complete flag
0x1EBC  (0xC027) := 0x40
0x1EC1  jp DESPAWN 0x050F
```
`+0x1F` is shifted left 4 times (`add a,a` ×4, `0x1EA6`–`0x1EAA`) so the group stride is 16 bytes.
Score ladder: `0xC031` = 0,1,2,… gives table indices 6,7,8,… → BCD `200,20,40,60,100,200`
(`0x355C+3*6 = 00 02 00`, `+3*7 = 20 00 00`, …) — i.e. the first collect in a round is worth
200, later ones less. `[STATIC]` (values read from ROM; the *displayed* score is the BCD value
scaled by the HUD, see §13).

### 7.2 `SHRINK_TIMEOUT 0x1EC4`

`[STATIC]`
```
0x1EC4  +0x00 := 0x10                     ; *** state := EYEBALL_SPAWN ***
0x1EC8  +0x01 := 0
0x1ECC  (0xC047)++                        ; one more eyeball alive
0x1ED1  (0xC048)++                        ; eyeball spawn counter
0x1ED2  HL := 0xCB83 + 16*(+0x1F)
        (HL)++ ; if (HL) == (HL+6): (HL+7) := 1     ; same group bookkeeping
        return                            ; the object survives as an eyeball
```
No score, no TIME refill, no despawn. Phase timing `[STATIC]`: `+0x16` starts at 4 and is
decremented only when `+0x1D` expires; the first expiry uses the 120-frame value written at
`0x1D98` and every later one reloads 0xF0 = 240 (`0x1DDB`). So 3 full 240-frame periods plus
one 120-frame period pass before `+0x16` reaches 0: **120 + 3·240 = 840 frames ≈ 14 s**
untouched, then `0x1EC4` runs.

---

## 8. Eyeball bug chain

All five eyeball handlers are driven by the same renderer/physics as the enemies; the ones that
move write `(0xC028)` (X velocity) and `(0xC02A)` (Y velocity) directly.

### 8.1 `0x10 EYEBALL_SPAWN 0x2CF2`

`[STATIC]`
```
0x2CF2  (0xC027) := 0x50
0x2CF7  if (+0x01 bit0) == 0: jp 0x2D20          ; INIT
        ; --- launched ---
0x2CFE  +0x16−−
0x2D01  if +0x16 == 0: → 0x2D17: +0x00 := 0x16 ; +0x01 := 0 ; return   ; → AIM
0x2D04  (0xC028) := (+0x12,+0x13)
0x2D0D  (0xC02A) := (+0x14,+0x15)
        return
0x2D20  SFX 0x8C
        +0x05/+0x06 := 5                         ; anim tick
        +0x0C/+0x0D := 0x2DBC                    ; sprite descriptor
        +0x07 := 0 ; +0x02 := 5
        ; --- capture the corpse's own position from the shadow SAT ---
0x2D3D  c := (0xC680 + 2*slot) ; +0x09 := c       ; X := own sprite X  (X table)
        b := (0xC600 + slot)   ; +0x0B := b        ; Y := own sprite Y  (Y table)
0x2D4E  c := 0x80 − X ; d := 0x80 − Y             ; both axes measured from 0x80
        e := |c| ; d := |d|
0x2D60  if |dy| >= |dx|: jp 0x2D90                ; choose the dominant axis
        ; --- mostly horizontal: 1 unit of X per frame ---
0x2D64  +0x16 := |dx| / 2                         ; launch duration
        +0x12/+0x13 := (+2.0 if dx >= 0 else −2.0)
        +0x14/+0x15 := ±(2·|dy| / |dx|)           ; via the division helper 0x03EE
        return
0x2D90  ; --- mostly vertical ---
        +0x16 := |dy| / 2
        +0x14/+0x15 := (+2.0 if dy >= 0 else −2.0)
        +0x12/+0x13 := ±(2·|dx| / |dy|)
        return
```
`0x03EE` is the long-division helper (`adc a,a / jr c / cp e / sub e` loop, `0x03F4`–`0x03FC`)
used to build the sub-pixel component of the velocity. `0x03E1`/`0x03EE` are shared 8-bit
multiply/divide primitives.

### 8.2 `0x16 EYEBALL_AIM 0x2DC1`

`[STATIC]`
```
0x2DC1  (0xC027) := 0x50
0x2DC6  (0xC02A) := (+0x14,+0x15)
0x2DD0  (0xC028) := (+0x12,+0x13)
        ; --- target: the left end of the HUD TIME bar ---
0x2DD9  DE := (0xC044)                    ; TIME bar pointer
        a := (DE) + 8 ; +0x19 := a         ; target X
        if ((a − X) XOR H) < 0:            ; X sign mismatch → push X one step (±0x20)
            HL := (+0x12,+0x13) ± 0x20 ; store ; c := 1
        ; --- target Y = 0xB0 (the bar row, 176) ---
        a := 0xB0 − Y
        if ((a) XOR H) < 0: HL := ±0x20 ; store
        if c != 0: return                  ; an adjustment happened this frame → stay in 0x16
        ; --- aligned: pick the next state ---
0x2E24  +0x00 := 0x1B                      ; homing (X positive)
        if (HL.hi bit7) != 0: +0x00 := 0x1C ; homing (X negative)
        return
```
So the eyeball targets the **tip of the TIME bar** at `(0xC044)+8, 0xB0` — i.e. it flies at the
HUD, not at the player.

### 8.3 `0x1B EYEBALL_HOMING 0x2EFA` (and its mirror `0x1C` = `0x2F59`)

`[STATIC]`
```
0x2EFA  (0xC027) := 0x50
0x2EFF  e := (+0x19) − X                   ; dx to target
0x2F06  (0xC028) := (+0x12,+0x13)
0x2F0F  h := dx*256/…  via 0x03EE           ; ratio step for X
0x2F14  e := 0xB0 − Y ; (0xC02A) := (+0x14,+0x15)
0x2F23  h := dy step via 0x03EE
0x2F26  if h == d:  → 0x2F50: +0x00 := 0x17 ; +0x01 := 0 ; return   ; aligned → DASH
0x2F2B  if h >= d:  → 0x2F3F: X += 0x20 ; return
0x2F2E  Y += 0x20 ; return
0x2F59  (mirror for negative X)  … ; 0x2F90 same test → 0x2F50
```
`0x1B` re-aims every frame and hands over to `0x17` when the two distance steps become equal.

### 8.4 `0x17 EYEBALL_DASH 0x2E30`

`[STATIC]`
```
0x2E30  (0xC027) := 0x50
0x2E35  if (+0x01 bit0) == 0: jp 0x2E5E          ; INIT (first frame)
0x2E3C  +0x16−−
0x2E3F  if +0x16 == 0: → 0x2E55: +0x00 := 0x18 ; +0x01 := 0 ; return   ; → FEED
0x2E42  (0xC028) := (+0x12,+0x13)
0x2E4B  (0xC02A) := (+0x14,+0x14)                ; *** note: +0x14 twice (high byte) ***
        return
0x2E5E  c := +0x09 ; b := +0x0B
        set 0,(+0x01)
        e := |(+0x19) − X| ; d := |0xB0 − Y|
        if |dy| >= |dx|: jp 0x2D90 else jp 0x2D64   ; same velocity builder as 0x2CF2,
                                                    ; which also sets +0x16 = |d|/2
```
(Byte-verified: `0x2E4E` is `dd 6e 14` = `ld l,(ix+0x14)`, i.e. the Y velocity low byte is
loaded from the *high* byte field. This is an asymmetry in the ROM, documented as-is.)

### 8.5 `0x18 EYEBALL_FEED 0x2E82`

`[STATIC]`
```
0x2E82  (0xC027) := 0x50
0x2E87  if (+0x01 bit0) == 0: jp 0x2ECB          ; INIT
0x2E8E  +0x1D−− ; if != 0: return                ; 10-frame period
0x2E92  +0x16−− ; if == 0: jp EYEBALL_DESPAWN 0x2EBB
0x2E98  +0x1D := 0x0A                            ; reload 10
0x2E9C  if GAME_STATE == 0x86 (game over): jp 0x2EB2
0x2EA3  if (0xC044) == 0x82: return              ; bar already empty
0x2EA9  (0xC028) := 0xFF00                       ; VX = −1.0 (drift left)
0x2EAF  jp TIME_BAR_DRAIN 0x149B                 ; *** eats one TIME pixel ***
0x2EB2  (0xC028) := 0xFF00 ; jp 0x3955           ; game-over-screen bar drain
0x2ECB  ; --- INIT: sit on the TIME bar tip ---
        HL := (0xC044) ; a := (HL) + 8 ; +0x09 := a    ; X := bar tip
        +0x0B := 0xB0                                   ; Y := bar row (176)
        if GAME_STATE == 0x86 (game over): a := 0x10
        else: a := min(0xC048, 8) ; a := ((a+1) >> 1) + 1
        +0x16 := a                                      ; life (2…5 ticks)
        +0x1D := 0x0A
        set 0,(+0x01)
        return
```
**Where the HUD timer is modified:** `0x2EAF → 0x149B`. That routine decrements the TIME-bar
level byte pointed at by `0xC044`, plays SFX `0x94`, and every 8th pixel clears the corresponding
bar sprite and rewinds `0xC044` by 2. Because `0x149B` is normally only reached through the
`0x1488` divider (one pixel per `0x80` frames), an eyeball drains the bar **8× faster than the
normal round timer** while it is feeding. `[STATIC]`

### 8.6 `EYEBALL_DESPAWN 0x2EBB`

`[STATIC]`
```
0x2EBB  (0xC047)−−                 ; one fewer eyeball alive
0x2EBF  (0xC041)++                 ; counted as resolved
0x2EC3  (0xC027) := 0x40
0x2EC8  jp DESPAWN 0x050F
```

### 8.7 The helper states `0x12 / 0x13 / 0x14` (`0x2C2A`, `0x2C81`, `0x2CB8`)

`[STATIC]` — these are the short-lived "burst" bodies an eyeball can leave behind; they all call
`PLAYER_HIT_TEST` (so they can kill the player) and `BULLET_HIT_TEST` (so they can be shot),
and each returns to `state 0x01` (species-1 walker) or `0x13`/`0x14` when its timer expires:

* `0x2C2A` (0x12): `+0x19−−`; on expiry `+0x00 := 0x01`, `+0x02 := 4`, descriptor `0xD200`,
  `+0x1B/+0x1C/+0x1A/+0x1E := e,d,b,a` from the table `0x2C70`, `+0x00 := 0x01` — i.e. it becomes
  a normal walker again. While running it calls `0x3172` (sprite-block helper) at `0x2C50`.
* `0x2C81` (0x13): `+0x1D := 0x3C`; on expiry `+0x00 := 0x14`, `+0x19 := 0x0D`, `+0x02 := 1`.
* `0x2CB8` (0x14): `+0x19−−`; on expiry `+0x00 := 0x01`, `+0x02 := 4`, descriptor `0xD200`;
  on bullet hit → `+0x00 := 0x13`, `+0x19 := 1`, `+0x02 := 3`, `+0x1D := 0x3C`.

---

## 9. Player contact / kill checks and their exclusions

| test | address | excludes |
|---|---|---|
| `PLAYER_HIT_TEST` | `0x066B` | player X must be `0x73…0x7C`, player Y `< 0x63`, `Y + (ix+0x1C) >= 0x5F`; **state `0x0F` (shrunk) only sets `+0x01` bit4** |
| `BULLET_HIT_TEST` | `0x069D` | only bullets (`state 0x0C`) in slots 1–3 (`0xC230`); needs `0 <= bulletX − objX < 8` and a 6-px vertical band; `B != 0` = hit |
| `COLLECT_WINDOW_TEST` | `0x06FD` | only called by state `0x0F`; own sprite **X** in `0x75…0x82`, own **Y** `< 0x6E`, `Y + 9 >= 0x5A` |
| `MAP_PROBE` | `0x0646` | solid = `bit7` set; `0x83` excluded from breaking at `0x1C1E`; walls `0x80…0x82` need 3 hits |

* Bullets do **not** test walls through `0x066B`/`0x069D`: the bullet's own handler (`0x1BB2`)
  probes the map and converts itself to `state 0x0D` on contact (`0x1C08`).
* A shrunk body (`0x0F`) can never kill the player — it never calls `0x066B`, and if some other
  path does call it for a `0x0F` record, `0x0686` diverts to the flag-set branch.
* States `0x12 0x13 0x14` **do** call `PLAYER_HIT_TEST` (`0x2C31`, `0x2C81`, `0x2CB8`), so
  they are lethal; `0x10 0x16 0x17 0x18 0x1B 0x1C` do **not**, so the flying eyeball itself
  cannot kill the player — only its TIME-bar drain hurts.

---

## 10. Full lifecycle state graph

```mermaid
stateDiagram-v2
    [*] --> Walker : ENTITY_SPAWN (states 1..7, 0x15)
    Walker --> Walker : AI tick (PLAYER_HIT_TEST / BULLET_HIT_TEST)
    Walker --> Shot : BULLET_HIT_TEST == hit
    Shot --> ShrinkInit : state := 0x0F, VX := ±2.0
    ShrinkInit --> ShrinkRun : +0x01 bit0 set
    ShrinkRun --> ShrinkRun : SHARED_PHYSICS + bounce (+0x1D 120/240 f)
    ShrinkRun --> Collected : COLLECT_WINDOW_TEST == 0
    ShrinkRun --> EyeSpawn : +0x16 == 0  (≈840 f untouched)
    Collected --> [*] : DESPAWN 0x050F\n(TIME refill, score, 0xC041++)
    EyeSpawn --> EyeAim : +0x16 == 0 (launch frames)
    EyeAim --> EyeHome : aligned, vx > 0
    EyeAim --> EyeHomeNeg : aligned, vx < 0
    EyeHome --> EyeDash : distances equal
    EyeHomeNeg --> EyeDash : distances equal
    EyeDash --> EyeFeed : +0x16 == 0
    EyeFeed --> EyeFeed : every 10 f → TIME_BAR_DRAIN 0x149B
    EyeFeed --> [*] : +0x16 == 0 → DESPAWN\n(0xC047−−, 0xC041++)
    Walker --> [*] : DESPAWN 0x050F (off-map / scripted)
```

Text form (same transitions, with the exact jump instructions):

```
Walker(state 1..7,0x15) ──0x069D hit──► 0x1D69 ──► state=0x0F
0x0F 0x1DC6:
    +0x01 bit0 == 0        → 0x1D94 INIT            (score +1, VY −2.5, box 1/0/9/6)
    +0x1D != 0 (120/240)   → 0x1DE5 physics
    +0x1D == 0             → 0x1DDB (0xF0) → 0x1DDF
    +0x16 != 0             → 0x1DE5 physics
    +0x16 == 0             → 0x1EC4 TIMEOUT → state=0x10
    0x06FD B == 0          → 0x1E84 COLLECT → 0x050F despawn
0x10 0x2CF2: +0x16−− ; 0 → 0x2D17 state=0x16
0x16 0x2DC1: aim ; aligned → 0x2E24 state=0x1B / 0x2E2B state=0x1C
0x1B 0x2EFA: aligned → 0x2F50 state=0x17
0x1C 0x2F59: aligned → 0x2F50 state=0x17
0x17 0x2E30: +0x16−− ; 0 → 0x2E55 state=0x18
0x18 0x2E82: +0x16−− ; 0 → 0x2EBB despawn
              every 10 f → 0x2EAF jp 0x149B (TIME bar −1 pixel)
```

---

## 11. Sprite / pattern / VRAM data flow (shrink body and eyeball)

`[STATIC]`

Descriptor triples are 3 bytes each (`+0x0E` = sprite **columns**, `+0x0F` = sprite **rows**,
`+0x03` = animation frame count), consumed by `0x0597`–`0x05B7`. Both lifecycle bodies are
therefore a **single 8×8 sprite**:

| object | `+0x10` (slot) | `+0x0C/+0x0D` descriptor | first triple → cols/rows/frames | `+0x02` | `+0x07` |
|---|---|---|---|---|---|
| player | `0x8E` (slot 7, 8×16) | anim stream (`0x607C`/`0x6083`) | from stream | anim state | pose |
| bullet `0x0C` | from spawn | `0x1939` | from stream | 2 | 0 |
| shrunk body `0x0F` | inherited from the corpse | `0x2016` (`0x1D19`/`0x1D1D`) | **1 / 1 / 1** → 8×8, 7 poses (patterns `11 0f 10 12 14 0e 13`) | 4 | `+0x11−1` |
| eyeball `0x10`/`0x16` | inherited | `0x2DBC` (`0x2D2D`/`0x2D31`) | **1 / 1 / 2** → 8×8 | 5 | 0 |
| eyeball `0x17` | inherited | `0x2DBC` (reloaded by its own INIT) | **1 / 1 / 2** → 8×8 | 5 | 0 |

Flow (all addresses byte-verified):

1. The handler writes the descriptor pointer into `+0x0C/+0x0D`; the descriptor is consumed when
   `0x057F` sees `+0x02` bit2 set (or on the object's initial frame).
2. `0x0597` copies the three descriptor bytes into `+0x0E` (columns), `+0x0F` (rows),
   `+0x03` (animation frame count), zeroes `+0x04` and advances `+0x0C/+0x0D` by 3.
3. `0x04BB`–`0x0506` writes the **Y column of the shadow SAT**: `+0x0F` rows of `+0x0E` entries
   starting at `0xC600 + slot` with **stride 1** (consecutive bytes), row pitch 8
   (`add a,8` at `0x04EF`), each value `Y16.hi + (0xC025)` with the `0xD0`→`+1` and
   `0xC0…0xE6` range fix-ups. This is why the player's six sprite Y bytes are contiguous at
   `0xC607…0xC60C`.
4. `0x055B`–`0x057C` writes the **X column**: `+0x0F` rows of `+0x0E` entries at
   `0xC680 + 2*slot` with **stride 2** (`inc hl` twice at `0x0575`), each value
   `X16.hi + (0xC022)`.
5. `0x05EB`–`0x0619` computes the pattern base from `+0x03/+0x04/+0x07/+0x0E/+0x0F` (via the
   shift-add helper `0x03E1`), adds the descriptor pointer, and copies `B` bytes with stride 2
   into **`0xC681 + 2*slot`** — the pattern column of the shadow SAT.
6. There is **no bank/palette field** in the enemy path: SMS sprite patterns are plain 8-bit
   indices into the sprite pattern table, and the palette is global (CRAM 16-31 from `0x0EDD`,
   CRAM[0] from the per-round backdrop byte `0x0FC4+round`).
7. The VBlank handler `0x0127` (`call c,0x01C5`, gated on `0xC026` bit0) uploads
   `0xC600…0xC63F` → VRAM `0x3F00` and `0xC680…0xC6BF` → VRAM `0x3F80`, then copies one
   more 0x33/0x66-byte slice per frame through table `0x01E6` indexed by `0xC03D & 3`
   (`0x01C5`–`0x0250`), i.e. the full 64-sprite SAT over 4 frames.
8. `DESPAWN 0x050F` / `SPRITE_CLEAR 0x0523` overwrite the same `0xC600 + slot` block with `0xE0`
   (off-screen) so the sprite disappears immediately.

---

## 12. Timer and counter reference

| location | name | init | change | reload | effect |
|---|---|---|---|---|---|
| `(ix+0x1D)` | shrink bounce timer | `0x78` (120) at `0x1D98` | `dec` at `0x1DD5` | `0xF0` (240) at `0x1DDB` | each expiry decrements `+0x16` |
| `(ix+0x16)` | shrink phase count | `4` at `0x1D94` | `dec` at `0x1DDF` | — | 0 → timeout/eyeball |
| `(ix+0x16)` | eyeball launch frames | `abs(dx)/2` or `abs(dy)/2` (`0x2D66`/`0x2D92`) | `dec` at `0x2CFE` | — | 0 → state `0x16` |
| `(ix+0x16)` | eyeball dash frames | same builder (`0x2E5E`) | `dec` at `0x2E3C` | — | 0 → state `0x18` |
| `(ix+0x16)` | eyeball life | `((min(0xC048,8)+1)>>1)+1` = **1…5** (`0x2EE1`–`0x2EED`), or `0x10` in game over | `dec` at `0x2E92` | — | 0 → despawn |
| `(ix+0x1D)` | eyeball nibble period | `0x0A` (`0x2EF1`) | `dec` at `0x2E8E` | `0x0A` (`0x2E98`) | each expiry → one TIME pixel |
| `(ix+0x19)` | helper `0x12`/`0x14` timer | from spawn | `dec` at `0x2C3C`/`0x2CC3` | — | 0 → state change |
| `(ix+0x19)` | helper `0x13` timer | `0x0D` (`0x2CAB`) | `dec` at `0x2C9A` | — | 0 → `+0x02 := 0` |
| `0xC030` | round timer coarse | `0x32` (50) at `0x1E90` | `dec` by `TIMER_TICK 0x1EEB` | `0x32` on collect | bonus tally unit |
| `0xC031` | refill / collect score index | 0 | `inc` at `0x1E93`; cleared to 0 by `TIMER_TICK 0x1EEB` whenever `0xC030` reaches 0 | — | score table index `+6` |
| `0xC037` | TIME-bar divider | `0x80` (`0x1481`) | `dec` at `0x1488` | `0x80` | one TIME pixel / 128 frames |
| `0xC041` | spawn budget / resolved count | `0x08` (`0x0E8D` stores the word `0x1E08`) | `inc` at `0x1E87`, `0x2EC2`; `dec` at `0x0792` per spawned monster | — | spawn budget check `0x076C`; the round-clear test reads the `+8` done flags at `0x0740` |
| `0xC042` | spawn-tick countdown | `0x1E` (`0x0E8D`, the high byte of the `0x1E08` store) | `dec` at `0x0720` | `0x28` (`0x0722`), `0x1E` on collect | spawn poll period |
| `0xC047` | eyeballs alive | 0 | `inc` `0x1ECC`, `dec` `0x2EBE` | — | round cannot clear while > 0 |
| `0xC048` | eyeball spawns | 0 | `inc` `0x1ED1` | — | eyeball life length |

Velocity formulas (8.8 fixed point, high byte at the lower address):

```
VY += 0x0030                    per frame, clamp |VY| < 0x0500     (0x1F06-0x1F19)
VY := −0.75·VY  (or −0x0080)    on floor contact                  (0x1DF5-0x1E35)
VX := 0.75·VX                   at the same moment                 (0x1E41-0x1E54)
VX := −VX                       when grounded and pushed into a wall (0x1E5A-0x1E6E)
VX := ±0x0200                   shrink kick                        (0x1D80-0x1D90)
VX := ±0x0500                   bullet                             (0x1C5C-0x1C68)
VX := 0xFF00                    eyeball drift                      (0x2EAC/0x2EB5)
```
Position integration (shared): `X16 += (0xC028)`, `Y16 += (0xC02A)`, Y wrapped mod 224
(`0x049D`-`0x04B8`, `0x053D`-`0x0558`).

### 12.1 Address index

| addr | symbol | notes |
|---|---|---|
| `0x03E1` | `mul_shift` | shift-add helper used by the sprite builder |
| `0x03EE` | `div_helper` | restoring division helper (eyeball velocities) |
| `0x0434` | `camera_update` | applies `0xC020/0xC021` to the camera |
| `0x0471` | `object_render` | velocity application + sprite build + SAT clear |
| `0x049D` | `integrate_y` | `Y16 += 0xC02A`, torus wrap |
| `0x050F` | `DESPAWN` | park sprite, free record, clear block |
| `0x0523` | `SPRITE_CLEAR` | blank the object's sprite block |
| `0x053D` | `integrate_x` | `X16 += 0xC028`, off-world despawn |
| `0x055B` | `write_sprite_x` | X column of the shadow SAT |
| `0x057F` | `SPRITE_BUILD` | descriptor reload + anim branch |
| `0x05EB` | `write_sprite_patterns` | pattern column of the shadow SAT |
| `0x0646` | `MAP_PROBE` | row base + column of the playfield map |
| `0x066B` | `PLAYER_HIT_TEST` | player contact → death (0x0F exclusion) |
| `0x069D` | `BULLET_HIT_TEST` | bullet overlap for enemies |
| `0x06FD` | `COLLECT_WINDOW_TEST` | player overlap for a shrunk body |
| `0x071D` | `ROUND_CLEAR_CHECK` | round/bonus transition |
| `0x1488` | `time_divider` | 1 TIME pixel per 0x80 frames |
| `0x149B` | `TIME_BAR_DRAIN` | consume one TIME pixel |
| `0x18E8` | `OBJECT_UPDATE` | 12 records, dispatch through `0x1945` |
| `0x1945` | `OBJ_JUMPTABLE` | 28 words, index `state−1` |
| `0x1BB2` | `bullet` | bullet flight + tile damage |
| `0x1C1E` | `tile_damage` | 3-hit block destruction |
| `0x1D69` | `ENEMY_SHOT` | → `state 0x0F` |
| `0x1D94` | `SHRINK_INIT` | one-shot initialisation |
| `0x1DC6` | `SHRINK_UPDATE` | `state 0x0F` handler |
| `0x1DE5` | `SHRINK_PHYSICS` | bounce / settle |
| `0x1E50` | `SHRINK_X_DECAY` | `VX := 0.75·VX` |
| `0x1E57` | `SHRINK_WALL_BOUNCE` | `VX := −VX` |
| `0x1E84` | `SHRINK_COLLECT` | collect: TIME refill, score, despawn |
| `0x1EC4` | `SHRINK_TIMEOUT` | → `state 0x10` |
| `0x1EF4` | `SHARED_PHYSICS` | gravity, ground scan, wall probes |
| `0x2CF2` | `EYEBALL_SPAWN` | `state 0x10` |
| `0x2DC1` | `EYEBALL_AIM` | `state 0x16` |
| `0x2E30` | `EYEBALL_DASH` | `state 0x17` |
| `0x2E82` | `EYEBALL_FEED` | `state 0x18` |
| `0x2EBB` | `EYEBALL_DESPAWN` | counters + `DESPAWN` |
| `0x2EFA` | `EYEBALL_HOMING` | `state 0x1B` |
| `0x2F59` | `EYEBALL_HOMING_NEG` | `state 0x1C` |
| `0x34CF` | `SCORE_ADD` | 3-byte BCD add, table `0x355C` |
| `0x3955` | `TIME_BAR_DRAIN_DEMO` | demo-mode bar drain |
| `0x0EDD` | `PALETTE` | 32-byte CRAM image |
| `0x0FC4` | `BACKDROP_TABLE` | per-round CRAM[0] byte |

---

## 13. Confidence, conflicts and open gaps

**High confidence (`[STATIC]`, byte-verified).** The record layout, the dispatch table `0x1945`
(including all 28 handlers), `MAP_PROBE`, `PLAYER_HIT_TEST`, `BULLET_HIT_TEST`,
`COLLECT_WINDOW_TEST`, `DESPAWN`, the whole shrink state machine (`0x1D69`/`0x1D94`/`0x1DC6`/
`0x1DE5`/`0x1E50`/`0x1E57`/`0x1E84`/`0x1EC4`), the gravity/velocity constants
(`+0x0030`, `±0x0200`, `0xFD80`, `0x0500`, `0x75 %`, `0xFF00`), the eyeball chain
`0x2CF2 → 0x2DC1 → 0x2EFA/0x2F59 → 0x2E30 → 0x2E82 → 0x2EBB`, and the fact that the eyeball
drains the HUD TIME bar through `0x149B`.

**Where the current engine (master `d1d4ec6`) disagrees with the ROM**

| engine claim | ROM |
|---|---|
| repo-root `README.md`: "types 7–15 spawn as sprite enemies; one type (15) moves vertically" | the level-data **entity type** is 1–6 (block art + hatch count, `enemy-spawn-species.md` §6); the object **state** space is 1…28 and is a **behaviour** index. `0x0F` is the shrunk body, `0x10…0x1C` are eyeballs |
| repo-root `README.md`: "shrink/collect art uses the small effect sprite (pattern 20) until the real shrink frames are confirmed" | the shrunk body's descriptor is `0x2016` = `01 01 01` plus seven 8×8 pattern bytes (`11 0f 10 12 14 0e 13`), selected by pose `+0x11−1` (`0x1D19`, `0x1D21`) |
| repo-root `README.md`: "Speeds, hatch delays and the shrink animation length are SEEDED in `game/constants.py`" | shrink length is exact: `+0x16` = 4, `+0x1D` 120 then 240 → 840 frames (§7.2); hatch is 16 frames (`0x1D0E`) |
| repo-root `README.md`: "the rightmost TIME cell shrinks 1 px per 128 frames" | true for the normal drain (`0xC037 = 0x80`), but **an eyeball drains 1 px per 10 frames** via `0x149B` (§8.5) |
| engine has no eyeball at all | the timeout branch (`0x1EC4`) is a real, scoreable enemy that eats the TIME bar |

**Gaps / `[UNKNOWN]`**

1. The descriptor→pattern-address arithmetic in `0x05EB` is
   `offset = (pose*stride + frame) * (cols*rows)` and the source is `pattern_ptr + offset`
   (verified: `0x05EB`–`0x060D` calls `0x03E1` three times with exactly those factors). What is
   *not* established is why some descriptors point into RAM (0xD200…0xD328) — see
   `enemy-spawn-species.md` §13.3.
2. `+0x11` is the species latch on the spawn path (`0x07B8`) and the pose selector at shrink
   init (`0x1D21`), and `0x18BD` treats it as a "restore map cells" flag; no other role was
   found, but the field is clearly reused, so a handler that assumes one meaning after
   another has run can be wrong. Recorded, not resolved.
3. Score *display* scaling: `SCORE_ADD` adds the raw 3-byte BCD table entry; whether the HUD
   prints `value` or `value×10` was not traced (`0x4D3A` HUD code is outside this module).
   The ROM table entries at `0x355C+3n` for n = 1…11 are listed in §7.1.
4. The `0x19`/`0x1A` dispatch entries point into `0x3F01`/`0x3F58`, i.e. the score/tally code
   region; their behaviour is out of scope here and was not traced.
5. `0xC041` doubles as the low byte of a stale `0x1E08` pointer written at `0x0E8D`; the pointer
   interpretation is never dereferenced in the lifecycle code, so `0xC041` is documented as the
   counter the round-clear check actually uses.

No `[EMULATOR-CONFIRMED]` claim was needed for the lifecycle itself: every transition above is
decidable from the ROM bytes alone. The one place a dump would help — that the eyeball really
sits at `Y = 0xB0` on the TIME bar — is already implied by `0x2ED4` (`+0x0B := 0xB0`), which is
identical to the TIME-bar sprite row recorded in `ram_map.json` (`0xC600…0xC606 = 0xB0`).
