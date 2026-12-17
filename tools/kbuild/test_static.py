# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Toolchain-free integration tests: profiles, config policy, patch series, DTS fragment lint."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks  # noqa: E402
import dtsfrag  # noqa: E402
import inputs  # noqa: E402
import kconfig  # noqa: E402
import patchset  # noqa: E402
import profiles  # noqa: E402

DOC = profiles.load()
PLANS = profiles.plans(DOC)
REPO = inputs.REPO


class TestKconfig(unittest.TestCase):
    def test_conflict_must_be_declared(self):
        a = ('a', {'CONFIG_X': 'y'})
        b = ('b', {'CONFIG_X': 'n'})
        with self.assertRaises(kconfig.ConfigError):
            kconfig.resolve([a, b])
        vals, _ = kconfig.resolve([a, b], {'CONFIG_X': {'value': 'y', 'reason': 'test'}})
        self.assertEqual(vals['CONFIG_X'], 'y')

    def test_stale_override_rejected(self):
        with self.assertRaises(kconfig.ConfigError):
            kconfig.resolve([('a', {'CONFIG_X': 'y'})], {'CONFIG_X': {'value': 'y', 'reason': 'x'}})

    def test_dropped_option_is_detected(self):
        errs = kconfig.verify_final('CONFIG_A=y\n# CONFIG_B is not set\n', {'CONFIG_A': 'y', 'CONFIG_C': 'y', 'CONFIG_B': 'n'})
        self.assertEqual(len(errs), 1)
        self.assertIn('CONFIG_C', errs[0])

    def test_real_fragment_conflicts_are_exactly_the_declared_ones(self):
        got = {}
        for n, p in PLANS.items():
            _, conf = p.resolve_config()
            got[n] = set(conf)
        self.assertEqual(got['integrated'], {'CONFIG_BLOCK', 'CONFIG_MMC', 'CONFIG_DEBUG_FS'})
        self.assertEqual(got['experimental-wireless'], {'CONFIG_SERIAL_MSM'})
        self.assertEqual(got['charging-monitor'], {'CONFIG_CHARGER_QCOM_SMB2'})
        self.assertEqual(got['idle-safe'], set())
        self.assertEqual(got['experimental-eink'], {'CONFIG_DRM'})
        self.assertEqual(got['eink-probe'], set())
        self.assertEqual(got['base'], set())


