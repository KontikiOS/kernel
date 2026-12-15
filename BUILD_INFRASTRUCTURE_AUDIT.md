# KontikiOS — Build Infrastructure Audit (Muse / kbuild pipeline)

**Repository:** `/home/pestix/code/KontikiOS/kernel`
**Candidate under audit:** `consolidation/final-v2` @ `338cf81`
**Worktree / branch:** `/home/pestix/code/KontikiOS/kernel-final-review`, `audit/kernel-final-v2`
**Audit tests commit:** `beebacb` (`tools/kbuild/test_audit_kbuild.py`)
**Scope:** `tools/kbuild/*` (`build.py`, `cache.py`, `sched.py`, `patchset.py`,
`inputs.py`, `profiles.py`, `kconfig.py`, `checks.py`, `dtsfrag.py`,
`dtinspect.py`, `kbuild.py`, `testenv.py`), `tools/run_offline_tests.py`,
`tools/boot/patches/series.json`, `integration/profiles.json`,
`integration/pins.json`, `tools/boot/build_*.py`, and their contracts in
`docs/integration/BUILD_CACHE_ARCHITECTURE.md`, `BUILD_PIPELINE.md`.
**Production code changed:** none. **Kernel build executed:** no image build
was run in this audit (no new Image/DTB/boot artifacts or SHA256 manifests);
the full offline test tier was executed using existing pinned inputs/shared
trees read-only.

---

## 1. Verdict

**BLOCKED for using the gate/CAS as a release trust boundary.** The pipeline
has a solid skeleton — ordered zero-fuzz patch series with pinned hashes,
profile-derived config/DT/checks, shared read-only source trees with atomic
rename, content-addressed artifacts verified by sidecar SHA-256, scheduler
flocks, no-cache independent path — but three classes of false-trust gaps
exist:

1. **Gate invalidation is not content-complete** (B1, B10): dirty edit of
   non-whitelisted test inputs (`.sh` diag scripts, `.txt` QA fixtures, `.c`
   probe) keeps the gate key identical; release can skip a now-failing
   gate and print “identical inputs already passed”.
2. **Shared source cache has no content-integrity check** (B2): marker only
   checks JSON + `Makefile` existence; mutated/corrupted tree is returned as
   a hit and `cache verify` reports it clean. Read-only permissions are
   explicitly not sufficient.
3. **Key completeness / verification holes** (B3, B4, B5–B8): exported
   environment (e.g. `KCFLAGS`), packer code, and some host toolchain files
   are outside keys; boot image check ignores kernel/DTB payload; `verify`
   omits pairing/boot/initramfs/manifest checks; `build()` deletes old
   build before scheduler lock; `campaign` timeout orphans `make`; `gc`
   deletes active tmp/artifacts without locks; lint mutates the tracked
   DTS tree.

No false cache hit was produced by *normal committed* source changes in this
audit (existing 239 full-tier tests pass and existing hashes were not
rebuilt), but the **mechanisms that are claimed to guarantee that** fail
under concrete reproducible conditions (see RED tests). Therefore the
infrastructure is **not yet a proof** of reproducibility/safety for
publication.

---

## 2. Requirement-by-requirement audit

### 2.1 Shared immutable source cache
- **What works (`VERIFIED_SOURCE`):**
  - Master extraction keyed by tarball SHA-256 (`src-pristine/<tarball_sha>`),
    checks `Makefile` 6.12.0, marker JSON, `filter='data'` on Python ≥3.12;
    tmp extraction + atomic `os.rename` under per-key flock (`_FileLock`);
    interrupted creators leave only `.tmp-*` (not visible as hit).
  - `shared_src()` key is exact ordered list
    `[(patch file, sha256)]` + tarball SHA, so mutually exclusive patch
    groups (`touchscreen` vs `touchscreen-legacy`, diag enhanced vs legacy)
    produce distinct trees and never a union (verified by existing full
    tests `test_mutually_exclusive_groups_get_distinct_trees`,
    `test_diag_stockseq_trees_are_scoped`, `test_union_of_exclusive_chains_fails_to_apply`).
  - Atomic publication via tmp dir + rename under lock; marker written
    before rename; partial entries with missing marker rebuilt under lock.
  - Master tree `_chmod_ro` dirs 0555/files 0444/0555; copy uses hardlinks
    (`_link_or_copy`) for untouched files, dirs made writable then patched
    files replaced by GNU patch rename (fresh inodes). Existing test
    `test_hardlink_isolation_pristine_untouched` passed: unpatched files
    share inode with master, patched file inode differs, master content
    untouched (`VERIFIED_OFFLINE`).
  - `KONTIKI_NO_SHARED_SRC=1` forces per-build extract and testenv fallback
    per-repo copy; patch error checks marker/arm64 fix.
