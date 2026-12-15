#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Independent final-v2 audit regression tests (QA framework).

These tests encode desired invariants for findings in
KERNEL_AUDIT_FINDINGS.md (Q1/Q2/Q3/Q5/Q6/Q7). They are RED on the audited
candidate until production code is remediated; no device is touched.
"""
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa  # noqa: E402
import qa_checks as C  # noqa: E402
import transports as T  # noqa: E402

FIXTURES = HERE / 'fixtures'
SERIAL = 'QA-TEST-0001'
REPO = HERE.parents[1]


def policy_doc():
    return json.loads((REPO / 'integration' / 'profiles.json').read_text())


def base_config(profile, extra=None):
    pol = policy_doc()['policy']
    syms = [s.split('=', 1)[0] for s in pol['debian_required_config']]
    info = qa.profile_info(profile)
    if 'emmc-ro' in info['features']:
        syms += [s.split('=', 1)[0] for s in pol['storage_requires_config']]
    d = {s: 'y' for s in syms}
    if extra:
        d.update(extra)
    return d


class AuditConfigPolicyTests(unittest.TestCase):
    def test_q1_forbidden_symbol_as_module_is_rejected(self):
        """Q1: policy forbids y and m; '=m' must not pass."""
        pol = policy_doc()['policy']
        cfg = base_config('base', {
            'CONFIG_SUSPEND': 'm', 'CONFIG_HIBERNATION': 'm',
            'CONFIG_PM_AUTOSLEEP': 'm', 'CONFIG_MODULES': 'm',
            'CONFIG_MMC': 'm', 'CONFIG_BLOCK': 'm',
            'CONFIG_CHARGER_QCOM_SMB2': 'm',
            'CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL': 'm',
            'CONFIG_DRM': 'm',
        })
        ctx = C.Ctx(profile='base', features=['debian-ram', 'opp-thermal', 'lid'],
                    evidence={}, config_symbols=cfg, policy=pol,
                    cmdline_expected=['systemd.restore_state=0'], steps={},
                    user_answers={}, user_step_ids=[],
                    device_expected='S', device_observed='S',
                    image_match=True, soak_requested=0)
        res = next(c for c in C.run_checks(ctx) if c['id'] == 'kernel_config_policy')
        self.assertEqual(res['status'], C.FAIL, res)

    def test_q2_required_feature_config_is_checked(self):
        """Q2: QA must require feature driver symbols from the resolved profile."""
        pol = policy_doc()['policy']
        cfg = base_config('experimental-battery')  # omits BATTERY_QCOM_PM660_FG
        ctx = C.Ctx(profile='experimental-battery',
                    features=['debian-ram', 'opp-thermal', 'lid', 'peripherals', 'battery'],
                    evidence={}, config_symbols=cfg, policy=pol,
                    cmdline_expected=['systemd.restore_state=0'], steps={},
                    user_answers={}, user_step_ids=[],
                    device_expected='S', device_observed='S',
                    image_match=True, soak_requested=0)
        res = next(c for c in C.run_checks(ctx) if c['id'] == 'kernel_config_policy')
        self.assertEqual(res['status'], C.FAIL, res)


class AuditPlanAndTransportTests(unittest.TestCase):
    def test_q5_blocked_kbuild_profile_is_refused(self):
        """Q5: status=BLOCKED profile (experimental-dvfs-active) must not validate/authorize."""
        tmp = Path(tempfile.mkdtemp(prefix='audit-qa-'))
        try:
            img = tmp / 'x.img'
            img.write_bytes(b'image')
            sha = qa._sha256(img)
            plan = {'profile': 'experimental-dvfs-active', 'image': str(img),
                    'expected_sha256': sha, 'expected_serial': SERIAL}
            with self.assertRaises(qa.RefusedError):
                info = qa.validate_plan(plan)
                qa.authorize_real(plan, info, 'experimental-dvfs-active', sha, True)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_q6_ssh_run_rejects_non_string_none_allowlist_match(self):
        """Q6: allowlist must require key presence and non-None command."""
        rt = T.RealTransport(expected_serial=SERIAL, ssh_key='k', known_hosts='kh')
        seen = []
        rt._run = lambda argv, timeout_s: (seen.append(list(argv)), (0, '', ''))[1]
        with self.assertRaises(T.TransportError):
            rt.ssh_run('not_a_key', None)
        self.assertEqual(seen, [], 'Q6: non-allowlisted (key, None) reached _run')


class AuditConfigBindingTests(unittest.TestCase):
    def test_q2_manifest_config_hash_mismatch_cannot_pass(self):
        """Q2: manifest's recorded .config hash must bind the checked config evidence."""
        tmp = Path(tempfile.mkdtemp(prefix='audit-qa-bind-'))
        try:
            img = tmp / 'test.img'
            img.write_bytes(b'fake-ram-boot-image' * 32)
            sha = qa._sha256(img)
            pol = policy_doc()['policy']
            syms = ([s.split('=', 1)[0] for s in pol['debian_required_config']] +
                    [s.split('=', 1)[0] for s in pol['storage_requires_config']])
            cfg = tmp / 'good.config'
            cfg.write_text(''.join(f'{s}=y\n' for s in syms))
            manifest = tmp / 'manifest.json'
            manifest.write_text(json.dumps({
                'profile': {'profile': 'integrated'},
                'outputs': {'boot/kontiki2-integrated.img': sha,
                            'out/.config': '0' * 64},
            }))
            plan = {'profile': 'integrated', 'image': str(img),
                    'expected_sha256': sha, 'expected_serial': SERIAL,
                    'kernel_config': str(cfg), 'build_manifest': str(manifest)}
            info = qa.validate_plan(plan)
            for st in plan['steps']:
                if st['type'] == 'soak':
                    st['interval_s'] = 0
                if st['type'] == 'wait_ssh':
                    st['timeout_s'] = 5
            with redirect_stderr(io.StringIO()):
                report = qa.execute_plan(plan, T.MockTransport(FIXTURES / 'integrated-pass'),
                                         tmp / 'runs', mode='mock')
            self.assertNotEqual(report['overall_status'], 'PASS',
                                'Q2: manifest/config hash mismatch still produced PASS')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class AuditSessionPermissionsTests(unittest.TestCase):
    def test_q7_device_serial_evidence_is_not_world_readable(self):
        """Q7: session/plan files carrying device serials must be private (0600/0700)."""
        tmp = Path(tempfile.mkdtemp(prefix='audit-qa-perm-'))
        try:
            img = tmp / 'test.img'
            img.write_bytes(b'fake-ram-boot-image' * 32)
            sha = qa._sha256(img)
            pol = policy_doc()['policy']
            syms = ([s.split('=', 1)[0] for s in pol['debian_required_config']] +
                    [s.split('=', 1)[0] for s in pol['storage_requires_config']])
            cfg = tmp / 'good.config'
            cfg.write_text(''.join(f'{s}=y\n' for s in syms))
            plan = {'profile': 'integrated', 'image': str(img),
                    'expected_sha256': sha, 'expected_serial': SERIAL,
                    'kernel_config': str(cfg)}
            qa.validate_plan(plan)
            for st in plan['steps']:
                if st['type'] == 'soak':
                    st['interval_s'] = 0
                if st['type'] == 'wait_ssh':
                    st['timeout_s'] = 5
            with redirect_stderr(io.StringIO()):
                report = qa.execute_plan(plan, T.MockTransport(FIXTURES / 'integrated-pass'),
                                         tmp / 'runs', mode='mock')
            sess = tmp / 'runs' / report['session_id']
            for p in (sess, sess / 'session.json', sess / 'report.json'):
                mode = stat.S_IMODE(p.stat().st_mode)
                self.assertEqual(mode & 0o077, 0,
                                 f'Q7: {p.name} mode {oct(mode)} exposes serial to group/other')
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