class TestProfiles(unittest.TestCase):
    def test_every_profile_has_debian_ram_and_its_config(self):
        for n, p in PLANS.items():
            self.assertIn('debian-ram', p.features, n)
            self.assertIn('trixie-ram.config', p.config_names, n)
            vals, _ = p.resolve_config()
            for sym, val in kconfig.parse_file(REPO / 'tools/boot/trixie-ram.config').items():
                self.assertEqual(vals[sym], val, f'{n}: trixie-ram {sym}')

    def test_opp_thermal_present_everywhere_but_recovery(self):
        for n, p in PLANS.items():
            if n == 'recovery':
                continue
            self.assertIn('opp-thermal.config', p.config_names, n)
            self.assertEqual(p.resolve_config()[0]['CONFIG_QCOM_RPMPD'], 'y')

    def test_integrated_contains_only_verified_components(self):
        feats = set(PLANS['integrated'].features)
        self.assertEqual(feats, {'debian-ram', 'opp-thermal', 'lid', 'peripherals', 'emmc-ro'})
        for f in feats:
            self.assertEqual(DOC['features'][f]['status'], 'VERIFIED_DEVICE', f)
        self.assertEqual(set(PLANS['integrated'].patch_groups), {'core', 'frontlight', 'mmc-ro-guard'})

    def test_experimental_profiles_never_enable_storage_or_charger(self):
        for n, p in PLANS.items():
            if n.startswith('experimental-'):
                self.assertFalse(p.storage, n)
                vals = p.resolve_config()[0]
                self.assertEqual(vals.get('CONFIG_CHARGER_QCOM_SMB2', 'n'), 'n')
                self.assertEqual(vals.get('CONFIG_MMC', 'n'), 'n')

    def test_charger_driver_only_in_charging_monitor_and_never_active(self):
        for n, p in PLANS.items():
            vals = p.resolve_config()[0]
            self.assertEqual(vals.get('CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL', 'n'), 'n', n)
            if 'charger-monitor' in p.features:
                self.assertEqual(vals.get('CONFIG_CHARGER_QCOM_SMB2'), 'y', n)
                self.assertEqual(n, 'charging-monitor', n)
            else:
                self.assertEqual(vals.get('CONFIG_CHARGER_QCOM_SMB2', 'n'), 'n', n)
            if 'idle-safe' in p.features:
                self.assertEqual(vals.get('CONFIG_SUSPEND', 'n'), 'n', n)
                self.assertEqual(vals.get('CONFIG_CPU_IDLE'), 'y', n)
                self.assertEqual(vals.get('CONFIG_ARM_PSCI_CPUIDLE_DOMAIN', 'n'), 'n', n)

    def test_storage_profiles_are_fail_closed(self):
        for n in ('storage-ro', 'integrated'):
            vals = PLANS[n].resolve_config()[0]
            for sym in ('CONFIG_MMC_RO_GUARD', 'CONFIG_MMC_RO_GUARD_DEFAULT', 'CONFIG_MMC_RO_GUARD_LOCKED'):
                self.assertEqual(vals[sym], 'y', f'{n} {sym}')
            self.assertEqual(vals['CONFIG_MMC_TEST'], 'n')
            self.assertEqual(vals['CONFIG_MMC_CRYPTO'], 'n')
            self.assertEqual(vals['CONFIG_MODULES'], 'n')
            self.assertEqual(PLANS[n].cmdline_extra.count('systemd.gpt_auto=0'), 1)
            self.assertFalse(any('ro_guard' in t for t in PLANS[n].cmdline_extra.split()))

    def test_frontlight_profiles_boot_dark(self):
        for n, p in PLANS.items():
            if 'peripherals' in p.features:
                self.assertIn('systemd.restore_state=0', p.cmdline_extra.split(), n)
            self.assertEqual(p.resolve_config()[0].get('CONFIG_PM_AUTOSLEEP', 'n'), 'n')

    def test_storage_never_without_guard_commandline_cannot_weaken(self):
        bad = json.loads(json.dumps(DOC))
        bad['features']['emmc-ro']['cmdline'] = ['mmc_core.ro_guard=0']
        with self.assertRaises(profiles.ProfileError):
            profiles.Plan('storage-ro', bad['profiles']['storage-ro'], bad).cmdline_extra

    def test_policy_rejects_forbidden_and_unguarded_storage(self):
        bad = json.loads(json.dumps(DOC))
        bad['features']['emmc-ro']['config'] = ['emmc-ro.config', 'ssh-probe.config']
        # a plan that sneaks storage in without the storage feature must fail
        bad['features']['lid']['config'] = ['lid.config', 'emmc-ro.config']
        with self.assertRaises((profiles.ProfileError, kconfig.ConfigError)):
            profiles.Plan('base', bad['profiles']['base'], bad).resolve_config()

    def test_e_ink_is_experimental_not_blocked(self):
        self.assertFalse(PLANS['experimental-eink'].blocked)
        self.assertEqual(DOC['features']['eink']['status'], 'OFFLINE')
        import build
        build.lint(PLANS['experimental-eink'], DOC)  # must not raise
        build.lint(PLANS['eink-probe'], DOC)  # stage-0 diagnostic must not raise

    def test_drm_exception_is_eink_only(self):
        # CONFIG_DRM is allowed only via the eink feature; sneaking DRM into
        # any other feature (or FB into eink) must fail profile resolution.
        bad = json.loads(json.dumps(DOC))
        bad['features']['lid']['config'] = ['lid.config', 'eink.config']
        with self.assertRaises((profiles.ProfileError, kconfig.ConfigError)):
            profiles.Plan('base', bad['profiles']['base'], bad).resolve_config()
        # ...and the exception covers CONFIG_DRM only, never CONFIG_FB.
        vals, _ = PLANS['experimental-eink'].resolve_config()
        vals = dict(vals, CONFIG_FB='y', CONFIG_RD_XZ='y', CONFIG_XZ_DEC_ARM64='y')
        errs = checks.config_checks(PLANS['experimental-eink'], kconfig.render(vals), DOC, vals)
        self.assertTrue(any('CONFIG_FB' in e for e in errs), errs)

    def test_all_other_profiles_lint_clean(self):
        import build
        for n, p in PLANS.items():
            if not p.blocked:
                build.lint(p, DOC)

    def test_status_labels_are_honest(self):
        for f in ('touchscreen', 'battery', 'wireless', 'audio', 'charger-monitor', 'idle-safe', 'eink', 'eink-probe'):
            self.assertEqual(DOC['features'][f]['status'], 'OFFLINE')


