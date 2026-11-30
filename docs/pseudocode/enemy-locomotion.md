# Teddy Boy (SMS, 1985) — normal enemy locomotion & jumping

Static pseudocode documentation for the **hatched walker** (object *state* 5, i.e. species 5
after hatching) —
walking, ground/edge/wall probes, the jump trigger, airborne physics, position
integration, landing and re-jump.

* Source of truth: `/workspace/analysis/disasm/teddyboy.asm` (z80dasm, origin 0),
  `/workspace/analysis/disasm/rom.bin` (32 768 B, CRC32 2728FAA3, mapped
  0x0000–0x7FFF, RAM 0xC000–0xDFFF — see `analysis/rom_layout.md`).
* Every address below was re-read from the disassembly/ROM bytes, not copied from
  earlier notes. Table contents were dumped from `rom.bin`.
* Sibling modules: `enemy-core.md` (object array, dispatch, shared helpers),
  `enemy-combat-lifecycle.md` (damage/shrink/collect/eyeball), `enemy-spawn-species.md`
  (spawn, species, type mapping).
* Emulator evidence used only where static code leaves a value open (RAM record
  contents, observed 1 px/frame motion, gravity step). Those are marked
  `[EMULATOR-CONFIRMED]`; they come from the frame dumps in `/workspace/d_play`
  (`fNNNNN.bin` = VRAM|CRAM|VDP regs|8 KB RAM; RAM byte `a` is at file offset
  `-8192 + (a-0xC000)`).
* Claim markers: `[STATIC]` = read from ROM code/data, `[EMULATOR-CONFIRMED]` =
  observed in a RAM dump, `[UNKNOWN]` = not resolved statically.

---

## 1. Which objects enter this handler (species scope)

`OBJECT_UPDATE` (0x18E8) walks the 12 object records at 0xC200, stride 0x30
(`ix` = record base), and dispatches on the **state** byte `(ix+0x00) & 0x3F` (this document
and the other three call the same byte "state" / "type" interchangeably; `enemy-core.md` §1.2
fixes the name as `state`):

```text
18E8  ix = 0xC200 ; b = 12
18EE  a = (ix+0x00) & 0x3F
18F3  if a == 0 -> free slot, skip
18F5  a = a - 1                       ; dispatch index
18F7  hl = 0x1945 (OBJECT_JUMPTABLE)  ; 16-bit LE entries
18FA  call 0x058D                     ; add a,a; ld e,a; ld d,0; add hl,de;
                                      ; a=(hl); inc hl; h=(hl); l=a; jp (hl)
18FD  call 0x0471                     ; integrate + draw (section 10)
1901  ix += 0x30 ; djnz
```

`OBJECT_JUMPTABLE[4]` (record state **5**) = **0x2020**.  Dumped table
(`rom.bin` 0x1945, index = state-1):

| state | target | state | target | state | target |
|---|---|---|---|---|---|
| 1 | 0x28BE | 8 | 0x197D (player) | 15 | 0x1DC6 (shrink) |
| 2 | 0x2367 | 9 | 0x19F2 (player) | 16 | 0x2CF2 |
| 3 | 0x2198 | 10 | 0x1B3B (player) | 17 | 0x1CF2 (**egg**) |
| 4 | 0x25A2 | 11 | 0x1B56 (player) | 18 | 0x2C2A |
| **5** | **0x2020 (walker)** | 12 | 0x1BB2 (player) | 19 | 0x2C81 |
| 6 | 0x2285 | 13 | 0x1CA5 | 20 | 0x2CB8 |
| 7 | 0x2424 | 14 | 0x1CE0 | 21 | 0x2847 |

Because the mask is `& 0x3F`, only values 1..64 can be dispatched; 5 and 0x45
are the same state. `[STATIC]`

### 1.1 How a record gets state 5

The only code that stores a *variable* into `(ix+0x00)` is the egg hatch
(`0x1D39/0x1D3C`, `ld a,(ix+011h)` / `ld (ix+000h),a`). `(ix+0x11)` is written by the
egg spawner `sub_079ch` (`0x07B8`: `ld (iy+011h),a`, `a = (ix+0x02)` of the
16-byte entity record, with `8 -> 7` mapping at `0x07B0..0x07B7`). `[STATIC]`

Entity record byte +2 is the **high nibble of the first level-data byte**
(`ENTITY_LIST_COPY` 0x0BF6: `+0x00` = low nibble, `+0x02` = high nibble,
`+0x03/+0x04` = raw bytes 1/2, `+0x05` = X, `+0x06` = Y, `+0x07` = low nibble
again). Round 1's list (`rom.bin` 0x68DC, 4 records of 3 bytes after the count
byte `04`): `54 A3 00 | 54 33 01 | 54 A3 02 | 54 33 03` → every record is
**species 5, block class 4**. `[STATIC]`, record layout also
`[EMULATOR-CONFIRMED]` (0xCB82 / saved copy 0xD101 in `/workspace/d_play`:
`00 00 05 A3 00 20 28 04` = remaining 0, spawned 0, species 5, byte1 0xA3,
byte2 0x00, X 0x20, Y 0x28, total 4).

Consequences that are actually provable:

* Locomotion is **state-5-generic**. Inside 0x2020–0x2197 there is **no** test of
  `(ix+0x00)` or of `(ix+0x11)` (the species latch). The only state test in the whole call
  tree is `sub_066bh` 0x0686 (`cp 0x0F`) and it belongs to a side effect, not to
  locomotion (section 4.2). `[STATIC]`
* Species differences are therefore limited to *entry state*: initial direction
  (`ix+0x17` bit 0), spawn X/Y, and the probe constants written at hatch
  (`0x1D4F..0x1D57`: `+0x1A=5`, `+0x1C=0x0F`, `+0x1E=0x0A`, `+0x1B=0`) — and
  `+0x1C` is immediately overwritten with 0x17 by the walker init (0x2155).
  `[STATIC]`
* Sibling species 6 (0x2285) and 7 (0x2424) have **separate** handlers, i.e.
  they do not share this code. `[STATIC]`
* Which entity record values exist in rounds 2..101 (other high nibbles → species
  6/7/9/…) is **not** established here: the per-round decode in
  `analysis/level_data.json` disagrees with the ROM for later rounds
  (`[UNKNOWN]`).
* Nothing proves that the *rendered* look of a state-5 walker is species-specific;
  the sprite block is the same 27-byte script for all of them (section 11).

---

## 2. Record layout and field aliases used below

Stride 0x30, 12 records from 0xC200. Record 0 (0xC200) is the player; enemies
occupy the first free slots from 0xC2C0 upward (`sub_07d3h` 0x07D3 advances
*before* testing, so the first slot handed out is ≥ 4). `[STATIC]`

