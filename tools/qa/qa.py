#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""KontikiOS automated hardware QA orchestrator.

Modes (dry-run is the default):
  qa.py run --plan plan.json                  dry-run: validate + print, no device contact
  qa.py run --plan plan.json --mock FIXTURE   offline replay of a fixture scenario
  qa.py run --plan plan.json --real           RAM-only hardware run; requires explicit
      --authorize-profile P --authorize-sha256 S [--supervised-ok]

Safety invariants:
- Plans contain only typed steps (see ALLOWED_STEPS). There is no arbitrary
  command execution: evidence commands are a fixed allowlist in evidence.py,
  and the transport interface has no flash/erase/write verbs at all.
- Steps that energize hardware (hv_frame, active_charging, dvfs_write,
  suspend, deep_idle) and storage mutations (flash, erase, write_storage,
  setrw) are rejected at plan validation, in every mode, always.
- A real transport additionally requires the operator to authorize the exact
  profile + image SHA256 (and --supervised-ok for experimental profiles).
- An exclusive flock on <out-root>/.device.lock serializes device access.
- Missing evidence is BLOCKED, never PASS (qa_checks.py).

Exit codes: 0 PASS (or valid dry-run), 1 FAIL, 2 refused/usage,
3 BLOCKED, 4 WAITING_FOR_USER, 130 aborted.
"""
import argparse
import fcntl
import hashlib
import json
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import qa_checks as C          # noqa: E402
import evidence as E        # noqa: E402
import transports as T      # noqa: E402

ALLOWED_STEPS = {"android_baseline", "boot", "wait_ssh", "collect_evidence",
                 "soak", "wait_user", "check", "reboot_android"}
FORBIDDEN_STEPS = {"flash", "erase", "write_storage", "setrw", "run_command",
                   "shell", "hv_frame", "hv", "active_charging", "charging",
                   "dvfs_write", "set_frequency", "suspend", "deep_idle",
                   "idle_enter", "oem", "relock", "set_variable"}
DEFAULT_TIMEOUTS = {"android_baseline": 30, "boot": 120, "wait_ssh": 170,
                    "collect_evidence": 300, "soak": 600, "check": 60,
                    "reboot_android": 120}
BOOT_DEPENDENT = {"wait_ssh", "collect_evidence", "soak", "wait_user"}
KNOWN_USER_IDS = {"frontlight_visual", "led_visual", "buttons_physical", "touch_gestures"}
_STEP_KEYS = {"type", "timeout_s", "id", "prompt", "samples", "interval_s"}
_STEP_RANK = {"android_baseline": 0, "boot": 1, "wait_ssh": 2, "collect_evidence": 3,
              "soak": 4, "wait_user": 5, "check": 6, "reboot_android": 7}
_SINGLETON_STEPS = {"android_baseline", "boot", "wait_ssh", "collect_evidence",
                    "soak", "check", "reboot_android"}
_SERIAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_KNOWN_SAFETY = {"SAFE_READONLY", "SUPERVISED_EXPERIMENTAL", "FORBIDDEN_AUTO"}


class RefusedError(Exception):
    """Safety/usage refusal: nothing was executed against a device."""


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _file_sha_or_none(path):
    if not path:
        return None
    try:
        p = Path(path)
        return _sha256(p) if p.is_file() else None
    except OSError:
        return None


def _write_private(path, data, binary=False):
    """Atomic write with owner-only permissions (0600), independent of umask."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "wb" if binary else "w") as f:
            f.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _git_commit(explicit=None):
    if explicit:
        return explicit
    try:
        p = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True,
                           text=True, timeout=10, cwd=Path.cwd())
        if p.returncode == 0:
            return p.stdout.strip()
    except Exception:
        pass
    return "unknown"


# ---------------------------------------------------------------------------
# Profile / safety resolution (features come from kbuild, never duplicated)
# ---------------------------------------------------------------------------
_FALLBACK = {
    # profile: (features, cmdline_extra) — only used if tools/kbuild is absent
    "recovery": (["debian-ram"], []),
    "base": (["debian-ram", "opp-thermal", "lid"], []),
    "peripherals": (["debian-ram", "opp-thermal", "lid", "peripherals"],
                    ["systemd.restore_state=0"]),
    "storage-ro": (["debian-ram", "opp-thermal", "lid", "emmc-ro"],
                   ["systemd.gpt_auto=0"]),
    "integrated": (["debian-ram", "opp-thermal", "lid", "peripherals", "emmc-ro"],
                   ["systemd.restore_state=0", "systemd.gpt_auto=0"]),
    "experimental-touchscreen": (["debian-ram", "opp-thermal", "lid", "peripherals", "touchscreen"],
                                 ["systemd.restore_state=0"]),
    "experimental-battery": (["debian-ram", "opp-thermal", "lid", "peripherals", "battery"],
                             ["systemd.restore_state=0"]),
    "experimental-wireless": (["debian-ram", "opp-thermal", "lid", "peripherals", "wireless"],
                              ["systemd.restore_state=0"]),
    "experimental-audio": (["debian-ram", "opp-thermal", "lid", "peripherals", "audio"],
                           ["systemd.restore_state=0"]),
    "charging-monitor": (["debian-ram", "opp-thermal", "lid", "peripherals", "battery", "charger-monitor"],
                         ["systemd.restore_state=0"]),
    "idle-safe": (["debian-ram", "opp-thermal", "lid", "peripherals", "battery", "idle-safe"],
                  ["systemd.restore_state=0"]),
    "eink-probe": (["debian-ram", "opp-thermal", "lid", "peripherals", "eink-probe"],
                   ["systemd.restore_state=0"]),
    "experimental-eink": (["debian-ram", "opp-thermal", "lid", "peripherals", "eink"],
                          ["systemd.restore_state=0"]),
}


def _overlay():
    p = HERE / "qa_profiles.json"
    return json.loads(p.read_text()) if p.exists() else {"profiles": {}}


def profile_info(name):
    """Returns dict(features, cmdline_expected, policy, safety, status|None).

    Single source of truth is tools/kbuild/profiles.py over
    integration/profiles.json. The hardcoded fallback is used ONLY when
    tools/kbuild is absent entirely; if kbuild is present but resolution
    fails (or the profile is unknown there) we refuse rather than silently
    degrade to empty policy/features that would let checks PASS vacuously.
    A profile absent from the QA overlay or marked BLOCKED by kbuild is
    refused everywhere (plan/run/resume/campaign) fail-closed.
    """
    if not isinstance(name, str) or not name:
        raise RefusedError(f"unknown QA profile {name!r}")
    overlay_all = _overlay().get("profiles", {})
    if name not in overlay_all:
        raise RefusedError(f"QA profile {name!r} is not enabled in qa_profiles.json")
    overlay = overlay_all.get(name, {})
    safety = overlay.get("safety", "SUPERVISED_EXPERIMENTAL")  # fail-safe default
    if safety not in _KNOWN_SAFETY:
        safety = "SUPERVISED_EXPERIMENTAL"  # unknown/typo class: stricter, never looser
    features, cmdline, policy, status = None, [], {}, None
    allow_forbid = []
    blocked = []
    kbuild_dir = HERE.parent / "kbuild"
    if (kbuild_dir / "profiles.py").exists():
        sys.path.insert(0, str(kbuild_dir))
        try:
            import profiles as kp  # tools/kbuild/profiles.py
            doc = kp.load()
            if name not in doc["profiles"]:
                raise RefusedError(f"unknown QA profile {name!r} (not in kbuild profiles)")
            plan = kp.Plan(name, doc["profiles"][name], doc)
            if plan.status == "BLOCKED" or plan.blocked:
                detail = "; ".join(plan.blocked) if plan.blocked else "status=BLOCKED"
                raise RefusedError(f"QA profile {name!r} is BLOCKED: {detail}")
            features = list(plan.features)
            raw_cmdline = plan.cmdline_extra  # property returning a string
            cmdline = raw_cmdline.split() if isinstance(raw_cmdline, str) else list(raw_cmdline)
            policy = doc.get("policy", {})
            status = plan.status
            allow_forbid = list(plan.allow_forbid_config)
            blocked = list(plan.blocked)
        except RefusedError:
            raise
        except Exception as e:
            raise RefusedError(f"kbuild profile resolution failed for {name!r} (fail-closed): {e}")
    if features is None:
        if name not in _FALLBACK or name not in overlay_all:
            raise RefusedError(f"unknown QA profile {name!r}")
        features, cmdline = _FALLBACK[name]
        allow_forbid = ["CONFIG_DRM"] if "eink" in features else []
    return {"features": features, "cmdline_expected": cmdline, "policy": policy,
            "safety": safety, "status": status, "blocked": blocked, "note": overlay.get("note", ""),
            "allow_forbid_config": allow_forbid}


