#!/usr/bin/env python3
"""Capture representative live-VRAM enemy sprite frames for the contact sheet.

The enemy sprite bank at VRAM patterns 0x30..0x67 is *re-placed per round* (it is
static inside a round, but the descriptor order of round 1, round 2, round 16,
... loads different chunks at those pattern numbers).  The species' ARTWORK is
one and the same in every round - only the numeric VRAM placement moves - and
`assets/sprite_patterns.json` only stores the round-1 variant it saw for each
VRAM pattern number, so it cannot be used as the source for a ROM-accurate
per-species sheet.  This tool records, for each species, one real
emulator frame that displays the species' most frequent sprite set, together
with the exact bytes needed to decode it:

  * the 32-byte VRAM pattern blobs for every 8x8 tile in the SAT block,
  * the 32 CRAM bytes of that frame (sprite half = bytes 16..31),
  * the SAT slot base / row count / pattern IDs / screen position,
  * a 16 x (8*rows) crop of the emulator framebuffer, and
  * a pixel-exact validation of the decoded block against that crop.

The crop is the ground truth: for every opaque sprite pixel (palette index != 0)
the decoded colour must equal the emulator framebuffer colour.  ``--search`` can
rediscover the frames instead of using the recorded selection.

Run (dumps are the /tmp/sp/g_r<N> dirs produced by the recipe in
docs/enemy_species.md section 6):

    python3 tools/capture_enemy_sprite_frames.py \
        --dumps /tmp/sp --out evidence/enemy_sprite_frames.json

The emulator dumps are read-only; this tool writes only the JSON and the crop
PNGs under evidence/species_frames/.
"""
import argparse
import glob
import json
import os
import sys

from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30
SAT_Y = 0xC600
SAT_XPAT = 0xC680

# Representative frames: (round, frame, object slot).  Every one of these is a
# zero-mismatch frame for the species' most frequent sprite set; see the
# validation block written into the JSON.  --search rediscovers them.
DEFAULT_FRAMES = {
    1: (16, 900, 5),
    2: (6, 630, 6),
    3: (11, 780, 8),
    4: (46, 690, 4),
    5: (27, 510, 4),
    6: (2, 690, 7),
    7: (11, 540, 4),
}


def ram8(ram, addr):
    return ram[addr - RAM_BASE]


def load_dump(path):
    raw = open(path, "rb").read()
    # VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000 (0xC000-0xDFFF)
    return raw[:0x4000], raw[0x4000:0x4000 + 32], raw[0x4000 + 32 + 16:]


def sprite_set(ram, slot):
    """(rows, patterns, xs, ys) of one object's SAT block, or None.

    Mirrors the ROM draw routine sub_04BBH: object+0x0F rows of two 8x8 sprites
    starting at slot (object+0x10 & 0x7E) >> 1.  The returned pattern order is
    the SAT slot order, i.e. row-major TL, TR, BL, BR, ...
    """
    b = OBJ_TABLE + OBJ_STRIDE * slot
    rows = ram8(ram, b + 0x0F)
    slot_base = ram8(ram, b + 0x10)
    if slot_base < 0x80 or not rows:
        return None
    base = (slot_base & 0x7E) >> 1
    pats, xs, ys = [], [], []
    for i in range(2 * rows):
        pats.append(ram8(ram, SAT_XPAT + 2 * (base + i) + 1))
        xs.append(ram8(ram, SAT_XPAT + 2 * (base + i)))
        ys.append(ram8(ram, SAT_Y + base + i))
    if not all(0x30 <= p <= 0x6F for p in pats):
        return None
    if not all(y < 0xC0 for y in ys):
        return None
    return rows, pats, xs, ys


def parse_cram(cram_bytes):
    """32 CRAM bytes -> 32 RGB triples, quantised exactly like the emulator.

    A CRAM byte is one colour: bits 0-1 red, 2-3 green, 4-5 blue.  The SMS DAC
    steps are 0/85/170/255; the emulator framebuffer is RGB565, so the green
    channel is quantised to 4 steps of 4 and red/blue to 8 steps of 8.
    """
    out = []
    for v in cram_bytes:
        r = ((v & 0x03) * 85) >> 3 << 3
        g = (((v >> 2) & 0x03) * 85) >> 2 << 2
        b = (((v >> 4) & 0x03) * 85) >> 3 << 3
        out.append((r, g, b))
    return out