- **Defects:**
  - **B2 (HIGH): no content verification.** `_marker_ok()` checks only
    marker JSON and `Makefile` existence; `shared_src()`/`pristine_src()`
    return tree without verifying file hashes; `verify_all()` reports source
    marker checks only, not tree content. Reproduced offline: mutate
    `driver.c` in master, `verify_all()` `(2, [])`, next `pristine_src()`
    returns mutated content. A read-only chmod is not immutable proof.
  - Hardlink isolation relies on GNU patch rename semantics; existing test
    covers current patch set, but any future patch/tool/script writing in
    place to a hardlinked read-only file could fail loudly (good) or if
    permissions get widened (root/chmod bug) corrupt the master and all
    siblings. Content-hash verification (B2) is the required backstop.
  - `_master`/`build.extract` use `tarfile.extractall` without `filter=`
    on Python <3.12 (CI matrix includes 3.10); pinned tarball SHA makes
    malicious tar unlikely, but defense-in-depth difference (LOW).
  - `.tmp-*` leftovers are cleaned by GC without lock/age (B7); failed
    `shared_src` exceptions leave tmp dirs (no try/finally cleanup inside
    the lock; GC later).
  - Marker has no version compatibility check beyond `v:2` in dict; changes
    to patch semantics/tool behavior won't invalidate old trees if patch
    list unchanged (patch binary version not in key); content manifest +
    tool version key recommended.
- **Disposition:** mechanics `KEEP`; integrity `REFACTOR` (B2 mandatory).

### 2.2 Hardlink isolation
- Verified by existing full-tier test and source review: master read-only,
  copy dirs writable, files hardlinked; patched files get new inodes after
  `patch`; `_chmod_ro(tmp)` re-applies permissions (chmod on hardlinked
  unpatched files is idempotent same mode; it does mutate master inode mode
  to same value only). `test_hardlink_isolation_pristine_untouched` passed
  in independent full-tier run.
- Residual: no per-file manifest (B2); `_chmod_ro` ignores OSError
  (`except OSError: pass`), so a failed chmod could leave writable files
  in a supposedly immutable tree with no warning; permission-only guarantee
  explicitly rejected by task. Recommend explicit post-`_chmod_ro`
  verification or manifest hash (B2), and fail/log on chmod errors.

### 2.3 Ordered patch-set identity
- `series.json` pins filename order, `sha256` each patch, `strip=1`,
  `fuzz=0`; `validate()` rejects unsorted/duplicate/missing/hash-mismatch/
  orphan `.patch`/empty groups. `select(groups)` preserves series array
  order; `patchset.apply()` uses `patch -p1 -F0 --batch
  --no-backup-if-mismatch` and logs; applied list compared to expected in
  `shared_src()`; marker includes ordered `[file, sha]` list. Existing full
  tests cover every profile patch set deterministic, zero-fuzz, union
  failure.
- Gaps:
  - `validate()` does not validate `strip`/`fuzz` expected values or patch
    content paths (traversal) — repo-controlled patches, low.
  - `patchset.apply()` failure mid-series leaves partially patched tmp
    (not published; tmp cleanup via GC only; no immediate try/finally
    rmtree). Crash leaves `.tmp`; next call creates new tmp; disk leak until
    GC; add finally cleanup/failed marker.
  - Patchset identity keys patch file+sha, tarball sha, but not patch
    binary version or patch application flags/script version (B3 class);
    source tree content verified only by marker (B2).