| off | alias | width | meaning | source |
|---|---|---|---|---|
| 0x00 | `STATE` | u8 | object state; dispatch uses `& 0x3F`, 0 = free slot | 0x18F1 |
| 0x01 | `FLAGS1` | u8 | bit0 = initialised (sprite script loaded), bit2 = *landed, service next frame*, bit4 = set only for state 0x0F by 0x0698 | 0x05C0, 0x2048, 0x2060, 0x0698 |
| 0x02 | `ANIM_MODE` | u8 | bit0 = advance, bit1 = reverse, bit2 = *load next script command*; **bit2 also suppresses position integration** in `sub_0471h` | 0x057F, 0x0475 |
| 0x03 | `ANIM_FRAMES` | u8 | frame count of the current script command (2 for walkers) | 0x05AC |
| 0x04 | `ANIM_FRAME` | u8 | current frame index | 0x05B0 |
| 0x05 | `ANIM_TIMER` | u8 | countdown, reloaded from 0x06 (0x0A for walkers) | 0x061C |
| 0x06 | `ANIM_RELOAD` | u8 | reload value (0x0A) | 0x215D |
| 0x07 | `FACING` | u8 | 0/1 sprite-block selector; always equals `ix+0x17` bit0 | 0x2076, 0x1D47/0x1D64 |
| 0x08/09 | `X` | 8.8 | horizontal position, **low byte first** (fraction, pixel) | 0x053D |
| 0x0A/0B | `Y` | 8.8 | vertical position, low byte first (fraction, pixel) | 0x049D |
| 0x0C/0D | `SCRIPT` | ptr | sprite-script pointer, low byte first (walker: 0xD328) | 0x0597 |
| 0x0E | `SPR_W` | u8 | sprite width in cells (2) | 0x05A2 |
| 0x0F | `SPR_H` | u8 | sprite height in cells (3) | 0x05A7 |
| 0x10 | `SATBASE` | u8 | `0x80` OR `2*first_sprite_slot` i.e. `0x80+2*slot` (walker slot 4 → 0x9C → SAT slot 14) | 0x04BB, 0x055B |
| 0x11 | `SPECIES` | u8 | species to hatch into (latch written by 0x07B8, promoted into `+0x00` at 0x1D3C); also the "restore map cells" flag the 0x18BD pass tests | 0x07B8, 0x1D3C, 0x18CC |
| 0x12/13 | `VX` | 8.8 | horizontal velocity, **integer byte first** | 0x1EF4 |
| 0x14/15 | `VY` | 8.8 | vertical velocity, integer byte first | 0x1EF4 |
| 0x16 | `TIMER16` | u8 | egg hatch countdown; unused by state 5 | 0x1D0E, 0x1D33 |
| 0x17 | `FLAGS3` | u8 | see below | — |
| 0x18 | `JUMP_B` | u8 | probe counter `b` of the last jump (1..5) | 0x20ED |
| 0x19 | `TAKEOFF_Y` | u8 | Y at the moment of take-off | 0x2115 |
| 0x1A | `PROBE_COL_A` | u8 | probe column offset A (5) | 0x1F3F, 0x209A… |
| 0x1B | `BODY_Y_OFF` | u8 | body-Y bias (0 for state 5) | 0x1F2C |
| 0x1C | `BODY_H` | u8 | body height (0x17 = 23) | 0x1F38, 0x2155 |
| 0x1D | — | u8 | not used by state 5 (set by the egg/other species) | 0x07AD |
| 0x1E | `PROBE_COL_B` | u8 | probe column offset B (0x0A = 10) | 0x1F4B, 0x1F57 |
| 0x1F | `SPAWN_REC` | u8 | spawn entity-record index written by 0x07A2; indexes the 0xCB83+16n group record | 0x07A2 |
| 0x20 | `SPAWN_BATCH` | u8 | copies in this spawn batch, written by 0x07A7 | 0x07A7 |
| 0x21 | `BODY_ROW_SEL` | u8 | 0 → rising body probe row = 9; non-zero → 0; set to 1 by 0x1DA9, cleared by 0x050F/0x0520 | 0x1FCE, 0x1DA9 |

`FLAGS3` (`ix+0x17`) `[STATIC]`:

| bit | alias | set by | cleared by | meaning |
|---|---|---|---|---|
| 0 | `DIR` | init 0x2179/hatch, turn 0x206D | turn 0x206D | 1 = +X (right), 0 = −X (left) |
| 1 | `FALLING` | 0x1F10 (vy+gravity == 0 or overflow), toggled 0x200E | 0x20F0 (`and 0xED`) | vy ≥ 0 |
| 2 | `NO_CEILING_BOUNCE` | init 0x2179/0x217C (`or 4`) | — | 1 = ceiling hit zeroes vy instead of mirroring it; **always 1 for state 5** |
| 3 | — | — | — | never set for state 5 (hatch keeps only bit0) |
| 4 | `REJUMP` | 0x2058 (`or 0x10`) | 0x20F0 (`and 0xED`), never by 0x206A | re-jump latch |
| 5 | `NO_PROBE` | egg 0x1CF8 | — | 1 = `l1ef4h` returns before all probes; always 0 for state 5 |
| 6 | `WALL_HIT` | 0x1FC1 | 0x1F21 (every `l1ef4h` call), 0x206F | airborne leading-edge hit |
| 7 | `AIRBORNE` | 0x210B (`or 0x80`) | 0x1F85 | 1 = in flight |

`[EMULATOR-CONFIRMED]` sample record, `/workspace/d_play/f01400.bin` slot 4
(0xC2C0):
`05 01 01 02 00 05 0A 01 | 00 47 B0 27 | 2B D3 02 03 9C 05 01 00 01 E0 |
00 07 05 20 05 00 17 01 0A 00 01`
= state 5, initialised, anim mode 1, 2 frames, frame 0, timer 5/10, facing 1,
X 71.69, Y 39.688, script 0xD32B (advanced by 3), w 2, h 3, SAT base slot 14,
active, vx +0x0100, vy 0x01E0, flags3 0x07, b 5, take-off Y 0x20, probe cols
5/10, body height 0x17.

---

## 3. Global scratch bytes used by the handler

| addr | alias | meaning |
|---|---|---|
| 0xC027 | `MOVEFLAGS` | bit7 = enable off-screen despawn test, bit6 = screen-space object (SAT uses the raw coordinate) *and* freeze movement, bit4 = move despite bit6. **Never written by the walker path** (stays 0). |
| 0xC028/29 | `DX` | per-frame horizontal delta, 8.8, integer byte first |
| 0xC02A/2B | `DY` | per-frame vertical delta, 8.8, integer byte first |
| 0xC022 | `HSCROLL` | horizontal scroll added to world X for the shadow SAT (0x055B) |
| 0xC025 | `SPRITE_Y_BIAS` | bias added to world Y for the shadow SAT (0x04BB), `-(0xC023) - 0x20` (0x0457–0x045E); −48 in round 1 |
| 0xC080 | `SFX` | sound-request byte |
| 0xC016 | `GAMESTATE` | low nibble = **0-based** index into table 0x00C5 (0x00B6–0x00C0), bit7 = "state initialised" |

`DX`/`DY` are produced by the object handler and consumed by `sub_0471h`, which
then zeroes both (0x048B, 0x048E) and `0xC027` (0x0491). `[STATIC]`

`0xC016` during play is **0x83** → index 3 → handler 0x0D68 → `sub_0d6eh`
(0x0D6E) which runs the whole play frame (spawn scheduler, player input, `OBJECT_UPDATE`,
camera probes, TIME drain). The other entries that matter here: 4 = 0x32B8 (round clear),
5 = 0x31BF (player death), 6 = 0x361B (game-over screen). `[EMULATOR-CONFIRMED]`
(`/workspace/d_play/f01400.bin`: 0xC016 = 0x83, enemies present and walking).

---

## 4. Helper routines used by the handler

### 4.1 `sub_0646h` (0x0646) — map-cell address

Inputs `d` = world Y, `e` = world X, `b` = signed row offset, `c` = signed
column offset; output `hl` = address of the map cell.

```python
def cell(d, e, b, c):                       # 0x0646
    col = ((e + c) & 0xFF) >> 3 & 0x1F      # add a,c; rra rra rra; and 0x1F
    row = (d + b) & 0xFF                    # add a,b (8-bit)
    if row >= 0xE0:                         # vertical torus, 224 px
        row = (row + (0xE0 if (b & 0x80) else 0x20)) & 0xFF
    return 0xC800 + ((row & 0xF8) * 4) + col   # (row&0xF8)<<2 == row_tile*32
```

The map is 32 columns × 28 rows = 896 bytes at 0xC800..0xCB7F
(`RLE_LEVEL_DECODE` 0x0B77 writes it; `rom_layout.md`). `[STATIC]`

**Solidity test** used everywhere in this handler is *bit 7 of the cell*
(`ld a,(hl); rla` → carry). Level data only produces 0x00 (empty), 0x80 and
0x83 (both solid), plus 0x81/0x82 markers written by `RLE_MARKERS_SCAN`
(0x0BB1). Decoding round 1's stream at 0x68DC gives 769 × 0x00, 115 × 0x83,
12 × 0x80. `[STATIC]` (consistent with the player's own test at 0x3095:
`sub 0x80; jr c` → empty).

### 4.2 Pre-checks at the top of 0x2020 (not locomotion)

