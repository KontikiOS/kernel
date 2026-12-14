#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for Kon-Tiki 2 wireless DTS, patches, configs, and diag script."""

from pathlib import Path
import subprocess
import unittest


BOOT_DIR = Path(__file__).resolve().parent


class TestWirelessBringupArtifacts(unittest.TestCase):
    def test_dts_safety_invariants(self):
        dts = (BOOT_DIR / "sdm636-onyx-kontiki2-wireless.dts").read_text()
        self.assertIn('compatible = "onyx,kontiki2", "qcom,sdm636";', dts)
        self.assertIn("gpio-reserved-ranges = <0 114>;", dts)
        for disabled_node in ("&sdhc_1", "&sdhc_2", "&mdss", "&adreno_gpu", "&venus", "&adsp_pil"):
            self.assertIn(f'{disabled_node} {{ status = "disabled"; }};', dts)
        self.assertIn("&remoteproc_mss {", dts)
        self.assertIn("&wifi {", dts)
        self.assertIn('compatible = "qcom,wcn3990-bt";', dts)
        self.assertIn('firmware-name = "onyx_kontiki2";', dts)

    def test_wireless_config_safety(self):
        cfg = (BOOT_DIR / "wireless.config").read_text()
        self.assertIn("CONFIG_ATH10K_SNOC=y", cfg)
        self.assertIn("CONFIG_BT_HCIUART_QCA=y", cfg)
        self.assertIn("CONFIG_BT_HIDP=y", cfg)
        self.assertIn("CONFIG_INPUT=y", cfg)
        self.assertIn("CONFIG_HID_SUPPORT=y", cfg)
        self.assertIn("CONFIG_UHID=y", cfg)
        self.assertIn("CONFIG_QCOM_PD_MAPPER=y", cfg)
        self.assertIn("CONFIG_QCOM_Q6V5_MSS=y", cfg)
        self.assertIn("CONFIG_IOMMU_SUPPORT=y", cfg)
        self.assertIn("# CONFIG_SERIAL_MSM_CONSOLE is not set", cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y", "CONFIG_FB=y"):
            self.assertNotIn(forbidden, cfg)

    def test_patches_exist_and_diag_shell_syntax(self):
        patches = sorted((BOOT_DIR / "patches").glob("*.patch"))
        self.assertEqual(len(patches), 3)
        diag = BOOT_DIR / "wireless-diag.sh"
        res = subprocess.run(["sh", "-n", str(diag)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
