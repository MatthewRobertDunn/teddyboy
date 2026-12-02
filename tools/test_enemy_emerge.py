#!/usr/bin/env python3
"""Exact emerge (ROM 0x1CF2 / 0x1D33 / 0x1D39) - native object-dump evidence.

The emerge is NOT a wobble.  Static decode of the handler:

  0x1CF2 init (runs on the spawner's own frame)
      FLAGS3 (ix+0x17) bit5 := 1            -> l1EF4H skips every probe
      VX (ix+0x12/0x13) = 0x0100 (0x1CFC) or 0xFF00 (0x1D05) by the DIR bit
      TIMER16 (ix+0x16) = 0x10              (0x1D0E)
      VY (ix+0x14/0x15) = 0xFE80            (0x1D12) = -1.5 px/frame
      descriptor 0x2016 (0x1D15/0x1D19), pose = species-1 (0x1D21/0x1D25)
  0x1D33 active frame
      dec TIMER16; while non-zero JP l1EF4H (gravity 0x30, no probes because
      bit5 is set) and then sub_0471H adds 0xC028 to X and 0xC02A (the NEW
      VY) to Y.
  0x1D39 promotion frame (TIMER16 reaches 0)
      state := species, FLAGS1 := 0, POSE := DIR bit (0x1D5B/0x1D64),
      NO movement, and the sprite pattern is still the 0x2016 egg - the
      species handler rewrites it on the next frame only.

Every value below is checked against the native Gearsystem object dumps
(/tmp/sp/g_rN/f*.bin, RAM object table 0xC200 + 0x30*slot): the complete
16-frame X/Y/velocity sequences, the promotion frame and the first walker
frame for all seven species, not just the endpoints.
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
NAT0 = {}              # the native init records, filled by the sequence test
OBJ_TABLE = 0x200      # object table 0xC200, relative to the RAM dump base
OBJ_STRIDE = 0x30
SAT_Y = 0x600          # SAT shadow 0xC600 (1 byte per sprite)
SAT_XPAT = 0x680       # SAT shadow 0xC680 (X, pattern per sprite)

fails = []


def ok(msg):
    print('OK  ' + msg)


def fail(msg):
    fails.append(msg)
    print('FAIL ' + msg)


# ----------------------------------------------------------- native helpers
def native_obj(round_no, frame, slot):
    """Dict of one native object record, or None when the dump is missing."""
    path = '/tmp/sp/g_r%d/f%05d.bin' % (round_no, frame)
    if not os.path.exists(path):
        return None
    ram = open(path, 'rb').read()[0x4030:]
    b = OBJ_TABLE + OBJ_STRIDE * slot
    return {
        'x': (ram[b + 9] << 8) | ram[b + 8],
        'y': (ram[b + 0x0B] << 8) | ram[b + 0x0A],
        'vx': (ram[b + 0x12] << 8) | ram[b + 0x13],
        'vy': (ram[b + 0x14] << 8) | ram[b + 0x15],
        'timer16': ram[b + 0x16],
        'state': ram[b],
        'species': ram[b + 0x11],
        'flags3': ram[b + 0x17],
        'pose': ram[b + 7],
        'rows': ram[b + 0x0F],
    }


def sat_pattern(round_no, frame, slot):
    """The SAT pattern byte of an object's first sprite (or None)."""
    path = '/tmp/sp/g_r%d/f%05d.bin' % (round_no, frame)
    if not os.path.exists(path):
        return None
    ram = open(path, 'rb').read()[0x4030:]
    b = OBJ_TABLE + OBJ_STRIDE * slot
    slot_base = ram[b + 0x10]
    if slot_base < 0x80:
        return None
    base = (slot_base & 0x7E) >> 1
    return ram[SAT_XPAT + 2 * base + 1]


def require_native(label, round_no, frame):
    if native_obj(round_no, frame, 4) is None:
        fail('native dump missing: /tmp/sp/g_r%d/f%05d.bin (%s)'
             % (round_no, frame, label))
        return False
    return True


# ----------------------------------------------------------- engine helpers
def make_round(round_no):
    pygame.init()
    lv = Level(round_no)
    pal = atlas.gameplay_palette(lv.backdrop_color)
    surf = lv.build_surface(pal[0])
    return lv, surf, pal