* `sub_069dh` (0x069D) — bullet scan over records 0xC230/0xC260/0xC290
  (`b = 3`, stride 0x30): requires `(iy+0x00) == 0x0C` (bullet), bullet
  `X - enemy X ∈ [0,8)`, `bullet Y + 6 ≥ enemy Y + (ix+0x1B) + 4` and
  `enemy Y + 0x17 ≥ bullet Y + 1`; on a hit it writes `(iy+0x00)=0x0E`,
  `res 0,(iy+0x01)`, `0xC080 = 0x8A` and returns `b ≠ 0`. `b ≠ 0` at 0x202A
  diverts to **0x1D69** (shot/shrink entry: `(ix+0x00)=0x0F`,
  `vx = ±0x0200`, `DY = +0x0400`, direction taken from the bullet's
  `(iy+0x17)` bit 0). Full shot behaviour is another module. `[STATIC]`
* `sub_066bh` (0x066B) — reads the *previous frame's* shadow SAT through
  `ix+0x10`: sprite X must be in `[0x73,0x7D)` (0x0671/0x0674) and sprite Y
  `< 0x63` (0x067C), then `sprite Y + (ix+0x1C) ≥ 0x5F` (0x0683). On overlap:
  if `(ix+0x00) == 0x0F` → `set 4,(ix+0x01)` (0x0698), else
  `0xC016 = 5`, `0xC080 = 0x8D` (0x068D/0x0692). Consequence of the `0xC016`
  write is `[UNKNOWN]` (clearing bit 7 of the state byte inside state 3);
  it is not part of locomotion. `[STATIC]`

Both are called unconditionally by 0x2020, i.e. also while airborne.

---

## 5. Frame order (the pipeline the ROM actually executes)

```text
once per frame, main state 3 (0x0D68 -> sub_0d6eh 0x0D6E):
  0x0D70  call 0x0175                      (delay/refresh helper)
  0x0D73  call sub_071dh                   egg spawner (needs a free record)
  0x0D76  call 0x175A                      player input -> slot-0 intent + shot spawn
  0x0D79  call sub_18e8h                   OBJECT_UPDATE:
             for each record: handler (0x2020 ...) -> sets DX/DY
                              call sub_0471h  -> integrate X/Y, place sprites,
                                                 advance sprite script
  0x0D7C  call sub_1864h / 0x0D7F sub_189fh  player state 8<->10 switches
  0x0D82  jp 0x1492                        round-clear / timer handling
```

`[STATIC]`. `OBJECT_UPDATE` has exactly two call sites in the ROM: 0x0D79
(above) and 0x3629, in the **state-6 (0x361B) game-over screen**, whose init at 0x388E
draws the "PLAYER 1 …" text from 0x344C/0x347C. The state-5 handler 0x31BF — which
`ram_map.json` calls the play state — never calls it; it is the player-death sequence
(0x31E0 sets slot 0 to state 0x0B, then 0x3204 copies the continue image to 0xD100).

Within one record, one frame is therefore:

```text
handler 0x2020
  ├─ not initialised      -> 0x2155 init (returns; sub_0471h then loads the
  │                          sprite script and sets FLAGS1.bit0)
  ├─ FLAGS1.bit2 (landed) -> 0x2060 landing service (turn or re-jump or walk)
  ├─ FLAGS3.bit7          -> 0x1EF4 airborne physics
  └─ else                 -> 0x2094 walk step + ground probe
                             -> 0x20C0/0x20D3 leading-edge probe
                             -> 0x2123 upward probe
                             -> 0x206A turn | 0x20F0 jump | plain walk
sub_0471h
  ├─ ANIM_MODE.bit2 set   -> skip integration
  ├─ else Y += DY (torus 224), X += DX (torus 256), place sprites
  └─ sprite script step (0x057F) + pattern copy
```

Key ordering facts `[STATIC]`:

* The walk step is *stored* into `DX` at 0x209A before the probes but is
  *applied* only by `sub_0471h` after the handler returns.
* Every airborne probe in `l1ef4h` samples the **pre-integration** Y
  (`ix+0x0B`), because integration happens later.
* The jump frame and the turn frame move zero pixels: 0x20F0 writes
  `DX = 0` (0x20F0 `ld hl,0; ld (0xC028),hl`) and 0x206A returns before 0x209A.
* The landing frame *does* move (X by vx, Y by 0 or the snap value); the
  turn/walk decision for the frame after landing happens in 0x2060.

---

## 6. `l2020h` — top-level walker handler

```python
# 0x2020  l2020h
def handler_2020(ix):
    if (ix[0x01] & 0x01) == 0:                  # 0x2020 ld a,(ix+1); rra; jp nc
        init_2155(ix)                            # 0x2155
        return
    b = bullet_scan_069d(ix)                     # 0x2027
    if b != 0:                                   # 0x202A or a; jp nz,0x1D69
        shot_entry_1d69(ix)
        return
    screen_overlap_066b(ix)                      # 0x202F (side effects only)

    # 0x2032 l2032h
    if ix[0x01] & 0x04:                          # landed last frame
        landing_2060(ix)                         # 0x2060
        return
    if (ix[0x17] & 0x80) == 0:                   # not airborne
        walk_and_probe_2094(ix)                  # 0x2094
        return

    physics_1ef4(ix)                             # 0x203F call 0x1EF4
    a = ix[0x17]                                 # 0x2042
    if a & 0x80:                                 # 0x2045 still airborne
        return
    ix[0x01] |= 0x04                             # 0x2048 set "landed" flag
    if (a & 0x40) == 0:                          # 0x204C bit6 == wall hit?
        return
    if ix[0x0B] != ix[0x19]:                     # 0x2050..0x2056 Y != take-off Y
        return
    ix[0x17] = (a | 0x10) & 0xBF                 # 0x2058/0x205A set REJUMP, clear WALL_HIT
```

Note the ordering at 0x2048..0x205C: `FLAGS1.bit2` is set **before** the
wall-hit/re-jump test, and the test uses `a` = FLAGS3 as read *after*
`l1ef4h` (bit7 already cleared by 0x1F85). `[STATIC]`

---

## 7. `l2094h` — walk step, ground probe, leading-edge probe

```python
# 0x2094  l2094h
def walk_and_probe_2094(ix):
    DX = (ix[0x12] << 8) | ix[0x13]              # 0x2094..0x209A  DX = VX
    y, x = ix[0x0B], ix[0x09]
    feet = (y + ix[0x1C] + 4) & 0xFF             # 0x20A3  Y + 0x17 + 4 = Y+27

    if not solid(cell(y, x, feet, 5)):           # 0x20AA ld c,5 (literal!)
        goto l20ebh                              # 0x20B1 -> hop, b = 5
    if not solid(cell(y, x, feet, 10)):          # 0x20B6 ld c,0x0A (literal!)
        goto l20ebh                              # 0x20BD -> hop, b = 5

    # 0x20C0  l20c0h  leading-edge column
    lead = 0x12 if (ix[0x17] & 0x01) else 0xFE   # 0x20C4/0x20C9  +18 / -2
    row  = 0x10                                  # 0x20C4 b = 0x10
    hl   = cell(y, x, row, lead)                 # 0x20CB
    for _ in range(ix[0x0F] - 1):                # 0x20D2 b = SPR_H-1 = 2
        if hl.byte & 0x80:                       # 0x20D3 bit 7
            goto l2123h                          # 0x20D5 solid at Y+16 or Y+24
        row, hl = step_down(hl, row)             # 0x20D7..0x20E5 (+0x20, wrap)
    if hl.byte & 0x80:                           # 0x20E8 solid at Y+32 only
        return                                   # plain walk, DX kept
    # fall through
    b = 5                                        # 0x20EB l20ebh  ledge hop
    goto l20edh
```

`step_down(hl, row)` is the row advance shared by 0x20D7 and 0x1FAF:

```python
def step_down(hl, row):                          # 0x20D7 / 0x1FAF
    row = (row + 8) & 0xFF                       # add a,8
    de = 0x0020                                  # next row, 32 cells
    if row >= 0xE0:                              # past row 27 -> wrap to row 0
        de = 0xFCA0                              # +0x20 - 0x380 (whole map)
        row = (row + 0x20) & 0xFF                # add a,0x20
    return row, hl + de
```

`[STATIC]`. The three probed rows are therefore Y+0x10, Y+0x18, Y+0x20
(+16/+24/+32). A solid cell at +16 or +24 enters `l2123h`; solid only at +32
means "floor continues ahead" and the walker just walks. Nothing solid at any
of the three means the floor ends → hop with `b = 5`.

