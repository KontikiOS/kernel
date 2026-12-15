#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline tests for the QA orchestrator. Fixture replays only: no device,
no adb/fastboot/ssh binaries are ever invoked (MockTransport). Negative
scenarios must end FAIL/BLOCKED — never PASS."""
import fcntl
import io
import json
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa                      # noqa: E402
import transports as T         # noqa: E402

FIXTURES = HERE / "fixtures"
SERIAL = "<device-serial-redacted>"


def make_config(path, profile):
    doc = json.loads((HERE.parent.parent / "integration" / "profiles.json").read_text())
    pol = doc["policy"]
    syms = list(pol["debian_required_config"])
    info = qa.profile_info(profile)
    if "emmc-ro" in info["features"]:
        syms += pol["storage_requires_config"]
    Path(path).write_text("".join(f"{s}\n" for s in syms))
    return str(path)


class QaProfileClassTest(unittest.TestCase):
    """QA classes must match the real kbuild profiles (no stale or missing entries)."""
    RISKY = {"touchscreen", "touchscreen-diag", "touchscreen-stockseq", "eink", "dvfs-ro",
             "wireless", "audio", "idle-safe", "charger-monitor"}

    def test_overlay_covers_every_buildable_kbuild_profile(self):
        doc = json.loads((HERE.parent.parent / "integration" / "profiles.json").read_text())
        over = json.loads((HERE / "qa_profiles.json").read_text())["profiles"]
        buildable = {n for n, p in doc["profiles"].items() if p.get("status") != "BLOCKED"}
        self.assertEqual(buildable, set(over))

    def test_safe_readonly_never_contains_risky_features(self):
        for n in qa.all_profiles():
            info = qa.profile_info(n)
            if info["safety"] == "SAFE_READONLY":
                self.assertFalse(self.RISKY & set(info["features"]), n)

    def test_no_profile_is_auto_forbidden_or_unsafe_by_default(self):
        self.assertEqual(qa.profile_info("diag-touchscreen-stockseq")["safety"], "SUPERVISED_EXPERIMENTAL")
        self.assertEqual(qa.profile_info("experimental-dvfs-ro")["safety"], "SUPERVISED_EXPERIMENTAL")


class QaTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="qa-test-"))
        self.out_root = self.tmp / "runs"
        self.image = self.tmp / "kontiki2-test.img"
        self.image.write_bytes(b"fake-ram-boot-image" * 64)
        self.sha = qa._sha256(self.image)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def plan_for(self, profile, fixture, mutate=None):
        plan = {"profile": profile, "image": str(self.image),
                "expected_sha256": self.sha, "expected_serial": SERIAL,
                "kernel_config": make_config(self.tmp / f"{profile}.config", profile),
                "steps": qa.default_steps(profile, qa.profile_info(profile)["features"])}
        # keep virtual waits short
        for st in plan["steps"]:
            if st["type"] == "wait_ssh":
                st["timeout_s"] = 5
            if st["type"] == "soak":
                st["interval_s"] = 0
        if mutate:
            mutate(plan)
        return plan

    def run_fixture(self, fixture, profile, transport=None, mutate=None, **kw):
        plan = self.plan_for(profile, fixture, mutate)
        mock = transport or T.MockTransport(FIXTURES / fixture)
        report = qa.execute_plan(plan, mock, self.out_root, mode="mock", **kw)
        return report, mock

    @staticmethod
    def check(report, cid):
        return next(c for c in report["checks"] if c["id"] == cid)

    # -- required scenarios ---------------------------------------------------
    def test_integrated_pass(self):
        report, mock = self.run_fixture("integrated-pass", "integrated")
        self.assertEqual(report["overall_status"], "PASS", report["checks"])
        for cid in ("emmc_ro_guard_locked", "emmc_hs400", "frontlight_dark_at_boot",
                    "thermal_zones_plausible", "return_to_android", "frontlight_visual"):
            self.assertEqual(self.check(report, cid)["status"], "PASS", cid)
        self.assertEqual(len(mock.fastboot_calls), 1)
        sess = self.out_root / report["session_id"]
        for name in ("report.json", "report.md", "manifest.json", "session.json"):
            self.assertTrue((sess / name).exists(), name)
        self.assertTrue((sess / "evidence" / "dmesg.txt").exists())

    def test_touchscreen_enxio_fails_probe_dependents_blocked(self):
        report, _ = self.run_fixture("touchscreen-enxio", "experimental-touchscreen")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "ft5436_probe")["status"], "FAIL")
        self.assertEqual(self.check(report, "ft5436_input_device")["status"], "BLOCKED")
        self.assertEqual(self.check(report, "touch_gestures")["status"], "BLOCKED")

    def test_usb_disconnect_blocked(self):
        report, _ = self.run_fixture("usb-disconnect", "integrated")
        self.assertEqual(report["overall_status"], "BLOCKED")
        self.assertEqual(self.check(report, "ssh_session")["status"], "BLOCKED")

    def test_ssh_reconnect_fail_on_reboot(self):
        report, _ = self.run_fixture("ssh-reconnect-fail", "integrated")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "return_to_android")["status"], "FAIL")

    def test_sha_mismatch_never_boots(self):
        report, mock = self.run_fixture(
            "integrated-pass", "integrated",
            mutate=lambda p: p.update(expected_sha256="0" * 64))
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "artifact_sha")["status"], "FAIL")
        self.assertEqual(mock.fastboot_calls, [], "device must not be touched on SHA mismatch")

    def test_unexpected_device_identity_never_boots(self):
        report, mock = self.run_fixture("identity-mismatch", "integrated")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "device_identity")["status"], "FAIL")
        self.assertEqual(mock.fastboot_calls, [])

    def test_unexpected_dmesg_error_fails(self):
        report, _ = self.run_fixture("integrated-dmesg-error", "integrated")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "dmesg_no_fatal")["status"], "FAIL")

    def test_missing_telemetry_blocked_not_pass(self):
        report, _ = self.run_fixture("missing-telemetry", "integrated")
        self.assertEqual(report["overall_status"], "BLOCKED")
        self.assertEqual(self.check(report, "thermal_zones_plausible")["status"], "BLOCKED")
        self.assertEqual(self.check(report, "emmc_ro_guard_locked")["status"], "BLOCKED")

    def test_failed_return_to_android(self):
        report, _ = self.run_fixture("return-android-fail", "integrated")
        self.assertEqual(report["overall_status"], "FAIL")
        self.assertEqual(self.check(report, "return_to_android")["status"], "FAIL")
        self.assertEqual(report["recovery"]["status"], "failed")

    # -- profile-specific positives --------------------------------------------
    def test_battery_profile_passes_monitor_only(self):
        report, _ = self.run_fixture("battery-pass", "experimental-battery")
        self.assertEqual(report["overall_status"], "PASS", report["checks"])
        self.assertEqual(self.check(report, "psy_battery_telemetry")["status"], "PASS")
        self.assertEqual(self.check(report, "no_active_charging")["status"], "PASS")
        self.assertEqual(self.check(report, "battery_current_sign")["status"], "SKIPPED")

    def test_idle_rtc_profile(self):
        report, _ = self.run_fixture("idle-rtc-pass", "idle-safe")
        self.assertEqual(report["overall_status"], "PASS", report["checks"])
        self.assertEqual(self.check(report, "rtc_present")["status"], "PASS")
        self.assertEqual(self.check(report, "cpuidle_retention_only")["status"], "PASS")

    def test_wireless_profile(self):
        report, _ = self.run_fixture("wireless-pass", "experimental-wireless")
        self.assertEqual(report["overall_status"], "PASS", report["checks"])
        self.assertEqual(self.check(report, "wcn_firmware_ok")["status"], "PASS")

    # -- safety ------------------------------------------------------------------
    def test_forbidden_and_arbitrary_steps_rejected(self):
        for bad in ({"type": "flash"}, {"type": "erase"}, {"type": "hv_frame"},
                    {"type": "active_charging"}, {"type": "suspend"},
                    {"type": "run_command", "command": "id"}, {"type": "boot", "command": "id"}):
            plan = self.plan_for("integrated", "integrated-pass")
            plan["steps"] = [bad]
            with self.assertRaises(qa.RefusedError, msg=str(bad)):
                qa.validate_plan(plan)

    def test_real_transport_requires_explicit_authorization(self):
        plan = self.plan_for("integrated", "integrated-pass")
        info = qa.profile_info("integrated")
        with self.assertRaises(qa.RefusedError):
            qa.authorize_real(plan, info, None, None, False)
        with self.assertRaises(qa.RefusedError):
            qa.authorize_real(plan, info, "integrated", "0" * 64, False)
        qa.authorize_real(plan, info, "integrated", self.sha, False)  # must not raise
        plan2 = self.plan_for("experimental-touchscreen", "touchscreen-enxio")
        info2 = qa.profile_info("experimental-touchscreen")
        with self.assertRaises(qa.RefusedError):  # supervised needs the extra flag
            qa.authorize_real(plan2, info2, "experimental-touchscreen", self.sha, False)
        qa.authorize_real(plan2, info2, "experimental-touchscreen", self.sha, True)

    def test_device_lock_is_exclusive(self):
        self.out_root.mkdir(parents=True, exist_ok=True)
        lock = open(self.out_root / ".device.lock", "a+")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            plan = self.plan_for("integrated", "integrated-pass")
            with self.assertRaises(qa.RefusedError):
                qa.execute_plan(plan, T.MockTransport(FIXTURES / "integrated-pass"),
                                self.out_root, mode="mock")
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def test_dry_run_is_default_and_touches_nothing(self):
        plan = self.plan_for("integrated", "integrated-pass")
        plan_path = self.tmp / "plan.json"
        plan_path.write_text(json.dumps(plan))
        buf = io.StringIO()
        with redirect_stdout(buf), redirect_stderr(io.StringIO()):
            rc = qa.main(["run", "--plan", str(plan_path)])
        self.assertEqual(rc, 0)
        self.assertIn("dry-run", buf.getvalue())
        self.assertFalse((self.tmp / "runs").exists())

    def test_real_without_authorization_refused_exit2(self):
        plan = self.plan_for("integrated", "integrated-pass")
        plan_path = self.tmp / "plan.json"
        plan_path.write_text(json.dumps(plan))
        with redirect_stderr(io.StringIO()):
            rc = qa.main(["run", "--plan", str(plan_path), "--real",
                          "--out-root", str(self.tmp / "runs")])
        self.assertEqual(rc, 2)

    # -- abort / resume -------------------------------------------------------------
    def test_abort_attempts_recovery(self):
        fix = self.tmp / "abort-fix"
        shutil.copytree(FIXTURES / "integrated-pass", fix)
        (fix / "meta.json").write_text(json.dumps({"serial": SERIAL, "abort_on_key": "dmesg"}))
        plan = self.plan_for("integrated", "integrated-pass")
        mock = T.MockTransport(fix)
        report = qa.execute_plan(plan, mock, self.out_root, mode="mock")
        self.assertEqual(report["overall_status"], "ABORTED")
        self.assertIn(("ssh_reboot_android", 30), mock.calls)
        self.assertEqual(report["recovery"]["status"], "ok")

    def test_resume_after_waiting_for_user(self):
        fix = self.tmp / "resume-fix"
        shutil.copytree(FIXTURES / "integrated-pass", fix)
        (fix / "user_confirmations.json").write_text(
            json.dumps({"frontlight_visual": True, "buttons_physical": True}))  # led missing
        report1, _ = self.run_fixture("integrated-pass", "integrated",
                                      transport=T.MockTransport(fix))
        self.assertEqual(report1["overall_status"], "WAITING_FOR_USER")
        session_dir = self.out_root / report1["session_id"]
        # operator answers now; resume with a fresh transport over the same fixture data
        plan = self.plan_for("integrated", "integrated-pass")
        (fix / "user_confirmations.json").write_text(json.dumps(
            {"frontlight_visual": True, "led_visual": True, "buttons_physical": True}))
        with redirect_stderr(io.StringIO()):
            report2 = qa.execute_plan(plan, T.MockTransport(fix), self.out_root,
                                      mode="mock", resume_dir=session_dir)
        self.assertEqual(report2["overall_status"], "PASS", report2["checks"])
        self.assertEqual(report2["session_id"], report1["session_id"])

    # -- compare / campaign -------------------------------------------------------------
    def test_compare_detects_regression(self):
        old = {"profile": "integrated", "overall_status": "PASS", "session_id": "a",
               "checks": [{"id": "x", "status": "PASS"}, {"id": "y", "status": "PASS"}]}
        new = {"profile": "integrated", "overall_status": "FAIL", "session_id": "b",
               "checks": [{"id": "x", "status": "FAIL"}, {"id": "y", "status": "PASS"}]}
        _md, regressions = qa.compare_reports(old, new)
        self.assertEqual(regressions, ["x"])
        p_old, p_new = self.tmp / "old.json", self.tmp / "new.json"
        p_old.write_text(json.dumps(old)); p_new.write_text(json.dumps(new))
        with redirect_stderr(io.StringIO()):
            self.assertEqual(qa.main(["compare", str(p_old), str(p_new), "--out", str(self.tmp / "c.md")]), 1)
            self.assertEqual(qa.main(["compare", str(p_old), str(p_old), "--out", str(self.tmp / "c2.md")]), 0)

    def test_campaign_stops_on_fail_unless_continuing(self):
        def write_plan(name, fixture, profile):
            p = self.plan_for(profile, fixture)
            path = self.tmp / f"{name}.json"
            path.write_text(json.dumps(p))
            return str(path)
        p1 = write_plan("bad", "integrated-dmesg-error", "integrated")
        p2 = write_plan("good", "integrated-pass", "integrated")
        cfg = self.tmp / "campaign.json"
        cfg.write_text(json.dumps({"name": "t", "continue_on_fail": False, "runs": [
            {"plan": p1, "fixture": str(FIXTURES / "integrated-dmesg-error")},
            {"plan": p2, "fixture": str(FIXTURES / "integrated-pass")}]}))
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            rc = qa.main(["campaign", str(cfg), "--out-root", str(self.tmp / "camp")])
        self.assertEqual(rc, 1)
        summaries = list((self.tmp / "camp").glob("campaign-*.json"))
        self.assertEqual(len(summaries), 1)
        ran = json.loads(summaries[0].read_text())["runs"]
        self.assertEqual(len(ran), 1, "must stop at first FAIL without continue_on_fail")

        cfg.write_text(json.dumps({"name": "t", "continue_on_fail": True, "runs": [
            {"plan": p1, "fixture": str(FIXTURES / "integrated-dmesg-error")},
            {"plan": p2, "fixture": str(FIXTURES / "integrated-pass")}]}))
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            rc = qa.main(["campaign", str(cfg), "--out-root", str(self.tmp / "camp2")])
        self.assertEqual(rc, 1)  # worst status still FAIL
        ran = json.loads(next((self.tmp / "camp2").glob("campaign-*.json")).read_text())["runs"]
        self.assertEqual([r["overall_status"] for r in ran], ["FAIL", "PASS"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
