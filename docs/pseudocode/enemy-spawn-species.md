# Teddy Boy (SMS) — enemy spawning, species and type mapping

Static pseudocode documentation for the module **spawn / species / entity-type mapping**.
Companion modules: `enemy-core.md`, `enemy-locomotion.md`, `enemy-combat-lifecycle.md`
(this file only covers how entities come into existence, what they *are*, and how
their art is selected); start at the index in `docs/pseudocode/README.md`.

ROM: `Teddy Boy (USA, Europe).sms`, 32 768 B, CRC32 `2728FAA3`, no mapper
(0x0000–0x7FFF = ROM, 0xC000–0xDFFF = RAM). All addresses below are CPU
addresses, which equal ROM offsets for 0x0000–0x7FFF and RAM offsets for
0xC000–0xDFFF.

## 0. Provenance and tags

* **Primary source:** `/workspace/analysis/disasm/teddyboy.asm` (z80dasm 1.1.6
  linear disassembly, origin 0) cross-checked byte-for-byte against
  `/workspace/analysis/disasm/rom.bin`.
* **Cross-checks:** `analysis/ram_map.json`, `analysis/level_data.json`,
  `analysis/mechanics.md`, `analysis/rom_layout.md`, `analysis/rle.py`.
* **Emulator use:** `/workspace/d_play/fNNNNN.bin`
  (`VRAM(0x4000) | CRAM(32) | VDPREGS(16) | RAM(0x2000)`, RAM base 0xC000).
  Only used where the static code leaves a *value* ambiguous (runtime field
  contents, tick cadence). Never used to invent structure.
* Prior research in `/workspace/teddyboy-enemy-species` and the engine seeds in
  `game/dice.py` / `game/enemy.py` were treated as **hypotheses**; every claim
  kept here was re-derived from the disassembly. Section 16 lists what the
  hypotheses got wrong and why.

Tag legend:

| Tag | Meaning |
|---|---|
| `[STATIC]` | Proven by the instruction stream alone. |
| `[EMULATOR-CONFIRMED]` | Proven by the instruction stream *and* observed in the dumps. |
| `[PARTIAL]` | Structure proven, some field semantics still open. |
| `[UNKNOWN]` | No static or runtime evidence; do not guess. |

## 1. Vocabulary — three different things that all look like "type"

These three numbers are frequently conflated. They are independent fields.

| Concept | Stored where | Range | Meaning |
|---|---|---|---|
| **Entity type** (`etype`) | level data byte 0, low nibble → record `+0`; also `+7` | 0–15 in the field, **1–6 in shipped data** | *Which 3×3 block art is stamped into the map* **and** *how many monsters this record will hatch* (the pip count). Not a behaviour selector. |
| **Species** | level data byte 0, high nibble → record `+2` | **1–8 in shipped data** | *Which monster/behaviour set hatches*. Copied to object `+0x11`, then promoted into object `+0x00` (the state) when the hatch finishes — species *becomes* the state number 1–7. |
| **Object state** | object record `+0x00` | 0–0x3F (only 1–0x1C are defined) | Index into `OBJECT_JUMPTABLE` (0x1945): `state-1` selects a handler. 0 = free slot. Contains *both* engine states (0x08–0x1C) and, after hatching, the species number (1–7). `enemy-core.md` §2.3 has the full table. |

Consequences that matter:

* `entity type != species`. Round 1 uses `type 4 / species 5` (four times); round 2
  mixes `4/6`, `6/5`, `4/6`, `6/1`.
* `state == species` is only true for a *hatched, alive* monster. Before hatching
  the state is `0x11` (emerge); after being shot it is `0x0F` (shrunk); after
  escaping it is `0x10` (eyeball).
* The entity type doubles as the **spawn counter**: the scheduler decrements the
  record's `+0` once per hatched monster, so `+0` reaching 0 means "all monsters
  of this record are out". This is why a *depleted* record reads as "type 0" at
  runtime even though type 0 never appears in level data.

## 2. Where the data lives

### 2.1 RAM (all `[STATIC]` unless noted)

| Address | Size | Role |
|---|---|---|
| `0xCB80` | 1 | sentinel `0x45` written at round load (0x0E27); terminates the map scans |
| `0xCB81` | 1 | entity-record count for the round (copied from ROM, or from the continue image) |
| `0xCB82` | 6×16 | entity records, 16 B stride (source data is 3 B/record in ROM) |
| `0xC800` | 32×28 | playfield map, 1 byte/cell (`map_byte`, written to VRAM as the tile index) |
| `0xC200` | 12×0x30 | object records (players, bullets, monsters). Slot *n* at `0xC200+0x30n` |
| `0xC290` | — | start of the spawn allocator scan (see 8); slots 4–11 usable |
| `0xC041` | 2 | spawn budget: low byte = remaining spawns (init `0x08`), high byte = `0x1E` = the spawn-tick period; written as one word `0x1E08` at `0x0E8D` |
| `0xC042` | 1 | frames until the next spawn tick (same byte as `0xC041`+1, reloaded `0x28` at `0x0722`) |
| `0xC043` | 1 | spawn parity toggle (bit0 → object `+0x17`) |
| `0xC046` | 1 | "round finished, not all collected" flag |
| `0xC047` | 1 | count of escaped eyeballs (monsters that timed out) |
| `0xC032` | 2 | pointer to the record whose spawn is *pending* (consumed by VBlank 0x0D3B) |
| `0xC076` | 2 | current map-cell pointer used by the 3×3 blitter |
| `0xC01E` | 1 | bit0 = 1P continue preset valid, bit7 = 2P continue preset valid |
| `0xD000` | 4/record | per-copy spawn-delay band (see 7.3) |
| `0xD080` | 0x61 | 2P continue preset image — **never written by any instruction** `[STATIC]` |
| `0xD100` | 0x61 | 1P continue preset image (count + 6 records) `[EMULATOR-CONFIRMED]` |
| `0xD180` | 0x61 | 2P continue image written at 0x323C but never read |

### 2.2 ROM tables

| Address | Size | Role |
|---|---|---|
| `0x0EFB` | 51 words | level RLE pointer, index = round (0x0EFB+2·round); entry 0 unused |
| `0x0F61` | 50 words | per-round *art/pattern selector* pointer (read as `0x0F5F+2·round`) |
| `0x0CEE` | 7 words | `ENTITY_TYPE_TABLE` → 3×3 block art pointers (types 0–6 only) |
| `0x529D` | 7×9 B | the seven 3×3 block tile sets |
| `0x0C7A` | 8 B | background autotile table for *empty* cells (indexed by 3 neighbour bits) |
| `0x0D37` | 4 B | bottom-left corner tile of a placed block (indexed by 3 neighbour bits >> 1) |
| `0x0ED2` | 11 B | sprite-slot byte per object record 1–11 (record 0 uses the literal `0x8E` at 0x0E87) |
| `0x1945` | words | `OBJECT_JUMPTABLE`; `state-1` → handler (states 1–7 = species 1–7) |
| `0x15D4` | 8 B/entry | art descriptor table used by the per-round art loader 0x1572 |
| `0x0FF7`, `0x52DC`, `0x53EC`, `0x541C`, `0x5474`, `0x566C` | — | static pattern blobs loaded at round load (section 13) |

## 3. Round / level load pipeline

Entry: the round-load body at `0x0E0B` (reached from state handler 0x0DC3 →
0x0D99, i.e. the "start a round" state). Every step below is `[STATIC]`.

