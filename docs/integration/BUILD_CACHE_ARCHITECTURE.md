# Build Cache Architecture (shared src, ccache, CAS, scheduler)

Status: `VERIFIED_OFFLINE`. All machine measurements are in
`BUILD_PERFORMANCE_REPORT.md`; disk state in `ARTIFACT_INVENTORY.md` /
`DISK_CLEANUP_REPORT.md`. Cache location defaults to
`/tmp/opencode/kontikios-build-cache` (SSD, shared by every worktree on this
machine); override with `KONTIKI_BUILD_CACHE`.

Principle: **a cache hit is an accelerator, never a pass.** Every restored
artifact still goes through lint, final-config, vmlinux-symbols, DTB,
DT-config-pairing and boot-image checks (`checks.py` unchanged), and a
`BLOCKED` profile still fails at lint before any lookup.

## Layers and keys

1. **Shared immutable source** (`cache.shared_src`, key `src/<sha256>`):
   `{linux tarball sha256, ordered [(patch file, sha256)…]}`. One read-only
   tree per exact patch set — mutually exclusive groups (e.g. `touchscreen`
   vs `touchscreen-legacy`) get distinct trees, never a merged superset.
   Publication is tmp-dir + atomic rename under a per-key `flock`; an
   interrupted creator leaves only `.tmp-*` dirs. The marker (v3) records a
   deterministic `tree_sha256` over paths, modes, symlinks and file contents;
   `_marker_ok`/`shared_src`/`pristine_src` recompute it on every hit and
   `cache verify` checks every source tree + CAS entry. Mismatch/corruption is
   a miss, rebuilt under the per-key lock; `_chmod_ro` fails loudly if any
   path cannot be made read-only, and recursive forced removal handles
   read-only directories top-down. Per-profile `O=` dirs stay separate.
   Disable: `KONTIKI_NO_SHARED_SRC=1`; full cache bypass: `KONTIKI_NO_CACHE=1`
   (per-profile extract, keyed by tarball + ordered patch hashes).
2. **ccache** (opt-in: `KONTIKI_CCACHE=1`): fronting the pinned clang via
   `make CC="ccache clang"` (command-line var — the kernel Makefile would
   override an env `CC`). `CCACHE_DIR=<cache>/ccache`,
   `CCACHE_MAXSIZE=20G` default, `CCACHE_SLOPPINESS=` empty (no unsafe
   sloppiness). Binary found on PATH, else `<cache>/ccache-bin/ccache`
   (documented fallback install: `sudo pacman -S ccache` on this Arch host).
   Stats: `kbuild.py cache stats`.
   **Measured reality (default off):** neighbour-profile hit rate ≈ 0 —
   ccache's key includes `autoconf.h` content (changes with any config delta)
   and per-patch-set srctree absolute paths (kbuild realpaths them, so symlink
   normalisation does not work — verified empirically), while cold builds pay
   miss overhead (+~15% on `peripherals`). Exact repeats are already ~5 s via
   the CAS below, so ccache stays available but off by default.
3. **Compile CAS** (`artifacts/image/<key>`): canonical-JSON sha256 over
   `{src_key, final .config sha256, initramfs sha256, toolchain bin hashes
   (required tools + clang/ld.lld + libclang-cpp/libLLVM headers/resources),
   toolchain versions, host-tool versions, reproducible-build pins,
   sanitized effective environment allowlist (KCFLAGS/KBUILD_CFLAGS/LDFLAGS/
   TZ/LC_ALL/KBUILD_BUILD_*/…), resolved CC string, build-code hashes
   (build.py/checks.py/kconfig.py/patchset.py/inputs.py), flags
   ARCH=arm64/LLVM=1}`. The environment passed to `make` is an explicit
   allowlist (`make_env`), never arbitrary inherited env. Stores `Image`,
   `vmlinux`, `usr/initramfs_inc_data`, built `scripts/dtc/dtc`. DT and
   cmdline remain absent ⇒ DT-only/cmdline-only profiles are hits. The final
   `.config` (post-`olddefconfig`) is used, never fragments — different
   fragments can resolve to the same effective config and vice versa.