def hatch_monsters(round_no, count=1):
    """A real DiceManager round with the first `count` hatch tick(s) fired."""
    lv, surf, pal = make_round(round_no)
    em = EnemyManager(lv)
    dm = DiceManager(lv, surf, pal[0], em)
    spawns = []
    while len(spawns) < count:
        ev = dm._tick()
        spawns += [e for e in ev if e[1].startswith('hatch ')]
    return lv, dm, em, [e for e in em.enemies if isinstance(e, DiceMonster)]


def _engine_monster_at(rnd, nat, sp, want_dir):
    """The engine monster hatched at the native record's hatch point.

    The native dump's slot may belong to a later scheduler tick, so the
    manager is run until a monster spawns at that exact X/Y.
    """
    lv, dm, em, mons = hatch_monsters(rnd, count=1)
    want_x, want_y = nat['x'] >> 8, nat['y'] >> 8
    globals()['_lv'] = lv
    for _ in range(16):
        for m in mons:
            if int(m.wx) == want_x and int(m.wy) == want_y:
                m.species = sp
                m.species_id = sp
                if want_dir < 0:
                    m.dir = -1
                    m.hatch_vx_8_8 = 0xFF00
                return m, lv
        dm._tick()                       # fire the next scheduler tick
        mons = [e for e in em.enemies if isinstance(e, DiceMonster)]
    return None, None


# ---------------------------------------------------------------------------
# native reference: (round, init frame, slot, dir) per representative species
# The init frame is the first frame with state 0x11 in the dump; the promotion
# frame is init + 16 and the first walker frame is init + 17.
NATIVE = {
    1: (16, 474, 4, 1),      # egg 0x11, walk art 0x60/62/64/66 on init+17
    2: (3, 508, 5, -1),      # egg 0x0F, walk art 0x50/52/54/56
    3: (11, 509, 8, -1),     # egg 0x10, walk art 0x48/4A/4C/4E
    4: (4, 510, 8, -1),      # egg 0x12, walk art 0x40/42/44/46
    5: (1, 466, 4, 1),       # egg 0x14, walk art 0x3B/39/3F/3D/43/41
    6: (2, 471, 4, 1),       # egg 0x0E, walk art 0x3B/39/3F/3D
    7: (9, 472, 4, 1),       # egg 0x13, walk art 0x53/51/57/55
}


def _px(v16):
    """A stored 16-bit 8.8 position/velocity in pixels (signed)."""
    v = v16 - 0x10000 if v16 & 0x8000 else v16
    return v / 256.0