Note the column constants: the **grounded** probes use hard-coded `c = 5` /
`c = 0x0A` (0x20AA, 0x20B6) and a hard-coded lead column (0x20C4/0x20C9); only
the **airborne** probes read `ix+0x1A` / `ix+0x1E` (0x1F3F, 0x1F4B, 0x1F57,
0x1F63, 0x1F93, 0x1F9E). For state 5 both sets are numerically 5 / 10, so the
geometry is identical, but a record whose `+0x1A/+0x1E` were changed would move
the *airborne* probes only.

## 8. `l2123h` — upward probe for a wall opening

```python
# 0x2123  l2123h
def probe_up_2123(ix):
    y, x = ix[0x0B], ix[0x09]
    row  = (ix[0x0F] - 1) * 8                    # 0x2129..0x2130  (h-1)*8 = 0x10
    lead = 0x12 if (ix[0x17] & 0x01) else 0xFE   # 0x2131..0x2139  +18 / -2
    hl   = cell(y, x, row, lead)                 # 0x213B
    b    = 4                                     # 0x213F
    for _ in range(4):                           # 0x2141
        if (hl.byte & 0x80) == 0:                # 0x2141 bit 7 == 0 -> opening
            goto l20edh                          # 0x2143 jump with this b
        de = 0xFFE0                              # 0x2145 one row up (-32 cells)
        if (row - 8) < 0:                        # 0x2148 sub 8; 0x214A jr nc
            de = 0x0360                          # 0x214C -0x20 + 0x380: wrap to row 27
        row = (row - 8) & 0xFF
        hl += de                                 # 0x214F
        b -= 1                                   # djnz 0x2150
    goto l206a                                   # 0x2152 all four rows solid -> turn
```

Rows probed, in order, with the counter value that is stored on success:
`Y+0x10 → b=4`, `Y+0x08 → b=3`, `Y+0x00 → b=2`, `Y-0x08 → b=1`. The first *open*
row wins. `[STATIC]`

## 9. Turn (0x206A) and jump start (0x20F0)

```python
# 0x206a  l206ah
def turn_206a(ix):
    ix[0x17] = (ix[0x17] ^ 0x01) & 0xBF          # 0x206A..0x2071 flip DIR, clear WALL_HIT
    ix[0x07] = ix[0x17] & 0x01                   # 0x2074/0x2076 FACING = DIR
    vx = (ix[0x12] << 8) | ix[0x13]              # 0x2079/0x207C
    vx = (0x10000 - vx) & 0xFFFF                 # 0x207F..0x2082 xor a; sbc hl,de
    ix[0x12], ix[0x13] = vx >> 8, vx & 0xFF      # 0x2084/0x2087
    # returns: DX untouched -> 0 -> no horizontal step this frame
```

```python
# 0x20ed  l20edh / 0x20f0  l20f0h
def start_jump(ix, b):                           # b = 1..5
    ix[0x18] = b                                 # 0x20ED  JUMP_B = b
    DX = 0                                       # 0x20F0  ld hl,0; (0xC028) = 0
    vy = JUMP_TABLE_2119[b - 1]                  # 0x20F6..0x2104  (LE, low then high)
    ix[0x15] = vy & 0xFF                         # 0x2100
    ix[0x14] = vy >> 8                           # 0x2105
    ix[0x17] = (ix[0x17] | 0x80) & 0xED          # 0x2108..0x210F set AIRBORNE,
                                                 #   clear FALLING and REJUMP
    ix[0x19] = ix[0x0B]                          # 0x2112/0x2115 TAKEOFF_Y = Y
```

`0x20EB` sets `b = 5` and falls into `0x20ED`; `0x2143` falls into `0x20ED`
with `b = 4..1`; the re-jump path (0x208B → 0x2092) jumps to `0x20F0` with
`b = JUMP_B`, i.e. it re-uses the counter of the previous jump.

## 10. `l2060h` / `l208bh` — landing frame service

```python
# 0x2060  l2060h
def landing_2060(ix):
    ix[0x01] &= ~0x04                            # 0x2060 clear "landed"
    if (R & 0x03) == 0:                          # 0x2064 ld a,r / and 3 / jr nz
        turn_206a(ix)                            # 1st of 4 nominal
        return
    # 0x208b  l208bh
    b = ix[0x18]                                 # 0x208F
    if ix[0x17] & 0x10:                          # 0x208B REJUMP latch
        start_jump(ix, b)                        # 0x2092 -> 0x20F0
        return
    walk_and_probe_2094(ix)                      # fall through into 0x2094
```

`R` is the Z80 refresh register (section 12).

---

## 11. `l2155h` — walker init (runs on the first frame after hatching)

```python
# 0x2155  l2155h
def init_2155(ix):
    ix[0x1C] = 0x17                              # 0x2155 body height 23
    ix[0x05] = 0x0A                              # 0x2159 anim timer
    ix[0x06] = 0x0A                              # 0x215D anim reload
    ix[0x0C] = 0x28 ; ix[0x0D] = 0xD3            # 0x2161/0x2165 script ptr 0xD328
    ix[0x02] = 0x05                              # 0x2169 bit2 (load script) + bit0
    y = (ix[0x0B] - 8) & 0xFF                    # 0x216D..0x2174
    if (ix[0x0B] - 8) < 0: y = (y - 0x20) & 0xFF #   wrap by 224
    ix[0x0B] = y                                 # Y -= 8
    ix[0x17] |= 0x04                             # 0x2179/0x217C NO_CEILING_BOUNCE
    if ix[0x17] & 0x01:                          # 0x2181
        ix[0x12], ix[0x13] = 0x01, 0x00          # 0x2186 vx = +0x0100 = +1 px/f
    else:
        ix[0x12], ix[0x13] = 0xFF, 0x00          # 0x218F vx = -0x0100 = -1 px/f
    return
```

Init does **not** set `FLAGS1.bit0`; that is done by the sprite-script load in
the *same* frame's `sub_0471h` (0x0597 → 0x05C0 `set 0,(ix+001h)`), which is why
the handler visits 0x2155 exactly once. It also does not touch `VY`
(0x1EF4/`VY` keep the value the egg left, but the first airborne frame
overwrites it). `[STATIC]`

Note the deliberate asymmetry with the egg: the egg's init (0x1D15) leaves
`ix+0x1C = 0x0F` (set at hatch, 0x1D4F); the walker init replaces it with 0x17.

### 11.1 Where the walker comes from (context)

`sub_071dh` (0x071D, called at 0x0D73) finds an entity record with a remaining
count and spawns **state 0x11** eggs from free records ≥ 0xC2C0 via
`sub_07d3h`/`sub_079ch`; `sub_079ch` copies species → `+0x11`, X → `+0x09`,
Y → `+0x0B`, sets `(iy+0x00) = 0x11`, `(iy+0x11) = species`,
`(iy+0x1D) = ((l-b)<<2)+1`. The egg handler 0x1CF2 sets `FLAGS3.bit5`,
`vx = ±0x0100`, `VY = 0xFE80` (−1.5 px/f), `TIMER16 = 0x10`, script 0x2016
(w=1,h=1,1 frame) and calls only `l1ef4h` (no probes, because of bit5) for 16
frames; then 0x1D33 hatches:

```text
0x1D3C  (ix+0x00) = (ix+0x11)        ; <- species (5 for round 1)
0x1D3F  (ix+0x02) = 0
0x1D43  (ix+0x01) = 0                ; forces the 0x2155 init next frame
0x1D47  (ix+0x07) = 1
0x1D4B  (ix+0x1B) = 0
0x1D4F  (ix+0x1C) = 0x0F
0x1D53  (ix+0x1A) = 5
0x1D57  (ix+0x1E) = 0x0A
0x1D5B  (ix+0x17) &= 0x01            ; keep only DIR
0x1D63/0x1D64  if DIR == 0: (ix+0x07) = 0
```

`[STATIC]`; the egg record contents (`+0x11 = 5`, `+0x16 = 0x0E`, `+0x17 =
0x20`) are also `[EMULATOR-CONFIRMED]` (`f01400.bin` slot 5 = 0xC2F0).

---

## 12. `l1ef4h` — airborne physics

Called from 0x203F (walker) and 0x1D36 (egg). `c` holds `FLAGS3`; `d`/`e`
hold Y/X.

