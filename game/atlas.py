"""Asset loading for Teddy Boy - Modern Edition.

Everything comes from the extracted asset pack in ``teddyboy/assets/`` (the
reverse-engineering agents' output, copied from /workspace/assets).

IMPORTANT (VDP setup of this ROM): R4=0xFF -> background pattern base 0x2000,
R6=0xFB (bit2 clear) -> sprite pattern base 0x0000.  Because of that the VRAM
bases are SWAPPED relative to the usual SMS layout: VRAM 0x2000.. holds the
*background* art and VRAM 0x0000.. the *sprite* patterns.  The extracted
atlas FILES are therefore named correctly (they are named after what they
contain, not after their VRAM address) and this module resolves every tile
through explicit vram->file indexes - do NOT "fix" the file names to match
the VRAM bases, that would swap the art:

   assets/bg_patterns.json        background art, indexed by nametable tile
                                  number 256..511 (tile = map_byte | 0x100,
                                  font = 256+ord(c), logo 352-380,
                                  dice 388-402, platform bricks 384-387)
   assets/bg_patterns_0x3000.json more background art (same tile numbers,
                                  VRAM 0x3000.. = tiles 384-447)
   assets/bg_patterns_bonus.json  the bonus-round RELOAD of tiles 352-375
                                  (item icons instead of the title logo)
   assets/sprite_patterns.json    sprite patterns 0..97 (VRAM 0x0000..;
                                  player 21-44, enemies 56-79, timer bar
                                  5-11, bullet 2)
   assets/enemy_sprite_atlas.png  every unique 8x8 ENEMY tile ONCE, as an
                                  8-bit palette PNG whose pixels are SMS
                                  colour indices 0..15
   assets/enemy_sprite_banks.json the per-round enemy VRAM bank -> atlas tile
                                  mapping plus the per-round RAM sprite
                                  scripts (compact manifest, see below)

The ROM does not keep one background pattern table for the whole game: it
rewrites tiles 352-375 when the bonus round starts (title logo -> item icons).
Those two pattern sets are kept as separate BANKS - see BG_BANK_DEFAULT /
BG_BANK_BONUS and :func:`bg_tile` - and every drawing caller names the bank of
the screen it paints, so the logo and the icons can never leak into each
other's screens.

All tile/sprite surfaces are built from the raw colour indices in the assets
so that any palette can be applied at load time; they are cached per palette.
Any lookup that falls back to a blank surface (missing file/pattern/tile) is
logged once through the warnings module (m14).

There are no pre-rendered sprite PNGs: every 16x24 player/enemy block is
composed at runtime from sprite_patterns.json through :func:`sprite_pattern`
(walk/idle/enemy art), :func:`death_pattern` (the ROM's white-ghost copies)
and :func:`sprite_block`.  The old ``assets/sprites/*.png`` crops and their
loader were dead and corrupt and have been removed.

The ONE pre-rendered PNG in the pack is the enemy atlas
``assets/enemy_sprite_atlas.png``: an 8-bit *palette* PNG that stores every
unique enemy 8x8 tile exactly once as SMS colour indices (0..15, 0 =
transparent).  It bakes in NO colours - the runtime applies the same dynamic
CRAM palette to it as to the JSON atlases - and
``enemy_sprite_banks.json`` maps each round's VRAM pattern numbers onto it.
"""
import json
import os
import warnings

import pygame

from game import indexed_png

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(os.path.dirname(HERE), 'assets')

TILE = 8

# --------------------------------------------------------------- file loading
_cache = {}
_levels = None
_rom = None
_palettes = None
_warned = set()


def _warn_once(key, msg):
    """Log a missing-asset fallback exactly once per key (m14)."""
    if key not in _warned:
        _warned.add(key)
        warnings.warn('atlas: %s - falling back to a blank surface' % msg,
                      stacklevel=3)


def _json(name):
    if name not in _cache:
        path = os.path.join(ASSETS, name)
        try:
            with open(path) as f:
                _cache[name] = json.load(f)
        except OSError as e:
            _warn_once('file:' + name, 'asset file %s missing (%s)' % (path, e))
            _cache[name] = {'tiles': {}, 'glyphs': {}} if name != 'levels.json' \
                else []
    return _cache[name]


