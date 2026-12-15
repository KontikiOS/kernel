#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline tests for the QA orchestrator. Fixture replays only: no device,
no adb/fastboot/ssh binaries are ever invoked (MockTransport). Negative
scenarios must end FAIL/BLOCKED — never PASS."""
import fcntl
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa                      # noqa: E402
import transports as T         # noqa: E402

FIXTURES = HERE / "fixtures"
SERIAL = "QA-TEST-0001"


def make_config(path, profile):
    doc = json.loads((HERE.parent.parent / "integration" / "profiles.json").read_text())
    pol = doc["policy"]
    info = qa.profile_info(profile)
    entries = list(pol["debian_required_config"])
    if "emmc-ro" in info["features"]:
        entries += list(pol["storage_requires_config"])
    for feat in info["features"]:
        entries += list((pol.get("feature_required_config") or {}).get(feat, []))
    vals = {}
    for entry in entries:
        if str(entry).startswith("#"):
            sym = str(entry)[2:].strip().removesuffix(" is not set")
            vals[sym] = "n"
        else:
            sym, _eq, val = str(entry).partition("=")
            vals[sym] = val or "y"
    Path(path).write_text("".join(
        f"# {s} is not set\n" if v == "n" else f"{s}={v}\n" for s, v in vals.items()))
    return str(path)


class QaSerialSourceTest(unittest.TestCase):
    def test_serial_comes_from_operator_not_source(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(qa, "HERE", Path(tmp)), \
                patch.dict(os.environ, {}, clear=True):
            args = qa.build_parser().parse_args(["plan", "--profile", "integrated",
                                                 "--image", "test.img"])
            self.assertIsNone(qa._local_serial(args.expected_serial))
            local = Path(tmp) / "local.json"
            local.write_text('{"expected_serial":"LOCAL-1"}')
            self.assertEqual(qa._local_serial(None), "LOCAL-1")
            with patch.dict(os.environ, KONTIKI_QA_SERIAL="ENV-1"):
                self.assertEqual(qa._local_serial(None), "ENV-1")
                self.assertEqual(qa._local_serial("CLI-1"), "CLI-1")
            local.write_text("[]")
            with self.assertRaises(qa.RefusedError):
                qa._local_serial(None)


class QaProfileClassTest(unittest.TestCase):
    """QA classes must match the real kbuild profiles (no stale or missing entries)."""
    RISKY = {"touchscreen", "touchscreen-diag", "touchscreen-stockseq", "touchscreen-diag-legacy", "touchscreen-stockseq-legacy", "eink", "dvfs-ro",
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

    # -- audit regressions (independent QA framework audit) -----------------
    def _fixture_copy(self, name, meta_updates=None, confirmations=None):
        dest = self.tmp / f"fix-{name}-{len(list(self.tmp.glob('fix-*')))}"
        shutil.copytree(FIXTURES / name, dest)
        if meta_updates is not None:
            meta = json.loads((dest / "meta.json").read_text())
            meta.update(meta_updates)
            (dest / "meta.json").write_text(json.dumps(meta))
        if confirmations is not None:
            (dest / "user_confirmations.json").write_text(json.dumps(confirmations))
        return dest

    def test_profile_info_resolves_real_policy_and_status(self):
        info = qa.profile_info("integrated")
        self.assertEqual(info["status"], "COMPONENTS_VERIFIED")
        self.assertTrue(info["policy"]["debian_required_config"])
        self.assertTrue(info["policy"]["storage_requires_config"])
        self.assertEqual(info["cmdline_expected"],
                         ["systemd.restore_state=0", "systemd.gpt_auto=0"])
        # tools/kbuild Plan.cmdline_extra is a property; calling it used to
        # throw, silently degrading every profile to the empty-policy fallback.

    def test_evil_kernel_config_fails_policy(self):
        evil = self.tmp / "evil.config"
        evil.write_text(Path(make_config(self.tmp / "good.config", "integrated")).read_text()
                        + "CONFIG_BLOCK=y\nCONFIG_MMC=y\nCONFIG_DRM=y\n"
                          "CONFIG_CHARGER_QCOM_SMB2=y\n"
                          "CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL=y\n")
        report, _ = self.run_fixture("integrated-pass", "integrated",
                                     mutate=lambda p: p.update(kernel_config=str(evil)))
        self.assertEqual(self.check(report, "kernel_config_policy")["status"], "FAIL")
        self.assertEqual(report["overall_status"], "FAIL")

    def test_missing_or_unverified_image_never_boots(self):
        report, mock = self.run_fixture(
            "integrated-pass", "integrated",
            mutate=lambda p: p.update(image=str(self.tmp / "missing.img")))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertNotEqual(report["overall_status"], "PASS")
        report, mock = self.run_fixture(
            "integrated-pass", "integrated",
            mutate=lambda p: p.update(expected_sha256=None))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertNotEqual(report["overall_status"], "PASS")

    def test_toctou_source_swap_after_verify_never_boots(self):
        image = self.image

        class SwapOnBaseline(T.MockTransport):
            def adb_shell_getprop(self, prop):
                if prop == "sys.boot_completed":
                    image.write_bytes(b"evil-swapped-after-verify" * 32)
                return super().adb_shell_getprop(prop)

        report, mock = self.run_fixture("integrated-pass", "integrated",
                                        transport=SwapOnBaseline(FIXTURES / "integrated-pass"))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertEqual(report["overall_status"], "FAIL")

    def test_boot_uses_verified_snapshot(self):
        report, mock = self.run_fixture("integrated-pass", "integrated")
        self.assertEqual(report["overall_status"], "PASS", report["checks"])
        booted = Path(mock.fastboot_calls[0])
        self.assertEqual(booted.name, "boot-image.img")
        self.assertEqual(qa._sha256(booted), self.sha)

    def test_no_serial_and_multi_device_never_boot(self):
        report, mock = self.run_fixture(
            "identity-mismatch", "integrated",
            mutate=lambda p: p.update(expected_serial=None))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertEqual(self.check(report, "device_identity")["status"], "FAIL")
        fx = self._fixture_copy("integrated-pass", {"adb_devices": [
            {"serial": "OTHER", "state": "device"}, {"serial": SERIAL, "state": "device"}]})
        report, mock = self.run_fixture("integrated-pass", "integrated",
                                        transport=T.MockTransport(fx))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertEqual(report["overall_status"], "FAIL")

    def test_boot_requires_baseline_recovery_order_and_types(self):
        base_steps = lambda: qa.default_steps("integrated", qa.profile_info("integrated")["features"])
        bad_plans = []
        p = self.plan_for("integrated", "integrated-pass")
        p["steps"] = [s for s in base_steps() if s["type"] != "android_baseline"]; bad_plans.append(p)
        p = self.plan_for("integrated", "integrated-pass")
        p["steps"] = [s for s in base_steps() if s["type"] != "reboot_android"]; bad_plans.append(p)
        p = self.plan_for("integrated", "integrated-pass")
        s = base_steps(); p["steps"] = [s[1], s[0]] + s[2:]; bad_plans.append(p)  # boot before baseline
        p = self.plan_for("integrated", "integrated-pass")
        p["steps"] = base_steps() + [dict(base_steps()[1])]; bad_plans.append(p)  # duplicate boot
        for mutate in (
            lambda pl: pl.update(expected_sha256=123),
            lambda pl: pl.update(steps="boot"),
            lambda pl: pl.update(image="--upload"),
            lambda pl: pl.update(expected_serial="A B;id"),
            lambda pl: pl["steps"][0].update(timeout_s=True),
            lambda pl: pl["steps"][0].update(timeout_s=10 ** 400),
            lambda pl: pl.update(steps=[{"type": ["boot"]}]),
            lambda pl: pl.update(steps=[{"type": "wait_user", "id": ["led_visual"]}]),
            lambda pl: pl.update(steps=[{"type": "soak", "samples": 3, "interval_s": 10 ** 9}]),
            lambda pl: pl.update(steps=[{"type": "soak", "samples": 3.5}]),
            lambda pl: pl.update(steps=[{"type": "wait_user", "id": "nope"}]),
            lambda pl: pl.update(steps=[{"type": "wait_user", "id": "led_visual"},
                                        {"type": "wait_user", "id": "led_visual"}]),
            lambda pl: pl["steps"][0].update(image="/etc/passwd"),
        ):
            p = self.plan_for("integrated", "integrated-pass"); mutate(p); bad_plans.append(p)
        for p in bad_plans:
            with self.assertRaises(qa.RefusedError, msg=json.dumps(p.get("steps"))[:120]):
                qa.validate_plan(p)

    def test_omitted_wait_user_is_blocked_not_pass(self):
        def drop_users(p):
            p["steps"] = [s for s in p["steps"] if s["type"] != "wait_user"]
        report, _ = self.run_fixture("integrated-pass", "integrated", mutate=drop_users)
        self.assertEqual(self.check(report, "frontlight_visual")["status"], "BLOCKED")
        self.assertEqual(report["overall_status"], "BLOCKED")

    def test_baseline_failure_never_boots(self):
        fx = self._fixture_copy("integrated-pass", {"model": "Kon_Tiki2Fake"})
        report, mock = self.run_fixture("integrated-pass", "integrated",
                                        transport=T.MockTransport(fx))
        self.assertEqual(mock.fastboot_calls, [])
        self.assertEqual(self.check(report, "android_baseline")["status"], "FAIL")

    def test_resume_terminal_and_provenance_refused(self):
        report, _ = self.run_fixture("integrated-pass", "integrated")
        sess = self.out_root / report["session_id"]
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(qa.RefusedError):  # terminal PASS
                qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                T.MockTransport(FIXTURES / "integrated-pass"),
                                self.out_root, mode="mock", resume_dir=sess)
            class FakeReal(T.MockTransport):
                name = "real"; is_mock = False
            with self.assertRaises(qa.RefusedError):  # unattested real transport
                qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                FakeReal(FIXTURES / "integrated-pass"),
                                self.out_root, mode="real")

    def test_resume_plan_mismatch_refused(self):
        fx = self._fixture_copy("integrated-pass", None,
                                {"frontlight_visual": True, "buttons_physical": True})
        report1, _ = self.run_fixture("integrated-pass", "integrated",
                                      transport=T.MockTransport(fx))
        self.assertEqual(report1["overall_status"], "WAITING_FOR_USER")
        sess = self.out_root / report1["session_id"]
        plan = self.plan_for("integrated", "integrated-pass")
        plan["expected_serial"] = "OTHER123"
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(qa.RefusedError):
                qa.execute_plan(plan, T.MockTransport(fx), self.out_root,
                                mode="mock", resume_dir=sess)

    def test_resume_tampered_evidence_not_loaded(self):
        fx = self._fixture_copy("integrated-pass", None,
                                {"frontlight_visual": True, "buttons_physical": True})
        report1, _ = self.run_fixture("integrated-pass", "integrated",
                                      transport=T.MockTransport(fx))
        sess = self.out_root / report1["session_id"]
        (sess / "evidence" / "thermal.txt").write_text("zone a 25000\n" * 11)
        (fx / "user_confirmations.json").write_text(json.dumps(
            {"frontlight_visual": True, "led_visual": True, "buttons_physical": True}))
        with redirect_stderr(io.StringIO()):
            report2 = qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                      T.MockTransport(fx), self.out_root,
                                      mode="mock", resume_dir=sess)
        self.assertEqual(self.check(report2, "thermal_zones_plausible")["status"], "BLOCKED")
        self.assertEqual(report2["overall_status"], "BLOCKED")

    def test_campaign_abort_and_waiting_never_pass(self):
        def write_plan(name):
            path = self.tmp / f"{name}.json"
            path.write_text(json.dumps(self.plan_for("integrated", "integrated-pass")))
            return str(path)
        abort_fx = self._fixture_copy("integrated-pass", {"abort_on_key": "dmesg"})
        cfg = self.tmp / "camp-abort.json"
        cfg.write_text(json.dumps({"name": "t", "runs": [
            {"plan": write_plan("a1"), "fixture": str(abort_fx)},
            {"plan": write_plan("a2"), "fixture": str(FIXTURES / "integrated-pass")}]}))
        out = self.tmp / "camp-abort-out"
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            rc = qa.main(["campaign", str(cfg), "--out-root", str(out)])
        self.assertEqual(rc, 130)
        ran = json.loads(next(out.glob("campaign-*.json")).read_text())["runs"]
        self.assertEqual([r["overall_status"] for r in ran], ["ABORTED"])

        wait_fx = self._fixture_copy("integrated-pass", None,
                                     {"frontlight_visual": True, "buttons_physical": True})
        cfg.write_text(json.dumps({"name": "t", "continue_on_blocked": True, "runs": [
            {"plan": write_plan("w1"), "fixture": str(wait_fx)},
            {"plan": write_plan("w2"), "fixture": str(FIXTURES / "integrated-pass")}]}))
        out2 = self.tmp / "camp-wait-out"
        with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            rc = qa.main(["campaign", str(cfg), "--out-root", str(out2)])
        self.assertEqual(rc, 4)  # WAITING_FOR_USER, never a PASS exit
        ran = json.loads(next(out2.glob("campaign-*.json")).read_text())["runs"]
        self.assertEqual([r["overall_status"] for r in ran], ["WAITING_FOR_USER", "PASS"])

    def test_real_transport_argv_allowlist_and_serial_pinning(self):
        import evidence as E
        rt = T.RealTransport(expected_serial=SERIAL, ssh_key="k", known_hosts="kh")
        seen = []
        rt._run = lambda argv, timeout_s: (seen.append(list(argv)), (0, "", ""))[1]
        rt.ssh_run("dmesg", E.ITEMS["dmesg"][0])
        self.assertEqual(seen[-1][-1], E.ITEMS["dmesg"][0])
        n = len(seen)
        with self.assertRaises(T.TransportError):
            rt.ssh_run("evil", "rm -rf /")
        with self.assertRaises(T.TransportError):
            rt.adb_shell_getprop("sys.boot_completed; id")
        with self.assertRaises(T.TransportError):
            rt.fastboot_boot("--slot=all")
        self.assertEqual(len(seen), n, "refused calls must not reach subprocess")
        rt.adb_shell_getprop("sys.boot_completed")
        self.assertEqual(seen[-1], ["adb", "-s", SERIAL, "shell", "getprop", "sys.boot_completed"])
        rt.fastboot_boot("/tmp/img.bin")
        self.assertEqual(seen[-1], ["fastboot", "-s", SERIAL, "boot", "/tmp/img.bin"])
        for kwargs in ({"host": "-oProxyCommand=x"}, {"usb_port": "../x"},
                       {"ssh_key": "a\nb"}, {"expected_serial": "-bad"}):
            with self.assertRaises(T.TransportError, msg=str(kwargs)):
                T.RealTransport(**kwargs)

    def test_global_device_lock_across_out_roots(self):
        lock_path = qa._global_lock_path()
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        lock = open(lock_path, "a+")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            with self.assertRaises(qa.RefusedError):
                qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                T.MockTransport(FIXTURES / "integrated-pass"),
                                self.tmp / "elsewhere", mode="mock")
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)
            lock.close()

    def test_authorize_forbidden_unknown_and_missing_serial(self):
        plan = self.plan_for("integrated", "integrated-pass")
        info = qa.profile_info("integrated")
        for safety in ("FORBIDDEN_AUTO", "SAFE_READONLY_TYPO", ""):
            bad = dict(info); bad["safety"] = safety
            with self.assertRaises(qa.RefusedError, msg=safety):
                qa.authorize_real(plan, bad, "integrated", self.sha, True)
        plan["expected_serial"] = None
        with self.assertRaises(qa.RefusedError):
            qa.authorize_real(plan, info, "integrated", self.sha, False)

    def test_empty_evidence_checks_blocked_not_pass(self):
        import qa_checks as C
        ctx = C.Ctx(profile="eink-probe", features=["eink-probe"],
                    evidence={"cmdline": "", "dmesg": "", "systemd_failed": "", "regulators": ""},
                    config_symbols={}, policy={}, cmdline_expected=[],
                    steps={"boot": {"status": "ok"}, "wait_ssh": {"status": "ok"},
                           "reboot_android": {"status": "ok"}},
                    user_answers={}, user_step_ids=[],
                    device_expected=SERIAL, device_observed=SERIAL,
                    image_match=True, soak_requested=0)
        got = {c["id"]: c["status"] for c in C.run_checks(ctx)}
        for cid in ("kernel_cmdline", "kernel_config_policy", "dmesg_no_fatal",
                    "systemd_failed_empty", "hv_rails_disarmed"):
            self.assertEqual(got[cid], "BLOCKED", cid)

    def test_checks_adversarial_texts(self):
        import qa_checks as C

        def statuses(**kw):
            d = dict(profile="integrated", features=["emmc-ro", "idle-safe"],
                     evidence={}, config_symbols={}, policy={}, cmdline_expected=[],
                     steps={}, user_answers={}, user_step_ids=[],
                     device_expected="S", device_observed="S", image_match=True,
                     soak_requested=0)
            d.update(kw)
            return {c["id"]: c["status"] for c in C.run_checks(C.Ctx(**d))}
        self.assertEqual(statuses(evidence={
            "dmesg": "kernel oops at 0x0; unable to handle kernel NULL pointer dereference\n"
        })["dmesg_no_fatal"], "FAIL")
        self.assertEqual(statuses(
            evidence={"cmdline": "xsystemd.gpt_auto=0evil systemd.restore_state=00"},
            cmdline_expected=["systemd.gpt_auto=0", "systemd.restore_state=0"],
        )["kernel_cmdline"], "FAIL")
        self.assertEqual(statuses(
            evidence={"cmdline": "systemd.restore_state=1"},
            policy={"forbid_cmdline": ["mmc_core.ro_guard", "systemd.restore_state=1"]},
        )["kernel_cmdline"], "FAIL")
        self.assertEqual(statuses(evidence={
            "cpuidle": "cpu0 states=DEEP_POWER_COLLAPSE,\n"})["cpuidle_retention_only"], "FAIL")
        st = statuses(evidence={"dmesg": "mmc: HS400 failed to enable enhanced strobe\n"})
        self.assertEqual(st["emmc_hs400"], "FAIL")

    def test_reboot_identity_rechecked(self):
        class SwapId(T.MockTransport):
            def adb_shell_getprop(self, prop):
                if self.rebooted and prop == "ro.product.model":
                    return "OtherPhone"
                return super().adb_shell_getprop(prop)

            def adb_devices(self):
                if self.rebooted:
                    return [{"serial": "OTHER", "state": "device"}]
                return super().adb_devices()
        report, _ = self.run_fixture("integrated-pass", "integrated",
                                     transport=SwapId(FIXTURES / "integrated-pass"))
        self.assertEqual(self.check(report, "return_to_android")["status"], "FAIL")
        self.assertEqual(report["overall_status"], "FAIL")

    def test_resume_dead_ssh_session_blocked(self):
        fx = self._fixture_copy("integrated-pass", None,
                                {"frontlight_visual": True, "buttons_physical": True})
        report1, _ = self.run_fixture("integrated-pass", "integrated",
                                      transport=T.MockTransport(fx))
        self.assertEqual(report1["overall_status"], "WAITING_FOR_USER")
        sess = self.out_root / report1["session_id"]

        class DeadSsh(T.MockTransport):
            def ssh_ready(self):
                self.calls.append(("ssh_ready",))
                return False
        (fx / "user_confirmations.json").write_text(json.dumps(
            {"frontlight_visual": True, "led_visual": True, "buttons_physical": True}))
        dead = DeadSsh(fx)
        with redirect_stderr(io.StringIO()):
            report2 = qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                      dead, self.out_root, mode="mock", resume_dir=sess)
        self.assertEqual(report2["overall_status"], "BLOCKED")
        self.assertFalse(any(c[0] == "user_confirm" for c in dead.calls))

    def test_resume_reruns_baseline_before_reboot_of_boot(self):
        class AbortBoot(T.MockTransport):
            def fastboot_boot(self, image):
                raise KeyboardInterrupt("simulated operator interrupt during boot")
        report1, _ = self.run_fixture("integrated-pass", "integrated",
                                      transport=AbortBoot(FIXTURES / "integrated-pass"))
        self.assertEqual(report1["overall_status"], "ABORTED")
        sess = self.out_root / report1["session_id"]
        wrong_model = self._fixture_copy("integrated-pass", {"model": "OtherPhone"})
        mock2 = T.MockTransport(wrong_model)
        with redirect_stderr(io.StringIO()):
            report2 = qa.execute_plan(self.plan_for("integrated", "integrated-pass"),
                                      mock2, self.out_root, mode="mock", resume_dir=sess)
        # Baseline must be re-proven before any re-boot; a wrong-model
        # device state blocks it instead of silently fastboot-booting again.
        self.assertEqual(mock2.fastboot_calls, [])
        self.assertEqual(self.check(report2, "android_baseline")["status"], "FAIL")

    def test_compare_pass_to_waiting_is_regression(self):
        old = {"profile": "integrated", "overall_status": "PASS", "session_id": "a",
               "checks": [{"id": "x", "status": "PASS"}]}
        new = {"profile": "integrated", "overall_status": "WAITING_FOR_USER", "session_id": "b",
               "checks": [{"id": "x", "status": "WAITING_FOR_USER"}]}
        _md, regressions = qa.compare_reports(old, new)
        self.assertEqual(regressions, ["x"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