```python
# 0x1ef4  l1ef4h
def physics_1ef4(ix):
    DX = (ix[0x12] << 8) | ix[0x13]              # 0x1EF4..0x1EFA  DX = VX
    hl = (ix[0x14] << 8) | ix[0x15]              # 0x1EFD/0x1F00  vy
    c  = ix[0x17]
    hl = hl + 0x0030                             # 0x1F06..0x1F0A gravity, 8.8
    if hl == 0 or carry:                         # 0x1F0C jr z / 0x1F0E jr nc
        c |= 0x02                                # 0x1F10 FALLING
        # carry == (old vy in 0xFFD0..0xFFFF) == the frame vy becomes >= 0
    if (c & 0x02) and (hl >> 8) >= 5:            # 0x1F12 bit1 / 0x1F17 cp 5
        pass                                     # 0x1F19 -> do not store vy
    else:
        ix[0x14], ix[0x15] = hl >> 8, hl & 0xFF   # 0x1F1B store vy (clamped)
    c &= ~0x40                                   # 0x1F21 clear WALL_HIT
    ix[0x17] = c                                 # 0x1F23
    DY = hl                                      # 0x1F26 0xC02A = NEW vy
    if c & 0x20:                                 # 0x1F29 NO_PROBE (egg only)
        return
    y, x = ix[0x0B], ix[0x09]                    # 0x1F2C/0x1F2F
    if (c & 0x02) == 0:
        rising_probe(ix, y, x, c)                # 0x1F35 -> 0x1FCC
    else:
        falling_probe(ix, y, x, c)               # 0x1F38
    wall_probe(ix, y, x)                         # 0x1F89
```

**Gravity** is `+0x30` per frame in 8.8 = 0.1875 px/frame². `[STATIC]`
`FALLING` (bit 1) is therefore a *latch*, not a per-frame comparison: it is set
on the single frame the 16-bit add carries out of 0xFFxx (i.e. the frame vy
becomes ≥ 0), and only 0x200E (ceiling hit) toggles it back. A record that is
falling and is later given a negative vy by 0x20F0 has bit 1 cleared there
(`and 0xED`). `[STATIC]`
`[EMULATOR-CONFIRMED]` (`f00618`: 0xFE10 → `f00619`: 0xFE40 → … +0x30 each
frame).

**Terminal behaviour** (0x1F12): once `FALLING` is set and the integer byte of
the *new* vy is ≥ 5 (i.e. vy ≥ 0x0500 = 5 px/frame) the store to `ix+0x14/15`
is skipped — the record keeps the old velocity — **but `DY` still receives the
new, unclamped value**, so the object keeps accelerating on screen. `[STATIC]`
The cap therefore affects only what a later `l1ef4h` call starts from. For
state 5 in a normal arc this is never reached (a ledge hop peaks at ~10 px, a
wall jump at ~45 px).

### 12.1 Falling branch (0x1F38)

```python
def falling_probe(ix, y, x, c):                  # always ends in wall_probe()
    feet = (y + ix[0x1C]) & 0xFF                 # 0x1F38  Y + 0x17 = Y+23
    if solid(cell(y, x, feet, ix[0x1A])):        # 0x1F42 col A (5)
        land_now()                               # 0x1F47 -> 0x1F7E
        goto wall_probe
    if solid(cell(y, x, feet, ix[0x1E])):        # 0x1F4E col B (10)
        land_now()                               # 0x1F53 -> 0x1F7E
        goto wall_probe
    if solid(cell(y, x, feet + 8, ix[0x1E])):    # 0x1F5A b=8, col B
        snap = 7 - ((feet + 1) & 7)              # 0x1F6D  a=(d+1); cpl; and 7
        if snap < (DY >> 8) + 1:                 # 0x1F73 inc h; cp h
            DY = snap << 8                       # 0x1F7B/0x1F80 clamp movement
            land_now()
        # else 0x1F78 jp nc -> no clamp
        goto wall_probe
    if solid(cell(y, x, feet + 8, ix[0x1A])):    # 0x1F61 b=8, col A
        snap = 7 - ((feet + 1) & 7)              # 0x1F6D
        if snap < (DY >> 8) + 1:
            DY = snap << 8
            land_now()
        goto wall_probe
    goto wall_probe                              # 0x1F6B jr nc -> 0x1F89

def land_now():                                  # 0x1F7E/0x1F80/0x1F85
    DY = 0                                       # hl = 0 -> (0xC02A) = 0
    ix[0x17] &= ~0x80                            # AIRBORNE = 0
```

`[STATIC]`. Two probe rows: the feet row `Y+0x17` (immediate landing, no
movement) and `Y+0x1F` (= feet+8, "platform 8 px below" → clamp to the pixel
row above it). The clamp `7 - ((feet+1) & 7)` moves the object down by 0..7 px
so the feet stop at the last pixel above the tile row; it is only applied when
it is smaller than `vy_int + 1` (0x1F77 `cp h` / 0x1F78 `jp nc`), i.e. when the
snap is actually shorter than the pending fall.

### 12.2 Rising branch (0x1FCC)

```python
def rising_probe(ix, y, x, c):                   # 0x1FCC, ends in wall_probe()
    b = 9 if ix[0x21] == 0 else 0                # 0x1FCC..0x1FD6 body row
    if solid(cell(y, x, b, ix[0x1A])):           # 0x1FDB col A (5)
        ceiling_hit()                            # 0x1FDF -> 0x1FEF
        goto wall_probe
    if solid(cell(y, x, b, ix[0x1E])):           # 0x1FE7 col B (10)
        ceiling_hit()                            # 0x1FEC -> 0x1FEF
    goto wall_probe                              # 0x1FEC jp nc -> 0x1F89

def ceiling_hit():                               # 0x1FEF
    vy = DY                                      # 0x1FEF
    DY = 0                                       # 0x1FF6
    vy = (0x10000 - vy) & 0xFFFF                 # 0x1FFB/0x1FFC sbc hl,de
    if ix[0x17] & 0x04:                          # 0x2001 NO_CEILING_BOUNCE
        vy = 0                                   # 0x2005
    ix[0x14], ix[0x15] = vy >> 8, vy & 0xFF      # 0x2008/0x200B
    ix[0x17] ^= 0x02                             # 0x200E toggle FALLING
    # then 0x2013 -> 0x1F89 (wall probe still runs)
```

`[STATIC]`. Because `NO_CEILING_BOUNCE` is always set for state 5 (init 0x2179–0x217E),
a ceiling/body hit sets `vy = 0`, clears `DY` and toggles `FALLING` — it does
**not** mirror the velocity. `ix+0x21` is 0 for walkers: it is only ever set by
other species (0x1DA9, 0x23F4) and by the despawn path 0x0520, and RAM is
cleared at reset (0x0078). So the body row is 9 → probe row `Y+9`. `[STATIC]`

### 12.3 Airborne leading-edge probe (0x1F89)

```python
def wall_probe(ix, y, x):                        # 0x1F89
    b = 9 if ix[0x0F] != 1 else 8                # 0x1F8A..0x1F92 (SPR_H == 1 -> 8)
    col = (ix[0x1A] - 2) if (ix[0x17] & 0x01) == 0 else (ix[0x1E] + 2)
                                                 # 0x1F93..0x1FA2  3 / 12
    hl = cell(y, x, b, col)                      # 0x1FA3
    row = b
    for _ in range(ix[0x0F]):                    # 0x1FA8 b = SPR_H = 3
        if hl.byte & 0x80:                       # 0x1FAB
            ix[0x17] |= 0x40                     # 0x1FC1 WALL_HIT
            DX = 0                               # 0x1FC5/0x1FC8 no horizontal step
            return
        row, hl = step_down(hl, row)             # 0x1FAF..0x1FBD
    return                                       # no wall -> DX stays = VX
```

Rows probed: `Y+9`, `Y+0x11`, `Y+0x19` (+9/+17/+25) at column `X+3` (dir 0) or
`X+12` (dir 1). This probe runs **after** the vertical branches, including
after a ceiling hit (0x2013 → 0x1F89) and after a landing (0x1F85 → 0x1F89).
`[STATIC]`

---

## 13. `sub_0471h` — position integration, sprite placement, animation

