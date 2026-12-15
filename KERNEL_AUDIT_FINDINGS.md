# KontikiOS — Kernel / Build / QA Audit Findings

**Audit date:** 2026-12-15
**Repository:** `/home/pestix/code/KontikiOS/kernel`
**Audit worktree / branch:** `/home/pestix/code/KontikiOS/kernel-final-review`, `audit/kernel-final-v2`
**Inspected candidate:** `consolidation/final-v2` @ `338cf81` (`338cf81003359de874a48f41924958bc1bd744e1`)
**Source worktree (untouched):** `/home/pestix/code/KontikiOS/kernel-final-consolidation`
**Audit test commit:** `beebacb` (`beebacbf0bf7c185e74e4cc071668542217dffa0`)
**Production code changed in this audit:** none.
**Device access:** none (no adb, fastboot, EDL, device SSH, no flashing/boot).
**New RED regression tests:** `tools/kbuild/test_audit_kbuild.py`, `tools/qa/test_audit_qa.py`, `tools/boot/test_audit_kernel.py` (18 failing tests; see reports for exact run).

Evidence labels used below:
`VERIFIED_SOURCE` — established from the code in this worktree;
`VERIFIED_OFFLINE` — reproduced by an offline command/test in this audit;
`VERIFIED_DEVICE` — NOT independently established here (only carried from
repository device records);
`INFERRED` / `UNKNOWN` — explicitly marked where applicable.

Architecture disposition vocabulary: `KEEP`, `ACCEPTABLE_TEMPORARY`,
`REFACTOR`, `REPLACE`, `UNSAFE`.

---

## 0. Summary table

| ID | Severity | Area | Short title | Test / evidence |
|---|---|---|---|---|
| B1 | HIGH | Gate | Dirty `.sh`/`.txt`/`.c` test inputs are not content-hashed → false gate PASS | `test_b1_*` RED, `VERIFIED_OFFLINE` |
| B2 | HIGH | Shared src cache | Cached source tree contents are never verified; corruption is reused as a hit | `test_b2_*` RED, `VERIFIED_OFFLINE` |
| B3 | MEDIUM | Cache keys | Inherited build environment (`KCFLAGS`, etc.) and packer code are not in keys | `test_b3_*` RED, `VERIFIED_SOURCE` |
| B4 | MEDIUM | Boot image | `boot_image` verifies only header/cmdline, not kernel/DTB payload; `kbuild verify` skips cross-checks | `test_b4_*` RED, `VERIFIED_OFFLINE` |
| B5 | MEDIUM | Build publication | `build()` deletes `build/<profile>` before holding scheduler slot; non-atomic image/manifest publication | `VERIFIED_SOURCE` |
| B6 | MEDIUM | Scheduler / campaign | Campaign timeout kills only the Python child; orphan `make` continues outside token budget | `VERIFIED_SOURCE` |
| B7 | MEDIUM | Cache GC | `gc()` deletes `.tmp-*` and CAS entries without locks/active-owner check; LRU uses store mtime | `VERIFIED_SOURCE` |
| B8 | MEDIUM | DTS lint | `Plan.lint_dts()` writes `.lint-<profile>.dts` into the tracked DTS source tree | `test_b8_*` RED, `VERIFIED_OFFLINE` |
| B9 | LOW | Provenance / docs | Manifest omits explicit DTS hashes/diff; BUILD_PIPELINE describes a non-shared source flow that no longer exists | `VERIFIED_SOURCE` |
| B10 | LOW | Gate inputs | Gate key omits toolchain/QEMU/Python/host-tool changes that are not in `tools/` or `integration/` | `VERIFIED_SOURCE` |
| Q1 | HIGH | QA config policy | Forbidden/no-storage/SMB2 symbols pass when `=m` (checked only `== "y"`) | `test_q1_*` RED, `VERIFIED_OFFLINE` |
| Q2 | HIGH | QA config binding | Config evidence is not bound to image/manifest and feature driver symbols are not required | `test_q2_*` RED, `VERIFIED_OFFLINE` |
| Q3 | MEDIUM | QA resume | Resume trusts prior observed serial without re-observing it; SSH host key is not device identity | `VERIFIED_SOURCE` |
| Q4 | LOW/MEDIUM | QA state machine | Unanswered `wait_user` still proceeds to check/reboot; WAITING session is not resumable on real device | `VERIFIED_SOURCE` |
| Q5 | MEDIUM | QA authorization | kbuild `status=BLOCKED` profile (`experimental-dvfs-active`) is accepted by `validate_plan`/`authorize_real` | `test_q5_*` RED, `VERIFIED_OFFLINE` |
| Q6 | LOW | QA transport | `ssh_run(key, None)` passes allowlist because `allowed` excludes `None` commands | `test_q6_*` RED, `VERIFIED_OFFLINE` |
| Q7 | LOW/MEDIUM | QA privacy | Session/plan/report files carrying device serials are created 0644/0755 | `test_q7_*` RED, `VERIFIED_OFFLINE` |
| Q8 | LOW | QA provenance | Manifest check accepts any output key ending with profile filename; no profile/schema validation | `VERIFIED_SOURCE` |
| K1 | MEDIUM (HIGH for H5 HV) | E-Ink | `k2_rails_down()` short-circuits EN clear; V3P3 disable failure is reported as success/state leak | `test_k1_*` RED, `VERIFIED_SOURCE` |
| K2 | MEDIUM (HIGH for H5 HV) | E-Ink | Teardown (`unprepare`/`remove`/`shutdown`) does not clear MD0 before rails-down; remove/shutdown drop bridge even when off is unconfirmed | `test_k2_*` RED, `VERIFIED_SOURCE` |
| K3 | LOW/MEDIUM | E-Ink | Probe error propagation maps GPIO/regulator/clock errors to `-EINVAL`/`-EPROBE_DEFER` indiscriminately | `VERIFIED_SOURCE` |
| K4 | MEDIUM | Storage QA | eMMC guard is a safety boundary but its QEMU adversary is NOT in the offline gate; gate only greps patch text | `test_storage_guard_*` RED, `VERIFIED_SOURCE` |
| K5 | LOW | Storage guard | CQE guard placed at `out_err` (redundant/dead on normal path); CMD6 write guard skips non-MMC/NULL card; `MMC_BUS_TEST_W` write allowed | `VERIFIED_SOURCE` |
| K6 | LOW/MEDIUM | Battery FG | Binding/commit promise `monitored-battery` and design properties; driver ignores node and omits `*_DESIGN` properties | `test_fg_*` RED, `VERIFIED_SOURCE` |
| K7 | LOW/MEDIUM | Audio ASIC | AW88194 has no remove/shutdown path to mute/power down the speaker amplifier | `test_aw88194_*` RED, `VERIFIED_SOURCE` |
| K8 | LOW/MEDIUM | Touchscreen tests | `test_touchscreen.py` asserts the pre-0019 patch text (0x55AA path) rather than the effective patched code | `VERIFIED_SOURCE` |
| K9 | LOW/MEDIUM | Evidence docs | `integrated` status is `COMPONENTS_VERIFIED` in data but `VERIFIED_DEVICE` in PROFILE table/status doc; only old image `2059c73d…` was device-verified | `VERIFIED_SOURCE` |

**No fabricated/inflated findings:** B5–B7, Q3, Q4, Q8, K3, K5, K8, K9 are
source-level architecture/lifecycle/process findings or evidence risks, not
demonstrated runtime crashes. They are marked as such below. B1/B2/B3/B4/B8,
Q1/Q2/Q5/Q6/Q7, K1/K2, K4, K6, K7 have failing offline regression tests or
direct offline reproducers.

---

## 1. Build infrastructure findings (B)

### B1 — HIGH — Gate cache reuses PASS when dirty test inputs change content

- **File / function / lines:** `tools/kbuild/cache.py:298-307` (`gate_key`),
  `tools/kbuild/kbuild.py:99-112` (`_run_gate`), `tools/kbuild/cache.py:316-331`
  (`gate_record`/`gate_passed`); candidate `338cf81`.
- **Code evidence:** `gate_key()` hashes `HEAD` plus
  `git status --porcelain` *text*, and then hashes only files under
  `tools/`/`integration/` whose suffix is one of
  `.py .json .patch .config .dtsi .dts`. Content of `.sh` diag scripts
  (`tools/boot/battery-diag.sh`, `charger-diag.sh`, `suspend-diag.sh`),
  `.txt` QA fixtures (`tools/qa/fixtures/*/evidence/*.txt`), `.c`
  (`tools/boot/lid_probe.c`) and other files is NOT hashed. Porcelain status
  contains only the path, not the bytes. If the repo is not a git worktree
  (`_git()` returns `""` on error) the status/HEAD contribution is empty and
  those files are never hashed at all.
- **Reproduction (VERIFIED_OFFLINE):**
  temp git repo with `tools/boot/battery-diag.sh` and
  `tools/qa/fixtures/f/evidence.txt`; edit both to content A, compute
  `cache.gate_key()`; edit both to content B, compute again → keys are
  identical (`8980b6a1…` in audit test run). The new RED test
  `test_b1_dirty_test_input_content_changes_gate_key` reproduces this.
