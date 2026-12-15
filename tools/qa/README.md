# KontikiOS hardware QA framework (`tools/qa/qa.py`)

Automates the repeatable parts of a supervised hardware run — artifact and
device-identity preflight, RAM boot, evidence collection, profile assertions,
recovery to Android, and reporting — so the supervising agent analyzes
defects instead of hand-collecting logs. **Dry-run is the default mode.**
This framework was developed and tested **offline only** (`VERIFIED_OFFLINE`):
no run described here has touched a physical device.

## How it relates to existing tooling (no duplication)

| Existing piece | Role kept | QA framework adds |
|---|---|---|
| `tools/kbuild/kbuild.py` + `integration/profiles.json` | profile contents, build, manifest, SHA256SUMS | QA *consumes* resolved features/cmdline/policy via `tools/kbuild/profiles.py`; safety classes live in `qa_profiles.json` (overlay only) |
| `tools/boot/watch_ncm_ssh.sh` | host NCM setup/quirk handling on the reader port | orchestrator assumes it; `usb_ncm` evidence = host USB id snapshot |
| `tools/boot/ssh_reboot_android.sh` | ssh `systemctl reboot --no-block` + ADB poll semantics | same semantics in `RealTransport.ssh_reboot_android` |
| `tools/boot/battery-diag.sh`, `idle-diag.sh`, `*-diag.sh` | device-side read-only samplers | collector reads the same sysfs/procfs views (evidence allowlist); scripts remain the in-depth tools |
| `docs/integration/HARDWARE_VALIDATION_RUNBOOK.md` | human runbook, stop conditions | checks encode its items 1–15 (integrated) and §5 per-profile expectations |
| `qa-evidence/` (outside repo) | raw evidence from manual runs | session dirs under `qa-evidence/runs/` (gitignored) with raw files + manifest |

## Safety model

- **Dry-run by default.** `qa.py run --plan p.json` with no transport flag
  validates the plan and prints what *would* run. No transport object is
  constructed, no device is contacted.
- **Real transport needs explicit authorization** of the exact profile and
  image SHA256: `--real --authorize-profile P --authorize-sha256 S`, plus
  `--supervised-ok` for `SUPERVISED_EXPERIMENTAL` profiles. Mismatch ⇒
  refused (exit 2) before any device contact.
- **No arbitrary commands in plans.** Plans contain typed steps only
  (`android_baseline`, `boot`, `wait_ssh`, `collect_evidence`, `soak`,
  `wait_user`, `check`, `reboot_android`). Evidence commands are a fixed
  read-only allowlist in `evidence.py`. A `command` key anywhere in a step,
  or an unknown step type, refuses the plan.
- **Flash/erase/storage writes are constructively impossible**: the
  transport interface has no such verbs (only `fastboot boot`, RAM-only).
  `flash`, `erase`, `write_storage`, `setrw`, `oem`, … are rejected at plan
  validation.
- **Hardware-energizing steps are never automated**: `hv_frame`,
  `active_charging`, `dvfs_write`, `suspend`, `deep_idle` (and aliases) are
  rejected in every mode. E-Ink HV (stage H5) remains a separate, reviewed,
  supervised action — it is deliberately not a QA step.
- **Exclusive device lock**: a machine-wide `flock`
  (`$XDG_RUNTIME_DIR/kontikios-qa-device.lock`, override `QA_DEVICE_LOCK`)
  plus the legacy `<out-root>/.device.lock`, for the whole run; a second
  session is refused regardless of its `--out-root`.
- **Missing diagnostics ⇒ BLOCKED, never PASS.** Every check that needs
  evidence it cannot see reports `BLOCKED`.