def levels():
    """101 rounds: {index, backdrop_color, entities[], rows[24][32]}"""
    global _levels
    if _levels is None:
        _levels = _json('levels.json')
    return _levels


def rom_data():
    global _rom
    if _rom is None:
        _rom = _json('rom_data.json')
    return _rom


def palettes_data():
    global _palettes
    if _palettes is None:
        _palettes = _json('palettes.json')
    return _palettes


# ------------------------------------------------------------------- palettes
def palette_rgb(cram_bytes):
    """16 CRAM entries -> 16 (r,g,b) tuples, exactly like the SMS DAC.

    Each 2-bit channel maps to the SMS DAC level v*85 (0, 85, 170, 255 -
    config.SMS_LEVELS)."""
    out = []
    for v in cram_bytes:
        out.append(((v & 3) * 85,
                    ((v >> 2) & 3) * 85,
                    ((v >> 4) & 3) * 85))
    return out


def gameplay_palette(backdrop=None):
    """(bg 16 rgb, sprite 16 rgb) for the play screen.

    The ROM writes CRAM[0] (backdrop) per round from 0x0FC4+round on top of the
    base CRAM loaded at init (0x0EDD).
    """
    cram = list(rom_data()['base_cram'])
    if backdrop is not None:
        cram[0] = backdrop & 0x3F
        cram[16] = backdrop & 0x3F
    rgb = palette_rgb(cram)
    return rgb[:16], rgb[16:]


def state_palette(name):
    """Named CRAM state from the asset pack (title/round_intro/...)."""
    for st in palettes_data()['states']:
        if st.get('name') == name:
            hx = st.get('cram_hex') or st.get('cram_bytes')
            if isinstance(hx, str):
                cram = [int(hx[i * 2:i * 2 + 2], 16) for i in range(32)]
            else:
                cram = hx
            rgb = palette_rgb(cram)
            return rgb[:16], rgb[16:]
    raise KeyError(name)


# ------------------------------------------------------------- tile surfaces
def _surface(rows, pal, transparent_first=False):
    """rows: 8 strings of 8 hex digits (4bpp indices) -> 8x8 Surface."""
    s = pygame.Surface((TILE, TILE),
                       pygame.SRCALPHA if transparent_first else 0)
    for y, row in enumerate(rows):
        for x, ch in enumerate(row):
            i = int(ch, 16)
            if transparent_first and i == 0:
                continue
            s.set_at((x, y), pal[i])
    return s


_bg_cache = {}
_spr_cache = {}
_glyph_cache = {}
_bg_index = {}            # bank -> {vram tile number: (json name, index)}
_spr_index = None         # vram pattern number -> atlas index

# sprite_patterns.json is *almost* vram-ordered (atlas index k usually holds
# VRAM pattern k-1) but a few patterns were re-extracted twice: the first copy
# is garbage, the second is the real art.  Verified pixel-exact against the
# emulator VRAM (d_play/f00618): for these vram numbers the second copy is the
# one that matches the SMS VDP.
_SPR_DUPLICATE_FIX = {24: 26, 36: 39, 61: 54, 75: 69, 76: 70}

# The ROM REWRITES VRAM sprite patterns 21-38 with the white ghost art when the
# death state machine goes 0 (hidden) -> 1 (float) - measured in d_play: at
# f00868 (0xC026 0->1) VRAM 21-38 change from the walk art to patterns whose
# pixels use only palette index 4 (white).  sprite_patterns.json holds those
# rewritten (death-time) patterns as SECOND copies at atlas indices 77-94;
# each was verified pixel-identical to the float-time emulator VRAM
# (d_play/f00880.bin, sprite base 0x0000, 32 bytes/pattern, bit-plane 4bpp).
# Walk/idle rendering keeps using the first copies via _spr_index.
_SPR_DEATH_INDEX = {vn: 77 + (vn - 21) for vn in range(21, 39)}


