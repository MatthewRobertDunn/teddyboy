#!/usr/bin/env python3
"""Tests for tools/package.py (the Makefile's packaging helper).

Checks the zip layout rules (repo-relative paths, playable source + assets +
docs included, caches/traces/other zips excluded), archive self-validation,
reproducible output and the cache-cleanup mode.

Everything is built in throw-away temp directories: the repository is never
modified and the real ../teddyboy_final.zip is never touched.

Usage:  python3 tools/test_package.py
"""
import importlib.util
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PACKAGE_PY = os.path.join(BASE, 'tools', 'package.py')


def load_helper():
    spec = importlib.util.spec_from_file_location('teddyboy_package', PACKAGE_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def run(*args, root=None):
    cmd = [sys.executable, PACKAGE_PY] + list(args)
    if root:
        cmd += ['--root', root]
    return subprocess.run(cmd, cwd=BASE, capture_output=True, text=True,
                          timeout=300)


def main():
    pkg = load_helper()
    fails = []

    def check(cond, ok_msg, fail_msg):
        if cond:
            print('OK  ' + ok_msg)
        else:
            fails.append(fail_msg)

    # ---- 1. inclusion rules (pure functions) -----------------------------
    keep = [
        'main.py', 'game/player.py', 'assets/levels.json',
        'assets/bg_patterns.json', 'assets/bg_patterns_bonus.json',
        'assets/audio/songs/music_game.ogg', 'tools/package.py',
        'tools/reference/title_rom.png',
        'tools/replay.py', 'README.md', 'DESIGN.md', 'VERIFICATION.md',
        'audio/FIX_NOTES.md', '.gitignore', 'Makefile', 'run.sh',
        'verification/play_vs_emulator.png',
    ]
    drop = [
        '.git/HEAD', '.git/config',
        'game/__pycache__/player.cpython-313.pyc',
        '__pycache__/main.cpython-313.pyc',
        'game/player.pyc', 'game/player.pyo',
        '.pytest_cache/v/cache/nodeids',
        'build/lib/main.py', 'dist/teddyboy.zip',
        'trace.json', 'out/trace.json', 'verification/compare_summary.json',
        'verification/trace.json', 'jump_trace.csv', 'teddyboy_final.zip',
        'capture_000.png', '.DS_Store', 'decode.wav',
        'assets/sprites/player_27_28_29_30_31_32.png',
    ]
    bad_keep = [r for r in keep if not pkg.should_include(r)]
    bad_drop = [r for r in drop if pkg.should_include(r)]
    check(not bad_keep, 'include rules keep source/assets/docs (%d paths)'
          % len(keep), 'include rules rejected %s' % bad_keep)
    check(not bad_drop, 'exclude rules drop .git/caches/traces/zips/dead '
          'assets (%d paths)'
          % len(drop), 'exclude rules let through %s' % bad_drop)
    check(not pkg.should_include('teddyboy_final.zip',
                                 output_rel='teddyboy_final.zip'),
          'the output zip is never packaged into itself',
          'output zip would package itself')

    # ---- 2. --list -------------------------------------------------------
    res = run('--list')
    listed = [ln.strip() for ln in res.stdout.splitlines() if ln.strip()]
    names = listed[:-1]                     # last line is the summary
    check(res.returncode == 0, '--list exits 0', '--list failed: %s' % res.stderr)
    check('main.py' in names and 'game/player.py' in names
          and 'assets/levels.json' in names and 'tools/replay.py' in names
          and 'README.md' in names,
          '--list shows the playable source, assets and docs',
          '--list is missing required entries')
    check('Makefile' in names, '--list shows the Makefile',
          '--list does not show the Makefile')
    check(all('/' not in n or not n.startswith('/') for n in names)
          and not any('..' in n for n in names),
          '--list paths are repo-relative', '--list has non-relative paths')
    check(not [n for n in names if 'pycache' in n or n.endswith('.pyc')
               or n.endswith('.zip') or '.git/' in n
               or n.startswith('verification/') and n.endswith('.json')],
          '--list contains no caches, zips or generated verification output',
          '--list contains excluded files')

    # ---- 3. build + archive contents -------------------------------------
    tmp = tempfile.mkdtemp(prefix='teddyboy-pkgtest-')
    try:
        out1 = os.path.join(tmp, 'a.zip')
        out2 = os.path.join(tmp, 'b.zip')
        res = run('-o', out1)
        check(res.returncode == 0 and os.path.isfile(out1),
              'build writes %s' % os.path.basename(out1),
              'build failed: %s' % (res.stderr or res.stdout))
        check('zip OK' in res.stdout, 'build self-validates the archive',
              'build printed no self-check')
        with zipfile.ZipFile(out1) as zf:
            entries = zf.namelist()
            check(zf.testzip() is None, 'archive is intact (%d entries)'
                  % len(entries), 'archive is corrupt')
        check(len(entries) >= 50, 'archive holds the full source tree',
              'archive looks too small (%d entries)' % len(entries))
        missing = [r for r in pkg.REQUIRED_FILES if r not in set(entries)]
        check(not missing, 'all required source/assets/docs are present',
              'missing from archive: %s' % missing)
        dirs = [d for d in pkg.REQUIRED_DIRS
                if not any(e.startswith(d) for e in entries)]
        check(not dirs, 'all required directories are present',
              'missing directories: %s' % dirs)
        forbidden = [e for e in entries
                     if not pkg.should_include(e)]
        check(not forbidden, 'no caches/traces/zips inside the archive',
              'excluded entries inside archive: %s' % forbidden[:5])
        check(all(not e.startswith('/') and '\\' not in e and '..' not in e
                  for e in entries),
              'archive paths are repo-relative',
              'archive holds absolute or parent-relative paths')

        # ---- 4. reproducible output --------------------------------------
        run('-o', out2)
        with open(out1, 'rb') as f:
            a = f.read()
        with open(out2, 'rb') as f:
            b = f.read()
        check(a == b, 'two builds are byte-identical (reproducible zip)',
              'builds differ between runs')

        # ---- 5. --check on good / broken archives ------------------------
        res = run('--check', out1)
        check(res.returncode == 0 and 'zip OK' in res.stdout,
              '--check accepts a good archive',
              '--check rejected a good archive: %s' % res.stderr)
        broken = os.path.join(tmp, 'broken.zip')
        with zipfile.ZipFile(broken, 'w') as zf:
            zf.writestr('README.md', 'not the game')
        res = run('--check', broken)
        check(res.returncode == 1 and 'missing required file' in res.stderr,
              '--check rejects an archive without the game',
              '--check accepted an archive missing the game')

        # ---- 6. incomplete tree is refused -------------------------------
        stub = os.path.join(tmp, 'stub')
        os.makedirs(os.path.join(stub, 'game'))
        with open(os.path.join(stub, 'main.py'), 'w') as f:
            f.write('')
        with open(os.path.join(stub, 'game', 'player.py'), 'w') as f:
            f.write('')
        res = run('-o', os.path.join(tmp, 'stub.zip'), root=stub)
        check(res.returncode == 1 and 'missing' in res.stderr,
              'build refuses an incomplete tree instead of shipping a stub',
              'build packaged an incomplete tree')

        # ---- 7. --clean removes only caches/build output ------------------
        cache = os.path.join(stub, 'game', '__pycache__')
        os.makedirs(cache)
        with open(os.path.join(cache, 'player.cpython-313.pyc'), 'wb') as f:
            f.write(b'\x00' * 32)
        os.makedirs(os.path.join(stub, 'build', 'lib'))
        with open(os.path.join(stub, 'build', 'lib', 'junk.py'), 'w') as f:
            f.write('junk')
        with open(os.path.join(stub, 'game', 'stale.pyc'), 'wb') as f:
            f.write(b'\x00' * 8)

        res = run('--clean', '--dry-run', root=stub)
        check(res.returncode == 0 and 'would remove' in res.stdout,
              '--clean --dry-run lists what it would delete',
              '--clean --dry-run failed: %s' % res.stderr)
        check(os.path.isdir(cache) and os.path.isdir(
            os.path.join(stub, 'build')),
              '--clean --dry-run deletes nothing',
              '--clean --dry-run deleted files')

        res = run('--clean', root=stub)
        check(res.returncode == 0
              and not os.path.exists(cache)
              and not os.path.exists(os.path.join(stub, 'build'))
              and not os.path.exists(os.path.join(stub, 'game', 'stale.pyc')),
              '--clean removes __pycache__/, build/ and *.pyc',
              '--clean left caches behind: %s' % res.stderr)
        check(os.path.isfile(os.path.join(stub, 'game', 'player.py'))
              and os.path.isfile(os.path.join(stub, 'main.py')),
              '--clean keeps the source files',
              '--clean deleted source files')
        res = run('--clean', '--dry-run', root=stub)
        check(res.returncode == 0 and '0 cache/build item' in res.stdout,
              '--clean is idempotent (nothing left to remove)',
              '--clean still finds caches: %s' % res.stdout.strip())
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if fails:
        for f in fails:
            print('FAIL:', f)
        return 1
    print('ALL PACKAGING CHECKS PASSED')
    return 0


if __name__ == '__main__':
    sys.exit(main())
