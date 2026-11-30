# Teddy Boy (SMS, 1985) — enemy object core

Static pseudocode documentation of the **common object runtime**: the 12-record object
array, the per-frame update/dispatch, the state model and the shared helper routines.
Locomotion equations, combat/shrink/eyeball lifecycle and the species/spawn tables are
documented by the sibling modules (`enemy-locomotion.md`,
`enemy-combat-lifecycle.md`, `enemy-spawn-species.md`); this file only defines the machinery they all run on.

Sources (read-only): `analysis/disasm/teddyboy.asm` (z80dasm 1.1.6, linear, origin 0),
`analysis/disasm/rom.bin` (32 768 B, CRC32 2728FAA3, no mapper, ROM at 0x0000–0x7FFF,
8 KB RAM at 0xC000–0xDFFF), `analysis/ram_map.json`, `analysis/rom_layout.md`,
`analysis/mechanics.md`, and `/workspace/decomp/ghidra/decompiled/*.c` used only as a
cross-check. Every address below was re-disassembled from `rom.bin` at that exact
address (z80dasm re-run with `-g` at that start address), so linear-disassembly artifacts (data decoded as
code) do not leak into this text.

Tags: `[STATIC]` = read directly from code/data bytes; `[EMULATOR-CONFIRMED]` = prior emulator-verified
fact reused from `analysis/ram_map.json` / `analysis/mechanics.md`; `[UNKNOWN]` = not
resolved statically.

---

## 1. Object array model

### 1.1 Record base, length, slot numbering

`OBJECT_UPDATE` (0x18E8) walks **12 records of 0x30 bytes** starting at **0xC200**:

| slot | base    | role (static evidence) |
|------|---------|------------------------|
| 0    | 0xC200  | camera / player object — only slot touched by 0x1864, 0x186D, 0x189F, 0x18A8, 0x1A1E, 0x1B56 (`ld ix,0xC200` at 0x1864/0x189F, `ld (ix+0),0x0B` at 0x31E0) |
| 1    | 0xC230  | shot slot A — scanned by the shot-hit test 0x069D (`ld iy,0xC230`, `ld b,3`, stride 0x30), cleaned by 0x18BD |
| 2    | 0xC260  | shot slot B |
| 3    | 0xC290  | shot slot C; also the base used by the slot allocator 0x07CC (`ld iy,0xC290`) which then advances +0x30 before testing |
| 4    | 0xC2C0  | first enemy slot — allocator 0x07D3 starts at 0xC290 and adds 0x30 *before* testing, so the first candidate is 0xC2C0 |
| 5    | 0xC2F0  | enemy slot |
| 6    | 0xC320  | enemy slot |
| 7    | 0xC350  | enemy slot |
| 8    | 0xC380  | enemy slot |
| 9    | 0xC3B0  | enemy slot |
| 10   | 0xC3E0  | enemy slot |
| 11   | 0xC410  | enemy slot |

All `[STATIC]`: 0x18E8–0x1908 (`ld ix,0xC200`, `ld b,0x0C`, `ld de,0x0030`, `add ix,de`,
`djnz`), 0x18BD (`ld iy,0xC230`, `ld b,3`), 0x07CC/0x07D3, 0x0777–0x079B.
Records 0xC440+ are outside the loop and are never referenced.

### 1.2 Record struct (offsets are exact, IX-relative)

```python
struct ObjRecord:            # base = 0xC200 + slot*0x30, IX points at base
    +0x00 u8  state          # bits 0-5 = state id (dispatched), bits 6-7 unused by dispatch
    +0x01 u8  flags          # bit0 "initialised" (set 0x05C0); bit3/5/6 state timers; bit4 0x0698
    +0x02 u8  mode           # bit2 "reload shape" (0x0597); bits0-1 anim mode (0x0586); bit7 one-shot
    +0x03 u8  pose_stride    # from shape record byte 2 (0x05AC); frames-per-direction
    +0x04 u8  pose_index     # current pose/frame (0x05E1, 0x05F4); also a countdown in some states
    +0x05 u8  anim_timer     # countdown (0x061C); reload from +0x06 when it reaches 0
    +0x06 u8  anim_reload
    +0x07 u8  pose_sel       # 0/1, normally bit0 of +0x17; used in 0x05EB
    +0x08 u16 x_pos          # 8.8 fixed point, LITTLE-endian: +0x08 = fraction, +0x09 = pixel (0x053D)
    +0x0A u16 y_pos          # 8.8 fixed point, LITTLE-endian: +0x0A = fraction, +0x0B = pixel (0x049D)
    +0x0C u16 shape_ptr      # ROM pointer: [cols][rows][pose_stride][patterns...] (0x059B..0x05B7)
    +0x0E u8  cols           # sprites per row (0x05A2)
    +0x0F u8  rows           # sprite rows (0x05A7)
    +0x10 u8  sat_slot       # 0x80 | 2*first_shadow_sat_slot (0x04BB masks 0x7E then >>1;
                             #   0x055B uses it raw as 0xC600+value)
    +0x11 u8  species        # species latch written by 0x07B8, promoted into +0x00 at 0x1D3C;
                             #   the 0x18BD pass also uses +0x11 != 0 as a "restore map cells" flag
    +0x12 u16 vx             # per-frame dx, 8.8, BIG-endian: +0x12 = pixel, +0x13 = fraction
                             #   (0x1EF4/0x1EFA -> 0xC028; note the opposite byte order to X/Y)
    +0x14 u16 vy             # per-frame dy, 8.8, BIG-endian: +0x14 = pixel, +0x15 = fraction
                             #   (0x1EFD/0x1F00/0x1F26 -> 0xC02A)
    +0x16 u8  timer          # countdown (0x1D33, 0x2226, 0x28E5)
    +0x17 u8  flags3         # bit0 direction, bit1 falling, bit2 no-ceiling-bounce, bit4 re-jump,
                             #   bit5 no-probe, bit6 wall-hit/grounded, bit7 airborne
    +0x18 u8  jump_b         # probe counter of the last jump (1..5), 0x20ED
    +0x19 u8  scratch19      # per-state scratch: TAKEOFF_Y for the walker (0x2115),
                             #   eyeball TARGET_X (0x2DD9/0x2ED1), helper timer (0x2C3C/0x2CC3)
    +0x1A u8  box_l          # map-probe X offset (left), 0x1F3F/0x1F63
    +0x1B u8  box_u          # hitbox Y adjust, 0x1D47=0 / 0x21AC=5 / 0x299F=8
    +0x1C u8  box_d          # map-probe Y offset (down) / collision height, 0x066B/0x06FD/0x1F38
    +0x1D u8  timer_b        # 0x1D98=0x78, 0x223F=0x28, 0x23B0=0x0A, 0x2433=4
    +0x1E u8  box_r          # map-probe X offset (right), 0x1D57=0x0A / 0x23F0=0x0E
    +0x1F u8  spawn_rec      # spawn entity-record index, set by 0x07A2; indexes the
                             #   0xCB83+16*n group record and the 0xD000+4*n delay band
    +0x20 u8  spawn_batch    # copies in this spawn batch, set by 0x07A7; loop count 0x2326
    +0x21 u8  body_row_sel   # 0x1DA9 sets 1, 0x0520/0x050F clear, 0x1FCC tests:
                             #   0 -> rising-probe body row 9, non-zero -> 0
```

Field meanings are proven by the routines cited; the per-state *aliases* (same byte reused)
are listed in §3.1.

### 1.3 Per-frame scratch shared by all objects

`sub_0471` (0x0471) clears these after **every** object, so each state handler must fill
them for its own frame `[STATIC 0x0488–0x0491]`:

| addr  | type | meaning |
|-------|------|---------|
| 0xC016 | u8  | `GAME_STATE`: low nibble = 0-based index into table 0x00C5 (0x00B6–0x00C0), bit7 = "state initialised" |
| 0xC027 | u8  | `MOVEFLAGS` (this module calls it the physics control word): bit6 = "coords are screen-space, do not add the scroll base" *and* "skip integration"; bit4 = "integrate even if bit6"; bit7 = "enable off-screen despawn checks" |
| 0xC028 | u16 | `DX_FRAME`, dx applied to the X axis (0x053D) |
| 0xC02A | u16 | `DY_FRAME`, dy applied to the Y axis (0x049D) |

Scroll registers written by the camera object and read by the SAT writers:

| addr  | meaning | evidence |
|-------|---------|----------|
| 0xC020 | `SCROLL_DX`, horizontal scroll delta for this frame | 0x17F5, 0x1B1F (from `(ix+0x12)` = vx **high** byte), 0x0434 |
| 0xC021 | `SCROLL_DY`, vertical scroll delta for this frame | 0x1B19 (`neg` of `0xC02B`), 0x0434 |
| 0xC022 | `HSCROLL`, horizontal scroll accumulator = VDP register 8 | 0x043C, 0x0469 |
| 0xC023 | `VSCROLL`, vertical scroll accumulator = VDP register 9 | 0x0456, 0x046D |
| 0xC024 | `-0xC022` | 0x0442 |
| 0xC025 | `SPRITE_Y_BIAS` = `-(0xC023 - 0xC021) - 0x20`, or 0 when that is 0 | 0x0457–0x045E |

