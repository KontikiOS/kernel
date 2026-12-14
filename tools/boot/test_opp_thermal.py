#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for Kon-Tiki 2 M5 Stage-1 OPP, RPM-SMD, regulators, and thermal setup."""

import os
import sys
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


BOOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kbuild"))
import testenv  # noqa: E402
KERNEL_DIR = BOOT_DIR.parent.parent
LINUX_SRC = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "linux-6.12"
LLVM_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "bin"
LLVM_LIB = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "lib"


def _find_dtc():
    for p in (KERNEL_DIR / "artifacts").glob("analysis/**/scripts/dtc/dtc"):
        if p.is_file():
            return p
    return None


class TestOppThermalArtifacts(unittest.TestCase):
    def test_opp_thermal_config_and_dts_invariants(self):
        cfg = (BOOT_DIR / "opp-thermal.config").read_text()
        for req in (
            "CONFIG_CPU_FREQ=y",
            "CONFIG_CPUFREQ_DT=y",
            "CONFIG_THERMAL=y",
            "CONFIG_QCOM_TSENS=y",
            "CONFIG_QCOM_SPMI_ADC5=y",
            "CONFIG_QCOM_SPMI_TEMP_ALARM=y",
            "# CONFIG_REGULATOR_QCOM_SPMI is not set",
        ):
            self.assertIn(req, cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y", "CONFIG_FB=y", "CONFIG_PM_AUTOSLEEP=y"):
            self.assertNotIn(forbidden, cfg)

        dts = (BOOT_DIR / "sdm636-onyx-kontiki2-opp-thermal.dts").read_text()
        self.assertIn('#include "sdm636-onyx-kontiki2-review.dts"', dts)
        self.assertIn("gpio-reserved-ranges = <8 4>;", dts)

    def test_diag_script_syntax(self):
        res = subprocess.run(["sh", "-n", str(BOOT_DIR / "opp-thermal-diag.sh")], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_compile_opp_thermal_dtb_if_present(self):
        if testenv.TIER == "static":
            self.skipTest("tier-static: needs pinned inputs")
        LINUX_SRC = testenv.pristine()
        LLVM_BIN = testenv.inp().toolchain.root / "bin"
        LLVM_LIB = testenv.inp().toolchain.root / "lib"
        clang = LLVM_BIN / "clang"
        dtc = testenv.dtc()

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{LLVM_LIB}:{env.get('LD_LIBRARY_PATH', '')}"
        with tempfile.TemporaryDirectory() as td:
            pp = subprocess.run(
                [
                    str(clang), "-E", "-nostdinc", "-undef", "-D__DTS__",
                    "-x", "assembler-with-cpp",
                    f"-I{LINUX_SRC}/arch/arm64/boot/dts/qcom",
                    f"-I{LINUX_SRC}/include",
                    str(BOOT_DIR / "sdm636-onyx-kontiki2-opp-thermal.dts"),
                ],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(pp.returncode, 0, pp.stderr)
            dtb_path = Path(td) / "opp-thermal.dtb"
            dtc_res = subprocess.run(
                [str(dtc), "-I", "dts", "-O", "dtb", "-o", str(dtb_path), "-"],
                input=pp.stdout, capture_output=True, text=True,
            )
            self.assertEqual(dtc_res.returncode, 0, dtc_res.stderr)
            dec = subprocess.run(
                [str(dtc), "-q", "-I", "dtb", "-O", "dts", str(dtb_path)],
                capture_output=True, text=True,
            )
            self.assertEqual(dec.returncode, 0, dec.stderr)
            for chk in (
                "gpio-reserved-ranges = <0x08 0x04>;",
                'compatible = "qcom,sdm660-rpmpd";',
                'compatible = "qcom,sdm630-tsens", "qcom,tsens-v2";',
                'compatible = "qcom,spmi-temp-alarm";',
                'compatible = "qcom,spmi-adc-rev2";',
            ):
                self.assertIn(chk, dec.stdout)
            for dis_node in ("sdhci@c0c4000", "sdhci@c084000", "mdss@c900000", "adreno_gpu"):
                m = re.search(rf"{dis_node}\s*\{{[^}}]*?status\s*=\s*\"([^\"]+)\"", dec.stdout, re.S)
                if m:
                    self.assertEqual(m.group(1), "disabled", f"{dis_node} not disabled")


if __name__ == "__main__":
    unittest.main()
