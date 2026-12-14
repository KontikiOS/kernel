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
import inputs  # noqa: E402
import patchset  # noqa: E402

TIER = os.environ.get('KBUILD_TEST_TIER', 'full')
CACHE = inputs.REPO / 'build' / 'cache'
PRISTINE = CACHE / 'linux-6.12'
ALLPATCH = CACHE / 'linux-6.12-allpatches'
DTC_OUT = CACHE / 'dtc-out'


def needs_inputs(obj):
    """Class/function decorator: mandatory unless the static tier was requested explicitly."""
    if TIER == 'static':
        return unittest.skip('tier-static: needs pinned inputs (linux tarball, LLVM toolchain)')(obj)
    return obj


class _lock:
    def __enter__(self):
        CACHE.mkdir(parents=True, exist_ok=True)
        self.f = open(CACHE / '.lock', 'w')
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        self.f.close()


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
    with _lock():
        if not (PRISTINE / 'Makefile').is_file():
            _extract(PRISTINE)
    return PRISTINE


def allpatches():
    """Pristine tree with every patch group applied (superset, used to compile any profile DTS)."""
    with _lock():
        if not (ALLPATCH / '.patched').is_file():
            if not (PRISTINE / 'Makefile').is_file():
                _extract(PRISTINE)
            shutil.rmtree(ALLPATCH, ignore_errors=True)
            shutil.copytree(PRISTINE, ALLPATCH, symlinks=True)
            groups = {g for p in patchset.load()['patches'] for g in p['groups']}
            with open(CACHE / 'allpatches.log', 'w') as log:
                patchset.apply(ALLPATCH, sorted(groups), log)
            (ALLPATCH / '.patched').write_text('ok\n')
    return ALLPATCH


def dtc():
    """dtc built from the pinned tree (same binary the real build uses)."""
    with _lock():
        exe = DTC_OUT / 'scripts/dtc/dtc'
        if not exe.is_file():
            if not (PRISTINE / 'Makefile').is_file():
                _extract(PRISTINE)
            DTC_OUT.mkdir(parents=True, exist_ok=True)
            tc = inp().toolchain
            args = ['make', f'-C{PRISTINE}', f'O={DTC_OUT}', 'ARCH=arm64', 'LLVM=1', f'-j{os.cpu_count()}']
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
