#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the Kon-Tiki 2 M6 frontlight, buttons and LED indicator."""

from pathlib import Path
import unittest


BOOT_DIR = Path(__file__).resolve().parent
PATCHES = (
    "0001-pinctrl-msm-tlmm-diag.patch",
    "0002-backlight-lm3630a-vdd-supply.patch",
    "0003-backlight-lm3630a-max-current.patch",
)


class TestPeripheralArtifacts(unittest.TestCase):
    def test_dts_source_invariants(self):
        d = BOOT_DIR / "dts"
        self.assertIn("gpio-reserved-ranges = <8 4>;", (d / "kontiki2-board.dtsi").read_text())
        raw = "\n".join((d / f).read_text() for f in
                        ("frag-frontlight.dtsi", "frag-buttons-led.dtsi", "rail-onyx-vsys.dtsi"))
        dts = "\n".join(l for l in raw.splitlines() if not l.lstrip().startswith(("//", "*", "/*")))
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

if __name__ == "__main__":
    unittest.main()