- **Consequence:** after an earlier full gate pass was recorded, a dirty
  edit of a diag script or fixture that makes an offline test fail (or
  changes what the test proves) yields the same key, so
  `kbuild.py release PROFILE` prints “offline gate reused … identical inputs
  already passed” and skips the gate → **false release PASS**.
- **Recommended fix:** hash full working-tree content for every test input
  (e.g. `git diff --binary` + all untracked files + every file under
  `tools/`/`integration/` and any other test input), include Python version
  and relevant environment/pinned input identities, and include the full
  diff for tracked files. Do not rely on porcelain status text as a content
  proxy.
- **Verification:** make the RED test pass; additionally edit a dirty
  `battery-diag.sh`, `tools/qa/fixtures/.../dmesg.txt`, `lid_probe.c` and
  assert keys differ; test non-git export path too.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR` (gate cache is otherwise useful, but key
  completeness is a correctness boundary).

### B2 — HIGH — Shared immutable source cache does not verify tree contents

- **File / function / lines:** `tools/kbuild/cache.py:99-105`
  (`_marker_ok`), `130-153` (`_master`), `155-219` (`shared_src`),
  `374-395` (`verify_all`); `tools/boot/build.py` `shared_src` use; candidate
  `338cf81`.
- **Code evidence:** `_marker_ok()` only compares `.kontiki-cache.json` JSON
  to `want` and checks that `linux-6.12/Makefile` exists. It never hashes
  tree files. `shared_src()` returns `dest / 'linux-6.12'` on marker match
  without verifying that the patched tree still equals the expected patch
  result. `verify_all()` only repeats `_marker_ok()` for source entries, so
  it reports 0 corrupt source trees even after a file is changed. Read-only
  permissions are not an integrity guarantee (root, chmod, disk corruption,
  bugs in copy/chmod, hardlink mishaps).
- **Reproduction (VERIFIED_OFFLINE):** minimal tarball with
  `linux-6.12/Makefile` + `driver.c`; call `cache.pristine_src()` with a
  temp cache; `chmod` and overwrite `driver.c`; `verify_all()` returns
  `(2, [])` (no bad entries); calling `pristine_src()` again returns the
  mutated tree with `int ok = 0; /* corrupted */`. New RED test
  `test_b2_corrupted_shared_tree_is_not_used_as_cache_hit` reproduces this.
- **Consequence:** a corrupted or externally modified shared source tree
  (or patched tree) is silently used for builds/tests; every hardlink copy
  propagates the bad source, so a build can produce binaries not corresponding
  to the pinned tarball+patches while all kbuild checks still pass. Cache
  poisoning or bitrot is indistinguishable from a valid hit.
- **Recommended fix:** store per-file sha256 (or a deterministic full-tree
  digest excluding mtimes) in the cache marker and verify on every lookup
  and in `verify_all()`; on mismatch treat as a miss, remove/rebuild under
  lock (never reuse). For patched trees, verify expected patched file hashes
  (or verify pristine + re-apply patch set into a new temp tree before
  publication). Add a test that mutates one file and asserts rejection +
  rebuild.
- **Verification:** RED test passes; inject mutation into an actual
  `shared_src` patched tree and assert a new clean tree is created and
  `verify_all` reports the corrupt one.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR` (shared cache is a useful accelerator;
  integrity manifest is the missing invariant).

### B3 — MEDIUM — Cache keys omit build environment and packer/toolchain inputs

- **File / function / lines:** `tools/kbuild/cache.py:277-286`
  (`compile_key`), `289-296` (`dtb_key`/`boot_key`),
  `tools/kbuild/build.py:150-154` (environment passed to `make` via
  `tc.env`), `tools/kbuild/inputs.py:Toolchain.__init__`
  `bin_hashes` only `bin/required_tools` + `lib/libclang-cpp*` +
  `lib/libLLVM*.so*`; candidate `338cf81`.
- **Code evidence:** `compile_key()` includes only `src_key`, final `.config`
  hash, initramfs hash, toolchain bin hashes/versions, `pins['reproducible_build']`,
  and hard-coded `{'ARCH':'arm64','LLVM':'1'}`. `build.py` runs `make` with
  `env=tc.env`, which is `dict(os.environ)` plus PATH/LD_LIBRARY_PATH and the
  reproducible vars. Environment variables honored by kbuild such as
  `KCFLAGS`, `KBUILD_CFLAGS`, `LDFLAGS`, `MAKEFLAGS`, etc. are not in the
  key. `boot_key()` includes image_gz/dtb/cmdline/stock hash but not the
  packager code (`build_mainline_boot.build_image_gz_dtb` /
  `build_ram_probe.pack_v0`) or its version; `compile_key()` also does not
  include the build script/flag version. `pins['host_tools']` existence is
  checked by `inputs.check_host_tools()`, not their versions/hashes.
- **Reproduction (VERIFIED_OFFLINE):** `compile_key(...)` is identical before
  and after `os.environ['KCFLAGS'] = '-DAUDIT_TEST=1'` (new RED test
  `test_b3_build_environment_is_in_compile_key`). A rebuild with a changed
  `KCFLAGS` produces different `Image` bits but would hit the old CAS entry.
- **Consequence:** same-key false cache hit when build environment or
  packager changes; stale/wrong artifact restored under the “identical
  inputs” claim. Toolchain resource headers (`lib/clang/<ver>/include`) are
  also not in `bin_hashes` (less likely to matter for kernel flags, but
  still incomplete).
- **Recommended fix:** pass an explicit sanitized environment to `make`
  (or include the effective build environment variables in the key); include
  hashes/version of build scripts and the packer source and relevant host
  tools; widen toolchain hash set to all files that affect compilation
  (at least compiler resource dir if used). Never rely on `os.environ`
  pass-through with incomplete keys.
- **Verification:** RED test passes; changing `KCFLAGS`, packer source, or
  toolchain resource file invalidates the relevant key. Compare binaries in
  an offline build with/without env change to prove the key corresponds to
  output.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE` (key insensitivity).
- **Disposition:** `REFACTOR`.

### B4 — MEDIUM — Boot image verification checks only header/cmdline; `kbuild verify` is incomplete

- **File / function / lines:** `tools/kbuild/checks.py:390-404`
  (`boot_image`), `tools/kbuild/build.py:228-246` (boot packaging and
  check), `tools/kbuild/kbuild.py:75-91` (`cmd_verify`);
  candidate `338cf81`.
- **Code evidence:** `boot_image()` parses only the fixed 512-byte cmdline,
  checks `ANDROID!`, rejects bytes `608:1632`, and rejects
  `mmc_core.ro_guard` tokens. It never parses the kernel size/offset or
  verifies that the boot image kernel payload equals the concatenated
  `Image.gz`+`board.dtb` produced by the build, nor checks payload hashes.
  `cmd_verify()` re-runs `config_checks`, `dtb_checks`, `vmlinux_symbols`
  and `SHA256SUMS` only; it does NOT run `cross_checks` (DT↔config pairing),
  `boot_image`, embedded-initramfs equality, or manifest validation.
- **Reproduction (VERIFIED_OFFLINE):** construct a 4096-byte header with
  `ANDROID!` and the exact integrated cmdline, followed by arbitrary bytes;
  `checks.boot_image(bogus, integrated_plan, base_cmdline)` returns `[]`.
  New RED test `test_b4_boot_image_payload_must_match_image_gz_and_dtb`
  reproduces this.
- **Consequence:** a stale/corrupted boot CAS entry or a packager change
  can put a wrong kernel/DTB into the boot image while the post-build
  “boot-image” check (and `kbuild verify`) still reports success. The
  CAS key currently hides this for a pure packer-code change (see B3), and
  `cmd_verify` gives false confidence on an existing build directory.
- **Recommended fix:** parse legacy v0 header properly (`kernel_size`,
  `ramdisk_size`, page size) and assert the payload bytes equal the exact
  `Image.gz` + `board.dtb` blobs (or compare SHA-256 of parsed payload to
  built blobs); include payload check in `checks.boot_image` or a new
  `boot_payload_check`. Make `cmd_verify` run every check build runs
  (`cross_checks`, `config_checks`, `dtb_checks`, `vmlinux_symbols`,
  `boot_image`, initramfs equality, manifest/SHA256SUMS consistency).
- **Verification:** RED test passes; tamper kernel payload with unchanged
  header/cmdline and confirm `boot_image` fails; tamper DTB/config pairing
  and confirm `verify` fails.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR`.

### B5 — MEDIUM — Build work directory destroyed before scheduler slot; publication not atomic

- **File / function / lines:** `tools/kbuild/build.py:111-123` (`build`),
  `tools/kbuild/build.py:239-248` (`img_path.write_bytes`, manifest),
  `tools/kbuild/kbuild.py:121-160` (`cmd_campaign`), candidate `338cf81`.
- **Code evidence:** `build()` does `work = BUILD_ROOT / name`, checks
  exists, `shutil.rmtree(work)`, `work.mkdir(...)`, creates `out`/`boot`
  **before** `with sched.acquire(jobs)`. There is no per-profile lock.
  Two concurrent `kbuild build PROFILE --force` processes can delete each
  other's active tree while one is building; a waiting process that times
  out in `sched.acquire` has already destroyed the previous verified
  `build/<profile>` artifacts. Output image is written with
  `img_path.write_bytes(img)` (non-atomic; crash leaves truncated image);
  `SHA256SUMS`/`manifest.json` are written after, also non-atomically.
  `campaign-<stamp>.json` name has one-second resolution and write is
  non-atomic.
