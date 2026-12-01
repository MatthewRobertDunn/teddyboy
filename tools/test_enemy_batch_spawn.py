#!/usr/bin/env python3
"""Enemy batch-spawn scheduler tests (ROM 0x071D / 0x079C / 0x07D3).

The ROM scheduler at 0x071D finds the FIRST die record with pips>0 and
spawns its whole batch on one 40-frame tick:

  * species 6/7: batch = the record's remaining pips (the etype = copies
    to hatch), so a 4-pip die creates 4 monsters on the same tick.
  * species 1-5 and 8: batch = 1 (species 8 remaps to 7 at hatch but stays
    single-spawn because the batch filter at 0x075F tests the LEVEL-DATA
    species, not the latched state).

The budget at 0xC041 must cover the whole batch before starting
(0x076C `cp (hl); jr c`), then decrements once per created monster
(0x0792).  Each copy gets:

  +0x1F = die record index
  +0x20 = per-copy ordinal (the Z80 B loop counter, batch..1)
  +0x1D = TIMER_B = (batch - ordinal)*4 + 1 -> 1/5/9/13 for a batch of 4
  +0x11 = species (8 remapped to 7)
  +0x00 = 0x11 (EMERGE)

The 3x3 block is re-stamped/erased one frame AFTER the spawn (the record
pointer parked in 0xC032 is consumed by the VBlank path 0x0142 -> 0x0D3B).

This file covers:

  1. batch selection (species 1-5/8 -> 1, species 6/7 -> remaining pips)
  2. round 2 real-scene: the first species-6 4-pip die creates a
     four-monster group on one tick, budget 8->4, per-member
     record/ordinal/TIMER_B, face still 4-pip on the spawn frame and erased
     the next frame; subsequent species-5/1 singles still work
  3. round 11 real-scene: species-7 whole-group timing + band coordination
  4. round 47 real-scene: species-8 dice stay batch=1 before dispatching as 7
  5. insufficient budget: no spawn, pips/map unchanged
  6. scheduler invariant: budget + live == 8 is conserved, the free-slot
   scan never overflows the 8 dice slots, and every tick spawns its full
   batch (no partial group, no discarded copy)
  7. multiple dice: first record exhausted before the next is touched
  8. collection re-arm: +1 budget and a 30-frame first-tick reload
  9. die completion: pips==0 -> erase + done flag on collect
 10. native ROM evidence (rounds 2/11/47): spawn frame, budget, per-copy
     fields and block bytes compared against /tmp/sp/g_rN dumps
 11. existing species-6/7 post-spawn traces still replay exactly

Usage:  SDL_VIDEODRIVER=dummy SDL_AUDIODRIVER=dummy \
    python3 tools/test_enemy_batch_spawn.py
"""
import json
import os
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
os.environ['SDL_VIDEODRIVER'] = 'dummy'
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame  # noqa: E402

import game.constants as C  # noqa: E402
from game import atlas  # noqa: E402
from game.dice import DiceManager, DiceMonster  # noqa: E402
from game.enemy import Enemy, EnemyManager  # noqa: E402
from game.level import Level  # noqa: E402

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# ---------------------------------------------------------------------------
# native ROM dump helpers
# ---------------------------------------------------------------------------
RAM_BASE = 0xC000
OBJ_TABLE = 0xC200
OBJ_STRIDE = 0x30


def load_dump(path):
    """VRAM 0x4000 | CRAM 32 | VDP regs 16 | RAM 0x2000 (0xC000-0xDFFF)."""
    raw = open(path, 'rb').read()
    return raw[:0x4000], raw[0x4000:0x4000 + 32], raw[0x4000 + 32 + 16:]


def ram8(ram, addr):
    return ram[addr - RAM_BASE]


def dump_frame(round_no, frame):
    """(vram, cram, ram) for a native dump, or None when unavailable."""
    d = '/tmp/sp/g_r%d' % round_no
    path = os.path.join(d, 'f%05d.bin' % frame)
    if not os.path.exists(path):
        return None
    return load_dump(path)


def require_dump(round_no, frame, label):
    """Load a native dump and FAIL (not skip) when it is missing."""
    got = dump_frame(round_no, frame)
    if got is None:
        fail('native dump %s missing: /tmp/sp/g_r%d/f%05d.bin'
             % (label, round_no, frame))
    return got


def obj_state(ram, slot):
    return ram8(ram, OBJ_TABLE + OBJ_STRIDE * slot + 0)


def obj_field(ram, slot, off):
    return ram8(ram, OBJ_TABLE + OBJ_STRIDE * slot + off)


def rom_block_bytes(ram, col, row):
    """The 3x3 map bytes the ROM holds at a die block (0xC800, 32-wide)."""
    off = row * 32 + col
    return [[ram8(ram, 0xC800 + off + r * 32 + c) for c in range(3)]
            for r in range(3)]


def native_spawn_events(round_no, max_frame=1300):
    """Scan the dumps for the first EMERGE (0x11) state per object slot."""
    d = '/tmp/sp/g_r%d' % round_no
    if not os.path.isdir(d):
        return None
    events = {}
    prev = {}
    for name in sorted(os.listdir(d)):
        if not name.endswith('.bin'):
            continue
        frame = int(name[1:6])
        if frame > max_frame:
            break
        _vram, _cram, ram = load_dump(os.path.join(d, name))
        for slot in range(4, 12):
            st = obj_state(ram, slot)
            if st == 0x11 and prev.get(slot) != 0x11:
                if slot not in events:
                    events[slot] = {
                        'frame': frame,
                        'slot': slot,
                        'f1f': obj_field(ram, slot, 0x1F),
                        'f20': obj_field(ram, slot, 0x20),
                        'f11': obj_field(ram, slot, 0x11),
                        'f1d': obj_field(ram, slot, 0x1D),
                        'budget': ram8(ram, 0xC041),
                    }
            prev[slot] = st
    return events


# ---------------------------------------------------------------------------
# engine helpers
# ---------------------------------------------------------------------------
def make_level(round_no):
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    return lv, surf, pal


def make_manager(round_no):
    lv, surf, pal = make_level(round_no)
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    return lv, dm, em


def make_round_level(round_no):
    """Level with its dice blocks stamped (the emulator collision map)."""
    lv, surf, pal = make_level(round_no)
    DiceManager(lv, surf, pal[0], None)
    return lv


def block_bytes_at(lv, die):
    return [[lv.block_bytes[(die.row + r) % C.MAP_ROWS]
             [(die.col + c) % C.MAP_COLS] for c in range(3)]
            for r in range(3)]