def all_profiles():
    names = list(_overlay().get("profiles", {}).keys())
    return names


def default_steps(profile, features):
    steps = [
        {"type": "android_baseline", "timeout_s": 30},
        {"type": "boot"},
        {"type": "wait_ssh", "timeout_s": 170},
        {"type": "collect_evidence"},
        {"type": "soak", "samples": 3, "interval_s": 60},
    ]
    if "peripherals" in features:
        steps += [
            {"type": "wait_user", "id": "frontlight_visual",
             "prompt": "Frontlight turned on warm then white independently and fully off?"},
            {"type": "wait_user", "id": "led_visual",
             "prompt": "Power LED red/blue lit visibly, then off?"},
            {"type": "wait_user", "id": "buttons_physical",
             "prompt": "Power key, Back bezel key and cover (SW_LID) each operated and seen?"},
        ]
    if "touchscreen" in features:
        steps.append({"type": "wait_user", "id": "touch_gestures",
                      "prompt": "Tap, swipe and multi-touch registered on the touchscreen?"})
    steps += [{"type": "check"},
              {"type": "reboot_android", "timeout_s": 120}]
    return steps


def _is_num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return math.isfinite(v) if isinstance(v, float) else True


def validate_plan(plan):
    if not isinstance(plan, dict):
        raise RefusedError("plan must be a JSON object")
    profile = plan.get("profile")
    if not profile:
        raise RefusedError("plan.profile is required")
    info = profile_info(profile)
    image = plan.get("image")
    if not isinstance(image, str) or not image:
        raise RefusedError("plan.image is required (path to RAM boot image)")
    if image.startswith("-") or any(ord(c) < 32 for c in image):
        raise RefusedError("plan.image must be a plain path, not an option-like string")
    for key in ("kernel_config", "build_manifest"):
        if plan.get(key) is not None and not isinstance(plan[key], str):
            raise RefusedError(f"plan.{key} must be a string path")
    sha = plan.get("expected_sha256")
    if sha is not None and (not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)):
        raise RefusedError("plan.expected_sha256 must be 64 lowercase hex chars")
    serial = plan.get("expected_serial")
    if serial is not None and (not isinstance(serial, str) or not _SERIAL_RE.fullmatch(serial)):
        raise RefusedError("plan.expected_serial must be a plain device serial (no option/space injection)")
    steps = plan.get("steps")
    if steps is None:
        steps = default_steps(profile, info["features"])
        plan["steps"] = steps
    if not isinstance(steps, list):
        raise RefusedError("plan.steps must be a list")
    seen_singletons, seen_users, last_rank = {}, set(), -1
    for st in steps:
        if not isinstance(st, dict):
            raise RefusedError("plan steps must be JSON objects")
        t = st.get("type")
        if not isinstance(t, str):
            raise RefusedError(f"unknown step type {t!r}; allowed: {sorted(ALLOWED_STEPS)}")
        if t in FORBIDDEN_STEPS:
            raise RefusedError(
                f"step {t!r} is forbidden in QA plans (hardware-energizing / "
                f"storage-mutating operations are never automated)")
        if t not in ALLOWED_STEPS:
            raise RefusedError(f"unknown step type {t!r}; allowed: {sorted(ALLOWED_STEPS)}")
        if "command" in st or "cmd" in st:
            raise RefusedError("plans may not carry commands; evidence commands live in evidence.py")
        extra = set(st) - _STEP_KEYS
        if extra:
            raise RefusedError(f"step {t}: unknown keys {sorted(extra, key=str)} (plans carry typed steps only)")
        to = st.get("timeout_s", DEFAULT_TIMEOUTS.get(t, 60))
        if not _is_num(to) or not (0 < to <= 3600):
            raise RefusedError(f"step {t}: timeout_s must be in (0, 3600]")
        if t == "soak":
            samples = st.get("samples", 3)
            if not isinstance(samples, int) or isinstance(samples, bool) or not (1 <= samples <= 20):
                raise RefusedError("soak samples must be an integer in 1..20")
            interval = st.get("interval_s", 0)
            if not _is_num(interval) or not (0 <= interval <= 3600):
                raise RefusedError("soak interval_s must be in [0, 3600]")
        if t == "wait_user":
            uid = st.get("id")
            if not isinstance(uid, str) or uid not in KNOWN_USER_IDS:
                raise RefusedError(f"wait_user id must be one of {sorted(KNOWN_USER_IDS)}")
            if uid in seen_users:
                raise RefusedError(f"duplicate wait_user id {uid!r}")
            seen_users.add(uid)
            if "prompt" in st and not isinstance(st["prompt"], str):
                raise RefusedError("wait_user prompt must be a string")
        if t in _SINGLETON_STEPS:
            if t in seen_singletons:
                raise RefusedError(f"duplicate step {t!r}")
            seen_singletons[t] = st
        rank = _STEP_RANK[t]
        if rank < last_rank:
            raise RefusedError("steps out of order (android_baseline < boot < wait_ssh < "
                               "collect_evidence < soak < wait_user < check < reboot_android)")
        last_rank = rank
    if "boot" in seen_singletons:
        # A run that boots must prove stock-Android identity first and must
        # plan its own recovery afterwards; never boot-and-strand.
        if "android_baseline" not in seen_singletons:
            raise RefusedError("boot step requires a preceding android_baseline step")
        if "reboot_android" not in seen_singletons:
            raise RefusedError("boot step requires a trailing reboot_android step")
    return info


