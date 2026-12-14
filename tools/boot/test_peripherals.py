#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the Kon-Tiki 2 M6 frontlight, buttons and LED indicator."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


BOOT_DIR = Path(__file__).resolve().parent
KERNEL_DIR = BOOT_DIR.parent.parent
LINUX_SRC = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "linux-6.12"
LLVM_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "bin"
LLVM_LIB = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "lib"
DTC_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m4" / "hall-cdev" / "scripts" / "dtc" / "dtc"

DTS_NAME = "sdm636-onyx-kontiki2-peripherals.dts"
PATCHES = (
    "0001-pinctrl-msm-tlmm-diag.patch",
    "0002-backlight-lm3630a-vdd-supply.patch",
    "0003-backlight-lm3630a-max-current.patch",
)


def _find_dtc():
    if DTC_BIN.is_file():
        return DTC_BIN
    for p in (KERNEL_DIR / "artifacts").glob("analysis/**/scripts/dtc/dtc"):
        if p.is_file():
            return p
    return None


def _node(text, name):
    """Own (non-child) lines of every node called `name` in a decompiled DTS."""
    found = []
    for m in re.finditer(rf'^([ \t]*){re.escape(name)} \{{\n((?:\1\t[^\n]*\n)*)', text, re.M):
        found.append(m.group(2))
    return found


