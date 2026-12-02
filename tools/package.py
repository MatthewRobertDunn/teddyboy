#!/usr/bin/env python3
"""Teddy Boy - Modern Edition: portable packaging + cache-cleanup helper.

Builds the shippable source zip using only the Python standard library (no
system ``zip`` binary, no third-party modules), so it works on Linux, macOS and
Windows and can be called directly with ``python tools/package.py`` when
``make`` is not installed (see the Makefile for the same targets).

Layout inside the archive: every path is relative to the repository root, e.g.::

    main.py, config.py, input.py, game/player.py, scenes/play.py,
    assets/levels.json, assets/audio/songs/music_game.ogg, tools/replay.py,
    README.md, DESIGN.md, VERIFICATION.md, Makefile

so the archive extracts into one directory tree and ``python3 main.py`` (or
``python3 tools/package.py``) works straight from the extracted folder.

Included
    the playable source (main.py, config.py, input.py, run.sh, game/, scenes/),
    assets/ (levels, bg/sprite pattern atlases - including the per-screen
    background banks bg_patterns.json / bg_patterns_bonus.json - the enemy
    sprite atlas pair enemy_sprite_atlas.png / enemy_sprite_banks.json,
    glyphs, palettes, music, SFX),
    audio/ (PSG docs),
    tools/ (replay, comparisons, tests, this helper), the existing project
    docs (README.md, DESIGN.md, VERIFICATION.md, audio/FIX_NOTES.md,
    verification/play_vs_emulator.png), requirements.txt and the build files
    (.gitignore, Makefile).

Excluded
    .git/ (and other VCS dirs), __pycache__/, *.pyc / *.pyo, .pytest_cache/ and
    the other tool caches, build/ and dist/ output, temporary captures/traces
    (verification/ except the committed comparison screenshot, *trace*.json,
    *_trace.csv, *.wav), other *.zip archives and the output zip itself, plus
    the obsolete ``assets/sprites/`` PNG crops (DEAD_PREFIXES: dead art that
    nothing loads any more, so stray copies are never shipped).

Usage
    python3 tools/package.py                    # -> ../teddyboy_final.zip
    python3 tools/package.py -o /tmp/tb.zip     # explicit output
    python3 tools/package.py --list             # dry run: show the file list
    python3 tools/package.py --check            # validate an existing zip
    python3 tools/package.py --clean            # delete caches/build output
    python3 tools/package.py --clean --dry-run  # show what clean would delete

Exit status is 0 on success, 1 on error (missing required file, bad zip, ...).
"""
import argparse
import fnmatch
import os
import shutil
import subprocess
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# Default output: one level above the repo, i.e. /workspace/teddyboy_final.zip
# for /workspace/teddyboy-build.  Relative -o paths are resolved against ROOT.
DEFAULT_OUTPUT = os.path.join(os.pardir, 'teddyboy_final.zip')

# A zip that lacks any of these is not shippable (checked after every build).
REQUIRED_FILES = (
    'main.py',
    'config.py',
    'input.py',
    'run.sh',
    'requirements.txt',
    'README.md',
    'DESIGN.md',
    'VERIFICATION.md',
    'assets/levels.json',
    # both live background pattern datasets: the ROM's boot pattern set (the
    # title logo lives at tiles 352-380) and the bonus-round reload of the
    # same tile numbers (the item icons) - see game/atlas.py BG_BANK_*
    'assets/bg_patterns.json',
    'assets/bg_patterns_bonus.json',
    # the sprite atlas (player/timer art) and the de-duplicated enemy pair:
    # every unique enemy 8x8 tile once (indexed PNG) + the per-round
    # VRAM bank / RAM script manifest that maps rounds onto it
    'assets/sprite_patterns.json',
    'assets/enemy_sprite_banks.json',
    'assets/enemy_sprite_atlas.png',
    'assets/glyphs.json',
    'assets/palettes.json',
    'assets/rom_data.json',
    'assets/audio/audio_map.json',
    'game/constants.py',
    'game/player.py',
    'game/audio.py',
    'scenes/play.py',
    'tools/replay.py',
    'tools/verify_audio.py',
)
REQUIRED_DIRS = (
    'assets/',
    'assets/audio/',
    'audio/',
    'game/',
    'scenes/',
    'tools/',
)

# Repo-relative path prefixes that must never be packaged: dead assets that no
# runtime/test code loads (the corrupt pre-rendered sprite crops).  Kept as a
# rule so a stray copy in a working tree cannot slip into a release.
DEAD_PREFIXES = ('assets/sprites/',)

