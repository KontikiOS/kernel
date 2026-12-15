# KontikiOS — Kernel / Build / QA Remediation Plan

**Repository:** `/home/pestix/code/KontikiOS/kernel`
**Candidate:** `consolidation/final-v2` @ `338cf81`
**Audit worktree / branch:** `/home/pestix/code/KontikiOS/kernel-final-review`, `audit/kernel-final-v2`
**Audit tests commit:** `beebacb`
**Production code changed:** none — this plan is for owner review.
**Device access during audit:** none. Hardware-only steps below are for the
designated hardware QA agent under the normal authorization/runbook.

---

## 0. How to use this plan

The audit commits 18 new RED offline tests
(`tools/kbuild/test_audit_kbuild.py`, `tools/qa/test_audit_qa.py`,
`tools/boot/test_audit_kernel.py`) that encode desired invariants for the
confirmed findings. They fail on `338cf81` by design; the existing 239 tests
still pass in full tier. During remediation, make each RED test green (or
supersede it with a stronger behavioral test). Do not weaken or delete the
existing safety tests to get green; fix production/test code and regenerate
evidence.

Severity/priority definitions:
- **P0 = mandatory before publishing `main` / using QA on hardware.**
- **P1 = mandatory before enabling the corresponding staged hardware feature
  (H5 HV, real QA run, storage-hardware regression, etc.).**
- **P2 = allowed after `main` publication, tracked with owner/deadline.**
- **P3 = documentation/cleanup.**

---

## 1. P0 — Mandatory before publishing `main`

### P0-1. Close release gate / cache false-PASS paths (B1, B2, B3, B4, B10)
**Findings:** B1, B2, B3, B4, B10 (and B9 provenance docs as part of same PR)

**Changes:**
1. **Gate key (`cache.gate_key`):**
   - Replace porcelain-status/content proxy with full content identity:
     `git rev-parse HEAD` + `git diff --binary` (tracked changes) + hashes
     of every untracked/non-ignored file under the repo (exclude only
     `build/`, `artifacts/`, `qa-evidence/`), or hash every file in the
     test input closure (including `.sh`, `.txt`, `.c`, `.py`, `.json`,
     `.patch`, `.config`, `.dts(i)`, docs if tests read them).
   - Include resolved pinned input hashes (Linux tarball, toolchain binaries,
     qemu-user, initramfs), Python version, host tool versions, and test
     runner code version in gate key.
   - Work correctly outside a git worktree (never empty git output).
   - Write gate record atomically under a lock; include test summary/log
     hash/timestamp; avoid concurrent pass/fail race; consider removing
     pass record on any failing run and verifying input identity on reuse.
