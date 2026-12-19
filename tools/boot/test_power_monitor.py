#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline tests for unified read-only power-monitor-diag.sh."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

BOOT_DIR = Path(__file__).resolve().parent


class TestPowerMonitorDiag(unittest.TestCase):
    def test_syntax_and_readonly(self):
        p = BOOT_DIR / "power-monitor-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        self.assertNotRegex(txt, r">\s*/sys/")
        self.assertNotRegex(txt.replace("2>/dev/null", ""), r">\s*/dev/")
        self.assertNotIn("wakealarm >", txt)

    def test_valid_ndjson_with_mocks(self):
        p = BOOT_DIR / "power-monitor-diag.sh"
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            bat = root / "psy" / "qcom-battery"
            chg = root / "psy" / "pm660-charger"
            hw = root / "hwmon" / "hwmon0"
            tz_ok = root / "thermal" / "thermal_zone0"
            tz_open = root / "thermal" / "thermal_zone1"
            iio = root / "iio" / "iio:device0"
            rtc = root / "rtc" / "rtc0"
            dbg = root / "dbg" / "pm660-charger"
            for d in (bat, chg, hw, tz_ok, tz_open, iio, rtc, dbg):
                d.mkdir(parents=True)

            for k, v in {
                "type": "Battery", "status": "Charging", "present": "1",
                "capacity": "100", "voltage_now": "4308094", "current_now": "3417",
                "temp": "238", "charge_full_design": "3150000", "technology": "Li-ion",
            }.items():
                (bat / k).write_text(v + "\n")
            for k, v in {
                "type": "USB", "online": "1", "status": "Charging",
                "health": "Good", "usb_type": "[SDP] CDP DCP", "current_max": "500000",
                "voltage_now": "5117000", "current_now": "133530",
            }.items():
                (chg / k).write_text(v + "\n")
            (hw / "name").write_text("qcom-battery\n")
            (hw / "in0_input").write_text("4308\n")
            (hw / "temp1_input").write_text("23800\n")
            (tz_ok / "type").write_text("pm660-thermal\n")
            (tz_ok / "temp").write_text("26742\n")
            (tz_open / "type").write_text("pa_therm0\n")
            (tz_open / "temp").write_text("-40000\n")
            (iio / "name").write_text("pm660-rradc\n")
            (iio / "in_voltage0_raw").write_text("262\n")
            (rtc / "name").write_text("pm8xxx_rtc\n")
            (rtc / "time").write_text("12:34:56\n")
            (rtc / "date").write_text("2026-12-18\n")
            (rtc / "since_epoch").write_text("1797597296\n")
            (rtc / "wakealarm").write_text("\n")
            (rtc / "alarm_time").write_text("00:00:00\n")
            (dbg / "typec_status").write_text("ufp_rd_mode=RdStd\ncc_attached=1\nvbus_status=1\n")
            irqs = root / "interrupts"
            irqs.write_text(" 41:  12  spmi-0  soc-delta\n 42:   3  spmi-0  usb-plugin\n 99:   0  other  noop\n")

            env = os.environ.copy()
            env.update({
                "KONTIKI_PSY_ROOT": str(root / "psy"),
                "KONTIKI_HWMON_ROOT": str(root / "hwmon"),
                "KONTIKI_THERMAL_ROOT": str(root / "thermal"),
                "KONTIKI_IIO_ROOT": str(root / "iio"),
                "KONTIKI_RTC_ROOT": str(root / "rtc"),
                "KONTIKI_DEBUG_ROOT": str(root / "dbg"),
                "KONTIKI_PROC_INTERRUPTS": str(irqs),
            })
            out = subprocess.check_output(["sh", str(p), "1", "1"], env=env, text=True)
            obj = json.loads(out.strip())
            self.assertEqual(obj["power_supply"]["qcom-battery"]["current_now"], 3417)
            self.assertEqual(obj["power_supply"]["pm660-charger"]["usb_type"], "[SDP] CDP DCP")
            self.assertEqual(obj["typec_status"]["ufp_rd_mode"], "RdStd")
            self.assertEqual(obj["hwmon"]["hwmon0"]["temp1_input"], 23800)
            self.assertTrue(obj["thermal"]["pm660-thermal"]["valid"])
            self.assertFalse(obj["thermal"]["pa_therm0"]["valid"])
            self.assertEqual(obj["rtc"]["rtc0"]["date"], "2026-12-18")
            self.assertEqual(obj["rtc"]["rtc0"]["since_epoch"], 1797597296)
            self.assertEqual(len(obj["pmic_irqs"]), 2)

            # Missing RTC attributes must emit null with zero stderr noise (BusyBox sh).
            for f in ("name", "time", "date", "since_epoch", "wakealarm", "alarm_time"):
                (rtc / f).unlink()
            res = subprocess.run(["sh", str(p), "1", "1"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(res.stderr, "")
            obj2 = json.loads(res.stdout.strip())
            self.assertIsNone(obj2["rtc"]["rtc0"]["since_epoch"])
            self.assertIsNone(obj2["rtc"]["rtc0"]["date"])


if __name__ == "__main__":
    unittest.main()