- **Fail-closed profile/config binding.** kbuild profiles with
  `status=BLOCKED` (`experimental-dvfs-active`) or absent from
  `qa_profiles.json` are refused in `plan`/`run`/`resume`/`campaign`.
  Kernel-config policy checks reject forbidden/no-storage/SMB2 symbols for
  any value other than `n` (including `=m`), require every feature's driver
  symbols from the shared `integration/profiles.json`
  `policy.feature_required_config` table, and bind the session to immutable
  snapshots of `kernel_config`/`build_manifest` (0600, hashes checked on
  resume). A supplied manifest must have schema 1, the exact profile/features
  and exact output keys (`out/.config`,
  `boot/kontiki2-<profile>.img`), with config/image hashes matching.
- **Private session data.** Out-root/session dirs are 0700 and plans,
  sessions, reports, manifests and evidence files are 0600 (serials stay
  owner-only; never commit generated plans/evidence).
- **Identity + artifact preflight before boot.** Image SHA256 mismatch or a
  serial that does not match `expected_serial` aborts the run before
  `fastboot boot` (see tests: `fastboot_calls == []`). The boot step runs
  from a session-dir snapshot whose own SHA256 is re-verified against the
  authorized digest, and `RealTransport` pins adb/fastboot to the expected
  serial (`-s`). A plan that boots must contain `android_baseline` before
  `boot` and `reboot_android` after it, in canonical order, without
  duplicates; a failed baseline refuses the boot.

Safety classes per profile are in `qa_profiles.json`:
`SAFE_READONLY` (recovery, base, peripherals, storage-ro, integrated,
experimental-battery, eink-probe) and `SUPERVISED_EXPERIMENTAL`
(touchscreen, wireless, audio, charging-monitor, idle-safe,
experimental-eink). Unknown profiles default to the stricter class.

## Usage

```sh
# generate a default plan for a kbuild release image
python3 tools/qa/qa.py plan --profile integrated \
    --image build/integrated/boot/kontiki2-integrated.img \
    --expected-sha256 $(sha256sum build/integrated/boot/kontiki2-integrated.img | cut -d' ' -f1) \
    --expected-serial "$KONTIKI_QA_SERIAL" \
    --kernel-config build/integrated/out/.config \
    --build-manifest build/integrated/manifest.json \
    --out qa-plan-integrated.json

# dry-run (default): validate + show what would run
python3 tools/qa/qa.py run --plan qa-plan-integrated.json

# offline replay: generate a separate plan with --expected-serial QA-TEST-0001
python3 tools/qa/qa.py run --plan qa-plan-mock.json --mock tools/qa/fixtures/integrated-pass

# real supervised RAM-only run (operator authorization required)
python3 tools/qa/qa.py run --plan qa-plan-integrated.json --real \
    --authorize-profile integrated --authorize-sha256 <sha> \
    --ssh-key ~/.ssh/id_ed25519 --known-hosts ~/.ssh/known_hosts --usb-port 3-3

# resume: only WAITING/BLOCKED sessions, promptly, same transport kind and
# plan/config/manifest/source identity (terminal PASS/FAIL and mock<->real
# provenance changes are refused); fresh ADB identity is always re-observed
python3 tools/qa/qa.py resume --session qa-evidence/runs/<session> --mock <fixture>

# compare two runs (exit 1 if any PASS -> FAIL/BLOCKED regression)
python3 tools/qa/qa.py compare qa-evidence/runs/<old>/report.json qa-evidence/runs/<new>/report.json

# campaign: sequential plans; stops at first FAIL/BLOCKED unless the
# campaign file sets continue_on_fail / continue_on_blocked. Continuing
# never escalates safety: every run re-validates its own plan + authorization.
python3 tools/qa/qa.py campaign campaign.json --mock <fixture-root>
```

The real serial comes from `--expected-serial`, `KONTIKI_QA_SERIAL`, or the
ignored `tools/qa/local.json` (`expected_serial`). There is no default real
serial. Do not commit generated plans containing it.

Exit codes: `0` PASS (or valid dry-run), `1` FAIL, `2` refused/usage,
`3` BLOCKED, `4` WAITING_FOR_USER, `130` aborted.

## Plan format

