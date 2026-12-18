#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the unified monitor-only SMB2 charger (charging-monitor).

Ported from charger-bringup@691d48a to the kbuild pipeline: the patch is
0014 (group charger-monitor), the DTS is frag-charger-monitor.dtsi, and
the active-charging DTS/config are intentionally NOT integrated. DTB-level
invariants live in tools/kbuild/test_dtb.py; here we pin the source-level
facts those checks rely on, with no skips.
"""
import json
import subprocess
import unittest
from pathlib import Path

BOOT_DIR = Path(__file__).resolve().parent
PATCH = BOOT_DIR / "patches" / "0014-power-supply-qcom-smb2-monitor.patch"


class TestChargerArtifacts(unittest.TestCase):
    def test_config_monitor_default_active_compiled_out(self):
        cfg = (BOOT_DIR / "charger.config").read_text()
        self.assertIn("CONFIG_CHARGER_QCOM_SMB2=y", cfg)
        self.assertIn("# CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL is not set", cfg)
        # battery-only profile keeps the driver off
        batt = (BOOT_DIR / "battery.config").read_text()
        self.assertIn("# CONFIG_CHARGER_QCOM_SMB2 is not set", batt)

    def test_active_variant_not_integrated(self):
        # The experimental active fragment/DTS from the bring-up branch
        # must not exist as a buildable artifact in the unified tree.
        self.assertFalse((BOOT_DIR / "charger-active.config").exists())
        self.assertFalse((BOOT_DIR / "sdm636-onyx-kontiki2-charger-active.dts").exists())
        self.assertFalse((BOOT_DIR / "sdm636-onyx-kontiki2-charger.dts").exists())

    def test_frag_is_monitor_only(self):
        frag = (BOOT_DIR / "dts" / "frag-charger-monitor.dtsi").read_text()
        self.assertIn("&pm660_charger {", frag)
        self.assertIn('status = "okay";', frag)
        self.assertIn("qcom,monitor-only;", frag)
        self.assertNotIn("qcom,active-charging-experimental;", frag)
        self.assertIn("monitored-battery = <&battery>;", frag)
        # battery fragment no longer touches the charger node, so the
        # board baseline (disabled) is overridden exactly once, here.
        batt = (BOOT_DIR / "dts" / "frag-battery.dtsi").read_text()
        self.assertNotIn("&pm660_charger", batt)
        board = (BOOT_DIR / "dts" / "kontiki2-board.dtsi").read_text()
        self.assertIn('&pm660_charger { status = "disabled"; };', board)

    def test_diag_readonly(self):
        import os
        import tempfile
        p = BOOT_DIR / "charger-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        self.assertNotRegex(txt, r">\s*/sys/")
        self.assertNotRegex(txt, r"\btee\b|\bdd\b")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            chg = root / "psy" / "pm660-charger"
            chg.mkdir(parents=True)
            for k, v in {
                "type": "USB",
                "online": "1",
                "status": "Charging",
                "health": "Good",
                "usb_type": "Unknown [SDP] CDP DCP",
                "current_max": "500000",
                "voltage_now": "5117000",
                "manufacturer": "Qualcomm",
                "model_name": "pm660",
            }.items():
                (chg / k).write_text(v + "\n")
            dbg = root / "dbg" / "pm660-charger"
            dbg.mkdir(parents=True)
            (dbg / "typec_status").write_text("ufp_rd_mode=RdStd\ncc_attached=1\nicl_status_ua=500000\n")
            env = os.environ.copy()
            env["KONTIKI_PSY_ROOT"] = str(root / "psy")
            env["KONTIKI_DEBUG_ROOT"] = str(root / "dbg")
            out = subprocess.check_output(["sh", str(p), "1", "1"], env=env, text=True)
            obj = json.loads(out.strip())
            self.assertEqual(obj["charger_psy"]["status"], "Charging")
            self.assertEqual(obj["charger_psy"]["usb_type"], "Unknown [SDP] CDP DCP")
            self.assertEqual(obj["charger_psy"]["current_max"], 500000)
            self.assertEqual(obj["typec_status"]["ufp_rd_mode"], "RdStd")
            self.assertEqual(obj["typec_status"]["cc_attached"], 1)

    def test_patch_monitor_structure(self):
        txt = PATCH.read_text()
        for req in ("qcom,monitor-only", "qcom,active-charging-experimental",
                    "CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL", "monitor_only",
                    "desc->set_property = NULL", "smb2_get_prop_usb_online"):
            self.assertIn(req, txt)
        # health evaluated as a bitmask, not an exact-match switch
        self.assertIn("stat & CHARGER_ERROR_STATUS_BAT_OV_BIT", txt)
        self.assertNotIn("+	case CHARGER_ERROR_STATUS_BAT_OV_BIT:", txt)
        # default is monitor-only; every control write sits behind the gate
        self.assertIn("chip->monitor_only = !active;", txt)
        self.assertIn("if (!chip->monitor_only) {", txt)

    def test_series_entry(self):
        series = json.loads((BOOT_DIR / "patches" / "series.json").read_text())["patches"]
        entries = [p for p in series if "charger-monitor" in p["groups"]]
        self.assertEqual([p["file"] for p in entries],
                         ["0014-power-supply-qcom-smb2-monitor.patch",
                          "0028-power-supply-qcom-smb2-typec-monitor.patch"])
        # the patches must apply in order after the battery patch they build on
        files = [p["file"] for p in series]
        self.assertLess(files.index("0006-power-supply-qcom-pm660-fg-monitor.patch"),
                        files.index("0014-power-supply-qcom-smb2-monitor.patch"))
        self.assertLess(files.index("0014-power-supply-qcom-smb2-monitor.patch"),
                        files.index("0028-power-supply-qcom-smb2-typec-monitor.patch"))

    def test_typec_patch_has_no_writes(self):
        p28 = (BOOT_DIR / "patches" / "0028-power-supply-qcom-smb2-typec-monitor.patch").read_text()
        added = "\n".join(l[1:] for l in p28.splitlines() if l.startswith("+") and not l.startswith("+++"))
        for forbidden in ("regmap_write", "regmap_update_bits", ".set_property", "debugfs_create_file(\"typec_status\", 06", "0644"):
            self.assertNotIn(forbidden, added)
        self.assertIn("0444", added)
        self.assertIn("smb2_get_prop_usb_online", added)


if __name__ == "__main__":
    unittest.main()
