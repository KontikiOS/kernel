#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the Kon-Tiki 2 FT5436 touchscreen bring-up."""

from pathlib import Path
import hashlib
import json
import re
import sys
import unittest


BOOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kbuild"))
import profiles  # noqa: E402
import testenv  # noqa: E402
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

    def test_l11_floor_matches_stock_request_and_ft5436_iovcc_min(self):
        # Stock onyx_tp_regulator_init requests vdd=1.80 V; FT5436 datasheet
        # IOVCC min is 1.8 V. The mainline RPM driver sends the raw DT min as
        # UV, so 1.78 V/non-8mV-step is both out of stock and off-grid.
        dtsi = (BOOT_DIR / "dts" / "kontiki2-regulators.dtsi").read_text()
        blk = dtsi.split("vreg_l11a_1p8: l11 {")[1].split("};")[0]
        self.assertIn("regulator-min-microvolt = <1800000>;", blk)
        self.assertNotIn("regulator-min-microvolt = <1780000>;", blk)
        self.assertEqual((1800000 - 1504000) % 8000, 0)

    def test_stockseq_variant_is_opt_in_and_stock_ordered(self):
        raw = (BOOT_DIR / "dts" / "frag-touchscreen-stockseq.dtsi").read_text()
        dts = "\n".join(l for l in raw.splitlines() if not l.lstrip().startswith(("//", "*", "/*")))
        self.assertEqual(dts.count("kontiki,pre-power-gpio-high;"), 2)
        self.assertIn("&ts_vcc", dts)
        self.assertIn("&ts_vdd", dts)
        self.assertIn("kontiki,ft5436-stockseq;", dts)
        # Normal touchscreen fragment must not enable the experiment.
        base = (BOOT_DIR / "dts" / "frag-touchscreen.dtsi").read_text()
        self.assertNotIn("kontiki,ft5436-stockseq", base)
        self.assertNotIn("kontiki,pre-power-gpio-high", base)
        patch = (BOOT_DIR / "patches" / "0021-touchscreen-ft5436-stockseq-experiment.patch").read_text()
        self.assertIn("kontiki,pre-power-gpio-high", patch)
        self.assertIn("GPIOD_OUT_LOW", patch)
        self.assertIn("GPIOD_OUT_HIGH", patch)

    def test_i2c4_pinctrl_matches_stock(self):
        # stock i2c_4_active: gpio14/15 12 mA + pull-up (not the SoC 2 mA / bias-disable default)
        dts = (BOOT_DIR / "dts" / "bus-blsp-i2c4.dtsi").read_text()
        blk = dts.split("&i2c4_default {")[1].split("};")[0]
        self.assertIn("/delete-property/ bias-disable;", blk)
        self.assertIn("drive-strength = <12>;", blk)
        self.assertIn("bias-pull-up;", blk)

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

    def _added(self, name):
        text = (BOOT_DIR / "patches" / name).read_text()
        return "\n".join(l[1:] for l in text.splitlines()
                         if l.startswith("+") and not l.startswith("+++"))
    def test_chipid_patch_matches_stock(self):
        # stock fts_wait_tp_to_valid: reg 0xA3 then 0x9F; table 0x56/0x82, 0x58/0x22, 0x54/0x22
        added = self._added("0019-touchscreen-ft5436-chipid-stock.patch")
        self.assertIn("#define FT5436_REG_CHIP_ID_HI		0x9F", added)
        self.assertIn("{ 0x54, 0x22, 0x02 }", added)
        self.assertIn("{ 0x56, 0x82, 0x87 }", added)
        self.assertIn("{ 0x58, 0x22, 0x01 }", added)
        # the {0x55,0xAA} boot-id query is not part of the normal identify path
        self.assertNotIn("regmap_bulk_write", added)
        self.assertIn("FT5436_REG_FW_VER		0xA6", added)
    def test_diag_patch_is_read_only(self):
        added = self._added("0020-touchscreen-ft5436-diag.patch")
        self.assertIn("kontiki,ft5436-diag", added)
        for banned in ("regmap_write", "regmap_bulk_write", "writel", "regulator_enable",
                       "regulator_set_voltage", "gpiod_set_value", "gpiod_direction_output",
                       "i2c_transfer", "i2c_smbus"):
            self.assertNotIn(banned, added)
        for req in ("gpiod_get_raw_value_cansleep", "regulator_is_enabled",
                    "pm_runtime_resume_and_get", "readl(b + 0x404)", "ktime_get_boottime_ns",
                    "clk_get_rate", "readl(b + 0x030)", "tsdata->client = client;"):
            self.assertIn(req, added)
        # The first diag call happens before upstream's late client assignment.
        self.assertLess(added.index("tsdata->client = client;"),
                        added.index('edt_ft5436_dg(tsdata, "pre-iovcc")'))
        dts = (BOOT_DIR / "dts" / "frag-touchscreen-diag.dtsi").read_text()
        for req in ("kontiki,ft5436-diag;", "dgl3-supply", "dgl11-supply"):
            self.assertIn(req, dts)
    def test_legacy_l11_minimal_profile_is_isolated(self):
        repo = BOOT_DIR.parents[1]
        doc = json.loads((repo / "integration" / "profiles.json").read_text())
        self.assertEqual(doc["profiles"]["diag-touchscreen-l11"]["features"],
                         ["touchscreen-diag-legacy"])
        self.assertEqual(doc["profiles"]["diag-touchscreen-l11-stockseq"]["features"],
                         ["touchscreen-stockseq-legacy"])
        self.assertEqual(hashlib.sha256(
            (BOOT_DIR / "patches" / "0022-touchscreen-ft5436-diag-legacy.patch").read_bytes()
        ).hexdigest(), "60b5331f687324d17c5c84c0b5a47430951cafd74c8a6767b68c26ac272c7b57")
        legacy = self._added("0022-touchscreen-ft5436-diag-legacy.patch")
        self.assertIn("edt_ft5436_diag", legacy)
        for banned in ("readl", "pm_runtime", "clk_get", "regmap_write",
                       "regmap_bulk_write", "ioremap", "writel"):
            self.assertNotIn(banned, legacy)
        frag = (BOOT_DIR / "dts" / "frag-touchscreen-diag-legacy.dtsi").read_text()
        self.assertIn("kontiki,ft5436-diag;", frag)
        self.assertNotIn("dgl3-supply", frag)
        self.assertNotIn("dgl11-supply", frag)
    def test_legacy_stockseq_patch_is_opt_in(self):
        added = self._added("0023-touchscreen-ft5436-stockseq-legacy.patch")
        self.assertIn("kontiki,pre-power-gpio-high", added)
        self.assertIn("kontiki,ft5436-stockseq", added)
        self.assertIn("GPIOD_OUT_LOW", added)
        self.assertIn("GPIOD_OUT_HIGH", added)