```json
{
  "profile": "integrated",
  "image": "build/integrated/boot/kontiki2-integrated.img",
  "expected_sha256": "<64 hex>",
  "expected_serial": "<operator-supplied; never commit a real serial>",
  "kernel_config": "build/integrated/out/.config",
  "build_manifest": "build/integrated/manifest.json",
  "steps": [
    {"type": "android_baseline", "timeout_s": 30},
    {"type": "boot"},
    {"type": "wait_ssh", "timeout_s": 170},
    {"type": "collect_evidence"},
    {"type": "soak", "samples": 3, "interval_s": 60},
    {"type": "wait_user", "id": "frontlight_visual", "prompt": "..."},
    {"type": "check"},
    {"type": "reboot_android", "timeout_s": 120}
  ]
}
```

`qa.py plan` generates the default step list per profile. Every transport
call carries an explicit timeout; `timeout_s` is bounds-checked (0, 3600].

## Evidence (raw + manifest)

Fixed read-only items (see `evidence.py` for exact commands): `cmdline`,
`uname`, `dmesg`, `interrupts`, `thermal`, `regulators`, `gpio`, `pinctrl`,
`input_devices`, `systemd_failed`, `usb_ncm` (host-side), plus per-feature
`backlight`, `leds`, `emmc_ro`, `power_supply`, `iio`, `cpuidle`, `rtc`,
`net_devices`, `remoteproc`, and repeated `soak` samples.

Each session dir (`qa-evidence/runs/<utc>-<profile>-<rand>/`) contains:
`evidence/<item>.txt` raw captures, `session.json` (state machine state,
persisted after every step — this is what makes `resume` possible),
`qa.log` (structured JSON-lines log), `report.json` and `manifest.json`
(identical: timestamps, source git commit, image SHA256 + match, device
identity, plan parameters, per-step results, per-check results, evidence
file SHA256s, recovery status), and `report.md`.

State machine: `planned → verifying_artifact → waiting_device → booting →
waiting_ssh → collecting → checking → waiting_for_user → recovering →
done|failed|blocked|waiting_for_user|aborted`. Interruption (`SIGINT`/
`SIGTERM`) marks the session aborted and makes one best-effort recovery
attempt when the device was booted. Resume from a mid-transition state
(booting/waiting_ssh/recovering) refuses to guess the device state and
reports BLOCKED with `recovery.status = pending_operator`.

**`wait_user` pause contract:** an unanswered prompt (`user_confirm`
returns `None`, e.g. EOF) records `waiting` and **pauses the step loop
before `check` and `reboot_android`**; the session ends
`WAITING_FOR_USER` with `paused_before_recovery=true` and
`return_to_android=WAITING_FOR_USER`. The device stays booted in the RAM
image (the operator/runbook stop conditions still apply); it is not
silently rebooted. On resume, completed evidence is reused only when its
bytes still match recorded SHA-256 values, the same config/manifest/source
identity must hold, and a **fresh ADB observation** of the expected serial
is required: if the device is not visible in Android ADB (e.g. still in RAM
boot), identity reports `UNCONFIRMED`/`BLOCKED`, never `PASS`. The mock-only
resume shim (`transport.booted=True`) exercises the paused-session path
offline; it is not real-device evidence.

## Checks

`qa_checks.py` maps resolved kbuild features to assertions and reports
`PASS / FAIL / BLOCKED / SKIPPED / WAITING_FOR_USER`:

- *All profiles*: artifact SHA, device identity, Android baseline, RAM-only
  boot, SSH session, cmdline tokens expected by the profile, kernel-config
  policy (from `profiles.json`: debian-required + storage-required symbols,
  forbidden symbols), no fatal dmesg patterns (`Oops`, `BUG:`, panic,
  `ro_guard blocked`), no failed systemd units, plausible thermal zones.
- *storage (`emmc-ro`)*: ro_guard locked=Y with every mmcblk `ro=1`; HS400
  enhanced strobe in dmesg.
