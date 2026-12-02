#!/usr/bin/env python3
"""Asset-integrity guard for the runtime asset pack.

Three cheap, data-driven checks (no display, no network, no emulator):

1. **Live assets exist.**  Every ``*.json`` atlas file that ``game/atlas.py``
   opens must exist in ``assets/`` and parse, and the atlas must actually
   render bg / walk / death / glyph art from it without falling back to a
   blank surface (``atlas._warn_once``).
2. **Dead assets stay dead.**  No Python file in the repo references the
   removed ``assets/sprites/`` PNG crops or their loader (``atlas.extracted``,
   ``_png_cache``, ``SPRITES_DIR``) - sprite art is composed at runtime from
   ``sprite_patterns.json``.
3. **Packaging follows.**  ``tools/package.py`` does not require
   ``assets/sprites/``, never includes it in the file manifest, and still
   ships the live atlases.

The checks are derived from the code (atlas file literals, the packaging
helpers), so they do not need editing when patterns, levels or rounds change.

Usage:  python3 tools/test_assets.py
"""
import ast
import importlib.util
import json
import os
import re
import sys
import warnings

os.environ.setdefault('SDL_VIDEODRIVER', 'dummy')
os.environ.setdefault('SDL_AUDIODRIVER', 'dummy')

import pygame                                              # noqa: E402

pygame.init()
pygame.display.set_mode((1, 1))

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ATLAS_PY = os.path.join(BASE, 'game', 'atlas.py')
PACKAGE_PY = os.path.join(BASE, 'tools', 'package.py')
SELF = os.path.abspath(__file__)

sys.path.insert(0, BASE)

from game import atlas                                    # noqa: E402

# Symbols of the removed PNG loader.  A bare string or attribute with one of
# these names anywhere in the code means somebody re-wired the dead loader.
DEAD_SYMBOLS = ('extracted', '_png_cache', 'SPRITES_DIR')
# Files allowed to name the dead directory: tools/package.py owns the
# DEAD_PREFIXES exclusion rule that keeps stray copies out of the zip, and its
# test asserts that rule.
DEAD_DIR = 'assets/sprites'
DEAD_DIR_OWNERS = ('tools/package.py', 'tools/test_package.py')
# Directories that hold no runtime code.
SCAN_SKIP_DIRS = {'.git', '__pycache__', '.pytest_cache', '.mypy_cache',
                  '.ruff_cache', 'build', 'dist', 'verification', 'evidence'}

# Assets that the game needs beyond the atlas JSONs: the audio map plus the
# indexed enemy sprite atlas PNG that game/atlas.py loads through
# game/indexed_png (it is not a *.json literal, so it is not auto-discovered).
EXTRA_LIVE_ASSETS = ('assets/audio/audio_map.json',
                     'assets/enemy_sprite_atlas.png')


def atlas_json_names():
    """Every ``*.json`` filename literal in game/atlas.py (its load list)."""
    with open(ATLAS_PY, encoding='utf-8') as f:
        tree = ast.parse(f.read(), ATLAS_PY)
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            v = node.value
            if re.fullmatch(r'[a-z][a-z0-9_]*\.json', v):
                names.add(v)
    return sorted(names)


def python_files():
    for dirpath, dirnames, filenames in os.walk(BASE):
        dirnames[:] = sorted(d for d in dirnames if d not in SCAN_SKIP_DIRS)
        for name in sorted(filenames):
            if name.endswith('.py'):
                path = os.path.join(dirpath, name)
                if os.path.abspath(path) != SELF:
                    yield path


