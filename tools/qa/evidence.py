#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Standardized, read-only evidence collection.

Every item is a FIXED command string defined here (the allowlist). Test
plans name evidence items, never commands. All commands only read sysfs /
procfs / debugfs or print status; none writes anything on the device.
Existing device-side diagnostics stay in use as-is: this module collects
their *inputs/outputs* (e.g. the sysfs values battery-diag.sh and
idle-diag.sh sample, the regulator/gpio views the touchscreen and
frontlight diagnostics use) instead of duplicating those scripts.

`usb_ncm` is host-side (reader USB id), collected via the transport.
Missing/failed collection is recorded with an error and NO file is written,
so checks downstream see evidence=None and must report BLOCKED.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

# name -> (ssh command, timeout_s). Host-side items have command None.
ITEMS = {
    "cmdline": ("cat /proc/cmdline", 10),
    "uname": ("uname -a", 10),
    "dmesg": ("dmesg", 30),
    "interrupts": ("cat /proc/interrupts", 10),
    "thermal": ("for z in /sys/class/thermal/thermal_zone*; do "
                "printf '%s %s %s\\n' \"$z\" \"$(cat $z/type 2>/dev/null)\" "
                "\"$(cat $z/temp 2>/dev/null)\"; done", 15),
    "regulators": ("cat /sys/kernel/debug/regulator/regulator_summary", 15),
    "power_supply": ("for d in /sys/class/power_supply/*; do [ -f \"$d/type\" ] || continue; "
                     "printf 'name=%s type=%s' \"$(basename $d)\" \"$(cat $d/type)\"; "
                     "for a in capacity voltage_now current_now temp charge_now "
                     "charge_full_design voltage_min_design voltage_max_design present "
                     "online status; do [ -f \"$d/$a\" ] && "
                     "printf ' %s=%s' \"$a\" \"$(cat $d/$a)\"; done; echo; done", 15),
    "iio": ("for d in /sys/bus/iio/devices/iio:device*; do [ -d \"$d\" ] || continue; "
            "printf 'device=%s name=%s labels=' \"$(basename $d)\" \"$(cat $d/name 2>/dev/null)\"; "
            "for f in \"$d\"/in_*_label; do [ -f \"$f\" ] && printf '%s,' \"$(cat $f)\"; done; echo; done", 15),
    "gpio": ("cat /sys/kernel/debug/gpio", 15),
    "pinctrl": ("ls /sys/kernel/debug/pinctrl/3100000.pinctrl/ 2>/dev/null; "
                "cat /sys/kernel/debug/pinctrl/3100000.pinctrl/pins 2>/dev/null; true", 15),
    "input_devices": ("cat /proc/bus/input/devices", 15),
    "backlight": ("for b in /sys/class/backlight/*; do "
                  "printf '%s brightness=%s actual=%s\\n' \"$(basename $b)\" "
                  "\"$(cat $b/brightness 2>/dev/null)\" \"$(cat $b/actual_brightness 2>/dev/null)\"; done", 15),
    "leds": ("for l in /sys/class/leds/*; do printf '%s brightness=%s\\n' \"$(basename $l)\" "
             "\"$(cat $l/brightness 2>/dev/null)\"; done", 15),
    "emmc_ro": ("printf 'ro_guard=%s\\n' \"$(cat /sys/module/mmc_core/parameters/ro_guard 2>/dev/null)\"; "
                "for d in /sys/block/mmcblk*; do printf '%s ro=%s force_ro=%s\\n' \"$(basename $d)\" "
                "\"$(cat $d/ro 2>/dev/null)\" \"$(cat $d/force_ro 2>/dev/null)\"; done", 15),
    "systemd_failed": ("systemctl --failed --no-legend --plain 2>/dev/null; "
                       "rc=$?; printf '__qa_systemctl_rc=%s\\n' \"$rc\"; true", 30),
    "net_devices": ("ls /sys/class/net 2>/dev/null; ip -o link show 2>/dev/null; true", 15),
    "cpuidle": ("for c in /sys/devices/system/cpu/cpu[0-9]*; do [ -d \"$c/cpuidle\" ] || continue; "
                "printf '%s states=' \"$(basename $c)\"; "
                "for s in \"$c\"/cpuidle/state*; do [ -d \"$s\" ] && "
                "printf '%s,' \"$(cat $s/name 2>/dev/null)\"; done; echo; done", 15),
    "rtc": ("for r in /sys/class/rtc/rtc*; do "
            "printf '%s name=%s date=%s time=%s since_epoch=%s wakealarm=%s\\n' \"$(basename $r)\" "
            "\"$(cat $r/name 2>/dev/null)\" \"$(cat $r/date 2>/dev/null)\" \"$(cat $r/time 2>/dev/null)\" "
            "\"$(cat $r/since_epoch 2>/dev/null)\" \"$(cat $r/wakealarm 2>/dev/null)\"; done", 15),
    "remoteproc": ("for r in /sys/kernel/remoteproc/*/state; do "
                   "printf '%s state=%s\\n' \"$r\" \"$(cat $r 2>/dev/null)\"; done; "
                   "cat /proc/asound/cards 2>/dev/null || echo no-asound", 15),
    "soak_sample": ("cat /proc/uptime; uptime; grep MemAvailable /proc/meminfo", 15),
    "usb_ncm": (None, 10),  # host-side, via transport.host_usb_id()
}