- *peripherals*: frontlight dark at boot, `onyx-vsys` enabled, GPIO 105
  present with 8–11 unallocated, pwrkey/gpio-keys inputs; visual/button
  items are operator-confirmed (`WAITING_FOR_USER` until answered).
- *touchscreen*: FT5436 probe (the `-6`/ENXIO failure is FAIL; dependent
  input/regulator/touch checks become BLOCKED), ts rails, touch gestures.
- *battery/charging-monitor*: `qcom-battery` telemetry presence and unit
  plausibility (µV, 0.1 °C), RRADC IIO presence, no active SMB2 outside
  monitor-only mode; current sign is `SKIPPED` (needs an unplugged run).
- *idle-safe*: RTC present (read-only), exactly one (retention) cpuidle
  state per CPU; suspend is `SKIPPED` by design (forbidden).
- *wireless*: `wlan0` present, WCN/ath10k markers without firmware-load
  failure. *audio*: ADSP remoteproc running + ALSA cards.
  *eink/eink-probe*: no HV/VCOM rail enabled; DRM/FB config policy.

Overall rollup: any FAIL ⇒ FAIL; else any BLOCKED ⇒ BLOCKED; else any
WAITING_FOR_USER ⇒ WAITING_FOR_USER; else any PASS ⇒ PASS.

## Offline fixtures & mock transport

`fixtures/<scenario>/` = `meta.json` + `evidence/<item>.txt` +
`user_confirmations.json`. `MockTransport` replays them; `soak_sample`
lines are consumed one per call. Meta knobs: `serial`, `adb_devices`,
`boot_completed_before/after_reboot`, `model`, `fastboot_rc`,
`ssh_ready_after_polls`, `ssh_never`, `disconnect_after_boot`,
`usb_before_boot/after_boot/after_disconnect/after_reboot`,
`ssh_fail_keys`, `abort_on_key` (KeyboardInterrupt injection),
`reboot_ssh_fails`, `return_to_android`.

Scenarios: `integrated-pass`, `touchscreen-enxio` (FT5436 ENXIO),
`usb-disconnect`, `ssh-reconnect-fail`, `integrated-dmesg-error`,
`missing-telemetry` (empty evidence ⇒ BLOCKED, not PASS),
`return-android-fail`, `identity-mismatch`, plus profile positives
`battery-pass`, `idle-rtc-pass`, `wireless-pass`. SHA mismatch and identity
mismatch are plan-side (covered in tests). Run them:

```sh
python3 tools/qa/test_qa.py            # or via tools/run_offline_tests.py
```

## Limitations (honest edges)

- `RealTransport` is implemented against the existing watcher scripts'
  semantics but has **not** been run against hardware (`VERIFIED_OFFLINE`
  only, like the mock path). First real use must be supervised per the
  runbook.
- Some parsers are heuristics over sysfs text formats (`regulator_summary`
  user counts, gpio debugfs layout, thermal zone count): they are pinned
  by fixtures, but a kernel/debugfs format change will surface as
  BLOCKED/FAIL rather than a silent pass — by design.
- Soak monotonicity uses the first token of `/proc/uptime` per sample.
- On `resume` with a real transport the boot session must still answer ssh
  (probed before any prompt), fresh ADB identity must confirm the expected
  serial, and evidence files are reused only when their bytes hash to the
  SHA256 recorded at collection. An unanswered `wait_user` pauses before
  recovery and leaves the device RAM-booted; resume promptly or recover
  manually — do not resume a session whose device state changed during the
  pause. Mock resume sets an explicit `booted` shim.
- Evidence recorded before the 2026-12 audit has no `__qa_systemctl_rc=`
  marker, so its `systemd_failed_empty` check is `BLOCKED` on resume
  (fail-closed); start a fresh session for a verdict. See
  [`QA_FRAMEWORK_AUDIT.md`](QA_FRAMEWORK_AUDIT.md) for the full audit and
  [`FIRST_USE_RUNBOOK.md`](FIRST_USE_RUNBOOK.md) for the first supervised
  integrated regression.