`0x0464` writes register 8 ← 0xC022 and register 9 ← 0xC023 through `RST 0x30`
(0x0464–0x046E). `mechanics.md` measures reg 8 = −0xC024 and reg 9 = 0xC023 `[EMULATOR-CONFIRMED]`.

Shadow sprite attribute table (authoritative sprite state; the VDP copy is spread over
4 frames, §4.9):

* `0xC600 + i` = sprite i Y (0xE0 = hidden) — written by 0x04BB/0x049D/0x0523 `[STATIC]`,
  confirmed against VRAM by `ram_map.json` `[EMULATOR-CONFIRMED]`.
* `0xC680 + 2i` = sprite i X, `0xC681 + 2i` = pattern — written by 0x055B/0x053D/0x05EB
  `[STATIC]`, confirmed by `ram_map.json` `[EMULATOR-CONFIRMED]`.

Map (32 columns × 28 rows, row stride 32):

* `0xC800 + row*32 + col`, row/col derived in 0x0630/0x0646 `[STATIC]`.
* Byte ≥ 0x80 = solid (0x80/0x81/0x82 wall variants, 0x83 vertical wall) — 0x1C1E–0x1C23
  treats `>=0x83` specially, 0x2FDB–0x2FE2 tests bit 7 and `<0x84` `[STATIC]`.
* Vertical torus: `0xC800 … 0xCB7F` (0x380 B). The row step used by the cell helpers is
  `+0x20`, wrapping with `-0x360` when the pointer passes 0xCB60 (0x30B2–0x30C5,
  0x309C–0x30AB) `[STATIC]`.

---

## 2. Main per-frame update and dispatch

### 2.1 OBJECT_UPDATE (0x18E8) — the 12-slot loop

```python
# 0x18E8  OBJECT_UPDATE   [STATIC]
def object_update():
    ix = 0xC200                       # 0x18E8
    for b in range(12):               # 0x18EC  b = 0x0C
        a = mem[ix + 0x00] & 0x3F     # 0x18EE/0x18F1  state id, flags 6-7 masked off
        if a != 0:                    # 0x18F3
            a -= 1                    # 0x18F5  table is 0-based
            hl = 0x1945               # 0x18F7  OBJECT_JUMPTABLE
            jump_table_dispatch(a, hl)# 0x18FA  -> jp (hl), state handler
            physics_and_sat(ix)       # 0x18FD  sub_0471, always after the handler
        ix += 0x30                    # 0x1901/0x1904
    # 0x1906 djnz, 0x1908 ret
```

Notes:
* The handler runs with **IX = record base**; it may clobber everything else. BC is
  saved around the dispatch (0x18F6/0x1900) because B is the loop counter.
* A record with `state & 0x3F == 0` is skipped entirely — no physics, no SAT write.
* `sub_0471` is called even if the handler just deactivated the record; it then writes
  the (already blanked) SAT block, see §4.1.

### 2.2 jump_table_dispatch (0x058D)

```python
# 0x058D  [STATIC]
def jump_table_dispatch(a, table):    # A = index, HL = table base
    a2 = a + a                        # 0x058D
    hl = table + a2                   # 0x058E..0x0591
    lo = mem[hl]; hi = mem[hl+1]      # 0x0592..0x0594
    jp(lo | hi << 8)                  # 0x0595/0x0596
```
Generic; also used by the main state dispatch (0x00C0), 0x01E3, 0x25C9, 0x28CE, 0x2FB0.

### 2.3 OBJECT_JUMPTABLE (0x1945) — 28 entries, state n → entry n-1

Read from `rom.bin` at 0x1945–0x197C (28 words, little-endian) `[STATIC]`; the 28 words were
dumped byte-for-byte and match every entry below:

| state | handler | state | handler | state | handler | state | handler |
|-------|---------|-------|---------|-------|---------|-------|---------|
| 0x01 | 0x28BE | 0x08 | 0x197D | 0x0F | 0x1DC6 | 0x16 | 0x2DC1 |
| 0x02 | 0x2367 | 0x09 | 0x19F2 | 0x10 | 0x2CF2 | 0x17 | 0x2E30 |
| 0x03 | 0x2198 | 0x0A | 0x1B3B | 0x11 | 0x1CF2 | 0x18 | 0x2E82 |
| 0x04 | 0x25A2 | 0x0B | 0x1B56 | 0x12 | 0x2C2A | 0x19 | 0x3F01 |
| 0x05 | 0x2020 | 0x0C | 0x1BB2 | 0x13 | 0x2C81 | 0x1A | 0x3F58 |
| 0x06 | 0x2285 | 0x0D | 0x1CA5 | 0x14 | 0x2CB8 | 0x1B | 0x2EFA |
| 0x07 | 0x2424 | 0x0E | 0x1CE0 | 0x15 | 0x2847 | 0x1C | 0x2F59 |

State 0 is "inactive" and never dispatched. The table is immediately followed by code at
0x197D (state 8), so 0x1C is the highest legal state. `state & 0xC0` is *not* checked by
the dispatcher — bits 6/7 of +0x00 are dead bits for dispatch purposes `[STATIC]`.

### 2.4 Position of the object update in the frame

`OBJECT_UPDATE` has exactly two call sites `[STATIC]`:

* **0x0D79**, inside the **state-3 (play) frame routine 0x0D68** (body 0x0D6E–0x0D82). The
  main loop (0x00B0–0x00C3) dispatches `(0xC016) & 0x0F` through table 0x00C5 with
  `call 0x058D`, and entry 3 of that table is 0x0D68 (entry 4 = 0x32B8, entry 5 = 0x31BF,
  entry 6 = 0x361B). 0x0D3B is a *different* routine — the pending-spawn placer called from
  VBlank (see below):
  ```
  0x0D73 call 0x071D   ; spawner / round-progress
  0x0D76 call 0x175A   ; pad → camera intent (see §3.1, state 8/9)
  0x0D79 call 0x18E8   ; OBJECT_UPDATE  <-- objects run here
  0x0D7C call 0x1864   ; camera probe #1 (slot 0 only)
  0x0D7F call 0x189F   ; camera probe #2 (slot 0 only)
  0x0D82 jp   0x1492   ; round-complete / HUD tick
  ```
* **0x3629**, inside 0x361B's tail: `call 0x18E8; call 0x1864; call 0x189F; call 0x3951`
  (the same sequence for the post-round/round-over phase).

0x0D3B is called from the VBlank handler at 0x0147 **only when the high byte of `0xC032`
is non-zero** (`ld hl,(0xC032); ld a,h; or a; call nz,0x0D3B`, 0x0142–0x0147). It clears
`0xC033`, calls the single-record body 0x0CC3 of `ENTITY_SPAWN`, then re-stamps and
re-blits that record's 3×3 block (0x0D43–0x0D54). `0xC032` is written only at 0x0777
(`ld (0xC032),hl`, hl = spawn-record pointer) and is cleared only by the round-load RAM
clear at 0x0E11 (`ld hl,0xC020 / ld de,0xC021 / ld (hl),0 / ld bc,0x101F / ldir`, which
wipes 0xC020–0xD03F). Consequences: the state-3 frame (and therefore `OBJECT_UPDATE`) runs
every frame while the low nibble of `0xC016` is 3, **independently of `0xC032`**; and after
the first spawn of a round `0xC032` stays set, so the VBlank pending-placement repeats
idempotently every frame until the next round load. `0x0D8D` (`ld (0xC022),hl`, hl = 0)
clears the *scroll* words 0xC022/0xC023, not 0xC032.

VBlank order (0x00FE) `[STATIC 0x0122–0x0156]`:

```
bit0 0xC026 -> 0x01C5   SAT shadow -> VRAM (4-frame round-robin, §4.9)
bit1 0xC026 -> 0x0464   VDP scroll registers from 0xC022/0xC023
              0x0302   input read
              0x3FFD   attract-mode scripted input
bit2 0xC026 -> 0x08C9
bit3 0xC026 -> 0x438E
if 0xC032 != 0: 0x0D3B  -> [0x071D, 0x175A, OBJECT_UPDATE 0x18E8, 0x1864, 0x189F, 0x1492]
              0x18BD   despawn pass over slots 1-3 (§4.10)
              0x1EEB   round timer tick
              0x2FA7   player state machine (table 0x2FB3) - separate from object slots
              0x3E3B   queued object spawner (states 0x19/0x1A)
              0x4D3A   sound engine
```
So: objects update **before** the despawn pass, before the round timer and before the
player state machine. The player's *sprite* (0xC600 slots 7–12) is written by the player
code (0x303E), not by an object record; slot 0 holds the camera/scroll object.