```python
def round_load(round_no):                    # 0x0E0B .. 0x0EA6
    clear(0xC020, 0xD03F)                    # 0x0E0B/0x0E11  ld hl,0xC020 / ld de,0xC021 /
                                             #   ld (hl),0 / ld bc,0x101F / ldir  (0x101F bytes)
    fill(0xC600, 0xC63F, 0xE0)               # 0x0E18  sprite Y staging = off-screen
    mem[0xCB80] = 0x45                       # 0x0E27  scan sentinel
    idx = round_no                           # 0x0E2A..0x0E3C
    if mem[0xC001] & 0x01:                   # 2P: use the second round counter
        idx = mem[0xC01A]                    # (hl = 0xC018 then +2)
    else:
        idx = mem[0xC018]
    if idx >= 0x33:                          # 0x0E36  cp 0x33
        idx -= 0x32                          # 0x0E3A  rounds 51..100 reuse 1..50
    mem[0xC052] = idx * 2                    # 0x0E51  kept for the art loader
    backdrop = ROM[0x0FC4 + idx]             # 0x0E40  per-round CRAM[0]
    vdp_cram0(backdrop)

    stream = word(0x0EFB + 2*idx)            # 0x0E54..0x0E5B
    rle_decode(stream)                       # 0x0B77  -> map at 0xC800
    entity_list_copy(terminator_addr)        # 0x0BE4 -> records at 0xCB82
                                             # (RLE_MARKERS_SCAN leaves the stream
                                             #  terminator address in DE)
    autotile_background()                    # 0x0C62
    entity_spawn_all()                       # 0x0CBD  stamps every 3x3 block
    blit_map_to_vram()                       # 0x0E68  hl=0xC800 de=0x3800 bc=0x1C20 -> 0x017F
    load_round_art()                         # 0x0E79 -> 0x1572
    init_object_records()                    # 0x0E7C..0x0EA6
```

### 3.1 RLE map decode — `0x0B77` `[STATIC]`

`HL` = stream pointer, `DE` = 0xC800. One control byte per step, no data bytes:

```python
def rle_decode(stream):                     # 0x0B77 RLE_LEVEL_DECODE
    de = 0xC800
    while True:
        c = mem[stream]; stream += 1
        if c == 0:                          # 0x0B7C  jr z,RLE_MARKERS_SCAN
            break
        if not (c & 0x80):                  # 0x0B83  skip c cells
            de += c
            continue
        n = c & 0x1F                        # 0x0B8B
        if c & 0x40:                        # 0x0B90  bit6: horizontal fill 0x80
            fill(de, n, 0x80); de += n
        elif c & 0x20:                      # 0x0B96  bit5+bit6 clear: vertical column 0x83
            for i in range(n):              # 0x0B9D  (hl)=0x83; hl+=0x20
                mem[de + i*0x20] = 0x83
            de += 1
        else:                               # 0x0BAA  horizontal fill 0x83
            fill(de, n, 0x83); de += n
    mark_platform_markers()                 # 0x0BB1 RLE_MARKERS_SCAN
```

`RLE_MARKERS_SCAN` (0x0BB1) walks the map upward from 0xC7FF until the `0x45` sentinel,
acting only on cells **equal to `0x80`** (other solid values such as `0x83` are skipped, not
terminating); for every `0x80` brick it writes `0x81` into the cell one row below (mod 28
rows) and `0x82` into the cell two rows below. So the tile set is: `0x80` brick, `0x83` solid
wall, `0x81`/`0x82` derived "platform below a brick" markers. Decoding round 1
independently gives 745 cells `0x00` (769 before the marker scan rewrites 24 of them),
12 × `0x80`, 115 × `0x83` and 12 × `0x81` + 12 × `0x82` after it.

The entity list starts at the first byte after the `0x00` terminator.

### 3.2 Entity list copy — `0x0BE4` `[STATIC]`

ROM records are 3 bytes; RAM records are 16 bytes. The expansion is exact:

```python
def entity_list_copy(term):                 # 0x0BE4; term = address of the RLE 0x00 byte
    if mem[0xC01E] & (1 if not (mem[0xC001] & 0x80) else 0x80):
        return entity_table_preset()        # 0x0C39  continue image (see 3.3)
    p = term + 1                            # 0x0BF7  HL -> count byte
    mem[0xCB81] = count = mem[p]; p += 1
    de = 0xCB82
    for i in range(count):
        b0, b1, b2 = mem[p], mem[p+1], mem[p+2]; p += 3
        type_   = b0 & 0x0F                 # 0x0C02
        species = b0 >> 4                   # 0x0C09  (4 x rlca + and 0x0F)
        off     = b1 | (b2 << 8)            # 0x0C12..0x0C16
        rec = [0]*16
        rec[0]  = type_                     # 0x0C04
        rec[2]  = species                   # 0x0C0F
        rec[3]  = b1                        # 0x0C13
        rec[4]  = b2                        # 0x0C16
        rec[5]  = ((b1 * 8) + 8) & 0xFF     # 0x0C1A..0x0C1F  = col*8+8  -> X
        rec[6]  = (off >> 2) & 0xF8         # 0x0C21..0x0C2A  = row*8    -> Y
        rec[7]  = type_                     # 0x0C2D  "required" pip count
        write(de, rec); de += 0x10
```

Field derivation (mod-256 arithmetic is intentional, not a bug):

* `rec[5] = (b1*8 + 8) & 0xFF = ((off & 0x1F) + 1) * 8` → **X pixel = (col+1)·8**
  (top-middle cell of the block). `[EMULATOR-CONFIRMED]` round 1 record 0:
  off=0xA3 (col 3) → rec[5]=0x20=32, and object `+0x09` starts at 32.
* `rec[6] = (off >> 2) & 0xF8 = (off >> 5) * 8` → **Y pixel = row·8**.
  `[EMULATOR-CONFIRMED]` rec[6]=0x28=40 (row 5) and object `+0x0B` reads 39
  (one pixel of movement) for that object.
* `rec[7] = type` = the required pip count (see 4).

Data facts re-derived independently for this review by re-running the `0x0B77` decoder and the
`0x0BE4` field split over the `0x0EFB` pointer table for rounds 1–50 `[STATIC]`:
227 records total, **count is 3–6 per round**, `row ∈ 0..25`, `col ∈ 0..29` — i.e. **no
shipped entity is placed in the last two rows/columns**, so the 3×3 block never has to wrap
in the real data. Only `types 1–6` and `species 1–8` occur.

### 3.3 Continue preset — `0x0C39 ENTITY_TABLE_PRESET` `[STATIC]`

When a player dies (not game over) the *current* 97-byte image
(`0xCB81`, count + 6×16) is copied to `0xD100` (1P) or `0xD180` (2P) by the
"continue" handler at `0x3204–0x3246`, and `0xC01E` bit0/bit7 is set. The next
round load then takes this path instead of the ROM list:

```python
def entity_table_preset():                  # 0x0C39
    src = 0xD100 if one_player else 0xD080  # 0x0C3B/0x0C40 (carry from b=1 / b=0x80)
    copy(0xCB81, src, 0x61)
    ix = 0xCB82
    for k in range(mem[0xCB81]):
        mem[ix+0] = mem[ix+7] - mem[ix+1]   # 0x0C54  remaining = required - collected
        ix += 0x10
```

This is the mechanism the engine calls the "pre-consumed entity list": the
records keep their `+7` required and `+1` collected counts, so the restart resumes
with the *remaining* monsters instead of re-hatching everything.
`0xD080` (the 2P branch source) has **no writer anywhere in the ROM** `[STATIC]`,
so in 2P the preset path yields an all-zero list (count 0). Recorded as a quirk,
not emulated.

### 3.4 Background autotile — `0x0C62` `[STATIC]`

