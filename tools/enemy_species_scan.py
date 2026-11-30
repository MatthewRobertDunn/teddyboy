#!/usr/bin/env python3
"""Enemy species / entity-type evidence scanner for Teddy Boy (SMS).

Two modes:

  --plan
      Print the exact, ROM-preserving recipe used to reach a later round:
      input script + RAM pokes for the instrumented headless runner
      (/tmp/front2_poke, see docs/enemy_species.md section "How to reproduce").
      Nothing is patched in the ROM; the round index is written into RAM.

  --scan ROUND:DIR [ROUND:DIR ...] --out evidence/enemy_species_traces.json
      Read per-frame dumps (VRAM 0x4000 + CRAM 32 + VDP regs 16 + RAM 8192,
      produced by the runner) and extract, for every frame:

        * the 12 object records at 0xC200 + 0x30*k
            +0x00 state, +0x01 flags, +0x02 sub-state, +0x09 X, +0x0B Y,
            +0x0F sprite rows, +0x10 sprite slot base, +0x11 species,
            +0x12/+0x13 vx (8.8), +0x14/+0x15 vy (8.8), +0x17 flag byte
        * the sprite staging area 0xC600 (Y), 0xC680 (X), 0xC681 (pattern)

      and summarise per species: state/handler, sprite pattern sets, vx,
      per-frame dx/dy histograms, airborne / wall-hit frame counts.

Only Python's stdlib is needed.  The dump layout matches front2.c/front2_poke.c
(RAM window is the last 8192 bytes, i.e. 0xC000-0xDFFF).
"""
import argparse
import collections
import glob
import json
import os
import sys

DUMP_HDR = 0x4000 + 32 + 16          # VRAM + CRAM + VDP regs
RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30
OBJ_COUNT = 12
SAT_Y = 0xC600
SAT_XPAT = 0xC680

# OBJECT_JUMPTABLE at ROM 0x1945, index = (state & 0x3F) - 1
OBJECT_JUMPTABLE = [
    0x28BE, 0x2367, 0x2198, 0x25A2, 0x2020, 0x2285, 0x2424, 0x197D,
]

PLAN = """\
# Reaching a later round without touching the ROM (verified recipe)
#
# 1. Runner (headless libretro, Gearsystem core), see tools/enemy_species_scan.py:
#      /tmp/front2_poke ROM frames OUTDIR script.txt dump_every shot_every pokes.txt
#    (source: front2.c + the poke patch; dumps VRAM+CRAM+regs+RAM per frame)
#
# 2. Input script (frame ranges, inclusive-from/exclusive-to):
#      300 306 a
#
# 3. Poke script (from to addr value, hex):
#      302 303 C016 82      ; state 2 + bit7 => round-load routine l3fcdh (0x3FCD)
#      302 500 C018 04      ; round index read by ROUTINE_0DC3 (0x0E2D): 0xC018
#
#    The A press at frame 300 starts the game; poking 0xC016/0xC018 at frame 302
#    makes the *first* round load use round N, so the level map, the entity list
#    (0xCB81/0xCB82) and the per-round backdrop are all genuine round-N data.
#
#    Do NOT poke 0xC018 after the round has loaded: 0xC052 (level-pointer
#    offset) is only recomputed inside the round-load routine, so the map stays
#    round 1 (observed: C052=0x0002, map identical to round 1).
#
# 4. Rounds 51..102: the loader does `cp 0x33 / sub 0x32`, so index>=51 wraps
#    to round-50 (verified: poking 51 loads round 1, 52 loads round 2).
#
# 5. Species reachable per round = high nibble of every entity byte in the
#    round's entity list (record+2 at 0xCB82+0x10k).  Round 1 only contains
#    species 5; species 1..4, 6, 7 need rounds 2..50 (see evidence JSON).
"""


def load_dump(path):
    raw = open(path, "rb").read()
    return raw[:0x4000], raw[DUMP_HDR:DUMP_HDR + 8192]


def ram8(ram, addr):
    return ram[addr - RAM_BASE]