@testenv.needs_inputs
class TestTouchscreenEffectiveTree(unittest.TestCase):
    """K8: assert the effective patched edt-ft5x06.c, not only patch text."""

    def _effective(self, profile):
        plan = profiles.get(profile)
        tree = testenv.patched_tree(plan.patch_groups)
        return (tree / 'drivers/input/touchscreen/edt-ft5x06.c').read_text()

    def test_touchscreen_profile_has_stock_chipid_final_sequence(self):
        src = self._effective('experimental-touchscreen')
        self.assertRegex(src, r'#define\s+FT5436_REG_CHIP_ID_HI\s+0x9F')
        self.assertRegex(src, r'#define\s+FT5436_REG_FW_VER\s+0xA6')
        self.assertIn('{ 0x54, 0x22, 0x02 }', src)
        self.assertIn('{ 0x56, 0x82, 0x87 }', src)
        self.assertNotIn('0x55, 0xAA', src)
        self.assertNotIn('(u8[]){ 0x55, 0xAA }', src)

    def test_legacy_profile_keeps_legacy_sequence(self):
        src = self._effective('diag-touchscreen-l11')
        self.assertRegex(src, r'#define\s+FT5436_REG_CHIP_ID_HI\s+0xA4')
        self.assertIn('0x55, 0xAA', src)
        self.assertIn('{ 0x54, 0x22, 0x22 }', src)


if __name__ == "__main__":
    unittest.main()
