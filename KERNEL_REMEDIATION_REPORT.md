# KontikiOS — Kernel / Build / QA Remediation Report

- **Worktree:** `/home/pestix/code/KontikiOS/kernel-final-review`
- **Branch:** `audit/kernel-final-v2`
- **Audited candidate:** `consolidation/final-v2` @ `338cf81` (`338cf81003359de874a48f41924958bc1bd744e1`)
- **Audit test commit:** `beebacb` (`KERNEL_AUDIT_FINDINGS.md`, `KERNEL_REMEDIATION_PLAN.md`)
- **Device access:** none (no adb/fastboot/EDL/device SSH/flash/boot). Hardware-only items remain
  for the designated hardware QA agent.
- **Evidence labels:** `VERIFIED_SOURCE` (code inspection), `VERIFIED_OFFLINE` (offline
  tests/builds/QEMU), `VERIFIED_DEVICE` (carried historical reader evidence only), `UNKNOWN`,
  `BLOCKED`.

## 1. Result summary

- All **18 audit RED tests** are green via production fixes; no safety assertion was weakened.
  New remediation tests cover non-git gate keys, pinned-input identity, boot payload tampering,
  cache GC concurrency, campaign process-group timeout, `cmd_verify` consistency, QA
  config/manifest binding, blocked profiles, resume identity, `wait_user` pause, parser
  strictness/private files, storage-guard predicates, and document/data consistency.
- **Full offline gate:** **287 tests, 0 failed, 0 skipped** (`tier=full`;
  `python3 tools/run_offline_tests.py --tier full`, re-run after this report commit; see final
  handoff log `/tmp/opencode/remediation_full_gate_final.log`).
- **Rebuilds:** all seven affected profiles rebuilt from clean commit `478f21d` (dirty=false,
  untracked=0) and passed the strengthened `kbuild.py verify` + `kbuild.py lint`:
  `integrated`, `experimental-eink`, `experimental-battery`, `experimental-audio`,
  `charging-monitor`, `storage-ro`, `idle-safe`.
- **eMMC guard runtime evidence:** compiled guard-predicate harness in the mandatory full gate
  plus a full QEMU virt SDHCI/eMMC adversary **PASS** with unchanged backing image SHA-256
  (virtual hardware only, `VERIFIED_OFFLINE`). QEMU exposed and drove two additional fixes:
  MMC init `CMD6` must remain possible before `host->card` publication, and a rejected mrq must
  not be retried through `__mmc_start_request()` without re-running `mmc_mrq_prep` (which crashed
  `sdhci_send_command`).
- **Documentation:** evidence labels, old/current image digests, shared-cache pipeline,
  manifest provenance and QA `wait_user`/resume contracts corrected; doc/data consistency tests
  added.

**Still blocking a hardware-verified publication / device use:** the physical-device regression
of the **current rebuilt** `integrated` (and `storage-ro`) image has not run. Only historical
image `2059c73d…` is `VERIFIED_DEVICE`; current rebuilds are `VERIFIED_OFFLINE` /
`COMPONENTS_VERIFIED` and must not be labeled or used as hardware-verified until the
designated QA agent records the `HARDWARE_VALIDATION_RUNBOOK.md` items on the new digest.
E-Ink H5 (any HV), active CPUFreq/OSM scaling, active charging and suspend remain blocked by
policy; none is enabled by any profile.

## 2. Commits

| Commit | Scope |
|---|---|
| `db3b981` | kbuild: gate/cache integrity, boot payload/verify, atomic publication, campaign/GC/lint concurrency (B1–B10) |
| `5adc2d1` | QA: fail-closed config policy/binding, blocked profiles, resume identity, `wait_user` pause, private files (Q1–Q8) |
| `cec1a39` | storage: RO-guard edge hardening + compiled predicate gate test (K4/K5) |
| `878902d` | kernel patches: E-Ink HV state machine/probe errors, battery design props, AW88194 teardown (K1–K3/K6/K7) |
| `b4e6d2a` | kbuild: recursive removal of read-only shared source trees |
| `13633fd` | tests: effective FT5436 patched-tree assertions (K8) |
| `f360391` | storage: keep MMC init CMD6 working and prevent blocked-request retry bypass (QEMU-found K5 follow-up) |
| `478f21d` | docs: evidence labels, shared-cache pipeline, QA resume/`wait_user` contracts, consistency tests (B9/K9/Q4) |
| final HEAD | `KERNEL_REMEDIATION_REPORT.md` (this report; see `git log -1`) |