COMMON = ["cmdline", "uname", "dmesg", "interrupts", "thermal", "regulators",
          "gpio", "pinctrl", "input_devices", "systemd_failed", "usb_ncm"]


def items_for_features(features):
    """Evidence items relevant to a resolved kbuild feature set."""
    items = list(COMMON)
    if "peripherals" in features:
        items += ["backlight", "leds"]
    if "emmc-ro" in features:
        items += ["emmc_ro"]
    if "battery" in features or "charger-monitor" in features:
        items += ["power_supply", "iio"]
    if "idle-safe" in features:
        items += ["cpuidle", "rtc"]
    if "wireless" in features:
        items += ["net_devices"]
    if "audio" in features:
        items += ["remoteproc"]
    return items


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _record(name, status, path=None, text=None, error=None, command=None):
    rec = {"name": name, "status": status, "collected_at": _now(), "command": command}
    if path is not None:
        data = text.encode()
        rec["path"] = str(path)
        rec["bytes"] = len(data)
        rec["sha256"] = hashlib.sha256(data).hexdigest()
    if error:
        rec["error"] = error
    return rec


def collect(transport, items, out_dir):
    """Collect items into out_dir/<name>.txt. Returns (texts, records).

    texts[name] is the raw stdout, or None when collection failed/missing.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    texts, records = {}, []
    for name in items:
        command, timeout_s = ITEMS[name]
        try:
            if command is None:  # host-side item
                text = f"usb_id={transport.host_usb_id()}\n"
                rc = 0
            else:
                rc, text, _err = transport.ssh_run(name, command, timeout_s=timeout_s)
        except KeyboardInterrupt:
            raise
        except Exception as e:  # TransportError or unexpected: record, never fake
            texts[name] = None
            records.append(_record(name, "missing", error=str(e)[:300], command=command))
            continue
        path = out_dir / f"{name}.txt"
        path.write_text(text)
        texts[name] = text
        records.append(_record(name, "ok", path=path.name, text=text, command=command))
    return texts, records


def collect_soak(transport, samples, interval_s, out_dir):
    """Sample `soak_sample` N times into soak.txt with per-sample markers."""
    import time
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    chunks, errors = [], []
    got = 0
    for i in range(samples):
        try:
            _rc, text, _err = transport.ssh_run("soak_sample", ITEMS["soak_sample"][0],
                                                timeout_s=ITEMS["soak_sample"][1])
            chunks.append(f"--- sample {i} {_now()} ---\n{text}")
            got += 1
        except KeyboardInterrupt:
            raise
        except Exception as e:
            errors.append(str(e)[:200])
            chunks.append(f"--- sample {i} {_now()} ERROR {e} ---\n")
        if i + 1 < samples and interval_s and not transport.is_mock:
            time.sleep(interval_s)
    body = "".join(chunks)
    path = out_dir / "soak.txt"
    path.write_text(body)
    rec = _record("soak", "ok" if got == samples else "missing",
                  path=path.name, text=body,
                  error="; ".join(errors) if errors else None,
                  command=ITEMS["soak_sample"][0])
    return body, [rec]
