#!/usr/bin/env python3
"""Build the ROM-accurate Teddy Boy enemy-species contact sheet.

Source of truth: ``evidence/enemy_sprite_frames.json``, captured by
``tools/capture_enemy_sprite_frames.py`` from real emulator frames.  For each
species it stores

  * the 32-byte VRAM pattern blobs of the species' most frequent SAT block,
  * the frame's 32 CRAM bytes (sprite palette = bytes 16..31),
  * the SAT pattern IDs in row-major order (TL, TR, BL, BR, ...),
  * a 16 x (8*rows) emulator framebuffer crop.

The sheet is rebuilt from those raw bytes: 4bpp SMS bitplanes are decoded here,
the sprite palette is derived from CRAM with the exact SMS DAC levels, and every
strip is re-validated pixel-exact against the emulator crop.  Nothing is
recoloured by hand and no mask is invented - palette index 0 is the hardware
transparent colour.

Why not ``assets/sprite_patterns.json``?  The enemy sprite bank at VRAM
patterns 0x30..0x67 is re-placed per round (static inside a round, but each
round's descriptor order loads different chunks at those pattern numbers:
round 1 / 2 / 16 / ...), while the atlas stores only the round-1 variant
for each VRAM pattern number.  (The species' artwork itself is shared across
rounds; only the numeric VRAM placement moves.)  Using sprite_patterns.json as
an index also confused VRAM pattern numbers with atlas indices.  The
cross-check below reports both problems.

Usage: python3 tools/extract_enemy_sprites.py [out_png]
"""
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
    HERE, "docs", "images", "enemy_contact_sheet.png")
EVIDENCE = os.path.join(HERE, "evidence", "enemy_sprite_frames.json")
ATLAS = os.path.join(HERE, "assets", "sprite_patterns.json")
SCALE = 4
PANEL_W = 16 * SCALE


def font(size, bold=False):
    names = ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf") if bold else ("DejaVuSans.ttf",)
    for name in names:
        path = os.path.join("/usr/share/fonts/truetype/dejavu", name)
        if os.path.exists(path):
            return ImageFont.truetype(path, size)
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def parse_cram(cram_bytes):
    """32 CRAM bytes -> 32 RGB triples, quantised exactly like the emulator.

    One CRAM byte is one colour: bits 0-1 red, 2-3 green, 4-5 blue.  The SMS DAC
    steps are 0/85/170/255; the emulator framebuffer is RGB565, so green keeps
    4 steps of 4 and red/blue 8 steps of 8.  This is the same conversion as
    tools/sms_dump.py:palette() and game/atlas.py:palette_rgb().
    """
    out = []
    for v in cram_bytes:
        r = ((v & 0x03) * 85) >> 3 << 3
        g = (((v >> 2) & 0x03) * 85) >> 2 << 2
        b = (((v >> 4) & 0x03) * 85) >> 3 << 3
        out.append((r, g, b))
    return out


def decode_pattern(hexstr):
    """32-byte 4bpp SMS pattern -> 8 rows of 8 palette indices."""
    blob = bytes.fromhex(hexstr)
    rows = []
    for y in range(8):
        p0, p1, p2, p3 = blob[y * 4:y * 4 + 4]
        rows.append([((p0 >> (7 - x)) & 1) |
                     (((p1 >> (7 - x)) & 1) << 1) |
                     (((p2 >> (7 - x)) & 1) << 2) |
                     (((p3 >> (7 - x)) & 1) << 3) for x in range(8)])
    return rows


def compose(rows, patterns, blobs):
    """16 x (8*rows) palette-index grid, SAT row-major order."""
    grid = [[0] * 16 for _ in range(rows * 8)]
    for i, blob in enumerate(blobs):
        r, c = divmod(i, 2)
        pix = decode_pattern(blob["hex"])
        for y in range(8):
            for x in range(8):
                grid[r * 8 + y][c * 8 + x] = pix[y][x]
    return grid


def render(grid, pal, scale=SCALE):
    """Palette-index grid -> RGB image over palette[0] (the backdrop)."""
    h, w = len(grid), len(grid[0])
    img = Image.new("RGB", (w, h), pal[0])
    for y in range(h):
        for x in range(w):
            if grid[y][x]:
                img.putpixel((x, y), pal[grid[y][x]])
    return img.resize((w * scale, h * scale), Image.NEAREST)


def atlas_map(atlas):
    """VRAM pattern number -> first atlas index with that vram_tile_number."""
    out = {}
    for k in sorted(atlas["tiles"], key=lambda s: int(s)):
        vn = atlas["tiles"][k].get("vram_tile_number")
        if vn is not None:
            out.setdefault(vn, int(k))
    return out