# Directory names skipped at any depth.
SKIP_DIRS = {
    '.git', '.hg', '.svn', '__pycache__', '.pytest_cache', '.mypy_cache',
    '.ruff_cache', '.hypothesis', '.tox', '.nox', '.venv', 'venv', 'env',
    '.eggs', '.idea', '.vscode', '.cache', 'node_modules', 'build', 'dist',
    'htmlcov', '.pytest_tmp',
}
# File suffixes never packaged.
SKIP_SUFFIXES = (
    '.pyc', '.pyo', '.pyd', '.zip', '.tmp', '.part', '.swp', '.orig', '.rej',
    '.bak', '.log', '.coverage', '.wav',
)
# Filename globs never packaged (temporary captures / traces).
SKIP_GLOBS = (
    '*.pyc', '*.pyo', '*.zip', '*.part-*', '*.wav',
    'trace*.json', '*trace*.json', '*trace*.csv', '*_trace.csv',
    'capture*.png', 'capture*.json',
)
# verification/ holds generated replay output; keep only the committed docs.
VERIFICATION_KEEP = ('verification/play_vs_emulator.png',)

# Fixed timestamp -> byte-for-byte reproducible archives.
FIXED_DATE_TIME = (1980, 1, 1, 0, 0, 0)
COMPRESS_LEVEL = 6

CLEAN_DIRS = {
    '__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache',
    '.pytest_tmp', '.hypothesis', '.tox', '.nox', '.eggs', 'build', 'dist',
    'htmlcov', '.cache',
}
CLEAN_DIR_SUFFIXES = ('.egg-info',)
CLEAN_FILE_SUFFIXES = ('.pyc', '.pyo')
CLEAN_FILE_NAMES = ('.coverage',)


# --------------------------------------------------------------------- rules
def should_include(rel, extra_excludes=(), output_rel=None):
    """True if the repo-relative path `rel` belongs in the archive."""
    rel = rel.replace(os.sep, '/')
    if not rel or rel == '.':
        return False
    if output_rel and rel == output_rel:
        return False                      # never package the zip itself
    parts = rel.split('/')
    name = parts[-1]
    for part in parts[:-1]:
        if part in SKIP_DIRS or part.endswith(CLEAN_DIR_SUFFIXES):
            return False
    if rel.startswith(DEAD_PREFIXES):
        return False                      # dead/corrupt art, nothing loads it
    if parts[0] == 'verification':
        return rel in VERIFICATION_KEEP or name.lower().endswith('.md')
    if name.startswith('.') and name not in ('.gitignore',):
        return False                      # .DS_Store, editor droppings, ...
    if name.lower().endswith(SKIP_SUFFIXES):
        return False
    patterns = SKIP_GLOBS + tuple(extra_excludes)
    for pat in patterns:
        if fnmatch.fnmatch(name.lower(), pat.lower()):
            return False
    return True


def git_files(root):
    """Tracked + untracked-but-not-ignored files, or None outside git."""
    try:
        proc = subprocess.run(
            ['git', 'ls-files', '-z', '-co', '--exclude-standard'],
            cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    names = [n for n in proc.stdout.decode('utf-8', 'replace').split('\0') if n]
    return names or None


def walk_files(root):
    """Filesystem walk fallback (no git: e.g. inside an extracted zip)."""
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in SKIP_DIRS and not d.endswith(CLEAN_DIR_SUFFIXES)
        )
        rel_dir = os.path.relpath(dirpath, root)
        for name in sorted(filenames):
            rel = name if rel_dir == '.' else os.path.join(rel_dir, name)
            out.append(rel.replace(os.sep, '/'))
    return out


def collect(root, extra_excludes=(), output_rel=None):
    """Sorted list of repo-relative paths to package."""
    names = git_files(root)
    source = 'git'
    if not names:
        names = walk_files(root)
        source = 'walk'
    files = set()
    for rel in names:
        rel = rel.replace(os.sep, '/')
        if not should_include(rel, extra_excludes, output_rel):
            continue
        if os.path.isfile(os.path.join(root, *rel.split('/'))):
            files.add(rel)
    return sorted(files), source


# --------------------------------------------------------------------- build
def resolve_output(root, output):
    path = output if os.path.isabs(output) else os.path.join(root, output)
    return os.path.normpath(os.path.abspath(path))


def output_rel_to_root(root, output_abs):
    """Repo-relative form of the output path, or None if it is outside."""
    try:
        rel = os.path.relpath(output_abs, root)
    except ValueError:                    # different drive on Windows
        return None
    if rel.startswith(os.pardir):
        return None
    return rel.replace(os.sep, '/')