```python
def autotile_background():                  # 0x0C62
    hl = 0xC7FF
    while True:
        hl += 1
        a = mem[hl]
        if a == 0x45: return                # sentinel
        if a & 0x80: continue               # solid cells untouched
        bc = neighbour_bits(hl)             # 0x0C82  (see 5.2)
        mem[hl] = ROM[0x0C7A + bc]          # 00 04 02 06 01 05 03 05
```

`0x0C7A` = `00 04 02 06 01 05 03 05` — the eight empty-cell variants selected by
the solidity of the cell below, the cell ±1 column and the cell above. This is
what produces map bytes `0x00`–`0x06`; it runs **before** the entity blocks are
stamped.

### 3.5 Entity spawn (bulk) — `0x0CBD` `[STATIC]`

```python
def entity_spawn_all():                     # 0x0CBD ENTITY_SPAWN
    a = mem[0xCB81]                         # count
    hl = 0xCB82
    while True:
        rec = hl
        type_ = mem[rec+0]                  # 0x0CC5
        off   = mem[rec+3] | (mem[rec+4] << 8)
        cell  = 0xC800 + off                # 0x0CC9..0x0CCF
        blk   = word(0x0CEE + 2*type_)      # 0x0CD1  ENTITY_TYPE_TABLE[type]
        if type_ == 0:                      # 0x0CDE
            stamp_blank_block(cell)         # 0x0CFC  (see 5.3)
        else:
            stamp_block(blk, cell)          # 0x0CE0 -> 0x0D1F ENTITY_PLACE
        a -= 1
        if a == 0: return
        hl += 0x10                          # 0x0CE7..0x0CEA
```

### 3.6 Map → VRAM, object init, slot table `[STATIC]`

```python
    blit_map()                              # 0x0E68 hl=0xC800 de=0x3800 a=1
                                            #        bc=0x1C20 -> 0x017F (28 rows x 32 cells,
                                            #        tile byte + attribute byte)
    mem[0xC200] = 8                         # 0x0E7E  slot 0 -> state 8 (player record)
    mem[0xC217] = 0                         # 0x0E82
    mem[0xC210] = 0x8E                      # 0x0E87  slot 0 sprite slot = 0x80+2*7
    mem[0xC041] = 0x1E08                    # 0x0E8A  budget pointer, low byte = 8
    mem[0xC00E] = 1
    init_sprite_staging()                   # 0x0E95 -> 0x145F
    copy(0xC240, 0x0ED2, 11, stride=0x30)   # 0x0E98 -> 0x0EAA: +0x10 of records 1..11
    mem[0xC080] = 0x81                      # sound
    mem[0xC070] = mem[0xC00F]
```

`0x0ED2` = `9A CC FE 9C A8 B4 C0 CE DA E6 F2` — the sprite-slot byte
(`0x80 + 2·slot`) of object records 1–11. Slot 0 is the literal `0x8E` (slot 7).
`[EMULATOR-CONFIRMED]` at f01300 every object record holds exactly these bytes in
`+0x10`, e.g. record 4 → `0x9C` (slot 14), record 5 → `0xA8` (slot 20).

## 4. Entity record format (`0xCB82 + 16·k`)

| Off | Field | Written by | Semantics / evidence |
|---|---|---|---|
| `+0` | **remaining / etype** | 0x0C04 (type), 0x0C54 (`+7-+1`), 0x079C (`dec`) | level-data type 1–6; decremented once per hatched monster; 0 = record exhausted |
| `+1` | collected count | 0x1EB1 / 0x1EE0 (`inc (hl)` with hl = 0xCB83+16k) | monsters of this record removed by the player |
| `+2` | **species** | 0x0C0F | 1–8 in shipped data; 8 remapped to 7 when latched |
| `+3` | map offset lo | 0x0C13 | low byte of the 16-bit cell offset |
| `+4` | map offset hi | 0x0C16 | high byte |
| `+5` | X (px) | 0x0C1F | `(col+1)*8` — hatch X `[EMULATOR-CONFIRMED]` |
| `+6` | Y (px) | 0x0C2A | `row*8` — hatch Y `[EMULATOR-CONFIRMED]` |
| `+7` | required pips | 0x0C2D | `= type` |
| `+8` | done flag | 0x1EBA / 0x1EE8 (`ld (hl),1` with hl = 0xCB8A+16k) | 1 when `collected == required` |
| `+9..+15` | — | — | zero (padding to the 16-byte stride) |

`+8` is only *read* by the round-clear test (0x0740) and only *written* through
the `+0x1F`-indexed pointer arithmetic of 0x1E84/0x1EC4 — there is no direct
`0xCB8A` store `[STATIC]`.

## 5. `ENTITY_TYPE_TABLE` (0x0CEE) and the 3×3 block art

### 5.1 The table is **seven** entries long `[STATIC]`

```
0x0CEE: 9D 52 | A6 52 | AF 52 | B8 52 | C1 52 | CA 52 | D3 52      <- types 0..6
0x0CFC: 01 03 03 D5 ...                                            <- CODE (l0cfch)
```

`0x0CFC` is the branch target `l0cfch` of `ENTITY_SPAWN` itself, i.e. the table
is immediately followed by executable code. `ENTITY_SPAWN` nevertheless indexes
`0x0CEE + 2·type` without a range check, so **types 7–15 read instruction bytes
as pointers** (section 6).

### 5.2 Block art (`0x529D`, 7 × 9 bytes, row-major 3×3) `[STATIC]`

| type | block address | tiles (row0 / row1 / row2) | pip face cells (4,5,7,8) |
|---|---|---|---|
| 0 | 0x529D | `00 00 00 / 00 00 00 / 00 00 00` | none (blank) |
| 1 | 0x52A6 | `07 08 09 / 0A 84 85 / 0B 86 87` | `84 85 86 87` |
| 2 | 0x52AF | `07 08 09 / 0A 88 89 / 0B 8A 8B` | `88 89 8A 8B` |
| 3 | 0x52B8 | `07 08 09 / 0A 8C 8D / 0B 8E 8F` | `8C 8D 8E 8F` |
| 4 | 0x52C1 | `07 08 09 / 0A 90 91 / 0B 92 8F` | `90 91 92 8F` |
| 5 | 0x52CA | `07 08 09 / 0A 8C 93 / 0B 94 8F` | `8C 93 94 8F` |
| 6 | 0x52D3 | `07 08 09 / 0A 95 96 / 0B 97 98` | `95 96 97 98` |

The common frame is `07 08 09` (top row), `0A` (left-middle) and `0B` (left-bottom).
The four "face" cells show the pip count; the face tile groups are
`84–87`, `88–8B`, `8C–8F`, `90–93`, `94–97` and the shared corner `8F`.

`ENTITY_PLACE` (`0x0D1F`):

```python
def stamp_block(src, cell):                 # 0x0D1F
    copy_rows(src, cell, rows=3, cols=3, stride=0x20)   # 0x0D23 -> 0x0D57
    foot = cell + 0x40                      # 0x0D27  row+2, col+0 (the 0x0B cell)
    c  = neighbour_bits(foot) >> 1          # 0x0D2B..0x0D2E
    mem[foot] = ROM[0x0D37 + c]             # 0x0D34  0B 0C 0D 0D
```

So a placed block writes the 9 tiles and then **replaces its bottom-left cell**
(`0B`) with `0x0B`/`0x0C`/`0x0D`, chosen from `0x0D37` by the solidity of the
cells *below and below-right* of that corner (`neighbour_bits(foot)` probes
`(row+3, col)`, `(row+3, col+1)` and `(row+2, col+1)`).

