# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Build-cache / scheduler regression tests (no kernel compile).

Invariants under test: every input that can change output bits is in the key;
DT/cmdline-only changes are NOT in the compile key but ARE in the boot key;
corrupt CAS entries are misses; gc never leaves the cache root; the scheduler
never hands out more thread tokens than the global budget.
"""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import cache  # noqa: E402
import profiles  # noqa: E402
import sched  # noqa: E402
import testenv  # noqa: E402


class FakeTc:
    bin_hashes = {'bin/clang': 'aaa'}
    versions = {'clang': '23.1.5', 'ld.lld': '23.1.5'}


PINS = {'linux': {'sha256': 'L'}, 'reproducible_build': {'TZ': 'UTC'}}


class KeyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name)
        (self.d / 'cfg').write_text('CONFIG_X=y\n')
        (self.d / 'ramfs').write_bytes(b'ramfs-v1')
        (self.d / 'pre').write_text('// dts')
        (self.d / 'dtc').write_bytes(b'dtc-v1')
        (self.d / 'imgz').write_bytes(b'gz')
        (self.d / 'dtb').write_bytes(b'dtb')
        (self.d / 'stock').write_bytes(b'stock')

    def tearDown(self):
        self.tmp.cleanup()

    def test_compile_key_sensitive_to_every_input(self):
        k = cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS)
        (self.d / 'cfg').write_text('CONFIG_X=n\n')
        self.assertNotEqual(k, cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS))
        (self.d / 'cfg').write_text('CONFIG_X=y\n')
        self.assertNotEqual(k, cache.compile_key('src2', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS))
        (self.d / 'ramfs').write_bytes(b'ramfs-v2')
        self.assertNotEqual(k, cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS))
        (self.d / 'ramfs').write_bytes(b'ramfs-v1')
        tc2 = FakeTc()
        tc2.bin_hashes = {'bin/clang': 'bbb'}  # same version, patched binary
        self.assertNotEqual(k, cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', tc2, PINS))

    def test_dt_and_cmdline_not_in_compile_key_but_in_boot_key(self):
        # DT-only reuse invariant: compile inputs unchanged => same compile key.
        k1 = cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS)
        k2 = cache.compile_key('src1', self.d / 'cfg', self.d / 'ramfs', FakeTc(), PINS)
        self.assertEqual(k1, k2)
        b1 = cache.boot_key(self.d / 'imgz', self.d / 'dtb', 'cmdline A', self.d / 'stock')
        b2 = cache.boot_key(self.d / 'imgz', self.d / 'dtb', 'cmdline B', self.d / 'stock')
        self.assertNotEqual(b1, b2)
        (self.d / 'dtb').write_bytes(b'dtb-other')
        self.assertNotEqual(b1, cache.boot_key(self.d / 'imgz', self.d / 'dtb', 'cmdline A', self.d / 'stock'))

    def test_dtb_key_sensitive(self):
        k = cache.dtb_key(self.d / 'pre', self.d / 'dtc')
        (self.d / 'pre').write_text('// dts changed')
        self.assertNotEqual(k, cache.dtb_key(self.d / 'pre', self.d / 'dtc'))


class CasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'KONTIKI_BUILD_CACHE': self.tmp.name})
        self.env.start()
        self.d = Path(self.tmp.name) / 'srcfile'
        self.d.write_bytes(b'payload')

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_store_lookup_roundtrip_and_corruption_is_miss(self):
        ent = cache.store('image', 'k1', {'Image': self.d})
        self.assertIsNotNone(cache.lookup('image', 'k1'))
        out = Path(self.tmp.name) / 'out' / 'Image'
        cache.restore(ent, {'Image': out})
        self.assertEqual(out.read_bytes(), b'payload')
        (ent / 'Image').write_bytes(b'evil')  # cache poisoning / bit rot
        self.assertIsNone(cache.lookup('image', 'k1'))

    def test_partial_entry_is_miss(self):
        d = cache.root() / 'artifacts' / 'image' / 'k2'
        d.mkdir(parents=True)
        (d / 'Image').write_bytes(b'half-written')
        self.assertIsNone(cache.lookup('image', 'k2'))

    def test_concurrent_store_same_key_verifies(self):
        errs = []

        def go():
            try:
                cache.store('image', 'k3', {'Image': self.d})
            except Exception as e:  # noqa: BLE001
                errs.append(e)

        ts = [threading.Thread(target=go) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(errs, [])
        self.assertIsNotNone(cache.lookup('image', 'k3'))

    def test_gc_dry_run_removes_nothing_and_stays_in_root(self):
        cache.store('image', 'k4', {'Image': self.d})
        outside = Path(self.tmp.name) / 'keep-me'
        outside.write_text('evidence')
        keep = Path(self.tmp.name + '-outside-marker')
        keep.write_text('not in cache root')
        try:
            r = cache.gc(dry_run=True, max_gib=0)  # even with 0 budget, dry-run
            self.assertTrue(r['dry_run'])
            self.assertIsNotNone(cache.lookup('image', 'k4'))
            r2 = cache.gc(dry_run=False, max_gib=0)  # real gc: only our entry
            self.assertIsNone(cache.lookup('image', 'k4'))
            self.assertTrue(keep.is_file())
        finally:
            keep.unlink(missing_ok=True)

    def test_gate_record_roundtrip(self):
        self.assertFalse(cache.gate_passed('nope'))
        cache.gate_record('abc', True)
        self.assertTrue(cache.gate_passed('abc'))
        cache.gate_record('abc', False)
        self.assertFalse(cache.gate_passed('abc'))


class SchedTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'KONTIKI_SCHED_DIR': self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_token_budget_never_exceeded(self):
        half = sched.TOTAL_THREADS // 2
        with sched.acquire(half) as a:
            self.assertEqual(a.jobs, half)
            with sched.acquire(sched.TOTAL_THREADS) as b:  # only the rest are left
                self.assertEqual(b.jobs, sched.TOTAL_THREADS - half)
                self.assertLessEqual(a.jobs + b.jobs, sched.TOTAL_THREADS)

    def test_third_build_waits_then_times_out(self):
        half = sched.TOTAL_THREADS // 2
        with sched.acquire(half):
            with sched.acquire(half):
                with self.assertRaises(sched.SchedError):
                    with sched.acquire(1, timeout=1):
                        pass

    def test_slot_released_on_exit(self):
        with sched.acquire(sched.TOTAL_THREADS) as a:
            self.assertEqual(a.jobs, sched.TOTAL_THREADS)
        with sched.acquire(sched.TOTAL_THREADS) as b:  # would time out if tokens leaked
            self.assertEqual(b.jobs, sched.TOTAL_THREADS)


@testenv.needs_inputs
class SharedSrcTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {'KONTIKI_BUILD_CACHE': self.tmp.name})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_mutually_exclusive_groups_get_distinct_trees(self):
        import patchset
        inp = testenv.inp()
        _s1, _a1, k1 = cache.shared_src(inp.linux, inp.pins, ['touchscreen'], None)
        _s2, _a2, k2 = cache.shared_src(inp.linux, inp.pins, ['touchscreen-legacy'], None)
        self.assertNotEqual(k1, k2)  # never merged into a superset tree
        srcs = [p for p in (Path(self.tmp.name) / 'src').iterdir() if p.is_dir()]
        self.assertEqual(len([p for p in srcs if not p.name.startswith('.tmp')]), 2)

    def test_diag_stockseq_trees_are_scoped(self):
        # Mirrors the audit-branch regression (8056403): the two stockseq
        # profiles select mutually exclusive touchscreen chains; their trees
        # must differ in the expected patch content, never a union.
        inp = testenv.inp()
        plans = profiles.plans()
        enh, _e, _k1 = cache.shared_src(inp.linux, inp.pins,
                                        plans['diag-touchscreen-stockseq'].patch_groups, None)
        leg, _l, _k2 = cache.shared_src(inp.linux, inp.pins,
                                        plans['diag-touchscreen-l11-stockseq'].patch_groups, None)
        self.assertNotEqual(enh, leg)
        rel = 'drivers/input/touchscreen/edt-ft5x06.c'
        enh_src = (enh / rel).read_text()
        leg_src = (leg / rel).read_text()
        self.assertIn('edt_ft5436_dg', enh_src)
        self.assertNotIn('edt_ft5436_diag', enh_src)
        self.assertIn('edt_ft5436_diag', leg_src)
        self.assertNotIn('edt_ft5436_dg', leg_src)

    def test_hardlink_isolation_pristine_untouched(self):
        # Unpatched files share inodes with the master (disk-cheap); patched
        # files must not, and the master content must stay pristine.
        inp = testenv.inp()
        master = cache.pristine_src(inp.linux, inp.pins)
        tree, _a, _k = cache.shared_src(inp.linux, inp.pins, ['core', 'touchscreen'], None)
        self.assertEqual((tree / 'Makefile').stat().st_ino, (master / 'Makefile').stat().st_ino)
        rel = 'drivers/input/touchscreen/edt-ft5x06.c'
        self.assertNotEqual((tree / rel).stat().st_ino, (master / rel).stat().st_ino)
        self.assertNotIn('edt_ft5436_dg', (master / rel).read_text())

    def test_union_of_exclusive_chains_fails_to_apply(self):
        import io
        import patchset
        inp = testenv.inp()
        plans = profiles.plans()
        union = set(plans['diag-touchscreen-stockseq'].patch_groups) | \
            set(plans['diag-touchscreen-l11-stockseq'].patch_groups)
        master = cache.pristine_src(inp.linux, inp.pins)
        with tempfile.TemporaryDirectory() as t:
            mini = Path(t)
            for p in patchset.select(union):
                for line in (patchset.PATCH_DIR / p['file']).read_text().splitlines():
                    if line.startswith('+++ b/'):
                        f = line[6:].split('\t')[0]
                        if (master / f).is_file():
                            (mini / f).parent.mkdir(parents=True, exist_ok=True)
                            (mini / f).write_bytes((master / f).read_bytes())
            with self.assertRaises(patchset.PatchError):
                patchset.apply(mini, union, io.StringIO())


if __name__ == '__main__':
    unittest.main()
