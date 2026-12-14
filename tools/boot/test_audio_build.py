#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for Kon-Tiki 2 audio DTS, patches, configs, ALSA UCM2, and diag script."""

from pathlib import Path
import subprocess
import unittest


BOOT_DIR = Path(__file__).resolve().parent
AUDIO_DIR = BOOT_DIR.parent / "audio"


class TestAudioBringupArtifacts(unittest.TestCase):
    def test_fragment_invariants(self):
        dts = (BOOT_DIR / "dts" / "frag-audio.dtsi").read_text()
        self.assertIn("&lpass_smmu {", dts)
        self.assertIn("&adsp_pil {", dts)
        self.assertIn('firmware-name = "qcom/sdm636/onyx/kontiki2/adsp.mdt";', dts)
        self.assertIn("reg = <SECONDARY_MI2S_RX>;", dts)
        self.assertIn("qcom,sd-lines = <1>;", dts)
        self.assertIn("reg = <MSM_FRONTEND_DAI_MULTIMEDIA1>;", dts)
        self.assertIn('compatible = "awinic,aw88194";', dts)
        self.assertIn("reg = <0x34>;", dts)
        self.assertIn("reset-gpios = <&tlmm 65 GPIO_ACTIVE_LOW>;", dts)
        self.assertIn('firmware-name = "qcom/sdm636/onyx/kontiki2/aw88194_spk";', dts)
        self.assertIn('compatible = "qcom,sdm660-sndcard";', dts)
        self.assertNotIn("gpio-reserved-ranges", dts)
        # bus clock/status are owned by the shared bus fragment (100 kHz stock value)
        self.assertIn("clock-frequency = <100000>;", (BOOT_DIR / "dts" / "bus-blsp-i2c4.dtsi").read_text())

    def test_audio_config_safety(self):
        cfg = (BOOT_DIR / "audio.config").read_text()
        for required in (
            "CONFIG_QCOM_Q6V5_PAS=y",
            "CONFIG_QCOM_PD_MAPPER=y",
            "CONFIG_QCOM_APR=y",
            "CONFIG_ARM_SMMU_QCOM=y",
            "CONFIG_I2C_QUP=y",
            "CONFIG_QCOM_BAM_DMA=y",
            "CONFIG_GPIOLIB=y",
            "CONFIG_SND_SOC_QCOM=y",
            "CONFIG_SND_SOC_QDSP6=y",
            "CONFIG_SND_SOC_SM8250=y",
            "CONFIG_SND_SOC_AW88194=y",
            "# CONFIG_SERIAL_MSM_CONSOLE is not set",
        ):
            self.assertIn(required, cfg)
        for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y", "CONFIG_FB=y"):
            self.assertNotIn(forbidden, cfg)
        # Real timer invariant: SND_TIMER is a promptless tristate in
        # 6.12, so a direct fragment value is silently dropped by
        # Kconfig (the experimental-audio build failure). The settable
        # symbol that selects it is SND_PCM_TIMER.
        self.assertIn("CONFIG_SND_PCM_TIMER=y", cfg)
        self.assertNotIn("CONFIG_SND_TIMER=y", cfg)
        self.assertNotIn("CONFIG_SND_TIMER=m", cfg)

        mod_cfg = (BOOT_DIR / "audio-modules.config").read_text()
        for required_mod in (
            "CONFIG_QCOM_Q6V5_PAS=m",
            "CONFIG_QCOM_PD_MAPPER=m",
            "CONFIG_QCOM_APR=m",
            "CONFIG_SND_SOC_QDSP6=m",
            "CONFIG_SND_SOC_SM8250=m",
            "CONFIG_SND_SOC_AW88194=m",
        ):
            self.assertIn(required_mod, mod_cfg)

    def test_patches_and_alsa_and_shell_scripts(self):
        import json
        series = json.loads((BOOT_DIR / "patches" / "series.json").read_text())["patches"]
        self.assertEqual(len([p for p in series if "audio" in p["groups"]]), 6)

        hifi = (AUDIO_DIR / "ucm2" / "Qualcomm" / "sdm660" / "HiFi.conf").read_text()
        self.assertIn("SEC_MI2S_RX Audio Mixer MultiMedia1", hifi)
        self.assertIn('PlaybackPCM "hw:${CardId},0"', hifi)
        self.assertTrue((AUDIO_DIR / "ucm2" / "conf.d" / "sdm660" / "ONYX BOOX Kon-Tiki 2.conf").is_file())

        for script in (BOOT_DIR / "audio-diag.sh", AUDIO_DIR / "asound-speaker-init.sh"):
            res = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