---

## 3. State model

### 3.1 Full state table

Roles from the handlers themselves; the detailed per-species behaviour belongs to the
sibling modules. All addresses `[STATIC]`.

| state | handler | first-entry init (what it writes) | per-frame role | transitions (all static) |
|-------|---------|-----------------------------------|----------------|--------------------------|
| 0x00 | — | — | inactive / free | any handler/despawn |
| 0x01 | 0x28BE | 0x2BEE: shape 0xD200, +2=4, +0x1B=2, +0x1C=0x0D, +0x16=0x41, +0x18=`R`&4 | patrol walker; `(ix+0x17)` indexes table 0x28D1 (6 entries: 0x28DD, 0x2936, 0x29D8, 0x298F, 0x2A21, 0x2A89); map probes 0x0646, hit tests 0x066B/0x069D, walk step 0x1EF4 | → 0x12 (0x2B08, 0x2B9B), → 0x13 (0x2BD8), → 0x0F (0x1D69 on hit) |
| 0x02 | 0x2367 | shape 0xD2D7, timers 9/9, +0x1A=1, +0x1E=0x0E, +0x21=1, VX=±0x0200 | walker with random turn (`ld a,r` at 0x238C), probes, hit tests | → 0x0F (0x1D69) |
| 0x03 | 0x2198 | shape 0xD2EA, timers 0x12/0x12, +0x1C=0x10, VX=±0x0080 | idle/turn with hit tests; anim frame from 0x224C table | → 0x0F (0x1D69) |
| 0x04 | 0x25A2 | — | walker/attacker; many 0x0646 probes (b,c = 0x04/0x0C/0x14 with ±side) | → 0x15 (0x26E3) |
| 0x05 | 0x2020 | shape 0xD328 via +0x0C/0x0D, +2=5 | projectile: 0x1EF4 move, 0x066B/0x069D hits, wall probes, flips +0x17 bit0 | → 0x0F (0x1D69) |
| 0x06 | 0x2285 | shape 0xD2CC, +2=7, +0x1C=0x10 | walker with 0xD000 per-species counter, 0x069D/0x066B | → 0x0F (0x1D69) |
| 0x07 | 0x2424 | shape 0xD315, +2=7, +0x1B=6, +0x1C=0x10, VX=±0x0130, one-shot 0xD000 bit4 | same family as 0x06 with an extra 0x1B latch | → 0x0F (0x1D69) |
| 0x08 | 0x197D | shape 0x1909 (2×3), X=0x78, Y=0x56 (literals, 0x1995/0x1999), +2=0x85, +5/+6=1/3, `0xC027=0x60` | **player/camera hold**: 0x186D + 0x18A8 + 0x0434; consumes 0xC002 bits 2/3 | → 0x0A (0x188D), → 0 (0x19EA), → 0x08 (0x189A) |
| 0x09 | 0x19F2 | +0x14/0x15 = 0xFD20, `0xC080=0x85`, +2=7, +4=1, jumps into 0x19A1 | **camera/player scroll**: pad bits 0/1 → speed 4..6, probes 0x6E7E/0x6E81/0x767E/0x7681, 0x0434 | → 0x08 (0x1AA2) when blocked |
| 0x0A | 0x1B3B | dir bit0=1, +0x14/0x15 = 0x02E0, jumps into 0x1A0E | scroll-right twin of 0x09 | → 0x08 via 0x09 body |
| 0x0B | 0x1B56 | uploads player tiles (`RST 8`, src 0x13CF, VRAM 0x02A0, 0x90 B), shape 0x1924, X=0x78−0xC022, Y=0x56+0xC023, `0xC027=0x20` | **player death float**: `0xC027=0x81`, dy=0xFF60 (−0.625 px/frame) | → despawn 0x050F when SAT Y ∈ [0xC0,0xE7) |
| 0x0C | 0x1BB2 | shape 0x1939, X=0x7C−0xC022, Y=0x62+0xC023, `0xC027=0x20`, +2 bit2 | **gun shot**: probe 0x0646 at (Y+3, X+2 or X+5); free flight dx = ±0x500 (0x1C68) | → 0x0D (0x1C08) if solid, → 0x0E (0x1C49) after 3 damage hits |
| 0x0D | 0x1CA5 | shape 0x193D, timers 5/5, `0xC027=0xA0` | shot stuck in a brick, waits +4/+5, then 0x050F | → 0 (despawn 0x050F) |
| 0x0E | 0x1CE0 | calls 0x1CB0 (shape 0x193D) | broken-brick marker, +7++ | → 0 (0x050F) |
| 0x0F | 0x1DC6 | 0x1D94: +0x16=4, +0x1D=0x78, score 0x34CF(1), +0x1B=0, +0x1A=1, +0x1C=9, +0x1E=6, 0x0523, 0xFD80 → 0x1D15 | **shrink/death animation** (lifecycle module); 0x06FD test, 0x1EF4 fall | → 0x10 (0x1EC4) when the timer expires |
| 0x10 | 0x2CF2 | `0xC027=0x50`; first entry 0x2D20: sound 0x8C, anim 5/5, shape 0x2DBC, +7=0, +2=5; then aim: reads its own SAT X/Y, e=abs(0x80−x), d=abs(0x80−y), +0x16=max(e,d)/2, ±2 velocities scaled by 0x03EE | **aimed flight at the player** (screen-space); dec +0x16, commits +0x12..+0x15 to 0xC028/0xC02A | → 0x16 (0x2D17) when +0x16 hits 0 |
| 0x11 | 0x1CF2 | +0x17 bit5, +0x12/0x13 = ±0x0100, +0x16=0x10, +2=4, shape 0x2016, +0x14/0x15 = 0xFE80 | **spawn emerge**: waits +0x16, then becomes the species state stored in +0x11 (0x1D39) | → state `+0x11` (0x1D39) |
| 0x12 | 0x2C2A | — | hit reaction: 0x066B + 0x069D; on hit → 0x1D69; else calls 0x3172 and reverts to the patrol | → 0x01 (0x2C53, +2=4, +0x0C=0), → 0x0F (0x1D69) |
| 0x13 | 0x2C81 | — | hit reaction: 0x066B + 0x069D; +0x1D=0x3C guard | → 0x14 (0x2CA7, +2=1), → 0x0F (0x1D69) |
| 0x14 | 0x2CB8 | — | hit reaction | → 0x13 (0x2CDD, +2=3), → 0x01 (0x2CC7), → 0x0F (0x1D69) |
| 0x15 | 0x2847 | shape 0xD2A9, timers 1/3, +0x17=0x82, +2=5, +0x1A=5, +0x1E=0x0B | walker (0x1EF4); when SAT X >= 0x80 it faces right and reverts to the patrol | → 0x04 (0x287C, +0x14/0x15=0), → 0x0F (0x1D6F with hl=0x0400) |
| 0x16 | 0x2DC1 | `0xC027=0x50` | **fly home**: commits +0x12..+0x15, steers to X=(0xC044)+8 / Y=0xB0 | → 0x1B (0x2E24), → 0x1C (0x2E2B) |
| 0x17 | 0x2E30 | `0xC027=0x50`; first entry aims via 0x2D64/0x2D90 | fly home with a +0x16 timer | → 0x18 (0x2E55) |
| 0x18 | 0x2E82 | X=(0xC044)+8, Y=0xB0, +0x1D=0x0A, +0x16 = 0x10 (0x86) or ((min(0xC048,8)+1)>>1)+1 = 1…5 | **arrived home**: waits, then counts the kill | → 0 (0x2EC8 `jp 0x050F` after `dec 0xC047`, `inc 0xC041`) |
| 0x19 | 0x3F01 | shape 0x3F75, timers 0x23/0x0F, +0x1B=0, +0x1C=0x10, +0x1A=4, +0x1E=0x0C | contact hazard: 0x069D/0x066B; if `0xC016 == 5` sets `0xC016 = 0x86` (kills the player) and `0xC04F = 3` (0x3F2B) | stays; game-state change |
| 0x1A | 0x3F58 | shape 0x2DBC | immediately becomes 0x10 on first entry (0x3F5F) | → 0x10 |
| 0x1B | 0x2EFA | `0xC027=0x50` | steer toward home using the 0x03EE ratio on both axes | → 0x17 (0x2F50) |
| 0x1C | 0x2F59 | `0xC027=0x50` | same as 0x1B with the X delta negated | → 0x17 |

Additional state writes outside the handlers (spawners, all static):