```python
# 0x0471  sub_0471h
def integrate(ix):
    dx  = (0xC028 << 8) | 0xC029                 # 0x0471 ld bc,(0xC027): b=(0xC028)
    flg = 0xC027                                 #   c = MOVEFLAGS
    if ix[0x02] & 0x04:                          # 0x0475 ANIM_MODE.bit2
        goto draw                                # 0x0485
    if flg & 0x40:                               # 0x047B freeze?
        if flg & 0x10:                           # 0x0495 but move anyway?
            goto move
        goto draw
move:
    # ---- vertical, 0x049D
    dy = (0xC02A << 8) | 0xC02B                  # 0x049D
    y  = (ix[0x0A] | (ix[0x0B] << 8)) + dy       # 0x04A1..0x04A7
    ix[0x0A] = y & 0xFF                          # sub-pixel
    yp = (y >> 8) & 0xFF
    if yp >= 0xE0:                               # 0x04AE vertical torus = 224
        yp = (yp + (0xE0 if (dy >> 15) else 0x20)) & 0xFF
    ix[0x0B] = yp                                # 0x04B8
    place_y_sprites(ix)                          # 0x04BB sub_04bbh
    # ---- horizontal, 0x053D
    x  = (ix[0x08] | (ix[0x09] << 8)) + dx       # 0x053D..0x0546
    if flg & 0x80:                               # 0x0547 off-screen test enabled
        if ((HSCROLL + (x >> 8) + 5) & 0xFF) < 0x0A:
            despawn(ix)                          # 0x0553 -> 0x050F
            return
    ix[0x08] = x & 0xFF                          # 0x0555
    ix[0x09] = (x >> 8) & 0xFF                   # 0x0558  horizontal torus = 256
    place_x_sprites(ix)                          # 0x055B sub_055bh
draw:
    sprite_script_step(ix)                       # 0x057F sub_057fh
    DX = DY = 0 ; MOVEFLAGS = 0                  # 0x0488..0x0491
    return
```

`[STATIC]`. Details:

* X/Y are 8.8 little-endian (`sub-pixel` low byte first) while `VX`/`VY` are
  8.8 integer-byte-first; `DX`/`DY` follow `VX`/`VY` (integer first).
* Horizontal wrap is a free mod-256 (8-bit add). Vertical wrap is explicit at
  0xE0 = 224 px = 28 rows, and the correction depends on the sign of `DY`:
  downward `+0x20`, upward `+0xE0` (i.e. `-0x20` mod 256) — both reduce to
  `mod 224` for the valid ranges.
* The walker never sets `MOVEFLAGS`, so the despawn test at 0x0547 is inactive
  for it. `[STATIC]`
* `sub_04bbh` places Y values into the shadow SAT `0xC600 + slot` (one byte per
  slot, `SPR_W` consecutive slots per row, `+8` per row) using
  `Y_screen = SPRITE_Y_BIAS(0xC025) + Y` with wrap at 0xC0 (add 0x20);
  `sub_055bh` places X into `0xC680 + 2*slot` (stride 2, `+8` per row) using
  `X_screen = HSCROLL(0xC022) + X`. `[STATIC]`, values
  `[EMULATOR-CONFIRMED]` (slot 14 at `f01400`: SAT Y 0x17 = 39 − 16,
  SAT X 0x2C = 71 + 0xE5 mod 256).

### 13.1 Sprite script / animation

```python
# 0x057f  sub_057fh
def sprite_script_step(ix):
    if ix[0x02] & 0x04:                          # 0x0582 load next command
        goto load_command                        # 0x0597
    mode = ix[0x02] & 0x03                       # 0x0586
    if mode == 0: return                         # static
    if mode == 1:                                # 0x062A table[0] = 0x05D6
        frame = tick(ix)                         # 0x061C
        if frame is None: return                 # timer not expired
        frame = (frame + 1) % ix[0x03]           # 0x05DA..0x05E0
    elif mode == 2:                              # 0x062A table[1] = 0x05C7
        frame = tick(ix)
        if frame is None: return
        frame = (frame - 1) % ix[0x03]           # 0x05CB..0x05D3
    else:                                        # 0x062A table[2] = 0x05E7
        ix[0x02] = 0                             # 0x05E7 stop
        frame = ix[0x04]
    ix[0x04] = frame                             # 0x05E1
    copy_patterns(ix)                            # 0x05EB l05ebh
    return

def tick(ix):                                    # 0x061C
    ix[0x05] -= 1
    if ix[0x05] != 0: return None
    ix[0x05] = ix[0x06]                          # reload
    return ix[0x04]

def load_command(ix):                            # 0x0597
    ix[0x02] &= ~0x04                            # 0x0597
    p = ix[0x0C] | (ix[0x0D] << 8)               # 0x059B/0x059E
    ix[0x0E] = mem[p+0]                          # width  in cells
    ix[0x0F] = mem[p+1]                          # height in cells
    ix[0x03] = mem[p+2]                          # frame count
    ix[0x04] = 0                                 # 0x05AF
    ix[0x0C], ix[0x0D] = (p+3) & 0xFF, (p+3) >> 8   # 0x05B4/0x05B7
    place_y_sprites(ix) ; place_x_sprites(ix)    # 0x05BA/0x05BD
    ix[0x01] |= 0x01                             # 0x05C0 initialised
    copy_patterns(ix)                            # 0x05C4

def copy_patterns(ix):                           # 0x05EB l05ebh
    offset = (ix[0x07] * ix[0x03] + ix[0x04]) * (ix[0x0E] * ix[0x0F])
    src = (ix[0x0C] | (ix[0x0D] << 8)) + offset  # 0x0607/0x060D
    dst = 0xC681 + (ix[0x10] & 0x7E)             # 0x060F..0x0612
    for i in range(ix[0x0E] * ix[0x0F]):         # 0x0614
        mem[dst] = mem[src] ; src += 1 ; dst += 2
```

`[STATIC]`. For the walker: `ix+0x03 = 2` frames, `ix+0x06 = 0x0A` → the frame
index changes every **10 frames**; `ix+0x0E/0x0F = 2/3` → 6 pattern bytes per
frame; `ix+0x07` selects the second block of 2 frames (mirrored art).
`[EMULATOR-CONFIRMED]` (`f01400` frame 0 → patterns 0x3B 0x39 3F 3D 43 41,
`f01410` frame 1 → 0x47 0x45 4B 49 4F 4D, X advances 71→81→91, 10 px/10
frames).

The script **data** for the walker lives at RAM `0xD328`
(`[EMULATOR-CONFIRMED]`: `02 03 02 | 38 3A 3C 3E 40 42 44 46 48 4A 4C 4E |
3B 39 3F 3D 43 41 47 45 4B 49 4F 4D`). That 27-byte block is not found in
`rom.bin` (not even XOR/ADD shifted) and no *direct* instruction reference to
0xD3xx exists, so its origin is `[UNKNOWN]` — but it is not a mystery address space:
the per-round art loader `0x1572` copies sprite scripts into RAM through the
run-length expander `0x15B9`, which stores with a plain `ld (de),a` (a RAM write, not a
VDP port write), and every other species' script pointer is in the same band
(0xD200 species 1, 0xD2D7 species 2, 0xD2EA species 3, 0xD266 species 4, 0xD2CC species 6,
0xD315 species 7). See `enemy-spawn-species.md` §13.3 for the loader and the still-undecoded
`0x15D4` descriptor bytes that select destination and length. Only the pointer
(0x2161/0x2165) and the selection rule are static.

---

## 14. Jump table at 0x2119 and the trigger → table mapping

`rom.bin` 0x2119: `E0 FB 40 FC C0 FC 40 FD 10 FE` → five 16-bit LE entries
(8.8 fixed point, negative = up):

| index | `b` (JUMP_B) | bytes | 8.8 | px/frame | triggered by |
|---|---|---|---|---|---|
| 0 | 1 | 0xFBE0 | −1056 | −4.125 | 0x2143 opening at row Y−8 (highest) |
| 1 | 2 | 0xFC40 | −960 | −3.75 | 0x2143 opening at row Y+0 |
| 2 | 3 | 0xFCC0 | −832 | −3.25 | 0x2143 opening at row Y+8 |
| 3 | 4 | 0xFD40 | −704 | −2.75 | 0x2143 opening at row Y+16 (lowest) |
| 4 | 5 | 0xFE10 | −496 | −1.9375 | 0x20EB ledge hop / nothing ahead |