## 3. Finding → fix → evidence

Status legend: **Green** = mandatory full-tier test(s) pass; **Source + offline** = verified by
source review and/or build/verify/QEMU evidence without a dedicated unit test.

| ID | Fix implemented | Verification / evidence |
|---|---|---|
| B1 | `cache.gate_key` now hashes full working-tree content/symlinks (plus HEAD/diff; works outside git), resolved pinned-input/toolchain/host-tool identity and Python; gate records atomic under lock, failed run deletes pass record. | `test_b1_dirty_test_input_content_changes_gate_key`; `GateKeyNonGitTest` (non-git export + pinned identity); full-tier gate. **Green** |
| B2 | Source cache marker v3 stores deterministic `tree_sha256` over paths/modes/symlinks/contents; recomputed on every shared/pristine hit and by `cache verify`; corrupt/mismatched tree removed and rebuilt under per-key lock; strict `_chmod_ro`; read-only tree force-removal fixed. | `test_b2_corrupted_shared_tree_is_not_used_as_cache_hit`; `test_build_cache` suites; `cache verify` / full gate. **Green** |
| B3 | Sanitized `make_env` allowlist; compile key includes effective env allowlist, build-code hashes, toolchain bin hashes/versions, host tools, repro pins and CC; DTB key includes flags + code hashes; boot key includes packer code hashes. | `test_b3_build_environment_is_in_compile_key`; existing compile/dtb/boot key sensitivity tests; rebuild reproducibility. **Green** |
| B4 | `boot_image` parses legacy-v0 header and verifies payload bytes/SHA-256 equal `Image.gz`+DTB with no extra/ramdisk payload; full forbidden-cmdline check; `cmd_verify` runs complete checks, manifest/SHA256SUMS/output consistency, cross checks, initramfs equality and boot payload. | `test_b4_boot_image_payload_must_match_image_gz_and_dtb`; `BootPayloadTest`; `CmdVerifyTest`; `verify` passed on all 7 rebuilds. **Green** |
| B5 | Build runs in a unique temp work dir after acquiring profile lock + scheduler slot; atomic publish with backup swap keeps last good on failure; manifest/tmp publication atomic. | Source-verified (`build.py`), exercised by 7 clean rebuilds + `verify`; no dedicated failure-injection test. **Source + offline** |
| B6 | Campaign build subprocess in its own process group; timeout SIGTERM/SIGKILLs group, reaps it, stops campaign; unique atomic campaign summary. | `CampaignTimeoutTest.test_timeout_kills_process_group`. **Green** |
| B7 | `gc` is lock-aware and age-guarded for `.tmp-*`, uses `.access` mtime LRU, skips locked artifacts, deletes via rename+trash; lookup/restore refresh access under shared lock. | `GcConcurrencyTest` (`locked/fresh tmp preserved`, `locked artifact skipped` + LRU refresh); existing GC tests. **Green** |
| B8 | `lint_dts` uses private temp include layout; explicit DTS lint also covered; no `.lint-*` writes in tracked source tree. | `test_b8_lint_does_not_write_probe_into_source_tree`; `kbuild lint` clean. **Green** |
| B9 | Manifest records explicit DTS source hash or DT fragment hashes, preprocessed/decompiled DTS hashes, dirty `tracked_diff_sha256` and untracked hashes; `BUILD_PIPELINE.md` now documents shared read-only cache/CAS reality. | New manifest fields present in all 7 rebuilt manifests; `TestEvidenceDocsConsistency`; docs review. **Green** |
| B10 | Gate key includes resolved Linux/stock/qemu-user/initramfs/toolchain-bin+version/host-tool identity and Python version/executable, not only `tools/`/`integration/` files. | `GateKeyNonGitTest.test_pinned_input_identity_changes_gate_key`; `test_b1...`; full gate. **Green** |
| Q1 | All forbidden/no-storage/SMB2 policy checks reject any non-`n` value including `=m`; required exact values enforced; shared policy list. | `test_q1_forbidden_symbol_as_module_is_rejected`; config-policy tests. **Green** |
| Q2 | Shared `policy.feature_required_config` consumed by both kbuild and QA (driver symbols for touchscreen/FG/SMB2/DVFS/DRM/audio/USB etc.); config/manifest snapshots private and hash-bound; manifest schema/profile/exact output keys/config/image hash enforced. | `test_q2_required_feature_config_is_checked`; `test_q2_manifest_config_hash_mismatch_cannot_pass`; `ConfigBindingRemediationTest`; eink required symbols test. **Green** |
| Q3 | Resume refuses changed plan/config/manifest/source/transport provenance; always re-observes fresh ADB identity; unconfirmed identity on resume => `BLOCKED`, never `PASS`; evidence files reused only after SHA-256 check. | `test_resume_rejects_changed_config_content`; `test_resume_without_fresh_adb_identity_blocks`; existing resume tests. **Green** |
| Q4 | Unanswered `wait_user` pauses before `check`/`reboot_android` with `paused_before_recovery=true` and `return_to_android=WAITING_FOR_USER`; docs define resume/identity and manual-recovery contract. | `test_wait_user_pauses_before_recovery`; `TestEvidenceDocsConsistency`; QA runbook/README updated. **Green** |
| Q5 | `status=BLOCKED` and unknown/overlay-unknown profiles refused in `profile_info`/`validate_plan`/`authorize_real` and CLI plan/run/resume/campaign. | `test_q5_blocked_kbuild_profile_is_refused`; `test_blocked_profile_refused_everywhere`. **Green** |
| Q6 | `ssh_run` requires allowed key, string, non-empty and exact allowlist command; rejects `None`/empty/non-string/unknown. | `test_q6_ssh_run_rejects_non_string_none_allowlist_match`; `test_ssh_run_rejects_empty_and_non_string`. **Green** |
| Q7 | Out-root/session dirs 0700; plans/sessions/reports/manifests/evidence files 0600; serial redaction/handling documented. | `test_q7_device_serial_evidence_is_not_world_readable`; `test_plan_and_output_files_are_private`; `test_session_files_private_including_evidence`. **Green** |
| Q8 | Manifest validation requires schema 1, exact profile/features and exact `out/.config` + `boot/kontiki2-<profile>.img` output keys, hash match; suffix/wrong-profile/wrong-schema rejected. | `test_manifest_schema_profile_and_exact_key_are_enforced`; `test_manifest_config_hash_mismatch_with_valid_config_fails`. **Green** |
| K1 | `k2_rails_down` clears VCOM_EN and EN without short-circuit, combines errors, preserves `rails_up`/`v3p3_on` on V3P3 disable failure and returns error; hv=0 path propagates/retries failure; read-back gating retained. | `test_k1_rails_down_does_not_short_circuit_the_second_clear`; `test_k1_v3p3_disable_failure_is_not_reported_as_success`; `test_eink` new state tests. **Green** |
| K2 | Teardown (`unprepare`/`remove`/`shutdown`) clears MD0 before rails-down; `remove`/`shutdown` do not call bridge-down when rails-off is unconfirmed and rearm retry; probe/HV unreachability unchanged (`hv=0` shipped, no DVR). | `test_k2_teardown_clears_md0_before_rails_down`; `test_k2_remove_shutdown_do_not_drop_bridge_after_unconfirmed_off`; `test_eink`. **Green** |
| K3 | Probe propagates real `PTR_ERR` via `dev_err_probe` for required GPIOs/supplies/clocks; optional regulator uses `devm_regulator_get_optional`; no blanket `-EPROBE_DEFER`/`-EINVAL` masking. | `test_probe_propagates_real_errors` in `test_eink.py`. **Green** |
| K4 | Full gate compiles actual guard predicates extracted from patch 0004 (write-data incl. `BUS_TEST_W`, write/erase/CQE opcodes, CMD6 card/allowlist/mode/set, PART_CONFIG, reads, guard-off) and checks QEMU harness coverage; optional QEMU wrapper via `KONTIKI_EMMC_QEMU_IMAGE`/`_INITRAMFS`. | `test_storage_guard_adversary_is_exercised_by_offline_gate`; `StorageGuardPredicateTest`; full QEMU adversary **PASS** (virtual eMMC `emmc.img` SHA-256 unchanged). **Green / VERIFIED_OFFLINE** |
| K5 | Removed `MMC_BUS_TEST_W` write exception; rejects unknown/non-MMC CMD6; removed redundant/dead `out_err` guard; guard at `mmc_mrq_prep` after request init disables retries on rejection; MMC card published to `host->card` early during init so legitimate init CMD6 passes; documented allowed EXT_CSD switches. | `test_guard_has_no_bus_test_exception_and_blocks_unknown_cmd6`; predicate harness; QEMU PASS (including init + retry crash regression fix). **Green** |
| K6 | FG reads `monitored-battery`, retrieves `battery_info` and exposes `CHARGE_FULL_DESIGN`, `VOLTAGE_MIN_DESIGN`, `VOLTAGE_MAX_DESIGN`. | `test_fg_driver_exposes_battery_design_properties_from_binding`; rebuilt `experimental-battery`/`charging-monitor`/`idle-safe` verify. **Green** |
| K7 | AW88194 I2C driver has remove and shutdown callbacks that mute and power down the amplifier under lock. | `test_aw88194_driver_mutes_and_powers_down_on_remove_shutdown`; rebuilt `experimental-audio` verify. **Green** |
| K8 | Touchscreen tests assert effective patched `edt-ft5x06.c` for modern profile (0x9F/0xA6, final table, no `{0x55,0xAA}` write) and legacy profile. | `TestTouchscreenEffectiveTree` in `tools/boot/test_touchscreen.py`. **Green** |
| K9 | Standardized profile status vocabulary and defined `COMPONENTS_VERIFIED`; tied `VERIFIED_DEVICE` to old image `2059c73d…` only; marked current rebuilds `VERIFIED_OFFLINE`/hardware-regression pending; corrected stale pipeline/QA docs; added doc/data consistency tests. | `TestEvidenceDocsConsistency` (vocabulary, integrated row, status doc ties, cache/pipeline docs, QA runbook count/contract). **Green** |