def tick_until(dm, count, max_frames=2000):
    """Advance the manager until `count` scheduler ticks have fired."""
    ticks = 0
    start = dm.frame
    events = []
    while ticks < count and dm.frame - start < max_frames:
        ev = dm.update()
        for e in ev:
            if e[1].startswith('tick '):
                ticks += 1
        events.extend(ev)
    return events


# ---------------------------------------------------------------------------
# 1. batch selection
# ---------------------------------------------------------------------------
def test_batch_selection():
    """Species 1-5/8 use batch 1; species 6/7 use the remaining pips."""
    lv, dm, em = make_manager(2)
    # round 2: [4/species6, 6/species5, 4/species6, 6/species1]
    expected = [4, 1, 4, 1]
    got = []
    for die in dm.dice:
        if die.level_species in (6, 7):
            got.append(die.pips)
        else:
            got.append(1)
    if got != expected:
        fail('round-2 batch sizes %s != %s' % (got, expected))
    else:
        ok('round-2 batch sizes %s: species 6 -> pips, species 5/1 -> 1'
           % got)

    # round 11: [4/species7, 6/species3, 4/species7, 4/species7]
    lv11, dm11, _ = make_manager(11)
    got11 = [(d.pips if d.level_species in (6, 7) else 1)
             for d in dm11.dice]
    if got11 != [4, 1, 4, 4]:
        fail('round-11 batch sizes %s != [4, 1, 4, 4]' % got11)
    else:
        ok('round-11 batch sizes [4, 1, 4, 4]: species 7 -> pips, '
           'species 3 -> 1')

    # round 47: [6/species4, 6/species8, 6/species3, 6/species8, 6/species4]
    lv47, dm47, _ = make_manager(47)
    got47 = [(d.pips if d.level_species in (6, 7) else 1)
             for d in dm47.dice]
    if got47 != [1, 1, 1, 1, 1]:
        fail('round-47 batch sizes %s != [1,1,1,1,1] (species 8 stays 1)'
             % got47)
    else:
        ok('round-47 batch sizes [1,1,1,1,1]: species 8 stays batch 1 '
           '(0x075F tests the RAW level species, not the latched 7)')
    # species-8 dice keep level_species 8 (batch filter) and species 7
    # (dispatch latch) at the same time
    sp8 = [d for d in dm47.dice if d.level_species == 8]
    if len(sp8) != 2 or any(d.species != 7 for d in sp8):
        fail('round-47 species-8 dice: %d found, latched species %s'
             % (len(sp8), [d.species for d in sp8]))
    else:
        ok('round-47 has 2 species-8 dice: level_species 8 (batch 1), '
           'latched species 7 (dispatch)')


# ---------------------------------------------------------------------------
# 2. round 2 real-scene batch spawn (MANDATORY)
# ---------------------------------------------------------------------------
def test_round2_batch_spawn():
    """First species-6 4-pip die -> four monsters on ONE tick, budget 8->4."""
    lv, dm, em = make_manager(2)
    die0 = dm.dice[0]
    if not (die0.species == 6 and die0.pips == 4):
        fail('round-2 die 0 is not the species-6 4-pip die '
             '(species=%d pips=%d)'
             % (die0.species, die0.pips))
        return
    ok('round-2 die 0: species 6, 4 pips, at col %d row %d'
       % (die0.col, die0.row))

    # run exactly one scheduler tick
    events = tick_until(dm, 1)
    spawns = [e for e in events if e[1].startswith('hatch ')]
    if len(spawns) != 4:
        fail('round-2 first tick created %d monsters, expected 4 (batch-of-1 '
             'bug)' % len(spawns))
        return
    ok('round-2 first tick created 4 monsters on ONE tick (ROM 0x078B djnz '
       'batch)')

    if dm.budget != 4:
        fail('round-2 budget after batch %d != 4 (expected 8-4)' % dm.budget)
    else:
        ok('round-2 budget 8 -> 4: whole batch charged once per copy '
           '(ROM 0x0792)')

    # per-copy fields: ordinal 4/3/2/1, TIMER_B 1/5/9/13
    monos = [e for e in em.enemies if isinstance(e, DiceMonster)]
    got = [(m._spawn_rec, m._spawn_batch, m.timer_b, m.species) for m in monos]
    want = [(0, 4, 1, 6), (0, 3, 5, 6), (0, 2, 9, 6), (0, 1, 13, 6)]
    if got != want:
        fail('round-2 per-copy fields %s != %s' % (got, want))
    else:
        ok('round-2 per-copy rec/ordinal/TIMER_B/species %s (ROM sub_079CH)'
           % got)

    # die face still 4-pip on the spawn frame (pending stamp is next frame)
    blk = block_bytes_at(lv, die0)
    if blk[1][1] != 0x90 or blk[2][2] != 0x8F:
        fail('round-2 spawn frame block already changed: %s (expected the '
             '4-pip face 0x90/0x8F)' % [[hex(v) for v in r] for r in blk])
    else:
        ok('round-2 spawn frame still shows the 4-pip face (pending stamp)')

    # next frame: erased to 0x00, bottom row decoration restored by cell_tile
    dm.update()
    blk = block_bytes_at(lv, die0)
    if any(blk[r][c] != 0 for r in range(3) for c in range(3)):
        fail('round-2 die 0 not erased on the frame after the spawn: %s'
             % [[hex(v) for v in r] for r in blk])
    else:
        ok('round-2 die 0 erased on the frame after the spawn (ROM 0x0D3B)')
    if die0.pips != 0:
        fail('round-2 die 0 pips %d != 0 after batch' % die0.pips)
    else:
        ok('round-2 die 0 pips 4 -> 0: whole batch consumed the record')

    # subsequent species-5 and species-1 singles still work
    events2 = tick_until(dm, 1)
    spawns2 = [e for e in events2 if e[1].startswith('hatch ')]
    if len(spawns2) != 1 or 'species=5' not in spawns2[0][1]:
        fail('round-2 second tick did not spawn one species-5 monster: %s'
             % spawns2)
    else:
        ok('round-2 second tick: one species-5 monster (single spawn)')
    if dm.budget != 3:
        fail('round-2 budget after species-5 single %d != 3' % dm.budget)
    else:
        ok('round-2 budget 4 -> 3 for the species-5 single')
    m5 = [m for m in em.enemies if isinstance(m, DiceMonster)
          and m.species == 5][-1]
    if (m5._spawn_rec, m5._spawn_batch, m5.timer_b) != (1, 1, 1):
        fail('round-2 species-5 fields (%d,%d,%d) != (1,1,1)'
             % (m5._spawn_rec, m5._spawn_batch, m5.timer_b))
    else:
        ok('round-2 species-5 single: rec=1, ordinal=1, TIMER_B=1')