def validate(grid, pal, crop):
    """Compare decoded pixels to the emulator crop; return (opaque, bad, panel)."""
    if crop.size != (16, len(grid)):
        raise SystemExit("crop size %s != expected (16, %d)"
                         % (crop.size, len(grid)))
    opaque = bad = panel = 0
    for y in range(len(grid)):
        for x in range(16):
            ci = grid[y][x]
            got = crop.getpixel((x, y))
            if ci:
                opaque += 1
                if got != pal[ci]:
                    bad += 1
            elif got != pal[0]:
                panel += 1
    return opaque, bad, panel


def main():
    ev = json.load(open(EVIDENCE))
    atlas = json.load(open(ATLAS))
    by_vram = atlas_map(atlas)

    species = []
    atlas_hit = atlas_miss = atlas_absent = 0
    for sid in sorted(ev["species"], key=int):
        rec = ev["species"][sid]
        pal = parse_cram(bytes.fromhex(rec["cram_hex"]))[16:]
        if [list(c) for c in pal] != rec["sprite_palette_rgb"]:
            raise SystemExit("species %s: CRAM palette mismatch" % sid)
        grid = compose(rec["rows"], rec["patterns"], rec["pattern_blobs"])
        crop = Image.open(os.path.join(HERE, rec["crop_png"])).convert("RGB")
        opaque, bad, panel = validate(grid, pal, crop)
        if bad:
            raise SystemExit("species %s: %d/%d opaque pixels differ from %s"
                             % (sid, bad, opaque, rec["crop_png"]))
        rec["_pal"] = pal
        rec["_grid"] = grid
        rec["_crop"] = crop
        rec["_opaque"] = opaque
        rec["_bad"] = bad
        rec["_panel"] = panel
        rec["_panel_pixels"] = 16 * len(grid)
        for blob in rec["pattern_blobs"]:
            ai = by_vram.get(int(blob["pattern"], 16))
            if ai is None:
                atlas_absent += 1
            elif atlas["tiles"][str(ai)]["pixels"] == blob["pixels"]:
                atlas_hit += 1
            else:
                atlas_miss += 1
        species.append(rec)

    # ---------------------------------------------------------------- layout
    pad = 16
    label_w = 236
    right_w = 196
    row_h = 128
    header_h = 204
    footer_h = 124
    W = max(700, pad + label_w + PANEL_W + 22 + PANEL_W + 22 + right_w + pad)
    H = header_h + len(species) * row_h + footer_h
    img = Image.new("RGB", (W, H), (22, 22, 24))
    d = ImageDraw.Draw(img)
    f_title = font(20, bold=True)
    f_sub = font(12)
    f_small = font(10)
    f_species = font(15, bold=True)
    f_label = font(12)
    f_tiny = font(10)

    y = 12
    d.text((pad, y), "Teddy Boy (SMS) - Enemy Species Sprite Contact Sheet",
           fill=(255, 255, 255), font=f_title)
    y += 30
    lines = [
        "ROM-accurate rebuild: 4bpp patterns decoded from live emulator VRAM at the SAT pattern IDs;",
        "sprite palette = CRAM bytes 16..31 with SMS DAC levels (0/85/170/255), index 0 = transparent.",
        "Left panel = decoded art over the round backdrop (index 0); right panel = the emulator framebuffer crop.",
        "Every opaque pixel is re-validated against that crop (0 mismatches).",
    ]
    for line in lines:
        d.text((pad, y), line, fill=(185, 195, 210), font=f_sub)
        y += 16

    # sprite palette swatches (index 0 marked transparent)
    y += 6
    d.text((pad, y), "sprite palette (CRAM 16..31):", fill=(220, 220, 220),
           font=f_small)
    sw_x = pad + 190
    for i, col in enumerate(species[0]["_pal"]):
        x = sw_x + i * 24
        d.rectangle([x, y - 1, x + 21, y + 20], fill=col, outline=(90, 90, 90))
        d.text((x + 6, y + 22), "%X" % i, fill=(200, 200, 200), font=f_tiny)
        if i == 0:
            d.line([x, y - 1, x + 21, y + 20], fill=(255, 0, 255))
    y += 40
    d.text((pad, y),
           "Pattern IDs are SAT/VRAM numbers (row-major TL,TR,BL,BR). The chunk behind a pattern number "
           "is re-placed per round,", fill=(160, 160, 160), font=f_small)
    d.text((pad, y + 12),
           "so the same tuple resolves to a different chunk in another round; each strip names its source frame.",
           fill=(160, 160, 160), font=f_small)

    # ------------------------------------------------------------- species rows
    y = header_h
    for rec in species:
        sid = rec["species"]
        pal, grid, crop = rec["_pal"], rec["_grid"], rec["_crop"]
        rows = rec["rows"]
        h = rows * 8
        # left labels
        d.text((pad, y), "species %d" % sid, fill=(255, 255, 255), font=f_species)
        d.text((pad, y + 22),
               "state %s   handler %s" % (rec.get("state"), rec.get("handler")),
               fill=(180, 220, 255), font=f_label)
        d.text((pad, y + 38),
               "%s  (%dx%d, %d tiles)" % (rec.get("sprite_size_px"), 2, rows,
                                          2 * rows),
               fill=(200, 200, 200), font=f_label)
        d.text((pad, y + 54),
               "round %d  frame %d  slot %d" % (rec["round"], rec["dump_frame"],
                                                rec["sat_slot"]),
               fill=(200, 200, 200), font=f_label)
        d.text((pad, y + 70),
               "set: %s" % " ".join(p[2:] for p in rec["patterns"]),
               fill=(255, 230, 140), font=f_label)

        # decoded panel
        x1 = pad + label_w
        d.text((x1, y), "decoded", fill=(160, 220, 160), font=f_small)
        dec = render(grid, pal)
        img.paste(dec, (x1, y + 14))
        d.rectangle([x1 - 1, y + 13, x1 + PANEL_W, y + 14 + h * SCALE],
                    outline=(80, 110, 80))

        # emulator crop
        x2 = x1 + PANEL_W + 18
        d.text((x2, y), "emulator", fill=(160, 200, 255), font=f_small)
        emu = crop.resize((PANEL_W, h * SCALE), Image.NEAREST)
        img.paste(emu, (x2, y + 14))
        d.rectangle([x2 - 1, y + 13, x2 + PANEL_W, y + 14 + h * SCALE],
                    outline=(80, 100, 140))

        # right: pattern IDs in SAT order + validation
        x3 = x2 + PANEL_W + 18
        d.text((x3, y), "SAT patterns", fill=(220, 220, 220), font=f_small)
        for r in range(rows):
            ids = rec["patterns"][r * 2:r * 2 + 2]
            d.text((x3, y + 16 + r * 16), "  ".join(p[2:] for p in ids),
                   fill=(255, 230, 140), font=f_label)
        vy = y + 16 + rows * 16 + 6
        d.text((x3, vy), "opaque %d/%d match" % (rec["_opaque"], rec["_opaque"]),
               fill=(120, 240, 120), font=f_label)
        if rec["_panel"]:
            d.text((x3, vy + 16), "panel %d/%d (background px)"
                   % (rec["_panel_pixels"] - rec["_panel"], rec["_panel_pixels"]),
                   fill=(200, 200, 160), font=f_tiny)
        else:
            d.text((x3, vy + 16), "panel %d/%d match"
                   % (rec["_panel_pixels"], rec["_panel_pixels"]),
                   fill=(120, 240, 120), font=f_tiny)
        d.text((x3, vy + 30), "validated vs framebuffer", fill=(140, 180, 140),
               font=f_tiny)

        y += row_h
        d.line([pad, y - 6, W - pad, y - 6], fill=(48, 48, 54))

    # ------------------------------------------------------------------ footer
    y += 8
    d.text((pad, y), "Why the old sheet was wrong (fixed here):", fill=(255, 255, 255),
           font=f_label)
    notes = [
        "1. CRAM was parsed as 16-bit words with 5-bit channels *8, and the 16 background colours were applied to sprite",
        "   patterns. Correct: one byte per colour (bits 0-1 R, 2-3 G, 4-5 B), sprite half = CRAM bytes 16..31.",
        "2. Trace pattern IDs were used as assets/sprite_patterns.json atlas indices. The atlas is not VRAM-ordered.",
        "3. The atlas keeps only one art variant per VRAM number; the enemy bank is reloaded per round. Atlas cross-check:",
        "   %d of the %d pattern blobs match, %d differ, %d are absent from the atlas."
        % (atlas_hit, atlas_hit + atlas_miss + atlas_absent, atlas_miss, atlas_absent),
        "Artifacts: evidence/enemy_sprite_frames.json + evidence/species_frames/*.png (raw VRAM/CRAM + emulator crops).",
    ]
    for note in notes:
        d.text((pad, y + 16), note, fill=(175, 175, 185), font=f_small)
        y += 13

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print("wrote %s (%dx%d)" % (OUT, img.size[0], img.size[1]))
    for rec in species:
        print("species %d: %s  round %d frame %d  opaque %d/%d  panel %d/%d"
              % (rec["species"], " ".join(p[2:] for p in rec["patterns"]),
                 rec["round"], rec["dump_frame"], rec["_opaque"], rec["_opaque"],
                 rec["_panel_pixels"] - rec["_panel"], rec["_panel_pixels"]))
    print("atlas cross-check: %d match, %d differ, %d absent"
          % (atlas_hit, atlas_miss, atlas_absent))


if __name__ == "__main__":
    main()