def objects(ram):
    out = []
    for k in range(OBJ_COUNT):
        b = OBJ_TABLE + OBJ_STRIDE * k
        st = ram8(ram, b + 0x00)
        if not st:
            continue
        out.append({
            "slot": k,
            "state": st,
            "flags": ram8(ram, b + 0x01),
            "sub": ram8(ram, b + 0x02),
            "x": ram8(ram, b + 0x09),
            "y": ram8(ram, b + 0x0B),
            "rows": ram8(ram, b + 0x0F),
            "slot_base": ram8(ram, b + 0x10),
            "species": ram8(ram, b + 0x11),
            "vx": (ram8(ram, b + 0x12) << 8) | ram8(ram, b + 0x13),
            "vy": (ram8(ram, b + 0x14) << 8) | ram8(ram, b + 0x15),
            "f17": ram8(ram, b + 0x17),
        })
    return out


def sprite_set(ram, o):
    """Return the (rows, [patterns]) sprite grid of one object, or None.

    The draw routine (sub_04BBH) writes ix+0x0F rows of two 8-px sprites
    starting at slot (ix+0x10 & 0x7E) >> 1.
    """
    if o["slot_base"] < 0x80 or not o["rows"]:
        return None
    sb = (o["slot_base"] & 0x7E) >> 1
    pats, ys = [], []
    for i in range(2 * o["rows"]):
        p = ram8(ram, SAT_XPAT + 2 * (sb + i) + 1)
        y = ram8(ram, SAT_Y + sb + i)
        pats.append(p)
        ys.append(y)
    if not all(0x30 <= p <= 0x6F for p in pats):
        return None
    if not all(y < 0xC0 for y in ys):
        return None
    return o["rows"], pats


