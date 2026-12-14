#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline checks for M8 monitor-only battery artifacts."""
from pathlib import Path
import subprocess
import unittest

BOOT_DIR = Path(__file__).resolve().parent
PATCH = BOOT_DIR / "patches" / "0006-power-supply-qcom-pm660-fg-monitor.patch"


class TestBatteryArtifacts(unittest.TestCase):
    def test_fragment_keeps_charger_disabled(self):
        dts = (BOOT_DIR / "dts" / "frag-battery.dtsi").read_text()
        self.assertIn("charge-full-design-microamp-hours = <3150000>;", dts)
        self.assertIn("voltage-max-design-microvolt = <4350000>;", dts)
        self.assertIn("&pm660_charger {", dts)
        self.assertIn('status = "disabled";', dts.split("&pm660_charger {")[1])
        self.assertIn("&pm660_fg {", dts)
        self.assertIn("&pm660_rradc {", dts)
    def test_config_enables_monitor_only_drivers(self):
        cfg = (BOOT_DIR / "battery.config").read_text()
        for req in ("CONFIG_POWER_SUPPLY=y", "CONFIG_BATTERY_QCOM_PM660_FG=y",
                    "CONFIG_QCOM_SPMI_RRADC=y",
                    "# CONFIG_CHARGER_QCOM_SMB2 is not set"):
            self.assertIn(req, cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y",
                          "CONFIG_CHARGER_QCOM_SMB2=y"):
            self.assertNotIn(forbidden, cfg)

    def test_patch_has_no_forbidden_writes(self):
        txt = PATCH.read_text()
        self.assertIn("qcom_pm660_fg.c", txt)
        self.assertIn("BATTERY_QCOM_PM660_FG", txt)
        # Strip comments/commit-msg: forbidden tokens may be mentioned
        # in prose ("no set_property") but must not appear as code.
        raw = [l[1:] for l in txt.splitlines()
               if l.startswith("+") and not l.startswith("+++")]
        code_lines, in_block = [], False
        for l in raw:
            s = l.strip()
            if in_block:
                if "*/" in s:
                    in_block = False
                    s = s.split("*/", 1)[1]
                else:
                    continue
            if s.startswith("/*"):
                if "*/" not in s[2:]:
                    in_block = True
                continue
            if s.startswith("//"):
                continue
            code_lines.append(s.split("/*")[0])
        code = "\n".join(code_lines)
        for forbidden in ("regmap_write", "regmap_update_bits", ".set_property",
                          "MEM_INTF_IMA_CFG", "fg_profile"):
            self.assertNotIn(forbidden, code,
                             f"monitor-only patch code must not contain {forbidden!r}")
        for req in ("regmap_bulk_read", "POWER_SUPPLY_PROP_CAPACITY",
                    "POWER_SUPPLY_PROP_VOLTAGE_NOW", "POWER_SUPPLY_PROP_CURRENT_NOW",
                    "POWER_SUPPLY_PROP_TEMP", "soc-delta"):
            self.assertIn(req, txt)

    def test_diag_script_syntax_and_readonly(self):
        p = BOOT_DIR / "battery-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        # read-only: no writes/redirection into /sys, no charger controls
        self.assertNotRegex(txt, r">\s*/sys/")
        self.assertNotIn("current_max", txt)
        self.assertNotIn("charge_control", txt)

if __name__ == "__main__":
    unittest.main()