- **Consequence:** loss of last known-good build outputs on scheduler
  contention/timeout; concurrent builds corrupt/interfere; a reader can
  observe a partially written image without matching manifest/SHA256SUMS.
- **Recommended fix:** acquire scheduler slot and a per-profile lock before
  touching `build/<profile>`; build into a temp directory and publish
  image/manifest/SHA256SUMS via atomic rename (or versioned directory +
  symlink); on failure retain previous verified output and clean temp dir;
  make campaign summary filename unique/atomic.
- **Verification:** offline concurrency test with two `--force` attempts /
  timeout while holding scheduler lock; assert old build untouched;
  simulate interruption during image write and assert published dir stays
  valid.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR`.

### B6 — MEDIUM — Campaign timeout orphans `make` outside the scheduler budget

- **File / function / lines:** `tools/kbuild/kbuild.py:126-159`
  (`cmd_campaign`, `subprocess.run(cmd, timeout=timeout)`),
  `tools/kbuild/sched.py:1-114`; candidate `338cf81`.
- **Code evidence:** `subprocess.run(cmd, timeout=...)` sends kill to the
  direct child (the Python `kbuild build` process) only. The child’s `make`
  and compiler descendants are not in a new process group and are not
  killed. When Python dies, its `flock` fds close and scheduler tokens are
  released, while the orphaned `make -jN` keeps compiling outside the
  global 6-token/2-slot budget. `cmd_campaign` records rc=124 and continues
  to the next profile (does not stop). The orphan also keeps writing the
  partial `build/<profile>` tree.
- **Consequence:** global scheduler contract violated; CPU/thermal/disk
  contention with other agents; partial tree races; campaign reports a
  timeout while an orphan build continues.
- **Recommended fix:** launch each build with `start_new_session=True`
  (new process group) and on `TimeoutExpired` kill the whole group
  (`os.killpg`); wait/reap; stop campaign or clean partial output after
  timeout; consider timeout only after graceful SIGTERM then SIGKILL.
- **Verification:** offline test with a child spawning a sleeping grandchild
  and a short timeout; assert no descendant survives and slot is free.
- **Evidence:** `VERIFIED_SOURCE` (Python subprocess semantics).
- **Disposition:** `REFACTOR`.

### B7 — MEDIUM — Cache GC and LRU are unsafe under concurrency/liveness

- **File / function / lines:** `tools/kbuild/cache.py:398-427` (`gc`),
  `tools/kbuild/cache.py:236-274` (`lookup`/`store`), candidate `338cf81`.
- **Code evidence:** `gc()` immediately `shutil.rmtree(tmp, ignore_errors=True)`
  for every `.tmp-*` directory under `root()`, without checking per-key
  locks or process liveness. Active builders create `.tmp-<key>-<pid>` dirs
  in `src/` and `artifacts/`; a concurrent `kbuild cache gc` deletes them
  mid-build. Artifact entries are removed oldest-first by `sha256.json`
  mtime (which is only set at `store()` time, never touched on
  `lookup()`/`restore()` hits), so a frequently reused artifact looks old
  and is evicted; deletion also ignores per-key locks and can race with a
  concurrent restore/lookup (which then misses or fails with ENOENT).
- **Consequence:** concurrent builds fail or corrupt; recent artifacts
  evicted despite recent use; no crash-safe coordination.
- **Recommended fix:** take the per-key/per-parent lock before deleting
  entries; only delete `.tmp-*` older than a grace period and unlocked (or
  under a global GC lock that builders also participate in); update/touch
  an access marker on lookup/restore; skip entries locked by active
  publishers/restorers; perform delete via rename-to-trash then unlink;
  test concurrent store/lookup/gc.
- **Verification:** unit test with held lock and active `.tmp-` dir assert
  preserved; hit → LRU order changes; concurrent store lookup during gc.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR`.

### B8 — MEDIUM — DTS lint mutates the tracked source tree

- **File / function / lines:** `tools/kbuild/profiles.py:160-176`
  (`lint_dts`), candidate `338cf81`.
- **Code evidence:** for non-explicit DTS profiles, `lint_dts()` creates
  `probe = DTS_DIR / f'.lint-{self.name}.dts'` inside
  `tools/boot/dts/` (tracked source tree), writes it, calls
  `dtsfrag.find_collisions(probe)`, and unlinks in `finally`. The passed
  `tmpdir` is populated (`p = Path(tmpdir)/name`) but unused for the probe;
  include resolution needs the real DTS dir. Concurrent lint/build/test of
  the same profile races on the same path (one unlinks while another reads);
  a crash/SIGKILL leaves an untracked `.dts` file that changes dirty status
  and `gate_key` hashing (because `.dts` is in the hashed suffix set);
  writes into source tree violate immutable/parallel build expectations.
- **Reproduction (VERIFIED_OFFLINE):** new RED test
  `test_b8_lint_does_not_write_probe_into_source_tree` intercepts
  `dtsfrag.find_collisions` and observes the probe path exists inside
  `tools/boot/dts`; also direct probe showed
  `tools/boot/dts/.lint-peripherals.dts` present during call.
- **Recommended fix:** run lint in a private temp directory with copied/
  symlinked include files (or extend include resolution to explicit paths)
  and never write into `tools/`; use unique temp names if needed; ensure no
  source tree mutation. Also lint explicit profile DTS files.
- **Verification:** RED test passes; concurrent lint in two processes
  succeeds; repo remains clean after interrupted lint.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR`.

### B9 — LOW — Manifest provenance incomplete / documentation contradicts implementation

- **File / function / lines:** `tools/kbuild/build.py:265-293`
  (`write_manifest`), `docs/integration/BUILD_PIPELINE.md:27-28`;
  candidate `338cf81`.
- **Code evidence:** `write_manifest()` records hashes for
  `['kontiki2-board'] + plan.dt_fragments + ['kontiki2-regulators']`. For
  profiles with explicit `dts` (e.g. `recovery` uses
  `tools/boot/sdm636-onyx-kontiki2-review.dts`), `plan.dt_fragments == []`,
  so the actual DTS source and its includes are not recorded (the recorded
  board/regulator hashes are for unused files). `git_state()` records only
  `dirty: bool`, not the diff/untracked file identity, so a dirty build is
  not reconstructable from the manifest. `BUILD_PIPELINE.md` says “source
  tree extracted fresh ... no shared or pre-patched source tree is ever
  read or modified”, which contradicts `build.py`/`cache.shared_src` now
  used by default.
- **Consequence:** release manifest cannot fully prove which DTS/source
  diff produced an artifact; docs mislead reviewers about the source
  pipeline.
- **Recommended fix:** record explicit DTS file + include hashes (or hash
  preprocessed source), record dirty diff hash/untracked file hashes or
  refuse dirty release builds; update BUILD_PIPELINE.md to document shared
  cache/CAS/keys accurately.
- **Verification:** manifest check test for explicit profile; doc review.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR` (docs part `KEEP` once updated).

### B10 — LOW — Gate key omits pinned-input/tool environment changes

- **File / function / lines:** `tools/kbuild/cache.py:298-307`,
  `tools/kbuild/kbuild.py:99-112`, `tools/kbuild/inputs.py`; candidate
  `338cf81`.
- **Code evidence:** gate key contains repo HEAD/porcelain + hashed files
  under `tools/`/`integration/` only. It does not include the pinned Linux
  tarball/toolchain/qemu/initramfs file hashes (pins.json only records
  expected hashes; `find()` may select a different candidate path with same
  pinned hash or fail; `qemu_user` pin is used by tests), Python version,
  or host tool versions. If an external pinned binary (e.g. `qemu-aarch64-static`
  or toolchain `clang`) is replaced while `pins.json` is unchanged, gate
  reuse can skip tests affected by it. (Build checks still run separately
  for build outputs; this is specifically gate test reuse.)
- **Consequence:** stale gate verdict for changed test-execution
  environment; not a direct image wrong-bit path unless tests are the only
  gate for that property.
- **Recommended fix:** include resolved input hashes (or at least
  `sha256(inputs.linux)`, toolchain bin hashes/versions, qemu/initramfs
  hashes), Python major/minor and host tools version in gate key.