* 0x188D / 0x189A — camera probe 0x1864/0x186D sets slot 0 to 0x0A / 0x08.
* 0x1829 — sets a slot of 0xC230..0xC290 (IY from 0x180C) to 0x0C and copies
  `0xC217` → +0x17.
* 0x183A — sets slot 0 (IY = 0xC200 from 0x178D) to 0x09 and `+0x1F = (0xC002)&0x0C`
  (or 0 when all of bits 2/3).
* 0x1D72 / 0x1DA1 — 0x1D69 path sets 0x0F.
* 0x31E0 — gameplay start sets slot 0 to 0x0B.
* 0x3E57 / 0x3E73 — queued spawner 0x3E3B sets 0x19 / 0x1A and X=(hl+3), Y=(hl+4)+6.
* 0x07BB — enemy spawner 0x079C sets 0x11 and `+0x11` = species.

### 3.2 State transition graph

```
spawner 0x079C            spawner 0x3E3B          gameplay start 0x31E0
      |                        |                        |
      v                        v                        v
   0x11 (emerge)            0x19 / 0x1A             0x0B (death float)
      | 0x1D39                 | 0x3F5F                 | 0x050F
      v                        v                        v
  species state           0x10 -> 0x11             inactive (0)
  (0x01..0x07,0x0F,etc)   0x1A -> 0x10

  0x12/0x13/0x14  are hit-reaction stages: each can revert to 0x01 or step to the
                  next one (0x13 -> 0x14 -> 0x13, 0x14 -> 0x13/0x01)
  0x15 --(SAT X >= 0x80)--> 0x04       0x04 --> 0x15
  0x10 --(+0x16 == 0)--> 0x16          0x16 --> 0x1B / 0x1C --> 0x17
  0x17 --(+0x16 == 0)--> 0x18          0x18 --> 0 (0x2EC8, after dec 0xC047)
  any of 0x01..0x07,0x0C,0x12..0x15 --hit--> 0x0F (death anim)
  0x0F --(+0x16 == 0)--> 0x10          0x10 --> 0x16 (aimed-flight family)
  0x0C --solid--> 0x0D --> 0 (0x050F)  0x0C --3 hits--> 0x0E --> 0 (0x050F)
  slot 0: 0x08 <--> 0x09/0x0A (0x1AA2 -> 0x08, 0x186D -> 0x0A/0x08)
  slot 0: 0x0B (death float) --> 0 (0x050F)
```

Every "hit" arrow is a `jp 0x1D69` (enemy handlers) or the 0x069D/0x066B return value
being acted upon. 0x1D69 itself (0x1D69–0x1D93) sets the *frame* velocity globals
`0xC02A = 0xC028 = 0x0400`, then `+0x00 = 0x0F`, `+0x01 = 0`, `+0x17 = ((bullet+0x17)>>1 & 1)
| 0x80` and `+0x12/+0x13 = ±0x0200`. Those four record bytes are its only record writes.

### 3.3 Which object class uses which state

* **Slot 0 (camera / player proxy)**: 0x08, 0x09, 0x0A, 0x0B (and 0x0C–0x0F are the shot
  states, which live in slots 1–3 but are dispatched from the same table, so a shot in
  slot 0 would also work — the code only ever writes 0x0B/0x08/0x09/0x0A there).
* **Slots 1–3 (three shots)**: 0x0C → 0x0D → 0x0E → 0 (0x1BB2, 0x1CA5, 0x1CE0; the
  despawn pass 0x18BD and the hit scan 0x069D are hard-wired to slots 1–3 and to
  state 0x0C).
* **Slots 4–11 (enemies)**: everything else. The species is *carried in the state id*:
  state 0x11's handler copies `+0x11` into `+0x00` (0x1D39), and the spawner stored the
  species there (0x07B8). Species states actually assigned by the spawners found
  statically: 0x01, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1A, 0x1B, 0x1C,
  0x0F (plus whatever the level spawn records encode in their type byte, which the spawn
  module covers).

---

## 4. Shared helper routines

All helpers preserve nothing unless stated; IX is always the record base on entry.

### 4.1 sub_0471 (0x0471) — per-object physics + SAT

```python
# 0x0471  called from OBJECT_UPDATE 0x18FD and from 0x31EB (player)
def physics_and_sat(ix):
    c = mem[0xC027]                       # 0x0471  b = 0xC028 (vx low), c = control
    if (mem[ix+0x02] & 0x04) == 0:        # 0x0475  bit2 = "frozen this frame"
        if (c & 0x40) == 0:               # 0x047B  screen-space flag clear -> move
            move_y_sat(ix)                # 0x047F  sub_049D
            move_x_sat(ix)                # 0x0482  sub_053D
        elif (c & 0x10) != 0:             # 0x0495  screen-space but bit4 -> still move
            move_y_sat(ix)                # 0x0497 -> 0x047F
            move_x_sat(ix)
    animate(ix)                           # 0x0485  sub_057F
    mem[0xC02A] = mem[0xC02B] = 0         # 0x0488..0x048E  clear dy, dx
    mem[0xC027] = 0                       # 0x0491
```

Order is fixed: **Y axis first (0x049D), then X axis (0x053D), then the animator
(0x057F)** `[STATIC 0x047F–0x0485]`.

### 4.2 sub_049D (0x049D) — Y axis: integrate, wrap, write SAT Y

```python
# 0x049D  [STATIC]
def move_y_sat(ix):
    de = mem16[0xC02A]                    # 0x049D  dy, 16.8
    hl = mem16[ix+0x0A]                   # 0x04A1  y, 16.8
    hl = (hl + de) & 0xFFFF               # 0x04A7
    mem[ix+0x0A] = low(hl)                # 0x04A8  fraction
    a = high(hl)                          # 0x04AB
    if a >= 0xE0:                         # 0x04AE
        a += 0xE0 if (de & 0x8000) else 0x20   # 0x04B1..0x04B7  dy < 0 -> +0xE0,
                                               #   dy >= 0 -> +0x20 (both = mod 224)
    mem[ix+0x0B] = a                      # 0x04B8  pixel Y
    # --- SAT Y block -------------------------------------------------
    l = (mem[ix+0x10] & 0x7E) >> 1        # 0x04BB..0x04C1  shadow slot
    hl = 0xC600 + l                       # 0x04C2
    base = mem[0xC025]                    # 0x04C4
    b = mem[ix+0x0F]                      # 0x04C7  rows
    e = mem[ix+0x0B]                      # 0x04CA
    if mem[0xC027] & 0x40:                # 0x04CD  screen-space: use raw Y
        a = e                             # 0x04F3
    else:
        a = base + e                      # 0x04D1
        if carry: a += 0x20               # 0x04D2..0x04D4
        if a >= 0xC0: a += 0x20           # 0x04D6..0x04DA
    if mem[0xC027] & 0x80:                # 0x04DE
        if 0xC0 <= a < 0xE7:              # 0x0507..0x050D
            deactivate(ix); return        # 0x050F
    step = 8
    for row in range(b):                  # 0x04E2 / 0x04F0
        for col in range(mem[ix+0x0E]):   # 0x04E5 / 0x04ED
            mem[hl] = a
            if a == 0xD0: mem[hl] += 1    # 0x04E6..0x04EA  (0xD0 cannot be displayed)
            hl += 1
        a += step                         # 0x04EF
```

Key facts: SAT Y = `0xC025 + y_pixel` (or the raw `y_pixel` when the handler set
`0xC027` bit 6), one Y byte per sprite slot, rows every 8 px, columns consecutive.
`0xC027` bit 7 turns the block into an off-screen kill test (`0xC0..0xE6`).

### 4.3 sub_053D (0x053D) — X axis: integrate, left-edge kill, write SAT X

```python
# 0x053D  [STATIC]
def move_x_sat(ix):
    hl = mem16[0xC028]                    # 0x053D  dx
    de = mem16[ix+0x08]                   # 0x0540  x
    hl = (hl + de) & 0xFFFF               # 0x0546   (no torus wrap here)
    if (mem[0xC027] & 0x80) != 0:         # 0x0547
        if mem[0xC022] + high(hl) + 5 < 0x0A:   # 0x054B..0x0553  screen X < 5
            deactivate(ix); return        # 0x050F
    mem[ix+0x08] = low(hl)                # 0x0555
    mem[ix+0x09] = high(hl)               # 0x0558
    # --- SAT X block -------------------------------------------------
    l = mem[ix+0x10]                      # 0x055B  raw: 0xC600 + (0x80|2*slot)
    hl = 0xC600 + l                       # 0x055E  -> 0xC680 + 2*slot
    b = mem[ix+0x0F]                      # 0x0560  rows
    d = mem[ix+0x09]                      # 0x0563
    a = mem[0xC022]                       # 0x0566  scroll base
    if mem[0xC027] & 0x40: a = 0          # 0x0569..0x056D  screen-space
    d = a + d                             # 0x056E
    for row in range(b):                  # 0x0570
        a = d
        for col in range(mem[ix+0x0E]):   # 0x0571
            mem[hl] = a                   # 0x0574  X
            hl += 2                       # 0x0575/0x0576  skip the pattern byte
            a += 8                        # 0x0577  +8 px per column
```