class TestPatchSeries(unittest.TestCase):
    def test_series_is_consistent(self):
        self.assertEqual(patchset.validate(), [])

    def test_no_orphans_or_duplicate_numbers(self):
        nums = [p['file'][:4] for p in patchset.load()['patches']]
        self.assertEqual(len(nums), len(set(nums)))

    def test_edited_patch_is_detected(self):
        s = patchset.load()
        s['patches'][0]['sha256'] = '0' * 64
        self.assertTrue(any('sha256' in e for e in patchset.validate(s)))

    def test_experimental_patches_not_in_integrated(self):
        files = {p['file'] for p in patchset.select(PLANS['integrated'].patch_groups)}
        self.assertEqual(len(files), 5)
        for f in files:
            self.assertNotRegex(f, 'touchscreen|power-supply|pd-mapper|wcn3990|gcc-sdm660|ASoC|adsp|k2-eink|rgb-swap')

    def test_clean_touchscreen_patch_does_not_change_diagnostic_profiles(self):
        selected = [n for n, plan in PLANS.items() if any(
            p['file'] == '0024-touchscreen-ft5436-k2-power-frames.patch'
            for p in patchset.select(plan.patch_groups))]
        self.assertEqual(selected, ['experimental-touchscreen'])
        self.assertEqual([n for n, plan in PLANS.items() if 'frag-touchscreen-k2' in plan.dt_fragments],
                         selected)
        self.assertIn('touchscreen', PLANS['experimental-touchscreen'].features)

    def test_mmc_guard_patch_keeps_its_fail_closed_primitives(self):
        txt = (patchset.PATCH_DIR / '0004-mmc-add-fail-closed-read-only-guard.patch').read_text()
        for needle in ('IS_ENABLED(CONFIG_MMC_RO_GUARD_LOCKED) || READ_ONCE(mmc_ro_guard)',
                       'param_ops_bool_enable_only', 'config MMC_RO_GUARD_LOCKED', 'default y',
                       'MMC_IOC_CMD', 'EXT_CSD_PART_CONFIG', 'mmc_ro_guard_mrq_allowed',
                       'ro_guard blocked CQE CMD44 at mrq layer',
                       'ro_guard blocked CMD6 without known MMC card'):
            self.assertIn(needle, txt, needle)
        self.assertNotIn('MMC_BUS_TEST_W', txt)
        self.assertNotIn('out_err:\n+\tif (!mmc_ro_guard_mrq_allowed', txt)
        # CMD44 is never sent by software in 6.12 (CQE hardware generates it
        # below the mrq layer); queued tasks are gated by MMC_DATA_WRITE, so
        # the mrq layer must block CMD44 unconditionally, not by arg bit.
        self.assertNotIn('BIT(30)', txt)
        # A CMD6 mrq must face the EXT_CSD allowlist regardless of a data phase.
        self.assertNotIn('&& !mrq->data', txt)

    def test_backlight_current_patch_present(self):
        txt = (patchset.PATCH_DIR / '0003-backlight-lm3630a-max-current.patch').read_text()
        self.assertIn('led-max-microamp', txt)