`neighbour_bits` (`0x0C82 MAP_NEIGHBOR_CHECK`) returns a 3-bit value: bit7 of the
cell one row below the argument, bit7 of the cell ±1 column from it (with 32-wide
wrap) and bit7 of the cell one row above that (with 28-row wrap). `HL` in = probe
cell, `DE` out = the same cell (the routine pops its argument into `DE`), `BC` out
= bits.

### 5.3 Type 0 — the blank/re-autotile path `0x0CFC` `[STATIC]`

```python
def stamp_blank_block(cell):                # 0x0CFC (l0cfch)
    copy_rows(0x529D, cell, rows=3, cols=3, stride=0x20)   # nine 0x00 bytes
    for row in range(3):                    # 0x0D06 outer, 0x0D08 inner
        for col in range(3):
            bc = neighbour_bits(cell + row*0x20 + col)
            mem[cell + row*0x20 + col] = ROM[0x0C7A + bc]
```

Type 0 therefore erases the 3×3 area and re-runs the background autotiling. In
the shipped level data **type 0 never appears** (section 6); the branch only
exists for completeness (and is the state a *depleted* RAM record resembles).

## 6. Types 7–15 are invalid — resolved, not "sprite enemies"

`[STATIC]` evidence, all three points independent:

1. `ENTITY_TYPE_TABLE` physically ends at `0x0CFB`; `0x0CFC` is code
   (`l0cfch`, a live branch target of `0x0CDE`). Indexing `0x0CEE+2·type` for
   `type ≥ 7` yields instruction bytes:
   `7 → 0x0301`, `8 → 0xD503`, `9 → 0x57CD`, `10 → 0xE10D`, `11 → 0x030E`,
   `12 → 0x0306`, `13 → 0xCDC5`, `14 → 0x0C82`, `15 → 0x7A21`.
   `ENTITY_PLACE` would then copy nine bytes of code (or RAM) into the map.
2. A scan of **all** entity records of rounds 1–50 (227 records, RLE decoded
   independently) finds **only types 1–6 and species 1–8**.
3. No code path anywhere tests an entity type for `>= 7`: `ENTITY_SPAWN` has a
   single special case (`type == 0`) and the scheduler only reads `+0` as a
   *count*. There is no "direct sprite enemy" initialisation in the ROM.

Classification of the task's list, therefore:

| "type" | verdict |
|---|---|
| 0 | blank block / re-autotile branch — never used by level data |
| 1–6 | **actual enemies**: pip-count block art, hatch 1–6 monsters each |
| 7–15 | **unused / invalid** — no level data, no handler, table overruns into code |

Mapping to the engine's `etype`: the engine should keep `etype` = the level-data
low nibble (1–6), and must **not** synthesise "sprite enemies" for 7–15. If a
corrupt list ever produced one, the correct behaviour is "stamp garbage block,
spawn up to `budget` copies" — nothing else in the ROM defines it.

## 7. The spawn scheduler — `0x071D` `[STATIC]` + `[EMULATOR-CONFIRMED]`

Called once per frame from state handler `0x0D6E` (the "playing" state, before
`OBJECT_UPDATE`).

```python
def spawn_scheduler():                      # 0x071D
    mem[0xC042] -= 1                        # 0x0720  frame counter
    if mem[0xC042] != 0: return
    mem[0xC042] = 0x28                      # 0x0722  next tick in 40 frames

    ix = 0xCB82                             # 0x0724
    b  = mem[0xCB81]                        # record count
    c  = 0
    while b:                                # 0x0731  find the first record with +0 != 0
        if mem[ix+0] != 0: break
        c += 1; ix += 0x10; b -= 1
    else:
        return round_clear_check()          # 0x073C  (section 12)

    # ix = first record with remaining > 0, c = its index
    batch = mem[ix+0]                       # b = etype = copies to hatch
    species = mem[ix+2]
    if species < 6 or species == 8:         # 0x075F..0x076A
        batch = 1
    if mem[0xC041] < batch:                 # 0x076C  budget check (low byte = 8,9,...)
        return
    mem[0xC032] = ix                        # 0x0776  pending record for VBlank 0x0D3B
    mem[0xC043] += 1                        # 0x077A
    parity = mem[0xC043] & 1                # 0x0780
    l = batch                               # 0x0783  L = the ORIGINAL batch size;
                                            #        kept constant across the loop
    for ordinal in range(batch, 0, -1):     # 0x078B  djnz loop: B runs batch..1
        iy = find_free_object()             # 0x07D3  (section 8)
        # 0x079C is called with L = the constant batch size and B = the
        # per-copy ordinal (the loop counter); it decrements the record's
        # pips, and the loop decrements the budget afterwards.
        init_object(iy, ix, parity, l, ordinal, c)
        mem[0xC041] -= 1                    # 0x0792  budget-- per created copy
    mem[0xC080] = 0x8B                      # sound
```

Measured cadence `[EMULATOR-CONFIRMED]` (d_play, round 1, `f01318` round load):

| frame | `0xC041` | `0xC042` | event |
|---|---|---|---|
| 1318 | 0 | 0 | round restart clears everything |
| 1328 | 8 | 30 | budget = 8, first tick in 30 frames |
| 1358 | 7 | 40 | tick 1: record 0 spawns, object 4 → state 0x11 |
| 1398 | 6 | 40 | tick 2: object 5 → state 0x11 |
| 1438 | 5 | 40 | tick 3 |
| 1478 | 4 | 40 | tick 4 |

So: **one monster per 40-frame tick** for species 5 (because `species < 6`), the
budget decrements per hatched monster, and the first tick comes 30 frames after
the round starts — `0x0E8D` stores the word `0x1E08` into `0xC041`, i.e. budget 8 and
countdown `0x1E` = 30 (the same 30 is re-armed on collect at `0x1E8B`).

### 7.1 Species filter and batch size

| species | `batch` | note |
|---|---|---|
| 1–5 | 1 | single spawn per tick |
| 6 | `etype` (1–6) | whole group at once |
| 7 | `etype` | whole group at once |
| 8 | 1 | variant of 7, latched as 7 |

### 7.2 Pending spawn → VBlank placement `0x0D3B` `[STATIC]`

The record pointer parked in `0xC032` is consumed by the VBlank path
(`0x0142`: `ld hl,(0xC032)`; `0x0147`: `call nz,0x0D3B`):

```python
def pending_place():                        # 0x0D3B STATE_HANDLER_3
    mem[0xC033] = 0
    entity_spawn_one(mem[0xC032])           # 0x0D40 -> l0cc3h with A=1 (one record)
    off = mem[ix+3] | (mem[ix+4] << 8)
    mem[0xC076] = 0xC800 + off              # 0x0D4D
    blit_block_to_vram(mem[0xC076], rows=3, cols=3)   # 0x0D54 -> 0x3134
```

So the 3×3 block is (re)stamped and blitted on the frame the spawn is committed —
`ENTITY_SPAWN`'s per-record body is reused for exactly one record. The
"emerge" object then sits at `rec[5]/rec[6]`.

### 7.3 Spawn-delay band (`0xD000`) `[STATIC]`

Species 6/7 group spawns stagger their members through a 4-byte band:

```python
# 0x2326 (species 6) / 0x2547 (species 7)
idx = (mem[ix+0x1F] * 4) + mem[ix+0x20] - 1
a = 1
for i in range(mem[ix+0x20]):               # 0x2336 loop
    mem[0xD000 + idx] = a                   # (species 7 ORs 0x21/0x25/... + bit4 instead)
    idx -= 1; a += 4
```

The per-copy byte is then a countdown read by the handler
(`0x22A3`: `hl = 0xD000 + (ix+0x1F)*4 + (ix+0x20)-1; if (hl) { (hl)--; ... }`).
Values written are 1, 5, 9, 13 (species 6) or 0x21, 0x25, 0x29, 0x2D with bit 4
set (species 7). In round 1 (species 5) the whole band is zero
`[EMULATOR-CONFIRMED]`.