def _build_spr_index():
    """Map VRAM sprite-pattern numbers onto sprite_patterns.json indices."""
    global _spr_index
    _spr_index = {}
    d = _json('sprite_patterns.json')
    for k in sorted(d['tiles'], key=lambda s: int(s)):
        t = d['tiles'][k]
        vn = t.get('vram_tile_number')
        if vn is None:
            vn = int(k)
        _spr_index.setdefault(vn, int(k))       # first copy wins
    _spr_index.update(_SPR_DUPLICATE_FIX)


# ------------------------------------------------------------------- banks
# The ROM RELOADS part of the background pattern table per screen: VRAM
# 0x2000+352*8 (nametable tiles 352-375) holds the TEDDY BOY title logo on the
# title screen and the six bonus item icons on the bonus round / tally /
# SPECIAL BONUS screens (measured: d_title/f00100.bin vs the bonus frames).
# One global tile->art mapping therefore cannot be right for both, so the
# atlas keeps one PATTERN BANK per pattern set and every caller names the bank
# its screen shows:
#
#   BG_BANK_DEFAULT  the pattern set the ROM loads at boot and keeps for the
#                    title, round intro, gameplay, HUD, game over and every
#                    other screen: the title logo lives at 352-380 here.
#   BG_BANK_BONUS    the bonus-round reload: the 24 item-icon tiles
#                    (0x160-0x177 = 352-375) replace the logo tiles.  Only
#                    the tiles the ROM actually rewrites are listed; every
#                    other tile falls back to BG_BANK_DEFAULT (the ROM only
#                    reloads that block, the rest of the table is untouched).
#
# Surfaces are cached per (bank, tile, palette) so a screen never pays twice.
BG_BANK_DEFAULT = 'default'
BG_BANK_BONUS = 'bonus'
BG_BANKS = (BG_BANK_DEFAULT, BG_BANK_BONUS)

# bank -> atlas files that make up that bank (later file wins on a collision)
_BG_BANK_FILES = {
    BG_BANK_DEFAULT: ('bg_patterns.json', 'bg_patterns_0x3000.json'),
    BG_BANK_BONUS: ('bg_patterns_bonus.json',),
}


def _build_bg_index(bank=BG_BANK_DEFAULT):
    """Map nametable tile numbers (256..511) onto that bank's atlas files.

    bg_patterns.json holds VRAM 0x2000.. (tiles 256-383: font 256-303, logo
    352-380, decorations) and bg_patterns_0x3000.json holds VRAM 0x3000..
    (tiles 384-447: platform bricks 384-387, dice faces 388-402, spares).
    bg_patterns_bonus.json holds the bonus-round reload of 352-375.
    """
    index = {}
    for fname in _BG_BANK_FILES[bank]:
        d = _json(fname)
        for idx, t in d['tiles'].items():
            vn = t.get('vram_tile_number')
            if vn is None:
                vn = 256 + int(idx) if fname == 'bg_patterns.json' \
                    else 384 + int(idx)
            # the 0x3000 atlas wins for tiles >= 384 (dice/platform art)
            if vn not in index or fname.endswith('0x3000.json'):
                index[vn] = (fname, int(idx))
    _bg_index[bank] = index
    return index


def bg_bank_tiles(bank=BG_BANK_DEFAULT):
    """{nametable tile: (json name, index)} for a bank (built on demand)."""
    if bank not in BG_BANKS:
        raise ValueError('unknown background bank %r (expected one of %r)'
                         % (bank, BG_BANKS))
    if bank not in _bg_index:
        _build_bg_index(bank)
    return _bg_index[bank]


def bg_tile(tile_number, bg_pal, bank=BG_BANK_DEFAULT):
    """Background art for a nametable tile number (256..511) in ``bank``.

    ``bank`` selects the ROM pattern set of the screen being drawn: leave it
    at BG_BANK_DEFAULT for the title (logo at 352-380), the round intro, the
    gameplay playfield/HUD, the game over screen and anything else, and pass
    BG_BANK_BONUS from the bonus round (playfield + tally/SPECIAL/PERFECT) so
    the item icons at 352-375 are the bonus art instead of the title logo.
    Tiles the bonus bank does not override fall back to the default bank.
    """
    key = (bank, tile_number, tuple(bg_pal))
    if key not in _bg_cache:
        tiles = bg_bank_tiles(bank)
        hit = tiles.get(tile_number)
        if hit is None and bank != BG_BANK_DEFAULT:
            hit = bg_bank_tiles(BG_BANK_DEFAULT).get(tile_number)
        if hit is None:                     # unknown tile -> backdrop colour
            _warn_once('bg:%d' % tile_number,
                       'no art for nametable tile %d' % tile_number)
            s = pygame.Surface((TILE, TILE))
            s.fill(bg_pal[0])
            _bg_cache[key] = s
        else:
            fname, idx = hit
            d = _json(fname)['tiles'][str(idx)]
            _bg_cache[key] = _surface(d['pixels'], bg_pal)
    return _bg_cache[key]