def pattern_rows(blob):
    """32-byte 4bpp pattern -> 8 strings of 8 hex digits (SMS bitplanes)."""
    rows = []
    for y in range(8):
        p0, p1, p2, p3 = blob[y * 4:y * 4 + 4]
        rows.append("".join(
            "%x" % (((p0 >> (7 - x)) & 1) |
                    (((p1 >> (7 - x)) & 1) << 1) |
                    (((p2 >> (7 - x)) & 1) << 2) |
                    (((p3 >> (7 - x)) & 1) << 3))
            for x in range(8)))
    return rows


def compose(vram, rows, pats):
    """16 x (8*rows) grid of palette indices, in SAT row-major order."""
    grid = [[0] * 16 for _ in range(rows * 8)]
    for i, p in enumerate(pats):
        r, c = divmod(i, 2)
        blob = vram[p * 32:(p + 1) * 32]
        pix = pattern_rows(blob)
        for y in range(8):
            for x in range(8):
                grid[r * 8 + y][c * 8 + x] = int(pix[y][x], 16)
    return grid


def best_offset(grid, pal, frame, sx, sy):
    """Find the (dx, dy) where every opaque pixel matches the framebuffer.

    Returns (opaque_mismatches, opaque_pixels, panel_mismatches, dx, dy).  The
    RAM staging and the framebuffer are sampled a little apart inside a frame,
    so a moving sprite is shifted by its per-frame step; the pixel *pattern*
    must still match exactly at the returned offset.
    """
    best = None
    for dy in range(-8, 9):
        for dx in range(-8, 9):
            bad = opaque = panel = 0
            for y in range(len(grid)):
                for x in range(16):
                    ci = grid[y][x]
                    got = frame.getpixel(((sx + dx + x) % 256,
                                          (sy + dy + y) % 192))
                    if ci:
                        opaque += 1
                        if got != pal[ci]:
                            bad += 1
                    elif got != pal[0]:
                        panel += 1
            cand = (bad, opaque, panel, dx, dy)
            if best is None or cand < best:
                best = cand
            if bad == 0 and panel == 0:
                return cand
    return best


def find_rom_offset(rom, blob):
    """Locate a 32-byte pattern in the ROM (raw, then bit-reversed)."""
    hits = []
    start = 0
    while True:
        i = rom.find(blob, start)
        if i < 0:
            break
        hits.append(i)
        start = i + 1
    if hits:
        return hits[0], "raw"
    rev = bytes(int(f"{b:08b}"[::-1], 2) for b in blob)
    start = 0
    while True:
        i = rom.find(rev, start)
        if i < 0:
            break
        hits.append(i)
        start = i + 1
    if hits:
        return hits[0], "bitrev"
    return None, None


def atlas_lookup(atlas):
    """VRAM pattern number -> first atlas index with that vram_tile_number."""
    out = {}
    for k in sorted(atlas["tiles"], key=lambda s: int(s)):
        vn = atlas["tiles"][k].get("vram_tile_number")
        if vn is not None:
            out.setdefault(vn, int(k))
    return out