2. **Shared source integrity (`cache._marker_ok`/`shared_src`/`pristine_src`/`verify_all`):**
   - At publication, write a per-file SHA-256 manifest (or deterministic
     full-tree digest excluding mtimes) into `.kontiki-cache.json` /
     sidecar for master and patched trees.
   - On every cache hit (`_master`, `shared_src`, `testenv.pristine_src`)
     verify manifest completely; mismatch → treat as miss, delete/rebuild
     under per-key lock (never silently reuse).
   - Verify `_chmod_ro` success (don't swallow OSError silently) and include
     the manifest hash in tree key/verification.
   - `cache verify` must verify tree contents and report/exit nonzero.
3. **Cache keys (`compile_key`, `dtb_key`, `boot_key`):**
   - Sanitize build environment passed to `make` to an explicit allowlist
     (or include effective `KCFLAGS`/`KBUILD_CFLAGS`/`LDFLAGS`/`MAKEFLAGS`/
     `PATH`-relevant vars in compile key); never inherit arbitrary env into
     a keyed build.
   - Include build script/packer source hashes (or a version contract) in
     compile/dtb/boot keys; include packer function/source hash in `boot_key`.
   - Widen toolchain hash coverage (compiler resource dir if used by build)
     and record host tool versions (or refuse unsupported versions).
   - Include all invocation flags in DTB key (or hash the build command
     definition).
4. **Boot verification (`checks.boot_image`, `kbuild.cmd_verify`):**
   - Parse legacy v0 header (`kernel_size`, `ramdisk_size`, `page_size`)
     and verify payload bytes/SHA-256 equal `Image.gz` + `board.dtb`
     concatenation (and no extra trailing bytes); reject unexpected
     ramdisk/second payload as appropriate.
   - `cmd_verify` must call the same complete check set as `build`:
     `config_checks`, `dtb_checks`, `cross_checks`, `vmlinux_symbols`,
     `initramfs embedded equality`, full `boot_image` payload check, and
     `manifest.json`/`SHA256SUMS` consistency (hashes, profile, outputs).
   - Policy `forbid_cmdline` should be checked against the full cmdline
     (including `MAINLINE_CMDLINE`), not only extra tokens.

**Acceptance tests:**
- `test_b1_dirty_test_input_content_changes_gate_key`,
  `test_b2_corrupted_shared_tree_is_not_used_as_cache_hit`,
  `test_b3_build_environment_is_in_compile_key`,
  `test_b4_boot_image_payload_must_match_image_gz_and_dtb` all GREEN.
- Add unit tests for non-git export gate key, GC with active tmp/held lock,
  concurrent gate record, `cmd_verify` catching tampered payload/cross-check.
- Re-run full offline tier twice with a modified dirty `.sh`/fixture in
  between and assert second `kbuild release` does NOT reuse gate PASS.

**Risk if skipped:** false release PASS, build from corrupted source,
wrong kernel payload published under an authorized config/commit.

### P0-2. Make QA config policy and config provenance fail-closed (Q1, Q2, Q5, Q8)
**Findings:** Q1, Q2, Q5, Q8 (and Q7 privacy in same QA PR)

**Changes:**
1. **Policy parity (`qa_checks.py`):**
   - Reject `in ("y", "m")` for all `forbid_config` symbols and
     `no_storage_forbids_config`; reject `CONFIG_CHARGER_QCOM_SMB2` any
     non-`n` outside `charging-monitor`; require `ACTIVE_EXPERIMENTAL` unset
     (`n` only); validate required `debian_required_config` and
     `storage_requires_config` exact values.
   - Derive/require feature driver symbols from kbuild plan/profile/manifest
     (`CONFIG_BATTERY_QCOM_PM660_FG`, `CONFIG_CHARGER_QCOM_SMB2`,
     `CONFIG_KONTIKI2_OSM_DIAG`, `CONFIG_DRM`/`CONFIG_DRM_MSM`/
     `CONFIG_DRM_PANEL_ONYX_K2_LINK`, `CONFIG_TOUCHSCREEN_EDT_FT5X06`,
     `CONFIG_SND_SOC_AW88194`, USB NCM/Debian list, etc.) instead of only
     generic policy lists. Share a single policy predicate/key set with
     kbuild to prevent drift.
2. **Config↔image/manifest binding:**
   - Add `kernel_config_sha256` to plan (or snapshot the config file into
     session dir, hash it, store like boot image); read/check only the
     snapshot, never a mutable path at check time.
   - If `build_manifest` is supplied: require manifest profile/features
     match plan, exact output keys (`boot/kontiki2-<profile>.img`,
     `out/.config`), compare `kernel_config_sha256` to manifest `.config`
     output hash and image SHA to manifest image output; fail/BLOCKED on
     mismatch/missing/schema errors.
   - Make manifest profile/schema validation explicit (no suffix matching);
     decide whether manifest is required for real runs (recommended yes for
     `release`/QA evidence).
   - On resume, include `kernel_config_sha256`/`build_manifest_sha256` in
     plan identity and never reuse a config from a different path/hash.
3. **Blocked/unknown profiles:**
   - `profile_info`/`validate_plan`/`authorize_real` refuse any profile
     absent from `qa_profiles.json` or kbuild `status=="BLOCKED"` /
     `blocked` non-empty (map to FORBIDDEN_AUTO or explicit REFUSED).
   - Add `experimental-dvfs-active` refusal test; ensure CLI `plan`, `run`,
     `resume`, `campaign` all refuse.
4. **Serial privacy (Q7):** create out-root/session dirs 0700 and
   plan/session/report/manifest files 0600 (use `os.open`/atomic temp with
   restricted mode); redact serial in `report.md`/non-essential reports or
   document handling; never include real serial in committed/tracked files.

**Acceptance tests:**
- `test_q1_forbidden_symbol_as_module_is_rejected`,
  `test_q2_required_feature_config_is_checked`,
  `test_q2_manifest_config_hash_mismatch_cannot_pass`,
  `test_q5_blocked_kbuild_profile_is_refused`,
  `test_q7_device_serial_evidence_is_not_world_readable` GREEN.
- Add negative tests for each `forbid_config` symbol `=m`, changed config
  file after preflight, manifest with wrong profile/suffix key, resume with
  changed config hash; verify existing 47 QA tests still pass.

**Risk if skipped:** QA can PASS an image/config violating policy; blocked
profile can be authorized; serial leaked.

### P0-3. Storage guard behavioral gate + hardware regression plan (K4, K5)
**Findings:** K4, K5

**Changes:**
1. Add a behavioral storage-guard test to the offline test suite (prefer a
   Python-driven pinned QEMU test wrapping `test_emmc_ro_qemu.sh` +
   `emmc_ro_adversary.c`, or a compiled unit/kunit-style harness of the
   guard predicates if QEMU host binary is unavailable; keep explicit
   static-tier skip only if pinned inputs/QEMU absent, never silently pass).
   Test at least: O_WRONLY/O_RDWR open, BLKROSET(0)/force_ro=0, write
   block/discard/erase, CMD6 allowlist and non-CMD_SET, CMD44/CQE path,
   MMC_DATA_WRITE mrq, MMC_IOC_CMD/MULTI/RPMB, EXT_CSD init skip; assert
   backing image SHA unchanged.
2. Tighten source guard edge cases K5: block `MMC_SWITCH` unless MMC card
   is known and switch allowlist passes; remove/gate `MMC_BUS_TEST_W`
   write exception; remove/move redundant `out_err` CQE guard; keep check at
   `mmc_mrq_prep` start; document allowed switches. Add tests for these.
3. Record QEMU/adversary evidence and request hardware QA regression of
   `integrated@7a4893e4…` (only designated hardware QA agent; do not run
   here). Until hardware regression passes, keep `integrated` labelled
   `VERIFIED_OFFLINE` for current image and do not claim `VERIFIED_DEVICE`.

**Acceptance:** `test_storage_guard_adversary_is_exercised_by_offline_gate`
GREEN; full QEMU/compiled adversary PASS; hardware QA report recorded with
image SHA; no regressions in existing 239 tests.

**Risk if skipped:** storage write protection regresses silently; data loss.

### P0-4. E-Ink HV state machine safety fixes / strict unreachability (K1, K2, K3)
**Findings:** K1, K2, K3 (and existing E-Ink audit ES gates)

**Changes:**
1. `k2_rails_down`:
   - Always call both clear operations (no `||` short-circuit), combine
     errors; check readback after both; if VCOM_EN clear fails still
     attempt EN clear; log both errors; keep rails_up true when off
     unconfirmed.
   - Handle `regulator_disable(v3p3)` failure as a real error/state:
     never clear `rails_up`/return 0 while `v3p3_on` remains true; keep
     retry/backstop state (`v3p3_pending_disable`), or keep `v3p3_on` and
     return -EIO; hv=0 pulse path must propagate/log failure and retry or
     fail safely.
2. Teardown:
   - Clear MD0 in every teardown path (`unprepare`, `remove`, `shutdown`,
     `disable`, timeout) before rails_down; on rails_down failure do not
     call `k2_bridge_down`/cut shared bridge supplies; keep retry work
     armed and prevent unbind/remove from freeing state while HV is
     unconfirmed (block/stop path; document unbind refusal).
   - On remove/shutdown cancel/drain work correctly then perform same safe
     stop; no bridge down if off unconfirmed.
3. Probe error propagation: propagate `PTR_ERR` via `dev_err_probe`
   correctly (`-EPROBE_DEFER` only for defer, hard error for invalid/
   missing required supplies/GPIOs/clocks); validate optional GPIO policy.
4. If any of K1/K2 cannot be completed before main publication, implement
   an explicit compile-time/lint gate that makes `hv=1`/DVFS/expected-vcom
   impossible in published profiles and document; still prefer fixing code
   because the HV driver is in the tree. Do **not** run H5 HV without
   fixing and hardware runbook gates.

**Acceptance:** `test_k1_*`/`test_k2_*` GREEN; add offline fault-injection
harness for E-Ink state machine (mock I2C/regulator/GPIO/timeout) covering
EN clear fail, VCOM clear fail, V3P3 disable fail, pwrgood timeout, FAULT
nonzero, remove/shutdown while unconfirmed; existing 0015 invariants and
test_eink still pass; shipped `experimental-eink` DTB checks still pass.

**Risk if skipped:** latent HV stay-on/panel damage on future H5; shipped
hv=0 currently protected only by unreachability/DVR absence.

### P0-5. QA resume/identity/state correctness (Q3, Q4, Q6)
**Findings:** Q3, Q4, Q6

**Changes:**
- Q3: on resume require fresh device identity proof (adb serial when in
  Android; if RAM-booted, operator attestation recorded or BLOCKED/UNCONFIRMED
  rather than PASS); include config/manifest hashes and source commit in
  plan identity comparison; don't reuse prior observed serial as fresh
  observation; bind post-resume evidence to session/device attestation.
- Q4: define wait_user contract: either pause execution safely before
  check/recovery and keep session resumable with explicit state, or treat
  unanswered/EOF as terminal BLOCKED/FAIL and never advertise WAITING
  resume; never report `WAITING_FOR_USER` after rebooting device without
  marking session not resumable; remove unused `user_rerun`.
- Q6: `ssh_run` require `key in allowed`, `isinstance(command, str)`,
  non-empty, exact match; add tests.
- Q7 privacy as part of P0-2.

**Acceptance:** add tests:
  - resume with different transport serial / changed config hash refused or
    BLOCKED, not PASS;
  - wait_user None mock confirms no misleading waiting/resume;
  - `ssh_run` rejects `(unknown, None)`/empty/non-string;
  - existing 47 QA tests + new tests pass.
(Existing `test_q8` etc remain green.)

**Risk if skipped:** wrong-unit evidence/PASS on resume, unusable WAITING
sessions, allowlist exception.

### P0-6. Fix build work-dir/lint/campaign/cache concurrency safety (B5, B6, B7, B8)
**Findings:** B5, B6, B7, B8

**Changes:**
- B5: acquire scheduler slot + per-profile lock before deleting/creating
  `build/<profile>`; build into unique temp dir and atomically publish
  outputs (`Image`, `Image.gz`, `board.dtb`, boot image, manifest,
  `SHA256SUMS`, `build.log`) or keep last good on failure; make campaign
  summary atomic/unique.
- B6: run campaign build subprocesses in a new process group; on timeout
  terminate/kill group, reap, stop campaign (or explicitly record/skip
  only after cleanup); verify scheduler fds/descendants; add harness test.
- B7: make `gc` lock-aware and age-based for `.tmp-*`; update access
  timestamp on lookup/restore; skip locked/active entries; delete via
  rename+trash under lock; decide source tree retention/GC policy; test
  concurrency.
- B8: make `lint_dts` write only into temp dir with private include layout
  (or extend parser to resolve includes without source write); no `.lint-*`
  in `tools/boot/dts`; handle concurrent lint; lint explicit DTS too.
- B9: manifest records explicit DTS/includes/preprocessed DTS hash and
  dirty diff/untracked hashes (or refuse dirty release); update
  BUILD_PIPELINE.md shared-cache reality.

**Acceptance:** `test_b8_*` GREEN; add concurrency tests B5–B7; full tier
green (without failing audit tests after fixes).

### P0-7. Evidence label/documentation correction (K9)
- Standardize status values: replace `COMPONENTS_VERIFIED` with documented
  label or define/include it explicitly; `docs/integration/PROFILES.md:16`
  and `SUBSYSTEM_STATUS.md` must tie `VERIFIED_DEVICE` to image hash
  `2059c73d…` (old), mark current `integrated@7a4893e4…` as
  `VERIFIED_OFFLINE` / hardware regression pending, and update stale test
  counts/pipeline claims. Add a doc/data consistency check if practical.
**Acceptance:** reviewer confirms no current-image VERIFIED_DEVICE overclaim;
profiles.json/doc consistency test passes.

---

## 2. P1 — Mandatory before staged feature hardware use

### P1-1. E-Ink H5 (any HV / waveform hardware run)
- Complete P0-4 K1–K3 fixes.
- Close existing E-Ink audit ES gates before H5:
  ES-8 (backstop vs INIT frame timing), ES-9 (panic/WDT/warm reset HV
  persistence), ES-10/ES-11 (neutral first frame/double-drive contract),
  ES-12 (userspace accepted signal/error visibility), ES-14 (16-bit temp
  read safety), ES-17/ES-19/ES-20 state machine/fault injection, VCOM DVR
  read (H2) and GRB/byte-order low-voltage check (H3), thermal policy and
  waveform DC accounting (H4/H5). Review `EINK_HARDWARE_VALIDATION_PLAN.md`.
- Only then supervised H5 with explicit authorization, DVR entered via
  reviewed DT change, `hv=1` via reviewed cmdline/build; runbook stop
  conditions/independent power cut.

### P1-2. Real hardware QA framework use
- Complete P0-2, P0-5 QA fixes plus Q8 manifest schema.
- Review Q3 identity/resume; test RealTransport argv/ssh/ADB on hardware
  under supervised runbook only (currently `VERIFIED_OFFLINE` only); verify
  global lock/campaign lock behavior; document abort recovery serial/model
  recheck and fastboot orphan handling.
- Ensure serial not leaked in evidence; operator authorization process.

### P1-3. Storage hardware regression
- Designated hardware QA agent runs `integrated@7a4893e4…` (or rebuilt
  after fixes) per `HARDWARE_VALIDATION_RUNBOOK.md`, including write
  rejection/BLKROSET/ioctl/force_ro/sysfs tests, read-only mount, 30-min
  soak; record raw evidence + image hash. Do not promote to `VERIFIED_DEVICE`
  until passed.

### P1-4. Shared-rail combined profiles / experimental features
- Before enabling any profile combining touchscreen + E-Ink (shared
  `pm660_l11`) or wireless + E-Ink (shared `pm660_s5`/`l6`) or touchscreen
  stockseq on hardware: verify regulator refcount/parent sequencing,
  no back-feed, and add profile DTB/config tests for combined features.
- Touchscreen: resolve ENXIO (outside this consolidated audit; excluded
  independent worktrees untouched); fix K8 effective-code tests; validate
  axis/IRQ/rails on hardware when investigation finishes.
- Wireless/audio/battery/charger/DVFS/idle: follow their validation plans
  (`docs/...`) with supervised RAM-only runs, no storage; keep `OFFLINE`
  until recorded.

---

## 3. P2 — Allowed after `main` publication (tracked debt)

| Item | Findings | Rationale |
|---|---|---|
| Battery FG binding/design props + monitored-battery parsing | K6 | read-only monitor safety unaffected; userspace telemetry gaps; add properties or fix docs/binding & tests |
| AW88194 remove/shutdown mute/powerdown | K7 | experimental audio isolated; add callbacks + tests before audio hardware validation |
| E-Ink probe error-code cleanup | K3 | only error reporting/deferred probe; not shipped DT behavior |
| Storage guard hardening (non-MMC/NULL CMD6, BUS_TEST_W, out_err cleanup) | K5 | current eMMC-only no-CQE/no-MMC_TEST profile covered; refactor before SD/CQE enabling |
| Touchscreen test effective-tree assertions | K8 | test quality; fix with touchscreen branch work |
| Debugfs diagnostic minor hardening (`IS_ERR` checks, unbind behavior) | K3/arch notes | opt-in diagnostics only; document supervised use |
| Leftover temp cleanup in `shared_src`/`patchset` failure, tar filter Python<3.12, scheduler env validation, source-tree GC | B2/B3/B7 | crash recovery/defense-in-depth; add tests |
| Docs: BUILD_PIPELINE stale shared-src statement; QA runbook test count; FIRST_USE/RUNBOOK WAITING/BLOCKED contradictions | B9/K9/Q4 | update alongside fixes |

---

## 4. Suggested remediation order (PR sequence)

1. **PR-A (Build correctness):** B1+B2+B3+B4+B10 (+ B8/B5/B6/B7 as separate
   or grouped commits) with tests; regenerate gate; ensure no false PASS.
2. **PR-B (QA fail-closed):** Q1+Q2+Q5+Q6+Q7+Q8 + Q3/Q4 state/identity;
   update QA audit/rubric; tests.
3. **PR-C (Storage test/safety):** K4+K5; add QEMU/compiled adversarial test
   into gate; request hardware regression.
4. **PR-D (E-Ink HV safety):** K1+K2+K3 fault-injection + state machine
   refactor; ensure shipped hv=0 unchanged/DT checks pass; update E-Ink
   audit docs; only then plan H5.
5. **PR-E (Docs/evidence):** K9/B9, status vocabulary, stale docs, test
   counts; ensure current image labels honest.
6. **PR-F (Deferred experimental debt):** K6, K7, debugfs cleanup, test
   improvements K8; before enabling each feature on hardware.

Each PR: add/adjust tests at same layer, run `tools/run_offline_tests.py
--tier full` (must be 0 failed/0 skipped for final gate), run `kbuild
lint`, and for build-affected PRs rebuild only needed profiles via
`kbuild release` (scheduler budget 6 tokens/≤2 builds) and record hashes in
manifest/audit evidence.

---

## 5. Verification matrix (post-remediation)

| Finding | Minimum acceptance test |
|---|---|
| B1/B10 gate content/env | edit dirty `.sh`/fixture/toolchain input → gate key changes; release re-runs gate; add non-git test |
| B2 shared src integrity | mutate a cached tree → verify_all reports bad and next build rebuilds clean tree |
| B3 key completeness | change KCFLAGS/packer/toolchain resource → key changes; output hash change matched |
| B4 boot payload/verify | tamper payload with valid header/cmdline → boot_image/verify fail; config/DT pairing tamper → verify fail |
| B5 build publication | concurrent `--force`/scheduler timeout preserves old build; interrupted write never publishes partial |
| B6 campaign timeout | fake child/grandchild timeout → no orphan process survives; campaign stops/cleans |
| B7 gc concurrency | held lock/active tmp preserved; hit refreshes LRU; concurrent store/lookup safe |
| B8 lint | no file created under tools/boot/dts; concurrent lint pass; source git status clean |
| Q1/Q2 config policy/binding | `=m` forbidden rejects; missing feature symbols reject; manifest config hash mismatch reject; config snapshot immutable; changed config after preflight reject |
| Q3/Q4/Q5/Q6/Q7/Q8 QA | resume identity/config provenance refusal; waiting state contract test; blocked profile refused everywhere; `ssh_run` type/key tests; modes 0600/0700; manifest schema/suffix negative tests |
| K1/K2/K3 E-Ink | fault-injection mock tests for both clears/V3P3 fail/teardown ordering/unconfirmed off; RED static tests green; existing 0015/DTB/eink tests pass |
| K4/K5 storage | adversarial behavior test in offline gate; edge cases (NULL/non-MMC CMD6, BUS_TEST_W, CQE path) covered; QEMU/hardware result recorded |
| K6/K7/K8/K9 | FG design props or docs/binding aligned; AW88194 remove/shutdown mute; touchscreen effective patched-tree assertions; evidence labels/doc consistency test |
| K4 hardware | hardware QA report for current image SHA with eMMC RO guard write-rejection/soak evidence recorded by designated QA only |

---

## 6. Residual risks / owner decisions

1. **Device access:** none performed; every `VERIFIED_DEVICE` claim remains
   carried evidence until designated QA re-runs current image. Hardware-
   dependent risks: E-Ink HV/waveform/VCOM, eMMC guard behavioral
   regression, FT5436 ENXIO, battery/FG calibration, wireless/audio
   firmware/rails, PSCI retention/suspend/OSM ownership.
2. **Provenance threat model:** local cache/QA files are same-user
   mutable; hashes/manifest records protect against accidental drift/corruption
   and release-gate mistakes, not a malicious same-user attacker replacing
   all artifacts and metadata. Decide explicit threat model and, if needed,
   sign manifests/keep evidence outside writable cache.
3. **Q2 config binding design:** if `IKCONFIG` unavailable, the image
   SHA-256 + manifest is the only binding; owner must decide whether QA
   requires manifest/hash or accepts operator-supplied config as a
   non-authoritative annotation. For fail-closed claims, require manifest
   match and snapshot config at session start.
4. **E-Ink HV reachability:** even with `hv=0` shipped, the driver contains
   HV code; owner should decide whether to land K1/K2 fixes before main
   (strongly recommended) or add an explicit build/lint gate preventing any
   `hv=1`/expected-vcom build until fixed. Do not arm H5 on current code.
5. **K5 storage guard scope:** current eMMC-only profile with no CQE/MMC_TEST
   makes residual edges low; any future SD/CQE/MMC_TEST enablement must
   first harden and behaviorally test guard.
6. **Test/tooling gaps:** fixing RED tests will change total test count;
   update docs/runbooks and ensure `--tier full` remains 0 skipped/failed
   before release; QEMU/hardware tests not available in this audit must be
   run by authorized environment.