def build_zip(root, files, output_abs):
    out_dir = os.path.dirname(output_abs) or '.'
    os.makedirs(out_dir, exist_ok=True)
    tmp = output_abs + '.part-%d' % os.getpid()
    try:
        with zipfile.ZipFile(tmp, 'w') as zf:
            for rel in files:
                src = os.path.join(root, *rel.split('/'))
                st = os.stat(src)
                info = zipfile.ZipInfo(rel, date_time=FIXED_DATE_TIME)
                info.compress_type = zipfile.ZIP_DEFLATED
                mode = 0o755 if st.st_mode & 0o111 else 0o644
                info.external_attr = (0o100000 | mode) << 16
                info.create_system = 3
                with open(src, 'rb') as f:
                    data = f.read()
                zf.writestr(info, data, compress_type=zipfile.ZIP_DEFLATED,
                            compresslevel=COMPRESS_LEVEL)
        os.replace(tmp, output_abs)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def check_zip(path, extra_excludes=(), output_rel=None):
    """Return a list of problems with `path` (empty list == good archive)."""
    if not os.path.isfile(path):
        return ['no such file: %s' % path]
    if not zipfile.is_zipfile(path):
        return ['not a zip archive: %s' % path]
    problems = []
    with zipfile.ZipFile(path) as zf:
        names = zf.namelist()
        if zf.testzip() is not None:
            problems.append('corrupt member in archive')
    if len(names) != len(set(names)):
        problems.append('duplicate entries in archive')
    for name in names:
        if name.startswith('/') or '\\' in name or '..' in name.split('/'):
            problems.append('bad path in archive: %s' % name)
        elif not should_include(name, extra_excludes, output_rel):
            problems.append('excluded file in archive: %s' % name)
    present = set(names)
    for req in REQUIRED_FILES:
        if req not in present:
            problems.append('missing required file: %s' % req)
    for req_dir in REQUIRED_DIRS:
        if not any(n.startswith(req_dir) for n in names):
            problems.append('missing required directory: %s' % req_dir)
    return problems


# --------------------------------------------------------------------- clean
def _tree_bytes(path):
    total = 0
    for dirpath, _dirnames, filenames in os.walk(path):
        for name in filenames:
            try:
                total += os.path.getsize(os.path.join(dirpath, name))
            except OSError:
                pass
    return total


def clean(root, dry_run=False, verbose=False):
    """Delete Python caches and build output under `root`; returns (n, bytes)."""
    removed, freed = 0, 0
    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = os.path.relpath(dirpath, root)
        if rel_dir == '.':
            rel_dir = ''
        keep = []
        for d in sorted(dirnames):
            if d in ('.git', '.hg', '.svn'):
                continue                  # never touch repository metadata
            if d in CLEAN_DIRS or d.endswith(CLEAN_DIR_SUFFIXES):
                target = os.path.join(dirpath, d)
                rel = os.path.join(rel_dir, d).replace(os.sep, '/')
                size = _tree_bytes(target)
                removed += 1
                freed += size
                if verbose or dry_run:
                    print('%s %s/' % ('would remove' if dry_run else 'remove',
                                      rel))
                if not dry_run:
                    shutil.rmtree(target, ignore_errors=True)
            else:
                keep.append(d)
        dirnames[:] = keep
        for name in sorted(filenames):
            if name.endswith(CLEAN_FILE_SUFFIXES) or name in CLEAN_FILE_NAMES:
                target = os.path.join(dirpath, name)
                rel = os.path.join(rel_dir, name).replace(os.sep, '/')
                try:
                    size = os.path.getsize(target)
                except OSError:
                    size = 0
                removed += 1
                freed += size
                if verbose or dry_run:
                    print('%s %s' % ('would remove' if dry_run else 'remove',
                                     rel))
                if not dry_run:
                    try:
                        os.remove(target)
                    except OSError:
                        pass
    return removed, freed