def test_round2_native_evidence():
    """Compare the round-2 spawn against the native ROM dumps."""
    events = native_spawn_events(2)
    if events is None:
        fail('native round-2 dumps missing (/tmp/sp/g_r2)')
        return
    # the four species-6 monsters spawn together at one frame
    sp6 = [(slot, e) for slot, e in events.items() if e['f11'] == 6]
    frames = sorted({e['frame'] for _slot, e in sp6})
    if len(sp6) != 4 or len(frames) != 1:
        fail('native round-2 species-6 spawn: %d monsters over %d frames '
             '(expected 4 on one frame)' % (len(sp6), len(frames)))
        return
    frame = frames[0]
    ok('native round-2: 4 species-6 monsters spawn together at frame %d'
       % frame)
    got = sorted((e['f1f'], e['f20'], e['f1d'], e['f11'])
                 for _slot, e in sp6)
    want = [(0, 1, 13, 6), (0, 2, 9, 6), (0, 3, 5, 6), (0, 4, 1, 6)]
    if got != want:
        fail('native round-2 per-copy (f1f,f20,f1d,f11) %s != %s'
             % (got, want))
    else:
        ok('native round-2 per-copy f1f/f20/f1d/f11 = %s (record 0, '
           'ordinal 4..1, TIMER_B 1/5/9/13)' % got)
    if sp6[0][1]['budget'] != 4:
        fail('native round-2 budget after batch %d != 4'
             % sp6[0][1]['budget'])
    else:
        ok('native round-2 budget after batch = 4 (8 -> 4)')

    # block bytes: spawn frame still 4-pip, next frame erased (bottom 0x03)
    before = require_dump(2, frame, 'round-2 spawn frame')
    after = require_dump(2, frame + 1, 'round-2 erase frame')
    if before is None or after is None:
        return
    b0 = rom_block_bytes(before[2], 15, 5)
    b1 = rom_block_bytes(after[2], 15, 5)
    if b0[1][1] != 0x90 or b0[2][2] != 0x8F:
        fail('native round-2 spawn frame block %s is not the 4-pip face'
             % [[hex(v) for v in r] for r in b0])
    else:
        ok('native round-2 spawn frame block still 4-pip (0x90/0x8F)')
    if b1[0] != [0, 0, 0] or b1[1] != [0, 0, 0] or b1[2] != [0x03, 0x03, 0x03]:
        fail('native round-2 erase frame block %s != 0x00 rows + 0x03 bottom'
             % [[hex(v) for v in r] for r in b1])
    else:
        ok('native round-2 next frame block erased: 0x00 rows + 0x03 bottom '
           '(matches engine block_bytes=0 + cell_tile 0x03)')


# ---------------------------------------------------------------------------
# 3. round 11 species-7 batch (MANDATORY)
# ---------------------------------------------------------------------------
def test_round11_batch_spawn():
    """Round 11's first species-7 4-pip die creates 4 monsters on one tick."""
    lv, dm, em = make_manager(11)
    die0 = dm.dice[0]
    if not (die0.species == 7 and die0.pips == 4):
        fail('round-11 die 0 is not species-7 4-pip (species=%d pips=%d)'
             % (die0.species, die0.pips))
        return
    events = tick_until(dm, 1)
    spawns = [e for e in events if e[1].startswith('hatch ')]
    if len(spawns) != 4:
        fail('round-11 first tick created %d monsters, expected 4'
             % len(spawns))
        return
    ok('round-11 first tick created 4 species-7 monsters on ONE tick')
    if dm.budget != 4:
        fail('round-11 budget after batch %d != 4' % dm.budget)
    else:
        ok('round-11 budget 8 -> 4')
    monos = [e for e in em.enemies if isinstance(e, DiceMonster)]
    got = sorted((m._spawn_rec, m._spawn_batch, m.timer_b) for m in monos)
    want = [(0, 1, 13), (0, 2, 9), (0, 3, 5), (0, 4, 1)]
    if got != want:
        fail('round-11 per-copy (rec,ordinal,TIMER_B) %s != %s'
             % (got, want))
    else:
        ok('round-11 per-copy rec/ordinal/TIMER_B = %s' % got)

    # band coordination: the species-7 init runs on each monster's first
    # ALIVE update, after the 16-frame EMERGE state (0x11).  Only the
    # TIMER_B==1 copy (ordinal 4) sets bit4 of band[3]; the other copies
    # leave the band untouched.
    for _ in range(C.DIE_EMERGE_FRAMES + 1):
        for m in monos:
            m.update(lv)
    band = Enemy.DELAY_BAND[0:4]
    if not (band[3] & C.SPECIES7_BAND_STAGGER):
        fail('round-11 band[3] missing the stagger bit: %s'
             % [hex(v) for v in band])
    else:
        ok('round-11 band[3] has the species-7 stagger bit '
           '(ROM 0x2569-0x257C)')
    if any(band[i] & C.SPECIES7_BAND_STAGGER for i in (0, 1, 2)):
        fail('round-11 stagger bit leaked to a non-TIMER_B==1 copy: %s'
             % [hex(v) for v in band])
    else:
        ok('round-11 stagger bit only on the TIMER_B==1 copy (ordinal 4)')

    # let the group run: every member must eventually jump (band chain)
    jumps = 0
    prev = {id(m): False for m in monos}
    for _ in range(160):
        for m in monos:
            m.update(lv)
        for m in monos:
            if m.airborne and not prev[id(m)]:
                jumps += 1
            prev[id(m)] = m.airborne
    if jumps < 4:
        fail('round-11 group only %d jump(s) in 160 frames (want >= 4)'
             % jumps)
    else:
        ok('round-11 group members jump in sequence (%d jumps, band chain)'
           % jumps)


def test_round11_native_evidence():
    """Compare the round-11 species-7 spawn against the native dumps."""
    events = native_spawn_events(11)
    if events is None:
        fail('native round-11 dumps missing (/tmp/sp/g_r11)')
        return
    sp7 = [(slot, e) for slot, e in events.items() if e['f11'] == 7]
    frames = sorted({e['frame'] for _slot, e in sp7})
    if len(sp7) != 4 or len(frames) != 1:
        fail('native round-11 species-7 spawn: %d monsters over %d frames'
             % (len(sp7), len(frames)))
        return
    frame = frames[0]
    ok('native round-11: 4 species-7 monsters spawn together at frame %d'
       % frame)
    got = sorted((e['f1f'], e['f20'], e['f1d'], e['f11'])
                 for _slot, e in sp7)
    want = [(0, 1, 13, 7), (0, 2, 9, 7), (0, 3, 5, 7), (0, 4, 1, 7)]
    if got != want:
        fail('native round-11 per-copy (f1f,f20,f1d,f11) %s != %s'
             % (got, want))
    else:
        ok('native round-11 per-copy f1f/f20/f1d/f11 = %s' % got)
    if sp7[0][1]['budget'] != 4:
        fail('native round-11 budget after batch %d != 4'
             % sp7[0][1]['budget'])
    else:
        ok('native round-11 budget after batch = 4')