class TestPeripheralArtifacts(unittest.TestCase):
    def test_dts_source_invariants(self):
        dts = (BOOT_DIR / DTS_NAME).read_text()

        self.assertIn('#include "sdm636-onyx-kontiki2-review.dts"', dts)
        self.assertIn("gpio-reserved-ranges = <8 4>;", dts)
        # The switched frontlight rail is only ever enabled by its consumer.
        for banned in ("regulator-always-on", "regulator-boot-on", "gpio-hog", "wakeup-source"):
            self.assertNotIn(banned, dts)
        self.assertIn("vdd-supply = <&onyx_vsys>;", dts)
        self.assertIn("gpio = <&tlmm 40 GPIO_ACTIVE_HIGH>;", dts)
        self.assertIn("enable-gpios = <&tlmm 76 GPIO_ACTIVE_HIGH>;", dts)
        self.assertNotIn("KEY_VOLUMEUP", dts)
        self.assertNotIn("gpio-keys", dts)
        self.assertIn("linux,code = <KEY_BACK>;", dts)
        # The frontlight stays dark until userspace sets a brightness.
        self.assertEqual(dts.count("default-brightness = <0>;"), 2)
        self.assertEqual(dts.count("led-max-microamp = <12500>;"), 2)

    def test_config_fragment(self):
        cfg = (BOOT_DIR / "peripherals.config").read_text().splitlines()
        for req in (
            "CONFIG_I2C_QUP=y",
            "CONFIG_PINCTRL_QCOM_SPMI_PMIC=y",
            "CONFIG_BACKLIGHT_CLASS_DEVICE=y",
            "CONFIG_BACKLIGHT_LM3630A=y",
            "CONFIG_LEDS_CLASS_MULTICOLOR=y",
            "CONFIG_LEDS_QCOM_LPG=y",
            "CONFIG_KEYBOARD_GPIO=y",
            "CONFIG_INPUT_PM8941_PWRKEY=y",
            "# CONFIG_PM_AUTOSLEEP is not set",
        ):
            self.assertIn(req, cfg)
        for option in ("BLOCK", "MMC", "MODULES", "DRM", "FB", "PM_AUTOSLEEP"):
            for value in ("y", "m"):
                self.assertNotIn(f"CONFIG_{option}={value}", cfg)

    def test_patches_content_and_safety(self):
        vdd = (BOOT_DIR / "patches" / PATCHES[1]).read_text()
        self.assertIn('devm_regulator_get_enable_optional(&client->dev, "vdd")', vdd)
        self.assertIn("+\tif (rval && rval != -ENODEV)", vdd)
        # VDD must be acquired before the driver raises HWEN.
        self.assertLess(
            vdd.index("devm_regulator_get_enable_optional"), vdd.index("devm_gpiod_get_optional")
        )
        self.assertIn("+  vdd-supply:", vdd)
        curr = (BOOT_DIR / "patches" / PATCHES[2]).read_text()
        self.assertIn("led-max-microamp", curr)
        self.assertIn("pdata->leda_max_curr", curr)
        self.assertIn("pdata->ledb_max_curr", curr)
        self.assertLess(curr.index("REG_I_A"), curr.index("REG_CTRL"))

    def test_compile_dtb_and_dry_run_patches_if_present(self):
        clang = LLVM_BIN / "clang"
        dtc = _find_dtc()
        if not (LINUX_SRC.is_dir() and clang.is_file() and dtc):
            self.skipTest("Local Linux 6.12 / LLVM / dtc inputs not present")

        for name in PATCHES:
            patch_path = BOOT_DIR / "patches" / name
            res = subprocess.run(
                ["patch", "--dry-run", "-p1", "-F0", "-d", str(LINUX_SRC), "-i", str(patch_path)],
                capture_output=True, text=True,
            )
            self.assertEqual(res.returncode, 0, f"{name}: {res.stdout + res.stderr}")

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{LLVM_LIB}:{env.get('LD_LIBRARY_PATH', '')}"
        pp = subprocess.run(
            [
                str(clang), "-E", "-nostdinc", "-undef", "-D__DTS__", "-x", "assembler-with-cpp",
                f"-I{LINUX_SRC}/arch/arm64/boot/dts/qcom", f"-I{LINUX_SRC}/include",
                str(BOOT_DIR / DTS_NAME),
            ],
            capture_output=True, text=True, env=env,
        )
        self.assertEqual(pp.returncode, 0, pp.stderr)
        with tempfile.TemporaryDirectory() as td:
            dtb_path = Path(td) / "board.dtb"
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
        d = dec.stdout

        for chk in (
            "gpio-reserved-ranges = <0x08 0x04>;",
            'compatible = "ti,lm3630a";',
            'compatible = "regulator-fixed";',
            'regulator-name = "onyx-vsys";',
            'regulator-min-microvolt = <0x1b7740>;',
            'regulator-max-microvolt = <0x1b7740>;',
            'linux,code = <0x74>;',
            'linux,code = <0x9e>;',
            'qcom,power-source = <0x01>;',
            'pins = "gpio40";',
        ):
            self.assertTrue(chk in d, f"DTB missing {chk}")
        for prop in ("gpio-hog;", "wakeup-source;", "linux,code = <0x73>;"):
            self.assertFalse(prop in d, f"unexpected {prop}")
        self.assertEqual(d.count("default-brightness = <0x00>;"), 2)
        self.assertEqual(d.count("led-max-microamp = <0x30d4>;"), 2)

        # The frontlight supply must resolve to onyx-vsys, not to some other rail.
        vsys, lm = _node(d, "regulator-onyx-vsys"), _node(d, "lm3630a@38")
        self.assertEqual((len(vsys), len(lm)), (1, 1))
        for prop in ("regulator-always-on;", "regulator-boot-on;"):
            self.assertNotIn(prop, vsys[0])
        supply = re.search(r"vdd-supply = <(0x[0-9a-f]+)>;", lm[0])
        self.assertIsNotNone(supply, "LM3630A has no VDD supply")
        self.assertIn(f"phandle = <{supply[1]}>;", vsys[0])

        # Every node the new drivers bind to must be enabled.
        for name in ("i2c@c1b6000", "pwrkey", "resin", "pwm"):
            nodes = _node(d, name)
            self.assertEqual(len(nodes), 1, f"expected exactly one {name} node")
            self.assertRegex(nodes[0], r'status = "okay";', f"{name} not enabled")

        # Ensure dangerous blocks stay disabled.
        for name in ("mmc@c0c4000", "mmc@c084000", "display-subsystem@c900000"):
            nodes = _node(d, name)
            self.assertEqual(len(nodes), 1, f"expected exactly one {name} node")
            self.assertIn('status = "disabled";', nodes[0], f"{name} not disabled")


if __name__ == "__main__":
    unittest.main()