def authorize_real(plan, info, authorize_profile, authorize_sha256, supervised_ok):
    if info.get("status") == "BLOCKED" or info.get("blocked"):
        raise RefusedError("real transport refused: profile is BLOCKED")
    if authorize_profile != plan.get("profile"):
        raise RefusedError("real transport refused: --authorize-profile must equal plan.profile")
    if not authorize_sha256 or authorize_sha256 != plan.get("expected_sha256"):
        raise RefusedError("real transport refused: --authorize-sha256 must equal plan.expected_sha256")
    if not plan.get("expected_serial"):
        raise RefusedError("real transport refused: plan.expected_serial is required (no boot without named device)")
    safety = info.get("safety")
    if safety == "FORBIDDEN_AUTO":
        raise RefusedError("real transport refused: profile safety class FORBIDDEN_AUTO is never auto-run")
    if safety not in ("SAFE_READONLY", "SUPERVISED_EXPERIMENTAL"):
        raise RefusedError(f"real transport refused: unknown safety class {safety!r} (fail-closed)")
    if safety == "SUPERVISED_EXPERIMENTAL" and not supervised_ok:
        raise RefusedError("real transport refused: supervised experimental profile needs --supervised-ok")


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------
def rollup(check_results):
    if not check_results:
        return C.BLOCKED
    sts = [c["status"] for c in check_results]
    if C.FAIL in sts:
        return C.FAIL
    if C.BLOCKED in sts:
        return C.BLOCKED
    if C.WAITING in sts:
        return C.WAITING
    if C.PASS in sts:
        return C.PASS
    return C.BLOCKED


def report_md(r):
    lines = [
        f"# Hardware QA report — {r['profile']} ({r['session_id']})", "",
        f"- Overall: **{r['overall_status']}**  (mode: `{r['mode']}`, transport: `{r['transport']}`)",
        f"- Safety class: `{r['safety']}`" + (f" — {r['safety_note']}" if r.get("safety_note") else ""),
        f"- Started: {r['started_at']}  Finished: {r['finished_at']}",
        f"- Source commit: `{r['source_commit']}`",
        f"- Features: {', '.join(r['features'])}",
        f"- Image: `{r['image']['path']}` sha256 `{r['image']['sha256'] or '?'}` "
        f"(expected `{r['image']['expected_sha256'] or '?'}`) match={r['image']['match']}",
        f"- Device: expected serial `{r['device'].get('expected_serial')}`, "
        f"observed `{r['device'].get('observed_serial')}`",
        f"- Recovery to Android: **{r['recovery']['status']}** — {r['recovery']['detail']}", "",
        "## Checks", "",
        "| Check | Status | Detail |",
        "|---|---|---|",
    ]
    for c in r["checks"]:
        detail = str(c["detail"]).replace("|", "\\|")
        lines.append(f"| {c['id']} | {c['status']} | {detail} |")
    lines += ["", "## Evidence (raw files in session dir)", "",
              "| Item | Status | Bytes | SHA256 |", "|---|---|---|---|"]
    for e in r["evidence"]:
        lines.append(f"| {e['name']} | {e['status']} | {e.get('bytes', '-')} | "
                     f"`{(e.get('sha256') or '-')[:16]}…` |")
    lines += ["", "## Steps", "", "| Step | Status | Detail |", "|---|---|---|"]
    for s in r["steps"]:
        lines.append(f"| {s['type']} | {s['status']} | {str(s.get('detail', '')).replace('|', chr(92) + '|')} |")
    lines += ["", "_Missing evidence is BLOCKED, never PASS. Dry-run/mock results are "
              "offline evidence only, not VERIFIED_DEVICE._", ""]
    return "\n".join(lines)


def compare_reports(old, new):
    """Returns (markdown, regressions[list of check ids])."""
    om = {c["id"]: c["status"] for c in old.get("checks", [])}
    nm = {c["id"]: c["status"] for c in new.get("checks", [])}
    rows, regressions = [], []
    for cid in sorted(set(om) | set(nm)):
        o, n = om.get(cid, "MISSING"), nm.get(cid, "MISSING")
        rows.append((cid, o, n))
        if o == C.PASS and n in (C.FAIL, C.BLOCKED, C.WAITING, C.SKIPPED, "MISSING"):
            regressions.append(cid)
    md = ["# QA run comparison", "",
          f"- Old: {old.get('profile')} {old.get('overall_status')} ({old.get('session_id')})",
          f"- New: {new.get('profile')} {new.get('overall_status')} ({new.get('session_id')})",
          f"- Regressions: {len(regressions)}", "",
          "| Check | Old | New |", "|---|---|---|"]
    md += [f"| {a} | {b} | {c} |" for a, b, c in rows]
    return "\n".join(md) + "\n", regressions