- **Disposition:** `KEEP` identity/order/fuzz; add cleanup and tool/version
  coverage (`REFACTOR`).

### 2.4 Artifact CAS (Image/DTB/initramfs/boot)
- **What works:** `store()` tmp+rename under per-key flock; meta
  `sha256.json` records hashes of every file; `lookup()` verifies every
  entry file hash, treats missing/corrupt/half-written as miss;
  `restore()` copies only after verified lookup; compile CAS stores
  Image/vmlinux/usr/initramfs_inc_data/scripts/dtc/dtc, DTB CAS preprocessed
  DTS+dtc hash, boot CAS Image.gz+DTB+cmdline+stock geometry; build re-runs
  final config, vmlinux symbols, DTB checks/cross checks, embedded initramfs
  equality and boot_image check on restored artifacts. Existing full tests
  cover corruption→miss, partial→miss, concurrent stores, gc root
  containment.
- **Defects:**
  - **B4:** boot_image check is header/cmdline only; payload not verified.
    `kbuild verify` omits cross_checks/boot_image/initramfs/manifest.
  - **B3:** compile key misses inherited make environment (KCFLAGS etc.)
    and some toolchain files; boot key misses packer code; DTB key misses
    dtc invocation flags (flags fixed in build.py but key function doesn't
    include them). A packer logic change reuses old boot CAS entry.
  - `_verify_entry()` returns true if all *recorded* meta files hash; it
    does not require expected key set (missing file not in meta → true →
    restore raises FileNotFoundError instead of miss/rebuild). Corrupt
    `sha256.json` JSON returns false (good). Sidecar itself is not signed
    (local cache threat model; content poisoning of both blob+meta requires
    write access to cache; shared cache is writable by user/builds).
  - CAS entries are never integrity-checked for expected profile/config
    semantics beyond checks; checks are good but B4 gap.
  - CAS store errors/concurrency: `store()` removes corrupt existing dir
    then renames; concurrent `lookup`/`restore` racing with replace can fail
    missing (not false pass). `ccache` optional off by default; hashed
    toolchain binary list; fine.
- **Disposition:** CAS format/verification `KEEP`; key/payload gaps
  `REFACTOR` (B3/B4).

### 2.5 Cache key completeness and transitive dependencies
- `compile_key`: `{src_key, final_config_sha256, initramfs_sha256,
  toolchain_bin_sha256, toolchain_versions, repro env,
  flags:{ARCH:arm64,LLVM:1}}`.
  - `src_key` covers tarball+ordered patch hashes (not tree content → B2).
  - `final_config` hash covers actual `.config`; `.config` fragment changes
    that resolve same config intentionally same key; `CONFIG_INITRAMFS_SOURCE`
    value verified? `checks.config_checks` `wanted` includes values from
    fragments + RD_XZ, then build compares `usr/initramfs_inc_data` bytes
    to archive; final config's initramfs path itself is not in `wanted`
    but build's generated fragment sets it; a stale/changed fragment path
    would fail equality/compile? If `CONFIG_INITRAMFS_SOURCE` dropped,
    `usr/initramfs_inc_data` differs/absent → fail. Good enough but
    verify_final should include `CONFIG_INITRAMFS_SOURCE="initramfs.cpio.xz"`.
  - Initramfs hash from path: `verify_initramfs()` checks content strings
    for hand-off; good. Path/copy uses pinned `find()` hash.
  - Toolchain: hashes bin/required_tools + `lib/libclang-cpp.so*` +
    `lib/libLLVM*.so*`; versions clang/lld only; missing compiler resource
    headers/sysroot/other libs, host tools (`make`, `flex`, `bison`,
    `gzip`, `xz`, `cpio`, `patch`, `python3`), host libc/toolchain libs.
  - Environment: `tc.env = dict(os.environ)`; only `pins.reproducible_build`
    keys overridden (`KBUILD_BUILD_TIMESTAMP/USER/HOST/VERSION`, LC_ALL, TZ);
    arbitrary `KCFLAGS`/`KBUILD_CFLAGS`/`LDFLAGS`/`MAKEFLAGS`/`PATH` order/
    compiler env pass into make but not key → **B3 confirmed** (key
    unchanged when KCFLAGS changes; output bits can change).
  - Build script/flag version and `tools/kbuild` code not in compile/boot/
    dtb keys; changing margs or packer silently reuses stale CAS (requires
    tests/version discipline; no version field).
