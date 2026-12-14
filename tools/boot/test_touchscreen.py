#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the Kon-Tiki 2 FT5436 touchscreen bring-up."""

from pathlib import Path
import unittest


BOOT_DIR = Path(__file__).resolve().parent
PATCHES = (
    "0005-touchscreen-edt-ft5x06-ft5436.patch",
)


class TestTouchscreenArtifacts(unittest.TestCase):
    def test_dts_source_invariants(self):
        raw = (BOOT_DIR / "dts" / "frag-touchscreen.dtsi").read_text()
        dts = "\n".join(l for l in raw.splitlines() if not l.lstrip().startswith(("//", "*", "/*")))
        self.assertNotIn("gpio-reserved-ranges", dts)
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

if __name__ == "__main__":
    unittest.main()