## 4. Rebuilt artifacts (all built at clean `478f21d`; `manifest.integration_repo.dirty=false`)

| Profile | Boot image SHA-256 | Image.gz SHA-256 | board.dtb SHA-256 |
|---|---|---|---|
| `integrated` | `f0d347c8950814d93e539af71b774ea7c3744a74fe31717938bbbb675dff4f09` | `d7a75afa59b949d2b6a7584835825738f25687ef0aabdd8add60b9c2b3433ac8` | `e25043d848738210260965b43dddf4a4634f5486318bba79d4eca3732ede5615` |
| `experimental-eink` | `2d2fc2029644f508a24a336b8ff860b34f5f517d6055950da76bb86b10f49e84` | `f66e83bd80c30415815d78b4db09654ebd9048f39139dbaf88eaca72a71b5af2` | `39cda433153a64a1e90d7ef9c3f32bda16d34d0486e934a9b0397d0877cc0b1f` |
| `experimental-battery` | `fb0f5a6890e12f91d89adca2ea387016576a1a608b32629ae559dfe87826eb63` | `adef65062d80ffa1afd5f47de8ef00440ca5d61cdcdb65a0fccd1b19ad2801b6` | `4a99d5c991000a657c2a677f65a38ddf80c4ea8ba11ff2a03d354160467c6fb6` |
| `experimental-audio` | `395351dd291c95373efd8f2afc6f51144a710d10e5cd89ebc725571bbec1ed7b` | `d9a9ad4f71139e1c3bb594fbaf878d0a05bec5e88ad111587e970f970b911a6d` | `1c50755b1a1cd54042e34d140bf60dcd8fb0091c96dba2bf7316e5075722da41` |
| `charging-monitor` | `3bbb61fee4ce1822e8edbeff4695e2eb2e27b6a43614378f706c3248ae716978` | `44f82801a9f7feda151c1c38fe1c844f73dbd40450ab6a6ed784763555be0b08` | `e01584ab83583238c27f18cc954eaac8df175f8eb9a957a19775da04dbb6fa59` |
| `storage-ro` | `0efa83fcbbe1cad4e1840fe8e2fcae319b69a026b9ff357b4ecc3af4b6ba8342` | `b0ec32574ed259c73cefd266b916b41bcf7225ba960db98ca39fcd4559ebc467` | `3e5609650bbe2e02143c9aa71ecd0cc6fef3ebb0b4c4077c0d596de0eb12788a` |
| `idle-safe` | `433573a6b50cfea883a78d9e1e1dc533a2ee7fc1965177e836c09fe49eff7f52` | `4ebddb76e72f8347345506b7d0717cecc019b731cb661c0d15d324c2ba167797` | `0a1ed29c6703c596dd58d6e18780b06a8dd1b23d3e9a50114ec4bdf4753e6883` |