## 8. Object slot allocation and initialisation — `0x07D3`, `0x079C` `[STATIC]`

```python
def find_free_object():                     # 0x07D3
    iy = 0xC290
    while True:
        iy += 0x30                          # advance FIRST
        if mem[iy+0] == 0: return iy        # state 0 = free
```

The first candidate is `0xC2C0` (object record 4) and the last usable is
`0xC410` (record 11), i.e. **8 monster slots**, records 0–3 being reserved for
player/bullet objects.

```python
def init_object(iy, ix, parity, l, ordinal, c):   # 0x079C
    mem[ix+0] -= 1                          # consume one monster from the record
    mem[iy+0x17] = parity                   # direction/parity toggle
    mem[iy+0x1F] = c                        # record index from the scheduler scan
    mem[iy+0x20] = ordinal                  # +0x20 = per-copy ordinal (B, batch..1)
    # +0x1D = TIMER_B = (l - ordinal)*4 + 1, where l is the ORIGINAL batch size
    # (the L register, constant across the loop) and ordinal is the per-copy
    # B loop counter running batch..1.  So for a batch of 4 the four copies
    # get TIMER_B 1, 5, 9, 13 (ordinal 4, 3, 2, 1) - NOT always 1.
    mem[iy+0x1D] = (l - ordinal) * 4 + 1
    species = mem[ix+2]
    if species == 8: species = 7            # 0x07B0..0x07B7  the 0x07B0 remap
    mem[iy+0x11] = species                  # species latch
    mem[iy+0x00] = 0x11                     # state = EMERGE
    mem[iy+0x09] = mem[ix+5]                # X
    mem[iy+0x0B] = mem[ix+6]                # Y
```

`[EMULATOR-CONFIRMED]` round 1, object 4 right after its spawn: `+0x00 = 0x11`,
`+0x11 = 5`, `+0x09 = 0x20` (32), `+0x0B = 0x28` (40), `+0x1F = 0`, `+0x20 = 1`,
`+0x10 = 0x9C`.  (Round 1 is single-spawn, so `+0x20 = 1` and `+0x1D = 1`.)

The whole-group stagger is visible on the batch rounds.  Native round 2
(dump `/tmp/sp/g_r2`, species-6 4-pip record) and round 11
(`/tmp/sp/g_r11`, species-7 4-pip record) both spawn four monsters on one tick,
and the four copies carry `+0x20` = 4, 3, 2, 1 paired with `+0x1D` = 1, 5, 9,
13 respectively - the first-spawned copy gets the highest ordinal and the
lowest TIMER_B, exactly `(batch - ordinal)*4 + 1` with the B loop counter
running batch..1.  Round 11 additionally shows the band stagger bit
(`0xD000`, ROM `0x2569-0x257C`) set only on the TIMER_B==1 (ordinal 4) copy,
and the four members jumping in sequence.

## 9. Emerge / hatch — state `0x11` at `0x1CF2` `[STATIC]`

```python
def state_emerge(ix):                       # 0x1CF2  (OBJECT_JUMPTABLE index 16)
    if mem[ix+1] & 0x01:                    # already initialised?
        return emerge_tick(ix)              # 0x1D33
    mem[ix+0x17] |= 0x20                    # 0x1CF8  first-entry flag
    de = 0xFF00                             # 0x1CFC
    if mem[ix+0x17] & 0x01: de = 0x0100     # 0x1CFF/0x1D05  DIR set -> +1.0 px/frame
    mem[ix+0x12] = de_hi                    # 0x1D08
    mem[ix+0x13] = 0
    mem[ix+0x16] = 0x10                     # 0x1D0E  hatch timer = 16 frames
    mem[ix+0x02] = 4
    mem[ix+0x0C] = 0x16                     # 0x1D15  sprite script = 0x2016
    mem[ix+0x0D] = 0x20
    mem[ix+0x07] = species - 1              # pose index
    mem[ix+0x14] = 0xFE                     # velocity 0xFE80 = -1.5 px/frame
    mem[ix+0x15] = 0x80                     # (+0x14 = high byte, +0x15 = low byte)
    mem[ix+0x13] = 0

def emerge_tick(ix):                        # 0x1D33
    mem[ix+0x16] -= 1
    if mem[ix+0x16] != 0: return move(ix)   # 0x1EF4
    mem[ix+0x00] = mem[ix+0x11]             # 0x1D3C  *** state = species ***
    mem[ix+0x02] = 0
    mem[ix+0x01] = 0
    mem[ix+0x07] = 1
    mem[ix+0x1B] = 0; mem[ix+0x1C] = 0x0F; mem[ix+0x1A] = 5; mem[ix+0x1E] = 0x0A
    mem[ix+0x17] &= 0x01
```

The descriptor at `0x2016` is `01 01 01` + **seven** pattern bytes
`11 0F 10 12 14 0E 13` (then code at `0x2020`): a 1×1 (8×8) sprite, 1 frame per pose,
pose stride 1. With `+0x07 = species-1` the pattern offset is `(pose*1 + 0)*1 = pose`, so
each species gets its own single 8×8 emerge tile — species 1..7 → `0x11 0F 10 12 14 0E 13`.
(The earlier `01 01 0F` reading took the second *pattern* byte `0x0F` for a frame count.)

`[EMULATOR-CONFIRMED]`: state `0x11` lasts exactly **16 frames** for every spawn
in round 1 (1358→1374, 1398→1414, 1438→1454, 1478→1494), then the state becomes
`5` = the species.

## 10. Species 1–7 — behaviour handlers, art and defaults

`state = species` after hatching, so the handler is
`OBJECT_JUMPTABLE[species-1]` (`0x1945`), executed by `OBJECT_UPDATE` (`0x18E8`).

| species | handler | block-art pip face | sprite script(s) set in the handler | static constants |
|---|---|---|---|---|
| 1 | `0x28BE` | type 1 face `84 85 86 87` | init 0x2BEE: `+0x0C/+0x0D = 0xD200`, `+0x1B = 2`, `+0x1C = 0x0D`, `+0x16 = 0x41`, `+0x18 = R&4`; body sub-dispatches on `+0x17` through `0x28D1` (6 entries) | no velocity set at init |
| 2 | `0x2367` | type 2 `88 89 8A 8B` | — | on bullet hit (`0x069D` → b≠0) jumps to `0x1D69` (shrink) |
| 3 | `0x2198` | type 3 `8C 8D 8E 8F` | init 0x2250: `+0x0C/+0x0D = 0xD2EA`, `+0x1C = 0x10`, anim 0x12/0x12, VX = ±0x0080 | falls into the `0x2032` common walk |
| 4 | `0x25A2` | type 4 `90 91 92 8F` | `0x25CC` jump table on `+0x17 & 7` | `+0x1C = 0x10 / 8` |
| 5 | `0x2020` | type 5 `8C 93 94 8F` | falls through to `0x2032` walk / `0x2060` ledge logic | `0x2005`: `+0x14/+0x15 = 0` |
| 6 | `0x2285` | type 6 `95 96 97 98` | `0x2343`: `+0x0C/+0x0D = 0xD2CC` (RAM script cursor) | velocity `0x0140` / `0xFEC0` (= ±1.25 px/f) at `0x2355`/`0x235E`; group spawn band `0x2326` |
| 7 | `0x2424` | (no block; species 7 shares type 4/6 art) | `0x257E`: `+0x0C/+0x0D = 0xD315` | velocity `0x0130` / `0xFED0` (= ±1.1875 px/f) at `0x2590`/`0x2599`; group spawn `0x2547` |