`[STATIC]` for the table and mapping; `[EMULATOR-CONFIRMED]` for both ends:
`f00618` slot 4 `b = 5`, vy = 0xFE10; `f00666` slot 4 `b = 1`, vy = 0xFBE0.

Rise height implied by the 0x30 gravity step, `vy²/(2·0.1875)` px:
≈ 10 px (`b = 5`), ≈ 20 / 28 / 37.5 / 45 px (`b = 4/3/2/1`). Derived from the
`[STATIC]` table + gravity; the ROM's integer/sub-pixel accumulation makes the
observed apex a pixel or two lower.

Trigger → mapping summary (`[STATIC]`):

| condition | probe result | outcome |
|---|---|---|
| ground cell at `(X+5, Y+27)` not solid (0x20B1) | floor gone under column A | hop, `b = 5` (0x20EB) |
| ground cell at `(X+10, Y+27)` not solid (0x20BD) | floor gone under column B | hop, `b = 5` |
| leading edge solid at `Y+16` or `Y+24` (0x20D5) | wall in front | 0x2123 upward scan |
| 0x2123 finds an open row | opening at `Y+16/8/0/−8` | jump `b = 4/3/2/1` |
| 0x2123 all four rows solid (0x2152) | solid wall | turn (0x206A) |
| leading edge solid only at `Y+32` (0x20EA) | floor continues | walk on |
| nothing solid at `Y+16/24/32` | ledge ahead | hop, `b = 5` |

---

## 15. Horizontal speed and direction updates

`VX` is written in exactly three places on this code path `[STATIC]`:

1. init 0x2186 / 0x218F: `VX = +0x0100` if `FLAGS3.bit0` else `0xFF00`
   (i.e. ±1.0 px/frame in 8.8).
2. turn 0x2084 / 0x2087: `VX = −VX`.
3. (leaving state 5) shot entry 0x1D8D/0x1D90: `VX = ±0x0200` for the
   shrink state 0x0F.

There is **no per-frame speed source and no acceleration**: the walk speed is
the constant ±0x0100. `[STATIC]` `[EMULATOR-CONFIRMED]` (X 71 → 81 → 91 over
10 frames; landing frames step exactly 1 px).

`FACING` (`ix+0x07`) always mirrors `FLAGS3.bit0`: set at hatch (0x1D47/0x1D64)
and at turn (0x2076). It only selects the sprite block, never the motion.

---

## 16. Z80 `R` register randomness

```text
0x2064  ed 5f   ld a,r          ; A = refresh counter (bit 7 untouched)
0x2066  e6 03   and 3
0x2068  20 21   jr nz,0x208B    ; 3 of 4 -> no turn
```

* Branch taken to the **turn** (0x206A) only when `(R & 3) == 0`. `[STATIC]`
* Nominal probability 1/4, but `R` advances once per opcode fetch, so its low
  two bits are a deterministic function of the instruction path taken since
  reset — the distribution is *not* uniform and is correlated with the frame
  history. `[STATIC]`
* Measured: `/workspace/d_play` round 1 → 39 landings, **1** direction flip
  (≈2.6 %). `[EMULATOR-CONFIRMED]` A previous engine trace reported 37/203
  (≈18 %). `[EMULATOR-CONFIRMED, other capture]` Both differ from 25 %; do not
  treat the branch as an independent 1-in-4 RNG when matching traces.

---

## 17. Condensed per-frame pseudocode (walk → land → re-jump)

Same behaviour as §6 with the pre-checks folded away; the authoritative version
with every address is §6.

```python
def enemy_frame(ix):                              # called from OBJECT_UPDATE
    handler_2020(ix)                              # sections 6-11
    integrate(ix)                                 # section 13

def handler_2020(ix):                             # condensed
    if not initialised(ix): init_2155(ix); return
    if bullet_hit(ix): shot_entry_1d69(ix); return
    screen_overlap_066b(ix)
    if ix[0x01] & 0x04:                           # landed flag from last frame
        ix[0x01] &= ~0x04
        if (R & 3) == 0: turn_206a(ix); return
        if ix[0x17] & 0x10: start_jump(ix, ix[0x18]); return
        walk_and_probe_2094(ix); return
    if ix[0x17] & 0x80:                           # airborne
        physics_1ef4(ix)
        if ix[0x17] & 0x80: return                # still flying
        ix[0x01] |= 0x04                          # landed -> service next frame
        if (ix[0x17] & 0x40) and ix[0x0B] == ix[0x19]:
            ix[0x17] = (ix[0x17] | 0x10) & ~0x40  # re-jump latch
        return
    walk_and_probe_2094(ix)
```

Frame-by-frame consequence (all `[STATIC]`, motion confirmed on
`/workspace/d_play`):

| frame | handler path | DX | DY | motion |
|---|---|---|---|---|
| walk | 0x2094 → (probes) → return | VX | 0 | 1 px horizontally |
| turn | 0x206A | 0 | 0 | none |
| jump start | 0x20F0 | 0 | 0 | none (vy installed only) |
| airborne (rising) | 0x1EF4 rising | VX (0 on wall hit) | new vy | Y up, X forward |
| airborne (falling) | 0x1EF4 falling | VX (0 on wall hit) | new vy / 0 / snap | Y down |
| ceiling hit | 0x1FEF | VX | 0 | no vertical motion |
| landing | 0x1F85 + 0x2048 | VX | 0 | no vertical motion |
| landing service | 0x2060 | 0 | 0 | none |
| re-jump | 0x208B → 0x20F0 | 0 | 0 | none |

---

## 18. Contradictions with current engine comments / prior notes

1. **`analysis/ram_map.json` 0xC016 is inverted.** It says "0x85 during play /
   0x83 during non-play". The RAM dump during play is **0x83** → state 3 →
   0x0D68 → `sub_0d6eh` (the frame that runs `OBJECT_UPDATE`). 0x85 = state 5 →
   0x31BF = the **player-death sequence** (0x31E0 sets slot 0 to state 0x0B, 0x1B56 +
   0x0471 run the float, 0x3204 then copies the continue image); round clear is state 4
   (0x32B8, set at 0x0752). `[EMULATOR-CONFIRMED]`
2. **`game/enemy.py::_walk_and_probe` moves on the turn frame.** Its docstring
   claims "the landing turn … returns before it is set, so neither of those
   frames moves the enemy", but the code calls `self._turn()` and then falls
   through to `self.wx += step`, so the engine *does* step on the wall-turn
   frame. The ROM returns from 0x206A before 0x209A, so `DX` stays 0 and no
   step happens. `[STATIC]`
3. **`_bounce` compares the wrong Y.** `enemy.py` uses
   `y0 == int(self._ground_y)` (pre-integration Y of the landing frame), while
   the ROM compares `ix+0x0B` with `ix+0x19` at 0x2050 on the frame *after*
   landing, i.e. the post-integration Y. They differ whenever the landing frame
   moved by the snap value (0x1F6D). `[STATIC]`
4. **`ENEMY_SPEED_4_4 = 0x10` / "4.4 fixed point"** is a misnomer: the walker's
   vx is the 8.8 value 0x0100 (`ix+0x12/13`), not a 4.4 0x10. `[STATIC]`
5. `game/constants.py` says the airborne body row is `Y+9` with "ix+0x21 == 0
   keeps b=9" — correct, but note `ix+0x21` is never initialised for state 5;
   it is only 0 because RAM is cleared at reset (0x0078) and the despawn path
   (0x0520) zeroes it. Any code that recycles records must keep that invariant.
   `[STATIC]`
6. `game/enemy.py` note "the ROM has no separate enemy 'jump state'" is
   correct: state 5 never changes `ix+0x00` while jumping. `[STATIC]`
7. Earlier engine notes cite `0x1BB2`/`0x0500` as an enemy fall speed; 0x1BB2 is
   a **player** state handler and 0x0500 is the player's fall speed. The walker
   has no such constant — its fall is governed by gravity + the 0x1F12 store
   clamp. `[STATIC]`

---

## Appendix A — constants and tables (units)

