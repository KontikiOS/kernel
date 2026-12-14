#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline checks for M8 monitor-only battery artifacts."""
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

BOOT_DIR = Path(__file__).resolve().parent
KERNEL_DIR = BOOT_DIR.parent.parent
LINUX_SRC = KERNEL_DIR / "artifacts" / "analysis" / "m8" / "inputs" / "linux-6.12"
LLVM_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m8" / "inputs" / "llvm" / "usr" / "bin"
LLVM_LIB = KERNEL_DIR / "artifacts" / "analysis" / "m8" / "inputs" / "llvm" / "usr" / "lib"
PATCH = BOOT_DIR / "patches" / "0002-power-supply-qcom-pm660-fg-monitor.patch"


def _find_dtc():
    cand = KERNEL_DIR / "artifacts" / "analysis" / "m8" / "inputs" / "dtc" / "dtc"
    if cand.is_file():
        return cand
    for p in (KERNEL_DIR / "artifacts").glob("analysis/**/scripts/dtc/dtc"):
        if p.is_file():
            return p
    return None


class TestBatteryArtifacts(unittest.TestCase):
    def test_config_enables_monitor_only_drivers(self):
        cfg = (BOOT_DIR / "battery.config").read_text()
        for req in ("CONFIG_POWER_SUPPLY=y", "CONFIG_BATTERY_QCOM_PM660_FG=y",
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

    def test_dts_keeps_charger_disabled_and_reservation(self):
        dts = (BOOT_DIR / "sdm636-onyx-kontiki2-battery.dts").read_text()
        self.assertIn('#include "sdm636-onyx-kontiki2-opp-thermal.dts"', dts)
        self.assertIn("charge-full-design-microamp-hours = <3150000>;", dts)
        self.assertIn("voltage-max-design-microvolt = <4350000>;", dts)
        self.assertIn('device-chemistry = "lithium-ion";', dts)
        self.assertNotIn("technology =", dts)
        self.assertIn("&pm660_charger {", dts)
        self.assertIn('status = "disabled";', dts)
        self.assertIn("&pm660_fg {", dts)
        self.assertIn("&pm660_rradc {", dts)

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

    def test_patch_applies_and_dtb_compiles_if_present(self):
        clang = LLVM_BIN / "clang"
        dtc = _find_dtc()
        if not (LINUX_SRC.is_dir() and clang.is_file() and dtc):
            self.skipTest("Local Linux 6.12 / LLVM / dtc inputs not present")
        # patch must apply cleanly to pristine 6.12
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            for sub in ("drivers/power/supply", "arch/arm64/boot/dts/qcom",
                        "Documentation/devicetree/bindings/power/supply"):
                src = LINUX_SRC / sub
                dst = td / sub
                dst.mkdir(parents=True, exist_ok=True)
                for f in src.iterdir():
                    if f.is_file():
                        (dst / f.name).write_bytes(f.read_bytes())
            res = subprocess.run(
                ["patch", "-p1", "-d", str(td), "-i", str(PATCH)],
                capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertTrue((td / "drivers/power/supply/qcom_pm660_fg.c").is_file())
            # compile board DTB against the patched tree (fg node from pm660.dtsi)
            env = os.environ.copy()
            env["LD_LIBRARY_PATH"] = f"{LLVM_LIB}:{env.get('LD_LIBRARY_PATH', '')}"
            pp = subprocess.run(
                [str(clang), "-E", "-nostdinc", "-undef", "-D__DTS__",
                 "-x", "assembler-with-cpp",
                 f"-I{td}/arch/arm64/boot/dts/qcom", f"-I{LINUX_SRC}/include",
                 str(BOOT_DIR / "sdm636-onyx-kontiki2-battery.dts")],
                capture_output=True, text=True, env=env)
            self.assertEqual(pp.returncode, 0, pp.stderr)
            dtb_path = td / "battery.dtb"
            dtc_res = subprocess.run(
                [str(dtc), "-I", "dts", "-O", "dtb", "-o", str(dtb_path), "-"],
                input=pp.stdout, capture_output=True, text=True)
            self.assertEqual(dtc_res.returncode, 0, dtc_res.stderr)
            dec = subprocess.run(
                [str(dtc), "-q", "-I", "dtb", "-O", "dts", str(dtb_path)],
                capture_output=True, text=True)
            self.assertEqual(dec.returncode, 0, dec.stderr)
            for chk in ("gpio-reserved-ranges = <0x08 0x04>;",
                        'compatible = "qcom,pmi8998-fg";',
                        'compatible = "qcom,pm660-rradc";',
                        'compatible = "simple-battery";'):
                self.assertIn(chk, dec.stdout)
            m = re.search(r"charger@1000\s*\{[^}]*?status\s*=\s*\"([^\"]+)\"", dec.stdout, re.S)
            self.assertIsNotNone(m, "pm660 charger node missing from DTB")
            self.assertEqual(m.group(1), "disabled")


if __name__ == "__main__":
    unittest.main()