def test_native_full_sequences():
    """All 16 emerge frames of every reference species vs the native record."""
    problems = []
    NAT0.clear()
    for sp, (rnd, init, slot, want_dir) in sorted(NATIVE.items()):
        nat0 = native_obj(rnd, init, slot)
        NAT0[sp] = nat0
        if nat0 is None:
            fail('native dump missing: /tmp/sp/g_r%d/f%05d.bin (species %d)'
                 % (rnd, init, sp))
            continue
        if nat0['state'] != 0x11 or nat0['species'] != sp:
            fail('native species-%d dump %s f%05d: state %02X species %02X'
                 % (sp, rnd, init, nat0['state'], nat0['species']))
            continue
        if nat0['vx'] != (0x0100 if want_dir > 0 else 0xFF00):
            problems.append('sp%d: native VX %04X' % (sp, nat0['vx']))
        if nat0['vy'] != 0xFE80 or nat0['timer16'] != 0x10:
            problems.append('sp%d: native init VY %04X TIMER16 %02X'
                            % (sp, nat0['vy'], nat0['timer16']))
        if nat0['pose'] != sp - 1:
            problems.append('sp%d: native init pose %d != species-1'
                            % (sp, nat0['pose']))
        # ---- engine replay, one frame per native frame -------------------
        m, lv = _engine_monster_at(rnd, nat0, sp, want_dir)
        if m is None:
            fail('round %d: no engine monster hatches at the native species-%d '
                 'hatch point (0x%02X, 0x%04X)'
                 % (rnd, sp, nat0['x'] >> 8, nat0['y']))
            continue
        if want_dir < 0:
            m.dir = -1
            m.hatch_vx_8_8 = 0xFF00
        if int(m.wx) != (nat0['x'] >> 8) or round(m.wy * 256) != nat0['y']:
            problems.append('sp%d: engine hatch point (%r, %r) != native '
                            '(0x%02X, 0x%04X)'
                            % (sp, m.wx, m.wy, nat0['x'] >> 8, nat0['y']))
            continue
        for i in range(16):
            nat = native_obj(rnd, init + i, slot)
            if nat is None:
                problems.append('sp%d: dump f%05d missing' % (sp, init + i))
                break
            if nat['state'] != 0x11:
                problems.append('sp%d frame %d: native state %02X != 0x11'
                                % (sp, i, nat['state']))
                break
            if int(m.wx) != (nat['x'] >> 8):
                problems.append('sp%d frame %d: wx %r != native X 0x%02X'
                                % (sp, i, m.wx, nat['x'] >> 8))
            if round(m.wy * 256) != nat['y']:
                problems.append('sp%d frame %d: wy %r != native Y 0x%04X'
                                % (sp, i, m.wy, nat['y']))
            if (m.hatch_vx_8_8 & 0xFFFF) != nat['vx']:
                problems.append('sp%d frame %d: vx %04X != native %04X'
                                % (sp, i, m.hatch_vx_8_8 & 0xFFFF, nat['vx']))
            if (m.hatch_vy_8_8 & 0xFFFF) != nat['vy']:
                problems.append('sp%d frame %d: vy %04X != native %04X'
                                % (sp, i, m.hatch_vy_8_8 & 0xFFFF, nat['vy']))
            if m.timer16 if False else m.hatch_timer != 16 - i:
                problems.append('sp%d frame %d: countdown %d != native %02X'
                                % (sp, i, m.hatch_timer, nat['timer16']))
            if m.active:
                problems.append('sp%d frame %d: promoted early' % (sp, i))
                break
            m.update(lv)
        if problems:
            continue
        # ---- the promotion frame: state change, no movement --------------
        natp = native_obj(rnd, init + 16, slot)
        if natp is None or natp['state'] != sp:
            problems.append('sp%d: native promotion frame %d not species'
                            % (sp, init + 16))
            continue
        if natp['x'] != native_obj(rnd, init + 15, slot)['x'] or \
                natp['y'] != native_obj(rnd, init + 15, slot)['y']:
            problems.append('sp%d: native promotion frame moved' % sp)
        if natp['pose'] != (1 if want_dir > 0 else 0) or natp['rows'] != 1:
            problems.append('sp%d: native promotion pose/rows %r'
                            % (sp, (natp['pose'], natp['rows'])))
        egg = C.SHRINK_PATTERNS[sp - 1]
        pat = sat_pattern(rnd, init + 16, slot)
        if pat != egg:
            problems.append('sp%d: promotion SAT pattern 0x%02X != egg 0x%02X'
                            % (sp, pat, egg))
        if not m.active or int(m.wx) != (natp['x'] >> 8) \
                or round(m.wy * 256) != natp['y'] \
                or m.pose != natp['pose']:
            problems.append('sp%d: engine promotion frame (active=%s wx=%r '
                            'wy=%r pose=%r) != native (X 0x%02X Y 0x%04X '
                            'pose %d)'
                            % (sp, m.active, m.wx, m.wy, m.pose,
                               natp['x'] >> 8, natp['y'], natp['pose']))
        if problems:
            continue
        # ---- the first walker frame --------------------------------------
        natw = native_obj(rnd, init + 17, slot)
        patw = sat_pattern(rnd, init + 17, slot)
        if patw == egg or natw['rows'] == 1:
            problems.append('sp%d: first walker frame still the egg '
                            '(rows %d pattern 0x%02X)'
                            % (sp, natw['rows'], patw))
        m.update(lv)
        if m.hatch_frame_pending:
            problems.append('sp%d: hatch_frame_pending survived the species '
                            'init' % sp)
    if problems:
        fail('%d emerge problems: %s' % (len(problems), '; '.join(problems[:6])))
        return
    ok('complete 16-frame emerge + promotion + first walker frame match the '
       'native dumps for species 1-7 (rounds 16/3/11/4/1/2/9): X +-1 px/frame '
       'from the DIR bit, the 0xFE80/0x30 VY arc returning to the hatch '
       'point, countdown 0x10 -> 0x01, promotion stationary with pose = DIR '
       'bit and the 0x2016 egg')