def _docstring_ids(tree):
    """id() of every docstring Constant node in `tree` (skipped)."""
    ids = set()
    for node in ast.walk(tree):
        body = getattr(node, 'body', None)
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef,
                              ast.ClassDef)) and body:
            first = body[0]
            if (isinstance(first, ast.Expr)
                    and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                ids.add(id(first.value))
    return ids


def dead_references(path):
    """Code (not comments/docstrings) in `path` using the dead loader."""
    rel = os.path.relpath(path, BASE).replace(os.sep, '/')
    with open(path, encoding='utf-8', errors='replace') as f:
        try:
            tree = ast.parse(f.read(), path)
        except SyntaxError as e:
            return ['%s: unparsable (%s)' % (rel, e)]
    docstrings = _docstring_ids(tree)
    found = []
    for node in ast.walk(tree):
        # atlas.extracted(...) / atlas._png_cache / atlas.SPRITES_DIR
        if isinstance(node, ast.Attribute) and node.attr in DEAD_SYMBOLS:
            found.append('%s:%d: .%s' % (rel, node.lineno, node.attr))
        # getattr(atlas, 'extracted') or a string path into the dead dir
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and id(node) not in docstrings:
            v = node.value
            if v in DEAD_SYMBOLS or v.endswith('.' + 'extracted'):
                found.append('%s:%d: %r' % (rel, node.lineno, v))
            elif DEAD_DIR in v and rel not in DEAD_DIR_OWNERS:
                found.append('%s:%d: %r' % (rel, node.lineno, v))
        # from game.atlas import extracted
        elif (isinstance(node, ast.ImportFrom)
              and 'atlas' in (node.module or '')):
            for alias in node.names:
                if alias.name in DEAD_SYMBOLS:
                    found.append('%s:%d: from %s import %s'
                                 % (rel, node.lineno, node.module, alias.name))
    return found


def load_package():
    spec = importlib.util.spec_from_file_location('teddyboy_package',
                                                  PACKAGE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def main():
    fails = []

    def check(cond, ok_msg, fail_msg):
        if cond:
            print('OK  ' + ok_msg)
        else:
            fails.append(fail_msg)

    # ---- 1. live atlas files exist and render ----------------------------
    names = atlas_json_names()
    check(bool(names), 'game/atlas.py declares %d JSON atlas file(s)'
          % len(names), 'could not find any *.json literal in game/atlas.py')
    missing, unparsable = [], []
    for name in names:
        path = os.path.join(atlas.ASSETS, name)
        if not os.path.isfile(path):
            missing.append(name)
            continue
        try:
            with open(path, encoding='utf-8') as f:
                json.load(f)
        except (OSError, ValueError) as e:
            unparsable.append('%s (%s)' % (name, e))
    check(not missing, 'every atlas JSON exists in assets/ (%d files)'
          % len(names), 'missing atlas file(s): %s' % missing)
    check(not unparsable, 'every atlas JSON parses',
          'bad JSON: %s' % unparsable)

    bg_pal, spr_pal = atlas.gameplay_palette()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter('always')
        surfaces = {
            'bg tile': atlas.bg_tile(0x100 + ord('A'), bg_pal),
            'walk pattern': atlas.sprite_pattern(21, spr_pal),
            'death pattern': atlas.death_pattern(21, spr_pal),
            'glyph': atlas.glyph('A', bg_pal),
        }
    fell_back = [str(w.message) for w in caught]
    check(not fell_back, 'atlas renders bg/walk/death/glyph art with no '
          'blank-surface fallback', 'atlas fell back to blank art: %s'
          % fell_back[:3])
    check(all(s.get_size() == (atlas.TILE, atlas.TILE)
              for s in surfaces.values()),
          'rendered tiles are %dx%d' % (atlas.TILE, atlas.TILE),
          'unexpected tile size: %s'
          % {k: v.get_size() for k, v in surfaces.items()})
    check(bool(atlas.levels()) and bool(atlas.rom_data())
          and bool(atlas.palettes_data().get('states')),
          'levels/rom_data/palettes load', 'level/rom/palette data is empty')

    # ---- 2. no code references the removed sprites/ + loader -------------
    scanned = list(python_files())
    offenders = [hit for path in scanned for hit in dead_references(path)]
    check(not offenders, 'no code references assets/sprites or the removed '
          'atlas.extracted/_png_cache/SPRITES_DIR loader (%d files scanned)'
          % len(scanned), 'dead asset references left: %s' % offenders[:5])
    check(not hasattr(atlas, 'extracted')
          and not hasattr(atlas, '_png_cache')
          and not hasattr(atlas, 'SPRITES_DIR'),
          'game/atlas.py no longer exposes extracted()/_png_cache/SPRITES_DIR',
          'game/atlas.py still defines the dead PNG loader')
    check(not os.path.exists(os.path.join(atlas.ASSETS, 'sprites')),
          'assets/sprites/ is gone from the working tree',
          'assets/sprites/ still exists')

    # ---- 3. packaging ships the live assets, not the dead ones -----------
    pkg = load_package()
    check('assets/sprites/' not in pkg.REQUIRED_DIRS,
          'tools/package.py no longer requires assets/sprites/',
          'assets/sprites/ is still a required directory')
    dead = ['assets/sprites/player_27_28_29_30_31_32.png',
            'assets/sprites/player_33_34_35_36_37_38.png']
    check(not [p for p in dead if pkg.should_include(p)],
          'packaging rules reject assets/sprites/*.png',
          'packaging would ship dead sprite PNGs')

    files, source = pkg.collect(BASE)
    shipped = set(files)
    leaked = sorted(f for f in shipped if f.startswith('assets/sprites/'))
    check(not leaked, 'packaged manifest (%d files, %s listing) has no '
          'assets/sprites/' % (len(shipped), source),
          'dead files in the manifest: %s' % leaked)
    live = ['assets/' + n for n in names] + list(EXTRA_LIVE_ASSETS)
    absent = [p for p in live if p not in shipped]
    check(not absent, 'packaged manifest keeps every live atlas file',
          'live assets missing from the manifest: %s' % absent)

    print()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL ASSET-INTEGRITY CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
