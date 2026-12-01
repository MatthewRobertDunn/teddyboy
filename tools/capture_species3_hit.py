#!/usr/bin/env python3
"""Capture the native species-3 hit-reaction pose/frame cadence (ROM 0x221C).

The hit path is entered from the bullet test (0x069D -> 0x221C), which a
headless replay cannot reach without a live bullet.  The cadence is captured
instead by poking a LIVE round-11 species-3 monster into the hit-reaction
state: FLAGS1 = 0x09 (bit0 "initialised" + bit3 "hit"), TIMER16 (+0x16) = 1..7,
POSE (+0x07) = the 0x224C table value, ANIM_TIMER (+0x05) = 5, ANIM_RELOAD
(+0x06) = 1 and TIMER_B (+0x1D) = 0x28 - exactly the fields 0x221C writes.
The ROM's own handler then runs the hold path (0x21C7/0x21ED) and the
animation reload (sub_057F), so the recorded SAT patterns are native
behaviour, not a model.

For every TIMER16 value this tool records, frame by frame for 40 frames
(the TIMER_B hold), the object's POSE, frame index (+0x04), animation timer
and the four SAT pattern bytes.  The result is written to
evidence/species3_hit_cadence.json, which tools/test_enemy_species.py (and the
emerge suite) compare the engine against.

Run:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
      python3 tools/capture_species3_hit.py [--frame 612] [--slot 9]
"""
import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import tempfile

ROM = '/tmp/rom_silent.sms'      # shared headless session ROM (read-only)
CORE = '/tmp/gs_fix/platforms/libretro/gearsystem_libretro.so'
DUMPS = '/tmp/sp'                # shared /tmp/sp/g_r11 script + poke files
FRONT = os.environ.get('FRONT_PPM', '/tmp/front_ppm')
OBJ = 0xC200
STRIDE = 0x30
RAM_BASE = 0xC000
SAT_XPAT = 0x680      # SAT shadow 0xC680 relative to the RAM dump base

# ROM 0x224C: pose = table[(TIMER16 - 1) >> 1]
POSE_TABLE = (2, 3, 4, 4)
HOLD_FRAMES = 40                 # TIMER_B = 0x28


def sat_patterns(ram, slot):
    b = OBJ - RAM_BASE + STRIDE * slot
    slot_base = ram[b + 0x10]
    rows = ram[b + 0x0F]
    if slot_base < 0x80 or not rows:
        return []
    base = (slot_base & 0x7E) >> 1
    return [ram[SAT_XPAT + 2 * (base + i) + 1] for i in range(2 * rows)]


def poke_lines(frame, slot, hit_count):
    """One poke per field 0x221C writes (the ranges make it a single frame)."""
    b = OBJ + STRIDE * slot
    pose = POSE_TABLE[(hit_count - 1) >> 1]
    lines = ['302 500 C016 82', '302 500 C018 0B']   # the round-11 session
    lines.append('%d %d %X 09' % (frame, frame, b + 0x01))       # FLAGS1
    lines.append('%d %d %X %02X' % (frame, frame, b + 0x07, pose))
    lines.append('%d %d %X 05' % (frame, frame, b + 0x05))       # ANIM_TIMER
    lines.append('%d %d %X 01' % (frame, frame, b + 0x06))       # ANIM_RELOAD
    lines.append('%d %d %X %02X' % (frame, frame, b + 0x16, hit_count))
    lines.append('%d %d %X 28' % (frame, frame, b + 0x1D))       # TIMER_B
    return lines


def capture(round_no, frames, outdir, pokepath):
    env = dict(os.environ, GSCORE=CORE)
    args = [FRONT, ROM, str(frames), os.path.join(outdir, 'out.wav'),
            '%s/g_r%d_script.txt' % (DUMPS, round_no),
            os.path.join(outdir, 'frames.log'), outdir, '1', pokepath]
    r = subprocess.run(args, env=env, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit('capture failed: %s' % r.stderr[-400:])


def scan(outdir, slot, start, count):
    out = []
    for fp in sorted(glob.glob(os.path.join(outdir, 'f*.bin'))):
        frame = int(fp[-9:-4])
        if not (start <= frame < start + count):
            continue
        ram = open(fp, 'rb').read()[0x4030:]
        b = OBJ - RAM_BASE + STRIDE * slot
        o = ram[b:b + STRIDE]
        if not o[0] or o[0x11] != 3:
            continue
        out.append({
            'frame': frame,
            'state': o[0],
            'flags1': o[0x01],
            'pose': o[0x07],
            'anim_frame': o[0x04],
            'anim_timer': o[0x05],
            'anim_reload': o[0x06],
            'timer16': o[0x16],
            'timer_b': o[0x1D],
            'sat_patterns': sat_patterns(ram, slot),
        })
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--round', type=int, default=11)
    ap.add_argument('--frame', type=int, default=612,
                    help='frame to poke the hit state (a frame where a live '
                         'round-11 species-3 monster walks in slot 9)')
    ap.add_argument('--slot', type=int, default=9)
    ap.add_argument('--hits', default='1,2,3,4,5,6,7')
    args = ap.parse_args(argv)
    if not os.path.exists(FRONT):
        raise SystemExit('headless runner %s missing' % FRONT)
    out = {}
    for hit in [int(h) for h in args.hits.split(',') if h]:
        outdir = tempfile.mkdtemp(prefix='hit%d_' % hit)
        pokepath = os.path.join(outdir, 'pokes.txt')
        with open(pokepath, 'w') as fh:
            fh.write('\n'.join(poke_lines(args.frame, args.slot, hit)) + '\n')
        try:
            capture(args.round, args.frame + HOLD_FRAMES + 8, outdir, pokepath)
            recs = scan(outdir, args.slot, args.frame, HOLD_FRAMES)
        finally:
            shutil.rmtree(outdir, ignore_errors=True)
        if not recs:
            raise SystemExit('no species-3 records captured for hit %d' % hit)
        out[str(hit)] = {
            'pose': POSE_TABLE[(hit - 1) >> 1],
            'frames': recs,
        }
        print('hit %d: pose %d, %d frames, first hit-pose SAT at +%d'
              % (hit, POSE_TABLE[(hit - 1) >> 1], len(recs),
                 next((i for i, r in enumerate(recs)
                       if r['sat_patterns'] and r['pose'] >= 2
                       and r['sat_patterns'][0] > 0x50), None)))
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'evidence', 'species3_hit_cadence.json')
    json.dump(out, open(path, 'w'), indent=1, sort_keys=True)
    print('wrote %s' % path)
    return 0


if __name__ == '__main__':
    sys.exit(main())