class TestDtsFragments(unittest.TestCase):
    def test_every_profile_dts_is_collision_free(self):
        for n, p in PLANS.items():
            if p.blocked or 'dts' in p.spec:
                continue
            self.assertEqual(p.lint_dts(tempfile.gettempdir()), [], n)

    def test_touchscreen_plus_audio_share_one_i2c4_definition(self):
        t = profiles.DTS_DIR / '.lint-combo.dts'
        t.write_text('#include "frag-touchscreen.dtsi"\n#include "frag-audio.dtsi"\n')
        try:
            self.assertEqual(dtsfrag.find_collisions(t), [])
        finally:
            t.unlink()

    def test_duplicate_property_is_caught(self):
        d = profiles.DTS_DIR
        a, b, top = d / '.t-frag-a.dtsi', d / 'frag-zz-dup.dtsi', d / '.lint-dup.dts'
        b.write_text('&blsp_i2c4 { clock-frequency = <400000>; };\n')
        top.write_text('#include "bus-blsp-i2c4.dtsi"\n#include "frag-zz-dup.dtsi"\n')
        try:
            errs = dtsfrag.find_collisions(top)
            self.assertTrue(any('clock-frequency' in e for e in errs), errs)
        finally:
            b.unlink(); top.unlink()

    def test_fragments_do_not_define_rpm_regulators(self):
        for f in profiles.DTS_DIR.glob('frag-*.dtsi'):
            for kind, ctx, name, _ in dtsfrag.statements(f):
                self.assertFalse(name == '&rpm_requests' or name.startswith('regulators-'), f.name)

    def test_shared_rails_have_a_single_definition(self):
        defs = {}
        for f in profiles.DTS_DIR.glob('*.dtsi'):
            for kind, ctx, name, label in dtsfrag.statements(f):
                if label:
                    defs.setdefault(label, []).append(f.name)
        for label, files in defs.items():
            self.assertEqual(len(files), 1, f'{label} defined in {files}')

    def test_no_unverified_rail_in_always_on_sources(self):
        for f in profiles.DTS_DIR.glob('frag-*.dtsi'):
            text = f.read_text()
            body = '\n'.join(l for l in text.splitlines() if not l.strip().startswith(('//', '*', '/*')))
            for banned in ('regulator-always-on', 'regulator-boot-on', 'gpio-hog', 'wakeup-source'):
                self.assertNotIn(banned, body, f'{f.name}: {banned}')

    def test_frontlight_source_limits(self):
        body = (profiles.DTS_DIR / 'frag-frontlight.dtsi').read_text()
        self.assertEqual(body.count('led-max-microamp = <12500>;'), 2)
        self.assertEqual(body.count('default-brightness = <0>;'), 2)
        self.assertIn('vdd-supply = <&onyx_vsys>;', body)

    def test_board_baseline_disables_everything_experimental(self):
        board = (profiles.DTS_DIR / 'kontiki2-board.dtsi').read_text()
        self.assertIn('gpio-reserved-ranges = <8 4>;', board)
        for node in ('sdhc_1', 'sdhc_2', 'mdss', 'adreno_gpu', 'venus', 'remoteproc_mss', 'adsp_pil'):
            self.assertIn(f'&{node} {{ status = "disabled"; }};', board)

    def test_recovery_keeps_conservative_tlmm_mask(self):
        review = (REPO / 'tools/boot/sdm636-onyx-kontiki2-review.dts').read_text()
        self.assertIn('gpio-reserved-ranges = <0 114>;', review)

    def test_regulator_rails_are_gated_by_feature_macros(self):
        txt = (profiles.DTS_DIR / 'kontiki2-regulators.dtsi').read_text()
        for macro in ('KONTIKI2_RAIL_EMMC', 'KONTIKI2_RAIL_TOUCH', 'KONTIKI2_RAIL_WIRELESS',
                      'KONTIKI2_RAIL_EINK', 'KONTIKI2_RAIL_EINK_DSI'):
            self.assertIn(macro, txt)
        for frag, macro in (('frag-emmc', 'KONTIKI2_RAIL_EMMC'), ('frag-touchscreen', 'KONTIKI2_RAIL_TOUCH'),
                            ('frag-wireless', 'KONTIKI2_RAIL_WIRELESS'), ('frag-eink', 'KONTIKI2_RAIL_EINK'),
                            ('frag-eink', 'KONTIKI2_RAIL_EINK_DSI')):
            self.assertIn(f'#define {macro}', (profiles.DTS_DIR / f'{frag}.dtsi').read_text())
        # the stage-0 probe fragment must emit no E-Ink rail group at all
        probe = (profiles.DTS_DIR / 'frag-eink-probe.dtsi').read_text()
        self.assertNotIn('#define KONTIKI2_RAIL_EINK', probe)

    def test_eink_fragment_cannot_arm_high_voltage(self):
        # The shipped fragment must not confirm any VCOM expectation and
        # must not opt into the unverified GRB wire byte order. The I2C8
        # enable lives in bus-blsp-i2c8.dtsi (shared with the stage-0
        # probe fragment), hence 4 remaining "okay" enables here:
        # mdss, mmss_smmu, mdss_dsi0, mdss_dsi0_phy.
        body = (profiles.DTS_DIR / 'frag-eink.dtsi').read_text()
        self.assertNotRegex(body, r'onyx,expected-vcom-dvr\s*=')
        self.assertNotIn('qcom,cmd-rgb-swap-grb;', body)
        self.assertNotIn('regulator-always-on', body)
        self.assertEqual(body.count('status = "okay";'), 4)
        self.assertIn('pmic-wakeup-gpios = <&tlmm 93 GPIO_ACTIVE_HIGH>;', body)
        self.assertIn('pmic-vcom-ctrl-gpios = <&tlmm 106 GPIO_ACTIVE_HIGH>;', body)

    def test_eink_dsi_rail_floors_are_gated(self):
        txt = (profiles.DTS_DIR / 'kontiki2-regulators.dtsi').read_text()
        self.assertIn('#ifdef KONTIKI2_RAIL_EINK_DSI', txt)
        self.assertIn('regulator-min-microvolt = <880000>;', txt)


