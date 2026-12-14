#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the Kon-Tiki 2 FT5436 touchscreen bring-up."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


BOOT_DIR = Path(__file__).resolve().parent
# This worktree shares the kernel.git object store; pristine Linux 6.12 and
# LLVM/clang live under the sibling `kernel` worktree's artifacts (same
# layout the M6 peripherals test uses). Fall back to this worktree's own
# artifacts if present.
KERNEL_DIR = BOOT_DIR.parent.parent
_CANDIDATES = [KERNEL_DIR, KERNEL_DIR.parent / "kernel"]


def _find(rel):
    for base in _CANDIDATES:
        p = base / rel
        if p.exists():
            return p
    return _CANDIDATES[0] / rel


LINUX_SRC = _find("artifacts/analysis/m3/inputs/linux-6.12")
LLVM_BIN = _find("artifacts/analysis/m3/inputs/llvm/usr/bin")
LLVM_LIB = _find("artifacts/analysis/m3/inputs/llvm/usr/lib")
DTC_BIN = _find("artifacts/analysis/m4/hall-cdev/scripts/dtc/dtc")

DTS_NAME = "sdm636-onyx-kontiki2-touchscreen.dts"
PATCHES = (
    "0001-touchscreen-edt-ft5x06-ft5436.patch",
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


class TestTouchscreenArtifacts(unittest.TestCase):
    def test_dts_source_invariants(self):
        dts = (BOOT_DIR / DTS_NAME).read_text()

        self.assertIn('#include "sdm636-onyx-kontiki2-review.dts"', dts)
        self.assertIn("gpio-reserved-ranges = <8 4>;", dts)
        # The panel switch rails are only ever enabled by their consumer.
        for banned in ("regulator-always-on", "regulator-boot-on", "gpio-hog",
                       "wakeup-source", "touchscreen-inverted",
                       "touchscreen-swapped"):
            self.assertNotIn(banned, dts.split("touchscreen@08")[0]
                             if "touchscreen@08" in dts else dts)
        # FT5436 must not be aliased to FT5426.
        self.assertNotIn('compatible = "focaltech,ft5426"', dts)
        self.assertIn('compatible = "focaltech,ft5436";', dts)
        self.assertIn("reg = <0x08>;", dts)
        self.assertIn("interrupts = <67 IRQ_TYPE_EDGE_FALLING>;", dts)
        self.assertIn("reset-gpios = <&tlmm 66 GPIO_ACTIVE_LOW>;", dts)
        self.assertIn("vcc-supply = <&ts_vcc>;", dts)
        self.assertIn("iovcc-supply = <&ts_vdd>;", dts)
        self.assertIn("gpio = <&tlmm 61 GPIO_ACTIVE_HIGH>;", dts)
        self.assertIn("gpio = <&tlmm 62 GPIO_ACTIVE_HIGH>;", dts)
        self.assertIn("touchscreen-size-x = <1872>;", dts)
        self.assertIn("touchscreen-size-y = <1404>;", dts)
        self.assertIn('pins = "gpio61", "gpio62", "gpio66", "gpio67";', dts)

    def test_config_fragment(self):
        cfg = (BOOT_DIR / "touchscreen.config").read_text().splitlines()
        for req in (
            "CONFIG_I2C=y",
            "CONFIG_I2C_QUP=y",
            "CONFIG_INPUT=y",
            "CONFIG_INPUT_EVDEV=y",
            "CONFIG_INPUT_TOUCHSCREEN=y",
            "CONFIG_TOUCHSCREEN_EDT_FT5X06=y",
            "# CONFIG_PM_AUTOSLEEP is not set",
        ):
            self.assertIn(req, cfg)
        for option in ("BLOCK", "MMC", "MODULES", "DRM", "FB", "PM_AUTOSLEEP"):
            for value in ("y", "m"):
                self.assertNotIn(f"CONFIG_{option}={value}", cfg)

    def test_patches_content_and_safety(self):
        patch = (BOOT_DIR / "patches" / PATCHES[0]).read_text()
        # FT5436 gets its own chip data (stock probe), not the ft5426 alias.
        self.assertIn('{ .name = "ft5436", .driver_data = (long)&edt_ft5436_data }', patch)
        self.assertIn('{ .compatible = "focaltech,ft5436", .data = &edt_ft5436_data }', patch)
        self.assertIn("+      - focaltech,ft5436", patch)
        self.assertNotIn('+"focaltech,ft5426"', patch)
        self.assertIn("GENERIC_FT", patch)
        # Stock fts_ts probe sequence, FT5436-only.
        for req in (
            "FT5436_REG_CHIP_ID_LO",
            "FT5436_REG_CHIP_ID_HI",
            "edt_ft5436_identify",
            "edt_ft5436_hid2std",
            "edt_ft5436_reset",
            "0xEB",
            "0xA5, 0x09",
            "0x55, 0xAA",
            "FT5436_PROBE_TRIES",
            "touchscreen probe failed at identify",
        ):
            self.assertIn(req, patch, f"patch missing {req}")
        # No firmware-flash path in the added code (header mentions are ok).
        added = "\n".join(l for l in patch.splitlines() if l.startswith("+"))
        for banned in ("fts_fwupg", "upgrade_bin", "0xA0", "0xC0"):
            self.assertNotIn(banned, added)
        # The FT5436 path must not touch the shared upstream identify.
        self.assertNotIn("-error = regmap_bulk_read(tsdata->regmap, 0xBB", patch)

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
            'compatible = "focaltech,ft5436";',
            "reg = <0x08>;",
            "interrupts = <0x43 0x02>;",  # TLMM phandle auto; pin 67 / EDGE_FALLING=2
            "touchscreen-size-x = <0x750>;",
            "touchscreen-size-y = <0x57c>;",
            'compatible = "regulator-fixed";',
            'regulator-name = "ts_vcc";',
            'regulator-name = "ts_vdd";',
            "regulator-min-microvolt = <0x2dc6c0>;",  # 3000000
            "regulator-min-microvolt = <0x1b7740>;",  # 1800000
            'pins = "gpio61", "gpio62", "gpio66", "gpio67";',
        ):
            self.assertTrue(chk in d, f"DTB missing {chk}")
        for prop in ("gpio-hog;", "wakeup-source;"):
            self.assertFalse(prop in d, f"unexpected {prop}")

        # Both supplies must resolve to the GPIO-switch regulators.
        ts = _node(d, "touchscreen@08")
        self.assertEqual(len(ts), 1, "expected exactly one touchscreen@08 node")
        # No explicit status: a child of an "okay" bus with no status
        # property is enabled by default; an explicit "disabled" would fail.
        self.assertNotIn('status = "disabled";', ts[0])
        for prop in ("vcc-supply", "iovcc-supply", "reset-gpios"):
            self.assertIn(prop + " =", ts[0])
        for rail in ("regulator-touch-vcc", "regulator-touch-vdd"):
            nodes = _node(d, rail)
            self.assertEqual(len(nodes), 1, f"expected exactly one {rail} node")
            for prop in ("regulator-always-on;", "regulator-boot-on;"):
                self.assertNotIn(prop, nodes[0])

        # Every node the new driver binds to must be enabled.
        for name in ("i2c@c178000",):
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
