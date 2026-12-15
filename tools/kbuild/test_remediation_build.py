#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Remediation regression tests for build/cache/gate safety (B1/B4/B5-B7/B10)."""
import argparse
import io
import json
import os
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build  # noqa: E402
import cache  # noqa: E402
import checks  # noqa: E402
import kbuild  # noqa: E402
import profiles  # noqa: E402


class GateKeyNonGitTest(unittest.TestCase):
    def test_non_git_export_content_changes_gate_key(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'tools' / 'boot').mkdir(parents=True)
            (d / 'integration').mkdir()
            (d / 'tools' / 'boot' / 'script.sh').write_text('echo one\n')
            k1 = cache.gate_key(d)
            (d / 'tools' / 'boot' / 'script.sh').write_text('echo two\n')
            k2 = cache.gate_key(d)
            self.assertNotEqual(k1, k2)

    def test_pinned_input_identity_changes_gate_key(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / 'integration').mkdir()
            (d / 'integration' / 'pins.json').write_text(json.dumps({
                'stock_boot': {'sha256': 'x', 'search': ['in.img']}}))
            (d / 'in.img').write_bytes(b'one')
            k1 = cache.gate_key(d)
            (d / 'in.img').write_bytes(b'two')
            k2 = cache.gate_key(d)
            self.assertNotEqual(k1, k2)


class BootPayloadTest(unittest.TestCase):
    def _image(self, plan, base, payload, *, page=4096):
        cmd = (base + ' ' + plan.cmdline_extra).encode()
        h = bytearray(page)
        h[:8] = b'ANDROID!'
        import struct
        struct.pack_into('<9I', h, 8, len(payload), 0x10008000, 0, 0, 0, 0, 0, page, 0)
        h[64:64 + len(cmd)] = cmd
        return bytes(h) + payload + b'\0' * (-len(payload) % page)

    def test_payload_must_match_built_bytes(self):
        plan = profiles.get('integrated')
        base = 'rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10'
        good = b'\x1f\x8b' + b'kernel' + b'FDT'
        img = self._image(plan, base, good)
        self.assertEqual(checks.boot_image(img, plan, base, payload=good), [])
        self.assertTrue(checks.boot_image(img, plan, base, payload=good + b'x'))
        tampered = self._image(plan, base, b'\x1f\x8b' + b'evil')
        self.assertTrue(checks.boot_image(tampered, plan, base, payload=good))


class GcConcurrencyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'KONTIKI_BUILD_CACHE': self.tmp.name,
                                                'KONTIKI_CACHE_TMP_GRACE_SEC': '0'})
        self.env.start()
        self.root = cache.root()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_locked_and_fresh_tmp_preserved(self):
        parent = self.root / 'src'
        parent.mkdir(parents=True, exist_ok=True)
        locked = parent / '.tmp-deadbeef-123'
        locked.mkdir()
        (locked / 'x').write_text('active')
        old = time.time() - 3600
        os.utime(locked, (old, old))
        lockf = parent / 'deadbeef.lock'
        fd = open(lockf, 'a+')
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            r = cache.gc(dry_run=True, max_gib=999)
            self.assertNotIn(str(locked), r['removed'])
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            fd.close()
        r = cache.gc(dry_run=True, max_gib=999)
        self.assertIn(str(locked), r['removed'])

        fresh = parent / '.tmp-feedface-456'
        fresh.mkdir()
        with mock.patch.dict(os.environ, {'KONTIKI_CACHE_TMP_GRACE_SEC': '300'}):
            r2 = cache.gc(dry_run=True, max_gib=999)
        self.assertNotIn(str(fresh), r2['removed'])

    def test_gc_skips_locked_artifact_and_lookup_refreshes_access(self):
        src = self.root / 'blob'
        src.write_bytes(b'data')
        ent = cache.store('image', 'k1', {'Image': src})
        self.assertIsNotNone(cache.lookup('image', 'k1'))
        self.assertTrue((ent / '.access').is_file())
        lockf = ent.parent / f'{ent.name}.lock'
        fd = open(lockf, 'a+')
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            r = cache.gc(dry_run=False, max_gib=0)
            self.assertNotIn(str(ent), r['removed'])
            self.assertIsNotNone(cache.lookup('image', 'k1'))
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            fd.close()
        r = cache.gc(dry_run=False, max_gib=0)
        self.assertIn(str(ent), r['removed'])
        self.assertIsNone(cache.lookup('image', 'k1'))