- **Verification:** test gate_key changes when qemu/toolchain pin file
  content changes.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR`.

---

## 2. QA framework findings (Q)

### Q1 — HIGH — QA config policy accepts forbidden modules (`=m`)

- **File / function / lines:** `tools/qa/qa_checks.py:151-192`
  (`run_checks` kernel_config_policy), candidate `338cf81`.
- **Code evidence:** kbuild policy `forbid_config` semantically bans `y` and
  `m` (`kconfig.forbidden_set` checks `in ('y','m')`). QA checks only:
  - `no_storage_forbids_config`: `if ctx.config.get(sym) == "y"`
  - `forbid_config`: `if ctx.config.get(sym) == "y" and not allowed`
  - `CONFIG_CHARGER_QCOM_SMB2`: checks only `== "y"` / `!= "n"` not `m`.
  - `CONFIG_MODULES=m`, `CONFIG_SUSPEND=m`, `CONFIG_HIBERNATION=m`,
    `CONFIG_PM_AUTOSLEEP=m`, `CONFIG_DRM=m`, `CONFIG_MMC=m`, `CONFIG_BLOCK=m`,
    `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL=m` are accepted.
  Required symbols are checked against exact `"y"`, but forbidden ones are
  one-sided.
- **Reproduction (VERIFIED_OFFLINE):** direct `qa_checks.Ctx` with all
  debian-required symbols `=y` and the forbidden symbols `=m` returns
  `kernel_config_policy: PASS` (`test_q1_forbidden_symbol_as_module_is_rejected`
  RED).
- **Consequence:** a config evidence file claiming modules/forbidden
  features can satisfy QA policy, violating fail-closed semantics; if a
  future build allows modules or a config is crafted/mismatched, QA does
  not reject `=m`.
- **Recommended fix:** reject `in ("y", "m")` for every forbidden symbol and
  no-storage symbol; reject non-`n` values where only unset is allowed
  (including `=m`); validate all required feature symbols are `=y`; use one
  shared policy predicate with kbuild `checks.py`.
- **Verification:** RED test passes; add negative tests for every
  `forbid_config` symbol `=m`, `CONFIG_MMC=m`, `CONFIG_BLOCK=m`,
  `CONFIG_CHARGER_QCOM_SMB2=m`.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR` (QA check must match kbuild policy exactly).

### Q2 — HIGH — Config evidence is not bound to image/manifest; feature config symbols unchecked

- **File / function / lines:** `tools/qa/qa.py:458-498`
  (`_read_config`, `_verify_image`), `tools/qa/qa_checks.py:89-195`
  (`kernel_config_policy`, `eink_config_policy`), `tools/qa/qa.py:524-557`
  (`_ctx`), candidate `338cf81`.
- **Code evidence:**
  1. `_read_config(plan)` reads the host file named by the mutable plan path
     at check time; no hash is recorded/cross-checked. `plan` has no
     `kernel_config_sha256`.
  2. `_verify_image()` reads `build_manifest.outputs` only to find an entry
     whose key `endswith("kontiki2-<profile>.img")`; it ignores the
     manifest's `.config` output hash (build manifests include
     `out/.config` SHA-256), profile/features, and checks. A manifest whose
     recorded config hash differs from the supplied `kernel_config` still
     yields `artifact_sha PASS` / overall PASS.
  3. `run_checks` validates only policy arrays (`debian_required_config`,
     storage/forbid lists); it never requires feature driver symbols from
     the resolved kbuild plan/profile (`CONFIG_BATTERY_QCOM_PM660_FG`,
     `CONFIG_CHARGER_QCOM_SMB2`, `CONFIG_KONTIKI2_OSM_DIAG`,
     `CONFIG_DRM_PANEL_ONYX_K2_LINK`, `CONFIG_TOUCHSCREEN_EDT_FT5X06`,
     `CONFIG_SND_SOC_AW88194`, etc.). `eink_config_policy` only rejects
     `CONFIG_FB=y` and `CONFIG_DRM=y` in eink-probe; an
     `experimental-eink` config with `CONFIG_DRM=n` (or missing panel/msm
     drivers) passes both config checks.
  4. Existing fixtures (`make_config` in `tools/qa/test_qa.py`) omit all
     feature driver symbols and still PASS (e.g. battery-pass fixture).
- **Reproduction (VERIFIED_OFFLINE):**
  - Full mock integrated fixture with a manifest containing correct image
    SHA and a deliberately wrong `out/.config` hash (`0*64`) and a good
    `kernel_config` file returned overall **PASS** (new RED test
    `test_q2_manifest_config_hash_mismatch_cannot_pass`).
  - Direct `Ctx` for `experimental-eink` with only debian-required symbols
    (`CONFIG_DRM` absent) returned `kernel_config_policy PASS` and
    `eink_config_policy PASS` (new RED test
    `test_q2_required_feature_config_is_checked` for battery; same class).
- **Consequence:** QA can report PASS for an authorized image whose actual
  `.config` violates policy or lacks the feature driver, because the
  operator-supplied config file is not cryptographically/provenance-bound to
  the image. This defeats the purpose of the config policy check; combined
  with Q1 it allows crafted/inconsistent config evidence. The authorized
  image SHA still binds the bytes, but QA makes a claim about that image's
  config it cannot substantiate (and does not reject mismatch).
- **Recommended fix:** record/require `kernel_config_sha256` in plan at
  session creation; read and hash config once, store snapshot in session
  (like boot image); compare against `build_manifest.outputs['out/.config']`
  when manifest supplied and fail on mismatch/missing; derive expected
  config symbols from kbuild `plan.resolve_config()` / manifest and require
  feature driver symbols `=y`; require manifest profile/features match
  plan if manifest supplied; reject `experimental-eink` config without
  `CONFIG_DRM`/panel driver. Make config evidence immutable for resume.
- **Verification:** RED tests pass; manifest config mismatch → FAIL/BLOCKED;
  missing feature symbols → FAIL; config file changed between plan and run
  → FAIL.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR` (provenance binding is mandatory for QA PASS
  to mean anything beyond image hash).

### Q3 — MEDIUM — Resume trusts prior device serial without re-observation

- **File / function / lines:** `tools/qa/qa.py:671-691`
  (`device_preflight`), `731-760` (resume ssh probe),
  `tools/qa/qa.py:611-640` (`_execute_locked` resume guards),
  `tools/qa/qa.py:246-260` (`_verify_image` etc), candidate `338cf81`.
- **Code evidence:** If `resume_dir` has prior step `0:android_baseline:`,
  `device_preflight()` copies `prior["device"]["observed_serial"]` into the
  current session and returns it without calling `transport.adb_devices()`.
  Plan-identity comparison checks only `profile`, `image`,
  `expected_sha256`, `expected_serial`, `steps`; not `kernel_config` or
  `build_manifest` (also relevant to Q2), nor source commit. On resume,
  `android_baseline`/`boot` steps with prior `status=="ok"` are skipped;
  only `transport.ssh_ready()` is checked when `wait_ssh` is in the plan.
  SSH host key is embedded in the shared initramfs, not a device-unique
  identity; any device running the same image/NCM address can answer SSH.
  `expected_serial` was only checked at the original preflight.
- **Reproduction / analysis:** source-level; a resumed session with
  `wait_ssh` in plan and a different device answering SSH will reuse prior
  observed serial and prior evidence until the final reboot step rechecks
  adb identity after recovery. The new `device_identity`/`android_baseline`
  checks report PASS from prior data; no re-observation is recorded.
- **Consequence:** stale identity/evidence can be attributed to the wrong
  physical unit during a paused/resumed session (lab swap, another agent,
  device rebooted to Android and another unit attached). Overall PASS is
  only corrected at the final post-reboot identity check (which could fail
  later), while evidence collected after resume is not bound to the old
  serial.
- **Recommended fix:** on resume, require a fresh device-identity proof
  (operator confirmation of serial and/or query adb once device returns to
  Android before booting again; if device is in RAM boot, mark identity as
  `UNCONFIRMED`/BLOCKED or require operator attestation recorded in
  session). Include `kernel_config`/`build_manifest` in resume plan
  comparison and bind their hashes. Don't reuse prior observed serial as a
  fresh PASS observation.
- **Verification:** resume test with transport reporting different serial
  during preflight must not produce PASS identity; add test for changed
  kernel_config/build_manifest on resume refused.
- **Evidence:** `VERIFIED_SOURCE` (the SSH/NCM identity limitation is
  `INFERRED`/`UNKNOWN` for exact hardware behavior; no device access).
- **Disposition:** `REFACTOR`.

### Q4 — LOW/MEDIUM — `wait_user` state machine continues to reboot and leaves WAITING session not resumable on real device

- **File / function / lines:** `tools/qa/qa.py:811-816` (`wait_user`),
  `825-845` (`reboot_android`), `_finish`/`_execute_locked` resume logic
  `611-640`, `71-?` (`user_rerun` unused); candidate `338cf81`.
- **Code evidence:** When `transport.user_confirm()` returns `None` (e.g.
  `EOF` on non-interactive stdin), `rec["status"]="waiting"` is recorded,
  but the step loop does not pause/return; it continues through `check`
  and `reboot_android`, rebooting the device to stock Android. `_finish`
  sets `overall_status=WAITING_FOR_USER` and `state="waiting_for_user"`,
  while `recovery.status` is `ok` and the device is now in Android. On a
  real resume, `ssh_ready()` will be false (device in Android) → session
  reports `BLOCKED` and cannot collect the missing answer. The resume mock
  shim (`transport.booted=True`) masks this in tests. `user_rerun` is
  assigned but never read.
- **Consequence:** a session reported `WAITING_FOR_USER` (and advertised
  resumable) cannot actually be resumed on the real device after the
  mandatory recovery reboot; operator confirmations lost; confusing state.
  (Safety-wise rebooting to Android is desirable; the defect is the
  state/report/API contract and resumability claim.)
- **Recommended fix:** decide and enforce one contract: either pause before
  recovery with explicit operator wait (device stays booted, safety risk
  must be documented/limited), or treat unanswered wait_user as
  terminal/FAIL/BLOCKED and never advertise resume; remove misleading
  waiting state or add explicit re-boot workflow. Persist and re-ask only
  while device is still reachable.
- **Verification:** test with confirmation answer None asserts no
  misleading waiting/resume path; test resume on real-like mock after
  recovery returns terminal status.
- **Evidence:** `VERIFIED_SOURCE` (existing mock test
  `test_resume_after_waiting_for_user` uses the shim).
- **Disposition:** `REFACTOR`.

### Q5 — MEDIUM — QA accepts `status=BLOCKED` kbuild profile

- **File / function / lines:** `tools/qa/qa.py:135-190` (`profile_info`),
  `217-298` (`validate_plan`), `300-313` (`authorize_real`);
  `integration/profiles.json` `experimental-dvfs-active` / `dvfs-active`
  blocked; candidate `338cf81`.
- **Code evidence:** `profile_info()` returns `status=plan.status` and
  `safety` from overlay default `SUPERVISED_EXPERIMENTAL` for any kbuild
  profile missing from overlay (e.g. `experimental-dvfs-active`). Neither
  `validate_plan()` nor `authorize_real()` rejects `status=="BLOCKED"` or
  requires overlay membership. `qa_profiles.json` covers only buildable
  profiles; `qa.all_profiles()` omits blocked one, but `plan --profile
  experimental-dvfs-active` / `validate_plan()` resolves it and
  `authorize_real(..., supervised_ok=True)` succeeds.
- **Reproduction (VERIFIED_OFFLINE):** `qa.validate_plan()` with profile
  `experimental-dvfs-active`, image+sha+serial returns info with
  `status=BLOCKED, safety=SUPERVISED_EXPERIMENTAL, features=[...peripherals,
  dvfs-active]`; `authorize_real()` accepts with `supervised_ok=True`.
  New RED test `test_q5_blocked_kbuild_profile_is_refused`.
- **Consequence:** a safety-policy `BLOCKED` profile can be authorized for a
  real QA run if an image SHA is supplied (e.g. copy of another image or
  manually built artifact), bypassing kbuild's build refusal and intended
  safety gate. Even if evidence cannot truly correspond to a valid build,
  the QA runner should not treat it as a supervised experimental profile.
- **Recommended fix:** refuse profiles absent from QA overlay or with
  `status`/`blocked` non-buildable (`BLOCKED`) in `profile_info`/
  `validate_plan`/`authorize_real`; fail-closed `FORBIDDEN_AUTO` mapping for
  blocked profiles; add test that blocked profiles cannot be planned,
  validated, or authorized in mock/real.
- **Verification:** RED test passes; CLI `plan`/`run --real` refuse.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR`.

