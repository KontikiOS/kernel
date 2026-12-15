#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Independent final-v2 audit regression tests (kernel patch invariants).

RED tests for source-level findings K1/K2/K3 in KERNEL_AUDIT_FINDINGS.md.
They inspect the exact patches applied by kbuild; no hardware is touched.
"""
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
PATCHES = HERE / 'patches'


def _added(name):
    text = (PATCHES / name).read_text()
    return '\n'.join(l[1:] for l in text.splitlines()
                     if l.startswith('+') and not l.startswith('+++'))


EINK = _added('0015-drm-panel-onyx-k2-eink-link.patch')


def _func(src, start, end=None):
    body = src.split(start, 1)[1]
    return body.split(end, 1)[0] if end else body


class AuditEinkSafetyTests(unittest.TestCase):
    def test_k1_rails_down_does_not_short_circuit_the_second_clear(self):
        """K1: clearing VCOM_EN failing must still attempt clearing EN."""
        down = _func(EINK, 'static int k2_rails_down(', 'static void k2_rails_down_retry(')
        self.assertNotRegex(
            down, r'if\s*\(\s*max_enable_bits\(ctx,\s*0,\s*MAX_VCOM_EN\).*\|\|',
            'K1: short-circuit skips EN clear when VCOM_EN clear fails')

    def test_k1_v3p3_disable_failure_is_not_reported_as_success(self):
        """K1: ENABLE off with V3P3 disable failure must not clear rails_up/return 0."""
        down = _func(EINK, 'static int k2_rails_down(', 'static void k2_rails_down_retry(')
        self.assertNotRegex(
            down, r'if\s*\(ret \|\| disable_ret\)\s*dev_warn\([^;]*;',
            'K1: disable failure is only warned while function returns success')

    def test_k2_teardown_clears_md0_before_rails_down(self):
        """K2: every teardown path must clear MD0 before V3P3/HV rails-down."""
        for start, end in (
            ('static int k2_link_unprepare(', 'static const struct drm_panel_funcs'),
            ('static void k2_link_remove(', 'static void k2_link_shutdown'),
            ('static void k2_link_shutdown(', 'static const struct of_device_id'),
        ):
            body = _func(EINK, start, end)
            clear = body.find('gpiod_set_value_cansleep(ctx->mode0, 0)')
            down = body.find('k2_rails_down(ctx)')
            self.assertNotEqual(clear, -1, f'K2: {start} never clears MD0')
            self.assertLess(clear, down, f'K2: {start} clears MD0 after rails_down')

    def test_k2_remove_shutdown_do_not_drop_bridge_after_unconfirmed_off(self):
        """K2: if rails_off is unconfirmed, bridge supplies must not be cut."""
        for start, end in (
            ('static void k2_link_remove(', 'static void k2_link_shutdown'),
            ('static void k2_link_shutdown(', 'static const struct of_device_id'),
        ):
            body = _func(EINK, start, end)
            # A failed k2_rails_down must branch away before k2_bridge_down.
            self.assertRegex(
                body, r'if\s*\([^)]*k2_rails_down\(ctx\)[^)]*\)[^{]*\{[^}]*return[^}]*\}',
                f'K2: {start} still calls k2_bridge_down after failed rails_down')


class AuditStorageTestCoverage(unittest.TestCase):
    def test_storage_guard_adversary_is_exercised_by_offline_gate(self):
        """Storage guard must have an automated behavioral test in the Python gate."""
        repo = HERE.parents[1]
        py = '\n'.join(p.read_text(errors='replace')
                       for p in (repo / 'tools').rglob('test_*.py')
                       if p.name != 'test_audit_kernel.py')
        self.assertTrue(
            ('emmc_ro_adversary' in py or 'test_emmc_ro_qemu.sh' in py),
            'storage guard C/QEMU adversary is not invoked by tools/run_offline_tests.py')


class AuditDriverCompletenessTests(unittest.TestCase):
    def test_fg_driver_exposes_battery_design_properties_from_binding(self):
        """Battery binding/message promises design properties; verify they exist."""
        fg = _added('0006-power-supply-qcom-pm660-fg-monitor.patch')
        for prop in ('POWER_SUPPLY_PROP_CHARGE_FULL_DESIGN',
                     'POWER_SUPPLY_PROP_VOLTAGE_MIN_DESIGN',
                     'POWER_SUPPLY_PROP_VOLTAGE_MAX_DESIGN'):
            self.assertIn(prop, fg, f'FG driver never reports {prop}')

    def test_aw88194_driver_mutes_and_powers_down_on_remove_shutdown(self):
        """Audio amplifier lifecycle must not leave the speaker amp unmuted."""
        aw = _added('0013-ASoC-codecs-add-aw88194-smart-amplifier.patch')
        self.assertTrue('.remove' in aw or '.shutdown' in aw,
                        'AW88194 i2c driver has no remove/shutdown mute path')


if __name__ == '__main__':
    unittest.main()