- `dtb_key`: `{preprocessed_sha256, dtc_sha256}`; preprocessed DTS text
  captures includes and CPP env effects; dtc binary hash captures built
  dtc; flags fixed in build.py not in key (same caveat).
- `boot_key`: `{image_gz_sha256, dtb_sha256, cmdline, stock_sha256}`; missing
  packer source/version and boot image layout logic; `boot_image` check
  shallow (B4).
- `gate_key`: HEAD + status porcelain text + hashed files under tools/
  integration with suffix `.py .json .patch .config .dtsi .dts`. Missing
  content of `.sh/.c/.txt/.md` etc (B1), missing pinned inputs/env/Python
  (B10), missing tests outside tools (e.g. `.github` workflows not used by
  gate; docs not test inputs except tests read docs? tests read docs? some
  tests reference docs? `test_suspend` docstring only; but doc string no).
  `tools/qa/fixtures/*` `.txt` are real test inputs and missed content.
- **False cache hit / false release PASS scenarios confirmed:**
  1. Dirty content edit of `tools/boot/battery-diag.sh` or
     `tools/qa/fixtures/integrated-pass/evidence/dmesg.txt` between two
     states → same gate key → release skips test gate (B1).
  2. Non-git export tree (e.g. tarball) → `_git()` returns `''` for HEAD &
     status; gate key hashes only suffix-listed files; all `.sh`/fixture
     `.txt` changes invisible; also HEAD absent.
  3. Change `KCFLAGS` or packer source with same source/config/toolchain
     hashes → stale Image/boot CAS hit (B3).
  4. Corrupt shared source tree with intact marker/Makefile → silently
     built (B2).
  5. Boot CAS entry with valid sidecar but wrong payload restored; boot
     check passes (B4 + packer key gap).
  6. Pinned qemu/toolchain file replaced without `pins.json`/tools change
     → gate PASS reused (B10); build CAS key for toolchain binary changes
     actually busts compile key if clang/lib hashed (good), but `testenv`
     qemu/tests gate not keyed.
- **Disposition:** `REFACTOR` all keys; include build script/packer version,
  explicit sanitized env, host tool versions, full input content hashes.

### 2.6 Release gate caching and invalidation
- `_run_gate()` computes `gate_key(REPO)`, checks `gate_passed(key)` in
  `<cache>/gates/<key>.json`; if passed prints reused and returns 0; on
  failure `gate_record(key, False)` unlinks pass file. `KONTIKI_NO_CACHE=1`
  disables lookup (`cachemod.enabled()`), but `gate_record` still writes
  pass file even when cache disabled (future enabled run can reuse a pass
  from disabled run with same key; inputs same? B1 content caveat applies).
- Gate record is plain JSON `{"passed":true}` written non-atomically; crash
  partial read → ValueError → false (re-run) safe; pass file has no test
  log/output/version identity; uses filename key only.
- **Gaps:** B1/B10 invalidation holes; concurrent two gate runs: process A
  passes and writes while B still running; if B fails after A passed, B
  unlinks A's pass file (conservative), or if A writes after B fails?
  Race could leave pass from A for same key while B failed on same inputs
  (if tests nondeterministic) — last writer wins. Gate should run under
  lock and content/result hash with summary; same key identical inputs
  means tests deterministic expected; still record failure/success with
  timestamp/log hash.
- `cmd_campaign` runs gate once then builds profiles in subprocesses with
  `--force` (B5/B6).
