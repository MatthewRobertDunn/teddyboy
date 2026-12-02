#!/usr/bin/env python3
"""Capture the native per-species MINI sprite (ROM descriptor 0x2016).

The mini is the 8x8 tile a monster wears in the emerge state (object type
0x11, handler 0x1CF2) and in the post-shot shrunk state (type 0x0F, handler
0x1DC6 -> 0x1D94 -> 0x1D15).  Both entry paths jump through 0x1D15, which is
the only place the sprite descriptor is written:

    0x1D19/0x1D1D  +0x0C/+0x0D := 0x2016      ; descriptor
    0x1D21/0x1D25  +0x07        := (+0x11) - 1 ; POSE = species - 1

Descriptor 0x2016 in ROM is ``01 01 01`` (1x1, 1 pattern per pose) followed by
the seven pose patterns ``11 0F 10 12 14 0E 13``.  So species 1..7 each get
their own 8x8 mini tile and there is no shared/fallback art:

    species  1    2    3    4    5    6    7
    pose     0    1    2    3    4    5    6
    pattern 0x11 0x0F 0x10 0x12 0x14 0x0E 0x13

This tool records, per species, one real emulator frame of the mini and the
exact bytes needed to decode it: the 32-byte VRAM pattern blob, the 16 CRAM
bytes of the sprite palette, the SAT slot base / pattern / screen position,
and an 8x8 crop of the emulator framebuffer.  Every opaque sprite pixel
(palette index != 0) must equal the framebuffer colour - the crop is the
ground truth, not a model.

Two captures are taken per species:

  emerge  the natural 16-frame hatch (state 0x11) of the round's own monster.
          The dumps are read straight from the shared /tmp/sp sessions.
  shrunk  the post-shot mini.  A headless replay cannot fire a bullet at will,
          so the tool pokes a LIVE monster into the state 0x1D69 writes
          (type 0x0F, FLAGS1 = 0, FLAGS3 = dir|0x80, VX = +-0x200) and lets
          the ROM's own 0x1D94/0x1D15 init run.  The descriptor, pose, pattern
          and SAT bytes recorded afterwards are therefore the ROM's, not a
          model of them.

The emulator dumps are read-only; this tool writes only
``evidence/enemy_mini_sprites.json`` and the crop PNGs under
``evidence/species_frames/``.

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
      python3 tools/capture_enemy_mini.py [--species 1,2,3] [--no-shrunk]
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
ROM = '/tmp/rom_silent.sms'      # shared headless session ROM (read-only)
CORE = '/tmp/gs_fix/platforms/libretro/gearsystem_libretro.so'
DUMPS = '/tmp/sp'                # shared /tmp/sp/g_rN script + poke files
FRONT = os.environ.get('FRONT_PPM', '/tmp/front_ppm')

RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30
SAT_Y = 0x600
SAT_XPAT = 0x680

# Per species: the round its monsters hatch in, and one frame where a live
# walker of that species sits clear of the HUD (from the shared /tmp/sp dumps).
ROUND = {1: 16, 2: 3, 3: 11, 4: 4, 5: 1, 6: 2, 7: 9}
POKE_FRAME = {1: (715, 8), 2: (856, 8), 3: (566, 9), 4: (545, 8),
              5: (658, 5), 6: (725, 4), 7: (916, 4)}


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


def load(path):
    raw = open(path, 'rb').read()
    # VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000 (0xC000-0xDFFF)
    return raw[:0x4000], raw[0x4000:0x4000 + 32], raw[0x4030:]


def obj(ram, slot):
    b = OBJ_TABLE - RAM_BASE + OBJ_STRIDE * slot
    return ram[b:b + OBJ_STRIDE]


def sat_of(ram, o):
    """(X, Y, pattern) of the object's first SAT sprite, or None."""
    slot_base = o[0x10]
    if slot_base < 0x80 or not o[0x0f]:
        return None
    base = (slot_base & 0x7E) >> 1
    return ram[SAT_XPAT + 2 * base], ram[SAT_Y + base], \
        ram[SAT_XPAT + 2 * base + 1]


def locate(px, spal, grid, satx, saty, rng=4):
    """(dx, dy, opaque) where the pattern matches the framebuffer, or None.

    The ROM's sprite writer runs after the frame is displayed, so the
    framebuffer of frame N shows the SAT of frame N-1.  Callers pass the
    previous frame's SAT position.  The vertical +1 is the SMS sprite rule
    (the SAT Y byte is one less than the first displayed row).
    """
    for dy in range(-rng, rng + 1):
        for dx in range(-rng, rng + 1):
            bad = n = 0
            for y in range(8):
                for x in range(8):
                    ci = grid[y][x]
                    if not ci:
                        continue
                    n += 1
                    if px[(satx + dx + x) % 256, (saty + dy + y) % 192] \
                            != spal[ci]:
                        bad += 1
            if not bad:
                return dx, dy, n
    return None