All seven passed `python3 tools/kbuild/kbuild.py verify <profile>` (manifest/features/outputs/
SHA256SUMS/config+DT policies/cross-checks/symbols/initramfs/boot payload). `kbuild.py lint`
passed all buildable profiles and refused `experimental-dvfs-active` as expected.

## 5. QEMU eMMC adversary evidence (`VERIFIED_OFFLINE`, virtual hardware only)

- Kernel: `/tmp/opencode/remediation-qemu/out/arch/arm64/boot/Image`, SHA-256
  `21fc1c1fe21de85bfa7a09125b7c4faef9e6ad58e78f31e4a250a38eddecc507` (QEMU virt config with
  `CONFIG_MMC_RO_GUARD=y`, `CONFIG_MMC_RO_GUARD_LOCKED=y`, `CONFIG_MMC_SDHCI_PCI=y`; built from
  the final patch-0004 storage tree with pinned clang/lld 23.1.5).
- Adversary binary: `emmc_ro_adversary`, SHA-256
  `7d9ab4e052d63a9307081bb6df535c1e9badf9bf7d63503d2309a155a6e033d9`.
- Backing image 44 MiB virtual eMMC, mounted read-write in QEMU with hostile
  `mmc_core.ro_guard=0` cmdline: `emmc.img` SHA-256
  `55efd7cec83545a734c9722673986e4fb210d097933e5c810d30a433558d76dd` before and after.