- **Disposition:** `REFACTOR` (B1/B10/B6).

### 2.7 Atomic publication
- Source/CAS entries: tmp+rename under lock — good (except store corrupt
  replace race / meta incomplete noted).
- Build artifacts (`build/<profile>`): directory created/deleted in place;
  `boot/kontiki2-*.img` written directly `write_bytes`, manifest/SHA256SUMS
  written directly after; no atomic publish directory/rename; partial tree
  on failure/crash; B5. Existing `work exists; use --force` refuses reuse
  and `--force` deletes first. Manifest writes after build; if crash after
  image write before manifest, a stray image exists without manifest; QA
  expected_sha could point to it only if operator chooses; still unsafe
  publication.
- Campaign summary JSON written directly with second-resolution name;
  concurrent/same-second overwrite; non-atomic.
- **Disposition:** `REFACTOR` (B5).

### 2.8 Inter-process concurrency
- Source/CAS use `fcntl.flock` per key on files under cache root; lock
  timeout 600 s in `_FileLock` (source/cas), scheduler timeout 3600 s
  (`KONTIKI_BUILD_WAIT_SEC`); `store()` rechecks under lock; source rebuild
  lock; good base.
- Problems:
  - `build()` deletes/creates profile work dir before scheduler lock and
    has no per-profile lock → concurrent `--force` collisions/destruction
    (B5).
  - `cache.gc()` ignores all locks and deletes active `.tmp-*`/entries
    (B7).
  - `build()` checks free space before work deletion? `ensure_free_space()`
    called before `work.exists` deletion, good; but before slot wait, free
    space can change.
  - `testenv` `_lock` serializes repo test cache CACHE build; `testenv.dtc`
    builds under scheduler `sched.acquire(2)`; full tests with temp cache
    independent. `test_dtb` negative controls mutate source files with no
    lock (tests should be isolated; unit suite runs sequentially; parallel
    test runs in same worktree not supported).
  - Lint probe writes source (B8) race.
- **Disposition:** `REFACTOR`.

### 2.9 Scheduler, token accounting, lock lifetime
- `sched.py`: global budget `TOTAL_THREADS` (env `KONTIKI_BUILD_THREADS`
  default 6), `MAX_BUILDS` (env slots default 2), timeout env; files
  `slot-N.lock`, `token-N.lock`; each build acquires one slot flock, then
  up to requested tokens non-blocking while holding slot; if zero tokens
  releases slot and retries 0.5 s; `Slot.__enter__` stores fds, `__exit__`
  unlocks/closes; process death releases OS flock; `KONTIKI_NO_SCHED=1`
  documented bypass; `testenv.dtc` acquires `sched.acquire(2)`. Existing
  full tests `SchedTests` verify token budget, third waits/times out, slot
  release.
- Gaps:
  - B6: campaign timeout kills Python child, orphan `make` continues
    outside budget while flock fds closed on Python death; token accounting
    no longer reflects actual running jobs. Also if a build is killed by
    SIGKILL from outside, same orphan possibility for its `make` children
    (Popen not process-group killed).
  - `Slot.__enter__` acquires slot then tries tokens; if tokens unavailable
    it releases slot; can spin/churn but no starvation correctness bug
    beyond fairness; a build requesting all 6 holds slot1 all tokens; second
    build cannot get tokens and releases slot2; at most one build when
    requested=6, whereas budget says up to 2 builds if tokens split. Fine.
  - Requested negative/zero: `int(requested)`; if requested truthy
    negative/zero? `if requested` zero → TOTAL; negative truthy → clamped
    max(1,min(-n,TOTAL))=1; `KONTIKI_BUILD_THREADS=0/negative` yields
    TOTAL_THREADS <=0 → tokens loop no tokens → slot acquired then released
    forever/timeout; validate positive config.
  - `testenv.dtc` acquires tokens=2 only for building dtc; other Python
    tests (extracting tarballs, copying source trees, patch applications in
    test_build_cache temp caches) run without scheduler tokens; these are
    disk/CPU work but not kernel compilation; a full test run can bypass
    "6 thread tokens" for patch/copy/extract (full test kbuild suite took
    ~81 s); resource policy specifically kernel compilation budget; okay
    but campaigns + tests concurrently could load disk/CPU; note.
  - Lock files opened `'w'` (truncate) mode; no cleanup; fine. `sched_dir`
    `/tmp/opencode/kontiki-build-sched`; permissions default maybe
    world? local.
