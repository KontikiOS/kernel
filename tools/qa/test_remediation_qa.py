#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Remediation regression tests for QA fail-closed policy/provenance/state (Q1-Q8)."""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa  # noqa: E402
import qa_checks as C  # noqa: E402
import transports as T  # noqa: E402
import test_qa as tq  # noqa: E402

FIXTURES = HERE / 'fixtures'
SERIAL = 'QA-TEST-0001'
REPO = HERE.parents[1]


def run_plan(tmp, profile, fixture, cfg=None, manifest=None, transport=None, mutate=None, **kw):
    image = tmp / 'test.img'
    image.write_bytes(b'fake-ram-boot-image' * 32)
    sha = qa._sha256(image)
    if cfg is None:
        cfg = tq.make_config(tmp / f'{profile}.config', profile)
    plan = {'profile': profile, 'image': str(image), 'expected_sha256': sha,
            'expected_serial': SERIAL, 'kernel_config': cfg}
    if manifest is not None:
        plan['build_manifest'] = str(manifest)
    plan['steps'] = qa.default_steps(profile, qa.profile_info(profile)['features'])
    for st in plan['steps']:
        if st['type'] == 'soak':
            st['interval_s'] = 0
        if st['type'] == 'wait_ssh':
            st['timeout_s'] = 5
    if mutate:
        mutate(plan)
    tr = transport or T.MockTransport(FIXTURES / fixture)
    with redirect_stderr(io.StringIO()):
        report = qa.execute_plan(plan, tr, tmp / 'runs', mode='mock', **kw)
    return report, tr, plan, sha


