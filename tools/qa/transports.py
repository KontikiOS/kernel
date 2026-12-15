#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Device transports for the KontikiOS hardware QA orchestrator.

Safety by construction:
- The interface exposes exactly: adb identity/baseline reads, ONE RAM-only
  `fastboot boot`, ssh_ready/ssh_run, reboot-to-Android, host USB id, and an
  explicit operator confirmation. There are no flash/erase/write methods.
- `ssh_run` is only ever called with fixed, read-only command strings from
  evidence.py's allowlist. Test plans cannot inject commands (see qa.py
  plan validation).
- RealTransport shells out with explicit timeouts on every call and is only
  constructed by qa.py after operator authorization checks pass.
- MockTransport replays a fixture directory; used by all offline tests.
"""
import json
import re
import subprocess
import time
from pathlib import Path


class TransportError(Exception):
    """A transport operation failed (device unreachable, timeout, rc != 0)."""


_SERIAL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_HOST_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_USB_PORT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_GETPROP_ALLOWLIST = {"sys.boot_completed", "ro.product.model"}


def _validate_serial(serial):
    if serial is not None and not _SERIAL_RE.fullmatch(str(serial)):
        raise TransportError(f"invalid device serial: {serial!r}")
    return serial


def _validate_path_arg(value, what):
    if value is None:
        return None
    s = str(value)
    if not s or s.startswith("-") or any(c.isspace() or ord(c) < 32 for c in s):
        raise TransportError(f"invalid {what}: {value!r}")
    return s


class RealTransport:
    """adb/fastboot/ssh over the NCM watcher setup (watch_ncm_ssh.sh).

    Mirrors tools/boot/ssh_reboot_android.sh semantics: `sync && systemctl
    reboot --no-block`, accepting rc 0 or 255 (ssh drops during reboot), then
    polling adb until sys.boot_completed=1.
    """

    name = "real"
    is_mock = False

    def __init__(self, usb_port="3-3", ssh_key=None, known_hosts=None, host="192.168.249.2",
                 expected_serial=None):
        if not _USB_PORT_RE.fullmatch(str(usb_port)) or str(usb_port) in (".", ".."):
            raise TransportError(f"invalid usb_port: {usb_port!r}")
        if not _HOST_RE.fullmatch(str(host)):
            raise TransportError(f"invalid ssh host: {host!r}")
        self.usb_port = usb_port
        self.ssh_key = _validate_path_arg(ssh_key, "ssh key path")
        self.known_hosts = _validate_path_arg(known_hosts, "known_hosts path")
        self.host = host
        self.expected_serial = _validate_serial(expected_serial)
        self.calls = []

    # -- helpers ---------------------------------------------------------
    def _run(self, argv, timeout_s):
        self.calls.append(tuple(argv))
        try:
            p = subprocess.run(argv, capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise TransportError(f"timeout after {timeout_s}s: {argv[0]} ...")
        except (OSError, UnicodeDecodeError) as e:
            raise TransportError(f"cannot run {argv[0]}: {e}")
        return p.returncode, p.stdout or "", p.stderr or ""

    def _adb_prefix(self):
        # Pin every device-scoped adb call to the authorized serial when one
        # is known; `-d` alone would silently pick the first USB device.
        if self.expected_serial:
            return ["adb", "-s", self.expected_serial]
        return ["adb", "-d"]

    def _ssh_argv(self, command):
        argv = ["ssh", "-o", "StrictHostKeyChecking=yes", "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=5"]
        if self.ssh_key:
            argv += ["-i", str(self.ssh_key)]
        if self.known_hosts:
            argv += ["-o", f"UserKnownHostsFile={self.known_hosts}"]
        argv += [f"root@{self.host}", command]
        return argv

    # -- interface ---------------------------------------------------------
    def host_usb_id(self):
        port = Path("/sys/bus/usb/devices") / self.usb_port
        try:
            v = (port / "idVendor").read_text().strip()
            p = (port / "idProduct").read_text().strip()
            return f"{v}:{p}"
        except OSError:
            return "none"

    def adb_devices(self):
        rc, out, _ = self._run(["adb", "devices"], timeout_s=10)
        devs = []
        for line in out.splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 2:
                devs.append({"serial": parts[0], "state": parts[1]})
        return devs

    def adb_shell_getprop(self, prop):
        if prop not in _GETPROP_ALLOWLIST:
            raise TransportError(f"getprop not allowlisted: {prop!r}")
        rc, out, _ = self._run(self._adb_prefix() + ["shell", "getprop", prop], timeout_s=10)
        return out.strip() if rc == 0 else ""

    def fastboot_boot(self, image):
        # RAM-only by construction: the only fastboot verb this class knows.
        img = str(image)
        if not img or img.startswith("-") or any(ord(c) < 32 for c in img):
            raise TransportError(f"invalid boot image argument: {image!r}")
        argv = ["fastboot"]
        if self.expected_serial:
            argv += ["-s", self.expected_serial]
        argv += ["boot", img]
        rc, out, err = self._run(argv, timeout_s=120)
        if rc != 0:
            raise TransportError(f"fastboot boot failed rc={rc}: {(err or out).strip()[:200]}")

    def ssh_ready(self):
        try:
            rc, _, _ = self._run(self._ssh_argv("true"), timeout_s=10)
            return rc == 0
        except TransportError:
            return False

    def ssh_run(self, key, command, timeout_s=30):
        # Defense in depth: only the exact fixed strings from evidence.py's
        # allowlist may reach ssh, whatever a caller (or a future step type)
        # asks for. Internal fixed commands (`true`, reboot) bypass ssh_run.
        try:
            import evidence as _evidence
        except Exception as e:  # fail closed if the allowlist is unavailable
            raise TransportError(f"evidence allowlist unavailable: {e}")
        allowed = {n: c for n, (c, _t) in _evidence.ITEMS.items() if c}
        if (not isinstance(key, str) or key not in allowed or
                not isinstance(command, str) or not command or allowed[key] != command):
            raise TransportError(f"ssh command for {key!r} is not the allowlisted evidence command")
        rc, out, err = self._run(self._ssh_argv(command), timeout_s=timeout_s)
        if rc != 0:
            raise TransportError(f"ssh evidence {key!r} failed rc={rc}: {err.strip()[:200]}")
        return rc, out, err

    def ssh_reboot_android(self, timeout_s=120):
        self.calls.append(("ssh_reboot_android", timeout_s))
        try:
            rc, _, _ = self._run(self._ssh_argv("sync && systemctl reboot --no-block"), timeout_s=15)
        except TransportError:
            rc = -1
        if rc not in (0, 255):
            raise TransportError(f"ssh reboot command failed rc={rc}")
        deadline = time.time() + timeout_s
        saw_disconnect = False
        while time.time() < deadline:
            usb = self.host_usb_id()
            if usb == "05c6:900e":
                raise TransportError("device entered fastboot (05c6:900e) during reboot")
            if usb != "1d6b:0104":
                saw_disconnect = True
            elif saw_disconnect is False and time.time() > deadline - max(timeout_s - 30, 1):
                raise TransportError("device stayed in NCM 30s after reboot command")
            try:
                state = self._run(self._adb_prefix() + ["get-state"], timeout_s=5)[1].strip()
            except TransportError:
                state = ""
            if state == "device" and self.adb_shell_getprop("sys.boot_completed") == "1":
                return True
            time.sleep(2)
        raise TransportError(f"timed out waiting {timeout_s}s for Android ADB after reboot")

    def user_confirm(self, prompt_id, prompt_text):
        try:
            ans = input(f"QA operator confirmation [{prompt_id}]: {prompt_text} [y/N] ")
        except EOFError:
            return None
        return ans.strip().lower() in ("y", "yes")

    def close(self):
        pass


class MockTransport:
    """Replays a fixture directory. Layout:

        meta.json                scenario knobs (see README)
        evidence/<key>.txt       canned stdout for ssh_run(key)
        user_confirmations.json  {"<prompt_id>": true|false}

    `soak_sample` evidence is consumed one line per call (last line repeats).
    A missing evidence file raises TransportError, exactly like a failed ssh
    command on a real device, so missing telemetry surfaces as missing
    evidence (BLOCKED checks), never as a pass.
    """

    name = "mock"
    is_mock = True

    def __init__(self, fixture_dir):
        self.dir = Path(fixture_dir)
        meta_file = self.dir / "meta.json"
        self.meta = json.loads(meta_file.read_text()) if meta_file.exists() else {}
        self.calls = []
        self.fastboot_calls = []
        self.booted = False
        self.rebooted = False
        self._polls = 0
        self._line_index = {}

    # -- helpers ---------------------------------------------------------
    def _serial(self):
        return self.meta.get("serial", "QA-TEST-0001")

    # -- interface ---------------------------------------------------------
    def host_usb_id(self):
        self.calls.append(("host_usb_id",))
        if self.rebooted:
            return self.meta.get("usb_after_reboot", "18d1:4ee2")
        if self.booted:
            if self.meta.get("disconnect_after_boot"):
                return self.meta.get("usb_after_disconnect", "none")
            return self.meta.get("usb_after_boot", "1d6b:0104")
        return self.meta.get("usb_before_boot", "18d1:4ee2")

    def adb_devices(self):
        self.calls.append(("adb_devices",))
        if "adb_devices" in self.meta:
            return self.meta["adb_devices"] if not self.booted or self.rebooted else []
        if self.booted and not self.rebooted:
            return []  # device is in KontikiOS/fastboot, not adb
        return [{"serial": self._serial(), "state": "device"}]

    def adb_shell_getprop(self, prop):
        self.calls.append(("adb_shell_getprop", prop))
        if self.booted and not self.rebooted:
            return ""
        if prop == "sys.boot_completed":
            if self.rebooted:
                return self.meta.get("boot_completed_after_reboot", "1")
            return self.meta.get("boot_completed_before", "1")
        if prop == "ro.product.model":
            return self.meta.get("model", "Kon_Tiki2")
        return self.meta.get(f"getprop:{prop}", "")

    def fastboot_boot(self, image):
        self.calls.append(("fastboot_boot", str(image)))
        self.fastboot_calls.append(str(image))
        rc = int(self.meta.get("fastboot_rc", 0))
        if rc != 0:
            raise TransportError(f"fastboot boot failed rc={rc} (fixture)")
        self.booted = True
        self._polls = 0

    def ssh_ready(self):
        self.calls.append(("ssh_ready",))
        if not self.booted or self.rebooted:
            return False
        if self.meta.get("ssh_never") or self.meta.get("disconnect_after_boot"):
            return False
        self._polls += 1
        return self._polls > int(self.meta.get("ssh_ready_after_polls", 0))

    def ssh_run(self, key, command, timeout_s=30):
        self.calls.append(("ssh_run", key))
        if not re.fullmatch(r"[a-z0-9_]+", str(key)):
            raise TransportError(f"invalid mock evidence key: {key!r}")
        if not self.booted or self.rebooted:
            raise TransportError("ssh not connected (mock)")
        if self.meta.get("abort_on_key") == key:
            raise KeyboardInterrupt(f"fixture abort at ssh_run({key!r})")
        if key in self.meta.get("ssh_fail_keys", []):
            raise TransportError(f"ssh command for {key!r} failed (fixture)")
        path = self.dir / "evidence" / f"{key}.txt"
        if not path.exists():
            raise TransportError(f"missing fixture evidence: {path.name}")
        text = path.read_text()
        if key == "soak_sample":
            lines = text.splitlines() or [""]
            i = self._line_index.get(key, 0)
            self._line_index[key] = i + 1
            return 0, lines[min(i, len(lines) - 1)] + "\n", ""
        return 0, text, ""

    def ssh_reboot_android(self, timeout_s=120):
        self.calls.append(("ssh_reboot_android", timeout_s))
        if self.meta.get("reboot_ssh_fails"):
            raise TransportError("ssh reboot command failed rc=1 (fixture)")
        if not self.meta.get("return_to_android", True):
            self.rebooted = True
            raise TransportError("timed out waiting for Android ADB after reboot (fixture)")
        self.booted = False
        self.rebooted = True
        return True

    def user_confirm(self, prompt_id, prompt_text):
        self.calls.append(("user_confirm", prompt_id))
        path = self.dir / "user_confirmations.json"
        if not path.exists():
            return None
        answers = json.loads(path.read_text())
        return answers.get(prompt_id)

    def close(self):
        pass