class TestBootImageCheck(unittest.TestCase):
    def _img(self, cmdline):
        page = 4096
        payload = b'\x1f\x8b' + b'\0' * 30
        h = bytearray(page)
        h[:8] = b'ANDROID!'
        struct.pack_into('<9I', h, 8, len(payload), 0x10008000, 0, 0, 0, 0, 0, page, 0)
        h[64:64 + len(cmdline)] = cmdline.encode()
        padded = payload + b'\0' * (-len(payload) % page)
        return bytes(h) + padded

    def test_cmdline_must_match_plan(self):
        sys.path.insert(0, str(profiles.BOOT))
        import build_mainline_boot as bmb
        base = bmb.MAINLINE_CMDLINE.decode()
        p = PLANS['integrated']
        ok = self._img(base + ' ' + p.cmdline_extra)
        self.assertEqual(checks.boot_image(ok, p, base), [])
        self.assertTrue(checks.boot_image(self._img(base), p, base))
        self.assertTrue(checks.boot_image(self._img(base + ' ' + p.cmdline_extra + ' mmc_core.ro_guard=0'), p, base))


class TestConfigGate(unittest.TestCase):
    def _cfg(self, plan, drop=(), add=()):
        vals, _ = plan.resolve_config()
        vals = dict(vals)
        for d in drop:
            vals.pop(d, None)
        vals.update(dict(add))
        vals['CONFIG_RD_XZ'] = 'y'
        vals['CONFIG_XZ_DEC_ARM64'] = 'y'
        return kconfig.render(vals), vals

    def test_integrated_passes(self):
        txt, vals = self._cfg(PLANS['integrated'])
        self.assertEqual(checks.config_checks(PLANS['integrated'], txt, DOC, vals), [])

    def test_missing_trixie_options_fail(self):
        txt, vals = self._cfg(PLANS['integrated'], drop=['CONFIG_DEVTMPFS', 'CONFIG_CGROUPS'])
        errs = checks.config_checks(PLANS['integrated'], txt, DOC, {**vals, 'CONFIG_DEVTMPFS': 'y'})
        self.assertTrue(any('DEVTMPFS' in e for e in errs))
        self.assertTrue(any('CGROUPS' in e for e in errs))

    def test_weakened_guard_fails(self):
        txt, vals = self._cfg(PLANS['integrated'], add=[('CONFIG_MMC_RO_GUARD_LOCKED', 'n')])
        self.assertTrue(checks.config_checks(PLANS['integrated'], txt, DOC, vals))

    def test_forbidden_options_fail(self):
        for sym in ('CONFIG_PM_AUTOSLEEP', 'CONFIG_CHARGER_QCOM_SMB2', 'CONFIG_MODULES', 'CONFIG_DRM',
                    'CONFIG_SUSPEND', 'CONFIG_HIBERNATION'):
            txt, vals = self._cfg(PLANS['integrated'], add=[(sym, 'y')])
            self.assertTrue(any(sym in e for e in checks.config_checks(PLANS['integrated'], txt, DOC, vals)), sym)

    def test_no_profile_resolves_with_system_suspend(self):
        # Fail-closed suspend policy (docs/suspend/): every profile,
        # wireless included, must resolve with suspend-to-RAM,
        # hibernation and autosleep all off. Regression test for the
        # former wireless.config CONFIG_SUSPEND=y/PM_SLEEP=y, which
        # made experimental-wireless the only suspend-capable image.
        for n, p in PLANS.items():
            vals = p.resolve_config()[0]
            for sym in ('CONFIG_SUSPEND', 'CONFIG_HIBERNATION', 'CONFIG_PM_SLEEP',
                        'CONFIG_PM_AUTOSLEEP'):
                self.assertEqual(vals.get(sym, 'n'), 'n', f'{n}: {sym}')

    def test_charging_monitor_config_passes_and_active_fails(self):
        txt, vals = self._cfg(PLANS['charging-monitor'])
        self.assertEqual(checks.config_checks(PLANS['charging-monitor'], txt, DOC, vals), [])
        txt, vals = self._cfg(PLANS['charging-monitor'],
                              add=[('CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL', 'y')])
        self.assertTrue(any('ACTIVE_EXPERIMENTAL' in e
                            for e in checks.config_checks(PLANS['charging-monitor'], txt, DOC, vals)))

    def test_idle_safe_config_passes(self):
        txt, vals = self._cfg(PLANS['idle-safe'])
        self.assertEqual(checks.config_checks(PLANS['idle-safe'], txt, DOC, vals), [])
        self.assertEqual(vals.get('CONFIG_SUSPEND', 'n'), 'n')
        self.assertEqual(vals.get('CONFIG_PM_AUTOSLEEP', 'n'), 'n')

    def test_storage_in_non_storage_profile_fails(self):
        txt, vals = self._cfg(PLANS['peripherals'], add=[('CONFIG_MMC', 'y')])
        self.assertTrue(checks.config_checks(PLANS['peripherals'], txt, DOC, vals))