- **Disposition:** scheduler design `KEEP`; campaign/timeout/validation
  `REFACTOR` (B6).

### 2.10 Interrupted builds and crash recovery
- Source/CAS: tmp dirs make interruption invisible; next caller creates
  new tmp under lock; `.tmp-*` not cleaned by caller on exception;
  `gc` removes all tmp including active (B7); corrupt published marker
  without files: `_marker_ok` false → `_rmtree_force(dest)` under lock
  rebuilds; injected CAS corrupt blob → miss/rebuild; killed store leaves
  tmp or old verified entry (unless corrupt replacement). Good core.
- Build dir: interruption leaves partial `build/<profile>`; next run
  without `--force` refuses; `--force` deletes old before lock (B5); no
  recovery of previous verified build. Manifest/SHA256SUMS written after
  artifacts non-atomically. Campaign JSON non-atomic.
- Tests: `testenv.py` fallback tree marker only written after patchset
  apply; interrupted copy leaves tree without marker, next `_lock` removes
  tree and recopies; okay. Shared cache uses try? no finally cleanup as
  noted.
- **Recommendations:** cleanup tmp on failure in try/finally; atomic build
  publish; retain last good; GC lock/grace; record failure markers.

### 2.11 Corrupted cache handling
- CAS blobs: verified by sha256 sidecar on every lookup; corrupt blob →
  miss; test passes. Partial entry → miss. Corrupt/partial `sha256.json` →
  ValueError/OSError → false. Missing meta-listed file → false.
- Source trees: marker-only check → **B2**; no per-file hashes; verify_all
  blind. Marker JSON corrupt → `_marker_ok` ValueError false →
  `verify_all` bad; but `_marker_ok` catches ValueError/OSError false;
  good. Marker valid + files corrupted → silently hit (bad).
- Incomplete CAS meta (missing required files not recorded) → `_verify_entry`
  true; restore fails with FileNotFoundError (build error not rebuild);
  should require complete expected file set per kind.
- `verify_all` checks artifact entries + source markers; does not check
  required meta keys/schema; `cache verify` exit nonzero on bad artifacts
  but not content corruption (B2). No automatic repair of corrupt CAS on
  hit? lookup returns None → build recompiles and `store()` sees corrupt
  dir under lock removes/replaces; good; hidden if valid corrupt files.
- **Disposition:** `REFACTOR` (B2 mandatory; add complete meta schema).

### 2.12 Disk GC and unique artifact protection
- `gc()` only touches `root()` (source/pristine/artifacts/tmp); never build
  trees/evidence/git; test `test_gc_dry_run_removes_nothing_and_stays_in_root`
  confirms outside file untouched; budget default 30 GiB.
- Problems B7:
  - Deletes every `.tmp-*` immediately, including active tmp dirs of
    concurrent builds (no age/lock).
  - Deletes artifact entries LRU by `sha256.json` mtime (store time not
    last use); no touch on lookup/restore; recently used artifact evicted.
  - Deletes under budget without per-key lock; races restore/lookup.
  - Never GCs old `src/`/`src-pristine/` trees; disk growth unbounded
    (shared cache currently 45 trees / ~5.5 GiB; acceptable but
    `stats` includes them, `gc` ignores them). Uniqueness: GC only removes
    artifacts when over budget; source trees preserved. Artifacts may be
    unique evidence? Build artifacts reproducible; evidence outside cache.
  - `stats()` scans artifacts recursively and counts hardlinks in source but
    not artifacts; fine.
  - `_dir_bytes` on symlink? lstat; fine.
