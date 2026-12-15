# QA framework — independent safety audit

- **Base under review:** `kernel-qa-framework@9a7ca5b93a445521ca2e5fdf1556a60a2785a06a`
  (commits `0cb902b`, `059aa7f`, `9a7ca5b`).
- **Audit branch:** `qa/framework-audit` (this document + fixes, kept separate
  from the integration branch; no push/merge).
- **Date:** 2026-12-15. **Evidence class: `VERIFIED_OFFLINE` only.**
- **Method:** source review of `qa.py`/`transports.py`/`evidence.py`/`checks.py`,
  plus adversarial offline probes driven exclusively through `MockTransport`
  subclasses and monkeypatched `RealTransport._run` argv capture. No physical
  device was used or even probed for presence; no `adb`/`fastboot`/`ssh`
  binaries were executed.

## Verdict

**Not ready for first real use at `9a7ca5b` — ready for a first *supervised*
integrated regression after the fixes in this branch**, subject to the
residual risks below. Confirmation required several distinct false-PASS /
wrong-device / unverified-boot paths, each reproduced offline before fixing
and pinned by a regression test after fixing.

## Confirmed findings and fixes

| ID | Severity | Defect (confirmed at base) | Fix |
|---|---|---|---|
| F1 | **Critical** | `profile_info()` called `Plan.cmdline_extra()` — but it is a *property*. The `TypeError` was swallowed and every profile silently fell back to hardcoded features with **`policy={}`, `status=None`**. Result: `kernel_config_policy` passed vacuously — an integrated run with `CONFIG_BLOCK=y, CONFIG_MMC=y, CONFIG_DRM=y, CONFIG_CHARGER_QCOM_SMB2=y, CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL=y` reported overall **PASS**. | Read the property correctly, expose kbuild `status` and `allow_forbid_config`; fail closed (`RefusedError`) if kbuild resolution fails instead of falling back; checks treat a missing policy as `BLOCKED`; parse `CONFIG_X=y` policy entries properly; enforce `no_storage_forbids_config` and the SMB2-only-in-charging-monitor gate. |
| F2 | **Critical** | Boot proceeded with a **missing image file** (`match=None` was not refused) and with **no `expected_sha256` at all**; and the image was re-opened by path at boot time, so swapping file contents after the preflight hash (TOCTOU) booted the swapped bytes with overall PASS. | Boot only from a session-dir snapshot whose own SHA256 equals the authorized digest (copy-then-hash-the-copy); refuse boot without expected SHA / missing file. |
| F3 | **Critical** | Device identity gaps: omitted `expected_serial` booted the **wrong** device; multiple adb devices → expected serial was picked out of the crowd, then `-d` selection could address a different device; `RealTransport` pinned **nothing** (`adb -d`, `fastboot boot` first-found); model check was substring (`Kon_Tiki2Fake` passed); a failed `android_baseline` step still fell through to `boot`; post-reboot recovery accepted *any* Android (`boot_completed=1`) without serial/model recheck. | Serial required wherever a boot (or any real run) happens; >1 adb device in `device` state refuses; `adb -s <serial>` / `fastboot -s <serial>` pinning in `RealTransport`; exact model equality; failed baseline gates boot; reboot step re-verifies serial + model + `boot_completed`. |
| F4 | **High** | `RealTransport` had **no command allowlist in code**: `ssh_run(k, "rm -rf / …")`, `adb_shell_getprop("…; id")` and `fastboot_boot("--slot=all")` all reached subprocess argv (plan validation blocked these only at the plan layer). ssh host/key/known-hosts/usb-port arguments were unvalidated (option-like values, whitespace/newline, `../` path traversal in the sysfs port). | `ssh_run` accepts only the exact `(key → command)` strings from `evidence.ITEMS` (fail-closed if the allowlist cannot be imported); getprop allowlist {`sys.boot_completed`, `ro.product.model`}; boot image must not be option-like; serial/host/usb-port/path arguments validated at construction. |
| F5 | **High** | Plan validation was porous: malformed types crashed with `TypeError`/`AttributeError` instead of refusal (int SHA, string steps, huge-int timeout overflow); `soak.interval_s` unbounded (10⁹ accepted — a real run would sleep ~31 years holding the device lock); unknown/duplicate `wait_user` ids; steps could be **reordered** (boot before baseline, duplicate boots — device booted twice) or **subsetted**: omitting baseline + all `wait_user` + `reboot_android` gave overall **PASS** with recovery `not_attempted` (unconfirmed visuals were `SKIPPED`, missing reboot was `SKIPPED`). | Typed/step-key validation with `RefusedError` for all malformed shapes; canonical step order + singleton uniqueness; known wait_user ids only; `boot` requires preceding `android_baseline` and trailing `reboot_android`; samples/interval bounded; executor refuses to boot after a failed baseline; required-but-absent user confirmations and boot-without-recovery are `BLOCKED`/`FAIL`, never neutral. |
| F6 | **High** | Resume provenance holes: a completed **mock PASS session resumed as `mode=real`** finished PASS with **zero transport calls** (evidence files reused, transport never touched); resumed evidence files were loaded **without verifying their recorded SHA256** (tampered `thermal.txt` still PASSed); no plan-identity check; a session whose ssh died during the pause could PASS on stale evidence. | Terminal PASS/FAIL sessions cannot be resumed; resume requires identical plan fields and identical transport kind (mock↔real refused); evidence is loaded only if its bytes hash to the recorded SHA256; resumed sessions must still answer ssh before reuse; baseline is re-proven before any re-boot. |
| F7 | **High** | Campaigns could exit **0** after an **ABORTED** run (campaign continued past the abort) and after a **WAITING_FOR_USER** run (worst-status rollup ignored both). `--real` combined with an entry `fixture` silently downgraded to mock. `compare` did not count PASS→WAITING/SKIPPED as a regression. | Abort always stops a campaign; worst-status includes ABORTED/WAITING; `--real`+mock/fixture is refused; summary records per-run transport; compare counts WAITING/SKIPPED transitions. |
| F8 | **Medium** | The "exclusive" device lock was per-`--out-root`: holding `A/.device.lock` did not stop a run rooted at `B` (confirmed PASS in B). | Global machine-wide flock (`$XDG_RUNTIME_DIR/kontikios-qa-device.lock`, override `QA_DEVICE_LOCK`) acquired before the legacy per-out-root lock. |
| F9 | **Medium** | False-PASS checks on empty/masked evidence: empty cmdline/dmesg/systemd_failed/regulators passed their checks; `systemd_failed` used `…; true` + `2>/dev/null` so a missing/failing `systemctl` looked like "no failed units"; lowercase `oops`/NULL-deref passed `dmesg_no_fatal`; cmdline matching was substring (`systemd.restore_state=00` satisfied `=0`; forbidden `systemd.restore_state=1` passed for base); `HS400 failed to enable enhanced strobe` passed `emmc_hs400`; one `DEEP_POWER_COLLAPSE` cpuidle state passed `cpuidle_retention_only` (count-only). | Empty evidence → `BLOCKED` for cmdline/dmesg/HV/config-policy; systemd evidence now carries an explicit `__qa_systemctl_rc=` marker (missing/non-zero → `BLOCKED`); case-insensitive oops/panic + NULL-deref patterns (`BUG:` stays case-sensitive — benign `Firmware Bug:` lines exist); exact-token cmdline + `forbid_cmdline` prefixes; line-based HS400 success; cpuidle state **names** must look like retention (WFI/*_SLEEP_0). |
| F10 | **Medium** | `execute_plan()` accepted any real transport with no authorization attestation (CLI-only guard) and mismatched `mode`↔transport combinations. | Mode must be `mock|real` and match `transport.is_mock`; real transports must carry the `_qa_authorized` attestation set by `_make_transport()` after `authorize_real()`. This is accident-proofing for library callers, **not** a security boundary against code running as the same user. |
| F11 | **Medium** | Safety-class authorization: `FORBIDDEN_AUTO`, unknown/typo and empty safety classes were all **allowed** (only `SUPERVISED_EXPERIMENTAL` demanded the extra flag); a plan without `expected_serial` authorized fine. | `FORBIDDEN_AUTO` always refused; unknown classes fail closed; unknown overlay classes normalize to the stricter supervised class in `profile_info`; serial required for real runs. |
| F12 | **Medium (pre-existing)** | `tools/run_offline_tests.py` runs all suites in one process: kbuild's top-level `checks` module poisoned `sys.modules['checks']`, so the QA suite **failed to import** in the integrated gate (at base, `qa.py` imports `checks` the same way). The framework's tests had effectively never run in the full runner. | Runner purges suite-loaded top-level modules between suites. Full gate now runs boot + kbuild + qa in one invocation. |

Pre-audit evidence note: sessions recorded before this change have no
`__qa_systemctl_rc=` marker, so their `systemd_failed_empty` check is now
`BLOCKED` on resume — fail-closed by design; start a fresh session rather
than trusting pre-audit evidence for a verdict.

## What was already sound (unchanged)

- Plans carry typed steps only; forbidden/hardware-energizing/storage steps
  (`flash`, `erase`, `hv_frame`, `active_charging`, `suspend`, …) are refused
  in every mode; the transport interface exposes only `fastboot boot` as its
  fastboot verb — there is still no flash/erase/write method anywhere.
- Every command in `evidence.ITEMS` is read-only (sysfs/procfs/debugfs reads,
  `systemctl --failed`, `ip link show`); nothing redirects or writes on device.
- SHA-mismatch and identity-mismatch preflight refusals (no boot) and
  missing-evidence→BLOCKED semantics existed and still hold.
- Dry-run remains the default and constructs no transport.

## Unexpected device states (reviewed)

- **Android/ADB wrong state** (unauthorized/offline, not `boot_completed=1`,
  wrong model, multiple `device`-state units, device already in
  fastboot/Linux so adb is absent): identity preflight or the baseline gate
  refuses the boot; nothing is sent to a device whose state was not proven.
- **Fastboot instead of Android after reboot** (`05c6:900e`): the real
  transport aborts recovery with an explicit error; post-reboot identity
  recheck (F3) also rejects a wrong-but-booted Android.
- **Linux drops out mid-run** (USB disconnect, ssh never ready, device
  reboots during collect/soak): affected evidence is missing/`None`, checks
  surface `BLOCKED` (or the soak step fails) — never PASS (covered by the
  pre-existing `usb-disconnect` / `ssh-reconnect-fail` /
  `missing-telemetry` scenarios).

## Safety classifications (reviewed, unchanged)

kbuild `status` vs the QA overlay (`qa_profiles.json`) deliberately differ for
two monitor-only profiles: `experimental-battery` and `eink-probe` are
kbuild-`EXPERIMENTAL` but QA-`SAFE_READONLY` (monitor-only fuel gauge; stage-0
bus diagnostic with nothing powered and no DRM). That rationale is documented
in the overlay and was left as-is; the first-use runbook still mandates a
physically present operator for `integrated` (kbuild status
`COMPONENTS_VERIFIED`, QA `SAFE_READONLY`). No profile maps to
`FORBIDDEN_AUTO`; such a mapping would now be refused at authorization.

## Residual risks / unknowns (not fixed here)

- **`RealTransport` has still never touched hardware** (`VERIFIED_OFFLINE`
  argv-capture only): `adb -s`/`fastboot -s` argument order, ssh option
  handling and the NCM watcher interaction are inferred, not observed.
  First use must be supervised (see `FIRST_USE_RUNBOOK.md`).
- **Snapshot micro-window:** the source-path TOCTOU (minutes) is closed, but
  a same-user process able to write the session dir could still swap the
  snapshot between hashing and fastboot opening it (microseconds). Inode
  pinning via fd passing was deliberately not added (untestable offline
  against real fastboot; trusted-operator machine threat model).
- **Kernel-config provenance:** policy is checked against the operator-chosen
  host `.config` file, not a config extracted from the booted kernel
  (`IKCONFIG` is unavailable per the integration runbook). The authorized
  image SHA256 is the strong identity anchor; the config assertion trusts
  the supplied file content at read time (no config hash is recorded in the
  report — a worthwhile follow-up).
- **Visual prompts are manual:** the framework performs no frontlight/LED
  writes; during `wait_user` the operator must perform the actions from
  `docs/integration/HARDWARE_VALIDATION_RUNBOOK.md` items 9/11 and only then
  answer. Prompt *text* is plan-controlled (ids are allowlisted; exact text
  is not pinned) — read the prompt before answering.
- **Heuristic parsers remain** (pinned by fixtures, fail-safe direction):
  regulator-summary/gpio/thermal text formats, ADSP "any remoteproc running",
  WCN marker presence, FT5436 dmesg markers, `ro=1` substring, thermal zone
  count. `pinctrl` and `net_devices` evidence commands still end with
  `; true` (masked failures affect no PASS path: no check consumes `pinctrl`,
  and an empty `net_devices` fails the wlan check).
- **SMB2 runtime proof is limited:** psy text cannot prove a monitor-only
  driver wrote nothing; the hard gate is config policy (active-charging
  symbol forbidden everywhere, SMB2=`y` only in `charging-monitor`), and the
  runtime check now says so (`status=Charging` alone is not active control).
- **Interrupt during a real `fastboot boot`** may leave the host `fastboot`
  child orphaned (subprocess behaviour unverified offline, `UNKNOWN`).
  After a Ctrl-C during boot, verify USB/Android state manually before any
  resume — the runbook says how.
- Abort recovery is a single best-effort attempt with a 30 s budget; a slow
  Android boot can report recovery `failed` while the device later comes up
  (overall stays `ABORTED`; verify manually, do not auto-retry).
- `session.json` itself is unauthenticated local state: resume now
  hash-verifies evidence files against it and refuses verdict/provenance
  abuse, but a same-user editor of `session.json` is outside the threat model.
  Only resume sessions produced on this host in trusted directories.
- The global lock is a same-machine advisory flock; `QA_DEVICE_LOCK` can
  relocate it. Image files are hashed/copied without a size bound (local
  operator-supplied file; snapshot ≈ one extra image per session on disk).
- Default QA soak (3×60 s) is a smoke check, **not** the integration
  runbook's 30-minute soak (item 15) or its write-rejection items (3–4),
  which are deliberately not automated.

## Tests actually executed

- Adversarial probe script (19 scenarios + check-level probes): **all
  confirmed at base, all closed after fixes** (two probe artefacts —
  shared-image overwrite and a helper that silently reset `interval_s` —
  were identified and corrected during the audit; the underlying defects
  were re-confirmed with dedicated regression tests).
- `python3 tools/qa/test_qa.py` — **43 tests OK** (21 original + 22 audit
  regressions covering F1–F12).
- `python3 tools/run_offline_tests.py` (full) — **172 tests, 0 failed,
  0 skipped**; `--tier static` also exits 0 (pre-existing DTB skips listed).
- `python3 tools/qa/qa.py profiles` and an example-plan dry-run — resolve
  all 13 profiles through kbuild with real policy/status.
- Not executed: any hardware run, `adb`/`fastboot`/`ssh` against a device,
  kernel builds. Nothing here is `VERIFIED_DEVICE`.