class TestLegacyBuildScript(unittest.TestCase):
    def test_refuses_without_opt_in(self):
        import os, subprocess
        env = {k: v for k, v in os.environ.items() if k != 'KONTIKI_LEGACY_BUILD'}
        r = subprocess.run(['bash', str(REPO / 'tools' / 'boot' / 'build_ram_kernel.sh')],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 2, r.stderr)

class TestEvidenceDocsConsistency(unittest.TestCase):
    """K9/B9/Q4: profile data and evidence docs must not overclaim or go stale."""

    def _read(self, rel):
        return (REPO / rel).read_text()

    def test_profile_status_vocabulary_and_integrated_label(self):
        statuses = {n: p.get('status') for n, p in DOC['profiles'].items()}
        allowed = {'VERIFIED_DEVICE', 'COMPONENTS_VERIFIED', 'EXPERIMENTAL', 'BLOCKED'}
        self.assertTrue(set(statuses.values()) <= allowed, statuses)
        self.assertEqual(statuses['integrated'], 'COMPONENTS_VERIFIED')
        profiles_md = self._read('docs/integration/PROFILES.md')
        for word in ('VERIFIED_DEVICE', 'COMPONENTS_VERIFIED', 'VERIFIED_OFFLINE', 'BLOCKED',
                     'EXPERIMENTAL'):
            self.assertIn(word, profiles_md, word)
        row = next(line for line in profiles_md.splitlines()
                   if line.startswith('| `integrated` |'))
        self.assertIn('COMPONENTS_VERIFIED', row)
        self.assertIn('2059c73d', row)
        self.assertIn('VERIFIED_OFFLINE', row)
        self.assertIn('VERIFIED_DEVICE', row)
        self.assertRegex(row, r'2059c73d[^|]*`VERIFIED_DEVICE`|`VERIFIED_DEVICE`[^|]*2059c73d')
        self.assertNotIn('| `VERIFIED_DEVICE` (QA 2026-12-14', row)

    def test_subsystem_status_ties_verified_device_to_old_image(self):
        doc = self._read('docs/integration/SUBSYSTEM_STATUS.md')
        self.assertIn('2059c73d', doc)
        self.assertIn('VERIFIED_OFFLINE', doc)
        self.assertIn('hardware regression', doc)
        self.assertIn('QEMU virt adversary PASS', doc)
        self.assertIn('COMPONENTS_VERIFIED', doc)
        self.assertNotIn('QEMU harness not run', doc)
        self.assertNotIn('239 tests', doc)
        self.assertNotIn('not yet been run', doc)

    def test_pipeline_and_cache_docs_match_shared_cache_reality(self):
        pipeline = self._read('docs/integration/BUILD_PIPELINE.md')
        self.assertIn('cache.shared_src', pipeline)
        self.assertIn('shared read-only', pipeline)
        self.assertIn('tracked_diff_sha256', pipeline)
        self.assertIn('preprocessed', pipeline)
        self.assertNotIn('no shared or\npre-patched source tree is ever read', pipeline)
        self.assertNotIn('QEMU is not installed on the integration host', pipeline)
        self.assertIn('compiled predicate harness', pipeline.lower())
        cache = self._read('docs/integration/BUILD_CACHE_ARCHITECTURE.md')
        for needle in ('tree_sha256', 'full-tree', 'digest', 'sanitized', 'host-tool',
                       'least-recently-used', 'works outside git'):
            self.assertIn(needle, cache, needle)

    def test_qa_runbook_contracts_and_stale_count(self):
        runbook = self._read('tools/qa/FIRST_USE_RUNBOOK.md')
        readme = self._read('tools/qa/README.md')
        self.assertNotIn('172 tests', runbook)
        self.assertNotIn('`FAIL`/`BLOCKED` sessions are terminal', runbook)
        for text in (runbook, readme):
            self.assertIn('pauses', text)
            self.assertIn('reboot_android', text)
            self.assertIn('fresh', text)
            self.assertIn('UNCONFIRMED', text)
        self.assertIn('paused_before_recovery', runbook)
        self.assertIn('paused_before_recovery', readme)

if __name__ == '__main__':
    unittest.main()