# ---------------------------------------------------------------------------
# 4. round 47 species-8 stays batch 1 (MANDATORY)
# ---------------------------------------------------------------------------
def test_round47_species8_batch_one():
    """Species-8 dice are batch=1 and dispatch as species 7."""
    lv, dm, em = make_manager(47)
    sp8 = [d for d in dm.dice if d.etype == 6 and d.species == 7]
    # round 47 has two species-8 6-pip dice (hi_nibble 8 remaps to 7)
    ent = lv.entities
    sp8 = [d for d in dm.dice
           if ent[d.index]['hi_nibble'] == 8]
    if len(sp8) != 2:
        fail('round-47 has %d species-8 dice, expected 2' % len(sp8))
        return
    ok('round-47 has 2 species-8 dice (hi_nibble 8, remapped to 7)')

    # every tick that touches a species-8 die must spawn exactly ONE monster
    # with ordinal 1 / TIMER_B 1.
    # run until both species-8 dice are exhausted (they are the last records)
    batch_log = []
    for _ in range(4000):
        before = [(d.index, d.pips) for d in sp8]
        dm.update()
        after = [(d.index, d.pips) for d in sp8]
        for (idx, p0), (_idx, p1) in zip(before, after):
            if p0 != p1:
                batch_log.append((idx, p0, p1))
        if all(d.pips == 0 for d in sp8):
            break
    if not batch_log:
        fail('round-47 species-8 dice never hatched')
        return
    bad = [(idx, p0, p1) for (idx, p0, p1) in batch_log if p0 - p1 != 1]
    if bad:
        fail('round-47 species-8 ticks consumed %s pips (expected 1 each)'
             % bad)
    else:
        ok('round-47 species-8: every tick consumes exactly 1 pip '
           '(%d ticks, batch=1)' % len(batch_log))
    # the spawned species-8 monsters dispatch as species 7 with ordinal 1
    m8 = [m for m in em.enemies if isinstance(m, DiceMonster)
          and m.species == 7]
    if not m8:
        fail('round-47 species-8 dice never spawned a monster')
        return
    bad = [m for m in m8 if (m._spawn_batch, m.timer_b) != (1, 1)]
    if bad:
        fail('round-47 species-8 monsters have ordinal/TIMER_B != (1,1): %s'
             % [(m._spawn_batch, m.timer_b) for m in bad[:4]])
    else:
        ok('round-47 species-8 monsters: ordinal 1, TIMER_B 1, species 7 '
           '(%d spawned)' % len(m8))


def test_round47_native_evidence():
    """Native round-47 species-8 spawns are one-per-tick with f20=f1d=1."""
    events = native_spawn_events(47)
    if events is None:
        fail('native round-47 dumps missing (/tmp/sp/g_r47)')
        return
    # species 8 is latched as 7 in +0x11; its die records are the last two
    sp7 = [(slot, e) for slot, e in events.items() if e['f11'] == 7]
    if len(sp7) < 2:
        fail('native round-47 has %d species-7-latched spawns, expected >= 2'
             % len(sp7))
        return
    frames = sorted(e['frame'] for _slot, e in sp7)
    # species-8 spawns are single (not a batch): distinct frames, f20==1
    if len(set(frames)) != len(frames):
        fail('native round-47 species-8 spawns share a frame: %s' % frames)
        return
    ok('native round-47 species-8 spawns are one-per-tick at frames %s'
       % frames)
    bad = [(e['f1f'], e['f20'], e['f1d']) for _slot, e in sp7
           if (e['f20'], e['f1d']) != (1, 1)]
    if bad:
        fail('native round-47 species-8 f20/f1d %s != (1,1)' % bad)
    else:
        ok('native round-47 species-8 f20=1, f1d=1 (batch 1 despite '
           'dispatching as 7)')


# ---------------------------------------------------------------------------
# 5. insufficient budget
# ---------------------------------------------------------------------------
def test_insufficient_budget():
    """A tick whose batch exceeds the budget spawns nothing/spends no pips.

    The budget is only ever moved together with the live count
    (budget + live == 8, see test_scheduler_invariant), so the two scenes
    below are built with dummy live monsters that keep the sum at 8 - states
    the ROM can actually reach (round 2 is at budget 3 / live 5 after its
    first two ticks, and at budget 4 / live 4 after one collect).
    """
    lv, dm, em = make_manager(2)
    die0 = dm.dice[0]                      # 4-pip species-6, batch 4

    def dummy_live(n):
        for _ in range(n):
            m = DiceMonster(die0, dm, variant=0, spawn_batch=1, timer_b=1)
            m.active = True
            m.state = Enemy.ALIVE
            em.enemies.append(m)

    # ---- budget 3 < batch 4: nothing happens ---------------------------
    dummy_live(5)                          # budget 3 + live 5 == 8
    dm.budget = 3
    pips0 = die0.pips
    blk0 = block_bytes_at(lv, die0)
    events = tick_until(dm, 1)
    spawns = [e for e in events if e[1].startswith('hatch ')]
    if spawns:
        fail('insufficient budget (3 < batch 4) still spawned %d monsters'
             % len(spawns))
    else:
        ok('insufficient budget (3 < batch 4): no spawn (ROM 0x076C)')
    if die0.pips != pips0:
        fail('insufficient budget consumed pips %d -> %d'
             % (pips0, die0.pips))
    else:
        ok('insufficient budget leaves pips at %d' % die0.pips)
    if block_bytes_at(lv, die0) != blk0:
        fail('insufficient budget changed the die block')
    else:
        ok('insufficient budget leaves the die block unchanged')
    if dm.budget != 3:
        fail('insufficient budget changed the budget to %d' % dm.budget)
    else:
        ok('insufficient budget leaves the budget at 3')

    # ---- exactly enough budget (4 == batch 4) spawns the whole group ----
    # collect one dummy: budget 3->4, live 5->4 (still budget+live == 8)
    victim = next(m for m in em.enemies
                  if isinstance(m, DiceMonster) and m.state == Enemy.ALIVE)
    victim.state = Enemy.SHRUNK
    dm.collect(victim)
    dm.budget = 4                          # budget 4 + live 4 == 8
    events = tick_until(dm, 1)
    spawns = [e for e in events if e[1].startswith('hatch ')]
    if len(spawns) != 4:
        fail('budget == batch (4) spawned %d monsters, expected 4'
             % len(spawns))
    else:
        ok('budget == batch (4) spawns the whole group')
    if dm.budget != 0:
        fail('budget == batch left %d, expected 0' % dm.budget)
    else:
        ok('budget == batch charges the whole group (4 -> 0)')