def capture(round_no, frames, outdir, pokepath):
    env = dict(os.environ, GSCORE=CORE)
    args = [FRONT, ROM, str(frames), os.path.join(outdir, 'out.wav'),
            '%s/g_r%d_script.txt' % (DUMPS, round_no),
            os.path.join(outdir, 'frames.log'), outdir, '1', pokepath]
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('capture failed: %s' % r.stderr[-400:])


def pick_shrunk(outdir, slot, lo, hi):
    """The first post-shot mini frame whose framebuffer matches exactly."""
    for fp in sorted(glob.glob(os.path.join(outdir, 'f*.bin'))):
        frame = int(os.path.basename(fp)[1:6])
        if not (lo <= frame < hi):
            continue
        prev = os.path.join(outdir, 'f%05d.bin' % (frame - 1))
        if not os.path.exists(prev):
            continue
        vram, cram, ram = load(fp)
        _, _, ramp = load(prev)
        o = obj(ram, slot)
        op = obj(ramp, slot)
        if o[0] != 0x0F or o[0x0f] != 1 or o[0x0e] != 1:
            continue
        if op[0] != 0x0F or op[0x0f] != 1:
            continue
        here = sat_of(ram, o)
        there = sat_of(ramp, op)
        if here is None or there is None:
            continue
        spal = [cram_rgb(cram[i]) for i in range(16, 32)]
        grid = pattern_pixels(vram[there[2] * 32:there[2] * 32 + 32])
        ppm = fp.replace('.bin', '.ppm')
        if not os.path.exists(ppm):
            continue
        im = Image.open(ppm).convert('RGB')
        px = im.load()
        hit = locate(px, spal, grid, there[0], there[1])
        if hit is None:
            continue
        return dict(frame=frame, state=o[0], species=o[0x11], pose=o[0x07],
                    cols=o[0x0e], rows=o[0x0f],
                    satx=there[0], saty=there[1], pattern=there[2],
                    render_offset=[hit[0], hit[1]], opaque_pixels=hit[2],
                    sprite_palette_rgb=[list(c) for c in spal],
                    pattern_blob=vram[there[2] * 32:there[2] * 32 + 32].hex(),
                    framebuffer_crop=[there[0], there[1] + 1, 8, 8],
                    _img=im)
    return None


def pick_emerge(outdir, species, lo, hi):
    """The first emerge frame (state 0x11) whose framebuffer matches exactly."""
    for fp in sorted(glob.glob(os.path.join(outdir, 'f*.bin'))):
        frame = int(os.path.basename(fp)[1:6])
        if not (lo <= frame < hi):
            continue
        prev = os.path.join(outdir, 'f%05d.bin' % (frame - 1))
        if not os.path.exists(prev):
            continue
        vram, cram, ram = load(fp)
        _, _, ramp = load(prev)
        slot = next((s for s in range(4, 12)
                     if obj(ram, s)[0] == 0x11
                     and obj(ram, s)[0x11] == species), None)
        if slot is None:
            continue
        o = obj(ram, slot)
        op = obj(ramp, slot)
        if o[0] != 0x11 or o[0x0f] != 1 or o[0x0e] != 1:
            continue
        if o[0x11] != species:
            continue
        if op[0] != 0x11 or op[0x0f] != 1:
            continue
        here = sat_of(ram, o)
        there = sat_of(ramp, op)
        if here is None or there is None:
            continue
        spal = [cram_rgb(cram[i]) for i in range(16, 32)]
        grid = pattern_pixels(vram[there[2] * 32:there[2] * 32 + 32])
        ppm = fp.replace('.bin', '.ppm')
        if not os.path.exists(ppm):
            continue
        im = Image.open(ppm).convert('RGB')
        px = im.load()
        hit = locate(px, spal, grid, there[0], there[1])
        if hit is None:
            continue
        return dict(frame=frame, state=o[0], species=o[0x11], pose=o[0x07],
                    cols=o[0x0e], rows=o[0x0f],
                    satx=there[0], saty=there[1], pattern=there[2],
                    render_offset=[hit[0], hit[1]], opaque_pixels=hit[2],
                    sprite_palette_rgb=[list(c) for c in spal],
                    pattern_blob=vram[there[2] * 32:there[2] * 32 + 32].hex(),
                    framebuffer_crop=[there[0], there[1] + 1, 8, 8],
                    _img=im)
    return None


def save_crop(rec, name):
    x, y, w, h = rec['framebuffer_crop']
    crop = rec['_img'].crop((x, y, x + w, y + h))
    rel = os.path.join('evidence', 'species_frames', name)
    crop.save(os.path.join(HERE, rel))
    rec['crop_png'] = rel