All seven handlers share four helpers `[STATIC]`:

| helper | address | role |
|---|---|---|
| `sub_066B` | 0x066B | player-vs-object contact: reads screen X from `0xC680+2·slot`, requires `0x73 ≤ X < 0x7D`, then Y `< 0x63` and `Y + (ix+0x1C) ≥ 0x5F` → if state `0x0F` set the collect bit (`+0x01` bit4), else game state 5 (death) + sound 0x8D |
| `sub_069D` | 0x069D | bullet-vs-object: scans the 3 bullet slots at `0xC230`/`0xC260`/`0xC290` (state `0x0C`), X within 8 px and Y overlap → sets bullet state `0x0E`, returns `b != 0` on a hit |
| `sub_0646` | 0x0646 | `(X+BC.lo, Y+BC.hi)` → map cell pointer `0xC800 + row*32 + col` |
| `l1EF4` | 0x1EF4 | apply gravity `0x0030` per frame (`0x1F06`) to `+0x14/+0x15`, commit both velocities to the frame channels `0xC028`/`0xC02A`, and run the terrain probes. The X/Y integration itself is in the shared renderer `0x0471 → 0x049D/0x053D` (`enemy-core.md` §4.1–4.3) |

`[EMULATOR-CONFIRMED]` for species 5 only (round 1 is the only round any capture
reaches): 2×3 sprite block, patterns `0x44 0x46 0x48` / `0x4A 0x4C 0x4E`
(or the pose-shifted `0x47 0x45 0x4B 0x49 0x4F 0x4D`), slots 14–19, and a
1 px/frame walk. Species 1–4, 6, 7 are `[STATIC]` only — no capture exercises them.

## 11. Full mapping tables

### 11.1 Entity type → block art → hatch count

| etype | block | pip face | monsters hatched | appears in rounds 1–50 |
|---|---|---|---|---|
| 0 | 0x529D (blank) | — | 0 | no |
| 1 | 0x52A6 | 84 85 86 87 | 1 | yes (8 records) |
| 2 | 0x52AF | 88 89 8A 8B | 2 | yes (5) |
| 3 | 0x52B8 | 8C 8D 8E 8F | 3 | yes (11) |
| 4 | 0x52C1 | 90 91 92 8F | 4 | yes (115) |
| 5 | 0x52CA | 8C 93 94 8F | 5 | yes (8) |
| 6 | 0x52D3 | 95 96 97 98 | 6 | yes (80) |
| 7–15 | table overrun | — | (budget-capped) | no |

`required pips == etype` is static (`0x0C2D` copies the type into `+7`, and
`0x0C54` computes `remaining = +7 - +1`). The engine's seeded
`{5:3, 6:4}` table is therefore wrong; types 5/6 hatch 5/6 monsters.

### 11.2 Species → state → handler → art

| species | latched state | handler | sprite script | captured |
|---|---|---|---|---|
| 1 | 1 | 0x28BE | per-branch at 0x28D1 | no |
| 2 | 2 | 0x2367 | — | no |
| 3 | 3 | 0x2198 | — | no |
| 4 | 4 | 0x25A2 | 0x25CC jump table | no |
| 5 | 5 | 0x2020 | falls into 0x2032 | **yes** (round 1) |
| 6 | 6 | 0x2285 | 0xD2CC cursor | no |
| 7 | 7 | 0x2424 | 0xD315 cursor | no |
| 8 | **7** (0x07B0 remap) | 0x2424 | as species 7 | no |
| 0, 9–15 | — | not produced by level data | — | — |

Occurrence counts in rounds 1–50: species 1:14, 2:33, 3:16, 4:23, 5:52, 6:51,
7:32, 8:6 (227 records).

### 11.3 Object state map (only the spawn-relevant entries)

| state | handler | role |
|---|---|---|
| 0x00 | — | free slot / inactive |
| 0x01–0x07 | 0x1945[0..6] | hatched monster, state == species |
| 0x08 | 0x197D | player record; round load stores 8 into `0xC200` (`0x0E7E`), init sets X=0x78 (120), Y=0x56 (86) |
| 0x0C | 0x1BB2 | bullet alive (tested by 0x069D) |
| 0x0D / 0x0E | 0x1CA5 / 0x1CE0 | impact/hit effects: set sprite script `0x193D`, `+0x05/+0x06 = 5`, advance `+0x07` `[PARTIAL]` |
| 0x0F | 0x1DC6 | shrunk monster, bouncing, collectible |
| 0x10 | 0x2CF2 | eyeball (escaped) |
| 0x11 | 0x1CF2 | **emerge / hatch**, 16 frames |
| 0x09 / 0x0A / 0x0B | 0x19F2 / 0x1B3B / 0x1B56 | player jump / fall / death float (core §3.1) |
| 0x12–0x1C | 0x2C2A … 0x2F59 | eyeball helpers, eyeball chain and hazard states (lifecycle §8) |
| ≥0x1D | table overrun | invalid |

## 12. Lifecycle, pips, done flags and round clear

```python
def collect_monster(ix):                    # 0x1E84
    mem[0xC041] += 1                        # 0x1E87  budget++ (max concurrent +1)
    mem[0xC042] = 0x1E                      # 0x1E8B  next tick in 30 frames
    mem[0xC030] = 0x32                      # 0x1E90  round timer reset
    mem[0xC031] += 1
    mem[0xC080] = 0x89                      # sound
    p = 0xCB83 + 16*mem[ix+0x1F]
    mem[p] += 1                             # collected++
    if mem[p] == mem[p+6]:                  # +7 required
        mem[p+7] = 1                        # +8 done flag
    mem[0xC027] = 0x40
    despawn_object()                        # 0x050F

def eyeball_escape(ix):                     # 0x1EC4
    mem[ix+0] = 0x10                        # state = eyeball
    mem[ix+1] = 0
    mem[0xC047] += 1                        # escaped counter
    mem[0xC048] += 1
    ... same collected/done bookkeeping (0x1ED2-0x1EEA) ...

def eyeball_despawn():                      # 0x2EBB
    mem[0xC047] -= 1
    mem[0xC041] += 1                        # budget refund
    mem[0xC027] = 0x40
    despawn_object()

def round_clear_check():                    # 0x073C  (all records exhausted)
    for k in range(mem[0xCB81]):
        if mem[0xCB8A + 16*k] == 0: return  # some record not done
    if mem[0xC047] == 0:
        mem[0xC016] = 4                     # 0x0752  state 4 = round clear
    else:
        mem[0xC046] = 1                     # 0x0758  "cleared, but something escaped"
```

So the round ends when **every record has `+0 == 0` (all monsters hatched) and
every record has `+8 != 0` (all monsters removed)**. Escaped eyeballs still set
`+8`, but leave `0xC047 != 0`, which diverts the ending to `0xC046 = 1` instead of
the normal clear state.

## 13. Sprite / VRAM / art data flow

### 13.1 VDP configuration at gameplay `[EMULATOR-CONFIRMED]`

`d_play/f01300.bin` registers: `reg0=0x26 reg1=0xE0 reg2=0xFF reg3=0xFF
reg4=0xFF reg5=0xFF reg6=0xFB reg7=0x00 reg8=0x00 reg9=0x00`.
Source of those values is `VDP_REG_INIT` (`0x0276`, 20-byte `otir` from
`0x0285`).