# ---------------------------------------------------------------------------
# 6. scheduler invariant
# ---------------------------------------------------------------------------
def _live_slots(ram):
    """Dice monsters alive = object records 4-11 with a non-zero type byte."""
    return sum(1 for s in range(4, 12)
               if ram8(ram, OBJ_TABLE + OBJ_STRIDE * s) != 0)


def _scan_native_invariant(round_no, max_frame=1300):
    """Walk a native /tmp/sp/g_rN dump and return (frames, violations,
    overflow_events, bad_clear_events).

    ``frames`` counts the ACTIVE play frames (state 0x82 or 0x85, i.e. the
    states the scheduler runs in); ``violations`` is how many of those have
    budget + live != 8; ``overflow_events`` is how many frames wrote an
    object into a record past the 12-record table (slot >= 12);
    ``bad_clear_events`` is how many state-0x83 frames (the round-cleared /
    bonus state) have budget + live != 8 AND are NOT the cleared pair
    (budget == 0, live == 0).
    """
    d = os.path.join('/tmp/sp', 'g_r%d' % round_no)
    if not os.path.isdir(d):
        return None
    frames = violations = overflow = bad_clear = 0
    started = False
    for name in sorted(os.listdir(d)):
        if not name.endswith('.bin'):
            continue
        frame = int(name[1:6])
        if frame > max_frame:
            break
        _vram, _cram, ram = load_dump(os.path.join(d, name))
        budget = ram8(ram, 0xC041)
        if not started and budget == 8:
            started = True          # round began
        if not started:
            continue
        state = ram8(ram, 0xC016)
        live = _live_slots(ram)
        if state in (0x82, 0x85):        # scheduler is running
            frames += 1
            if budget + live != 8:
                violations += 1
        elif state == 0x83 and budget + live != 8 \
                and not (budget == 0 and live == 0):
            bad_clear += 1
        for s in range(12, 16):
            if ram8(ram, OBJ_TABLE + OBJ_STRIDE * s) != 0:
                overflow += 1
    return frames, violations, overflow, bad_clear


def test_scheduler_invariant():
    """The ROM scheduler invariant budget + live == 8 is conserved by every
    operation, so the free-slot scan (sub_07D3H) never runs past the 8 dice
    slots and every tick spawns its FULL batch.

    Static proof (teddyboy.asm sub_071DH / sub_079CH / sub_07D3H):

      * 0xC041 budget starts at 8 (round init) and is decremented once per
        created copy (0x0792 `dec (hl)` inside the DJNZ batch loop).
      * it is incremented once per collect (0x1E84 `inc (hl)`) and once per
        eyeball despawn (0x2EBF `inc (hl)`).
      * each of those three operations moves the live dice-monster count the
        same distance in the opposite direction (a copy is added; a copy is
        removed), so budget + live is conserved at 8.
      * a tick only spawns when budget >= batch >= 1 (0x076C `cp (hl); jr c`),
        so live <= 7 whenever a copy is placed and the scan (which starts at
        record 4, 0xC2C0, and walks forward to the first type-0 record) always
        lands on a free slot among records 4-11.

    Evidence: the native /tmp/sp dumps for rounds 2/11/47 (and all 50
    scanned rounds) show budget + live == 8 on every active play frame and
    never a non-zero byte in records 12-15.
    """
    # ---- 1. invariant in the Python model, driven by the real round-2
    #         scene plus synthetic collect/despawn cycles -----------------
    lv, dm, em = make_manager(2)
    if dm.budget + dm._live_monsters() != C.DIE_TICK_BUDGET_INIT:
        fail('invariant: round-2 start budget %d + live %d != %d'
             % (dm.budget, dm._live_monsters(), C.DIE_TICK_BUDGET_INIT))
        return
    ok('invariant: budget + live == %d at round start'
       % C.DIE_TICK_BUDGET_INIT)

    def check(tag):
        if dm.budget + dm._live_monsters() != C.DIE_TICK_BUDGET_INIT:
            fail('invariant: %s budget %d + live %d != %d'
                 % (tag, dm.budget, dm._live_monsters(),
                    C.DIE_TICK_BUDGET_INIT))

    # drive the real round-2 scheduler: every tick must spawn its FULL batch
    # (no partial group, no discarded copy) and keep the invariant.
    total_hatch = 0
    for _ in range(4):
        before_live = dm._live_monsters()
        events = tick_until(dm, 1)
        ticks = [e for e in events if e[1].startswith('tick ')]
        if not ticks:
            break
        batch = ticks[0][1].split('batch=')[1]
        batch = int(batch) if batch.isdigit() else None
        spawns = [e for e in events if e[1].startswith('hatch ')]
        skipped = [e for e in events if 'skipped' in e[1]]
        if skipped:
            fail('invariant: tick emitted a "skipped" copy (%d); the ROM '
                 'free-slot scan has no skip path' % len(skipped))
        if batch is not None and len(spawns) != batch:
            fail('invariant: tick spawned %d of %d batch copies (partial '
                 'group)' % (len(spawns), batch))
        total_hatch += len(spawns)
        if dm._live_monsters() > C.DIE_MONSTER_SLOTS:
            fail('invariant: %d live dice monsters exceed the %d slots'
                 % (dm._live_monsters(), C.DIE_MONSTER_SLOTS))
        check('after tick')

    # collect cycles: each collect removes a monster and grants +1 budget,
    # so the invariant must survive a full collect/spawn saw-tooth.
    spawned = [m for m in em.enemies
               if isinstance(m, DiceMonster) and m.state != Enemy.COLLECTED]
    for m in spawned[:4]:
        m.state = Enemy.SHRUNK
        dm.collect(m)
        check('after collect')
    # eyeball-despawn cycle: to_eyeball keeps the monster live (it still
    # occupies a slot, state EYEBALL != COLLECTED) and leaves the budget
    # alone; despawn_eyeball frees the slot and grants +1 budget.
    if len(spawned) >= 5:
        m = spawned[4]                    # still ALIVE (not collected above)
        dm.to_eyeball(m)
        check('after eyeball (live unchanged, budget unchanged)')
        dm.despawn_eyeball(m)
        check('after eyeball despawn (budget+1, live-1)')
    ok('invariant: survives collect and eyeball-despawn cycles')

    # ---- 2. native ROM evidence: the scan never overflows the table ----
    for round_no in (2, 11, 47):
        got = _scan_native_invariant(round_no)
        if got is None:
            fail('invariant: native dump /tmp/sp/g_r%d missing' % round_no)
            continue
        frames, violations, overflow, bad_clear = got
        if violations:
            fail('invariant: round %d violated budget+live==8 on %d of %d '
                 'active frames' % (round_no, violations, frames))
        else:
            ok('invariant: round %d budget+live==8 on all %d active frames'
               % (round_no, frames))
        if bad_clear:
            fail('invariant: round %d left the cleared state with a non-zero '
                 'monster count %d times' % (round_no, bad_clear))
        else:
            ok('invariant: round %d cleared state is always budget 0 / live 0'
               % round_no)
        if overflow:
            fail('invariant: round %d wrote %d objects past the 12-record '
                 'table (slot >= 12)' % (round_no, overflow))
        else:
            ok('invariant: round %d free-slot scan never used a record past '
               'slot 11' % round_no)

    # ---- 3. every scanned round, not just the three traced ones ---------
    rounds_checked = 0
    frames_total = 0
    viol_total = 0
    over_total = 0
    clear_total = 0
    for round_no in range(1, 51):
        got = _scan_native_invariant(round_no)
        if got is None:
            continue
        rounds_checked += 1
        frames, violations, overflow, bad_clear = got
        frames_total += frames
        viol_total += violations
        over_total += overflow
        clear_total += bad_clear
    if rounds_checked:
        if viol_total:
            fail('invariant: %d of %d active frames across %d rounds had '
                 'budget+live != 8' % (viol_total, frames_total, rounds_checked))
        else:
            ok('invariant: budget+live==8 on all %d active frames across %d '
               'scanned rounds' % (frames_total, rounds_checked))
        if clear_total:
            fail('invariant: %d cleared-state frames across %d rounds left a '
                 'non-zero monster count' % (clear_total, rounds_checked))
        else:
            ok('invariant: every cleared-state frame is budget 0 / live 0 '
               'across %d scanned rounds' % rounds_checked)
        if over_total:
            fail('invariant: %d object writes past slot 11 across %d rounds'
                 % (over_total, rounds_checked))
        else:
            ok('invariant: no object record past slot 11 used across %d '
               'scanned rounds' % rounds_checked)