# ---------------------------------------------------------------------------
# Orchestrator
# ---------------------------------------------------------------------------
class Session:
    def __init__(self, session_dir, plan, info, mode, transport_name, source_commit, prior=None):
        self.dir = Path(session_dir)
        self.dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            os.chmod(self.dir, 0o700)
        except OSError:
            pass
        prior = prior or {}
        self.data = {
            "schema": 1,
            "session_id": prior.get("session_id") or self.dir.name,
            "state": prior.get("state") or "planned",
            "started_at": prior.get("started_at") or _now(),
            "finished_at": None,
            "mode": mode,
            "transport": transport_name,
            "safety": info["safety"],
            "safety_note": info.get("note", ""),
            "profile": plan["profile"],
            "features": info["features"],
            "source_commit": source_commit,
            "plan": plan,
            "steps": prior.get("steps", {}),          # key -> record
            "user_answers": prior.get("user_answers", {}),
            "evidence_records": prior.get("evidence_records", []),
            "checks": prior.get("checks", []),
            "image": prior.get("image", {}),
            "device": prior.get("device") or {"expected_serial": plan.get("expected_serial"),
                                              "observed_serial": None},
            "recovery": prior.get("recovery", {"status": "not_attempted", "detail": ""}),
            "overall_status": prior.get("overall_status"),
            "paused_before_recovery": bool(prior.get("paused_before_recovery")),
        }
        (self.dir / "evidence").mkdir(exist_ok=True, mode=0o700)
        try:
            os.chmod(self.dir / "evidence", 0o700)
        except OSError:
            pass

    def set_state(self, state):
        self.data["state"] = state
        self.save()

    def save(self):
        # Atomic owner-only replace: a kill mid-write must not corrupt the
        # session state that resume depends on; serials stay private.
        _write_private(self.dir / "session.json", json.dumps(self.data, indent=1, sort_keys=True))

    def log(self, level, event, **kw):
        line = {"ts": _now(), "level": level, "event": event, "session": self.data["session_id"], **kw}
        text = json.dumps(line, sort_keys=True)
        print(text, file=sys.stderr)
        log_path = self.dir / "qa.log"
        fd = os.open(log_path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            with os.fdopen(fd, "a") as f:
                f.write(text + "\n")
        finally:
            try:
                os.chmod(log_path, 0o600)
            except OSError:
                pass


def _step_key(i, st):
    return f"{i}:{st['type']}:{st.get('id', '')}"


def _wait_until(fn, timeout_s, transport):
    if transport.is_mock:  # virtual clock: one poll == one virtual second
        for _ in range(int(timeout_s) + 1):
            if fn():
                return True
        return False
    deadline = time.time() + timeout_s
    while True:
        if fn():
            return True
        if time.time() >= deadline:
            return False
        time.sleep(1.0)


def _read_config(session):
    """Parse the immutable config snapshot captured at session start."""
    aux = session.data.get("aux") or {}
    sha = aux.get("config_sha256")
    if not sha:
        return None
    snap = session.dir / "kernel-config"
    try:
        if not snap.is_file() or _sha256(snap) != sha:
            return None
        text = snap.read_text(errors="replace")
    except OSError:
        return None
    syms = {}
    for ln in text.splitlines():
        m = re.match(r"(CONFIG_\w+)=(\S+)", ln)
        if m:
            syms[m.group(1)] = m.group(2)
        m = re.match(r"# (CONFIG_\w+) is not set", ln)
        if m:
            syms[m.group(1)] = "n"
    return syms


def _verify_image(plan, session):
    img = Path(plan["image"])
    info = {"path": str(img), "exists": img.exists(),
            "sha256": _sha256(img) if img.exists() else None,
            "expected_sha256": plan.get("expected_sha256"), "match": None,
            "build_manifest": None}
    aux = session.data.get("aux") or {}
    man_sha = aux.get("manifest_sha256")
    if plan.get("build_manifest"):
        bm = session.dir / "build-manifest.json"
        if not man_sha or not bm.is_file() or _sha256(bm) != man_sha:
            info["build_manifest"] = {"path": plan.get("build_manifest"),
                                      "error": "manifest snapshot missing or hash mismatch"}
            info["match"] = False
        else:
            try:
                mdoc = json.loads(bm.read_text())
                if not isinstance(mdoc, dict):
                    raise ValueError("manifest is not a JSON object")
                if mdoc.get("schema") != 1:
                    raise ValueError(f"unsupported manifest schema {mdoc.get('schema')!r}")
                prof = mdoc.get("profile")
                if not isinstance(prof, dict) or prof.get("profile") != plan["profile"]:
                    raise ValueError("manifest profile does not match plan profile")
                if "features" in prof and sorted(prof.get("features") or []) != \
                        sorted(session.data.get("features") or []):
                    raise ValueError("manifest features do not match plan/profile")
                outputs = mdoc.get("outputs")
                if not isinstance(outputs, dict):
                    raise ValueError("manifest outputs missing")
                key = f"boot/kontiki2-{plan['profile']}.img"
                if key not in outputs:
                    raise ValueError(f"manifest lacks exact output key {key}")
                hit = outputs[key]
                cfg_sha = aux.get("config_sha256")
                man_cfg = outputs.get("out/.config")
                cfg_ok = None
                if not isinstance(man_cfg, str) or not re.fullmatch(r"[0-9a-f]{64}", man_cfg):
                    raise ValueError("manifest lacks valid out/.config hash")
                if cfg_sha:
                    cfg_ok = man_cfg == cfg_sha
                    if not cfg_ok:
                        raise ValueError("manifest out/.config hash does not match kernel_config snapshot")
                info["build_manifest"] = {"path": str(plan.get("build_manifest")),
                                          "sha256": man_sha, "image_sha256": hit,
                                          "config_sha256": man_cfg, "config_match": cfg_ok,
                                          "profile": prof.get("profile"),
                                          "match": hit is not None and info["sha256"] == hit}
                if info["sha256"] != hit:
                    raise ValueError("manifest boot image hash does not match image SHA256")
            except Exception as e:
                info["build_manifest"] = {"path": plan.get("build_manifest"),
                                          "sha256": man_sha, "error": str(e)[:300],
                                          "match": False}
                info["match"] = False
    if info["expected_sha256"] and info["sha256"]:
        info["match"] = info["sha256"] == info["expected_sha256"]
    if info["build_manifest"] and info["build_manifest"].get("match") is False:
        info["match"] = False
    session.data["image"] = info
    return info


def _snapshot_image(plan, session):
    """Copy the boot image into the session dir and verify the COPY.

    The authorized SHA256 is checked against the snapshot that fastboot
    will actually open, so swapping the source path after the preflight
    hash (TOCTOU) cannot boot different bytes than were authorized.
    """
    src = Path(plan["image"])
    expected = plan.get("expected_sha256")
    if not expected:
        raise RuntimeError("refusing to boot: plan.expected_sha256 is required")
    if not src.is_file():
        raise RuntimeError(f"refusing to boot: image file missing: {src}")
    dest = session.dir / "boot-image.img"
    shutil.copyfile(src, dest)
    digest = _sha256(dest)
    if digest != expected:
        dest.unlink(missing_ok=True)
        raise RuntimeError(f"refusing to boot: snapshot SHA256 {digest} != authorized {expected}")
    session.data["image"]["snapshot"] = {"path": dest.name, "sha256": digest}
    session.save()
    return dest


def _ctx(session, info, plan, texts):
    steps = {}
    for rec in session.data["steps"].values():
        steps[rec["type"] if not rec.get("id") else rec["type"]] = rec
        if rec["type"] == "wait_user" and rec.get("id"):
            steps[f"wait_user:{rec['id']}"] = rec
    # canonical ids used by checks
    by_type = {}
    for rec in session.data["steps"].values():
        by_type.setdefault(rec["type"], rec)
    user_ids = [s.get("id") for s in plan["steps"] if s["type"] == "wait_user"]
    soak_req = next((int(s.get("samples", 3)) for s in plan["steps"] if s["type"] == "soak"), 0)
    return C.Ctx(
        profile=plan["profile"], features=info["features"], evidence=texts,
        config_symbols=_read_config(session), policy=info["policy"],
        cmdline_expected=info["cmdline_expected"], steps=by_type,
        user_answers=session.data["user_answers"], user_step_ids=user_ids,
        device_expected=plan.get("expected_serial"),
        device_observed=session.data["device"].get("observed_serial"),
        image_match=session.data["image"].get("match"),
        soak_requested=soak_req,
        allow_forbid_config=info.get("allow_forbid_config", []),
        paused_waiting=bool(session.data.get("paused_before_recovery")))


def _global_lock_path():
    override = os.environ.get("QA_DEVICE_LOCK")
    if override:
        return Path(override)
    return Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "kontikios-qa-device.lock"


def _flock_nb(path):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        f = open(path, "a+")
    except OSError:
        return None
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def execute_plan(plan, transport, out_root, mode="mock", source_commit=None,
                 resume_dir=None, get_lock=True):
    """Run one plan. Returns the report dict. Raises RefusedError pre-flight."""
    # NOTE: mode="real" is only reachable after authorize_real() succeeded in
    # the CLI layer (_make_transport sets `_qa_authorized` on the transport);
    # execute_plan itself never constructs a real transport, it only receives
    # one, and refuses an unattested real transport instead of trusting the
    # caller remembered to authorize.
    info = validate_plan(plan)
    is_mock = bool(getattr(transport, "is_mock", False))
    if mode not in ("mock", "real"):
        raise RefusedError(f"execute_plan mode must be mock|real, got {mode!r}")
    if mode == "real" and is_mock:
        raise RefusedError("mode/transport mismatch: real mode with a mock transport")
    if mode == "mock" and not is_mock:
        raise RefusedError("mode/transport mismatch: mock mode with a real transport")
    if not is_mock and not getattr(transport, "_qa_authorized", False):
        raise RefusedError("real transport refused: not authorized via authorize_real "
                           "(direct execute_plan callers must go through _make_transport)")
    out_root = Path(out_root)
    out_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        os.chmod(out_root, 0o700)
    except OSError:
        pass
    lock_files = []
    if get_lock:
        # Global lock first (one device, whatever --out-root a caller picks),
        # then the legacy per-out-root lock. Both non-blocking.
        for lock_path in (_global_lock_path(), out_root / ".device.lock"):
            f = _flock_nb(lock_path)
            if f is None:
                for held in lock_files:
                    fcntl.flock(held, fcntl.LOCK_UN)
                    held.close()
                raise RefusedError(f"device lock held by another QA session ({lock_path})")
            lock_files.append(f)
    try:
        return _execute_locked(plan, info, transport, out_root, mode,
                               source_commit or _git_commit(), resume_dir)
    finally:
        for f in reversed(lock_files):
            fcntl.flock(f, fcntl.LOCK_UN)
            f.close()


def _execute_locked(plan, info, transport, out_root, mode, source_commit, resume_dir):
    profile = plan["profile"]
    cur_cfg_sha = _file_sha_or_none(plan.get("kernel_config"))
    cur_man_sha = _file_sha_or_none(plan.get("build_manifest"))
    if resume_dir:
        prior_path = Path(resume_dir) / "session.json"
        prior = json.loads(prior_path.read_text())
        session_dir = Path(resume_dir)
        # Resume provenance guards: a verdict is terminal, the plan/config/
        # manifest/source identity must match the session, and mock evidence
        # can never be relabelled as a real run (or vice versa).
        if prior.get("overall_status") in (C.PASS, C.FAIL):
            raise RefusedError("resume refused: session already has a terminal PASS/FAIL verdict")
        prior_plan = prior.get("plan") or {}
        for k in ("profile", "image", "expected_sha256", "expected_serial", "steps",
                  "kernel_config", "build_manifest"):
            if prior_plan.get(k) != plan.get(k):
                raise RefusedError(f"resume refused: plan.{k} differs from the resumed session's plan")
        if "kernel_config_sha256" in prior and prior.get("kernel_config_sha256") != cur_cfg_sha:
            raise RefusedError("resume refused: kernel_config content differs from the resumed session")
        if "build_manifest_sha256" in prior and prior.get("build_manifest_sha256") != cur_man_sha:
            raise RefusedError("resume refused: build_manifest content differs from the resumed session")
        if prior.get("source_commit") and source_commit and prior.get("source_commit") != source_commit:
            raise RefusedError("resume refused: source_commit differs from the resumed session")
        prior_is_mock = prior.get("transport") == "mock" or prior.get("mode") == "mock"
        if bool(getattr(transport, "is_mock", False)) != prior_is_mock:
            raise RefusedError("resume refused: transport kind differs from the resumed session "
                               "(mock evidence cannot be resumed/relabelled as real)")
        if prior.get("state") in ("booting", "recovering", "waiting_ssh"):
            prior["state"] = "interrupted"  # handled below: refuse to guess device state
        session = Session(session_dir, plan, info, mode, transport.name, source_commit, prior=prior)
        session.log("warn", "session_resumed", from_state=prior.get("state"))
    else:
        sid = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{profile}-{uuid.uuid4().hex[:6]}"
        session = Session(out_root / sid, plan, info, mode, transport.name, source_commit)
        session.log("info", "session_created", profile=profile, safety=info["safety"])

    # Capture immutable snapshots of config/manifest at session start (0600);
    # all checks read the snapshot, never a mutable path.
    aux = dict(session.data.get("aux") or {})
    for label, key, fname, cur_sha in (
            ("config", "kernel_config", "kernel-config", cur_cfg_sha),
            ("manifest", "build_manifest", "build-manifest.json", cur_man_sha)):
        prev_sha = aux.get(f"{label}_sha256")
        snap = session.dir / fname
        if resume_dir and prev_sha:
            try:
                ok = snap.is_file() and _sha256(snap) == prev_sha
            except OSError:
                ok = False
            if not ok:
                session.log("error", "snapshot_hash_mismatch", item=label)
                aux[f"{label}_sha256"] = None
            continue
        if cur_sha is not None:
            try:
                data = Path(plan[key]).read_text(errors="replace")
                _write_private(snap, data)
                aux[f"{label}_sha256"] = cur_sha
                aux[f"{label}_path"] = str(plan[key])
            except OSError:
                aux[f"{label}_sha256"] = None
        else:
            aux[f"{label}_sha256"] = None
    session.data["aux"] = aux
    session.data["kernel_config_sha256"] = cur_cfg_sha
    session.data["build_manifest_sha256"] = cur_man_sha
    session.save()

    if session.data["state"] == "interrupted":
        session.log("error", "resume_refused_mid_transition",
                    detail="interrupted during boot/ssh/recovery; verify device state manually")
        session.data["recovery"] = {"status": "pending_operator",
                                    "detail": "session interrupted mid-transition; device state unknown"}
        return _finish(session, info, plan, texts={}, transport=transport, aborted=False)

    session.set_state("verifying_artifact")
    img = _verify_image(plan, session)
    session.log("info", "artifact_verified", match=img["match"], sha256=img["sha256"])

    texts = {}
    prior_steps = dict(session.data["steps"])

    def load_prior_evidence():
        loaded = {}
        for rec in session.data["evidence_records"]:
            if rec["status"] == "ok" and rec.get("path"):
                p = session.dir / "evidence" / Path(rec["path"]).name
                if not p.exists():
                    continue
                data = p.read_bytes()
                want = rec.get("sha256")
                if not want or hashlib.sha256(data).hexdigest() != want:
                    # Tampered/replaced evidence file: never feed it to checks.
                    session.log("warn", "evidence_hash_mismatch", name=rec.get("name"))
                    continue
                loaded[rec["name"]] = data.decode("utf-8", errors="replace")
        return loaded

    texts = load_prior_evidence()

    def device_preflight():
        # Always re-observe the device now: a prior session's serial is not
        # proof of which unit is attached after a pause/resume. If the device
        # is not visible in Android ADB (e.g. still RAM-booted), identity is
        # UNCONFIRMED/BLOCKED rather than reusing stale evidence.
        devs = transport.adb_devices()
        exp = plan.get("expected_serial")
        in_state = [d.get("serial") for d in devs if isinstance(d, dict) and d.get("state") == "device"]
        if len(in_state) > 1:
            # Ambiguous target: refuse rather than pick the expected serial
            # out of a crowd (and let `-d`-style selection guess later).
            observed = ",".join(str(s) for s in in_state)
        else:
            observed = next((s for s in in_state if s == exp), None)
            if observed is None and devs:
                first = devs[0]
                observed = first.get("serial") if isinstance(first, dict) else None
        session.data["device"] = {"expected_serial": exp, "observed_serial": observed,
                                  "adb_devices": devs, "identity_source": "fresh_adb",
                                  "observed_now": observed is not None}
        return observed

    aborted = False
    boot_ok = any(r.get("type") == "boot" and r.get("status") == "ok" for r in prior_steps.values())
    baseline_ok = any(r.get("type") == "android_baseline" and r.get("status") == "ok"
                      for r in prior_steps.values())
    ssh_ok = (not _any_step(plan, "wait_ssh")
              or any(r.get("type") == "wait_ssh" and r.get("status") == "ok"
                     for r in prior_steps.values()))
    try:
        # ---- preflight: artifact + explicit device identity (no boot yet) ----
        if img["match"] is False:
            session.log("error", "preflight_failed", detail="image SHA256 mismatch; device not touched")
            return _finish(session, info, plan, texts, transport, aborted=False,
                           extra_checks=[{"id": "artifact_sha", "status": C.FAIL,
                                          "detail": "preflight: image SHA256 mismatch", "evidence": []}])
        boot_will_run = _any_boot_step(plan) and not boot_ok
        if (boot_will_run or not transport.is_mock) and not plan.get("expected_serial"):
            session.log("error", "preflight_failed", detail="expected_serial required; not booting")
            return _finish(session, info, plan, texts, transport, aborted=False,
                           extra_checks=[{"id": "device_identity", "status": C.FAIL,
                                          "detail": "preflight: plan.expected_serial is required",
                                          "evidence": []}])
        observed = device_preflight()
        if plan.get("expected_serial") and observed != plan["expected_serial"]:
            if resume_dir and boot_ok and observed is None:
                session.log("error", "resume_identity_unconfirmed",
                            detail="fresh device identity not observed (device not in Android ADB)")
                return _finish(session, info, plan, texts, transport, aborted=False,
                               extra_checks=[{"id": "device_identity", "status": C.BLOCKED,
                                              "detail": "resume: fresh device identity not observed (UNCONFIRMED; device not in Android ADB)",
                                              "evidence": []}])
            session.log("error", "preflight_failed", detail="device identity mismatch; not booting")
            return _finish(session, info, plan, texts, transport, aborted=False,
                           extra_checks=[{"id": "device_identity", "status": C.FAIL,
                                          "detail": f"preflight: observed {observed!r}, expected {plan['expected_serial']!r}",
                                          "evidence": []}])
        if transport.is_mock and resume_dir and boot_ok:
            transport.booted = True  # mock-only resume shim: same fixture boot session
        if resume_dir and boot_ok and _any_step(plan, "wait_ssh"):
            # The resumed boot session must still be alive on ssh. Without
            # this probe, a device that rebooted to Android during the pause
            # would PASS on stale evidence plus a trivially-ok reboot step.
            try:
                alive = bool(transport.ssh_ready())
            except Exception:
                alive = False
            if not alive:
                session.log("error", "resume_refused_dead_session",
                            detail="ssh not reachable on resumed session; refusing to reuse stale evidence")
                return _finish(session, info, plan, texts, transport, aborted=False,
                               extra_checks=[{"id": "ssh_session", "status": C.BLOCKED,
                                              "detail": "resumed session ssh not reachable; device state changed since original boot",
                                              "evidence": []}])

        # ---- typed steps ------------------------------------------------------
        session.data["paused_before_recovery"] = False
        for i, st in enumerate(plan["steps"]):
            key = _step_key(i, st)
            t = st["type"]
            # resume: skip completed steps (wait_user with no answer is re-run)
            if resume_dir and key in prior_steps:
                prev = prior_steps[key]
                if t == "wait_user" and session.data["user_answers"].get(st.get("id")) is None:
                    pass  # re-ask below
                elif t == "android_baseline" and _any_boot_step(plan) and not boot_ok:
                    pass  # boot will (re)run: re-prove Android baseline in this run first
                elif prev.get("status") == "ok":
                    if t == "boot":
                        boot_ok = True
                    if t == "android_baseline":
                        baseline_ok = True
                    continue
            rec = {"type": t, "id": st.get("id"), "status": "skipped", "detail": ""}
            timeout_s = float(st.get("timeout_s", DEFAULT_TIMEOUTS.get(t, 60)))
            if t in ("collect_evidence", "soak", "wait_user") and not ssh_ok and _any_step(plan, "wait_ssh"):
                rec["detail"] = "skipped: ssh not ready"
                session.data["steps"][key] = rec
                session.log("warn", "step_skipped", step=t, detail=rec["detail"])
                continue
            if t in BOOT_DEPENDENT and not boot_ok and _any_boot_step(plan):
                rec["detail"] = "skipped: boot did not succeed"
                session.data["steps"][key] = rec
                session.log("warn", "step_skipped", step=t, detail=rec["detail"])
                continue
            try:
                if t == "android_baseline":
                    session.set_state("waiting_device")
                    ok = (transport.adb_shell_getprop("sys.boot_completed") == "1"
                          and transport.adb_shell_getprop("ro.product.model") == "Kon_Tiki2")
                    baseline_ok = ok
                    rec["status"] = "ok" if ok else "failed"
                    rec["detail"] = "Kon_Tiki2 / boot_completed=1" if ok else "baseline mismatch"
                elif t == "boot":
                    session.set_state("booting")
                    if _any_step(plan, "android_baseline") and not baseline_ok:
                        raise RuntimeError("refusing to boot: android_baseline did not pass")
                    transport.fastboot_boot(str(_snapshot_image(plan, session)))
                    boot_ok = True
                    rec["status"] = "ok"
                    rec["detail"] = "fastboot boot (RAM only, verified snapshot)"
                elif t == "wait_ssh":
                    session.set_state("waiting_ssh")
                    ok = _wait_until(transport.ssh_ready, timeout_s, transport)
                    ssh_ok = ok
                    if not ok:  # host-side snapshot still available for diagnostics
                        try:
                            texts.setdefault("usb_ncm", f"usb_id={transport.host_usb_id()}\n")
                        except Exception:
                            pass
                    rec["status"] = "ok" if ok else "failed"
                    rec["detail"] = "ssh ready" if ok else f"ssh not ready in {timeout_s:.0f}s; usb_id={transport.host_usb_id()}"
                elif t == "collect_evidence":
                    session.set_state("collecting")
                    new_texts, records = E.collect(transport, E.items_for_features(info["features"]),
                                                   session.dir / "evidence")
                    texts.update(new_texts)
                    session.data["evidence_records"] = records
                    rec["status"] = "ok"
                    rec["detail"] = f"{sum(1 for r in records if r['status'] == 'ok')}/{len(records)} items"
                elif t == "soak":
                    session.set_state("collecting")
                    body, records = E.collect_soak(transport, int(st.get("samples", 3)),
                                                   float(st.get("interval_s", 0)), session.dir / "evidence")
                    texts["soak"] = body
                    session.data["evidence_records"] += records
                    ok = records[0]["status"] == "ok"
                    rec["status"] = "ok" if ok else "failed"
                    rec["detail"] = f"{st.get('samples', 3)} sample(s)"
                elif t == "wait_user":
                    session.set_state("waiting_for_user")
                    ans = transport.user_confirm(st["id"], st.get("prompt", st["id"]))
                    session.data["user_answers"][st["id"]] = ans
                    rec["status"] = "ok" if ans is not None else "waiting"
                    rec["detail"] = f"answer={ans}"
                elif t == "check":
                    session.set_state("checking")
                    session.data["steps"][key] = rec  # visible to _ctx during prelim run
                    prelim = C.run_checks(_ctx(session, info, plan, texts))
                    session.data["checks"] = prelim
                    rec["status"] = "ok"
                    rec["detail"] = f"preliminary overall {rollup(prelim)} (finalized after recovery step)"
                elif t == "reboot_android":
                    session.set_state("recovering")
                    try:
                        ok = transport.ssh_reboot_android(timeout_s)
                        if ok:
                            # "Some Android booted" is not recovery: prove it
                            # is the expected Kon_Tiki2 again (serial+model).
                            exp = plan.get("expected_serial")
                            serial_ok = (not exp) or any(
                                d.get("serial") == exp and d.get("state") == "device"
                                for d in transport.adb_devices() if isinstance(d, dict))
                            ok = bool(serial_ok
                                      and transport.adb_shell_getprop("ro.product.model") == "Kon_Tiki2"
                                      and transport.adb_shell_getprop("sys.boot_completed") == "1")
                            if not ok:
                                rec["detail"] = "post-reboot identity/boot_completed verification failed"
                    except T.TransportError as e:
                        ok = False
                        rec["detail"] = str(e)[:300]
                    rec["status"] = "ok" if ok else "failed"
                    session.data["recovery"] = {
                        "status": "ok" if ok else "failed",
                        "detail": "returned to stock Android" if ok else rec["detail"] or "reboot to Android failed"}
                    if not rec["detail"]:
                        rec["detail"] = session.data["recovery"]["detail"]
            except KeyboardInterrupt:
                raise
            except Exception as e:
                rec["status"] = "failed"
                rec["detail"] = f"{type(e).__name__}: {e}"[:300]
            session.data["steps"][key] = rec
            session.log("info" if rec["status"] == "ok" else "warn", "step_done",
                        step=t, id=st.get("id"), status=rec["status"], detail=rec["detail"])
            session.save()
            if t == "wait_user" and rec["status"] == "waiting":
                # Contract: pause safely before check/recovery and keep the
                # booted session resumable; no silent continuation past an
                # unanswered operator confirmation.
                session.data["paused_before_recovery"] = True
                session.set_state("waiting_for_user")
                break
    except KeyboardInterrupt:
        aborted = True
        session.log("error", "aborted_by_operator")
        # best-effort recovery: if we booted and have not recovered, try once
        rec_done = any(r.get("type") == "reboot_android" and r.get("status") == "ok"
                       for r in session.data["steps"].values())
        if boot_ok and not rec_done:
            try:
                transport.ssh_reboot_android(timeout_s=30)
                session.data["recovery"] = {"status": "ok", "detail": "recovery after abort"}
            except Exception as e:
                session.data["recovery"] = {"status": "failed", "detail": f"recovery after abort failed: {e}"[:300]}
    return _finish(session, info, plan, texts, transport, aborted=aborted)


def _any_boot_step(plan):
    return any(s["type"] == "boot" for s in plan["steps"])


def _any_step(plan, kind):
    return any(s["type"] == kind for s in plan["steps"])


def _finish(session, info, plan, texts, transport, aborted, extra_checks=None):
    if extra_checks:
        base = C.run_checks(_ctx(session, info, plan, texts))
        # preflight failure dominates; keep the specific FAIL, mark the rest SKIPPED-ish BLOCKED as-is
        seen = {c["id"] for c in extra_checks}
        merged = extra_checks + [c for c in base if c["id"] not in seen]
        session.data["checks"] = merged
    else:
        session.data["checks"] = C.run_checks(_ctx(session, info, plan, texts))
    overall = rollup(session.data["checks"])
    if aborted:
        overall = "ABORTED"
    session.data["overall_status"] = overall
    session.data["finished_at"] = _now()
    session.data["state"] = {"PASS": "done", "FAIL": "failed", "BLOCKED": "blocked",
                             "WAITING_FOR_USER": "waiting_for_user",
                             "SKIPPED": "done", "ABORTED": "aborted"}.get(overall, "done")
    report = {
        "schema": 1, "session_id": session.data["session_id"],
        "profile": plan["profile"], "features": info["features"],
        "safety": info["safety"], "safety_note": info.get("note", ""),
        "overall_status": overall, "mode": session.data["mode"],
        "transport": session.data["transport"],
        "started_at": session.data["started_at"], "finished_at": session.data["finished_at"],
        "source_commit": session.data["source_commit"],
        "image": session.data["image"], "device": session.data["device"],
        "recovery": session.data["recovery"],
        "checks": session.data["checks"],
        "evidence": session.data["evidence_records"],
        "steps": [],
        "params": {k: plan.get(k) for k in ("expected_serial", "kernel_config", "build_manifest")},
    }
    # steps in plan order (stable by index key)
    ordered = []
    for i, st in enumerate(plan["steps"]):
        rec = session.data["steps"].get(_step_key(i, st))
        if rec:
            ordered.append({**rec, "index": i})
    report["steps"] = ordered
    _write_private(session.dir / "report.json", json.dumps(report, indent=1, sort_keys=True))
    _write_private(session.dir / "manifest.json", json.dumps(report, indent=1, sort_keys=True))
    _write_private(session.dir / "report.md", report_md(report))
    session.save()
    # Session directories/files may contain device serials: keep owner-only.
    for dirpath, dirs, files in os.walk(session.dir):
        try:
            os.chmod(dirpath, 0o700)
        except OSError:
            pass
        for name in files:
            try:
                os.chmod(Path(dirpath) / name, 0o600)
            except OSError:
                pass
    session.log("info", "session_finished", overall=overall, state=session.data["state"])
    return report


# ---------------------------------------------------------------------------
# Dry-run
# ---------------------------------------------------------------------------
def dry_run_summary(plan):
    info = validate_plan(plan)
    img = Path(plan["image"])
    sha = _sha256(img) if img.exists() else None
    items = E.items_for_features(info["features"])
    lines = [
        "dry-run (no device contact, no transport constructed)",
        f"profile={plan['profile']} safety={info['safety']} features={','.join(info['features'])}",
        f"image={plan['image']} exists={img.exists()} sha256={sha} "
        f"expected={plan.get('expected_sha256')} match={None if sha is None or not plan.get('expected_sha256') else sha == plan['expected_sha256']}",
        "steps:",
    ]
    for st in plan["steps"]:
        lines.append(f"  - {st['type']}" + (f" id={st['id']}" if st.get("id") else "")
                     + f" timeout_s={st.get('timeout_s', DEFAULT_TIMEOUTS.get(st['type'], 60))}")
    lines.append(f"evidence items ({len(items)}): {', '.join(items)}")
    lines.append("would run (fixed allowlist):")
    for n in items:
        cmd, _to = E.ITEMS[n]
        lines.append(f"  {n}: {cmd or '(host-side usb id)'}")
    return "\n".join(lines) + "\n", info


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
EXIT = {C.PASS: 0, C.FAIL: 1, C.BLOCKED: 3, C.WAITING: 4, "SKIPPED": 0, "ABORTED": 130}


def _make_transport(args, plan, info):
    if args.mock:
        return T.MockTransport(args.mock)
    if args.real:
        authorize_real(plan, info, args.authorize_profile, args.authorize_sha256, args.supervised_ok)
        transport = T.RealTransport(usb_port=args.usb_port, ssh_key=args.ssh_key,
                                    known_hosts=args.known_hosts, host=args.ssh_host,
                                    expected_serial=plan.get("expected_serial"))
        transport._qa_authorized = True  # attested authorization for execute_plan
        return transport
    return None


def _load_plan(path):
    return json.loads(Path(path).read_text())


def cmd_profiles(args):
    for name in all_profiles():
        try:
            info = profile_info(name)
            print(f"{name:26s} {info['safety']:26s} features={','.join(info['features'])}")
        except RefusedError as e:
            print(f"{name:26s} REFUSED {e}")
    return 0


def _local_serial(cli):
    """Real device serial is never tracked: CLI, then env, then untracked local.json."""
    if cli:
        return cli
    if os.environ.get("KONTIKI_QA_SERIAL"):
        return os.environ["KONTIKI_QA_SERIAL"]
    f = HERE / "local.json"
    try:
        local = json.loads(f.read_text())
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise RefusedError("cannot read QA local.json as JSON") from None
    if not isinstance(local, dict):
        raise RefusedError("QA local.json must contain a JSON object")
    return local.get("expected_serial")


def cmd_plan(args):
    info = profile_info(args.profile)
    plan = {"profile": args.profile, "image": args.image,
            "expected_sha256": args.expected_sha256 or None,
            "expected_serial": _local_serial(args.expected_serial),
            "kernel_config": args.kernel_config, "build_manifest": args.build_manifest,
            "steps": default_steps(args.profile, info["features"])}
    validate_plan(plan)
    out = Path(args.out)
    _write_private(out, json.dumps(plan, indent=1) + "\n")
    print(f"plan written: {out} (profile={args.profile} safety={info['safety']})")
    return 0


def cmd_run(args):
    plan = _load_plan(args.plan)
    info = validate_plan(plan)
    if not args.mock and not args.real:  # dry-run default
        if args.out_report:
            summary, _ = dry_run_summary(plan)
            Path(args.out_report).write_text(summary)
        else:
            summary, _ = dry_run_summary(plan)
            print(summary, end="")
        return 0
    transport = _make_transport(args, plan, info)
    try:
        report = execute_plan(plan, transport, args.out_root,
                              mode="real" if args.real else "mock",
                              source_commit=args.source_commit)
    finally:
        transport.close()
    print(f"overall={report['overall_status']} session={report['session_id']} "
          f"dir={args.out_root}/{report['session_id']}")
    return EXIT.get(report["overall_status"], 3)


def cmd_resume(args):
    session_dir = Path(args.session)
    prior = json.loads((session_dir / "session.json").read_text())
    plan = prior["plan"]
    if not args.mock and not args.real:
        print("resume refused: pass --mock FIXTURE or --real (with authorization flags)", file=sys.stderr)
        return 2
    info = validate_plan(plan)
    transport = _make_transport(args, plan, info)
    try:
        report = execute_plan(plan, transport, args.out_root or session_dir.parent,
                              mode="real" if args.real else "mock",
                              source_commit=args.source_commit, resume_dir=session_dir)
    finally:
        transport.close()
    print(f"overall={report['overall_status']} session={report['session_id']}")
    return EXIT.get(report["overall_status"], 3)


def cmd_compare(args):
    old = json.loads(Path(args.old).read_text())
    new = json.loads(Path(args.new).read_text())
    md, regressions = compare_reports(old, new)
    if args.out:
        Path(args.out).write_text(md)
    else:
        print(md, end="")
    print(f"regressions: {', '.join(regressions) if regressions else 'none'}", file=sys.stderr)
    return 1 if regressions else 0


def cmd_campaign(args):
    cfg_path = Path(args.campaign)
    cfg = json.loads(cfg_path.read_text())
    runs = cfg.get("runs", [])
    out_root = Path(args.out_root or cfg.get("out_root", "qa-evidence/runs"))
    continue_blocked = bool(cfg.get("continue_on_blocked", False))
    continue_fail = bool(cfg.get("continue_on_fail", False))
    if getattr(args, "real", False) and (getattr(args, "mock", None)
                                         or any(isinstance(e, dict) and e.get("fixture") for e in runs)):
        # Never silently downgrade an authorized real campaign to mock
        # because an entry happens to carry a fixture field.
        raise RefusedError("campaign refused: --real cannot be combined with --mock/entry fixture")
    results = []
    for entry in runs:
        plan_path = Path(entry["plan"])
        if not plan_path.is_absolute():
            plan_path = cfg_path.parent / plan_path
        plan = _load_plan(plan_path)
        info = validate_plan(plan)
        if getattr(args, "real", False):
            transport = _make_transport(args, plan, info)
            calls_mode = "real"
        elif args.mock or entry.get("fixture"):
            fixture = entry.get("fixture") or args.mock
            transport = T.MockTransport(fixture)
            calls_mode = "mock"
        else:
            transport = None
            calls_mode = "dry-run"
        if transport is None:
            summary, _ = dry_run_summary(plan)
            print(f"[dry-run] {plan['profile']}\n{summary}")
            results.append({"profile": plan["profile"], "overall_status": "SKIPPED",
                            "transport": "dry-run", "detail": "dry-run"})
            continue
        try:
            report = execute_plan(plan, transport, out_root, mode=calls_mode,
                                  source_commit=args.source_commit)
        finally:
            transport.close()
        results.append({"profile": plan["profile"], "overall_status": report["overall_status"],
                        "transport": report.get("transport"), "session_id": report["session_id"]})
        print(f"[{plan['profile']}] {report['overall_status']}")
        ov = report["overall_status"]
        if ov == "ABORTED":
            break  # operator interrupt: never continue a campaign past it
        if ov == C.FAIL and not continue_fail:
            break
        if ov in (C.BLOCKED, C.WAITING) and not continue_blocked:
            break
    summary = {"campaign": cfg.get("name", cfg_path.stem), "continue_on_blocked": continue_blocked,
               "continue_on_fail": continue_fail, "runs": results}
    out_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    (out_root / f"campaign-{stamp}.json").write_text(json.dumps(summary, indent=1) + "\n")
    attempted = [r["overall_status"] for r in results if r["overall_status"] != "SKIPPED"]
    worst = C.PASS
    for status in (C.FAIL, "ABORTED", C.BLOCKED, C.WAITING):
        if status in attempted:
            worst = status
            break
    return EXIT.get(worst, 3)


def build_parser():
    p = argparse.ArgumentParser(prog="qa.py", description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    def transport_args(sp):
        g = sp.add_mutually_exclusive_group()
        g.add_argument("--mock", metavar="FIXTURE", help="offline fixture directory")
        g.add_argument("--real", action="store_true", help="real hardware (RAM-only) transport")
        sp.add_argument("--out-root", default="qa-evidence/runs")
        sp.add_argument("--source-commit")
        sp.add_argument("--usb-port", default="3-3")
        sp.add_argument("--ssh-key")
        sp.add_argument("--known-hosts")
        sp.add_argument("--ssh-host", default="192.168.249.2")
        sp.add_argument("--authorize-profile")
        sp.add_argument("--authorize-sha256")
        sp.add_argument("--supervised-ok", action="store_true")

    s = sub.add_parser("profiles"); s.set_defaults(fn=cmd_profiles)

    s = sub.add_parser("plan", help="generate a default validation plan")
    s.add_argument("--profile", required=True)
    s.add_argument("--image", required=True)
    s.add_argument("--expected-sha256")
    s.add_argument("--expected-serial", default=None,
                   help="operator-supplied device serial; else $KONTIKI_QA_SERIAL or untracked tools/qa/local.json {\"expected_serial\": ...}")
    s.add_argument("--kernel-config")
    s.add_argument("--build-manifest")
    s.add_argument("--out", default="qa-plan.json")
    s.set_defaults(fn=cmd_plan)

    s = sub.add_parser("run", help="run a plan (dry-run unless --mock/--real)")
    s.add_argument("--plan", required=True)
    s.add_argument("--out-report")
    transport_args(s)
    s.set_defaults(fn=cmd_run)

    s = sub.add_parser("resume", help="resume an interrupted session directory")
    s.add_argument("--session", required=True)
    transport_args(s)
    s.set_defaults(fn=cmd_resume)

    s = sub.add_parser("compare", help="compare two report.json files (regression detection)")
    s.add_argument("old"); s.add_argument("new")
    s.add_argument("--out")
    s.set_defaults(fn=cmd_compare)

    s = sub.add_parser("campaign", help="run a campaign file sequentially")
    s.add_argument("campaign")
    s.add_argument("--mock", metavar="FIXTURE")
    s.add_argument("--real", action="store_true")
    s.add_argument("--out-root")
    s.add_argument("--source-commit")
    s.add_argument("--usb-port", default="3-3")
    s.add_argument("--ssh-key")
    s.add_argument("--known-hosts")
    s.add_argument("--ssh-host", default="192.168.249.2")
    s.add_argument("--authorize-profile")
    s.add_argument("--authorize-sha256")
    s.add_argument("--supervised-ok", action="store_true")
    s.set_defaults(fn=cmd_campaign)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    def _sig(_signum, _frame):
        raise KeyboardInterrupt
    try:
        signal.signal(signal.SIGINT, _sig)
        signal.signal(signal.SIGTERM, _sig)
    except (ValueError, OSError):
        pass
    try:
        return args.fn(args)
    except RefusedError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except T.TransportError as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("aborted (operator interrupt)", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