### Q6 — LOW — `RealTransport.ssh_run` allowlist accepts `(unknown_key, None)`

- **File / function / lines:** `tools/qa/transports.py:146-160`
  (`RealTransport.ssh_run`), candidate `338cf81`.
- **Code evidence:** `allowed = {n: c for n, (c, _t) in _evidence.ITEMS.items() if c}`
  omits host-side `usb_ncm` (command None). The check is
  `if allowed.get(key) != command: raise TransportError(...)`. For an
  unknown key and `command=None`, `allowed.get(key)` is `None` and equals
  `None`, so the check passes; `_ssh_argv(None)` builds argv ending in
  `None` (or `root@host None`), which causes `subprocess.run` TypeError
  outside `_run`'s caught OSError/UnicodeDecodeError, or launches ssh with
  text "None" if converted later. `expected_serial` etc validations still
  protect device writes, but defense-in-depth allowlist is bypassable for
  the None case.
- **Reproduction (VERIFIED_OFFLINE):** monkeypatched `rt._run` observes
  `ssh_run('not_a_key', None)` reaching `_run` with argv
  `['ssh', ..., 'root@192.168.249.2', None]`. New RED test
  `test_q6_ssh_run_rejects_non_string_none_allowlist_match`.
- **Consequence:** allowlist invariant broken / potential uncaught exception;
  no arbitrary command currently (only None), but future edits that default
  command could turn this into command injection.
- **Recommended fix:** check `if key not in allowed or not isinstance(command, str)
  or not command or allowed[key] != command: raise TransportError(...)`.
- **Verification:** RED test passes; add tests for empty string, None,
  unknown key, actual allowed keys.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR`.

### Q7 — LOW/MEDIUM — Device serial/evidence files are group/world-readable

- **File / function / lines:** `tools/qa/qa.py:1006-1017` (`cmd_plan`
  defaults `Path.write_text`), `390-430` (`Session.__init__`/`save`),
  `882-928` (`_finish` writes report/manifest/report.md); candidate
  `338cf81`.
- **Code evidence:** default `mkdir()`/`write_text()` subject to host umask
  produces session dir 0755 and files 0644. `session.json`, `report.json`,
  `manifest.json`, `report.md`, plan JSON all contain `expected_serial`
  (and `adb_devices`/observed serial); `plan` may contain operator-held
  real device serial. `qa-evidence/` is gitignored but local host files are
  accessible to other users/processes. New RED test
  `test_q7_device_serial_evidence_is_not_world_readable` observes session
  directory mode `0o755`.
- **Consequence:** unique device identifiers (explicitly restricted by
  project rules) can leak on multi-user host or be accidentally copied/
  published; not a device-control safety issue but privacy/evidence
  handling violation.
- **Recommended fix:** create out-root/session with `mode=0o700` (or
  ensure `chmod` for existing), write plan/report/session/manifest with
  `0o600` (use `os.open(..., O_CREAT|O_EXCL, 0o600)` / atomic temp with
  restricted mode), redact serial from `report.md` unless explicitly
  requested, document workflow.
- **Verification:** RED test passes under umask 022; check plan and session
  files.
- **Evidence:** `VERIFIED_SOURCE` + `VERIFIED_OFFLINE`.
- **Disposition:** `REFACTOR`.

### Q8 — LOW — Manifest output key matching is suffix-based and manifest optional

- **File / function / lines:** `tools/qa/qa.py:473-498` (`_verify_image`),
  candidate `338cf81`.
- **Code evidence:** `want = f"kontiki2-{plan['profile']}.img"`;
  `hit = next((v for k, v in mdoc.get("outputs", {}).items() if k.endswith(want)), None)`.
  A key like `evil/kontiki2-integrated.img` matches; manifest `profile`
  field/features/checks not compared to plan; a missing manifest is not a
  failure (`build_manifest` optional); plan with `build_manifest` pointing
  to a directory/other profile with suffix key can claim match if image
  SHA equals hit. This is secondary to Q2 (image SHA is still checked and
  manifest config ignored), but provenance claim is weaker than docs imply.
- **Recommended fix:** require exact key from manifest (e.g.
  `boot/kontiki2-<profile>.img`), validate manifest `profile.profile`,
  features/config hashes, and schema; treat missing manifest explicitly as
  BLOCKED unless plan declares no manifest by design (document policy).
- **Verification:** add negative tests for spoofed suffix key, wrong profile
  manifest, missing manifest.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR`.

---

## 3. Kernel / subsystem findings (K)

### K1 — MEDIUM (HIGH for future H5 HV) — E-Ink `k2_rails_down` short-circuits EN clear; V3P3 disable failure loses state

- **File / function / lines:** `tools/boot/patches/0015-drm-panel-onyx-k2-eink-link.patch:365-403`
  (`k2_rails_down`), function lines 374-399 in patch; effective driver
  `drivers/gpu/drm/panel/panel-onyx-k2-link.c` (`k2_rails_down`),
  candidate `338cf81` (patch hash `4798439f…`).
- **Code evidence:**
  ```c
  if (max_enable_bits(ctx, 0, MAX_VCOM_EN) ||
      max_enable_bits(ctx, 0, MAX_EN))
          ret = -EIO;
  ```
  C `||` short-circuits: if clearing VCOM_EN returns an error (e.g. I2C
  NACK after partial state), `max_enable_bits(ctx, 0, MAX_EN)` is **never
  attempted**. Later read-back may still show bits set → returns -EIO and
  retries every 100 ms; if VCOM_EN write keeps failing, EN is never
  cleared, reducing chances of turning HV off. Also after bits_off is true:
  ```c
  if (ret || disable_ret)
          dev_warn(...);
  ctx->rails_up = false;
  hv_on = false;
  return 0;
  ```
  If `ENABLE` readback is clear but `regulator_disable(ctx->v3p3)` fails
  (`disable_ret != 0`), the function logs a warning, clears `rails_up`,
  leaves `ctx->v3p3_on = true`, and returns success. No further retry
  disables V3P3 (early `if (!ctx->rails_up) return 0`), so V3P3 remains
  enabled indefinitely with no backstop. Similarly in the hv=0 pre-flight
  path (`k2_link_enable` patch lines ~641-647), a failed
  `regulator_disable(ctx->v3p3)` only `dev_warn`s and `ret` is reset to 0;
  `v3p3_on` was never set, so no retry.