| derived base | value | consequence |
|---|---|---|
| name table (`reg2 & 0x0E) << 10`) | `0x3800` | map blits go to `0x3800 + 2·cell` |
| BG pattern base (`(reg4 & 3) << 11`) | `0x1800` | BG tile `n` lives at `0x1800 + 32n` |
| sprite pattern base (`reg4` bit2 = 1) | `0x2000` | sprite tile `n` lives at `0x2000 + 32n` |
| sprite attribute table | `0x3F00` | copied piecewise by `0x01C5` and its four variants |
| sprite size (`reg6` bit1) | 8×16 | even pattern numbers, 2 tiles each |

The nametable byte written by the map blitter is the **raw map byte** (0x00–0x98)
— `0x017F` uses `rst 20h`, which does `outi` (HL → port 0xBE = tile byte) then
writes `0xC050` (= 1) as the attribute byte, so every cell gets attr `0x01`.

**Arithmetic that matters for art extraction** `[STATIC]`: BG tile `0x84+k`
(`0x1800 + 32·(0x84+k) = 0x2880 + 32k`) is the *same VRAM* as sprite pattern
`0x44+k` (`0x2000 + 32·(0x44+k)`). The seven block sets therefore share their
"solid" tiles (`0x84–0x98`) with sprite patterns `0x44–0x58` — exactly the range
observed for the round-1 monsters (`0x44,0x46,0x48,0x4A,0x4C,0x4E`).

### 13.2 ROM → VRAM art loads

| loader | source | length | VRAM dest | meaning |
|---|---|---|---|---|
| `0x319C` | `0x53EC` | 0x30 | `0x2400` | sprite tiles 0x20–0x25 |
| `0x319C` | `0x541C` | 0x58 | `0x2600` | sprite tiles 0x30–0x3A |
| `0x319C` | `0x5474` | 0xF8 | `0x2820` | sprite tiles 0x41–0x48 |
| `0x0DC3` | `0x52DC` | 0x68 | `0x2020` | sprite tiles 0x01–0x0D (block frame) |
| `0x0DC3` | `0x566C` | 0x88 | `0x3100` | sprite tiles 0x88–0x98 |
| `0x0DC3` | `0x0FF7` | 0x240 | `0x0018` | base set (18 tiles) — see note |
| `0x1572` | per-round list | — | from `0x0700` | per-round art blocks (see 13.3) |

Note on the `0x0FF7 → 0x0018` row `[PARTIAL]`: the write address is exact
(`0x0DEC` sets VRAM 0x0000, `0x0DF0` fills 0x10 bytes with 0x04 and 8 bytes with
0x0A, then `0x0E00` writes the 0x240-byte blob at 0x0018). Whether that lands in
the sprite table depends on the VDP register state at that instant: with the
gameplay registers of 13.1 (sprite base 0x2000) it does **not**. Treat the
"tile number" column as derived from the gameplay bases and verify per loader
against the register value in force when it runs.

The loaded data is 4-plane planar (4 bytes per 8 pixels); the loaders at
`0x029A`/`0x02AA` bit-expand it, so **a raw byte search of the ROM will not find
the VRAM image** `[STATIC]` (verified: no VRAM block of the captured frame is a
verbatim ROM substring).

### 13.3 Per-round art selector — `0x1572` `[STATIC]`

```python
def load_round_art():                       # 0x1572
    mem[0xC054] = 0x38                       # running delta for the 0x15B9 expander
    vram_addr(0x0700)                       # 0x1577  set once, auto-increments
    p = word(0x0F5F + mem[0xC052])          # 0x0C052 = 2*round
    while True:
        count = ROM[p]; p += 1
        if count == 0: return
        if count == 1:                       # 0x158C  base set (32 raw patterns)
            vram_write(ROM[0x5B7C], 0x400)   # advances the VDP address by 0x400
            idx = 0
        else:
            idx = count - 1
        d = 0x15D4 + 8*idx                   # 8-byte descriptor
        src = word(d+0); n = d[2]            # VRAM part: n x (raw + bitrev) chunks
        dest = word(d+3); rle_len = d[5]; s = word(d+6)   # RAM script part
        ... 0x15B9 run-length expander writes the sprite script to RAM[dest] ...
```

The per-round pointer table is `0x0F5F + 2·round` (= `0x0F61` for round 1) and
its entries all point into the level-data area (`0x690A`, `0x6DD7`, `0x6DA4`, …);
the byte stream at the target is the **list of species present in the round**
(count 1 → descriptor 0 → species 1, …, count 7 → descriptor 6 → species 7).
Descriptor bytes:

```
idx 0: 7C 5F 17 00 D2 18 58 16      idx 4: 5C 67 0C 28 D3 18 3E 17
idx 1: FC 57 08 D7 D2 10 18 16      idx 5: 7C 57 04 CC D2 08 0C 16
idx 2: FC 58 14 EA D2 28 2C 16      idx 6: 5C 66 08 15 D3 10 2A 17
idx 3: 5C 62 20 66 D2 40 C1 16
```

Descriptor layout `[STATIC]`: `[0:2]` = VRAM source in `0x5700–0x6800`,
`[2]` = chunk count `n` (each chunk = 0x20 raw at `0x38+2k` + 0x20 bit-reversed
at `0x39+2k`), `[3:5]` = **RAM sprite-script destination** (species 1 →
`0xD200`, 2 → `0xD2D7`, 3 → `0xD2EA`, 4 → `0xD266`, 5 → `0xD328`, 6 → `0xD2CC`,
7 → `0xD315`), `[5]` = RLE length, `[6:8]` = RLE source.  The `0x15B9` expander
copies 3 raw header bytes then `len` delta bytes (`ROM[s] + C054`) per segment,
a 0 terminator starting a new segment and any other terminator adding to
`C054`.  Because `C054` accumulates across descriptors, the *same* ROM script
source expands to different VRAM pattern numbers per round (species 1 walks on
`0x63..` in round 16 but `0x73..` in round 35; species 6 uses `0x38..` in
round 2 but `0x98..` in round 24).  The `count == 1` base set is why the
descriptor chunks after it land 0x20 patterns higher.

`tools/extract_enemy_banks.py` implements this decode and
`tools/test_enemy_banks.py` validates the VRAM patterns **and** the RAM scripts
byte-exactly against the native Gearsystem dumps for all 50 rounds.  The assets
it writes are the compact pair `assets/enemy_sprite_atlas.png` (every unique 8x8
tile once, as SMS colour indices) + `assets/enemy_sprite_banks.json` (per-round
bank -> atlas-tile mapping and per-round scripts): 4,646 pattern slots over 50
rounds hold only 245 distinct payloads (139 once bit-reversed copies are
canonicalised), so each payload is stored once.  Note the numeric layout is
per-round while the pixels are NOT: the same script resolves to one artwork in
every round (verified for all 9 scripts).  This also resolves
`enemy-locomotion.md` Appendix C: the walker script at RAM `0xD328` is loaded
here, not from a static ROM copy.

### 13.4 Palette

`PALETTE_TABLE` at `0x0EDD` (32 B) is uploaded to CRAM 0 at boot; per round only
`CRAM[0]` (backdrop) changes, from `0x0FC4 + round` (`0x0E40`, written with
`rst 10h` to VRAM 0x8000/CRAM). `[STATIC]`

## 14. Address index

