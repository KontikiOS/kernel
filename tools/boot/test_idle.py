#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the unified safe idle stage (idle-safe).

Ported from idle-bringup@abb77c9 to the kbuild pipeline: no kernel patch
(mainline PSCI cpuidle + rtc-pm8xxx), the DTS is frag-idle-safe.dtsi, and
the deep-idle variant is intentionally NOT integrated. DTB-level
invariants (exactly one retention state per CPU in the compiled DTB)
live in tools/kbuild/test_dtb.py and checks.idle_retention_only.
"""
import subprocess
import unittest
from pathlib import Path

BOOT_DIR = Path(__file__).resolve().parent


class TestIdleArtifacts(unittest.TestCase):
    def test_config_enables_idle_rtc_without_suspend(self):
        cfg = (BOOT_DIR / "idle.config").read_text()
        for req in ("CONFIG_CPU_IDLE=y", "CONFIG_CPU_IDLE_GOV_MENU=y",
                    "CONFIG_ARM_PSCI_CPUIDLE=y",
                    "# CONFIG_ARM_PSCI_CPUIDLE_DOMAIN is not set",
                    "CONFIG_NO_HZ_IDLE=y", "CONFIG_PM_DEBUG=y",
                    "CONFIG_RTC_CLASS=y", "CONFIG_RTC_DRV_PM8XXX=y",
                    "CONFIG_RTC_INTF_SYSFS=y", "CONFIG_RTC_INTF_PROC=y",
                    "CONFIG_RTC_INTF_DEV=y",
                    "# CONFIG_RTC_HCTOSYS is not set",
                    "# CONFIG_RTC_SYSTOHC is not set",
                    "# CONFIG_SUSPEND is not set",
                    "# CONFIG_PM_AUTOSLEEP is not set"):
            self.assertIn(req, cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y",
                          "CONFIG_SUSPEND=y", "CONFIG_PM_AUTOSLEEP=y",
                          "CONFIG_ARM_PSCI_CPUIDLE_DOMAIN=y"):
            self.assertNotIn(forbidden, cfg)

    def test_frag_is_retention_only(self):
        frag = (BOOT_DIR / "dts" / "frag-idle-safe.dtsi").read_text()
        self.assertEqual(frag.count("&PERF_CPU_SLEEP_0"), 4)
        self.assertEqual(frag.count("&PWR_CPU_SLEEP_0"), 4)
        for deep in ("PERF_CPU_SLEEP_1", "PWR_CPU_SLEEP_1", "CLUSTER_SLEEP"):
            self.assertNotIn(deep, frag)
        self.assertIn("rtc@6000", frag)
        self.assertIn('status = "okay";', frag)
        # no wakeup-source: SUSPEND is off and policy forbids unverified
        # wakeup properties; PON/SW_LID come from the existing fragments.
        self.assertNotIn("wakeup-source;", frag)
        self.assertNotIn("gpio-keys", frag)
        self.assertNotIn("&pon_pwrkey", frag)
        self.assertNotIn("&pon_resin", frag)

    def test_deep_variant_not_integrated(self):
        self.assertFalse((BOOT_DIR / "sdm636-onyx-kontiki2-idle-deep.dts").exists())
        self.assertFalse((BOOT_DIR / "sdm636-onyx-kontiki2-idle.dts").exists())

    def test_diag_script_syntax_and_readonly(self):
        p = BOOT_DIR / "idle-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        self.assertNotRegex(txt, r">\s*/sys/")
        self.assertNotRegex(txt, r"wakealarm[^a-z_]*\s*>")
        self.assertIn("cpuidle/state", txt)
        self.assertIn("wakeup_sources", txt)
        self.assertIn("since_epoch", txt)


if __name__ == "__main__":
    unittest.main()