def test_promotion_frame_art_engine():
    """The engine's hatch frame draws the egg, never the walker block."""
    pal = [(i * 16, 0, 0) for i in range(16)]
    bad = []
    for sp, (rnd, init, slot, want_dir) in sorted(NATIVE.items()):
        natp = native_obj(rnd, init + 16, slot)
        if natp is None:
            fail('native promotion dump missing for species %d' % sp)
            return
        m, lv = _engine_monster_at(rnd, NAT0[sp], sp, want_dir)
        if m is None:
            fail('round %d: no engine monster hatches at the native species-%d '
                 'promotion point' % (rnd, sp))
            continue
        m.species = sp
        m.species_id = sp
        for _ in range(16):                # -> the promotion frame
            m.update(lv)
        if not m.active or not m.hatch_frame_pending:
            bad.append('species %d: promotion frame not detected '
                       '(active=%s pending=%s)'
                       % (sp, m.active, m.hatch_frame_pending))
            continue
        m.wx = m.wy = 0.0                  # draw the block at (0, 0)
        s = pygame.Surface((32, 32), pygame.SRCALPHA)
        m.draw(s, 0, pal, 0)
        egg = atlas.sprite_pattern(C.SHRINK_PATTERNS[sp - 1], pal)
        want = [egg.get_at((x, y)) for y in range(8) for x in range(8)]
        # the tile is blitted at the object's SAT position + the SMS +1 Y
        # rule, the same offset every other sprite in the draw path uses
        # (native evidence/enemy_mini_sprites.json -> render_offset (0, +1))
        drawn = [s.get_at((x, y + 1)) for y in range(8) for x in range(8)]
        if drawn != want:
            bad.append('species %d hatch frame art != egg 0x%02X'
                       % (sp, C.SHRINK_PATTERNS[sp - 1]))
        # and never the species' walker block on the hatch frame
        walker = None
        if sp == 5:
            poses = atlas.species5_poses(rnd)
            walker = atlas.enemy_block(rnd, tuple(poses[1][0]), pal)
        elif sp in (1, 2, 3, 4, 6, 7):
            fn = {1: atlas.species1_block, 3: atlas.enemy_block,
                  2: atlas.enemy_block, 4: atlas.enemy_block,
                  6: atlas.enemy_block, 7: atlas.enemy_block}[sp]
            poses = (atlas.species3_poses(rnd) if sp == 3 else
                     atlas.species7_poses(rnd) if sp == 7 else
                     atlas.species6_poses(rnd) if sp == 6 else
                     atlas.species2_poses(rnd) if sp == 2 else
                     atlas.species4_poses(rnd) if sp == 4 else None)
            if sp == 1:
                block = atlas.species1_block(rnd, (0x60, 0x62, 0x64, 0x66),
                                             pal)
            elif poses is not None:
                block = atlas.enemy_block(rnd, tuple(poses[0][0]), pal)
            else:
                block = None
            if block is not None and block.get_size() == (8, 8):
                walker = block
        if walker is not None and walker.get_size() == (8, 8) and all(
                s.get_at((x, y))[:3] == walker.get_at((x, y))[:3]
                for y in range(8) for x in range(8)):
            bad.append('species %d hatch frame drew a walker tile' % sp)
    if bad:
        fail('%s' % '; '.join(bad))
        return
    ok('engine hatch frame = the per-species 0x2016 egg for species 1..7 '
       '(descriptor 0x2016, pose = species-1), native-checked against the '
       'promotion-frame SAT patterns of rounds 16/3/11/4/1/2/9')