def scan(round_no, dumpdir):
    files = sorted(glob.glob(os.path.join(dumpdir, "f*.bin")))
    if not files:
        return None
    per_species = collections.defaultdict(lambda: {
        "frames": 0,
        "states": collections.Counter(),
        "vx": collections.Counter(),
        "vy": collections.Counter(),
        "dx": collections.Counter(),
        "dy": collections.Counter(),
        "f17": collections.Counter(),
        "sets": collections.Counter(),
        "first_frame": None,
        "rounds": set(),
        "landings": 0,
        "wall_frames": 0,
        "air_frames": 0,
    })
    prev = {}
    n_obj = 0
    for fn in files:
        fr = int(os.path.basename(fn)[1:6])
        _, ram = load_dump(fn)
        objs = objects(ram)
        n_obj += len(objs)
        cur = {}
        for o in objs:
            s = o["species"]
            d = per_species[s]
            d["frames"] += 1
            d["states"][o["state"]] += 1
            d["vx"][o["vx"]] += 1
            d["vy"][o["vy"]] += 1
            d["f17"][o["f17"]] += 1
            d["rounds"].add(round_no)
            if o["f17"] & 0x80:
                d["air_frames"] += 1
            if o["f17"] & 0x40:
                d["wall_frames"] += 1
            if d["first_frame"] is None:
                d["first_frame"] = fr
            key = (o["slot"], s)
            if key in prev:
                dx = o["x"] - prev[key][0]
                dy = o["y"] - prev[key][1]
                if dx > 128:
                    dx -= 256
                if dx < -128:
                    dx += 256
                if dy > 128:
                    dy -= 256
                if dy < -128:
                    dy += 256
                d["dx"][dx] += 1
                d["dy"][dy] += 1
            if prev.get(key + ("air",)) and not (o["f17"] & 0x80):
                d["landings"] += 1
            cur[key] = (o["x"], o["y"])
            cur[key + ("air",)] = bool(o["f17"] & 0x80)
            ss = sprite_set(ram, o)
            if ss:
                d["sets"][(ss[0], tuple(ss[1]))] += 1
        prev = cur
    return per_species, n_obj, len(files)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", action="store_true")
    ap.add_argument("--scan", nargs="+", metavar="ROUND:DIR")
    ap.add_argument("--out")
    args = ap.parse_args(argv)
    if args.plan:
        print(PLAN)
        return 0
    if not args.scan:
        ap.error("need --plan or --scan")

    species = collections.defaultdict(lambda: {
        "frames": 0, "states": collections.Counter(), "vx": collections.Counter(),
        "vy": collections.Counter(), "dx": collections.Counter(), "dy": collections.Counter(),
        "f17": collections.Counter(), "sets": collections.Counter(),
        "first_frame": None, "rounds": set(),
        "landings": 0, "wall_frames": 0, "air_frames": 0,
    })
    traces = []
    for spec in args.scan:
        r_s, dirname = spec.split(":", 1)
        r = int(r_s)
        res = scan(r, dirname)
        if not res:
            traces.append({"round": r, "dir": dirname, "status": "missing"})
            continue
        per, n_obj, n_frames = res
        traces.append({"round": r, "dir": dirname, "frames": n_frames,
                       "object_frames": n_obj, "status": "ok"})
        for s, d in per.items():
            agg = species[s]
            for k in ("states", "vx", "vy", "dx", "dy", "f17", "sets"):
                agg[k].update(d[k])
            agg["frames"] += d["frames"]
            agg["landings"] += d["landings"]
            agg["wall_frames"] += d["wall_frames"]
            agg["air_frames"] += d["air_frames"]
            agg["rounds"] |= d["rounds"]
            if agg["first_frame"] is None:
                agg["first_frame"] = d["first_frame"]

    def hexc(c, n=6):
        return [{"value": "0x%04X" % v if v <= 0xFFFF else v, "frames": n_}
                for v, n_ in c.most_common(n)]

    out = {
        "_meta": {
            "tool": "tools/enemy_species_scan.py",
            "object_table": "0xC200 + 0x30*k (12 records), fields as in module docstring",
            "sat": "0xC600 Y, 0xC680 X, 0xC681 pattern (RAM staging copied to VRAM 0x3F00)",
            "handlers": "OBJECT_JUMPTABLE (ROM 0x1945), index = (state & 0x3F) - 1",
        },
        "species": {},
        "traces": traces,
    }
    for s in sorted(species):
        if s == 0:
            continue  # species 0 = player / non-enemy objects sharing the table
        d = species[s]
        sets = []
        for key, n in d["sets"].most_common(12):
            rows, pats = key
            sets.append({"rows": rows, "patterns": ["0x%02X" % p for p in pats], "frames": n})
        rows_mode = collections.Counter()
        for key, n in d["sets"].items():
            rows_mode[key[0]] += n
        out["species"][str(s)] = {
            "species": s,
            "state": s,
            "handler": "0x%04X" % OBJECT_JUMPTABLE[s - 1] if 1 <= s <= 7 else None,
            "frames": d["frames"],
            "rounds": sorted(d["rounds"]),
            "first_frame": d["first_frame"],
            "states_seen": {("0x%02X" % k): v for k, v in d["states"].most_common()},
            "sprite_rows": (rows_mode.most_common(1)[0][0] if rows_mode else None),
            "sprite_sets": sets,
            "vx_8_8": hexc(d["vx"]),
            "vy_8_8": hexc(d["vy"]),
            "dx_per_frame": {str(k): v for k, v in sorted(d["dx"].items())},
            "dy_per_frame": {str(k): v for k, v in sorted(d["dy"].items())},
            "f17_values": {("0x%02X" % k): v for k, v in d["f17"].most_common(8)},
            "airborne_frame_pct": round(100.0 * d["air_frames"] / d["frames"], 1) if d["frames"] else None,
            "wall_flag_frame_pct": round(100.0 * d["wall_frames"] / d["frames"], 1) if d["frames"] else None,
            "landing_events": d["landings"],
        }
    if args.out:
        with open(args.out, "w") as f:
            json.dump(out, f, indent=1, sort_keys=False)
            f.write("\n")
        print("wrote", args.out)
    else:
        json.dump(out, sys.stdout, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