def capture_one(species, rows, pats, dumpdir, frame_no, slot, rom, atlas,
                atlas_by_vram, outdir):
    binpath = os.path.join(dumpdir, "f%05d.bin" % frame_no)
    ppmpath = os.path.join(dumpdir, "f%05d.ppm" % frame_no)
    if not (os.path.exists(binpath) and os.path.exists(ppmpath)):
        return None, "missing dump %s" % binpath
    vram, cram, ram = load_dump(binpath)
    got = sprite_set(ram, slot)
    if got is None:
        return None, "slot %d has no SAT block" % slot
    got_rows, got_pats, xs, ys = got
    if got_rows != rows or tuple(got_pats) != tuple(pats):
        return None, ("slot %d holds rows=%d pats=%s, expected rows=%d pats=%s"
                      % (slot, got_rows, ["0x%02X" % p for p in got_pats],
                         rows, ["0x%02X" % p for p in pats]))
    if not (8 <= xs[0] <= 230 and 8 <= ys[0] <= 150):
        return None, "sprite not fully on screen (x=%d y=%d)" % (xs[0], ys[0])
    pal = parse_cram(cram)[16:]
    grid = compose(vram, rows, pats)
    frame = Image.open(ppmpath).convert("RGB")
    bad, opaque, panel, dx, dy = best_offset(grid, pal, frame, xs[0], ys[0])
    if bad:
        return None, "%d/%d opaque pixels differ from the framebuffer" % (bad, opaque)

    crop = Image.new("RGB", (16, rows * 8))
    for y in range(rows * 8):
        for x in range(16):
            crop.putpixel((x, y), frame.getpixel(
                ((xs[0] + dx + x) % 256, (ys[0] + dy + y) % 192)))
    os.makedirs(outdir, exist_ok=True)
    round_no = int(os.path.basename(dumpdir).split("_r")[-1])
    crop_name = "sp%d_r%d_f%05d.png" % (species, round_no, frame_no)
    crop.save(os.path.join(outdir, crop_name))

    blobs = []
    for p in pats:
        blob = vram[p * 32:(p + 1) * 32]
        off, transform = find_rom_offset(rom, blob)
        ai = atlas_by_vram.get(p)
        arows = atlas["tiles"][str(ai)]["pixels"] if ai is not None else None
        blobs.append({
            "pattern": "0x%02X" % p,
            "hex": blob.hex(),
            "pixels": pattern_rows(blob),
            "rom_offset": ("0x%04X" % off) if off is not None else None,
            "rom_transform": transform,
            "atlas_index": ai,
            "atlas_match": (arows == pattern_rows(blob)) if arows else False,
        })
    return {
        "species": species,
        "rows": rows,
        "patterns": ["0x%02X" % p for p in pats],
        "pattern_blobs": blobs,
        "dump": binpath,
        "dump_frame": frame_no,
        "round": round_no,
        "sat_slot": slot,
        "sat_slot_base": ((ram8(ram, OBJ_TABLE + OBJ_STRIDE * slot + 0x10)
                           & 0x7E) >> 1),
        "sprite_x": xs[0],
        "sprite_y": ys[0],
        "cram_hex": cram.hex(),
        "sprite_palette_rgb": [list(c) for c in pal],
        "crop_png": "evidence/species_frames/" + crop_name,
        "validation": {
            "crop_offset": [dx, dy],
            "opaque_pixels": opaque,
            "opaque_mismatches": bad,
            "panel_pixels": 16 * rows * 8,
            "panel_mismatches": panel,
        },
    }, None