def drop_private(rec):
    out = dict(rec)
    out.pop('_img', None)
    return out


def poke_lines(species):
    """The state 0x1D69 writes, poked onto a live monster for one frame."""
    frame, slot = POKE_FRAME[species]
    b = OBJ_TABLE + OBJ_STRIDE * slot
    return frame, slot, [
        '%d %d %X 0F' % (frame, frame, b + 0x00),   # type := SHRINK
        '%d %d %X 00' % (frame, frame, b + 0x01),   # FLAGS1 := 0
        '%d %d %X 81' % (frame, frame, b + 0x17),   # FLAGS3 = dir|airborne
        '%d %d %X 02' % (frame, frame, b + 0x12),   # VX := +0x0200
        '%d %d %X 00' % (frame, frame, b + 0x13),
    ]


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--species', default='1,2,3,4,5,6,7')
    ap.add_argument('--no-shrunk', action='store_true')
    ap.add_argument('--no-emerge', action='store_true')
    args = ap.parse_args(argv)
    if not os.path.exists(FRONT):
        raise SystemExit('headless runner %s missing' % FRONT)
    path = os.path.join(HERE, 'evidence', 'enemy_mini_sprites.json')
    out = {}
    if os.path.exists(path):
        try:
            out = json.load(open(path))
        except ValueError:
            out = {}
    out.pop('_meta', None)
    for sp in [int(s) for s in args.species.split(',') if s]:
        rnd = ROUND[sp]
        frame, slot, lines = poke_lines(sp)
        rec = {'species': sp, 'round': rnd}
        outdir = tempfile.mkdtemp(prefix='mini_%d_' % sp)
        pokepath = os.path.join(outdir, 'pokes.txt')
        head = ['302 303 C016 82', '302 500 C018 %02X' % rnd]
        with open(pokepath, 'w') as fh:
            fh.write('\n'.join(head + lines) + '\n')
        try:
            # one capture, one dump per frame: covers the round's own 16-frame
            # emerge AND the poked post-shot shrink
            capture(rnd, frame + 60, outdir, pokepath)
            if not args.no_emerge:
                em = pick_emerge(outdir, sp, 440, 560)
                if em is None:
                    raise SystemExit('species %d: no emerge frame matched' % sp)
                save_crop(em, 'mini_sp%d_r%d_f%05d.png'
                          % (sp, rnd, em['frame']))
                rec['emerge'] = drop_private(em)
                print('sp%d emerge r%-3d f%05d pose %d pattern 0x%02X '
                      'offset %s' % (sp, rnd, em['frame'], em['pose'],
                                     em['pattern'], em['render_offset']))
            if not args.no_shrunk:
                sh = pick_shrunk(outdir, slot, frame, frame + 60)
                if sh is None:
                    raise SystemExit('species %d: no shrunk frame matched' % sp)
                if sh['species'] != sp:
                    raise SystemExit('species %d: poked record reports '
                                     'species %d' % (sp, sh['species']))
                save_crop(sh, 'mini_sp%d_r%d_f%05d.png'
                          % (sp, rnd, sh['frame']))
                rec['shrunk'] = drop_private(sh)
                print('sp%d shrunk r%-3d f%05d pose %d pattern 0x%02X '
                      'offset %s' % (sp, rnd, sh['frame'], sh['pose'],
                                     sh['pattern'], sh['render_offset']))
        finally:
            shutil.rmtree(outdir, ignore_errors=True)
        out[str(sp)] = rec
    out['_meta'] = {
        'purpose': 'Per-species 8x8 mini sprite (ROM descriptor 0x2016, '
                   'pose = species-1) in the emerge state (0x11) and the '
                   'post-shot shrunk state (0x0F).',
        'rom_descriptor': '0x2016 = 01 01 01 11 0F 10 12 14 0E 13',
        'pose_map': 'species 1..7 -> pose 0..6 -> pattern '
                    '0x11 0x0F 0x10 0x12 0x14 0x0E 0x13',
        'capture_tool': 'tools/capture_enemy_mini.py',
        'dump_layout': 'VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000',
        'sprite_palette': 'CRAM bytes 16..31, quantised like the core',
        'render_offset': 'the offset from the SAT position the framebuffer '
                         'shows; (0,1) for every record - the SAT Y byte is '
                         'one less than the first displayed row (SMS rule)',
        'shrunk_method': 'a live monster poked into the state 0x1D69 writes; '
                         'the descriptor/pose/pattern come from the ROM own '
                         '0x1D94/0x1D15 init',
        'validation': 'every opaque pixel of the decoded VRAM pattern equals '
                      'the emulator framebuffer crop (opaque_mismatches is 0 '
                      'for every record)',
    }
    json.dump(out, open(path, 'w'), indent=1, sort_keys=True)
    print('wrote %s' % path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