# ---------------------------------------------------------------------------
# 7. multiple dice
# ---------------------------------------------------------------------------
def test_multiple_dice():
    """The first die is exhausted before the next die is touched."""
    lv, dm, em = make_manager(2)
    # round 2: die 0 (species-6 4-pip), die 1 (species-5 6-pip),
    # die 2 (species-6 4-pip), die 3 (species-1 6-pip)
    # tick 1 -> die 0 batch of 4 (budget 8->4)
    # tick 2 -> die 1 single (budget 4->3)
    # tick 3 -> die 1 single ...
    events = []
    for _ in range(3):
        events.extend(tick_until(dm, 1))
    spawns = [e[1] for e in events if e[1].startswith('hatch ')]
    # 4 from die 0, then 1+1 from die 1
    if len(spawns) != 6:
        fail('multiple dice: %d spawns in 3 ticks, expected 6' % len(spawns))
        return
    ok('multiple dice: 3 ticks -> 6 spawns (die 0 batch of 4, die 1 singles)')
    if dm.dice[0].pips != 0:
        fail('multiple dice: die 0 still has %d pips' % dm.dice[0].pips)
        return
    if dm.dice[1].pips != 4:
        fail('multiple dice: die 1 pips %d != 4 (expected 6-2)'
             % dm.dice[1].pips)
    else:
        ok('multiple dice: die 0 exhausted first, die 1 at 4 pips')
    if dm.dice[2].pips != 4 or dm.dice[3].pips != 6:
        fail('multiple dice: later dice touched early (pips %d/%d)'
             % (dm.dice[2].pips, dm.dice[3].pips))
    else:
        ok('multiple dice: die 2/3 untouched (still 4/6 pips)')


# ---------------------------------------------------------------------------
# 8. collection re-arm
# ---------------------------------------------------------------------------
def test_collect_rearm():
    """Collecting a monster grants +1 budget and a 30-frame first tick."""
    lv, dm, em = make_manager(2)
    die0 = dm.dice[0]
    tick_until(dm, 1)                 # die 0 batch of 4, budget 8->4
    m = [e for e in em.enemies if isinstance(e, DiceMonster)][0]
    # make it collectible (SHRUNK) without running the full lifecycle
    m.active = True
    m.state = Enemy.SHRUNK
    b0 = dm.budget
    if not dm.collect(m):
        fail('collect() refused a SHRUNK dice monster')
        return
    if dm.budget != b0 + 1:
        fail('collect: budget %d -> %d (expected +1)' % (b0, dm.budget))
    else:
        ok('collect re-arm: budget %d -> %d (+1, ROM 0x1E87)'
           % (b0, dm.budget))
    if dm.frames_to_tick != C.DIE_TICK_FIRST_FRAMES:
        fail('collect: frames_to_tick %d != %d (ROM 0x1E8B)'
             % (dm.frames_to_tick, C.DIE_TICK_FIRST_FRAMES))
    else:
        ok('collect re-arm: next tick in %d frames (ROM 0x1E8B)'
           % dm.frames_to_tick)
    if die0.done:
        fail('collect: die 0 done flag set after only 1/%d collected'
             % die0.required)
    else:
        ok('collect: die 0 not done at %d/%d (flag waits for the full '
           'record)' % (die0.collected, die0.required))


# ---------------------------------------------------------------------------
# 9. die completion
# ---------------------------------------------------------------------------
def test_die_completion():
    """A die is erased and done once every pip is hatched and collected."""
    lv, dm, em = make_manager(2)
    die0 = dm.dice[0]
    tick_until(dm, 1)
    if die0.pips != 0:
        fail('die completion: pips %d != 0 after the batch' % die0.pips)
        return
    ok('die completion: pips 4 -> 0 after the batch')
    # collect every spawned monster -> done flag
    monos = [e for e in em.enemies if isinstance(e, DiceMonster)
             and e.die is die0]
    for m in monos:
        m.active = True
        m.state = Enemy.SHRUNK
        dm.collect(m)
    if die0.collected != die0.required:
        fail('die completion: collected %d != required %d'
             % (die0.collected, die0.required))
    elif not die0.done:
        fail('die completion: done flag not set after all collected')
    else:
        ok('die completion: collected %d/%d, done flag set'
           % (die0.collected, die0.required))