- **Reproduction:** source-level confirmed; new RED tests
  `test_k1_rails_down_does_not_short_circuit_the_second_clear` and
  `test_k1_v3p3_disable_failure_is_not_reported_as_success` fail on the
  patch text. No hardware used (H5 cannot be run by this audit).
- **Consequence:** in an HV failure path, EN may be left set while VCOM_EN
  clear fails; HV ride-through and retry behavior worse than intended.
  V3P3 rail may remain powered with `rails_up=false`/`v3p3_on=true` and no
  retry. In shipped `experimental-eink` DT `hv=0` and no
  `onyx,expected-vcom-dvr`, the HV branch is unreachable; severity is
  Medium for published profile and High for the staged H5 HV run. Existing
  `EINK_ELECTRICAL_SAFETY_AUDIT.md` ES-19/ES-20 partially covers related
  rollback/state risks, but not the short-circuit and success-on-disable-
  failure behavior.
- **Recommended fix:** evaluate both `max_enable_bits` calls unconditionally
  and combine errors; treat `disable_ret` as an error (or keep a separate
  `v3p3_pending_disable` state and keep retrying/backstop) and never clear
  the only state that drives retry while V3P3 is still on. In hv=0 path,
  propagate/retry V3P3 disable failure instead of returning success.
  Add fault-injection tests (mocked I2C/regulator) before H5.
- **Verification:** RED tests pass; add mock fault-injection harness for
  `k2_rails_down`/`k2_link_enable` (or split pure state machine out of
  driver for offline test).
- **Evidence:** `VERIFIED_SOURCE`; H5 hardware None/`BLOCKED`.
- **Disposition:** `REFACTOR` before H5 HV; `ACCEPTABLE_TEMPORARY` only
  while `hv=1` is unreachable by DT/cmdline policy (shipped profiles).

### K2 — MEDIUM (HIGH for future H5 HV) — E-Ink teardown ordering/state on `unprepare`/`remove`/`shutdown`

- **File / function / lines:** `tools/boot/patches/0015-dr...` lines
  `604-686` (`k2_link_enable`/`disable`/`unprepare`), `799-822`
  (`k2_link_remove`/`shutdown`), candidate `338cf81`.
- **Code evidence:**
  - `k2_link_unprepare` (patch lines 670-686) calls `k2_rails_down(ctx)`
    first, then `k2_bridge_down(ctx)`. `k2_bridge_down` is where
    `gpiod_set_value_cansleep(ctx->mode0, 0)` happens. Thus on unprepare
    without prior `disable`, MD0 (output enable) is still high while
    V3P3/HV are removed.
  - `k2_link_remove` (799-810) and `k2_link_shutdown` (813-823) never
    clear MD0 before `k2_rails_down`; they also call `k2_bridge_down(ctx)`
    unconditionally immediately after `if (k2_rails_down(ctx)) dev_err(...)`,
    despite `k2_rails_down`'s own comment: when rails-off is unconfirmed,
    the caller must not power bridge supplies down under live HV. They do
    not rearm `hv_timeout` retry (unlike `unprepare`), and after remove the
    driver context is freed; HV may remain enabled with no backstop and
    bridge supplies cut.
  - `EINK_ELECTRICAL_SAFETY_AUDIT.md` ES-1/ES-17/ES-19/ES-20 acknowledge
    related risks but the audit claim “MD0 reset before rails-down” is not
    true for these paths (only `k2_link_disable` and `k2_hv_timeout` do it).
- **Reproduction:** source-level confirmed; new RED tests
  `test_k2_teardown_clears_md0_before_rails_down` and
  `test_k2_remove_shutdown_do_not_drop_bridge_after_unconfirmed_off` fail
  on patch text.
- **Consequence:** on HV failure during teardown, panel-side output enable
  can remain active while rails collapse, or bridge supplies can be removed
  while HV state is unknown, violating the driver's own fail-safe
  invariant; on driver unbind/shutdown HV could remain energized with no
  retry/backstop. Shipped `hv=0` profile never sets rails_up/hv_on and
  MD0 never raised, so shipped profile risk is lower; H5 HV risk is high.
- **Recommended fix:** in every teardown path clear MD0 first, cancel work
  appropriately, call rails_down; if it fails, do not cut bridge supplies,
  keep context alive/rearm backstop and return error/block unbind; on
  remove/shutdown use a stop procedure that cannot free state while rails
  are unconfirmed. Add offline state-machine tests.
- **Verification:** RED tests pass; structural checks + fault injection.
- **Evidence:** `VERIFIED_SOURCE`; H5 hardware `BLOCKED`.
- **Disposition:** `REFACTOR`/`UNSAFE for H5`; `ACCEPTABLE_TEMPORARY` for
  shipped hv=0 only by unreachability proof (DT check + `hv` 0444 + cmdline
  policy does make hv=1 unreachable in shipped profile).

### K3 — LOW/MEDIUM — E-Ink probe error propagation/deferred probe

- **File / function / lines:** `tools/boot/patches/0015-...` lines
  `~720-800` (`k2_link_probe` error handling); candidate `338cf81`.
- **Code evidence:** GPIO get failure check:
  ```c
  if (IS_ERR(ctx->osc) || ... )
          return dev_err_probe(dev, -EINVAL, "gpios");
  ```
  all errno values collapsed to `-EINVAL`. Similarly:
  `if (IS_ERR(ctx->pclk) || IS_ERR(ctx->byte)) return dev_err_probe(dev,
  -EPROBE_DEFER, "link clocks");` and supplies:
  `if (IS_ERR(ctx->vdd1v8) || IS_ERR(ctx->vddio) || IS_ERR(ctx->v3p3))
  return dev_err_probe(dev, -EPROBE_DEFER, "supplies");`. Missing required
  supply/clock returns `-ENODEV`/other error but is converted to permanent
  `-EPROBE_DEFER`, causing endless deferred probe retries instead of clear
  failure; invalid GPIO error becomes `-EINVAL` losing `-EPROBE_DEFER`
  ordering. Also optional wakeup/vcom pins: if missing, warning only (DT
  provides them; if absent driver continues with NULL? `devm_gpiod_get_optional`
  returns NULL; `ctx->wakeup`/`vcom_ctrl` not used later except probe-time
  drive? They are requested OUT_LOW and never used; if missing no deref).
  `k2_bridge_up`/`k2_bridge_down`/`k2_rails_up` mostly propagate errors;
  good.
- **Consequence:** poor driver-model error propagation/deferred probe
  correctness; board with missing DT supply can loop in deferred probe
  indefinitely rather than failing; not a direct safety hazard in shipped
  DT (all supplies present) but violates architecture conventions.
- **Recommended fix:** return `dev_err_probe(dev, PTR_ERR(ptr), "...")` per
  resource; treat `-EPROBE_DEFER` specially (propagate), `-ENODEV` for
  required missing supplies as hard error unless binding makes optional;
  validate optional GPIO pair policy.