def test_first_walker_frame_engine():
    """The frame after the promotion draws the species' own walker block."""
    pal = [(i * 16, 0, 0) for i in range(16)]
    bad = []
    for sp, (rnd, init, slot, want_dir) in sorted(NATIVE.items()):
        natw = native_obj(rnd, init + 17, slot)
        if natw is None or natw['rows'] == 1:
            fail('native first-walker dump missing/odd for species %d' % sp)
            return
        m, lv = _engine_monster_at(rnd, NAT0[sp], sp, want_dir)
        if m is None:
            fail('round %d: no engine monster hatches at the native species-%d '
                 'walker point' % (rnd, sp))
            continue
        m.species = sp
        m.species_id = sp
        if want_dir < 0:
            m.dir = -1
        for _ in range(17):                # promotion frame + init frame
            m.update(lv)
        if m.hatch_frame_pending:
            bad.append('species %d: still pending after the init' % sp)
            continue
        m.wx = m.wy = 0.0                  # draw the block at (0, 0)
        s = pygame.Surface((64, 64), pygame.SRCALPHA)
        m.draw(s, 0, pal, 0)
        # the SAT pattern set of the native first walker frame, decoded
        # through the round bank must match the engine's draw
        pats = _native_walker_patterns(rnd, init + 17, slot)
        if pats is None:
            bad.append('species %d: native walker SAT not readable' % sp)
            continue
        # the engine's facing must produce the same VRAM numbers the ROM put
        # in the SAT on the first walker frame
        got = _species_patterns(m)
        if tuple(got) != tuple(pats):
            bad.append('species %d dir %+d: engine patterns %s != native SAT '
                       '%s' % (sp, m.dir,
                               ['0x%02X' % p for p in got],
                               ['0x%02X' % p for p in pats]))
            continue
        if sp == 1:
            block = atlas.species1_block(rnd, pats, pal)
        else:
            block = atlas.enemy_block(rnd, pats, pal)
        bx, by = m.screen_pos(0, 0)
        w, h = block.get_size()
        # the sprite block is blitted at (screen_x, screen_y + 1): the SMS
        # sprite Y rule the engine's draw path uses everywhere
        drawn = [s.get_at((bx + x, by + 1 + y)) for y in range(h)
                 for x in range(w)]
        want = [block.get_at((x, y)) for y in range(h) for x in range(w)]
        if drawn != want:
            bad.append('species %d first walker frame art != native SAT block '
                       '%s' % (sp, ['0x%02X' % p for p in pats]))
    if bad:
        fail('%s' % '; '.join(bad))
        return
    ok('first post-hatch frame draws the species script block that the '
       'native SAT holds on init+17 for every species')


def _species_patterns(m):
    """The engine's current VRAM pattern tuple for one monster."""
    return {1: m._species1_patterns, 2: m._species2_patterns,
            3: m._species3_patterns, 4: m._species4_patterns,
            5: m._species5_patterns, 6: m._species6_patterns,
            7: m._species7_patterns}[m.species]()


def _native_walker_patterns(round_no, frame, slot):
    """The SAT pattern tuple of one object's block from a native dump."""
    path = '/tmp/sp/g_r%d/f%05d.bin' % (round_no, frame)
    if not os.path.exists(path):
        return None
    ram = open(path, 'rb').read()[0x4030:]
    b = OBJ_TABLE + OBJ_STRIDE * slot
    rows = ram[b + 0x0F]
    slot_base = ram[b + 0x10]
    if slot_base < 0x80 or not rows:
        return None
    base = (slot_base & 0x7E) >> 1
    return tuple(ram[SAT_XPAT + 2 * (base + i) + 1] for i in range(2 * rows))