4. **DTB CAS** (`artifacts/dtb/<key>`): `{preprocessed DTS sha256, dtc binary
   sha256, dtc flags, build-code hashes}` → `board.dtb`.
5. **Boot CAS** (`artifacts/boot/<key>`): `{Image.gz sha256, DTB sha256,
   cmdline, stock-geometry sha256, packer-code hashes}` → packed boot image
   bytes. The `boot_image` check always runs on the returned bytes, including
   full legacy-v0 payload equality against `Image.gz`+DTB.

Entries are verified by sha256 on lookup (`sha256.json` sidecar fully
checked); a partial/corrupt entry is a miss. Stores are tmp+rename under a
per-key lock, restores take a shared lock and refresh `.access` mtime for
LRU; concurrent publication cannot tear an entry. The manifest records every
key and hit/miss under `cache`, plus `phase_seconds`, so an audit can tell a
restored artifact from a compiled one. Bit-identical reproduction is a tested
acceptance criterion (see regression tests and the benchmark campaign):
`peripherals` must rebuild to `Image df197a36…`, `experimental-battery` to
`f4de47ba…`.

Independent clean build (bypasses everything): `KONTIKI_NO_CACHE=1` —
per-profile extract, plain clang, no CAS, no shared src.

## Scheduler (`sched.py`)

Global budget lives in kbuild now, not in `/tmp/opencode/*/run.sh` wrappers:
max 2 concurrent builds (`KONTIKI_BUILD_SLOTS`), thread tokens
`KONTIKI_BUILD_THREADS` (default: measured optimum, see report) handed out
per build task — a batch wrapper no longer holds a slot across profiles.
Tokens/slots are `flock` fds: process death releases them (no leaks), the
wait is bounded (`KONTIKI_BUILD_WAIT_SEC`, default 3600) and the waited time
is written to `build.log` and the manifest. `testenv.py`'s dtc build runs
under the same budget (previously `-j8` unbounded). Raw `-j` scaling can
still be measured with `KONTIKI_NO_SCHED=1`.

Knobs: `KONTIKI_MIN_FREE_GB` (default 15) — builds refuse to start below
this free-space floor instead of filling the SSD. `KONTIKI_SCHED_DIR`
(state dir, default `/tmp/opencode/kontikios-build-sched`).

## Release gate & campaigns

`kbuild.py release PROFILE` runs the full offline gate only when its gate key
(gate-key v3: git HEAD + `git diff --binary` plus SHA-256 of every non-ignored
working-tree file/symlink under the repo excluding only `.git`, `build`,
`artifacts`, `qa-evidence`, `__pycache__`, `.venv` — works outside git too;
plus Python version/executable and resolved pinned-input identity: Linux
tarball, stock geometry, qemu-user, initramfs hashes, toolchain versions/bin
hashes and host-tool versions) has no recorded pass. A passing record is
written via tmp+`os.replace` under a lock; any failing run removes the pass
record; identical-input reuse reuses only the exact key. Profile-specific
checks are inside `build()` and always run, and `kbuild.py verify PROFILE`
re-checks manifest profile/features, required outputs/hashes, `SHA256SUMS`,
final config/DT policies/cross-checks, symbols, initramfs equality and full
boot payload. `kbuild.py campaign P1 P2 …` runs the gate once, then builds
each profile as a separate slot-holding subprocess in its own process group
with a per-profile timeout (`KONTIKI_PROFILE_TIMEOUT_SEC`, default 1800);
on timeout the whole group is SIGTERM/SIGKILLed and reaped, the campaign
stops, and a unique atomic `build/campaign-<stamp>-<rand>.json` summary
records per-profile rc/seconds/sha256/cache.

## Disk management (`kbuild.py cache …`)