- **Verification:** code review + probe-error unit/mock if extracted;
  offline dtb checks already ensure shipped supplies.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR`.

### K4 — MEDIUM — Storage read-only guard has no behavioral test in the offline gate

- **File / function / lines:** `tools/boot/test_emmc_ro_qemu.sh`,
  `tools/boot/emmc_ro_adversary.c`, `tools/boot/patches/0004-mmc-add-fail-closed-read-only-guard.patch`,
  `tools/run_offline_tests.py:13-19` (`SUITES` only Python `test_*.py`),
  `tools/kbuild/test_static.py:181-191` (string assertions only),
  `docs/integration/BUILD_PIPELINE.md` limits; candidate `338cf81`.
- **Code evidence:** `tools/run_offline_tests.py` discovers only Python
  unittest files under `tools/boot`, `tools/kbuild`, `tools/qa`. The
  adversarial C/QEMU harness (`test_emmc_ro_qemu.sh`,
  `emmc_ro_adversary.c`) is shell/C and is not invoked by any Python test.
  `test_static.py` only checks that selected strings exist in the patch
  (`IS_ENABLED...`, `MMC_IOC_CMD`, `EXT_CSD_PART_CONFIG`,
  `ro_guard blocked CQE CMD44 at mrq layer`, absence of `BIT(30)` and
  `&& !mrq->data`). It never compiles the patched kernel, never runs the
  adversary, and cannot catch logic changes that keep those strings.
  `BUILD_PIPELINE.md` admits QEMU is not installed on integration host and
  harness was not re-run for integrated image; hardware regression for
  `integrated` (`7a4893e4…`) is pending (`FINAL_CONSOLIDATION_REPORT.md`,
  `SUBSYSTEM_STATUS.md:24`).
- **Reproduction:** new RED test
  `test_storage_guard_adversary_is_exercised_by_offline_gate` fails because
  no other `test_*.py` invokes it.
- **Consequence:** the most safety-critical storage write-protection code
  (data-loss prevention) is validated only by source string matching and
  build symbol/config/DTB checks in the 239-test gate; a regression in
  CMD6/CMD44/mrq logic or block layer would pass the gate. Combined with
  hardware regression pending, confidence is overstated if the 239 tests
  are cited as proof of storage guard safety.
- **Recommended fix:** add a Python/QEMU test target (or at minimum a
  hermetic compiled unit/kunit-style test of guard decision functions) into
  the offline gate, skip only in explicit static tier if QEMU absent, and
  record adapter results in reports; run QEMU harness for candidate
  integrated image before release and record SHA-verified output.
- **Verification:** gate invokes behavioral adversarial test; deliberately
  weaken a guard condition (e.g. remove CMD44/CMD6 or MRQ data check) and
  assert test fails.
- **Evidence:** `VERIFIED_SOURCE`; QEMU/hardware `UNKNOWN`/`BLOCKED` here.
- **Disposition:** `REFACTOR` (test coverage is a release gate gap;
  production guard design itself mostly `KEEP`/`ACCEPTABLE_TEMPORARY`).

### K5 — LOW — Storage guard edge cases / CQE check placement

- **File / function / lines:** `tools/boot/patches/0004-mm...` lines
  126-181 (`mmc_ro_guard_mrq_allowed`), 204-224 (`mmc_mrq_prep` and
  `out_err` hunk), candidate `338cf81`.
- **Code evidence:**
  1. In `mmc_ro_guard_mrq_allowed`, `case MMC_SWITCH:` only applies the
     EXT_CSD allowlist when `host->card && mmc_card_mmc(host->card)`;
     otherwise it returns `true`. For a non-MMC (SD) card or NULL card
     during a direct CMD6, the mrq layer does not block; the `__mmc_switch`
     allowlist still applies when called via `mmc_switch` with a card, but
     direct CMD6 commands outside that path could pass. `MMC_BUS_TEST_W`
     with `MMC_DATA_WRITE` is explicitly allowed (lines 133-134), relying
     on `CONFIG_MMC_TEST` being forbidden; guard claim is generic/fail-
     closed, and future config/host use of bus test write would write to
     card.
  2. `mmc_ro_guard_mrq_allowed` is called at the start of `mmc_mrq_prep`
     (good; both normal and CQE call it) and again at `mmc_cqe_start_req`'s
     `out_err` label (patch lines 219-222). The latter only executes after
     an earlier error (e.g. retune/prep/cqe_request failure) and returns
     `-EPERM` instead of the original error if the guard condition is
     true; it does not guard the normal successful CQE path (that is
     covered by `mmc_mrq_prep`). The commit message/comment “block CMD44
     in CQE path” and test needle “ro_guard blocked CQE CMD44 at mrq layer”
     give a misleading impression of where enforcement happens.
  3. Allowed `EXT_CSD_POWER_OFF_NOTIFICATION`/`ERASE_GROUP_DEF`/`CMDQ_MODE_EN`
     etc. are mode/config switches, not data writes; acceptable for eMMC
     bring-up but should be documented as such. `mmc_ro_guard_active()`
     locked logic itself is sound fail-closed (`IS_ENABLED(LOCKED) ||
     READ_ONCE` and 0444 read-only param).
- **Reproduction:** source-level; no runtime test currently covers these
  edge conditions (K4).
- **Consequence:** low for current Kon-Tiki 2 (eMMC only, `supports-cqe`
  absent, `CONFIG_MMC_TEST` forbidden); hardening/architecture debt for
  future SD/CQE or direct CMD6 paths; misleading error/check placement.
- **Recommended fix:** block `MMC_SWITCH` unless MMC card with explicit
  allowlist (or reject when card unknown while guard active); remove
  `MMC_BUS_TEST_W` write exception or gate on explicit test config;
  move/remove redundant `out_err` guard check (keep start check); add
  behavioral tests; document allowed switches.
- **Verification:** guard unit/adversarial tests including CMD6 before
  card assignment, MMC_BUS_TEST_W, CQE success path.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `ACCEPTABLE_TEMPORARY` for current eMMC profile;
  `REFACTOR` before SD/CQE/MMC_TEST enablement.

### K6 — LOW/MEDIUM — Battery FG driver ignores binding/commit battery design properties

- **File / function / lines:** `tools/boot/patches/0006-power-supply-qcom-pm660-fg-monitor.patch:196-211`
  (`fg_props`), `~250-290` (`fg_probe`), binding lines at end
  (`monitored-battery` required, later example), commit message claims
  `charge_full_design/voltage_{min,max}_design via power_supply battery_info`;
  candidate `338cf81`.
- **Code evidence:** `fg_props[]` lists only STATUS, TECHNOLOGY, CAPACITY,
  CURRENT_NOW, VOLTAGE_NOW, PRESENT, TEMP, TEMP_MIN/MAX, TEMP_ALERT_MIN/MAX.
  It does not expose `POWER_SUPPLY_PROP_CHARGE_FULL_DESIGN`,
  `VOLTAGE_MIN_DESIGN`, `VOLTAGE_MAX_DESIGN`; `fg_probe()` never calls
  `power_supply_get_battery_info()` and never uses `monitored-battery`
  property, although the new binding declares `monitored-battery` required
  and the commit message claims those properties via battery_info.
- **Reproduction:** new RED test
  `test_fg_driver_exposes_battery_design_properties_from_binding` fails
  (string-level check; actual kernel not built in this audit).
- **Consequence:** userspace cannot obtain design capacity/voltage limits
  from the battery psy; binding/DT contract and commit message disagree
  with implementation; future charger integration may assume properties
  exist. Monitor-only read safety itself is not affected (no writes in
  driver source).
- **Recommended fix:** either implement `power_supply_get_battery_info()` +
  design props in `fg_probe`/`fg_get_property` and handle missing battery
  cleanly, or remove required binding property/claims and document minimal
  monitor psy; add compile-time/kunit/QA check of expected properties.
- **Verification:** RED test passes; build/check property list matches
  binding/docs; QA `power_supply` evidence sees expected properties.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR` (monitor-only read primitive `KEEP`).

### K7 — LOW/MEDIUM — AW88194 driver has no remove/shutdown mute/powerdown

- **File / function / lines:** `tools/boot/patches/0013-ASoC-codecs-add-aw88194-smart-amplifier.patch:348-409`
  (`aw88194_i2c_probe`, `aw88194_i2c_driver`); candidate `338cf81`.
- **Code evidence:** `aw88194_mute_stream` mutes/powers down on playback
  mute, but `aw88194_i2c_driver` has only `.probe`; no `.remove`,
  `.shutdown`, or suspend hook (suspend policy forbids system suspend, but
  driver unbind/reboot/card teardown still exists). On driver unbind or
  component teardown while playback active, no code mutes HMUTE or clears
  PWDN; amplifier can remain unmuted/powered until hardware reset/power
  cycle. On probe failure before registration, code does call
  `aw88194_mute(true)` and `aw88194_power(false)`, which is good.
- **Reproduction:** new RED test
  `test_aw88194_driver_mutes_and_powers_down_on_remove_shutdown` fails
  (source-level).
- **Consequence:** potential audible transient / speaker/amp stress on
  driver unbind or card removal while stream active; experimental audio
  not in integrated; hardware state `UNKNOWN`.
- **Recommended fix:** add remove/shutdown callback (or component
  remove/shutdown hook) that locks, mutes HMUTE, powers down PWDN, resets
  GPIO optional; ensure error handling; consider DAPM routes for proper
  sequencing.
