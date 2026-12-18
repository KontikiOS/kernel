#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for Kon-Tiki 2 wireless DTS, patches, configs, and diag script."""

from pathlib import Path
import subprocess
import unittest


BOOT_DIR = Path(__file__).resolve().parent


class TestWirelessBringupArtifacts(unittest.TestCase):
    def test_fragment_invariants(self):
        dts = (BOOT_DIR / "dts" / "frag-wireless.dtsi").read_text()
        self.assertIn("#define KONTIKI2_RAIL_WIRELESS", dts)
        self.assertIn("&remoteproc_mss {", dts)
        self.assertIn("&anoc2_smmu {", dts)
        self.assertIn("&wifi {", dts)
        self.assertIn('compatible = "qcom,wcn3990-bt";', dts)
        self.assertIn('firmware-name = "onyx_kontiki2";', dts)
        self.assertNotIn("gpio-reserved-ranges", dts)
        self.assertNotIn("&sdhc_1", dts)

    def test_wireless_config_safety(self):
        cfg = (BOOT_DIR / "wireless.config").read_text()
        self.assertIn("CONFIG_PACKET=y", cfg)
        self.assertIn("CONFIG_ATH10K_SNOC=y", cfg)
        # Real gates in 6.12: WLAN_VENDOR_ATH (ATH_CARDS no longer
        # exists) and MAC80211, which selects CRYPTO_LIB_ARC4 itself.
        # A direct CONFIG_CRYPTO_ARC4=y is dropped unless the obsolete
        # userspace crypto API is enabled, and nothing in-tree needs it.
        self.assertIn("CONFIG_WLAN_VENDOR_ATH=y", cfg)
        self.assertIn("CONFIG_MAC80211=y", cfg)
        self.assertNotIn("CONFIG_ATH_CARDS=y", cfg)
        self.assertNotIn("CONFIG_CRYPTO_ARC4=y", cfg)
        self.assertNotIn("CONFIG_CRYPTO_USER_API_ENABLE_OBSOLETE=y", cfg)
        self.assertIn("CONFIG_BT_HCIUART_QCA=y", cfg)
        self.assertIn("CONFIG_BT_HIDP=y", cfg)
        self.assertIn("CONFIG_INPUT=y", cfg)
        self.assertIn("CONFIG_HID_SUPPORT=y", cfg)
        self.assertIn("CONFIG_UHID=y", cfg)
        self.assertIn("CONFIG_QCOM_PD_MAPPER=y", cfg)
        self.assertIn("CONFIG_QCOM_Q6V5_MSS=y", cfg)
        self.assertIn("CONFIG_QCOM_SOCINFO=y", cfg)
        self.assertIn("CONFIG_CRYPTO_DES=y", cfg)
        self.assertIn("CONFIG_IOMMU_SUPPORT=y", cfg)
        self.assertIn("# CONFIG_SERIAL_MSM_CONSOLE is not set", cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y", "CONFIG_FB=y"):
            self.assertNotIn(forbidden, cfg)

    def test_patches_exist_and_diag_shell_syntax(self):
        import json
        series = json.loads((BOOT_DIR / "patches" / "series.json").read_text())["patches"]
        self.assertEqual(len([p for p in series if "wireless" in p["groups"]]), 5)
        diag = BOOT_DIR / "wireless-diag.sh"
        res = subprocess.run(["sh", "-n", str(diag)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