- `cache stats` — shared-src trees, CAS entries (size, age), free space,
  ccache counters.
- `cache verify` — sha256-checks every CAS entry and recomputes the full-tree
  digest for every source/pristine tree; read-only, exits nonzero on corruption.
- `cache gc [--dry-run]` — opt-in: removes orphan `.tmp-*` leftovers older than
  `KONTIKI_CACHE_TMP_GRACE_SEC` (default 300 s) while skipping entries whose
  per-key lock is held, then lock-aware least-recently-used CAS eviction
  (`.access` mtime) above `KONTIKI_CACHE_MAX_GB` (default 30 GiB), deleting
  via rename+trash. It only ever touches the cache root — never build trees,
  evidence, or git. ccache evicts itself by `CCACHE_MAXSIZE`.

## Future remote workers

Keys are environment- and path-independent by design (absolute build paths
never enter a key), so a second machine (e.g. the i5-13400F host over SSH)
can later share or rebuild entries — but no remote/distcc machinery is
implemented now, per scope.

## Relation to the E-Ink audit fix (`8056403`, audit/eink-architecture)

DeepSeek's `patched_tree(groups)` in `kernel-eink-opus-audit` independently
arrived at the same core semantics (per-patch-set trees; the all-groups
superset cannot represent mutually exclusive touchscreen chains — a union of
`diag-touchscreen-stockseq` ∪ `diag-touchscreen-l11-stockseq` fails to apply,
now pinned by regression tests on both branches). This branch integrates
those semantics without touching that worktree:

| Aspect | Audit branch (`8056403`) | This branch |
|---|---|---|
| Tree identity | sha256[:16] of `file:sha256` lines; **no tarball identity** — a linux pin bump would silently reuse stale trees | full sha256 over `{tarball sha, ordered patch hashes}` + verified marker JSON |
| Publication | in-place under per-repo `_lock`; interrupted builds leave partial trees without `.patched` (rebuilt next time) | tmp-dir + atomic rename under per-key lock; partial trees never visible |
| Isolation | hardlink copy from a **writable** pristine — relies on GNU patch's rename semantics; any in-place writer would corrupt pristine + siblings | hardlink copy from a **read-only** master (`444/555`): patch rename still works, accidental in-place writes fail loudly; patched files verified to have fresh inodes in tests |
| Scheduling | `dtc()` still `-j$(cpu_count)` unbounded | `dtc()` under the global scheduler budget (required integration change for that branch) |
| Scope | test trees only (`testenv`) | same trees serve build **and** tests (one implementation) |

Required integration changes when the branches eventually merge (no merge
performed here): (1) keep the `test_dtb.py` caller change — identical on both
branches (`patched_tree(plan.patch_groups)`), merges cleanly; (2) drop the
audit branch's per-repo `patched_tree` in favour of `cache.shared_src`, or
keep it as the `KONTIKI_NO_CACHE=1` fallback (this branch's fallback has the
same shape, keyed by the full tarball+patch hash); (3) port the regression
tests — this branch carries equivalents in `tools/kbuild/test_build_cache.py`
(`test_diag_stockseq_trees_are_scoped`, `test_hardlink_isolation_pristine_untouched`,
`test_union_of_exclusive_chains_fails_to_apply`), deliberately not duplicating
the `test_dtb.py` hunks to avoid merge conflicts; (4) route that branch's
`dtc()` through `sched.acquire`.

## Failure semantics

| Failure | Behaviour |
|---|---|
| Killed during src creation | `.tmp-*` leftovers only; next caller rebuilds under lock |
| Killed during CAS store | entry invisible (tmp) or previous verified entry kept |
| Corrupt CAS blob | lookup miss → recompile, store replaces entry |
| Slot holder dies | OS releases `flock`s; next build proceeds |
| Wait > timeout | `SchedError`, build refuses (no infinite wait) |
| Disk < floor | controlled refusal before touching the tree |
| Toolchain binary patched (same version) | bin hashes change every key → all misses |