The pattern byte of each pair (`0xC681+2i`) is written by 0x05EB (§4.5), not here.

### 4.4 sub_04BB (0x04BB) / sub_055B (0x055B) / sub_0523 (0x0523)

* `0x04BB` — Y-only SAT write (same loop as 0x049D's block, base `0xC025`, no
  integration, no kill test). Called by the shape reload (0x05BA).
* `0x055B` — X-only SAT write (same loop as 0x053D's block, base `0xC022`). Called at
  0x05BD.
* `0x0523` — blank the whole sprite block: writes `0xE0` to `rows*cols` Y bytes
  (0x0534–0x053A). Called at 0x1DBD (state 0x0F init).
* `0x050F` — the shared deactivate tail: `y_pixel = 0xE0`, state = 0, +0x01 = 0,
  +0x08 = 0, +0x0A = 0, +0x21 = 0 (0x050F–0x0521), then the 0xE0 fill (falls into 0x0523).

### 4.5 sub_057F (0x057F) — animator, shape reload, pattern writer

```python
# 0x057F  [STATIC]
def animate(ix):
    a = mem[ix+0x02]
    if a & 0x04:                                  # 0x0582  reload request
        reload_shape(ix)                          # 0x0597..0x05C4
        return
    mode = a & 0x03                               # 0x0586
    if mode == 0: return                          # 0x0588  static pose
    jp table_062A[mode-1]                         # 0x058A..0x0596
    # table 0x062A = {0x05D6, 0x05C7, 0x05E7}

def reload_shape(ix):                             # 0x0597
    mem[ix+0x02] &= ~0x04                         # 0x0597
    hl = mem16[ix+0x0C]                           # 0x059B  shape record
    mem[ix+0x0E] = mem[hl]        ; hl += 1       # 0x05A1  cols
    mem[ix+0x0F] = mem[hl]        ; hl += 1       # 0x05A6  rows
    mem[ix+0x03] = mem[hl]                        # 0x05AB  pose_stride
    mem[ix+0x04] = 0                              # 0x05B0  pose index
    hl += 1
    mem16[ix+0x0C] = hl                           # 0x05B4  -> pattern table
    sat_write_y(ix)                               # 0x05BA  0x04BB
    sat_write_x(ix)                               # 0x05BD  0x055B
    mem[ix+0x01] |= 0x01                          # 0x05C0  "initialised"
    write_patterns(ix)                            # 0x05C4 -> 0x05EB

def anim_tick(ix):                                # 0x061C
    mem[ix+0x05] -= 1                             # 0x061C
    if mem[ix+0x05] != 0: return None             # 0x061F  still counting
    mem[ix+0x05] = mem[ix+0x06]                   # 0x0620..0x0623
    return mem[ix+0x04]                           # 0x0626  current pose index

# mode 1 (0x05D6): index += 1, wrap to 0 at mem[ix+0x03] (0x05D6..0x05E0)
# mode 2 (0x05C7): index -= 1, wrap to mem[ix+0x03]-1     (0x05C7..0x05D3)
# mode 3 (0x05E7): mem[ix+0x02] = 0, fall into the pattern writer
# (0x0589 dec a / 0x058A ld hl,0x062A / 0x058D add a,a ... jp (hl), so the table
#  order {0x05D6,0x05C7,0x05E7} is indexed by mode-1.)

def write_patterns(ix):                           # 0x05EB
    e = mem[ix+0x07]                              # pose selector (direction)
    l = mem[ix+0x03]                              # pose_stride
    hl = l * e                                    # 0x05F1  mul8x8 helper 0x03E1
    c = mem[ix+0x04] + low(hl)                    # 0x05F4..0x05F8  pose index
    hl = mul8(mem[ix+0x0E], mem[ix+0x0F])         # 0x05F9..0x05FF  cols*rows
    c  = low(hl)                                  # 0x0603
    hl = mul8(c, c_prev)                          # 0x0604  (rows*cols)*pose
    hl += mem16[ix+0x0C]                          # 0x0607..0x060D  pattern table
    b = c
    de = 0xC600 + mem[ix+0x10]                    # 0x060F..0x0612  -> 0xC680+2*slot
    for i in range(b):                            # 0x0614
        de += 1                                   # 0x0614  first pattern byte
        mem[de] = mem[hl]                         # 0x0615/0x0616
        hl += 1 ; de += 1                         # 0x0617/0x0618
```
`0x03E1` is an 8×8→16-bit multiply: inputs `L` (multiplier) and `E` (multiplicand),
result HL `[STATIC 0x03E1–0x03ED]`.

### 4.6 sub_0630 (0x0630) / sub_0646 (0x0646) — map probes

Two entry points, one body: 0x0630 prepares D/E from the scroll registers, 0x0646 is
entered directly by callers that already have a relative offset pair. The DE pair is
preserved across the body with `push de` / `pop de` (0x0646 / 0x0669).

```python
# 0x0630  [STATIC]
def probe_map_abs(d, e):                  # d = Y coordinate, e = X coordinate
    row = mem[0xC023] + d                 # 0x0630..0x0634  (h of word at 0xC022 = 0xC023)
    if carry: row += 0x20                 # 0x0635..0x0637
    if row >= 0xE0: row += 0x20           # 0x0639..0x063D
    d = row
    e = e - mem[0xC022]                   # 0x0640..0x0642  X is camera-relative
    return probe_map_rel(d, e, 0, 0)      # falls through to 0x0646

# 0x0646  [STATIC]
def probe_map_rel(d, e, b, c):
    col = ((e + c) >> 3) & 0x1F           # 0x0647..0x064F
    row = d + b                           # 0x0650/0x0651
    if row >= 0xE0:                       # 0x0654
        row += 0xE0 if (b & 0x80) else 0x20   # 0x0657..0x065D
    hl = 0xC800 + (row & 0xF8) * 4 + col  # 0x065F..0x0668
    return hl                             # pointer into the 32x28 map
```

Callers pass `(b, c)` as cell offsets, e.g. `ld bc,0x1204` → 0x12 rows down, 4 px right
(0x21F9); `ld bc,0x0302` → 3 down, 2 right (0x1BF0). `0x0630` callers pass absolute
screen-space pairs such as `de=0x7081` (0x1871), `de=0x607C` (0x18A8), `de=0x6E7E`
(0x1A60), `de=0x727C` (0x2FD2).

### 4.7 Hit tests: sub_066B (0x066B), sub_069D (0x069D), sub_06FD (0x06FD)

```python
# 0x066B  "does this object touch the player?"  [STATIC]
def hit_player(ix):
    hl = 0xC600 + mem[ix+0x10]            # 0x066B  -> 0xC680+2*slot (X byte)
    a = mem[hl]                           # 0x0670  SAT X
    if not (0x73 <= a < 0x7D): return     # 0x0671..0x0676  player X window 115..124
    l = (mem[ix+0x10] & 0x7F) >> 1        # 0x0677..0x0679
    a = mem[0xC600 + l]                   # 0x067B  SAT Y
    if a >= 0x63: return                  # 0x067C..0x067E  Y >= 99
    a += mem[ix+0x1C]                     # 0x067F..0x0682
    if a < 0x5F: return                   # 0x0683..0x0685  Y+offset >= 95
    if mem[ix+0x00] == 0x0F:              # 0x0686..0x068B
        mem[ix+0x01] |= 0x10              # 0x0698  (shrink anim: just latch)
        return
    mem[0xC016] = 0x05                    # 0x068D..0x068F  game state -> player dying
    mem[0xC080] = 0x8D                    # 0x0692..0x0694  sound cue
```

```python
# 0x069D  "did this object touch a live shot in slots 1-3?"  [STATIC]
def hit_shot(ix):
    iy = 0xC230                           # 0x069D
    for k in range(3):                    # 0x06A1
        if mem[iy+0x00] == 0x0C:          # 0x06A6..0x06AB  only live shots
            dx = mem[iy+0x09] - mem[ix+0x09]   # 0x06AD..0x06B3
            if 0 <= dx < 8:               # 0x06B5..0x06B7
                l = mem[ix+0x0B] + mem[ix+0x1B] + 4    # 0x06B9..0x06C2
                h = mem[iy+0x0B]                       # 0x06C3
                if l >= 0xC0: l += 0x40; if h >= 0xC0: h += 0x20; h += 0x20  # 0x06C6..0x06D6
                if h + 6 >= l:                         # 0x06D7..0x06DB
                    h -= 5
                    if (l + mem[ix+0x1C] - mem[ix+0x1B] - 4) >= h:   # 0x06E0..0x06E8
                        mem[iy+0x00] = 0x0E            # 0x06EA  shot becomes "hit"
                        mem[iy+0x01] &= ~0x01          # 0x06EE
                        mem[0xC080] = 0x8A             # 0x06F2  sound
                        return 1                       # b != 0
        iy += 0x30                        # 0x06F8
    return 0
```
`0x06FD` is the cheap variant: SAT X window `0x75..0x82`, SAT Y < 0x6E, then
`Y + (ix+0x1C) >= 0x5A` → returns B = 0 (hit) `[STATIC 0x06FD–0x071C]`.

### 4.8 sub_1EF4 (0x1EF4) — shared "accelerate, probe, commit" walk step

Called from states 0x02, 0x03, 0x05, 0x06, 0x07, 0x0F, 0x11 and 0x15 only
(0x2381, 0x2212, 0x203F, 0x22B5, 0x2464, 0x1DE5, 0x1D36, 0x2859) — states 0x08–0x0A and
the eyeball states do **not** call it `[STATIC]`.

```python
# 0x1EF4  [STATIC]
def walk_step(ix):
    mem16[0xC028] = mem16[ix+0x12]        # 0x1EF4..0x1EFA  commit dx
    hl = mem16[ix+0x14]                   # 0x1EFD..0x1F00  accelerate dy
    c  = mem[ix+0x17]
    hl += 0x30                            # 0x1F06..0x1F0A  +0.1875 per frame
    if hl == 0 or carry: c |= 0x02        # 0x1F0C..0x1F10  "moving right/up" latch
    if (c & 0x02) and high(hl) < 5:       # 0x1F12..0x1F19
        mem16[ix+0x14] = hl               # 0x1F1B..0x1F1E  clamp until 5.0 px/frame
    c &= ~0x40                            # 0x1F21
    mem[ix+0x17] = c
    mem16[0xC02A] = hl                    # 0x1F26  commit dy
    if c & 0x20: return                   # 0x1F29..0x1F2B  bit5 = "no probe this frame"
    d = mem[ix+0x0B]; e = mem[ix+0x09]    # 0x1F2C..0x1F2F
    # up to four probes, all at row Y+ix[0x1C] (or that row +8):
    #   (Y+ix[0x1C], X+ix[0x1A]), (Y+ix[0x1C], X+ix[0x1E]),
    #   (Y+ix[0x1C]+8, X+ix[0x1E]), (Y+ix[0x1C]+8, X+ix[0x1A])  0x1F38..0x1F69
    # any solid cell -> clamp dy to 0 / flip bit7, and set bit6 "blocked"
    ...
```
The exact probe sequence (four `call 0x0646` at 0x1F42, 0x1F4E, 0x1F5A, 0x1F66) and the
bit6/bit7 handling (0x1F85, 0x1FC1) are the walkers' business; what matters here is that
the routine **writes the per-frame dx/dy channels** and is therefore the only writer of
`0xC028`/`0xC02A` besides the handlers themselves.

### 4.9 Sprite/SAT plumbing

* Shape record format (read at 0x059B): `[cols][rows][pose_stride][pattern bytes…]`,
  `cols*rows` pattern bytes per pose. Examples found in ROM:
  0x1909 = `02 03 02 15 17 19 1b 1d 1f 21 23 25 27 29 2b 18 16 1c 1a 20 1e` (player
  2×3, stride 2), 0x1924 = `02 03 03 15…26` (player death, stride 3),
  0x1939 = `01 01 01` (bullet), 0x193D = `01 01 02` (stuck bullet, 2 poses × 1 frame),
  0x2016 = `01 01 01 11 0f 10 12 14 0e 13` (1×1, stride 1, **7 poses** — the seven
  egg/emerge patterns, immediately followed by the walker handler at 0x2020),
  0x2DBC = `01 01 02 0c 0d` (eyeball, 2 poses × 1 frame) `[STATIC]`, all dumped from
  `rom.bin` at the stated address.
* `RST 8` (0x0008): `out(0xBF),E; out(0xBF),D|0x40` — VDP register/address write.
  `RST 0x10` (0x0010): same + `out(0xBE),A` — VRAM address + one byte.
  `RST 0x18` (0x0018): DE = VRAM address, BC = count, HL = source — block write.
  `RST 0x20` (0x0020): DE = VRAM address, B = count, HL = source.
  `RST 0x30` (0x0030): `out(0xBF),E; out(0xBF),D` — raw control port `[STATIC 0x0008–0x0036]`.
* SAT shadow → VRAM: 0x01C5 copies 13 Y bytes (0xC600→0x3F00) and 26 X/pattern bytes
  (0xC680→0x3F80), then dispatches `0xC03D & 3` through table 0x01E6 =
  {0x01EE, 0x0204, 0x022A, 0x0250}; each entry copies another slice (e.g. 0x01EE:
  `0xC60D→0x3F0D`, 0x33 bytes, then `0xC69A→0x3F9A`, 0x66 bytes). So the full 64-sprite
  SAT is refreshed over 4 frames, the first 13 slots every frame `[STATIC]`.
* `0x0402` / `0x0414` blank the shadow SAT to 0xE0 (all 64, or 0xC607..+0x39) `[STATIC]`.

### 4.10 sub_18BD (0x18BD) + sub_30B2 (0x30B2) — deferred despawn / map restore

```python
# 0x18BD  called once per frame from VBlank (0x014A)  [STATIC]
def despawn_pass():
    iy = 0xC230                         # 0x18BD  slots 1..3 only
    for k in range(3):                  # 0x18C4
        if mem[iy+0x00] != 0 and mem[iy+0x11] != 0:   # 0x18C6..0x18D0
            mem[iy+0x11] = 0            # 0x18D4  one-shot: cleared before the restore
            hl = mem16[iy+0x12]         # 0x18D8/0x18DB  map cell recorded by state 0x0E
            clear_3_cells(hl)           # 0x18DE  sub_30B2
        iy += 0x30                      # 0x18E3

# 0x30B2  [STATIC]
def clear_3_cells(hl):
    save = hl                           # 0x30B2
    for k in range(3):                  # 0x30B3
        mem[hl] = 0                     # 0x30B5/0x30B6  tile -> empty
        if hl >= 0xCB60: hl -= 0x360            # 0x30B7..0x30C1  row 27 -> row 0
        else:            hl += 0x20             # 0x30C4        next row
    hl = save                                   # 0x30C7
    # 0x30C8: BC = 0x0204, then falls into 0x30CB - the same block-clear helper the
    # player uses at 0x3081 (BC = 0x0202) when a dug tile is restored.
```
So `+0x12/+0x13` is the dx velocity for every state except **0x0E**, which stores the map
address of the brick it destroyed there (0x1C52/0x1C55) so that this pass can restore the
cells; state 0x0F then overwrites the same bytes with a velocity again (0x1D08/0x1D8D).

---

## 5. Units, fixed point and wrapping rules

Read this before the other enemy documents — they use these conventions.

1. **Positions and velocities are both 8.8 fixed point, but with opposite byte order.**
   Positions `+0x08/+0x09` = X and `+0x0A/+0x0B` = Y are **little-endian**: low byte =
   fraction, high byte = integer pixel (`ld l,(ix+0x0A); ld h,(ix+0x0B)`, 0x04A1/0x04A4).
   Velocities `+0x12/+0x13` (dx) and `+0x14/+0x15` (dy) are **big-endian**: `+0x12`/`+0x14`
   are the integer pixel bytes (`ld h,(ix+0x12); ld l,(ix+0x13)`, 0x1EF4/0x1EF7).
   Either way `0x0100` = 1.0 px/frame and `0x0030` = 0.1875 `[STATIC]`.
2. **X is a 256-px ring** (32 map columns). `sub_053D` integrates without a wrap; the
   8-bit SAT write and the probe's `& 0x1F` column mask supply the wrap `[STATIC]`.
3. **Y wraps modulo 0xE0 = 224 px = the full 28-row map.** `sub_049D` wraps `+0x0B` at
   0xE0 (dy < 0 → `+0xE0`, dy ≥ 0 → `+0x20`, 0x04B1), and the probe wraps `row` the same
   way (0x0639, 0x0654) `[STATIC]`. Y is therefore a *map-space* pixel row in `[0, 0xE0)`.
   The visible playfield is only the lower 24 rows because the SAT writer subtracts a
   0x20 (4-row) bias inside `0xC025` (`-(0xC023 - 0xC021) - 0x20`), so Y 0x00–0x1F lands
   above the screen; entity records never spawn there (row ∈ 0..25 in rounds 1–50, see
   `enemy-spawn-species.md` §3.2) `[STATIC 0x0434–0x0461, 0x04C4, 0x0639]`.
4. **SAT = scroll base + object coordinate.** X: `0xC022 + (ix+9) + 8*col`; Y:
   `0xC025 + (ix+0x0B) + 8*row`. `0xC025 = -(0xC023 - 0xC021) - 0x20` (or 0), so both
   bases are "screen = world − scroll" `[STATIC 0x0434–0x0461, 0x04C4–0x0506, 0x055B–0x057E]`.
5. **`0xC027` bit 6 = screen-space object.** With bit 6 set the SAT writers use the raw
   coordinate (no scroll base) and `sub_0471` only moves if bit 4 is also set. Used by the
   camera/player (states 0x08–0x0B) `[STATIC 0x04CD, 0x0569, 0x047B–0x049A]`.
6. **`0xC027` bit 7 = enable off-screen despawn.** Y: SAT Y in `[0xC0,0xE7)` (0x0507);
   X: `0xC022 + x + 5 < 0x0A` (0x054B). Both jump to 0x050F `[STATIC]`.
7. **Map probes:** `row = (0xC023 + d)` and `col = (e − 0xC022) >> 3`, then
   `addr = 0xC800 + (row & 0xF8)*4 + col` (0x0630/0x0646). `d` is the object Y coordinate,
   `e` the object X coordinate; callers add pixel offsets in `B`/`C` `[STATIC]`.
8. **Sprite grid order:** shadow SAT slots are filled **row-major** — `rows` groups of
   `cols` consecutive slots, +8 px per row (Y) and +8 px per column (X) `[STATIC 0x04E2–0x04F0,
   0x0570–0x057D]`. Slot byte = `0x80 | 2*first_slot`; the Y index is `slot` (0x04BB masks
   `0x7E` and shifts), the X/pattern pair index is `2*slot` (0x055B uses the byte raw from
   0xC600, i.e. 0xC680+2*slot) `[STATIC]`.
9. **`0xD0` cannot be stored as a SAT Y**: the writer bumps it to `0xD1` (0x04E6–0x04EA)
   because 0xD0 is the hardware's sprite-terminator value `[STATIC + hardware]`.

---

## 6. Static call graph

```
VBlank 0x00FE
 ├ 0x01C5  SAT shadow -> VRAM (4-frame table 0x01E6)
 ├ 0x0464  RST 0x30 x2 (VDP reg 8/9)
 ├ 0x0302 / 0x3FFD / 0x08C9 / 0x438E
 ├ 0x0D3B  pending-spawn placement (only if (0xC032) != 0)
 │   └ 0x0CC3 ENTITY_SPAWN body for ONE record -> 0x0D1F/0x0CFC -> 0x3134 blit 3x3
 ├ 0x18BD  despawn slots 1-3 -> 0x30B2
 ├ 0x1EEB  timer
 ├ 0x2FA7  player state machine (table 0x2FB3 -> 0x2FB9 / 0x302C / 0x3065)
 ├ 0x3E3B  queued spawner -> 0x07CC -> 0x07D3
 └ 0x4D3A  sound

main loop 0x00B0 -> dispatch (0xC016)&0x0F via table 0x00C5 (0x058D)
 └ entry 3 = 0x0D68 state-3 frame
     ├ 0x0175  VBlank sync (writes 0xC026 = 3, waits for it to clear)
     ├ 0x071D  spawn scheduler -> 0x073C round-clear check / 0x075E..0x0777
     │           -> 0x078B -> {0x07D3 alloc, 0x079C fill}
     ├ 0x175A  player input -> slot-0 intent (writes 0xC020, 0xC212/0xC213, 0xC21F;
     │           spawns a bullet into slots 1-3 via 0x180C/0x1829)
     ├ 0x18E8  OBJECT_UPDATE
     │   ├ 0x058D (dispatch)
     │   ├ 0x1945 table -> 28 state handlers (see §2.3)
     │   └ 0x0471  physics_and_sat
     │       ├ 0x049D -> Y block, 0x050F deactivate
     │       ├ 0x053D -> X block, 0x050F deactivate
     │       └ 0x057F -> 0x0597 -> 0x04BB + 0x055B + 0x05EB -> 0x03E1
     ├ 0x1864 -> 0x0630 / 0x1892 (slot 0 camera probes)
     ├ 0x189F -> 0x0630 / 0x1AB8 (slot 0 camera probe)
     └ 0x1492  TIME-bar drain (0x1488 divider, 0x149B)

entry 6 = 0x361B (game-over screen, text "PLAYER 1 ..." from 0x344C):
  0x3629 OBJECT_UPDATE, then 0x1864, 0x189F, 0x3951
entry 5 = 0x31BF (player death): 0x31E0 sets slot 0 to state 0x0B, 0x1B56 + 0x0471,
  then the continue-preset copy to 0xD100/0xD180 (0x3204) and back to state 3

state handlers -> shared helpers:
  0x0646 probes : 0x1C01, 0x1E11, 0x1F42/0x1F4E/0x1F5A/0x1F66, 0x1FA3, 0x1FDB, 0x1FE7,
                  0x20AC/0x20B8/0x20CB, 0x213B, 0x21FC, 0x2205, 0x25E5..0x2769,
                  0x28F4..0x2B41
  0x066B player : 0x202F, 0x21B0, 0x22A0, 0x2376, 0x243F, 0x25B9, 0x2856, 0x28C5,
                  0x2C31, 0x2C81, 0x2CB8, 0x3F14
  0x069D shots  : 0x2027, 0x21B3, 0x2298, 0x236E, 0x2437, 0x25AD, 0x284E, 0x2936,
                  0x2997, 0x29A7, 0x29E0, 0x29F0, 0x2A21, 0x2A89, 0x2C34, 0x2C84,
                  0x2CBB, 0x3F08
  0x06FD        : 0x1DCD
  0x1EF4        : 0x1D36 (state 0x11), 0x1DE5 (0x0F), 0x203F (0x05), 0x2212 (0x03),
                  0x22B5 (0x06), 0x2381 (0x02), 0x2464 (0x07), 0x2859 (0x15)
  0x1D69 shrink : 0x202C, 0x222E, 0x233C, 0x2373, 0x254D, 0x255E, 0x25B2, 0x299C,
                  0x29F5, 0x2BC1, 0x2BEB, 0x2C39 (all `jp`, 3 unconditional, 9 conditional)
  0x1D6F        : 0x28BB (jp)
  0x0434 scroll : 0x19BA (jp), 0x19D1, 0x1B2A
  0x30B2 cells  : 0x18DE, 0x30AD
  0x34CF score  : 0x1506, 0x1D9E, 0x1EA0
```

---

## 7. Address index

| addr | name / role | section |
|------|-------------|---------|
| 0x0008 | RST 8 — VDP register/address from DE | 4.9 |
| 0x0010 | RST 0x10 — VRAM address + byte | 4.9 |
| 0x0018 | RST 0x18 — VRAM block write | 4.9 |
| 0x0020 | RST 0x20 — VRAM block write (B count) | 4.9 |
| 0x0030 | RST 0x30 — raw VDP control write | 4.9 |
| 0x01C5 | SAT shadow → VRAM (13 Y + 26 X) | 4.9 |
| 0x01E6 | 4-frame SAT round-robin table | 4.9 |
| 0x03E1 | 8×8 multiply (L×E → HL) | 4.5 |
| 0x03EE | 17-step restoring divide (used by the aimed-flight states) | 3.1 |
| 0x0402 / 0x0414 | blank shadow SAT | 4.9 |
| 0x0434 | apply scroll deltas, derive 0xC024/0xC025 | 1.3, 5 |
| 0x0464 | write VDP reg 8/9 from 0xC022/0xC023 | 1.3 |
| 0x0471 | per-object physics + SAT | 4.1 |
| 0x049D | Y integrate + SAT Y | 4.2 |
| 0x04BB | SAT Y write only | 4.4 |
| 0x050F | deactivate tail | 4.4 |
| 0x0523 | blank sprite block | 4.4 |
| 0x053D | X integrate + SAT X | 4.3 |
| 0x055B | SAT X write only | 4.4 |
| 0x057F | animator | 4.5 |
| 0x058D | jump table dispatch | 2.2 |
| 0x0597 | shape reload | 4.5 |
| 0x05EB | pattern writer | 4.5 |
| 0x061C | anim countdown | 4.5 |
| 0x062A | anim-mode table {0x05D6,0x05C7,0x05E7} | 4.5 |
| 0x0630 / 0x0646 | map probe | 4.6 |
| 0x066B | player hit test | 4.7 |
| 0x069D | shot hit test (slots 1–3) | 4.7 |
| 0x06FD | alt hit test | 4.7 |
| 0x0777 | spawner continuation (`0xC032` = record) | 2.4 |
| 0x079C | spawner slot fill (state 0x11) | 2.4, 3.1 |
| 0x07CC / 0x07D3 | slot allocator (from 0xC2C0) | 1.1 |
| 0x0D3B | VBlank pending-spawn placement (one 3×3 record) | 2.4 |
| 0x0D68 | state-3 (play) frame; contains OBJECT_UPDATE | 2.4 |
| 0x175A | player input → slot-0 intent + shot spawn | 2.4, 3.1 |
| 0x18BD | despawn pass slots 1–3 | 4.10 |
| 0x18E8 | OBJECT_UPDATE | 2.1 |
| 0x1945 | OBJECT_JUMPTABLE (28 words) | 2.3 |
| 0x197D | state 0x08 | 3.1 |
| 0x19F2 | state 0x09 | 3.1 |
| 0x1B3B | state 0x0A | 3.1 |
| 0x1B56 | state 0x0B | 3.1 |
| 0x1BB2 | state 0x0C | 3.1 |
| 0x1CA5 | state 0x0D | 3.1 |
| 0x1CE0 | state 0x0E | 3.1 |
| 0x1CF2 | state 0x11 | 3.1 |
| 0x1D69 | shared "hit → 0x0F" tail | 3.2 |
| 0x1DC6 | state 0x0F | 3.1 |
| 0x1EF4 | walk step / dx-dy commit | 4.8 |
| 0x2020 | state 0x05 | 3.1 |
| 0x2198 | state 0x03 | 3.1 |
| 0x2285 | state 0x06 | 3.1 |
| 0x2367 | state 0x02 | 3.1 |
| 0x2424 | state 0x07 | 3.1 |
| 0x25A2 | state 0x04 | 3.1 |
| 0x2847 | state 0x15 | 3.1 |
| 0x28BE | state 0x01 (+table 0x28D1) | 3.1 |
| 0x2C2A / 0x2C81 / 0x2CB8 | states 0x12/0x13/0x14 | 3.1 |
| 0x2CF2 | state 0x10 | 3.1 |
| 0x2DC1 / 0x2E30 / 0x2E82 | states 0x16/0x17/0x18 | 3.1 |
| 0x2EFA / 0x2F59 | states 0x1B/0x1C | 3.1 |
| 0x2FB3 | player mode table {0x2FB9,0x302C,0x3065} | 2.4 |
| 0x30B2 | clear 3 map cells (wrap −0x360) | 1.3, 4.10 |
| 0x3E3B | queued spawner (states 0x19/0x1A) | 3.1 |
| 0x3F01 / 0x3F58 | states 0x19/0x1A | 3.1 |

---

## 8. Ambiguous or incorrect prior labels

These come from `analysis/disasm/symbols.txt`, `analysis/ram_map.json`,
`analysis/rom_layout.md` and `decomp/ghidra/SUMMARY.md`; the right-hand column is what the
code actually does.

| prior label | verdict |
|-------------|---------|
| `ram_map.json` `objects_enemies.0xCC088` "OBJ_ACTIVE + k*0x20, 8 records, 0x80 = active" | the base/stride/flag are right but the *array* is the **6-entry HUD/score-popup table** at 0xC088, walked by the VBlank HUD updater 0x4D3A/0x4D3D (`ld ix,0xC088 / ld b,6 / bit 7,(ix+0) / add ix,0x20`), not the enemy objects. Enemy objects are at 0xC200, stride 0x30. The sound-effect dispatcher is the *separate* routine 0x4D54, which is indexed by the request byte `0xC080` and calls 0x51B6/0x51BE. |
| `ram_map.json` `0xCC08B` "OBJ_FIELD_3 changes 0x16→0x23 on death" | a HUD-popup record byte (0xC088+3), not an object field. |
| `ram_map.json` `0xCC2F0` "BIG_OBJ_TABLE, ~32-byte AI records" | no object code references 0xC2F0 as a table; it is simply object slot 5 (0xC2F0). |
| `symbols.txt` `OBJECT_DESPAWN 0x18BD` | it is not a general despawn: it only scans slots 1–3 and only restores map cells for records whose `+0x11 != 0`. |
| `rom_layout.md` "0xC026 action bitmask dispatched in VBlank" | correct: 0x0175 writes it and VBlank clears it at 0x0159. Do not confuse it with the **game state** `0xC016`, which is what 0x066B (0x068F), 0x3F1A and `SCORE_ADD` read. |
| `SUMMARY.md` "0x18BD demo_tick" | wrong (see above). |
| `SUMMARY.md` "0x0471 entity_physics: `_entity_vel_flags`" | the globals are `0xC027` (control) and `0xC028/0xC02A` (dx/dy); the Ghidra names hide the fact that they are cleared per object. |
| `SUMMARY.md` "entity_move_x 0x049D / entity_move_y 0x053D" | swapped: 0x049D is the **Y** axis (writes the 0xC600 Y table, base 0xC025), 0x053D is the **X** axis (writes 0xC680+2i, base 0xC022). |
| `SUMMARY.md` "0x053D pit death: if camera_scroll_y + entity_y + 5 < 10" | it is the **left-edge** X check (`0xC022 + x + 5 < 0x0A`); the vertical despawn is in 0x049D (0x0507). |
| `SUMMARY.md` "0x0630 camera_tick / 0x0646 sound_tick" | both are the same map-probe routine; 0x0630 pre-applies the scroll bases, 0x0646 takes a (b,c) cell offset. Neither touches sound. |
| `SUMMARY.md` "0x066B/0x069D/0x06FD collision" | 0x066B = player hit test (window from the shadow SAT), 0x069D = shot-vs-object test over slots 1–3 (only state 0x0C), 0x06FD = cheaper variant used by state 0x0F. |
| `SUMMARY.md` "player entity type 11, slot 0 at 0xC200" | slot 0 **is** the player record (states 0x08–0x0B) and its velocity also supplies the camera deltas 0xC020/0xC021 via 0x0434; state 0x0B is the death float, and the player's own sprite is drawn by the separate state machine 0x2FA7. |
| `SUMMARY.md` "0x18E8 entity_update_loop" | correct, but it dispatches 28 states, not "entity types"; species are the state ids 0x01–0x1C. |
| `SUMMARY.md` "0x1945 jump table" | correct; the table has **28** entries (0x1945–0x197C), not 11. |
| `symbols.txt` "OBJECT_JUMPTABLE 0x1945" + `SUMMARY.md` "0x0597 res 2,(ix+2)" | 0x0597 is the shape-reload branch of the animator, not a collision routine. |
| `mechanics.md` "objects live in 32-byte records, active flag at 0xCC088+0x20k" | the record size (0x20) and base (0xC088) are wrong; see above. |

---

## 9. Confidence and gaps

**High confidence (fully static, cross-checked by re-disassembly):** the 12×0x30 array,
slot roles, the record layout as listed, `OBJECT_UPDATE`, the 0x1945 table contents, the
28 state ids and their handler addresses, all state writes listed in §3.1, the helper
arithmetic in §4, the fixed-point/ring conventions in §5, and the frame order in §2.4.

**Gaps / `[UNKNOWN]`:**

1. The exact meaning of `+0x01` bit 3/5/6 and `+0x02` bit 7 is inferred from a handful of
   sites; they are timers/latches but their owners are the lifecycle states (0x0F/0x10/0x11).
2. `0x1D69` (0x1D69–0x1D93) takes the shrink direction from `(iy+0x17)` bit 1. IY is only
   a live bullet record when the caller reached `0x1D69` straight after a successful
   `call 0x069D`; at two of the twelve sites it does not — 0x222E jumps when its own
   `+0x16` timer reaches 8, and 0x254D/0x255E are the tail of the species-7 0xD000 band
   writer, which jumps unconditionally. At those sites `(iy+0x17)` is a stale bullet-record
   byte. Flagged, not resolved.
3. The Y wrap is provably modulo 224 (0xE0) and `0xC025` provably contains a −0x20 term
   (0x045C `sub 020h`), so map rows 0–3 fall above the visible screen. Which *nametable*
   row a given map row is blitted to is a property of the map→VRAM blit (0x017F, `bc =
   0x1C20`), not of the object code, and was not re-derived here.
4. States 0x12–0x18 and 0x1B/0x1C are thin "spawn helper" states; their full role belongs
   to the spawn module, and no state write out of 0x1B/0x1C was found statically.
5. `0xC03D`'s low two bits drive the 4-frame SAT upload; which frames the enemies become
   visible on was not traced beyond the copy sizes.
6. `0x175A` (player input → slot-0 intent) is only summarised here; the full input mapping
   (0xC002 bit meanings, the 0x1834 jump latch, the 0x180C bullet allocator) is not reduced.
7. States 0x09 and 0x0A are structurally identical apart from the initial `VY` sign
   (0x09: `0xFD20`, 0x0A: `0x02E0`) and the direction bit (0x09 clears it, 0x0A sets it);
   which player action selects which is not established statically `[UNKNOWN]`.