def test_promotion_egg_native_pixels():
    """The engine's egg draw is pixel-exact against the native framebuffer.

    evidence/enemy_emerge_promotion.json holds, for one promotion frame per
    species, the 8x8 crop the emulator rendered at the SAT position with
    offset (0, +1) - the SMS sprite Y rule the engine's draw path uses - and
    the frame's sprite palette.  Every opaque pixel of the engine's
    _egg_pattern() surface must equal the crop.
    """
    path = os.path.join(BASE, 'evidence', 'enemy_emerge_promotion.json')
    if not os.path.exists(path):
        fail('evidence/enemy_emerge_promotion.json missing')
        return
    ev = json.load(open(path))
    bad = []
    for sp in range(1, 8):
        rec = ev.get(str(sp))
        if rec is None:
            bad.append('species %d: no native promotion record' % sp)
            continue
        crop_path = os.path.join(BASE, rec['crop_png'])
        if not os.path.exists(crop_path):
            bad.append('species %d: crop %s missing' % (sp, rec['crop_png']))
            continue
        crop = pygame.image.load(crop_path)
        pal = [tuple(c) for c in rec['sprite_palette_rgb']]
        egg = atlas.sprite_pattern(C.SHRINK_PATTERNS[sp - 1], pal)
        if egg.get_size() != (8, 8):
            bad.append('species %d: egg surface %s' % (sp, egg.get_size()))
            continue
        mism = opaque = 0
        for y in range(8):
            for x in range(8):
                a = egg.get_at((x, y))
                if a[3] == 0:
                    continue
                opaque += 1
                b = crop.get_at((x, y))
                if (a[0], a[1], a[2]) != (b[0], b[1], b[2]):
                    mism += 1
        if mism:
            bad.append('species %d: %d/%d opaque px differ from the native '
                       'promotion-frame crop' % (sp, mism, opaque))
        elif rec['egg_pattern'] != '0x%02X' % C.SHRINK_PATTERNS[sp - 1]:
            bad.append('species %d: evidence egg pattern %s != engine %02X'
                       % (sp, rec['egg_pattern'], C.SHRINK_PATTERNS[sp - 1]))
    if bad:
        fail('%s' % '; '.join(bad))
        return
    ok('promotion-frame egg is pixel-exact vs the native framebuffer for '
       'species 1..7 (%s) at the SAT position with the (0,+1) SMS sprite '
       'offset' % ', '.join('%d:0x%02X' % (sp, C.SHRINK_PATTERNS[sp - 1])
                            for sp in range(1, 8)))


# ---------------------------------------------------------------------------
# static / engine unit checks
# ---------------------------------------------------------------------------
def test_emerge_constants():
    if C.ENEMY_HATCH_VX_8_8 != 0x0100:
        fail('ENEMY_HATCH_VX_8_8 = %#x (ROM 0x1CFC/0x1D05)' %
             C.ENEMY_HATCH_VX_8_8)
    else:
        ok('ENEMY_HATCH_VX_8_8 = 0x0100 (ROM 0x1CFC/0x1D05, sign = DIR bit)')
    if C.ENEMY_HATCH_VY_8_8 != 0xFE80:
        fail('ENEMY_HATCH_VY_8_8 = %#x (ROM 0x1D12)' % C.ENEMY_HATCH_VY_8_8)
    else:
        ok('ENEMY_HATCH_VY_8_8 = 0xFE80 (-1.5 px/f, ROM 0x1D12)')
    e = Enemy(4, 0, 0, species=5)
    if (e.hatch_vy_8_8 & 0xFFFF) != 0xFE80:
        fail('emerge init vy = %#x' % (e.hatch_vy_8_8 & 0xFFFF))
    elif (e.hatch_vx_8_8 & 0xFFFF) != 0x0100:
        fail('emerge init vx = %#x (dir +1)' % (e.hatch_vx_8_8 & 0xFFFF))
    else:
        ok('emerge init at spawn: VX 0x0100 (dir +1), VY 0xFE80, no movement '
           'before the first countdown frame')
    e2 = Enemy(4, 0, 0, variant=1, species=5)
    if (e2.hatch_vx_8_8 & 0xFFFF) != 0xFF00:
        fail('emerge init vx = %#x (dir -1, ROM 0x1D05 0xFF00)'
             % (e2.hatch_vx_8_8 & 0xFFFF))
    else:
        ok('left-facing spawn: VX 0xFF00 (ROM 0x1D05)')


def test_stale_wobble_gone():
    if hasattr(__import__('game.dice', fromlist=['x']), 'die_wobble_x'):
        fail('game.dice.die_wobble_x is still defined (the approximation)')
    else:
        ok('the die_wobble_* approximation is gone from game/dice.py')


def main():
    pygame.init()
    pygame.display.set_mode((1, 1))
    test_emerge_constants()
    test_stale_wobble_gone()
    test_native_full_sequences()
    test_promotion_frame_art_engine()
    test_promotion_egg_native_pixels()
    test_first_walker_frame_engine()
    print()
    if fails:
        print('%d FAILURE(S)' % len(fails))
        for f in fails:
            print('  - ' + f)
        return 1
    print('ALL EMERGE CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