| Address | Symbol (this document) | Section |
|---|---|---|
| 0x017F | `blit_map_to_vram` (28×32, tile+attr) | 3.6 |
| 0x0276 / 0x0285 | VDP register init / data | 13.1 |
| 0x03E1 | 16-bit multiply/divide helper (pattern offset) | 10 |
| 0x049D / 0x053D / 0x057F | Y writer / X writer / sprite-script driver | 10, 13 |
| 0x0646 | `(X,Y) → map cell` | 10 |
| 0x066B | player-vs-object contact | 10 |
| 0x069D | bullet-vs-object contact | 10 |
| 0x071D | **spawn scheduler** | 7 |
| 0x073C | round-clear check | 12 |
| 0x079C | **object init** (species latch, state 0x11) | 8 |
| 0x07D3 | free-object search (first candidate 0xC2C0) | 8 |
| 0x0B77 | RLE map decode | 3.1 |
| 0x0BB1 | platform marker scan | 3.1 |
| 0x0BE4 | **entity list copy** (3 B → 16 B) | 3.2 |
| 0x0C39 | continue preset (`+0 = +7 - +1`) | 3.3 |
| 0x0C62 | background autotile | 3.4 |
| 0x0C7A | autotile table (8 B) | 3.4, 5.3 |
| 0x0C82 | neighbour-solidity probe | 5.2 |
| 0x0CBD | **ENTITY_SPAWN** | 3.5 |
| 0x0CEE | **ENTITY_TYPE_TABLE** (7 words) | 5.1 |
| 0x0CFC | type-0 blank block path | 5.3 |
| 0x0D1F | **ENTITY_PLACE** (+ foot tile) | 5.2 |
| 0x0D37 | foot-tile table (4 B) | 5.2 |
| 0x0D3B | pending-spawn placement (VBlank) | 7.2 |
| 0x0DC3 | round display/art setup | 13.2 |
| 0x0E0B | **round load body** | 3 |
| 0x0ED2 | sprite-slot table for records 1–11 | 3.6 |
| 0x0EDD | palette (32 B) | 13.4 |
| 0x0EFB | level RLE pointer table | 2.2 |
| 0x0F5F / 0x0F61 | per-round art selector table | 13.3 |
| 0x0FC4 | per-round backdrop colour | 3 |
| 0x0FF7 | sprite pattern blob | 13.2 |
| 0x145F | sprite staging init | 3.6 |
| 0x1572 | **per-round art loader** | 13.3 |
| 0x15B9 | art run-length expander (`0xC054` offset) | 13.3 |
| 0x15D4 | art descriptor table | 13.3 |
| 0x18E8 | OBJECT_UPDATE (state dispatch) | 10 |
| 0x1945 | **OBJECT_JUMPTABLE** | 10, 11.3 |
| 0x1CF2 | state 0x11 emerge | 9 |
| 0x1D33 | emerge tick → species | 9 |
| 0x1DC6 | state 0x0F shrunk | 11.3 |
| 0x1E84 / 0x1EC4 / 0x2EBB | collect / eyeball / despawn | 12 |
| 0x1EF4 | velocity integration | 10 |
| 0x2020 … 0x28BE | species 5 … 1 handlers | 10 |
| 0x2CF2 | state 0x10 eyeball | 11.3 |
| 0x3134 | 3×3 map → VRAM blit | 7.2 |
| 0x3204 | continue: save entity image to 0xD100/0xD180 | 3.3 |
| 0x529D | **block art, 7×9 B** | 5.2 |

## 15. Remaining evidence-backed unknowns

| Item | Status |
|---|---|
| Descriptor packing inside the 8-byte entries at `0x15D4` (destination + second length) | `[UNKNOWN]` — bytes listed in 13.3. Same open item as the origin of the RAM sprite scripts at `0xD2xx` in `enemy-locomotion.md` Appendix C |
| Meaning of the 11 bytes copied to object `+0x10` for records 1–3 (`0x9A`, `0xCC`, `0xFE` → sprite slots 13, 38, 63) | `[PARTIAL]` — the slot arithmetic is proven (`0x80+2·slot`), why those slots were chosen is not |
| Behaviour of species 1–4, 6, 7 | `[STATIC]` handler addresses and constants proven; no capture reaches those rounds, so no `[EMULATOR-CONFIRMED]` |
| Purpose of object `+0x1D` | `[EMULATOR-CONFIRMED]` — `TIMER_B = (L - B)*4 + 1`, where L is the ORIGINAL batch size (constant across the DJNZ loop, the `L` register set at `0x0783`) and B is the per-copy ordinal (the `B` loop counter running batch..1, stored at `+0x20`).  A batch of 4 therefore yields `+0x1D` = 1, 5, 9, 13 (paired with `+0x20` = 4, 3, 2, 1); it is NOT always 1.  Native rounds 2 and 11 (`/tmp/sp/g_r2`, `/tmp/sp/g_r11`) confirm the pairing, and round 11 shows the `0xD000` band stagger bit set only on the TIMER_B==1 copy. |
| `0xD080` (2P preset source) has no writer | `[STATIC]` — recorded as an original-game quirk |
| Rounds 51–100 | pointer table entries exist but the loader wraps (`idx -= 0x32`), so rounds 51–100 reuse the data of rounds 1–50 |

## 16. Corrections to the engine seeds / prior research

| Prior claim | Correct finding |
|---|---|
| `game/constants.py`: `ENTITY_TYPES_SPRITE = range(7, 16)` "direct sprite enemies" | Types 7–15 are **invalid**: the table has 7 entries and types ≥7 index executable code. No level data uses them (section 6). |
| `game/dice.py`: `required = {5: 3, 6: 4}` (seeded) | `required == etype` for every type (`0x0C2D`, `0x0C54`): types 5/6 hatch 5/6 monsters. |
| `game/dice.py`: "record +5 spawn Y / +6 spawn X (swapped)" | `+5` = **X** `(col+1)*8`, `+6` = **Y** `row*8`; `0x07BF` writes `+5` to object `+0x09` (X) and `0x07C8` writes `+6` to `+0x0B` (Y). Confirmed at runtime (rec 0: `+6=40`, object `+0x0B=39`). |
| "dice are entity types 0–6" | Dice *records* use types **1–6**; type 0 is the blank/re-autotile branch and never appears in level data. |
| `mechanics.md`: "objects live in 32-byte records at `0xCC088+0x20·k`" | Those are the 6 HUD/score-popup records at **`0xC088`**, stride **0x20**, walked by the VBlank HUD updater `0x4D3A`/`0x4D3D` (`ld ix,0xC088 / ld b,6 / bit 7,(ix+0) / add ix,0x20`). Monster objects are 0x30-stride at **`0xC200`** (`0x18E8`); the sound-effect dispatcher is the separate `0x4D54`, indexed by `0xC080`. |
| "second table at `0xCC2F0` with AI records" | The AI/delay band is at **`0xD000`** (4 bytes per record, written by species 6/7 at `0x2326`/`0x2547`). |
| `enemy.py`: "spawn rows 24–27 are the ROM's pre-wrapped band" | No entity in rounds 1–50 is placed in rows 26–27 or columns 30–31, so the 3×3 block never wraps in shipped data. The two "pre-wrapped" structures that do exist are the continue image (`0xD100`) and the `0xD000` delay band. |
| `enemy-spawn-species.md` §8: "`mem[iy+0x1D] = (L-B)*4+1`, L==B in this call path -> always 1" | **Wrong.**  In `sub_079CH` `L` is the ORIGINAL batch size (set once at `0x0783`, constant across the loop) and `B` is the per-copy loop counter running **batch..1** (stored at `+0x20`).  So `+0x1D = (batch - ordinal)*4 + 1` = 1, 5, 9, 13 for a batch of 4, paired with `+0x20` = 4, 3, 2, 1.  Native rounds 2 and 11 (`/tmp/sp/g_r2`, `/tmp/sp/g_r11`) confirm the pairing; round 11 also shows the `0xD000` stagger bit only on the TIMER_B==1 copy.  The per-copy pip decrement (`dec (ix+0)` at `0x079C`) and budget decrement (`dec (hl)` at `0x0792`) both happen **per copy**, not once before the loop. |