class CampaignTimeoutTest(unittest.TestCase):
    def test_timeout_kills_process_group(self):
        with tempfile.TemporaryDirectory() as td:
            pidfile = Path(td) / 'pids'
            child = ('import subprocess, sys, time;'
                     'p=subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]);'
                     f'open({str(pidfile)!r},"w").write(f"{{p.pid}}\\n");'
                     'time.sleep(60)')
            rc = kbuild._run_profile([sys.executable, '-c', child], timeout=1.0)
            self.assertEqual(rc, 124)
            pid = int(pidfile.read_text().strip())
            deadline = time.time() + 5
            alive = True
            while time.time() < deadline:
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    alive = False
                    break
                time.sleep(0.1)
            if alive:
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            self.assertFalse(alive, 'grandchild survived process-group timeout kill')


class CmdVerifyTest(unittest.TestCase):
    def test_verify_runs_cross_checks_boot_payload_and_manifest(self):
        plan = profiles.get('integrated')
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            work = root / 'integrated'
            out = work / 'out'
            (out / 'scripts' / 'dtc').mkdir(parents=True)
            (work / 'boot').mkdir(parents=True)
            (out / '.config').write_text('CONFIG_X=y\n')
            (out / 'scripts' / 'dtc' / 'dtc').write_bytes(b'dtc')
            (out / 'board.dtb').write_bytes(b'dtb')
            (out / 'vmlinux').write_bytes(b'vmlinux')
            (out / 'initramfs.cpio.xz').write_bytes(b'ramfs')
            (out / 'usr').mkdir()
            (out / 'usr' / 'initramfs_inc_data').write_bytes(b'ramfs')
            (out / 'Image.gz').write_bytes(b'image')
            (work / 'boot' / 'Image.gz-dtb').write_bytes(b'payload')
            bootrel = 'boot/kontiki2-integrated.img'
            (work / bootrel).write_bytes(b'boot')
            files = ['out/.config', 'out/fragment', 'out/Image', 'out/Image.gz', 'out/board.dtb',
                     'out/board.preprocessed.dts', 'out/initramfs.cpio.xz',
                     'boot/Image.gz-dtb', bootrel]
            for rel in ('out/fragment', 'out/Image', 'out/board.preprocessed.dts'):
                (work / rel).write_bytes(b'x')
            outputs = {rel: '0' * 64 for rel in files}
            manifest = {'schema': 1, 'profile': plan.summary(), 'outputs': outputs}
            (work / 'manifest.json').write_text(json.dumps(manifest))
            (work / 'SHA256SUMS').write_text('')
            calls = []

            class FakeTc:
                pass

            class FakeInputs:
                toolchain = FakeTc()

            with mock.patch.object(kbuild.B, 'BUILD_ROOT', root), \
                    mock.patch.object(kbuild.inputs, 'Inputs', return_value=FakeInputs()), \
                    mock.patch.object(kbuild.checks, 'config_checks', return_value=[]), \
                    mock.patch.object(kbuild.checks, 'dtb_checks', return_value=[]), \
                    mock.patch.object(kbuild.checks, 'cross_checks',
                                      side_effect=lambda *a: (calls.append('cross'), ['cross-fail'])[1]), \
                    mock.patch.object(kbuild.checks, 'vmlinux_symbols', return_value=[]), \
                    mock.patch.object(kbuild.checks, 'boot_image',
                                      side_effect=lambda *a, **k: (calls.append('boot'), [])[1]), \
                    mock.patch.object(kbuild.dt, 'decompile', return_value='dts'), \
                    mock.patch.object(kbuild.dt, 'parse', return_value=None), \
                    mock.patch.object(kbuild.bmb, 'build_image_gz_dtb', return_value=b'payload'), \
                    mock.patch.object(kbuild.inputs, 'sha256', return_value='0' * 64):
                buf = io.StringIO()
                with redirect_stdout(buf):
                    rc = kbuild.cmd_verify(argparse.Namespace(profile='integrated'))
            self.assertEqual(rc, 1)
            self.assertIn('cross', calls)
            self.assertIn('boot', calls)
            self.assertIn('cross-fail', buf.getvalue())


if __name__ == '__main__':
    unittest.main()
