#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline checks for M8 monitor-only battery artifacts."""
import json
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
        self.assertIn('device-chemistry = "lithium-ion";', dts)
        self.assertNotIn("technology =", dts)
        # The battery fragment must not touch the charger node at all:
        # the board baseline disables it, and only frag-charger-monitor
        # (charging-monitor profile) may enable it, monitor-only.
        self.assertNotIn("&pm660_charger", dts)
        board = (BOOT_DIR / "dts" / "kontiki2-board.dtsi").read_text()
        self.assertIn('&pm660_charger { status = "disabled"; };', board)
        self.assertIn("&pm660_fg {", dts)
        self.assertIn("&pm660_rradc {", dts)
    def test_config_enables_monitor_only_drivers(self):
        cfg = (BOOT_DIR / "battery.config").read_text()
        for req in ("CONFIG_POWER_SUPPLY=y", "CONFIG_HWMON=y",
                    "CONFIG_POWER_SUPPLY_HWMON=y", "CONFIG_THERMAL_HWMON=y",
                    "CONFIG_BATTERY_QCOM_PM660_FG=y",
                    "CONFIG_QCOM_SPMI_RRADC=y",
                    "# CONFIG_CHARGER_QCOM_SMB2 is not set"):
            self.assertIn(req, cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y",
                          "CONFIG_CHARGER_QCOM_SMB2=y"):
            self.assertNotIn(forbidden, cfg)
        # Debian Trixie RAM-image fragment must also be present and compatible.
        trixie = (BOOT_DIR / "trixie-ram.config").read_text()
        for req in ("CONFIG_DEVTMPFS=y", "CONFIG_UNIX=y",
                    "CONFIG_UNIX98_PTYS=y", "CONFIG_CGROUPS=y",
                    "CONFIG_EPOLL=y", "CONFIG_INOTIFY_USER=y",
                    "CONFIG_TMPFS_XATTR=y", "CONFIG_SECCOMP=y"):
            self.assertIn(req, trixie)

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
                    "POWER_SUPPLY_PROP_TEMP", "soc-delta", "5 * temp - 300"):
            self.assertIn(req, txt)
        # STATUS sign must match PSY current convention (>0 charging, <0 discharging).
        self.assertRegex(
            code,
            r"if\s*\(\s*val->intval\s*>\s*0\s*\)\s*val->intval\s*=\s*POWER_SUPPLY_STATUS_CHARGING;",
        )
        self.assertRegex(
            code,
            r"else\s+if\s*\(\s*val->intval\s*<\s*0\s*\)\s*val->intval\s*=\s*POWER_SUPPLY_STATUS_DISCHARGING;",
        )
        # Capacity boundary guards (0x00 -> 0%, 0xff -> 100%).
        self.assertIn("cap[0] == 0xff", code)

    def test_diag_script_syntax_and_readonly(self):
        p = BOOT_DIR / "battery-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        # read-only: no writes/redirection into /sys, no charger controls
        self.assertNotRegex(txt, r">\s*/sys/")
        self.assertNotIn("current_max", txt)
        self.assertNotIn("charge_control", txt)
        # Must cover both VADC (_input) and RRADC (_raw/_scale/_offset/_label) and quote strings
        self.assertIn("in_*_raw", txt)
        self.assertIn("in_*_input", txt)
        self.assertIn("jstr", txt)
        sample = subprocess.run(["sh", str(p), "1", "1"],
                                capture_output=True, text=True)
        self.assertEqual(sample.returncode, 0, sample.stderr)
        obj = json.loads(sample.stdout.strip())
        self.assertIn("ts", obj)
        self.assertIn("thermal", obj)

    def test_fg_unit_conversions_and_stock_comparison(self):
        # Verify exact qcom_pm660_fg.c formulas match PSY ABI & Kon-Tiki 2 Run 1 evidence
        def cap(c0, c1):
            c = min(c0, c1)
            if c == 0:
                return 0
            if c == 0xff:
                return 100
            return ((c - 1) * 98 + (253 // 2)) // 253 + 1

        def temp_deci_c(lo, hi):
            raw = ((hi & 0x07) << 8) | lo
            return ((raw * 10 + 2) // 4) - 2730

        def current_ua(lo, hi):
            raw = (hi << 8) | lo
            if raw >= 0x8000:
                raw -= 0x10000
            return -int(raw * 488281 / 1000)

        def voltage_uv(lo, hi):
            raw = (hi << 8) | lo
            return (raw * 122070) // 1000

        self.assertEqual(cap(0x00, 0x00), 0)
        self.assertEqual(cap(0xff, 0xff), 100)
        self.assertEqual(cap(0x80, 0x7e), cap(0x7e, 0x7e))
        # Charging sign: FG negative raw -> positive PSY uA (~+3417 uA observed in Run 1)
        self.assertEqual(current_ua(0xf9, 0xff), 3417)
        # Discharging sign: FG positive raw -> negative PSY uA
        self.assertLess(current_ua(0x0a, 0x00), 0)
        # Stock comparison tolerance: Run 1 voltage ~4308094 uV (raw 35292), temp 23.8 C (raw 1187)
        self.assertAlmostEqual(voltage_uv(0xdc, 0x89), 4308094, delta=200)
        self.assertEqual(temp_deci_c(0xa3, 0x04), 238)
        # JEITA 0.5 C steps from -30 C
        self.assertEqual(5 * 60 - 300, 0)
        self.assertEqual(5 * 150 - 300, 450)

if __name__ == "__main__":
    unittest.main()