- Serial log: `step1-ro-reads-ok`, `step2-write-opens-denied`, `step3-blk-ioctls-denied`,
  `step4-sysfs-bypass-denied`, `step5-mmc-passthrough-rpmb-denied`,
  `step6-dirty-journal-and-ro-noload-ok`, `konos-emmc-ro-guard-verified`,
  `konos-qemu-emmc-test-complete`; QEMU exit 0; PASS line confirms unchanged backing SHA-256.
- The optional Python wrapper test (`KONTIKI_EMMC_QEMU_IMAGE=...` +
  `KONTIKI_EMMC_QEMU_INITRAMFS=...`) was also run: **ok**.

## 6. Tests actually executed

- `python3 tools/run_offline_tests.py --tier full` — **287 tests, 0 failed, 0 skipped**
  (`tier=full`; final run after this report commit, log
  `/tmp/opencode/remediation_full_gate_final.log`). Includes all 18 audit RED tests, new
  remediation suites, compiled storage-guard predicate harness, and doc consistency tests.
- `python3 tools/kbuild/kbuild.py verify` on all seven rebuilt profiles — passed.
- `python3 tools/kbuild/kbuild.py lint` — buildable profiles passed; blocked profile refused.
- `python3 tools/kbuild/kbuild.py build <profile> --force -j 3` pairs under global scheduler for
  seven profiles — all rc=0 at clean `478f21d`.