def sprite_pattern(pattern, spr_pal):
    """Sprite-pattern tile (VRAM pattern number 0..97) as an 8x8 RGBA surface.

    ``pattern`` is the VRAM pattern number (the number that appears in the
    sprite attribute table: player 21-44, enemies 56-79, timer 5-11, bullet
    2), NOT an index into sprite_patterns.json - the atlas is not ordered by
    vram_tile_number (atlas index 68 holds VRAM pattern 75, index 3 holds
    pattern 2, ...).  Everything is resolved through ``_spr_index``.
    """
    key = (pattern, tuple(spr_pal))
    if key not in _spr_cache:
        if _spr_index is None:
            _build_spr_index()
        idx = _spr_index.get(pattern)
        d = None if idx is None else \
            _json('sprite_patterns.json')['tiles'].get(str(idx))
        if d is None:
            _warn_once('spr:%d' % pattern,
                       'no art for sprite pattern %d' % pattern)
            s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
        else:
            s = _surface(d['pixels'], spr_pal, transparent_first=True)
        _spr_cache[key] = s
    return _spr_cache[key]


_spr_death_cache = {}


def death_pattern(pattern, spr_pal):
    """Sprite pattern as the ROM rewrote it into VRAM at death time.

    ``pattern`` is the VRAM pattern number (21-38 during the death float).
    The atlas stores the death-time (white ghost) copy separately from the
    walk-time copy; this resolves to the death-time one (atlas indices
    77-94, pixel-identical to float-time emulator VRAM) and renders it with
    the given sprite palette, exactly like :func:`sprite_pattern`.
    """
    key = (pattern, tuple(spr_pal))
    if key not in _spr_death_cache:
        idx = _SPR_DEATH_INDEX.get(pattern)
        d = None if idx is None else \
            _json('sprite_patterns.json')['tiles'].get(str(idx))
        if d is None:
            _warn_once('spr-death:%d' % pattern,
                       'no death art for sprite pattern %d' % pattern)
            s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
        else:
            s = _surface(d['pixels'], spr_pal, transparent_first=True)
        _spr_death_cache[key] = s
    return _spr_death_cache[key]


def glyph(ch, pal, color=None):
    """8x8 font glyph (tile = 256 + ord(c)).

    ``color`` (optional) recolours the glyph: every inked pixel (the atlas art
    uses CRAM index 4, the title-screen font) is drawn with ``pal[color]``.
    The ROM rewrites the font pattern tiles per screen so that the same glyph
    shape is inked in CRAM index 1 (round intro), 2 (bonus tally / message) or
    4 (title); the shape is identical (verified glyph-by-glyph against
    /tmp/br8/f01300.bin), so recolouring reproduces those screens exactly.
    """
    key = (ch, tuple(pal), color)
    if key not in _glyph_cache:
        g = _json('glyphs.json')['glyphs'].get(ch)
        if g is None:
            _warn_once('glyph:%r' % ch, 'no glyph for %r' % ch)
            s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
        elif color is None:
            s = _surface(g['pixels'], pal, transparent_first=True)
        else:
            s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
            ink = pal[color]
            for y, row in enumerate(g['pixels']):
                for x, v in enumerate(row):
                    if v != '0':
                        s.set_at((x, y), ink)
        _glyph_cache[key] = s
    return _glyph_cache[key]


