# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Shared test support. A test that needs a pinned input FAILS when it is absent.

The only way to not run such a test is KBUILD_TEST_TIER=static, which marks it
skipped with a `tier-static:` reason that tools/run_offline_tests.py prints
loudly and refuses to accept in the default `full` tier."""
import fcntl
import os
import shutil
import subprocess
import sys
import tarfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cache as cachemod  # noqa: E402
import inputs  # noqa: E402
import patchset  # noqa: E402
import sched  # noqa: E402

TIER = os.environ.get('KBUILD_TEST_TIER', 'full')
CACHE = inputs.REPO / 'build' / 'cache'
PRISTINE = CACHE / 'linux-6.12'
DTC_OUT = CACHE / 'dtc-out'


def needs_inputs(obj):
    """Class/function decorator: mandatory unless the static tier was requested explicitly."""
    if TIER == 'static':
        return unittest.skip('tier-static: needs pinned inputs (linux tarball, LLVM toolchain)')(obj)
    return obj


class _lock:
    """Reentrant per-process flock: nested acquisition (dtc -> pristine) must not
    deadlock on itself; depth is tracked and only the outermost exit unlocks."""

    _fd = None
    _depth = 0

    def __enter__(self):
        if _lock._depth == 0:
            CACHE.mkdir(parents=True, exist_ok=True)
            _lock._fd = open(CACHE / '.lock', 'w')
            fcntl.flock(_lock._fd, fcntl.LOCK_EX)
        _lock._depth += 1
        return self

    def __exit__(self, *a):
        _lock._depth -= 1
        if _lock._depth == 0:
            _lock._fd.close()
            _lock._fd = None
        return False


_inp = None


def inp():
    global _inp
    if _inp is None:
        _inp = inputs.Inputs(need=('linux', 'toolchain'))
    return _inp


def _extract(dest):
    tmp = dest.with_name(dest.name + '.tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    with tarfile.open(inp().linux) as t:
        t.extractall(tmp, filter='data') if sys.version_info >= (3, 12) else t.extractall(tmp)
    (tmp / 'linux-6.12').rename(dest)
    tmp.rmdir()


def pristine():
    # Shared immutable pristine tree (tarball-keyed) when cache is enabled;
    # falls back to the legacy per-repo extract otherwise (reason printed).
    if cachemod.enabled() and os.environ.get('KONTIKI_NO_SHARED_SRC') != '1':
        try:
            return cachemod.pristine_src(inp().linux, inp().pins)
        except Exception as e:  # noqa: BLE001 - fallback must stay visible
            print(f'warning: shared pristine failed ({e}); using per-repo extract', file=sys.stderr)
    with _lock():
        if not (PRISTINE / 'Makefile').is_file():
            _extract(PRISTINE)
    return PRISTINE


def _make_writable(tree):
    for p in tree.rglob('*'):
        try:
            p.chmod(0o755 if p.is_dir() else 0o644)
        except OSError:
            pass


def patched_tree(groups):
    """Tree with exactly the patches selected by `groups` applied.

    Profile-aware (replaces the old all-groups superset, which cannot represent
    mutually exclusive patch chains): identical patch sets share one tree,
    exclusive groups get separate trees. With the build cache enabled this is
    the same content-addressed tree the real build uses; otherwise a per-repo
    copy keyed by (tarball, ordered patch hashes)."""
    if cachemod.enabled() and os.environ.get('KONTIKI_NO_SHARED_SRC') != '1':
        try:
            return cachemod.shared_src(inp().linux, inp().pins, groups, None)[0]
        except Exception as e:  # noqa: BLE001 - fallback must stay visible
            print(f'warning: shared patched tree failed ({e}); using per-repo copy', file=sys.stderr)
    selected = [(p['file'], p['sha256']) for p in patchset.select(groups)]
    key = cachemod.key_for({'tarball_sha256': inp().pins['linux']['sha256'],
                            'patches': [list(x) for x in selected]})
    tree = CACHE / f'linux-6.12-patches-{key}'
    with _lock():
        marker = tree / '.patched'
        if marker.is_file() and marker.read_text().strip() == key:
            return tree
        src = pristine()
        shutil.rmtree(tree, ignore_errors=True)
        shutil.copytree(src, tree, symlinks=True)
        _make_writable(tree)  # shared src is read-only; patching needs write
        with open(CACHE / f'{tree.name}.log', 'w') as log:
            patchset.apply(tree, groups, log)
        marker.write_text(key + '\n')
    return tree


def dtc():
    """dtc built from the pinned tree (same binary the real build uses).
    Runs under the global build budget (was: unbounded -j8, bypassing the cap)."""
    with _lock():
        exe = DTC_OUT / 'scripts/dtc/dtc'
        if not exe.is_file():
            src = pristine()
            DTC_OUT.mkdir(parents=True, exist_ok=True)
            tc = inp().toolchain
            with sched.acquire(2) as slot:
                args = ['make', f'-C{src}', f'O={DTC_OUT}', 'ARCH=arm64', 'LLVM=1',
                        f'-j{slot.jobs}', f'CC={tc.make_cc()}']
                for target in ('allnoconfig', 'scripts_dtc'):
                    r = subprocess.run(args + [target], env=tc.env, capture_output=True, text=True)
                    if r.returncode:
                        raise RuntimeError(f'building dtc failed:\n{r.stdout[-2000:]}{r.stderr[-2000:]}')
    return exe


def compile_dts(dts, tree, extra_include=(), outdir=None):
    """Preprocess + dtc a DTS against `tree`; returns the DTB path."""
    tc = inp().toolchain
    inc = [f'-I{tree}/arch/arm64/boot/dts/qcom', f'-I{tree}/include'] + [f'-I{i}' for i in extra_include]
    pre = tc.run([tc.bin('clang'), '-E', '-nostdinc', '-undef', '-D__DTS__', '-x', 'assembler-with-cpp', *inc, dts],
                 capture_output=True, text=True)
    if pre.returncode:
        raise RuntimeError(pre.stderr)
    out = Path(outdir) / (Path(dts).stem + '.dtb')
    r = subprocess.run([str(dtc()), '-I', 'dts', '-O', 'dtb', '-o', str(out), '-'], input=pre.stdout,
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr)
    return out