- QEMU adversary + optional wrapper test — PASS.
- **Skipped/failed:** none in the final full tier. In the optional `--tier static` CI mode,
  pinned-input tests are skipped by design; no hardware/device tests exist or were run here.
- Earlier full gate at `13633fd`: 283 tests passed (before docs/consistency tests were added).

## 7. Remaining risks, limitations and blockers

1. **Hardware regression pending (publication/device-use blocker for hardware-verified
   claims):** current rebuilt `integrated` (`f0d347c8…`) and `storage-ro` (`0efa83fc…`) have not
   been booted on the reader. `VERIFIED_DEVICE` belongs only to historical `2059c73d…`;
   `COMPONENTS_VERIFIED`/`VERIFIED_OFFLINE` labels are intentional. Designated hardware QA must
   run `docs/integration/HARDWARE_VALIDATION_RUNBOOK.md` (including write-rejection/soak items)
   and record the new image SHA-256 before promotion.
2. **QEMU is not the physical eMMC:** the adversary validates the virtual SDHCI/eMMC path and
   guard code; Samsung eMMC firmware/HS400 behavior and the device-specific controller remain
   `UNKNOWN` until hardware regression.
3. **E-Ink H5 remains blocked:** `hv=1` is unreachable in shipped profiles (no
   `onyx,expected-vcom-dvr`, `hv=0`); K1–K3 fixes do not clear the remaining E-Ink audit/HV
   gates (ES-8/9/10/11/12/14/17/19/20, H2 DVR read, H3 GRB/byte-order check, H4/H5 thermal/DC
   accounting). Residual limitation: DRM `.remove`/`.shutdown` callbacks are `void`, so while
   they now clear MD0, avoid bridge-down and rearm retry when rails-off is unconfirmed, they
   cannot completely refuse devm context release on unbind if HV were ever confirmed on and
   the rails-off failure persisted; keep H5 blocked until the state machine is fully audited.
4. **Experimental features remain blocked/offline by design:** active CPUFreq/OSM DVFS
   (`experimental-dvfs-active` refuses to build; `CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL`
   forbidden), active charging (`ACTIVE_EXPERIMENTAL` forbidden), system suspend/hibernation/
   autosleep forbidden in every profile; wireless/audio/battery/FG-chemistry/idle/suspend
   hardware validation still pending.
5. **QA real transport remains unverified on hardware:** all QA fixes are exercised with mocks/
   fixtures (`VERIFIED_OFFLINE`); supervised real transport behavior, serial privacy policy and
   operator procedures still need first-use validation. Unanswered `wait_user` leaves the
   device RAM-booted (by design for resumability); resume requires fresh ADB identity or
   reports `BLOCKED`/`UNCONFIRMED`, so operators must recover manually if the device is no
   longer reachable.
6. **FT5436 investigation excluded:** independent `audit/ft5436-independent` and
   `fix/ft5436-native` worktrees/branches were untouched per operator decision; K8 only fixes
   effective-tree tests. ENXIO root cause, axis mapping and the unsafe enhanced diagnostic
   remain `UNKNOWN`/excluded.
7. **Provenance threat model:** hashes/manifests detect accidental drift/corruption and
   false-PASS cache reuse; they are same-user mutable cache files, not a defense against a
   malicious same-uid attacker who replaces both artifacts and metadata. If publication needs
   tamper resistance, sign manifests/keep evidence outside the writable cache.
8. **Cache/disk:** first build after patch/key changes legitimately misses the compile CAS
   (as `integrated`/`storage-ro` did after the guard patch); full gate now rehashes the entire
   working tree on a fresh key (~5–6 min). No hardware/boot/charging/voltage parameters were
   changed outside the reviewed patches above.
