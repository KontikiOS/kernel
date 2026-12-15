#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for the fail-closed suspend policy (docs/suspend/).

System suspend is forbidden in every profile: firmware support for
PSCI SYSTEM_SUSPEND on Kon-Tiki 2 is UNKNOWN and no wakeup source has
been verified end-to-end, so no image may ship with a path into
/sys/power/state. The profile-level resolution tests live in
tools/kbuild/test_static.py (test_no_profile_resolves_with_system_suspend
and the CONFIG_SUSPEND negative control); this suite pins the config
fragments, the profiles.json policy and the read-only diagnostic.
"""
import json
import subprocess
import unittest
from pathlib import Path

BOOT_DIR = Path(__file__).resolve().parent
REPO = BOOT_DIR.parents[1]


class TestSuspendPolicyArtifacts(unittest.TestCase):
    def test_profiles_json_forbids_system_suspend_everywhere(self):
        doc = json.loads((REPO / "integration" / "profiles.json").read_text())
        forb = doc["policy"]["forbid_config"]
        self.assertIn("CONFIG_SUSPEND", forb)
        self.assertIn("CONFIG_HIBERNATION", forb)
        self.assertIn("CONFIG_PM_AUTOSLEEP", forb)
        # No feature may quietly re-allow suspend today; a future
        # reviewed suspend stage must add its own allow entry and
        # pass docs/suspend/ gates first.
        for name, spec in doc["features"].items():
            self.assertNotIn("CONFIG_SUSPEND", spec.get("allow_forbid_config", []), name)

    def test_no_fragment_enables_suspend(self):
        for cfg in BOOT_DIR.glob("*.config"):
            txt = cfg.read_text()
            for line in txt.splitlines():
                stripped = line.strip()
                self.assertNotEqual(stripped, "CONFIG_SUSPEND=y", cfg.name)
                self.assertNotEqual(stripped, "CONFIG_HIBERNATION=y", cfg.name)
                self.assertNotEqual(stripped, "CONFIG_PM_SLEEP=y", cfg.name)
                self.assertNotEqual(stripped, "CONFIG_PM_AUTOSLEEP=y", cfg.name)

    def test_wireless_fragment_keeps_suspend_off(self):
        # Regression: wireless.config used to carry CONFIG_SUSPEND=y /
        # CONFIG_PM_SLEEP=y ("baseline for suspend/resume testing"),
        # making experimental-wireless the only suspend-capable profile.
        txt = (BOOT_DIR / "wireless.config").read_text()
        self.assertIn("# CONFIG_SUSPEND is not set", txt)
        self.assertIn("# CONFIG_HIBERNATION is not set", txt)
        self.assertNotIn("CONFIG_SUSPEND=y", txt)
        self.assertNotIn("CONFIG_PM_SLEEP=y", txt)


class TestSuspendDiag(unittest.TestCase):
    def test_diag_syntax_and_readonly(self):
        p = BOOT_DIR / "suspend-diag.sh"
        res = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        txt = p.read_text()
        # Never enter suspend, never write power knobs, never arm an alarm.
        self.assertNotRegex(txt, r">\s*/sys/power")
        self.assertNotRegex(txt, r">\s*/sys/class/rtc")
        self.assertNotRegex(txt, r"echo[^#\n]*\|\s*tee\s+/sys")
        for key in ("power", "suspend_stats", "wakeup_sources", "wakeup_enabled_devices",
                    "interrupts", "rtc", "power_supply", "udc", "cpuidle_driver"):
            self.assertIn(key, txt)

    def test_diag_emits_valid_ndjson(self):
        p = BOOT_DIR / "suspend-diag.sh"
        res = subprocess.run(["sh", str(p), "1", "1"], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        lines = [l for l in res.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1)
        doc = json.loads(lines[0])
        for key in ("power", "suspend_stats", "wakeup_sources", "power_supply", "rtc"):
            self.assertIn(key, doc)
        # power.state is a plain read: whatever this host/kernel offers
        # (possibly null on a SUSPEND-less build) is reported, not acted on.
        self.assertIn("state", doc["power"])


if __name__ == "__main__":
    unittest.main()