# ---------------------------------------------------------------------- main
def human(nbytes):
    for unit in ('B', 'KiB', 'MiB', 'GiB'):
        if nbytes < 1024 or unit == 'GiB':
            return ('%.0f %s' % (nbytes, unit) if unit == 'B'
                    else '%.1f %s' % (nbytes, unit))
        nbytes /= 1024.0
    return '%.1f GiB' % nbytes


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog='package.py',
        description='Package the Teddy Boy source tree into a zip '
                    '(Python stdlib only; no system zip binary needed).',
        epilog='Inside the archive every path is relative to the repo root, '
               'so it extracts into a single tree that runs with '
               '"python3 main.py". Relative -o/--output paths are resolved '
               'against the repository root, not the current directory.',
    )
    ap.add_argument('output_pos', nargs='?', metavar='OUTPUT',
                    help='zip path (same as -o/--output)')
    ap.add_argument('-o', '--output', metavar='PATH',
                    help='zip path to write (default: ../teddyboy_final.zip)')
    ap.add_argument('-r', '--root', metavar='DIR',
                    help='repository root to package (default: this repo)')
    ap.add_argument('--list', action='store_true',
                    help='print the files that would be packaged; write nothing')
    ap.add_argument('--check', nargs='?', const='', metavar='ZIP',
                    help='validate an existing zip (default: the output path)')
    ap.add_argument('--clean', action='store_true',
                    help='delete __pycache__/, *.pyc, .pytest_cache/, '
                         'build/, dist/ ... (never the zip or .git)')
    ap.add_argument('--clean-zip', action='store_true',
                    help='delete the output zip as well')
    ap.add_argument('--dry-run', action='store_true',
                    help='with --clean/--clean-zip: only list what would go')
    ap.add_argument('-x', '--exclude', action='append', default=[],
                    metavar='GLOB', help='extra filename glob to exclude '
                                         '(repeatable)')
    ap.add_argument('-v', '--verbose', action='store_true',
                    help='list every packaged/removed file')
    ap.add_argument('-q', '--quiet', action='store_true',
                    help='only print errors')
    args = ap.parse_args(argv)

    root = os.path.normpath(os.path.abspath(args.root or ROOT))
    if not os.path.isdir(root):
        print('error: no such directory: %s' % root, file=sys.stderr)
        return 1
    if not os.path.isfile(os.path.join(root, 'main.py')):
        print('error: %s does not look like the Teddy Boy repo '
              '(no main.py)' % root, file=sys.stderr)
        return 1

    output_arg = args.output or args.output_pos or DEFAULT_OUTPUT
    output_abs = resolve_output(root, output_arg)
    output_rel = output_rel_to_root(root, output_abs)
    say = (lambda *a, **k: None) if args.quiet else print

    # ---- cleanup modes ---------------------------------------------------
    if args.clean or args.clean_zip:
        if args.clean:
            n, freed = clean(root, dry_run=args.dry_run, verbose=args.verbose)
            say('%s: %d cache/build item(s), %s' % (
                'clean (dry run)' if args.dry_run else 'clean',
                n, human(freed)))
        if args.clean_zip:
            if os.path.isfile(output_abs):
                say('%s %s' % ('would remove' if args.dry_run else 'remove',
                               output_abs))
                if not args.dry_run:
                    os.remove(output_abs)
            else:
                say('clean: no zip at %s' % output_abs)
        return 0

    # ---- check an existing archive --------------------------------------
    if args.check is not None:
        target = resolve_output(root, args.check) if args.check else output_abs
        problems = check_zip(target, args.exclude,
                             output_rel_to_root(root, target))
        if problems:
            print('FAILED: %s' % target, file=sys.stderr)
            for p in problems:
                print('  - %s' % p, file=sys.stderr)
            return 1
        with zipfile.ZipFile(target) as zf:
            names = zf.namelist()
        say('zip OK: %s (%d entries, %s)' % (
            target, len(names), human(os.path.getsize(target))))
        return 0

    # ---- list only -------------------------------------------------------
    files, source = collect(root, args.exclude, output_rel)
    total = sum(os.path.getsize(os.path.join(root, *f.split('/')))
                for f in files)
    if args.list:
        for rel in files:
            print(rel)
        say('%d files, %s (from %s listing; nothing written)' % (
            len(files), human(total), source))
        return 0

    # ---- build -----------------------------------------------------------
    if not files:
        print('error: nothing to package in %s' % root, file=sys.stderr)
        return 1
    missing = [r for r in REQUIRED_FILES if r not in set(files)]
    if missing:
        print('error: refusing to build an incomplete archive; missing:',
              file=sys.stderr)
        for m in missing:
            print('  - %s' % m, file=sys.stderr)
        return 1
    if args.verbose:
        for rel in files:
            print('  add %s' % rel)
    build_zip(root, files, output_abs)
    problems = check_zip(output_abs, args.exclude, output_rel)
    if problems:
        print('error: the archive failed self-check: %s' % output_abs,
              file=sys.stderr)
        for p in problems:
            print('  - %s' % p, file=sys.stderr)
        return 1
    zsize = os.path.getsize(output_abs)
    say('packaged %d files (%s) -> %s (%s, deflated, %s listing)' % (
        len(files), human(total), output_abs, human(zsize), source))
    say('zip OK: required source/assets/docs present, no caches or traces')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
