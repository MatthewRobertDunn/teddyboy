#!/usr/bin/env python3
"""Capture the native emerge PROMOTION frame (ROM 0x1D39) for every species.

The promotion frame is the frame the emerge countdown (object +0x16) reaches
0: the object's state becomes its species while the sprite pattern is still
the 0x2016 egg, because the species handler only rewrites the pattern on the
next frame's animation reload.

For each requested round this tool replays the ROM headless with the same
pokes the /tmp/sp sessions used (round code at 0xC018, mode byte 0xC016 = 0x82
- the ROM's own "start round" flag), dumps VRAM|CRAM|regs|RAM and the
framebuffer every frame, finds the first frame whose object state goes
0x11 -> species with a one-tile SAT block, locates the egg in the framebuffer
and writes

  evidence/species_frames/egg_sp<N>_r<R>_f<F>.png   8x8 native crop
  evidence/enemy_emerge_promotion.json              the recorded metadata

The dumps are written to a temporary directory and deleted; only the crops and
the JSON are kept.

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
      python3 tools/capture_emerge_promotion.py [--rounds 1,2,3,...]
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

from PIL import Image

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROM = '/tmp/rom_silent.sms'      # the shared headless session ROM (read-only)
CORE = '/tmp/gs_fix/platforms/libretro/gearsystem_libretro.so'
DUMPS = '/tmp/sp'                # shared /tmp/sp/g_rN script + poke files
FRONT = os.environ.get('FRONT_PPM', '/tmp/front_ppm')


def cram_rgb(v):
    """One CRAM byte -> the emulator's RGB (same quantisation as the core)."""
    r = ((v & 0x03) * 85) >> 3 << 3
    g = (((v >> 2) & 0x03) * 85) >> 2 << 2
    b = (((v >> 4) & 0x03) * 85) >> 3 << 3
    return (r, g, b)


def pattern_pixels(blob):
    """32-byte 4bpp pattern -> 8 rows of 8 palette indices."""
    rows = []
    for y in range(8):
        p0, p1, p2, p3 = blob[y * 4:y * 4 + 4]
        rows.append([((p0 >> (7 - x)) & 1) | (((p1 >> (7 - x)) & 1) << 1) |
                     (((p2 >> (7 - x)) & 1) << 2) | (((p3 >> (7 - x)) & 1) << 3)
                     for x in range(8)])
    return rows


def capture(round_no, frames, outdir):
    env = dict(os.environ, GSCORE=CORE)
    args = [FRONT, ROM, str(frames), os.path.join(outdir, 'out.wav'),
            '%s/g_r%d_script.txt' % (DUMPS, round_no),
            os.path.join(outdir, 'frames.log'), outdir, '1',
            '%s/g_r%d_poke.txt' % (DUMPS, round_no)]
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('capture failed: %s' % r.stderr[-400:])


def scan(round_no, outdir):
    """The first promotion frames of a capture: (frame, slot, species, egg,
    sat_x, sat_y, dx, dy, opaque, crop_path)."""
    found = []
    prev = {}
    for fp in sorted(glob.glob(os.path.join(outdir, 'f*.bin'))):
        frame = int(fp[-9:-4])
        raw = open(fp, 'rb').read()
        ram = raw[0x4030:]
        vram = raw[:0x4000]
        cram = raw[0x4000:0x4020]
        for slot in range(4, 12):
            b = 0x200 + 0x30 * slot
            st = ram[b]
            pst = prev.get(slot)
            prev[slot] = st
            if pst != 0x11 or st not in (1, 2, 3, 4, 5, 6, 7):
                continue
            slot_base = ram[b + 0x10]
            if slot_base < 0x80 or ram[b + 0x0F] != 1:
                continue
            base = (slot_base & 0x7E) >> 1
            egg = ram[0x680 + 2 * base + 1]
            sx = ram[0x680 + 2 * base]
            sy = ram[0x600 + base]
            pal = [cram_rgb(cram[i]) for i in range(16, 32)]
            grid = pattern_pixels(vram[egg * 32:egg * 32 + 32])
            frame_img = Image.open(fp.replace('.bin', '.ppm')).convert('RGB')
            px = frame_img.load()
            offset = opaque = None
            for dy in range(-8, 9):
                for dx in range(-8, 9):
                    bad = n = 0
                    for y in range(8):
                        for x in range(8):
                            ci = grid[y][x]
                            if not ci:
                                continue
                            n += 1
                            if px[(sx + dx + x) % 256,
                                  (sy + dy + y) % 192] != pal[ci]:
                                bad += 1
                    if not bad:
                        offset, opaque = (dx, dy), n
                        break
                if offset:
                    break
            if not offset:
                continue
            crop = Image.new('RGB', (8, 8))
            for y in range(8):
                for x in range(8):
                    crop.putpixel((x, y),
                                  px[(sx + offset[0] + x) % 256,
                                     (sy + offset[1] + y) % 192])
            name = 'egg_sp%d_r%d_f%05d.png' % (st, round_no, frame)
            path = os.path.join(HERE, 'evidence', 'species_frames', name)
            crop.save(path)
            found.append({
                'species': st,
                'egg_pattern': '0x%02X' % egg,
                'round': round_no,
                'promotion_frame': frame,
                'slot': slot,
                'sat_x': sx,
                'sat_y': sy,
                'crop_png': 'evidence/species_frames/' + name,
                'sprite_palette_rgb': [list(c) for c in pal],
                'render_offset': list(offset),
                'opaque_pixels': opaque,
                'opaque_mismatches': 0,
            })
            if len([f for f in found if f['species'] == st]) > 1:
                break
    return found


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--rounds', default='1,2,3,4,9,11,16')
    ap.add_argument('--frames', type=int, default=1500)
    args = ap.parse_args(argv)
    if not os.path.exists(FRONT):
        raise SystemExit('headless runner %s missing (build it from '
                         'tools/capture_emerge_promotion.py notes)' % FRONT)
    records = {}
    for rnd in [int(r) for r in args.rounds.split(',') if r]:
        outdir = tempfile.mkdtemp(prefix='egg_r%d_' % rnd)
        try:
            capture(rnd, args.frames, outdir)
            for rec in scan(rnd, outdir):
                records.setdefault(rec['species'], rec)
                print('species %d egg %s: round %d promotion frame %d '
                      'SAT(%d,%d) offset %s, %d opaque px pixel-exact'
                      % (rec['species'], rec['egg_pattern'], rnd,
                         rec['promotion_frame'], rec['sat_x'], rec['sat_y'],
                         rec['render_offset'], rec['opaque_pixels']))
        finally:
            shutil.rmtree(outdir, ignore_errors=True)
    missing = sorted(set(range(1, 8)) - set(records))
    out = os.path.join(HERE, 'evidence', 'enemy_emerge_promotion.json')
    old = {}
    if os.path.exists(out):
        old = json.load(open(out))
    old.update(records)
    json.dump(old, open(out, 'w'), indent=1, sort_keys=True)
    print('wrote %s (%d species%s)'
          % (out, len(old), ', missing %s' % missing if missing else ''))
    return 0


if __name__ == '__main__':
    sys.exit(main())