# ---------------------------------------------------------------------------
# 10. post-spawn trace replay (species 6/7 must still be exact)
# ---------------------------------------------------------------------------
def test_species6_trace_still_exact():
    """The round-2 species-6 post-spawn trace still replays exactly."""
    ev = json.load(open(os.path.join(BASE, 'evidence', 'species6_trace.json')))
    trace = ev['frames']
    lv = make_round_level(2)
    e = Enemy(4, 4, 5, variant=0, species=6)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx = float(trace[0]['x'])
    e.wy = float(trace[0]['y'])
    e.round = 2
    e._vy_acc = trace[0]['vy']
    bad = checked = 0
    for i in range(1, len(trace)):
        e.update(lv)
        t = trace[i]
        got = (int(e.wx), int(e.wy), (e._vx_8_8 * e.dir) & 0xFFFF,
               e._vy_acc & 0xFFFF)
        exp = (t['x'], t['y'], t['vx'], t['vy'])
        checked += 1
        if got != exp:
            bad += 1
    if bad:
        fail('species-6 post-spawn trace: %d/%d frames differ after the '
             'batch-spawn fix' % (bad, checked))
    else:
        ok('species-6 post-spawn trace still exact: %d frames (f487..f720)'
           % checked)


def test_species7_group_trace_still_exact():
    """The round-11 species-7 group trace still replays with the new fields."""
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'species7_group_trace.json')))
    traces = ev['traces']
    lv = make_round_level(11)
    # clear the three hatched species-7 blocks (the species-3 die stays)
    for (c0, r0) in ((23, 7), (12, 16), (7, 16)):
        for r in range(r0, r0 + 3):
            for c in range(c0, c0 + 3):
                lv.block_bytes[r % C.MAP_ROWS][c % C.MAP_COLS] = 0
    Enemy.reset_delay_band()
    slots = [4, 5, 6, 7]
    for i, v in enumerate(traces['4'][0]['band']):
        Enemy.DELAY_BAND[i] = v

    def enemy_from(t):
        e = Enemy(4, 4, 12, variant=0, species=7)
        e.active = True
        e.state = Enemy.ALIVE
        e.wx = t['x'] / 256.0
        e.wy = t['y'] / 256.0
        e.dir = 1 if (t['f17'] & 0x01) else -1
        e._vx_8_8 = t['vx']
        e._vy_acc = t['vy'] - 0x10000 if t['vy'] & 0x8000 else t['vy']
        e.timer_b = t['f1d']
        e.flags1 = t['f01']
        e.pose = t['f07']
        e.airborne = bool(t['f17'] & 0x80)
        e._sp7_rejump_latch = bool(t['f17'] & 0x10)
        e._f17_bit2 = bool(t['f17'] & 0x04)
        e._wall_hit = bool(t['f17'] & 0x40)
        e._spawn_rec = t['f1f']
        e._spawn_batch = t['f20']
        e.round = 11
        return e

    enemies = {s: enemy_from(traces[str(s)][0]) for s in slots}
    bad = checked = 0
    for fi in range(1, len(traces['4'])):
        for s in slots:
            enemies[s].update(lv)
        for s in slots:
            t = traces[str(s)][fi]
            if t['state'] != 7:
                continue
            e = enemies[s]
            vx = (e._vx_8_8 if e.dir > 0 else -e._vx_8_8) & 0xFFFF
            got = (int(e.wx), int(e.wy), vx, e._vy_acc & 0xFFFF)
            exp = (t['x'] >> 8, t['y'] >> 8, t['vx'], t['vy'])
            checked += 1
            if got != exp:
                bad += 1
    if bad:
        fail('species-7 group trace: %d/%d slot-frames differ after the '
             'batch-spawn fix' % (bad, checked))
    else:
        ok('species-7 group trace still exact: %d slot-frames (f485..f1299)'
           % checked)


def test_species7_round47_trace_still_exact():
    """The round-47 species-8 remap trace still replays with the new fields."""
    ev = json.load(open(os.path.join(BASE, 'evidence',
                                     'species7_round47_remap_trace.json')))
    traces = ev['traces']
    lv = make_round_level(47)
    Enemy.reset_delay_band()
    start = 1
    t0 = traces['10'][start]
    base = t0['f1f'] * 4
    for i, v in enumerate(t0['band']):
        Enemy.DELAY_BAND[base + i] = v
    e = Enemy(4, 4, 12, variant=0, species=8)
    e.active = True
    e.state = Enemy.ALIVE
    e.wx = t0['x'] / 256.0
    e.wy = t0['y'] / 256.0
    e.dir = 1 if (t0['f17'] & 0x01) else -1
    e._vx_8_8 = t0['vx']
    e._vy_acc = t0['vy'] - 0x10000 if t0['vy'] & 0x8000 else t0['vy']
    e.timer_b = t0['f1d']
    e.flags1 = t0['f01']
    e.pose = t0['f07']
    e.airborne = bool(t0['f17'] & 0x80)
    e._sp7_rejump_latch = bool(t0['f17'] & 0x10)
    e._f17_bit2 = bool(t0['f17'] & 0x04)
    e._wall_hit = bool(t0['f17'] & 0x40)
    e._spawn_rec = t0['f1f']
    e._spawn_batch = t0['f20']
    e.round = 47
    if e.species != 7:
        fail('round-47 species-8 did not remap to 7')
        return
    bad = checked = 0
    for fi in range(start + 1, len(traces['10'])):
        e.update(lv)
        t = traces['10'][fi]
        if t['state'] != 7:
            continue
        vx = (e._vx_8_8 if e.dir > 0 else -e._vx_8_8) & 0xFFFF
        got = (int(e.wx), int(e.wy), vx, e._vy_acc & 0xFFFF)
        exp = (t['x'] >> 8, t['y'] >> 8, t['vx'], t['vy'])
        checked += 1
        if got != exp:
            bad += 1
    if bad:
        fail('round-47 remap trace: %d/%d frames differ after the fix'
             % (bad, checked))
    else:
        ok('round-47 species-8 remap trace still exact: %d frames'
           % checked)


# ---------------------------------------------------------------------------
# 10b. real PlayScene runs (actual level data + the scene update path)
# ---------------------------------------------------------------------------
class _StubAudio:
    def play_song(self, *a):
        pass

    def play_sfx(self, *a):
        pass


class _StubApp:
    def __init__(self):
        from scenes import GameState
        self.state = GameState({'mute': True, 'infinite_lives': False})
        self.audio = _StubAudio()


def real_play_scene(round_no):
    """A real PlayScene loaded at ``round_no`` with an invulnerable player."""
    from scenes.play import PlayScene
    from input import Input
    pygame.init()
    ps = PlayScene(_StubApp())
    ps.enter(round_no)
    ps.player.invuln = 10 ** 6          # keep the round alive for the run
    inp = Input(scripted=[])
    inp.update()
    return ps, inp


