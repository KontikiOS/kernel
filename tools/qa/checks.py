#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Profile-specific validation assertions over collected evidence.

Status vocabulary: PASS / FAIL / BLOCKED / SKIPPED / WAITING_FOR_USER.
Hard rule: missing diagnostic evidence yields BLOCKED, never PASS. A check
whose prerequisite check failed (e.g. touch gestures after a failed FT5436
probe) is BLOCKED, not FAIL, so one root defect does not explode into many.
"""
import re

PASS, FAIL, BLOCKED, SKIPPED, WAITING = "PASS", "FAIL", "BLOCKED", "SKIPPED", "WAITING_FOR_USER"


class Ctx:
    def __init__(self, profile, features, evidence, config_symbols, policy,
                 cmdline_expected, steps, user_answers, user_step_ids,
                 device_expected, device_observed, image_match, soak_requested):
        self.profile = profile
        self.features = set(features)
        self.evidence = evidence or {}          # name -> text | None
        self.config = config_symbols            # dict symbol->value | None (missing file)
        self.policy = policy or {}
        self.cmdline_expected = cmdline_expected or []
        self.steps = steps or {}                # id -> {"status": "ok|failed|skipped", ...}
        self.user_answers = user_answers or {}  # prompt id -> True|False|None
        self.user_step_ids = user_step_ids or []
        self.device_expected = device_expected
        self.device_observed = device_observed
        self.image_match = image_match          # True|False|None
        self.soak_requested = soak_requested or 0


def _r(cid, status, detail, refs=()):
    return {"id": cid, "status": status, "detail": detail, "evidence": list(refs)}


def _need(ctx, cid, *names):
    """Return a BLOCKED result if any named evidence is missing, else None."""
    missing = [n for n in names if ctx.evidence.get(n) is None]
    if missing:
        return _r(cid, BLOCKED, f"missing diagnostic evidence: {', '.join(missing)}", missing)
    return None


def _kv(line):
    out = {}
    for tok in line.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


# ---------------------------------------------------------------------------
def _ft5436_probe(ctx):
    b = _need(ctx, "ft5436_probe", "dmesg")
    if b:
        return b, BLOCKED
    d = ctx.evidence["dmesg"]
    low = d.lower()
    fail_markers = ["chip not valid", "probe failed", "ft5436: read", "identify: -6"]
    if any(m in low for m in ["probe failed", "chip not valid"]) or "-6" in d and "ft5436" in low:
        return _r("ft5436_probe", FAIL,
                  "FT5436 probe failed (ENXIO -6 suspected, see dmesg)", ["dmesg"]), FAIL
    if "generic_ft" in low or ("ft5436" in low and ("identified" in low or "chip id" in low)):
        return _r("ft5436_probe", PASS, "FT5436 identified in dmesg", ["dmesg"]), PASS
    return _r("ft5436_probe", FAIL, "no FT5436 identification in dmesg", ["dmesg"]), FAIL


def _user_check(ctx, cid, prompt_id, ok_detail, dep_status=None, dep_name="prerequisite"):
    if dep_status == FAIL:
        return _r(cid, BLOCKED, f"blocked by failed {dep_name}", [])
    if prompt_id not in ctx.user_step_ids:
        return _r(cid, SKIPPED, "user step not in plan")
    ans = ctx.user_answers.get(prompt_id)
    if ans is True:
        return _r(cid, PASS, ok_detail)
    if ans is False:
        return _r(cid, FAIL, f"operator answered no: {prompt_id}")
    return _r(cid, WAITING, f"operator confirmation pending: {prompt_id}")


def run_checks(ctx):
    out = []
    F = ctx.features
    ev = ctx.evidence
    steps = ctx.steps

    def step_ok(sid):
        return steps.get(sid, {}).get("status") == "ok"

    def step_failed(sid):
        return steps.get(sid, {}).get("status") == "failed"

    # --- preflight / identity / artifact -----------------------------------
    if ctx.image_match is True:
        out.append(_r("artifact_sha", PASS, "image SHA256 matches expected"))
    elif ctx.image_match is False:
        out.append(_r("artifact_sha", FAIL, "image SHA256 does not match expected"))
    else:
        out.append(_r("artifact_sha", BLOCKED, "no expected SHA256 / artifact unverified"))

    if ctx.device_observed and ctx.device_expected:
        if ctx.device_observed == ctx.device_expected:
            out.append(_r("device_identity", PASS, f"serial {ctx.device_observed}"))
        else:
            out.append(_r("device_identity", FAIL,
                          f"observed {ctx.device_observed}, expected {ctx.device_expected}"))
    else:
        out.append(_r("device_identity", BLOCKED, "device identity not observed"))

    if "android_baseline" in steps:
        out.append(_r("android_baseline", PASS if step_ok("android_baseline") else FAIL,
                      "stock Android Kon_Tiki2 baseline before boot" if step_ok("android_baseline")
                      else "stock Android baseline check failed"))
    out.append(_r("boot_ram_only", PASS if step_ok("boot") else (FAIL if step_failed("boot") else BLOCKED),
                  "fastboot boot (RAM only; transport has no flash/erase verb)"))
    if step_ok("wait_ssh"):
        out.append(_r("ssh_session", PASS, "SSH over NCM established"))
    elif step_failed("wait_ssh"):
        usb = (ev.get("usb_ncm") or "")
        out.append(_r("ssh_session", BLOCKED, f"SSH never ready ({usb.strip() or 'no usb evidence'})"))
    else:
        out.append(_r("ssh_session", BLOCKED, "wait_ssh step not run"))

    # --- generic device health ---------------------------------------------
    b = _need(ctx, "kernel_cmdline", "cmdline")
    if b:
        out.append(b)
    else:
        cmd = ev["cmdline"]
        bad = [t for t in ctx.cmdline_expected if t not in cmd]
        if "mmc_core.ro_guard=" in cmd:
            bad.append("mmc_core.ro_guard= (must not be on cmdline)")
        out.append(_r("kernel_cmdline", FAIL if bad else PASS,
                      "; ".join(bad) if bad else "cmdline tokens as expected by profile", ["cmdline"]))

    if ctx.config is None:
        out.append(_r("kernel_config_policy", BLOCKED, "kernel config evidence missing"))
    else:
        problems = []
        req = list(ctx.policy.get("debian_required_config", []))
        if "emmc-ro" in F:
            req += ctx.policy.get("storage_requires_config", [])
        for ent in req:  # policy entries are "CONFIG_X=val" strings
            sym, _, want = ent.partition("=")
            if ctx.config.get(sym) != (want or "y"):
                problems.append(f"{sym}!={want or 'y'}")
        for sym, why in ctx.policy.get("forbid_config", {}).items():
            if isinstance(why, dict):
                continue
            if ctx.config.get(sym) == "y" and not (ctx.profile == "experimental-eink" and sym == "CONFIG_DRM"):
                problems.append(f"forbidden {sym}")
        out.append(_r("kernel_config_policy", FAIL if problems else PASS,
                      ", ".join(problems) if problems else "config satisfies profiles.json policy",
                      ["kernel_config"]))

    b = _need(ctx, "dmesg_no_fatal", "dmesg")
    if b:
        out.append(b)
    else:
        d = ev["dmesg"]
        hits = [p for p in (r"\bOops\b", r"BUG:", r"Kernel panic", r"ro_guard blocked")
                if re.search(p, d)]
        out.append(_r("dmesg_no_fatal", FAIL if hits else PASS,
                      f"fatal patterns: {', '.join(hits)}" if hits else "no Oops/BUG/panic/ro_guard-blocked lines",
                      ["dmesg"]))

    b = _need(ctx, "systemd_failed_empty", "systemd_failed")
    if b:
        out.append(b)
    else:
        txt = ev["systemd_failed"].strip()
        units = [ln for ln in txt.splitlines() if ln.strip() and "0 loaded units" not in ln]
        out.append(_r("systemd_failed_empty", FAIL if units else PASS,
                      f"{len(units)} failed unit(s)" if units else "no failed units", ["systemd_failed"]))

    b = _need(ctx, "thermal_zones_plausible", "thermal")
    if b:
        out.append(b)
    else:
        temps = []
        for ln in ev["thermal"].splitlines():
            parts = ln.split()
            if len(parts) >= 3:
                try:
                    temps.append(int(parts[-1]))
                except ValueError:
                    pass
        want = 11 if "opp-thermal" in F else 1
        ok = len(temps) >= want and all(-40000 <= t <= 130000 for t in temps)
        out.append(_r("thermal_zones_plausible", PASS if ok else FAIL,
                      f"{len(temps)} zone(s) (want >={want}), millidegree range "
                      f"{min(temps) if temps else '-' }..{max(temps) if temps else '-'}",
                      ["thermal"]))

    # --- storage -------------------------------------------------------------
    if "emmc-ro" in F:
        b = _need(ctx, "emmc_ro_guard_locked", "emmc_ro")
        if b:
            out.append(b)
        else:
            txt = ev["emmc_ro"]
            guard = re.search(r"ro_guard=(\S+)", txt)
            ro_lines = [ln for ln in txt.splitlines() if re.search(r"\bro=\d", ln)]
            bad = [ln for ln in ro_lines if "ro=1" not in ln]
            ok = guard and guard.group(1) == "Y" and ro_lines and not bad
            out.append(_r("emmc_ro_guard_locked", PASS if ok else FAIL,
                          f"ro_guard={guard.group(1) if guard else '?'}; "
                          f"{len(ro_lines)} block dev(s) ro=1, {len(bad)} writable" if ro_lines else
                          "no mmcblk ro lines", ["emmc_ro"]))
        b = _need(ctx, "emmc_hs400", "dmesg")
        if b:
            out.append(b)
        else:
            d = ev["dmesg"]
            ok = "HS400" in d and "strobe" in d.lower()
            out.append(_r("emmc_hs400", PASS if ok else FAIL,
                          "HS400 enhanced strobe in dmesg" if ok else "no HS400/strobe line in dmesg",
                          ["dmesg"]))

    # --- peripherals -----------------------------------------------------------
    probe_status = None
    if "touchscreen" in F:
        res, probe_status = _ft5436_probe(ctx)
        out.append(res)

    if "peripherals" in F:
        b = _need(ctx, "frontlight_dark_at_boot", "backlight")
        if b:
            out.append(b)
        else:
            vals = []
            bad = False
            for ln in ev["backlight"].splitlines():
                kv = _kv(ln)
                if "brightness" in kv:
                    vals.append(kv.get("brightness"))
                    if kv.get("brightness") not in ("0",) or kv.get("actual") not in ("0", None):
                        bad = True
            out.append(_r("frontlight_dark_at_boot", FAIL if (bad or not vals) else PASS,
                          f"backlight brightness values {vals}", ["backlight"]))

        b = _need(ctx, "frontlight_rail_vsys", "regulators")
        if b:
            out.append(b)
        else:
            lines = [ln for ln in ev["regulators"].splitlines() if "onyx-vsys" in ln]
            ok = any("enabled" in ln for ln in lines)
            out.append(_r("frontlight_rail_vsys", PASS if ok else FAIL,
                          "onyx-vsys enabled (LM3630A user)" if ok else "onyx-vsys not enabled in regulator_summary",
                          ["regulators"]))

        b = _need(ctx, "gpio_reserved_mask", "gpio")
        if b:
            out.append(b)
        else:
            g = ev["gpio"]
            has105 = re.search(r"\b105\b", g) is not None
            bad = re.findall(r"\bgpio(8|9|10|11)\b", g)
            ok = has105 and not bad
            out.append(_r("gpio_reserved_mask", PASS if ok else FAIL,
                          f"GPIO105 present={bool(has105)}, reserved 8-11 allocated={bad}", ["gpio"]))

        b = _need(ctx, "input_devices_present", "input_devices")
        if b:
            out.append(b)
        else:
            txt = ev["input_devices"].lower()
            ok = "pwrkey" in txt and "gpio-keys" in txt
            out.append(_r("input_devices_present", PASS if ok else FAIL,
                          "pwrkey+gpio-keys in /proc/bus/input/devices" if ok else "expected key/lid devices missing",
                          ["input_devices"]))

        out.append(_user_check(ctx, "frontlight_visual", "frontlight_visual",
                               "operator confirmed frontlight behaviour"))
        out.append(_user_check(ctx, "led_visual", "led_visual", "operator confirmed LED behaviour"))
        out.append(_user_check(ctx, "buttons_physical", "buttons_physical",
                               "operator confirmed Power/Back/SW_LID events"))

    # --- touchscreen dependents --------------------------------------------------
    if "touchscreen" in F:
        b = _need(ctx, "ft5436_input_device", "input_devices")
        if b:
            out.append(b)
        elif probe_status == FAIL:
            out.append(_r("ft5436_input_device", BLOCKED, "blocked by failed ft5436_probe", ["input_devices"]))
        else:
            txt = ev["input_devices"].lower()
            ok = "ft" in txt or "touchscreen" in txt
            out.append(_r("ft5436_input_device", PASS if ok else FAIL,
                          "touchscreen input device present" if ok else "no FT/touchscreen input device",
                          ["input_devices"]))
        b = _need(ctx, "ft5436_regulators", "regulators")
        if b:
            out.append(b)
        elif probe_status == FAIL:
            out.append(_r("ft5436_regulators", BLOCKED, "blocked by failed ft5436_probe", ["regulators"]))
        else:
            txt = ev["regulators"]
            ok = "ts_vcc" in txt and "ts_vdd" in txt
            out.append(_r("ft5436_regulators", PASS if ok else FAIL,
                          "ts_vcc/ts_vdd in regulator_summary" if ok else "ts rails missing (driver not bound?)",
                          ["regulators"]))
        out.append(_user_check(ctx, "touch_gestures", "touch_gestures",
                               "operator confirmed touch input", probe_status, "ft5436_probe"))

    # --- battery / charger ---------------------------------------------------------
    if "battery" in F or "charger-monitor" in F:
        b = _need(ctx, "psy_battery_telemetry", "power_supply")
        if b:
            out.append(b)
        else:
            batt = None
            for ln in ev["power_supply"].splitlines():
                kv = _kv(ln)
                if kv.get("type") == "Battery":
                    batt = kv
                    break
            if batt is None:
                out.append(_r("psy_battery_telemetry", FAIL, "no Battery power_supply", ["power_supply"]))
                out.append(_r("psy_values_plausible", BLOCKED, "no Battery power_supply", ["power_supply"]))
            else:
                have = all(k in batt for k in ("capacity", "voltage_now", "temp"))
                out.append(_r("psy_battery_telemetry", PASS if have else FAIL,
                              f"psy={batt.get('name')} keys={sorted(batt)}", ["power_supply"]))
                try:
                    cap = int(batt["capacity"]); volt = float(batt["voltage_now"]); temp = float(batt["temp"])
                    plausible = (0 <= cap <= 100 and 3_000_000 <= volt <= 4_400_000 and -400 <= temp <= 1000)
                except (KeyError, ValueError):
                    plausible = False
                out.append(_r("psy_values_plausible", PASS if plausible else FAIL,
                              f"capacity/voltage_now(µV)/temp(0.1C)={batt.get('capacity')}/{batt.get('voltage_now')}/{batt.get('temp')}",
                              ["power_supply"]))
        b = _need(ctx, "rradc_iio_present", "iio")
        if b:
            out.append(b)
        else:
            out.append(_r("rradc_iio_present", PASS if "rradc" in ev["iio"] else FAIL,
                          "RRADC IIO device present" if "rradc" in ev["iio"] else "no rradc IIO device",
                          ["iio"]))
        # active-charging guard
        if ev.get("power_supply") is None:
            out.append(_r("no_active_charging", BLOCKED, "missing diagnostic evidence: power_supply", ["power_supply"]))
        else:
            low = ev["power_supply"].lower()
            if "charger-monitor" in F:
                bad = "active" in low and "smb2" in low
                out.append(_r("no_active_charging", FAIL if bad else PASS,
                              "SMB2 present in monitor-only mode" if "smb2" in low else "no SMB2 psy (monitor-only profile)",
                              ["power_supply"]))
            else:
                out.append(_r("no_active_charging", FAIL if "smb2" in low else PASS,
                              "SMB2 must be absent outside charging-monitor" if "smb2" in low else "no smb2 psy",
                              ["power_supply"]))
        out.append(_r("battery_current_sign", SKIPPED,
                      "current sign needs a discharge (unplugged) run; not proven by a USB-powered sample"))

    # --- idle-safe / RTC -------------------------------------------------------------
    if "idle-safe" in F:
        b = _need(ctx, "rtc_present", "rtc")
        if b:
            out.append(b)
        else:
            ok = "rtc0" in ev["rtc"] and "time=" in ev["rtc"]
            out.append(_r("rtc_present", PASS if ok else FAIL,
                          "rtc0 reports time (read-only; no alarm armed)", ["rtc"]))
        b = _need(ctx, "cpuidle_retention_only", "cpuidle")
        if b:
            out.append(b)
        else:
            counts = []
            for ln in ev["cpuidle"].splitlines():
                m = re.search(r"states=([^\s]*)", ln)
                if m:
                    counts.append(len([s for s in m.group(1).split(",") if s]))
            ok = bool(counts) and all(c == 1 for c in counts)
            out.append(_r("cpuidle_retention_only", PASS if ok else FAIL,
                          f"idle states per cpu={counts} (retention-only expects exactly 1)", ["cpuidle"]))
        out.append(_r("no_suspend_run", SKIPPED, "suspend is forbidden by design in idle-safe; not run"))

    # --- wireless ---------------------------------------------------------------------
    if "wireless" in F:
        b = _need(ctx, "wlan_device_present", "net_devices")
        if b:
            out.append(b)
        else:
            out.append(_r("wlan_device_present", PASS if "wlan0" in ev["net_devices"] else FAIL,
                          "wlan0 present" if "wlan0" in ev["net_devices"] else "no wlan0 net device",
                          ["net_devices"]))
        b = _need(ctx, "wcn_firmware_ok", "dmesg")
        if b:
            out.append(b)
        else:
            d = ev["dmesg"]
            low = d.lower()
            fw_fail = "direct firmware load failed" in low
            markers = any(m in low for m in ("ath10k", "hci_qca", "wcn3990", "qca"))
            out.append(_r("wcn_firmware_ok", PASS if (markers and not fw_fail) else FAIL,
                          "firmware load failure" if fw_fail else ("WCN markers in dmesg" if markers else "no WCN/ath10k/hci markers"),
                          ["dmesg"]))

    # --- audio ----------------------------------------------------------------------------
    if "audio" in F:
        b = _need(ctx, "adsp_remoteproc_running", "remoteproc")
        if b:
            out.append(b)
        else:
            txt = ev["remoteproc"]
            ok = "state=running" in txt and "no-asound" not in txt
            out.append(_r("adsp_remoteproc_running", PASS if ok else FAIL,
                          "ADSP remoteproc running + ALSA cards present" if ok else "ADSP not running or no ALSA cards",
                          ["remoteproc"]))

    # --- eink ------------------------------------------------------------------------------
    if "eink-probe" in F or "eink" in F:
        b = _need(ctx, "hv_rails_disarmed", "regulators")
        if b:
            out.append(b)
        else:
            bad = [ln.strip() for ln in ev["regulators"].splitlines()
                   if re.search(r"(?i)(vcom|hv_|max17135)", ln) and "enabled" in ln]
            out.append(_r("hv_rails_disarmed", FAIL if bad else PASS,
                          f"HV-ish rails enabled: {bad}" if bad else "no HV/VCOM rail enabled in regulator_summary",
                          ["regulators"]))
        if ctx.config is None:
            out.append(_r("eink_config_policy", BLOCKED, "kernel config evidence missing"))
        else:
            problems = []
            if ctx.config.get("CONFIG_FB") == "y":
                problems.append("CONFIG_FB=y forbidden")
            if "eink-probe" in F and ctx.config.get("CONFIG_DRM") == "y":
                problems.append("CONFIG_DRM=y forbidden in eink-probe")
            out.append(_r("eink_config_policy", FAIL if problems else PASS,
                          ", ".join(problems) if problems else "DRM/FB policy satisfied", ["kernel_config"]))

    # --- soak --------------------------------------------------------------------------------
    if ctx.soak_requested:
        b = _need(ctx, "soak_stability", "soak")
        if b:
            out.append(b)
        else:
            ups = []
            for ln in ev["soak"].splitlines():
                parts = ln.split()
                if parts:
                    try:
                        ups.append(float(parts[0]))
                    except ValueError:
                        continue
            if not ups:
                out.append(_r("soak_stability", BLOCKED,
                              "no successful soak samples (all collections failed)", ["soak"]))
                ups = None
            ok = (ups is not None and len(ups) >= ctx.soak_requested and ups == sorted(ups)
                  and "ro_guard blocked" not in ev["soak"])
            if ups is not None:
                out.append(_r("soak_stability", PASS if ok else FAIL,
                          f"{len(ups)} sample(s), uptimes monotonic={ups == sorted(ups)}", ["soak"]))

    # --- recovery ------------------------------------------------------------------------------
    if "reboot_android" not in steps:
        out.append(_r("return_to_android", SKIPPED, "reboot_android step not in plan"))
    elif step_ok("reboot_android"):
        out.append(_r("return_to_android", PASS, "returned to stock Android (ADB boot_completed=1)"))
    elif step_failed("reboot_android"):
        out.append(_r("return_to_android", FAIL, steps["reboot_android"].get("detail", "reboot to Android failed")))
    else:
        out.append(_r("return_to_android", BLOCKED, "reboot_android step not completed"))

    return out