class ConfigBindingRemediationTest(unittest.TestCase):
    def test_manifest_config_hash_mismatch_with_valid_config_fails(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            image = tmp / 'test.img'
            image.write_bytes(b'fake-ram-boot-image' * 32)
            sha = qa._sha256(image)
            cfg = tq.make_config(tmp / 'good.config', 'integrated')
            manifest = tmp / 'manifest.json'
            manifest.write_text(json.dumps({
                'schema': 1,
                'profile': {'profile': 'integrated',
                            'features': qa.profile_info('integrated')['features']},
                'outputs': {'boot/kontiki2-integrated.img': sha, 'out/.config': '0' * 64},
            }))
            report, _, _, _ = run_plan(tmp, 'integrated', 'integrated-pass',
                                       cfg=cfg, manifest=manifest)
            self.assertNotEqual(report['overall_status'], 'PASS')
            self.assertIn('manifest out/.config hash', report['image']['build_manifest'].get('error', ''))

    def test_manifest_schema_profile_and_exact_key_are_enforced(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            image = tmp / 'test.img'
            image.write_bytes(b'x' * 64)
            sha = qa._sha256(image)
            cfg = tq.make_config(tmp / 'good.config', 'integrated')
            cfg_sha = qa._sha256(cfg)
            for bad in (
                {'schema': 2, 'profile': {'profile': 'integrated'},
                 'outputs': {'boot/kontiki2-integrated.img': sha, 'out/.config': cfg_sha}},
                {'schema': 1, 'profile': {'profile': 'base'},
                 'outputs': {'boot/kontiki2-integrated.img': sha, 'out/.config': cfg_sha}},
                {'schema': 1, 'profile': {'profile': 'integrated'},
                 'outputs': {'evil/kontiki2-integrated.img': sha, 'out/.config': cfg_sha}},
            ):
                tp = Path(td) / 'm.json'
                tp.write_text(json.dumps(bad))
                report, _, _, _ = run_plan(tmp, 'integrated', 'integrated-pass',
                                           cfg=cfg, manifest=tp)
                self.assertNotEqual(report['overall_status'], 'PASS', bad)

    def test_eink_required_drm_symbols_and_fb_rejected(self):
        pol = json.loads((REPO / 'integration' / 'profiles.json').read_text())['policy']
        cfg = tq.make_config('/tmp/unused', 'experimental-eink') if False else None
        syms = {}
        for entry in pol['debian_required_config']:
            sym, _, val = entry.partition('=')
            syms[sym] = val or 'y'
        # eink feature driver symbols deliberately missing
        ctx = C.Ctx(profile='experimental-eink',
                    features=['debian-ram', 'opp-thermal', 'lid', 'peripherals', 'eink'],
                    evidence={}, config_symbols=syms, policy=pol,
                    cmdline_expected=[], steps={}, user_answers={}, user_step_ids=[],
                    device_expected='S', device_observed='S', image_match=True,
                    soak_requested=0)
        res = {c['id']: c['status'] for c in C.run_checks(ctx)}
        self.assertEqual(res['kernel_config_policy'], C.FAIL)
        self.assertEqual(res['eink_config_policy'], C.FAIL)


class ResumeAndWaitUserRemediationTest(unittest.TestCase):
    def test_resume_rejects_changed_config_content(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fx = tmp / 'fix'
            shutil.copytree(FIXTURES / 'integrated-pass', fx)
            (fx / 'user_confirmations.json').write_text(json.dumps(
                {'frontlight_visual': True, 'buttons_physical': True}))
            report1, _, plan, _ = run_plan(tmp, 'integrated', 'integrated-pass',
                                           transport=T.MockTransport(fx))
            self.assertEqual(report1['overall_status'], 'WAITING_FOR_USER')
            sess = tmp / 'runs' / report1['session_id']
            Path(plan['kernel_config']).write_text(Path(plan['kernel_config']).read_text()
                                                   + '# changed\n')
            (fx / 'user_confirmations.json').write_text(json.dumps(
                {'frontlight_visual': True, 'led_visual': True, 'buttons_physical': True}))
            with self.assertRaises(qa.RefusedError):
                with redirect_stderr(io.StringIO()):
                    qa.execute_plan(dict(plan), T.MockTransport(fx), tmp / 'runs',
                                    mode='mock', resume_dir=sess)

    def test_resume_without_fresh_adb_identity_blocks(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fx = tmp / 'fix'
            shutil.copytree(FIXTURES / 'integrated-pass', fx)
            (fx / 'user_confirmations.json').write_text(json.dumps(
                {'frontlight_visual': True, 'buttons_physical': True}))
            report1, _, plan, _ = run_plan(tmp, 'integrated', 'integrated-pass',
                                           transport=T.MockTransport(fx))
            sess = tmp / 'runs' / report1['session_id']
            fx2 = tmp / 'fix2'
            shutil.copytree(FIXTURES / 'integrated-pass', fx2)
            meta = json.loads((fx2 / 'meta.json').read_text())
            meta['adb_devices'] = []
            (fx2 / 'meta.json').write_text(json.dumps(meta))
            (fx2 / 'user_confirmations.json').write_text(json.dumps(
                {'frontlight_visual': True, 'led_visual': True, 'buttons_physical': True}))
            with redirect_stderr(io.StringIO()):
                report2 = qa.execute_plan(dict(plan), T.MockTransport(fx2), tmp / 'runs',
                                          mode='mock', resume_dir=sess)
            self.assertNotEqual(report2['overall_status'], 'PASS')
            chk = next(c for c in report2['checks'] if c['id'] == 'device_identity')
            self.assertEqual(chk['status'], 'BLOCKED')

    def test_wait_user_pauses_before_recovery(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            fx = tmp / 'fix'
            shutil.copytree(FIXTURES / 'integrated-pass', fx)
            (fx / 'user_confirmations.json').write_text(json.dumps(
                {'frontlight_visual': True, 'buttons_physical': True}))
            m = T.MockTransport(fx)
            report, _, _, _ = run_plan(tmp, 'integrated', 'integrated-pass', transport=m)
            self.assertEqual(report['overall_status'], 'WAITING_FOR_USER')
            self.assertFalse(m.rebooted)
            self.assertNotIn('reboot_android', [s['type'] for s in report['steps']])

    def test_ssh_run_rejects_empty_and_non_string(self):
        rt = T.RealTransport(expected_serial=SERIAL, ssh_key='k', known_hosts='kh')
        seen = []
        rt._run = lambda argv, timeout_s: (seen.append(list(argv)), (0, '', ''))[1]
        import evidence as E
        for key, cmd in (('dmesg', ''), ('dmesg', None), ('dmesg', 123),
                         ('nope', E.ITEMS['dmesg'][0]), (None, E.ITEMS['dmesg'][0])):
            with self.assertRaises(T.TransportError, msg=f'{key!r},{cmd!r}'):
                rt.ssh_run(key, cmd)
        self.assertEqual(seen, [])
        rt.ssh_run('dmesg', E.ITEMS['dmesg'][0])
        self.assertEqual(len(seen), 1)


class PrivaciesAndBlockedProfileTest(unittest.TestCase):
    def test_blocked_profile_refused_everywhere(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            plan_path = tmp / 'plan.json'
            plan_path.write_text(json.dumps({'profile': 'experimental-dvfs-active',
                                             'image': 'x.img'}))
            with redirect_stderr(io.StringIO()):
                rc = qa.main(['run', '--plan', str(plan_path)])
            self.assertEqual(rc, 2)
            with self.assertRaises(qa.RefusedError):
                qa.profile_info('experimental-dvfs-active')
            with self.assertRaises(qa.RefusedError):
                qa.profile_info('no-such-profile')

    def test_plan_and_output_files_are_private(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            image = tmp / 'test.img'
            image.write_bytes(b'x' * 64)
            cfg = tq.make_config(tmp / 'good.config', 'integrated')
            out = tmp / 'plan.json'
            with redirect_stdout(io.StringIO()):
                rc = qa.main(['plan', '--profile', 'integrated', '--image', str(image),
                              '--expected-sha256', qa._sha256(image),
                              '--expected-serial', SERIAL, '--kernel-config', cfg,
                              '--out', str(out)])
            self.assertEqual(rc, 0)
            self.assertEqual(stat.S_IMODE(out.stat().st_mode) & 0o077, 0)

    def test_session_files_private_including_evidence(self):
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            report, _, _, _ = run_plan(tmp, 'integrated', 'integrated-pass')
            sess = tmp / 'runs' / report['session_id']
            for dirpath, _dirs, files in os.walk(sess):
                self.assertEqual(stat.S_IMODE(Path(dirpath).stat().st_mode) & 0o077, 0)
                for name in files:
                    p = Path(dirpath) / name
                    self.assertEqual(stat.S_IMODE(p.stat().st_mode) & 0o077, 0, str(p))


if __name__ == '__main__':
    unittest.main()