- `KONTIKI_NO_CACHE=1` disables source shared? `cache.enabled()` false
  affects `lookup/store`, `testenv.pristine`/patched_tree fallback; in
  `build.py`: `use_shared = cachemod.enabled() and ...`; `KONTIKI_NO_CACHE=1`
  -> per-profile extract + patch, `cache.store`/lookup disabled; `KONTIKI_NO_CCACHE=1`
  disables ccache; independent clean build path exists but full verify not
  run in this audit for a profile (no image build). Note `cache.gc` still
  operates even if `KONTIKI_NO_CACHE=1`; no issue.
- **Disposition:** `REFACTOR` (B7 mandatory for interprocess concurrency).

### 2.13 Reproducibility / independent builds
- Pinned inputs by SHA-256: Linux tarball, stock boot geometry, initramfs
  trixie r5 xz, qemu-user; toolchain version/binary hashes; host tools
  existence; patches pinned SHA-256; config fragments/DT fragments ordered;
  `KBUILD_BUILD_TIMESTAMP/USER/HOST/VERSION/LC_ALL/TZ` fixed; gzip mtime 0
  level 9; final `.config` used as key; `build.py` gzip compress mtime 0;
  `Image.gz` -> boot payload validated header magic/DTB totalsize; file
  hashes recorded in manifest/SHA256SUMS. Existing FINAL_CONSOLIDATION
  report records bit-identical rebuilds for several profiles (`integrated`,
  `peripherals`, `experimental-touchscreen`, `diag-touchscreen`,
  `eink-probe` identical to frozen base; `experimental-eink` new by design
  matches eink-opus artifact); not re-run in this audit.
- Gaps: B3 env/build script/packer key holes mean reproducibility guarantee
  is conditional on unchanged environment/scripts; KCFLAGS changes output
  bits while reusing cache; manifest dirty state lacks diff hash (B9);
  host toolchain libs/host tools versions not fully pinned; Python version
  not pinned for config/scripts; `docs/BUILD_PIPELINE.md` says fresh
  extraction/no shared src contradicting actual shared cache.
- **Disposition:** core pinning `KEEP`; key/env/manifest `REFACTOR`.

---

## 3. Test infrastructure audit

- `tools/run_offline_tests.py`: discovers Python unittest suites under
  `tools/boot`, `tools/kbuild`, `tools/qa`; purges modules between suites
  (fixes `checks` module collision); default tier `full`: errors on any
  skip, empty suite, failure; `--tier static` prints NOT RUN and accepts
  only skips with `tier-static:` reason. Existing full tier (pre-audit
  tree) passes 239 tests/0 skipped per report; our independent full run
  with new RED tests: 257 tests, 18 failed (all 18 new audit tests),
  0 skipped — confirming the 239 pre-existing tests pass in this worktree
  and environment, but nothing more (tests do not prove untested
  hazards).
- Coverage gaps:
  - Shell/C QEMU tests (`test_emmc_ro_qemu.sh`, `test_ssh_qemu.sh`,
    `test_trixie_*_qemu.sh`, `emmc_ro_adversary.c`, `lid_probe.c` compiled
    only via test_gpio_lid full tier) are not all in the gate; eMMC guard
    behavioral test missing (K4); storage safety relies on text needles.
  - Tests that assert patch text content (pre-0019 0005 sequence K8,
    E-Ink patch text) can pass while effective selected patch tree differs;
    no effective-tree test for standard touchscreen probe except diag tree
    scoping; full DTB tests run with pinned inputs only.
  - `test_build_cache` `SharedSrcTests` use temp cache per test and extract
    full tarball repeatedly (heavy ~81 s kbuild suite full); no test for
    source tree content mutation detection (B2), gate dirty content (B1),
    compile env (B3), boot payload (B4), GC concurrency (B7), lint source
    write (B8), campaign timeout orphan (B6).
  - Generated `.lint-*.dts` source writes in tests could dirty tree if
    test fails/crashes; `dtsfrag` scanner is naive (docs say one statement
    per line; braces/semicolons inside values could hide collisions); compiled
    DTB checks provide main enforcement.
  - Tests with `skipTest("tier-static: ...")` inside test_gpio_lid in
    static tier counted as skipped and accepted; full tier runs them.
  - `test_qa.py` fixtures mock all device evidence; QA RealTransport never
    hardware-executed; new RED tests encode Q findings.
