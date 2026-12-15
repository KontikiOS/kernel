#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Independent final-v2 audit regression tests (kbuild/Muse).

These tests encode the desired invariants for findings in
KERNEL_AUDIT_FINDINGS.md (B1/B2/B3/B4/B8). They are RED on the audited
candidate (production code is intentionally left unchanged until owner
review); each failure names the finding it guards.
"""
import hashlib
import os
import subprocess
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import cache  # noqa: E402
import checks  # noqa: E402
import dtsfrag  # noqa: E402
import profiles  # noqa: E402


class AuditGateKeyTests(unittest.TestCase):
    def _repo(self):
        d = Path(tempfile.mkdtemp(prefix='audit-gate-'))
        subprocess.run(['git', 'init', '-q', str(d)], check=True)
        subprocess.run(['git', '-C', str(d), 'config', 'user.email', 'a@b'], check=True)
        subprocess.run(['git', '-C', str(d), 'config', 'user.name', 'a'], check=True)
        for sub in ('tools/kbuild', 'tools/boot', 'tools/qa/fixtures/f', 'integration'):
            (d / sub).mkdir(parents=True)
        (d / 'tools/kbuild/a.py').write_text('x = 1\n')
        (d / 'tools/boot/battery-diag.sh').write_text('echo good\n')
        (d / 'tools/qa/fixtures/f/evidence.txt').write_text('good\n')
        subprocess.run(['git', '-C', str(d), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(d), 'commit', '-qm', 'init'], check=True)
        return d

    def test_b1_dirty_test_input_content_changes_gate_key(self):
        """B1: gate_key must hash dirty input content, not only porcelain status."""
        d = self._repo()
        try:
            (d / 'tools/boot/battery-diag.sh').write_text('echo bad A\n')
            (d / 'tools/qa/fixtures/f/evidence.txt').write_text('bad A\n')
            k_a = cache.gate_key(d)
            (d / 'tools/boot/battery-diag.sh').write_text('echo different B\n')
            (d / 'tools/qa/fixtures/f/evidence.txt').write_text('different B\n')
            k_b = cache.gate_key(d)
            self.assertNotEqual(k_a, k_b, 'B1: dirty .sh/.txt input change did not bust gate key')
        finally:
            subprocess.run(['rm', '-rf', str(d)], check=False)


class AuditCompileKeyTests(unittest.TestCase):
    def test_b3_build_environment_is_in_compile_key(self):
        """B3: KCFLAGS/KBUILD_CFLAGS-like build env can change bits and must key."""
        class TC:
            bin_hashes = {'bin/clang': 'a'}
            versions = {'clang': '23.1.5', 'ld.lld': '23.1.5'}

        tmp = Path(tempfile.mkdtemp(prefix='audit-key-'))
        try:
            (tmp / 'cfg').write_text('CONFIG_X=y\n')
            (tmp / 'ramfs').write_bytes(b'r')
            pins = {'reproducible_build': {'TZ': 'UTC'}}
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop('KCFLAGS', None)
                k0 = cache.compile_key('src', tmp / 'cfg', tmp / 'ramfs', TC(), pins)
                os.environ['KCFLAGS'] = '-DAUDIT_TEST=1'
                k1 = cache.compile_key('src', tmp / 'cfg', tmp / 'ramfs', TC(), pins)
            self.assertNotEqual(k0, k1, 'B3: changing KCFLAGS did not change compile_key')
        finally:
            subprocess.run(['rm', '-rf', str(tmp)], check=False)


class AuditSharedSourceCacheTests(unittest.TestCase):
    def _make_cache_and_tar(self):
        base = Path(tempfile.mkdtemp(prefix='audit-src-'))
        tree = base / 'src' / 'linux-6.12'
        tree.mkdir(parents=True)
        (tree / 'Makefile').write_text('VERSION = 6\nPATCHLEVEL = 12\nSUBLEVEL = 0\n')
        (tree / 'driver.c').write_text('int ok = 1;\n')
        tar = base / 'linux-6.12.tar'
        with tarfile.open(tar, 'w') as t:
            t.add(tree, arcname='linux-6.12')
        sha = hashlib.sha256(tar.read_bytes()).hexdigest()
        pins = {'linux': {'sha256': sha, 'version': '6.12'}}
        return base, tar, pins

    def test_b2_corrupted_shared_tree_is_not_used_as_cache_hit(self):
        """B2: a mutated shared/pristine tree must be detected, not reused."""
        base, tar, pins = self._make_cache_and_tar()
        try:
            with mock.patch.dict(os.environ, {'KONTIKI_BUILD_CACHE': str(base / 'cache')}):
                master = cache.pristine_src(tar, pins)
                p = master / 'driver.c'
                os.chmod(p, 0o644)
                p.write_text('int ok = 0; /* corrupted */\n')
                # Public verify must report corruption, and reopen must not trust it.
                _checked, bad = cache.verify_all()
                self.assertTrue(any(str(master.parent.parent) in b for b in bad),
                                f'B2: verify_all did not report mutated tree: {bad}')
                try:
                    again = cache.pristine_src(tar, pins)
                except Exception:
                    return  # fail-closed is acceptable
                self.assertEqual((again / 'driver.c').read_text(), 'int ok = 1;\n',
                                 'B2: corrupted shared tree was returned as a cache hit')
        finally:
            subprocess.run(['rm', '-rf', str(base)], check=False)


class AuditBootVerificationTests(unittest.TestCase):
    def test_b4_boot_image_payload_must_match_image_gz_and_dtb(self):
        """B4: checks.boot_image must verify the kernel/DTB payload, not only the header."""
        plan = profiles.get('integrated')
        base = 'rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10'
        cmd = (base + ' ' + plan.cmdline_extra).encode()
        h = bytearray(4096)
        h[:8] = b'ANDROID!'
        h[64:64 + len(cmd)] = cmd
        bogus = bytes(h) + b'NOT-THE-BUILT-IMAGE-GZ-DTB' * 4
        errs = checks.boot_image(bogus, plan, base)
        self.assertTrue(errs, 'B4: bogus boot payload accepted by checks.boot_image')


class AuditLintSourceWriteTests(unittest.TestCase):
    def test_b8_lint_does_not_write_probe_into_source_tree(self):
        """B8: DTS lint must not create .lint-*.dts inside tools/boot/dts."""
        plan = profiles.get('peripherals')
        seen = []
        orig = dtsfrag.find_collisions

        def wrap(path):
            p = Path(path)
            seen.append((p.exists(), str(p.parent)))
            return orig(path)

        with mock.patch.object(dtsfrag, 'find_collisions', wrap):
            plan.lint_dts(tempfile.gettempdir())
        self.assertTrue(seen)
        existed, parent = seen[0]
        self.assertTrue(existed, 'lint probe was not created')
        self.assertNotEqual(parent, str(profiles.DTS_DIR),
                            'B8: lint wrote its probe into the tracked DTS source directory')


if __name__ == '__main__':
    unittest.main()
