#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for Kon-Tiki 2 M4 TLMM diagnostic, minimal reservation, and SW_LID."""

import os
import sys
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


BOOT_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kbuild"))
import inputs  # noqa: E402
import testenv  # noqa: E402
KERNEL_DIR = BOOT_DIR.parent.parent
LINUX_SRC = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "linux-6.12"
LLVM_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "bin"
LLVM_LIB = KERNEL_DIR / "artifacts" / "analysis" / "m3" / "inputs" / "llvm" / "usr" / "lib"
DTC_BIN = KERNEL_DIR / "artifacts" / "analysis" / "m4" / "hall-cdev" / "scripts" / "dtc" / "dtc"


def _find_dtc():
    if DTC_BIN.is_file():
        return DTC_BIN
    for p in (KERNEL_DIR / "artifacts").glob("analysis/**/scripts/dtc/dtc"):
        if p.is_file():
            return p
    return None


class TestGpioLidArtifacts(unittest.TestCase):
    def test_review_dts_control_unchanged(self):
        review = (BOOT_DIR / "sdm636-onyx-kontiki2-review.dts").read_text()
        self.assertIn("gpio-reserved-ranges = <0 114>;", review)

    def test_dts_source_invariants(self):
        diag_dts = (BOOT_DIR / "sdm636-onyx-kontiki2-tlmm-diag.dts").read_text()
        self.assertIn('#include "sdm636-onyx-kontiki2-review.dts"', diag_dts)
        self.assertIn("gpio-reserved-ranges = <8 4>;", diag_dts)

        lid_dts = (BOOT_DIR / "sdm636-onyx-kontiki2-lid.dts").read_text()
        self.assertIn('#include "sdm636-onyx-kontiki2-review.dts"', lid_dts)
        self.assertIn("gpio-reserved-ranges = <8 4>;", lid_dts)
        self.assertIn('compatible = "gpio-keys";', lid_dts)
        self.assertIn("gpios = <&tlmm 105 GPIO_ACTIVE_LOW>;", lid_dts)
        self.assertIn("linux,input-type = <EV_SW>;", lid_dts)
        self.assertIn("linux,code = <SW_LID>;", lid_dts)
        self.assertIn("bias-pull-up;", lid_dts)
        self.assertNotIn("wakeup-source;", lid_dts)

    def test_configs_and_patch_safety(self):
        diag_cfg = (BOOT_DIR / "tlmm-diag.config").read_text()
        self.assertIn("CONFIG_DEBUG_FS=y", diag_cfg)
        self.assertIn("CONFIG_PINCTRL_MSM_TLMM_DIAG=y", diag_cfg)
        self.assertIn("CONFIG_GPIO_CDEV=y", diag_cfg)
        self.assertIn("# CONFIG_GPIO_CDEV_V1 is not set", diag_cfg)

        lid_cfg = (BOOT_DIR / "lid.config").read_text()
        for req in (
            "CONFIG_INPUT=y",
            "CONFIG_INPUT_EVDEV=y",
            "CONFIG_INPUT_KEYBOARD=y",
            "CONFIG_KEYBOARD_GPIO=y",
            "# CONFIG_PM_AUTOSLEEP is not set",
        ):
            self.assertIn(req, lid_cfg)

        for cfg in (diag_cfg, lid_cfg):
            for forbidden in ("CONFIG_BLOCK=y", "CONFIG_MMC=y", "CONFIG_DRM=y", "CONFIG_FB=y", "CONFIG_PM_AUTOSLEEP=y"):
                self.assertNotIn(forbidden, cfg)

        patch_text = (BOOT_DIR / "patches" / "0001-pinctrl-msm-tlmm-diag.patch").read_text()
        self.assertIn("CONFIG_PINCTRL_MSM_TLMM_DIAG", patch_text)
        self.assertIn("msm_readl_ctl(pctrl, g)", patch_text)
        # Ensure msm_gpio_get_direction is never faked
        self.assertIn("return val & BIT(g->oe_bit) ? GPIO_LINE_DIRECTION_OUT :", patch_text)

    def test_shell_scripts_syntax(self):
        for script in (BOOT_DIR / "tlmm-diag.sh", BOOT_DIR / "lid-diag.sh"):
            res = subprocess.run(["sh", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
        for script in (BOOT_DIR / "watch_ncm_ssh.sh", BOOT_DIR / "ssh_reboot_android.sh"):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)

    def test_watcher_reattach_and_reboot_helper(self):
        watcher = (BOOT_DIR / "watch_ncm_ssh.sh").read_text()
        self.assertIn("$'18d1\\n4ee2') need_fastboot_quirk=1 ;;", watcher)
        self.assertIn("$'1d6b\\n0104') need_fastboot_quirk=0 ;;", watcher)
        self.assertIn("reattaching without fastboot quirk", watcher)
        self.assertIn('check_routes "$iface"', watcher)

        reboot_sh = BOOT_DIR / "ssh_reboot_android.sh"
        reboot_txt = reboot_sh.read_text()
        self.assertIn("sync && systemctl reboot --no-block", reboot_txt)
        self.assertIn("device stayed in 1d6b:0104", reboot_txt)
        res = subprocess.run([str(reboot_sh)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 2)
        self.assertIn("usage:", res.stderr)

    def test_compile_and_smoke_lid_probe_if_present(self):
        if testenv.TIER == "static":
            self.skipTest("tier-static: needs pinned inputs")
        LLVM_BIN = testenv.inp().toolchain.root / "bin"
        LLVM_LIB = testenv.inp().toolchain.root / "lib"
        clang = LLVM_BIN / "clang"
        qemu_usr = inputs.find("qemu_user", inputs.load_pins()["qemu_user"])

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{LLVM_LIB}:{env.get('LD_LIBRARY_PATH', '')}"
        env["PATH"] = f"{LLVM_BIN}:{env.get('PATH', '')}"
        with tempfile.TemporaryDirectory() as td:
            bin_path = Path(td) / "lid_probe"
            cc = subprocess.run(
                [
                    str(clang), "--target=aarch64-linux-gnu", "-O2", "-Wall", "-Wextra", "-Werror",
                    "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-static", "-fuse-ld=lld",
                    str(BOOT_DIR / "lid_probe.c"), "-o", str(bin_path),
                ],
                capture_output=True, text=True, env=env,
            )
            self.assertEqual(cc.returncode, 0, cc.stderr)
            u_res = subprocess.run([str(qemu_usr), str(bin_path)], capture_output=True, text=True)
            self.assertEqual(u_res.returncode, 2)
            self.assertIn("usage:", u_res.stderr)
            n_res = subprocess.run([str(qemu_usr), str(bin_path), "/dev/null"], capture_output=True, text=True)
            self.assertEqual(n_res.returncode, 1)

    def test_compile_dtbs_and_dry_run_patch_if_present(self):
        if testenv.TIER == "static":
            self.skipTest("tier-static: needs pinned inputs")
        LINUX_SRC = testenv.pristine()
        LLVM_BIN = testenv.inp().toolchain.root / "bin"
        LLVM_LIB = testenv.inp().toolchain.root / "lib"
        clang = LLVM_BIN / "clang"
        dtc = testenv.dtc()

        env = os.environ.copy()
        env["LD_LIBRARY_PATH"] = f"{LLVM_LIB}:{env.get('LD_LIBRARY_PATH', '')}"

        # Dry-run apply the TLMM diagnostic patch cleanly
        patch_path = BOOT_DIR / "patches" / "0001-pinctrl-msm-tlmm-diag.patch"
        patch_res = subprocess.run(
            ["patch", "--dry-run", "-p1", "-d", str(LINUX_SRC), "-i", str(patch_path)],
            capture_output=True, text=True,
        )
        self.assertEqual(patch_res.returncode, 0, patch_res.stdout + patch_res.stderr)

        # Compile and decompile both new DTS files
        with tempfile.TemporaryDirectory() as td:
            for dts_name, expected_checks in (
                ("sdm636-onyx-kontiki2-tlmm-diag.dts", ["gpio-reserved-ranges = <0x08 0x04>;"]),
                (
                    "sdm636-onyx-kontiki2-lid.dts",
                    [
                        "gpio-reserved-ranges = <0x08 0x04>;",
                        'compatible = "gpio-keys";',
                        "linux,input-type = <0x05>;",
                        "linux,code = <0x00>;",
                        'pins = "gpio105";',
                        "bias-pull-up;",
                    ],
                ),
            ):
                pp = subprocess.run(
                    [
                        str(clang), "-E", "-nostdinc", "-undef", "-D__DTS__",
                        "-x", "assembler-with-cpp",
                        f"-I{LINUX_SRC}/arch/arm64/boot/dts/qcom",
                        f"-I{LINUX_SRC}/include",
                        str(BOOT_DIR / dts_name),
                    ],
                    capture_output=True, text=True, env=env,
                )
                self.assertEqual(pp.returncode, 0, pp.stderr)
                dtb_path = Path(td) / f"{dts_name}.dtb"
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
                for chk in expected_checks:
                    self.assertIn(chk, dec.stdout, f"{dts_name} missing {chk}")
                if dts_name == "sdm636-onyx-kontiki2-lid.dts":
                    self.assertNotIn("wakeup-source", dec.stdout)
                # Ensure dangerous blocks stay disabled
                for dis_node in ("sdhci@c0c4000", "sdhci@c084000", "mdss@c900000"):
                    m = re.search(rf"{dis_node}\s*\{{[^}}]*?status\s*=\s*\"([^\"]+)\"", dec.stdout, re.S)
                    if m:
                        self.assertEqual(m.group(1), "disabled", f"{dts_name}: {dis_node} not disabled")


if __name__ == "__main__":
    unittest.main()