- **Disposition:** test framework design `KEEP`; add behavioral/cache/QA
  regression coverage and prevent source-tree writes (`REFACTOR`).

---

## 4. Concrete evidence / commands executed

- Static tier (before new tests): 239 tests, 0 failed, 49 skipped
  (`--tier static`) — all pre-existing non-pinned tests pass.
- Full tier with pinned inputs/shared cache read-only + new audit tests:
  - boot suite: 97 tests, 7 failed (all new `test_audit_kernel.py`),
    others pass.
  - kbuild suite: 107 tests, 5 failed (all new `test_audit_kbuild.py`),
    full pre-existing suite (including pinned DTB/patch/shared-src tests)
    passes.
  - QA suite: 53 tests, 6 failed (all new `test_audit_qa.py`), pre-existing
    47 QA tests pass.
  - Total: **257 tests, 18 failed, 0 skipped (tier=full)**; 239
    pre-existing pass; 18 new RED audit tests fail as intended.
- Dedicated probes:
  - `gate_key` dirty A vs dirty B same key (`f3f1e2ca…` observed).
  - `pristine_src` returns mutated master; `verify_all()` `(2, [])`.
  - `compile_key` unaffected by `KCFLAGS`.
  - `checks.boot_image` returns `[]` for bogus payload with valid header/
    cmdline.
  - lint probe path observed inside `tools/boot/dts`.
  - QA config `=m` returns `kernel_config_policy PASS`; full mock
    integrated with manifest config hash mismatch returns `PASS`;
    blocked profile accepted/authorized; `ssh_run('not_a_key', None)`
    reached `_run`; session dir mode `0o755`.
  - E-Ink patch text lacks both clears/teardown ordering; storage QEMU
    adversary not referenced by any other Python test; FG missing design
    props; AW88194 no remove/shutdown.
- Full test log available at `/tmp/opencode/audit_full_tests.log` during
  session (not committed; disposable). No kernel build artifacts created.
- No hashes of existing artifacts were recomputed here; source candidate
  commit `338cf81…`, audit tests commit `beebacb…`; reports committed
  separately after this file.

---

## 5. Architecture decision summary

| Component | Decision | Reason / mandatory action |
|---|---|---|
| Patch series identity/order, zero fuzz, hashes | `KEEP` | solid; add cleanup on apply failure + tool version |
| Profile→config/DT/checks pipeline | `KEEP` | strong static/final/DTB/symbol pairing; complete boot payload verify (B4) |
| Shared source cache mechanics | `KEEP` | atomic publish/locks/hardlink isolation verified; add content manifest (B2) |
| Source cache integrity | `REFACTOR` | B2 mandatory; read-only perms insufficient |
| CAS layout/verification | `KEEP` core / `REFACTOR` completeness | require expected file set (B4/B3) |
| Cache keys (compile/DTB/boot) | `REFACTOR` | B3 env/packer/toolchain; include script/packer/version |
| Release gate cache | `REFACTOR` | B1/B10 content+env+inputs; atomic locked result |
| Scheduler token/slot design | `KEEP` | flock lifetime correct on process death; validate env values |
| Campaign timeout/process-group | `REFACTOR` | B6 kill process group/stop on timeout |
| Build work dir/publication | `REFACTOR` | B5 profile lock, atomic publish, retain good build |
| Disk GC | `REFACTOR` | B7 lock/grace/LRU access; source tree GC policy |
| DTS lint | `REFACTOR` | B8 no writes into tracked source tree |
| Manifest/docs | `REFACTOR` | B9 explicit DTS/diff hashes; fix stale pipeline doc |
| Test gate coverage | `REFACTOR` | K4 storage QEMU/compiled test in gate; effective-tree tests |