| constant | value | unit | source |
|---|---|---|---|
| object record stride / count | 0x30 / 12 | bytes | 0x18EC/0x1901 |
| gravity | +0x0030 | 8.8 px/frame² (0.1875) | 0x1F06 |
| vy store clamp | integer byte ≥ 5 | 8.8 (≥ 5.0 px/frame) | 0x1F17 |
| walk speed `VX` | ±0x0100 | 8.8 (±1.0 px/frame) | 0x2186/0x218F |
| body height `BODY_H` | 0x17 | px (23) | 0x2155 |
| ground probe row | `Y + BODY_H + 4` = Y+27 | px | 0x20A3 |
| ground probe columns | +5, +10 (grounded: literals; airborne: `ix+0x1A`/`ix+0x1E`) | px | 0x20AA/0x20B6, 0x1F3F/0x1F4B |
| grounded edge columns | +0x12 (dir 1), −0x02 (dir 0) | px | 0x20C4/0x20C9 |
| grounded edge rows | +0x10, +0x18, +0x20 | px | 0x20C4 + 0x20D7 |
| upward probe rows | +0x10, +0x08, 0x00, −0x08 | px | 0x2129 + 0xFFE0 |
| rising body row | 9 (or 0 if `ix+0x21 ≠ 0`) | px | 0x1F8A/0x1FCE |
| falling feet row | `Y + BODY_H` = Y+23 | px | 0x1F38 |
| falling snap row | feet + 8 | px | 0x1F55/0x1F61 |
| snap distance | `7 − ((feet+1) & 7)` | px | 0x1F6D |
| airborne edge columns | +0x0C (dir 1), +0x03 (dir 0) | px | 0x1F97/0x1F9E |
| airborne edge rows | +9, +0x11, +0x19 | px | 0x1F8A + 0x1FAF |
| map origin / size | 0xC800 / 32×28 (896 B) | bytes | 0x0B77, 0x0646 |
| cell formula | `0xC800 + ((Y&0xF8)<<2) + ((X>>3)&0x1F)` | — | 0x0646 |
| solid test | cell bit 7 | — | 0x1F45, 0x20AF |
| horizontal torus | 256 | px | 0x0558 |
| vertical torus | 0xE0 = 224 (28 rows) | px | 0x04AE, 0x0646 |
| init Y shift | −8 (mod 224) | px | 0x216D |
| animation timer / reload | 0x0A / 0x0A | frames | 0x2159/0x215D |
| animation frames / size | 2 frames, 2×3 cells | — | 0xD328 script |
| landing-turn test | `(R & 3) == 0` | — | 0x2064 |
| jump table | 0x2119, 5 × 16-bit LE | 8.8 px/frame | 0x2119 |

## Appendix B — address index

| addr | routine / label | role |
|---|---|---|
| 0x00C5 | `STATE_DISPATCH_TABLE` | main-state jump table (state 3 = play) |
| 0x00FE | IRQ handler | VBlank housekeeping (no enemy updates) |
| 0x0471 | `sub_0471h` | integrate X/Y, place sprites, animate |
| 0x049D | `sub_049dh` | vertical integration + 224 wrap |
| 0x04BB | `sub_04bbh` | Y → shadow SAT |
| 0x050F | `l050fh` | despawn (clears state, Y=0xE0, 0x21=0) |
| 0x053D | `sub_053dh` | horizontal integration + 256 wrap |
| 0x055B | `sub_055bh` | X → shadow SAT |
| 0x057F | `sub_057fh` | sprite script step |
| 0x0597 | `l0597h` | load script command |
| 0x05C0 | — | `set 0,(ix+0x01)` initialised |
| 0x061C | `sub_061ch` | animation timer |
| 0x062A | — | animation-mode table (0x05D6/0x05C7/0x05E7) |
| 0x0646 | `sub_0646h` | map cell address |
| 0x066B | `sub_066bh` | screen-overlap side effect |
| 0x069D | `sub_069dh` | bullet scan |
| 0x071D | `sub_071dh` | egg spawner |
| 0x079C | `sub_079ch` | egg record init (species → +0x11) |
| 0x07D3 | `sub_07d3h` | find next free record |
| 0x0BE4/0x0BF6 | `ENTITY_LIST_COPY` | build 16-byte entity records |
| 0x0C39 | `ENTITY_TABLE_PRESET` | restore saved records (0xD100/0xD180) |
| 0x0CBD | `ENTITY_SPAWN` | place 3×3 block templates |
| 0x0CEE | `ENTITY_TYPE_TABLE` | 7 block templates (0x529D..0x52D3) |
| 0x0D68/0x0D6E | state 3 / `sub_0d6eh` | play frame |
| 0x0E7C | `sub_0e7ch` | play init (player record 0x08) |
| 0x18E8 | `OBJECT_UPDATE` | 12-record loop, dispatch + integrate |
| 0x1945 | `OBJECT_JUMPTABLE` | state → handler (state 5 → 0x2020) |
| 0x1CF2 | state 0x11 (egg/emerge) handler | scripted flight, 16-frame countdown |
| 0x1D33 | `l1d33h` | egg hatch → species |
| 0x1D69 | `l1d69h` | shot / shrink entry |
| 0x1EF4 | `l1ef4h` | airborne physics |
| 0x1F85 | `l1f85h` | clear AIRBORNE (landed) |
| 0x1F89 | `l1f89h` | airborne edge probe |
| 0x1FC1 | `l1fc1h` | WALL_HIT + DX = 0 |
| 0x1FCC | `l1fcch` | rising body probe |
| 0x1FEF | `l1fefh` | ceiling hit (vy → 0) |
| 0x2020 | `l2020h` | walker handler entry |
| 0x2032 | `l2032h` | state dispatch |
| 0x2060 | `l2060h` | landing service |
| 0x2064 | — | `ld a,r` landing-turn test |
| 0x206A | `l206ah` | turn |
| 0x208B | `l208bh` | re-jump or walk |
| 0x2094 | `l2094h` | walk + ground probe |
| 0x20C0 | `l20c0h` | leading-edge column select |
| 0x20D3 | `l20d3h` | leading-edge row loop |
| 0x20EB | `l20ebh` | ledge hop (b = 5) |
| 0x20ED | `l20edh` | store JUMP_B |
| 0x20F0 | `l20f0h` | jump start |
| 0x2119 | jump table | 5 × 16-bit 8.8 initial vy |
| 0x2123 | `l2123h` | upward opening probe |
| 0x2141 | `l2141h` | upward probe loop |
| 0x2155 | `l2155h` | walker init |
| 0x2186/0x218F | — | vx = ±0x0100 |
| 0x31BF | state 5 handler | entity-table scan / tally (no object updates) |
| 0x3629 | state 6 | `OBJECT_UPDATE` during round-clear |

## Appendix C — open questions

* ~~Origin of the 27-byte walker sprite script at RAM 0xD328~~ **RESOLVED**: it is
  produced by the per-round art loader `0x1572` (descriptor 4, species 5). The
  `0x15D4` descriptor packing is now decoded — `[3:5]` is the RAM destination,
  `[5]` the RLE length, `[6:8]` the RLE source — and the `0x15B9` expander writes
  it (see `enemy-spawn-species.md` §13.3). `tools/extract_enemy_banks.py` decodes
  it and `tools/test_enemy_banks.py` validates it against native RAM dumps for all
  50 rounds. `[STATIC]`
* Exact consequence of `0xC016 = 5` written by `sub_066bh` (0x068D) — the
  state byte's bit 7 is cleared inside state 3; effect not traced. `[UNKNOWN]`
* Species distribution per round (entity record byte +2) for rounds 2..101 —
  `analysis/level_data.json` disagrees with the ROM for later rounds;
  `[UNKNOWN]`. Only "high nibble → species, 8 → 7, < 6 ⇒ one enemy per block"
  is provable from 0x079C.
* Whether the *dice* object's species byte can ever be ≥ 8 or ≥ 9 in shipped
  data (→ species 9 would dispatch to the
  player handler) — `[UNKNOWN]`.
* The `R & 3` turn distribution across a long capture: 1/39 (this dump) vs
  37/203 (engine note); neither is 25 %. `[EMULATOR-CONFIRMED, sample-specific]`
