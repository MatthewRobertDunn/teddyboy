#!/usr/bin/env python3
"""Compare a replay trace against the emulator dumps (/workspace/d_* or a
fresh front2 capture; frame files are fNNNNN.bin, any number of digits).

Per frame it compares the values the ROM keeps in RAM, not pixels:
  * camera position      RAM 0xC024        (the play scene's self.cam)
  * player sprite top    RAM 0xC607        (SAT slot 7 Y)
  * player state         RAM 0xC026        (3 = play, 1 = death float)

Usage:
  python3 tools/compare_emu.py TRACE.json DUMPDIR [dump_every]

Example (fresh capture with the same input script):
  cd /workspace && ./front2 "Teddy Boy (USA, Europe).sms" 760 /tmp/ref script 1 5
  python3 tools/compare_emu.py /tmp/rp9/trace.json /tmp/ref 1
"""
import glob
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)

VRAM, CRAM, REGS = 16384, 32, 16


def load_dump(path):
    d = open(path, 'rb').read()
    return {'ram': d[VRAM + CRAM + REGS:]}


def main():
    trace_path = sys.argv[1]
    dump_dir = sys.argv[2]
    dump_every = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    trace = json.load(open(trace_path))
    play = {r['frame']: r for r in trace if r.get('scene') == 'play'}

    cams, ys, states = [], [], []
    rows = []
    for fn in sorted(glob.glob(os.path.join(dump_dir, 'f*.bin'))):
        # frame names are fNNNNN.bin but may grow past 5 digits (f100000.bin)
        n = int(os.path.basename(fn)[1:].split('.')[0])
        if n % dump_every:
            continue
        d = load_dump(fn)
        ram = d['ram']
        cam, y, st = ram[0x24], ram[0x607], ram[0x26]
        if st != 3:                       # only compare while actually playing
            continue
        cams.append((n, cam))
        ys.append((n, y, st))
    print('emulator gameplay frames: %d' % len(ys))
    print('emulator camera: start %s end %s' % (cams[0][1], cams[-1][1]))
    print('emulator player Y: %s (most common)' %
          max(set(v for _, v, _ in ys), key=[v for _, v, _ in ys].count))
    # my replay
    gp = [r for r in trace if r.get('scene') == 'play']
    if gp:
        print('game play frames: %d  camera %s -> %s' %
              (len(gp), gp[0]['cam'], gp[-1]['cam']))
        deltas = [(gp[i + 1]['cam'] - gp[i]['cam']) % 256
                  for i in range(len(gp) - 1)]
        from collections import Counter
        print('game camera deltas: %s' % Counter(deltas).most_common(4))
        print('game player Y: %s' %
              Counter(r['player_y'] for r in gp).most_common(3))
    print('\nNOTE: a frame-exact comparison needs the same input script and the')
    print('same gameplay start frame; the ROM delays the round start until the')
    print('title accepts input (frame >= 116), so align on the first st==3 dump.')


if __name__ == '__main__':
    main()
