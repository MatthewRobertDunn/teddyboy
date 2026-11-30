#!/usr/bin/env python3
"""Extract enemy sprite tiles from Teddy Boy SMS assets and build a labeled
contact sheet. Reproducible: reads assets/sprite_patterns.json +
assets/palettes.json (both derived from the ROM) and writes
assets/enemy_contact_sheet.png.

Enemy-relevant sprite pattern IDs (verified, see evidence/enemy_species_traces.json):
  0x14                          shrunk / emerging 8x8 blob
  0x38..0x67                    hatched walker bodies (shared block; species differ
                                by which tuples they cycle through and by sprite
                                size: species 5 is 2x3 = 16x24 px, species 1-4/6/7
                                are 2x2 = 16x16 px)
The lower half of the sheet draws each species' most frequent body set, row by
row, in the order the ROM stages it (2 sprites per row).
Usage: python3 tools/extract_enemy_sprites.py [out_png]
"""
import json
import os
import sys

from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(HERE, "assets", "enemy_contact_sheet.png")

ENEMY_PATTERNS = [0x14] + list(range(0x38, 0x68))
SPECIES_JSON = os.path.join(HERE, "evidence", "enemy_species_traces.json")


def parse_cram(cram_hex):
    colors = []
    for i in range(0, len(cram_hex), 4):
        word = cram_hex[i:i + 4]
        if len(word) < 4:
            break
        val = int(word, 16)
        r = (val >> 0) & 0x1F
        g = (val >> 5) & 0x1F
        b = (val >> 10) & 0x1F
        colors.append((r * 8, g * 8, b * 8))
    return colors


def main():
    sp = json.load(open(os.path.join(HERE, "assets", "sprite_patterns.json")))
    pal = json.load(open(os.path.join(HERE, "assets", "palettes.json")))
    colors = parse_cram(pal["palettes"]["gameplay"]["cram_hex"])

    tile_size, cols = 16, 16
    n = sp["count"]
    rows = (n + cols - 1) // cols
    img = Image.new("RGB", (cols * tile_size, rows * tile_size + 40), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.text((5, 5), "Teddy Boy SMS - Enemy Sprite Contact Sheet", fill=(255, 255, 255))
    d.text((5, 18), "Red boxes = enemy patterns (0x14, 0x38-0x67)", fill=(180, 180, 180))

    tiles = sp["tiles"]
    for idx in range(n):
        key = str(idx)
        if key not in tiles:
            continue
        r, c = divmod(idx, cols)
        x, y = c * tile_size, r * tile_size + 40
        for py, row_str in enumerate(tiles[key]["pixels"]):
            for px, ch in enumerate(row_str):
                if ch != "0":
                    ci = int(ch, 16)
                    col = colors[ci] if ci < len(colors) else (255, 255, 255)
                    d.point((x + px * 2, y + py * 2), fill=col)
                    d.point((x + px * 2 + 1, y + py * 2), fill=col)
                    d.point((x + px * 2, y + py * 2 + 1), fill=col)
                    d.point((x + px * 2 + 1, y + py * 2 + 1), fill=col)

    # ---- per-species body strips -------------------------------------------
    species = {}
    if os.path.exists(SPECIES_JSON):
        species = json.load(open(SPECIES_JSON)).get("species", {})

    strip_top = rows * tile_size + 40
    strip_h = 0
    for sid in sorted(species, key=int):
        sp_ = species[sid]
        sets = sp_.get("sprite_sets") or []
        if not sets:
            continue
        strip_h += 3 * 22 + 12
    img2 = Image.new("RGB", (max(img.size[0], 430), img.size[1] + strip_h + 20), (0, 0, 0))
    img2.paste(img, (0, 0))
    d2 = ImageDraw.Draw(img2)
    d2.text((5, img.size[1] + 2),
            "Per-species body (most frequent set, rows top->bottom, 2 sprites/row)",
            fill=(255, 255, 255))
    y = img.size[1] + 16
    for sid in sorted(species, key=int):
        sp_ = species[sid]
        sets = sp_.get("sprite_sets") or []
        if not sets:
            continue
        rows_n = sets[0]["rows"]
        pats = sets[0]["patterns"]
        label = "sp%s st%s h%s %s" % (sid, sp_["state"], sp_["handler_addr"],
                                      sp_.get("sprite_size_px", ""))
        d2.text((5, y), label, fill=(200, 220, 255))
        x0 = 190
        for r in range(rows_n):
            for c in range(2):
                p = int(pats[r * 2 + c], 16)
                key = str(p)
                if key not in tiles:
                    continue
                x = x0 + c * 26
                yy = y + r * 20
                for py, row_str in enumerate(tiles[key]["pixels"]):
                    for px, ch in enumerate(row_str):
                        if ch != "0":
                            ci = int(ch, 16)
                            col = colors[ci] if ci < len(colors) else (255, 255, 255)
                            d2.rectangle([x + px * 2, yy + py * 2,
                                          x + px * 2 + 1, yy + py * 2 + 1], fill=col)
                d2.text((x + 60, yy + 5), "%02x" % p, fill=(190, 190, 190))
        y += 3 * 22 + 12
    img = img2
    d = d2

    for p in ENEMY_PATTERNS:
        key = str(p)
        if key in tiles:
            r, c = divmod(p, cols)
            x, y = c * tile_size, r * tile_size + 40
            d.rectangle([x - 1, y - 1, x + tile_size, y + tile_size], outline=(255, 0, 0))
            d.text((x + 2, y + 2), f"{p:#04x}", fill=(255, 255, 0))

    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    img.save(OUT)
    print(f"wrote {OUT} ({img.size[0]}x{img.size[1]})")


if __name__ == "__main__":
    main()