def test_real_scene_round2():
    """Real PlayScene round 2: the first tick spawns the species-6 group."""
    ps, inp = real_play_scene(2)
    first = None
    for i in range(80):
        ps.update(inp)
        if ps.enemies.enemies:
            first = i + 1
            break
    if first is None:
        fail('real PlayScene round 2: no monster spawned in 80 frames')
        return
    monos = list(ps.enemies.enemies)
    if len(monos) != 4:
        fail('real PlayScene round 2: %d monsters on the first tick '
             '(expected 4)' % len(monos))
        return
    ok('real PlayScene round 2: 4 monsters on the first tick (frame %d)'
       % first)
    if ps.dice.budget != 4:
        fail('real PlayScene round 2: budget %d != 4' % ps.dice.budget)
    else:
        ok('real PlayScene round 2: budget 8 -> 4')
    got = sorted((m._spawn_rec, m._spawn_batch, m.timer_b, m.species)
                 for m in monos)
    want = [(0, 1, 13, 6), (0, 2, 9, 6), (0, 3, 5, 6), (0, 4, 1, 6)]
    if got != want:
        fail('real PlayScene round 2 per-copy %s != %s' % (got, want))
    else:
        ok('real PlayScene round 2 per-copy rec/ordinal/TIMER_B/species %s'
           % got)


def test_real_scene_round11():
    """Real PlayScene round 11: the species-7 group spawns on one tick."""
    ps, inp = real_play_scene(11)
    first = None
    for i in range(80):
        ps.update(inp)
        if ps.enemies.enemies:
            first = i + 1
            break
    if first is None:
        fail('real PlayScene round 11: no monster spawned in 80 frames')
        return
    monos = list(ps.enemies.enemies)
    if len(monos) != 4:
        fail('real PlayScene round 11: %d monsters on the first tick '
             '(expected 4)' % len(monos))
        return
    ok('real PlayScene round 11: 4 species-7 monsters on the first tick '
       '(frame %d)' % first)
    got = sorted((m._spawn_rec, m._spawn_batch, m.timer_b) for m in monos)
    want = [(0, 1, 13), (0, 2, 9), (0, 3, 5), (0, 4, 1)]
    if got != want:
        fail('real PlayScene round 11 per-copy %s != %s' % (got, want))
    else:
        ok('real PlayScene round 11 per-copy rec/ordinal/TIMER_B %s' % got)


def test_real_scene_round47():
    """Real PlayScene round 47: species-8 dice spawn one at a time."""
    ps, inp = real_play_scene(47)
    # run until a species-8 die (level_species 8) is exhausted; every tick
    # that touches it must consume exactly one pip.
    die8 = [d for d in ps.dice.dice if d.level_species == 8]
    if len(die8) != 2:
        fail('real PlayScene round 47: %d species-8 dice (expected 2)'
             % len(die8))
        return
    consumed = []
    prev = {d.index: d.pips for d in die8}
    for _ in range(900):
        ps.update(inp)
        for d in die8:
            if d.pips != prev[d.index]:
                consumed.append((d.index, prev[d.index], d.pips))
                prev[d.index] = d.pips
        if all(d.pips == 0 for d in die8):
            break
    if not consumed:
        fail('real PlayScene round 47: species-8 dice never hatched')
        return
    bad = [(i, p0, p1) for (i, p0, p1) in consumed if p0 - p1 != 1]
    if bad:
        fail('real PlayScene round 47: species-8 consumed %s pips (expected '
             '1 per tick)' % bad)
    else:
        ok('real PlayScene round 47: every species-8 tick consumed 1 pip '
           '(%d ticks)' % len(consumed))
    # the species-8 monsters are latched as 7 and spawned with ordinal 1.
    # (TIMER_B is consumed by the handler on its first ALIVE frame, so it is
    # checked at spawn time in test_round47_species8_batch_one / the native
    # evidence test instead of after the run.)
    m8 = [m for m in ps.enemies.enemies if isinstance(m, DiceMonster)
          and m.die.level_species == 8]
    bad = [m for m in m8 if m._spawn_batch != 1]
    if bad:
        fail('real PlayScene round 47: species-8 monsters have ordinal != 1: '
             '%s' % [m._spawn_batch for m in bad[:4]])
    else:
        ok('real PlayScene round 47: %d species-8 monsters, ordinal 1, '
           'dispatch species 7' % len(m8))


# ---------------------------------------------------------------------------
# 11. full cadence preservation
# ---------------------------------------------------------------------------
def test_cadence_preserved():
    """The 30/40-frame cadence and single-spawn species 1-5 are unchanged."""
    lv, dm, em = make_manager(2)
    if dm.frames_to_tick != C.DIE_TICK_FIRST_FRAMES:
        fail('initial frames_to_tick %d != %d'
             % (dm.frames_to_tick, C.DIE_TICK_FIRST_FRAMES))
        return
    ok('initial frames_to_tick = %d (ROM 0xC042 init 0x1E)'
       % dm.frames_to_tick)
    tick_frames = []
    while len(tick_frames) < 3:
        before = dm.frame
        dm.update()
        if dm.frame - before and any(e[1].startswith('tick ')
                                     for e in dm.events[-8:]):
            pass
        for e in dm.events:
            if e[0] == dm.frame and e[1].startswith('tick '):
                tick_frames.append(dm.frame)
    # first tick at 30, then every 40 frames (budget runs out after tick 5,
    # but ticks 1-3 are at 30/70/110)
    if tick_frames[:3] != [30, 70, 110]:
        fail('tick cadence %s != [30, 70, 110]' % tick_frames[:3])
    else:
        ok('tick cadence 30/40 frames preserved (%s)' % tick_frames[:3])


# ---------------------------------------------------------------------------
def main():
    print('--- enemy batch-spawn scheduler (ROM 0x071D/0x079C/0x07D3) ---')
    test_batch_selection()
    test_round2_batch_spawn()
    test_round2_native_evidence()
    test_round11_batch_spawn()
    test_round11_native_evidence()
    test_round47_species8_batch_one()
    test_round47_native_evidence()
    test_insufficient_budget()
    test_scheduler_invariant()
    test_multiple_dice()
    test_collect_rearm()
    test_die_completion()
    test_species6_trace_still_exact()
    test_species7_group_trace_still_exact()
    test_species7_round47_trace_still_exact()
    test_real_scene_round2()
    test_real_scene_round11()
    test_real_scene_round47()
    test_cadence_preserved()
    print('')
    if fails:
        print('%d FAILURE(S):' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL ENEMY BATCH-SPAWN CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