def text(surf, s, x, y, pal, spacing=8, color=None):
    """Blit a string of glyphs (SMS font, tile = 256+ord)."""
    for i, ch in enumerate(s):
        surf.blit(glyph(ch, pal, color), (x + i * spacing, y))


def text_right(surf, s, x_right, y, pal, spacing=8, color=None):
    """Blit ``s`` so its last glyph ends at ``x_right`` (ROM right-aligned BCD
    print: the tally HUD/per-item/total values are printed into a field whose
    right edge is fixed - verified /tmp/br8/f01300, /tmp/br10/f01899)."""
    text(surf, s, x_right - len(s) * spacing, y, pal, spacing=spacing,
         color=color)


# ------------------------------------------------------------ composed blocks
def sprite_block(patterns, spr_pal, flip=False):
    """2-column block of 8x8 sprite patterns as measured in the SAT.

    ``patterns`` = (top-left, top-right, mid-left, mid-right, low-left,
    low-right) for the usual 16x24 figure; 4 patterns give a 16x16 figure
    (the live denden / the SPECIAL BONUS snail icon are 2x2 in the ROM SAT).
    The surface height follows the pattern count: 24 px for 6, 16 px for 4.
    """
    key = (patterns, tuple(spr_pal), flip)
    c = _spr_cache.setdefault(('block',), {})
    if key not in c:
        h = 8 * ((len(patterns) + 1) // 2)
        s = pygame.Surface((16, h), pygame.SRCALPHA)
        for i, p in enumerate(patterns):
            t = sprite_pattern(p, spr_pal)
            if flip:
                # mirroring a 2-wide sprite must also SWAP the columns, else
                # each half stays in place and the figure splits in two
                t = pygame.transform.flip(t, True, False)
                col = 1 - (i % 2)
            else:
                col = i % 2
            s.blit(t, (col * 8, (i // 2) * 8))
        c[key] = s
    return c[key]


# ------------------------------------------------ per-round enemy sprite bank
# The ROM reloads the enemy sprite patterns every round (loader 0x1572, see
# docs/pseudocode/enemy-spawn-species.md section 13.3).  assets/
# sprite_patterns.json only holds the round-1 static pattern set, so later
# rounds need the reloaded bank: tools/extract_enemy_banks.py decodes the
# loader into a compact asset PAIR:
#
#     assets/enemy_sprite_atlas.png     every unique 8x8 enemy tile ONCE
#                                       (8-bit palette PNG; each pixel is an
#                                       SMS colour index 0..15, index 0
#                                       transparent, so the runtime palette
#                                       still decides every colour)
#     assets/enemy_sprite_banks.json    per-round bank/script manifest
#
# The 4,646 pattern slots across the 50 rounds hold only 245 distinct 32-byte
# payloads (139 once horizontal bit-reversed copies are canonicalised), so the
# old per-round hex+pixel JSON is gone.  The manifest stores, per round:
#
#     species    the descriptor/count order the loader walks
#     base_set   the VRAM pattern the 32-tile count-1 base set lands on
#     patterns   one atlas tile reference per VRAM pattern from 0x38;
#                tile_id | 0x100 = the ROM loaded the mirrored (bit-reversed)
#                copy, which is the exact horizontal flip of the stored tile
#     scripts    per RAM destination, the flat pose/frame pattern numbers
#                (width/height/frame_count live once in _meta.scripts)
#
# The ARTWORK is shared: each species has exactly one animation-script
# artwork, identical in every round that loads it.  What differs per round is
# the numeric VRAM placement (and with it the script's pattern numbers), which
# is what the ROM/native SAT needs.  Rounds 51..100 reuse 1..50 (the loader
# wraps).
_ENEMY_MANIFEST = None
_ENEMY_ATLAS = None
_enemy_tile_cache = {}


def _enemy_manifest():
    """The whole enemy_sprite_banks.json document (manifest, not just rounds)."""
    global _ENEMY_MANIFEST
    if _ENEMY_MANIFEST is None:
        _ENEMY_MANIFEST = _json('enemy_sprite_banks.json')
    return _ENEMY_MANIFEST


def enemy_bank():
    """The per-round enemy bank entries of the manifest (rounds 1..50)."""
    return _enemy_manifest().get('rounds', {})


def _enemy_atlas():
    """(width, height, rows of palette indices) of the atlas PNG, read once."""
    global _ENEMY_ATLAS
    if _ENEMY_ATLAS is None:
        path = os.path.join(ASSETS, 'enemy_sprite_atlas.png')
        try:
            _ENEMY_ATLAS = indexed_png.read(path)[:3]
        except (OSError, ValueError) as e:
            _warn_once('file:enemy_sprite_atlas.png',
                       'enemy sprite atlas %s unreadable (%s)' % (path, e))
            _ENEMY_ATLAS = (0, 0, [])
    return _ENEMY_ATLAS


def _enemy_tile_rows(tile_id, flip):
    """8 rows of 8 hex colour indices for one atlas tile.

    ``flip`` returns the horizontal mirror of the stored tile - the exact
    bit-reversed 4bpp copy the ROM writes for every odd pattern of a chunk.
    """
    key = (tile_id, bool(flip))
    if key in _enemy_tile_cache:
        return _enemy_tile_cache[key]
    w, h, rows = _enemy_atlas()
    tiles = _enemy_manifest().get('tiles', [])
    if tile_id >= len(tiles) or not rows:
        raise KeyError('enemy sprite atlas has no tile %d' % tile_id)
    col, row, _species = tiles[tile_id]
    out = []
    for y in range(TILE):
        line = rows[row * TILE + y][col * TILE:col * TILE + TILE]
        if flip:
            line = line[::-1]
        out.append(''.join('%x' % v for v in line))
    _enemy_tile_cache[key] = out
    return out


def _rows_to_hex(rows):
    """8 rows of 8 colour indices -> 32-byte 4bpp planar SMS pattern hex."""
    out = bytearray()
    for line in rows:
        planes = [0, 0, 0, 0]
        for x, ch in enumerate(line):
            v = int(ch, 16)
            bit = 7 - x
            for p in range(4):
                if v & (1 << p):
                    planes[p] |= 1 << bit
        out.extend(planes)
    return out.hex()


def _enemy_ref(round_no, pattern):
    """(tile id, flip) for a VRAM pattern in a round's bank, or None.

    ``round_no`` is the 1-based round; rounds 51..100 wrap to 1..50 exactly
    like the ROM loader (0x0E36 ``cp 0x33 / sub 0x32``).
    """
    if round_no is None:
        return None
    r = int(round_no)
    if r < 1:
        return None
    if r > 50:
        r = ((r - 1) % 50) + 1
    entry = enemy_bank().get(str(r))
    if not entry:
        return None
    base = _enemy_manifest().get('_meta', {}).get('pattern_base', 0x38)
    i = (pattern & 0xFF) - base
    refs = entry.get('patterns', [])
    if i < 0 or i >= len(refs):
        return None
    ref = refs[i]
    return ref & 0xFF, bool(ref & 0x100)


_enemy_cache = {}


def enemy_bank_pattern(round_no, pattern):
    """(32-byte hex blob + pixel rows) for a VRAM pattern in a round, or None.

    The blob is decoded straight out of the atlas PNG (``_rows_to_hex``), so a
    caller that compares it with the native VRAM compares the *stored pixels*.
    Returns None when the round's descriptor sequence does not load that
    pattern, so callers can fall back to the static atlas instead of inventing
    art.
    """
    if round_no is None:
        return None
    ref = _enemy_ref(round_no, pattern)
    if ref is None:
        return None
    rows = _enemy_tile_rows(*ref)
    return {'hex': _rows_to_hex(rows), 'pixels': rows}


def enemy_pattern(round_no, pattern, spr_pal):
    """8x8 sprite surface for a VRAM pattern from a round's enemy bank.

    The per-round bank is authoritative: every pattern an enemy script names
    for a shipped round is present in it (validated byte-exactly against the
    native VRAM for all 50 rounds by tools/test_enemy_banks.py).  A missing
    pattern therefore means a malformed call (no round context or a pattern
    the round's descriptor stream does not load), so this raises instead of
    silently substituting the round-1 static atlas -- that fallback used to
    paint reachable wrong artwork in later rounds.
    """
    if round_no is None:
        raise ValueError('enemy art needs a round (got None) for pattern 0x%02X'
                         % (pattern & 0xFF))
    ref = _enemy_ref(round_no, pattern)
    if ref is None:
        raise KeyError('round %d enemy bank has no pattern 0x%02X'
                       % (int(round_no), pattern & 0xFF))
    key = (round_no, pattern, tuple(spr_pal))
    if key not in _enemy_cache:
        _enemy_cache[key] = _surface(_enemy_tile_rows(*ref), spr_pal,
                                     transparent_first=True)
    return _enemy_cache[key]


def enemy_block(round_no, patterns, spr_pal, flip=False):
    """Compose a 2-column sprite block from a round's enemy bank.

    Same layout rules as :func:`sprite_block` (4 patterns = 16x16, 6 = 16x24),
    but every 8x8 tile is resolved through :func:`enemy_pattern` so the art
    matches the round's reloaded bank.  ``flip`` mirrors the block and swaps
    the columns, exactly like :func:`sprite_block`.
    """
    key = ('enemy', round_no, tuple(patterns), tuple(spr_pal), flip)
    c = _spr_cache.setdefault(('eblock',), {})
    if key not in c:
        h = 8 * ((len(patterns) + 1) // 2)
        s = pygame.Surface((16, h), pygame.SRCALPHA)
        for i, p in enumerate(patterns):
            t = enemy_pattern(round_no, p, spr_pal)
            if flip:
                t = pygame.transform.flip(t, True, False)
                col = 1 - (i % 2)
            else:
                col = i % 2
            s.blit(t, (col * 8, (i // 2) * 8))
        c[key] = s
    return c[key]


# ------------------------------------------------ per-round RAM scripts
# The 0x1572 loader also copies each species' sprite script into RAM
# (species 1 -> 0xD200 with a transient/hit segment at 0xD21B, species 6 ->
# 0xD2CC, ...).  tools/extract_enemy_banks.py decodes those scripts per round
# and stores their flat pose/frame pattern numbers in
# ``enemy_sprite_banks.json`` under ``rounds[R].scripts["<hex dest>"]``; the
# per-script width/height/frame_count live once in ``_meta.scripts`` because
# they are the same in every round.  These are the single source of truth for
# the enemy pattern sets -- there are no hardcoded pattern tables in constants.
# Only the pattern NUMBERS are per-round; the artwork the numbers point at is
# one and the same for a species in every round that loads it.
def enemy_script(round_no, dest):
    """Parsed RAM sprite script at ``dest`` for ``round_no`` (or None).

    Returns ``{'width','height','frames','poses','hex','species'}`` where
    ``poses[pose][frame]`` is the list of VRAM pattern numbers, exactly as the
    ROM's load_command/copy_patterns (0x0597/0x05EB) index them.
    """
    if round_no is None:
        return None
    r = int(round_no)
    if r < 1:
        return None
    if r > 50:
        r = ((r - 1) % 50) + 1
    entry = enemy_bank().get(str(r))
    if not entry:
        return None
    flat = entry.get('scripts', {}).get('%x' % dest)
    if flat is None:
        return None
    shape = _enemy_manifest().get('_meta', {}).get('scripts', {}).get(
        '%x' % dest)
    if shape is None:
        raise KeyError('manifest has no shape for script 0x%X' % dest)
    width, height, frames = shape['width'], shape['height'], shape['frames']
    tiles = width * height
    stride = frames * tiles
    if len(flat) % stride:
        raise KeyError('script 0x%X: %d patterns do not fit its shape'
                       % (dest, len(flat)))
    nposes = len(flat) // stride
    poses = [[list(flat[(p * frames + f) * tiles:
                        (p * frames + f + 1) * tiles])
              for f in range(frames)] for p in range(nposes)]
    return {'species': shape['species'], 'width': width, 'height': height,
            'frames': frames, 'poses': poses,
            'hex': bytes([width, height, frames] + list(flat)).hex()}


def species1_walk_poses(round_no):
    """Species-1 walk poses 0-5 (frame_count 1) for a round."""
    sc = enemy_script(round_no, 0xD200)
    return sc['poses'] if sc else None


def species1_transient_poses(round_no):
    """Species-1 transient/hit poses 0-8 (frame_count 2) for a round."""
    sc = enemy_script(round_no, 0xD21B)
    return sc['poses'] if sc else None


def species6_poses(round_no):
    """Species-6 poses 0/1 (frame_count 1) for a round."""
    sc = enemy_script(round_no, 0xD2CC)
    return sc['poses'] if sc else None


def species2_poses(round_no):
    """Species-2 poses 0/1 (frame_count 2) for a round."""
    sc = enemy_script(round_no, 0xD2D7)
    return sc['poses'] if sc else None


def species7_poses(round_no):
    """Species-7 poses 0-3 (frame_count 1) for a round.

    Pose 0 = walk left, 1 = walk right, 2 = jump left, 3 = jump right.  The
    script at 0xD315 is copied there by the 0x1572 loader for every round.
    """
    sc = enemy_script(round_no, 0xD315)
    return sc['poses'] if sc else None


def species4_poses(round_no):
    """Species-4 walk poses (8 poses x frame_count 2) for a round.

    The 0x1572 loader copies the species-4 script to RAM 0xD266.  The handler
    uses pose = FLAGS3 & 1 (0 left / 1 right) and frame = anim / reload % 2,
    i.e. flat pose index ``pose*2 + frame`` into the script's ``poses`` list.
    """
    sc = enemy_script(round_no, 0xD266)
    return sc['poses'] if sc else None


def species4_launch_poses(round_no):
    """Species-4 state-0x15 launch poses (script 0xD2A9) for a round."""
    sc = enemy_script(round_no, 0xD2A9)
    return sc['poses'] if sc else None


def species3_poses(round_no):
    """Species-3 poses (5 poses x frame_count 2) for a round.

    The 0x1572 loader copies the species-3 script to RAM 0xD2EA
    (``02 02 02`` + 8 pattern bytes per pose = five frame_count-2 2x2 poses).
    Pose 0/1 are the walk cycle (0 = left-facing, 1 = right-facing); poses
    2/3/4 are the 0x224C hit-reaction poses.  The frame index alternates every
    ANIM_TIMER (0x12) frames on the walk and every ANIM_RELOAD on a hit.
    """
    sc = enemy_script(round_no, 0xD2EA)
    return sc['poses'] if sc else None


def species5_poses(round_no):
    """Species-5 walk poses (2 poses x frame_count 2) for a round.

    The 0x1572 loader copies the species-5 script to RAM 0xD328
    (``02 03 02`` + 12 pattern bytes per pose = two frame_count-2 2x3 poses).
    The walker init (0x2155) sets POSE = DIR bit and ANIM_RELOAD = 0x0A, so
    pose 0/1 selects facing (0 = raw/left, 1 = mirrored/right) and frame =
    anim / reload % 2.  ``poses[pose][frame]`` is the six VRAM patterns of the
    16x24 block (TL,TR,ML,MR,LL,LR).
    """
    sc = enemy_script(round_no, 0xD328)
    return sc['poses'] if sc else None


def species1_pattern(round_no, pattern, spr_pal):
    """8x8 species-1 sprite surface for a VRAM pattern of ``round_no``.

    The corrected bank already stores every loaded pattern at its absolute VRAM
    number (including the count-1 base set), so this is a straight bank lookup.
    """
    return enemy_pattern(round_no, pattern, spr_pal)


def species1_block(round_no, patterns, spr_pal, flip=False):
    """Compose the 16x16 species-1 block from a pose's 4 pattern numbers."""
    patterns = tuple(patterns)
    key = ('sp1', round_no, patterns, tuple(spr_pal), flip)
    c = _spr_cache.setdefault(('sp1block',), {})
    if key not in c:
        s = pygame.Surface((16, 16), pygame.SRCALPHA)
        for i, p in enumerate(patterns):
            t = species1_pattern(round_no, p, spr_pal)
            if flip:
                t = pygame.transform.flip(t, True, False)
                col = 1 - (i % 2)
            else:
                col = i % 2
            s.blit(t, (col * 8, (i // 2) * 8))
        c[key] = s
    return c[key]