def search_frame(species, rows, pats, dumps, rom, atlas, atlas_by_vram,
                 outdir, want_panel_zero=True):
    """Scan rounds 1..50 for a zero-mismatch frame of this sprite set."""
    best = None
    for r in range(1, 51):
        dumpdir = os.path.join(dumps, "g_r%d" % r)
        if not os.path.isdir(dumpdir):
            continue
        for binpath in sorted(glob.glob(os.path.join(dumpdir, "f*.bin"))):
            frame_no = int(os.path.basename(binpath)[1:6])
            if frame_no % 30:
                continue
            if not os.path.exists(binpath.replace(".bin", ".ppm")):
                continue
            _, _, ram = load_dump(binpath)
            for slot in range(12):
                got = sprite_set(ram, slot)
                if got is None:
                    continue
                if got[0] != rows or tuple(got[1]) != tuple(pats):
                    continue
                rec, err = capture_one(species, rows, pats, dumpdir,
                                       frame_no, slot, rom, atlas,
                                       atlas_by_vram, outdir)
                if rec is None:
                    continue
                panel = rec["validation"]["panel_mismatches"]
                if best is None or panel < best[0]:
                    best = (panel, rec)
                if panel == 0 and want_panel_zero:
                    return rec
    return best[1] if best else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dumps", default="/tmp/sp",
                    help="directory containing g_r<N>/ dump dirs (default /tmp/sp)")
    ap.add_argument("--out", default=os.path.join(
        HERE, "evidence", "enemy_sprite_frames.json"))
    ap.add_argument("--rom", default="/workspace/uploads/Teddy Boy (USA, Europe).sms")
    ap.add_argument("--search", action="store_true",
                    help="rediscover representative frames instead of using DEFAULT_FRAMES")
    args = ap.parse_args(argv)

    traces = json.load(open(os.path.join(HERE, "evidence", "enemy_species_traces.json")))
    atlas = json.load(open(os.path.join(HERE, "assets", "sprite_patterns.json")))
    atlas_by_vram = atlas_lookup(atlas)
    rom = open(args.rom, "rb").read() if os.path.exists(args.rom) else b""
    outdir = os.path.join(HERE, "evidence", "species_frames")

    species_out = {}
    for sid in sorted(traces["species"], key=int):
        sp = traces["species"][sid]
        sets = sp.get("sprite_sets") or []
        if not sets:
            continue
        first = sets[0]
        rows, pats = first["rows"], [int(p, 16) for p in first["patterns"]]
        print("species %s: %dx%d patterns %s (%d frames)" % (
            sid, 2, rows, " ".join("%02X" % p for p in pats), first["frames"]))
        if args.search:
            rec = search_frame(int(sid), rows, pats, args.dumps, rom, atlas,
                               atlas_by_vram, outdir)
        else:
            r, f, slot = DEFAULT_FRAMES[int(sid)]
            rec, err = capture_one(int(sid), rows, pats,
                                   os.path.join(args.dumps, "g_r%d" % r),
                                   f, slot, rom, atlas, atlas_by_vram, outdir)
            if rec is None:
                sys.exit("species %s: %s" % (sid, err))
        if rec is None:
            sys.exit("species %s: no zero-mismatch frame found" % sid)
        rec["state"] = sp.get("state")
        rec["handler"] = sp.get("handler_addr")
        rec["sprite_size_px"] = sp.get("sprite_size_px")
        rec["set_frames"] = first["frames"]
        species_out[sid] = rec
        v = rec["validation"]
        print("  -> round %d frame %d slot %d  %dx%d  opaque %d/%d  panel %d/%d"
              % (rec["round"], rec["dump_frame"], rec["sat_slot"], 2,
                 rec["rows"], v["opaque_pixels"] - v["opaque_mismatches"],
                 v["opaque_pixels"], v["panel_pixels"] - v["panel_mismatches"],
                 v["panel_pixels"]))

    a_hit = a_miss = a_absent = 0
    for rec in species_out.values():
        for blob in rec["pattern_blobs"]:
            if blob["atlas_index"] is None:
                a_absent += 1
            elif blob["atlas_match"]:
                a_hit += 1
            else:
                a_miss += 1

    doc = {
        "_meta": {
            "purpose": ("Representative live-VRAM frames for the enemy species "
                        "contact sheet. The enemy sprite bank is re-placed per "
                        "round (different descriptor order), so "
                        "assets/sprite_patterns.json (round-1 variant per VRAM "
                        "number) cannot supply ROM-accurate art for every "
                        "species."),
            "capture_tool": "tools/capture_enemy_sprite_frames.py",
            "dump_layout": "VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000",
            "sprite_palette": ("CRAM bytes 16..31; one byte per colour, "
                               "bits 0-1 red / 2-3 green / 4-5 blue, SMS DAC "
                               "levels 0/85/170/255 quantised like the "
                               "emulator RGB565 framebuffer"),
            "pattern_order": ("SAT slot order from sub_04BBH: object+0x0F rows "
                              "of two 8x8 sprites, row-major TL,TR,BL,BR,..."),
            "transparent_index": 0,
            "validation": ("decoded block vs the emulator framebuffer crop; "
                           "every opaque pixel (index != 0) must match exactly"),
            "atlas_note": ("pattern_blobs[].atlas_match compares against "
                           "assets/sprite_patterns.json at the same "
                           "vram_tile_number; false means the atlas holds a "
                           "different round's art"),
            "atlas_cross_check": {
                "match": a_hit,
                "differ": a_miss,
                "absent": a_absent,
                "total": a_hit + a_miss + a_absent,
            },
        },
        "species": species_out,
    }
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, "w") as f:
        json.dump(doc, f, indent=1, sort_keys=False)
        f.write("\n")
    print("wrote", args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