- **Verification:** RED test passes; code review; offline driver not
  compiled in this audit (existing full tests only inspect patch text).
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR` (experimental profile only).

### K8 — LOW/MEDIUM — Touchscreen tests assert obsolete pre-0019 patch fragments instead of effective code

- **File / function / lines:** `tools/boot/test_touchscreen.py:103-124`
  (`test_patches_content_and_safety` asserts `"0x55, 0xAA"`, `0xEB`,
  `0xA5, 0x09`, `edt_ft5436_hid2std` in patch 0005),
  `tools/boot/patches/0005-...` vs `0019-...` (0019 removes the
  `regmap_bulk_write(..., {0x55,0xAA})` and changes regs 0xA4→0x9F,
  0x90→0xA6), candidate `338cf81`.
- **Code evidence:** `test_touchscreen.py` only reads patch 0005 for its
  probe-sequence assertions; those assertions lock the *wrong* initial
  sequence (0x55AA) even though the profile selects patch 0019 which removes
  it. `test_chipid_patch_matches_stock` separately checks 0019 added lines,
  but no test applies the full selected series and asserts the effective
  `edt-ft5x06.c` (except `test_build_cache` checks `edt_ft5436_dg` presence
  for diag trees). A change to series selection/order/overlap that retains
  0005 text could pass while effective code differs; conversely 0019 revert
  might not be caught by 0005 test.
- **Consequence:** test suite gives false confidence about effective
  touchscreen probe sequence; mismatched/incorrect stock sequence could be
  shipped in experimental profiles without a failing test; already ENXIO
  root cause unresolved.
- **Recommended fix:** test effective patched file for each touchscreen
  profile (already `testenv.patched_tree` available; add fast patch-mini
  test or full-tier check) asserting final register names/table and absence
  of 0x55AA write after all selected patches; keep per-patch tests only for
  patch hygiene.
- **Verification:** mutate 0019 or series order and see effective-code test
  fail; no hardware required.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `REFACTOR` (tests only; FT5436 investigation excluded
  as instructed, worktrees untouched).

### K9 — LOW/MEDIUM — Evidence labels inconsistent for `integrated` / documentation overclaims

- **File / function / lines:** `integration/profiles.json:257`
  (`integrated.status = "COMPONENTS_VERIFIED"`),
  `docs/integration/PROFILES.md:16` (`integrated ... VERIFIED_DEVICE (QA
  2026-12-14, 31-min soak)`),
  `docs/integration/SUBSYSTEM_STATUS.md:24,45` (`integrated` row says
  hardware QA PASS VERIFIED_DEVICE while row 24 says image `7a4893e4…` is
  not hardware-verified; only old `2059c73d…` is), and
  `FINAL_CONSOLIDATION_REPORT.md:92-95`; candidate `338cf81`.
- **Code evidence:** `COMPONENTS_VERIFIED` is not one of the project's
  documented evidence labels (`VERIFIED_SOURCE/VERIFIED_OFFLINE/
  VERIFIED_DEVICE/UNKNOWN/BLOCKED`); PROFILE table labels current
  `integrated` image VERIFIED_DEVICE though report says current image
  `7a4893e4…` is `VERIFIED_OFFLINE` and hardware regression pending; old
  image `2059c73d…` was the verified combined image. `FIRST_USE_RUNBOOK`
  says “172 tests at audit time” stale; `BUILD_PIPELINE.md:27` describes
  fresh extraction despite shared source cache.
- **Consequence:** reviewers/operators may misread release readiness and
  claim hardware validation for the storage-hardened image; violates
  evidence labeling discipline. No direct runtime risk but publication
  correctness risk.
- **Recommended fix:** standardize status vocabulary; mark current
  integrated image `VERIFIED_OFFLINE` / `COMPONENTS_VERIFIED` consistently
  in profiles.json and docs; explicitly tie `VERIFIED_DEVICE` to image hash
  `2059c73d…`; update stale test counts/pipeline docs.
- **Verification:** doc/data consistency test (e.g. assert profile status
  is in allowed labels; PROFILE table hash matches manifest/evidence);
  review.
- **Evidence:** `VERIFIED_SOURCE`.
- **Disposition:** `KEEP` architecture, `REFACTOR` docs/status.

---

## 4. Positive confirmations / audited KEEP items

These were examined and found sound (or acceptable for the stated scope):

- **Fail-closed build policy core:** `Plan.resolve_config()` rejects
  conflicting fragments unless declared overrides; `checks.config_checks`
  checks final `.config` for every requested symbol, Debian-required
  symbols, storage guard `LOCKED`, forbidden symbols `y/m`, SMB2 only in
  `charging-monitor`, `ACTIVE_EXPERIMENTAL` forbidden, DVFS diag only in
  `dvfs-ro`; `cross_checks` ties eMMC/charger/DVFS DT nodes to config and
  rejects active-charging/active-scaling DT properties; `checks.boot_image`
  enforces exact cmdline and rejects extra areas/`mmc_core.ro_guard`.
- **Shared source tree publication/isolation:** tmp dir + atomic rename
  under per-key flock; hardlink master read-only; patch uses `-F0`, pins
  every patch sha256 in `series.json`, rejects orphans/order/duplicates;
  mutually exclusive touchscreen chains get distinct trees; patched files
  get fresh inodes (tested existing full tier). Integrity verification is
  missing (B2), but publication/isolation mechanics are otherwise sound.
- **Storage guard primitives (source review):** `CONFIG_MMC_RO_GUARD_LOCKED`
  forces active regardless of cmdline; `ro_guard` param 0444
  `bool_enable_only`; md `read_only` forced, `force_ro`/`boot_wp`-like
  writes rejected, `BLKROSET(0)` rejected via `set_read_only` callback,
  mmc ioctl/RPMB ioctl paths blocked, block requests non-READ rejected in
  `mmc_blk_mq_issue_rq`, `MMC_DATA_WRITE`/mutating opcodes rejected in
  `mmc_mrq_prep` (covers normal+CQE callers), `__mmc_switch` allowlist
  blocks non-allowlisted EXT_CSD writes, HPI/cache init writes skipped,
  erase/sanitize/bkops blocked, discard/FUA disabled. See K4/K5 for test
  and edge-case debt.
- **E-Ink shipped profile disarmed:** `frag-eink.dtsi` has no
  `onyx,expected-vcom-dvr`, no `qcom,cmd-rgb-swap-grb`; driver `hv` bool
  0444 default false; `expected_dvr = -1`; `k2_pmic_check` requires DT DVR
  match; `k2_link_enable` only raises MD0 after rails-up success; shipped
  `hv=0` path only reads PMIC and pulses V3P3; kbuild `eink_fail_closed`
  checks no expected-vcom, no GRB, factory GPIO/addresses, rails not
  always-on, DSI rail floors (`l1 ≥ 0.88 V`, `s5 ≥ 1.328 V`), panel only in
  experimental-eink. Latent K1/K2 issues must be fixed before H5 HV.
- **Suspend restrictions:** `CONFIG_SUSPEND`, `HIBERNATION`,
  `PM_AUTOSLEEP` forbidden in `profiles.json` policy and tested over all
  profiles; `wireless.config` explicitly unsets `PM_SLEEP`/`SUSPEND`;
  `idle-safe` exposes one retention state per CPU (`0x40000002`) and RTC
  only; no `wakeup-source` property allowed by `dtb_generic`; No hardware
  suspend path exists. **Caveat:** `PM_AUTOSLEEP`/`SUSPEND` checks in QA
  had `=m` hole (Q1).
- **Charging monitor-only:** patch 0014 gates `smb2_init_hw`,
  float-voltage write, APSD/current-limit work, watchdog petting, and
  `power_supply` setters on `monitor_only`; default monitor-only when no
  active property; conflicting active+monitor or active without
  `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL` fails probe with `-EINVAL`;
  `checks/dt` require `qcom,monitor-only` and forbid active property and
  active config in every profile. Runtime proof of "no writes" cannot be
  established from psy text (QA residual limitation documented).
- **DVFS read-only:** patch 0018 contains no `writel`/`clk_set_rate`/
  regulator/OPP/cpufreq operations; probe refuses without `qcom,read-only`
  and active property; all MMIO reads lazy debugfs; kbuild restricts
  config/node to `dvfs-ro`, forbids active config globally; active profile
  `BLOCKED` and refuses build. Hardware readback/abort behavior
  `UNKNOWN`; no device test.
- **CPU/pinctrl/GPIO/Hall/buttons/LED/frontlight:** standard Linux
  frameworks (`gpio-keys` SW_LID, PON pwrkey/resin, LM3630A backlight with
  optional VDD supply and per-bank current cap 12.5 mA, default brightness
  0; PM660L LPG; pinctrl states), DTS/DTB checks and offline tests; device
  verification carried from M4/M6 records (not re-run here). LM3630A
  platform-data path leaves new `leda/ledb_max_curr` fields zero (only DT
  probe on this arm64 target; low relevance/no board file). `qcom,power-source`
  inferred for LPG; PON long reset unknown.
- **USB NCM/SSH/initramfs:** pinned initramfs hash + content hand-off checks;
  `ram-init.sh` mounts configfs/proc/sys, creates NCM gadget, auto-reboot
  watchdog 100 s; `start-ssh` allows key-only Dropbear with host key; no
  storage mounts. Device evidence carried; this audit did not run physical
  boot and did not inspect private pinned initramfs bytes (read-only inputs
  external).
- **Wireless/audio/eink/touchscreen/battery/charger experimental
  isolation:** profiles require `peripherals` (no storage), forbid
  `CONFIG_MMC`/`BLOCK` in non-storage profiles, `forbid_symbols` checks
  drivers absent from `integrated`, DTS checks enforce owned nodes/rails;
  `integrated` contains only `core`+`frontlight`+`mmc-ro-guard` patches and
  verified features. Tests for experimental features are largely
  source/DTS/config/compile tests, not hardware behavior tests (`OFFLINE`
  labels are honest there).
- **QA framework structural safety (already fixed in base):** typed plans
  only, forbidden/hardware steps refused, read-only evidence command
  allowlist, image snapshot copy-then-hash, `-s` serial pinning,
  baseline/reboot ordering, missing evidence BLOCKED, terminal PASS/FAIL
  resume refusal, mock/real provenance refusal, evidence hash check on
  resume, global device lock, default dry-run. Problems listed in Q section
  remain.

---

## 5. Limits of this audit

- Physical device not accessed by instruction; all `VERIFIED_DEVICE` claims
  in existing docs are unverified here and were only read for consistency.
- No kernel build was run in this audit (`kbuild release/build` not run;
  no new Image/DTB/boot artifacts or SHA256 manifests produced). Full
  offline test tier was executed using the existing shared pinned source
  trees read-only (see reports for exact result); it compiles dtc and runs
  DTB/patch tests but does not build a kernel `Image`.
- FT5436 excluded worktrees/branches (`kernel-ft5436-independent`,
  `kernel-ft5436-native`, `audit/ft5436-independent`, `fix/ft5436-native`,
  run7–run17 and later artifacts) were not modified, read for changes, or
  touched; only consolidated touchscreen patches were audited.
- Private inputs (`linux-6.12.tar.xz`, LLVM bundle, stock geometry, trixie
  initramfs, qemu-user) were used through existing paths; no new copies
  made; shared cache contents were read only; new tests used temp caches.
