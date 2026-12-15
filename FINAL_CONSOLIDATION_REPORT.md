# KontikiOS — Final Consolidation V2 Report

Date: 2026-12-15. Scope: consolidate all live development branches of every
repository into one candidate per repository, ready (after the history
rewrite in `PUBLICATION_PLAN.md`) for publication to `main`. No push, no
merge to `main`, no device access, no other agent's worktree modified.

Companion documents: `BRANCH_INTEGRATION_MATRIX.md` (per-branch disposition),
`WORKTREE_CLEANUP_PLAN.md` (per-worktree classification; nothing deleted),
`PUBLICATION_PLAN.md` (audit + exact publication sequence; not executed),
`docs/integration/SUBSYSTEM_STATUS.md` (updated subsystem evidence).

## 1. Consolidation candidates (exact HEADs)

| Repository | Candidate branch | HEAD | Base |
|---|---|---|---|
| `kernel` | `consolidation/final-v2` (worktree `kernel-final-consolidation`) | `9517c86` + this report commit | `integration/final-consolidation@65624f5` |
| `kontikios` (userspace) | `consolidation/userspace-v2` (worktree `kontikios-final-consolidation`) | `2ad525e` | `userspace@6996fd5` |
| `hw-discovery` | `consolidation/final-v2` (worktree `hw-discovery-consolidation`) | `d198102` | `main@6429488` |
| `edl-discovery` | `main` (unchanged, already on origin) | `ebf1528` | — |
| `.github` | `origin/main` (already published; local `main@bdc6447` is its parent) | `07864ea` | — |

Kernel candidate composition (9 code/document commits on the frozen base):

1. Fast-forward to `infrastructure/build-optimization@160a670` (scheduler,
   shared immutable src, artifact CAS, gate keys, patched-tree testenv,
   regression tests, performance/inventory reports).
2. Cherry-pick Opus E-Ink audit `audit/eink-architecture@8056403`:
   `99a057a` (K2 325x1423 wire mode, MD0 after rails-up, rails-off by ENABLE
   read-back) → `fa3d5b6`; `2142ceb` (`/eink-timings` factory template +
   cross-check tools) → `8bd6fb9`; `22fd363` (architecture/electrical-safety
   audits) → `5829194`; `8056403` (per-profile patch trees in DTB tests) →
   `1646d4f` with the build-optimization `testenv.patched_tree` kept (same
   semantics, cache-backed) and DeepSeek's two `test_dtb.py` regression
   tests ported verbatim.
3. Cherry-pick `security/device-id-cleanup-plan@de4a806` → `9517c86`
   (device-identifier cleanup plan; prerequisite for publication).

Userspace candidate: cherry-picks of the only non-equivalent branch,
`wireless-bringup` (`3aa6894` wireless docs → `f566c76`, README conflict
resolved keeping both storage and wireless sections; `607f9bd` Debian 13
wireless configs → `2ad525e`). All other userspace branches were already
patch-equivalent in `userspace@6996fd5` (`git cherry` minus counts:
installer 9, linux-hal 12, qa/arm64 11, sdk-bootstrap 8, storage 5).

HW candidate: merges of `eink-research@41417fc` (`0870776`) and
`wireless-research@58fe243` (`d198102`, README conflict resolved keeping
both tool listings). No other hw branches exist.

## 2. FT5436 decision (operator instruction, mid-task)

The FT5436 investigation is **not finished**. By explicit operator
instruction, branch `audit/ft5436-independent` and worktree
`kernel-ft5436-independent` were excluded from this consolidation: no
commits transferred, branch and worktree untouched. The same applies to
its continuation line `fix/ft5436-native@ef11f66` (worktree
`kernel-ft5436-native`), which is a superset descendant of the independent
line: its diagnostics (QUP snapshot, line samples, default-address, sense,
frames, power-reset) were prepared during this task and then **fully
reverted before any commit**; the working tree is identical to the
pre-FT-integration state. The touchscreen implementation is exactly the
frozen base `65624f5` one — proven bit-identically below
(`experimental-touchscreen` and `diag-touchscreen` rebuild hashes match
the frozen `kernel-final` manifests). The completed E-Ink Opus audit
(`8056403`) is unaffected by this exclusion and is integrated (§1).

Result: an unfinished FT5436 investigation does not block consolidation.
Its results remain on their own branches/worktrees for a separate,
later integration once the ENXIO root cause is resolved.

## 3. Validation actually executed

### Kernel (`kernel-final-consolidation`, tier full, optimized infra)

- Offline gate: **239 tests, 0 failed, 0 skipped**
  (`tools/run_offline_tests.py --tier full`; also re-run inside
  `kbuild.py release integrated`). Includes negative safety controls,
  CAS/gate invalidation tests (`test_build_cache.py`), DeepSeek's
  patch-tree scoping tests, storage guard, E-Ink rail/HV policy, charging
  monitor-only, DVFS read-only, suspend forbidden checks.
- Release builds (scheduler budget 6 tokens / ≤2 builds, CAS active):

| Profile | Image sha256 | Boot sha256 | vs frozen `65624f5` (`kernel-final/build/*/SHA256SUMS`) |
|---|---|---|---|
| `integrated` | `28f1c109…` | `7a4893e4…` | **identical** |
| `peripherals` | `df197a36…` | `670810d3…` | **identical** |
| `experimental-touchscreen` | `68ce3b25…` | `dc61187f…` | **identical** (base FT preserved) |
| `diag-touchscreen` | `a2f9d844…` | `17022eb5…` | **identical** |
| `eink-probe` | `df197a36…` | `3bbb2889…` | **identical** (bus-only; Opus panel patch not in set) |
| `experimental-eink` | `4431e7ca…` | `be810f51…` | **new by design** (Opus `99a057a`/`2142ceb`); boot `be810f51…` is bit-identical to the `kernel-eink-opus-audit` artifact |

Frozen hardware baselines were not touched: old integrated baseline
`2059c73d…` remains the only `VERIFIED_DEVICE` combined image; the
`7a4893e4…` storage-hardened image still needs its hardware regression
(`VERIFIED_OFFLINE`). All 18 frozen `SHA256SUMS` in `kernel-final/build`
were re-verified during cleanup and not modified by this task.

### Userspace (`kontikios-final-consolidation`)

- `cargo fmt --all -- --check`: clean. `cargo clippy --workspace
  --all-targets`: clean. `cargo test --workspace`: **155 passed, 0 failed**
  (rustup toolchain 1.100.1; first run under Arch rustc 1.100.1 also green).
- ARM64 reproducibility (`scripts/check-arm64-repro.sh`, two independent
  builds, path-remapped): identical hashes —
  `kon-shell 772131db…`, `kon-settings 0576a908…`.

### hw-discovery / edl-discovery / .github

- hw-discovery consolidation: `tools/discovery`, `tools/root`,
  `tools/display` (Python) and `tools/wireless` suites OK; Rust display
  crate: 8 tests passed (`cargo test --manifest-path tools/display`).
- edl-discovery: 27 tests OK (`tools/recovery`, `test_*.py`).
- `.github`: candidate is already-published `origin/main@07864ea`; local
  `main@bdc6447` is its parent (license commit included upstream).
  Nothing to validate beyond the org-profile content itself.

### Not executed / skipped

- No device/boot tests (offline task; `VERIFIED_DEVICE` claims unchanged
  from base evidence). No skipped tests in any executed suite.
- Pair `-j3+-j3` scheduler behaviour remains extrapolated from measured
  solo/pair rows (carry-over from build-optimization report).

## 4. Safety invariants preserved (checked, not weakened)

- Storage guard: fail-closed RO guard patches/configs unchanged; gate
  tests for CMD44/CMD6/mrq layer pass; `integrated` image bit-identical.
- E-Ink HV policy: HV cmdline still policy-forbidden; Opus changes keep
  MD0-after-rails-up and ENABLE-read-back rails-off semantics; no profile
  gains a hardware-verified display claim (status remains OFFLINE).
- Charging: SMB2 monitor-only only; `..._ACTIVE_EXPERIMENTAL` remains
  policy-forbidden in every profile (gate test passes); the charger
  branch's active-charging files were not integrated.
- DVFS: read-only diagnostic only; active scaling remains BLOCKED and
  policy-forbidden.
- Suspend: `CONFIG_SUSPEND`/`HIBERNATION`/`PM_AUTOSLEEP` forbidden in all
  profiles (gate test `test_no_profile_resolves_with_system_suspend`
  passes); deep-idle DTS from idle-bringup not integrated.
- Reproducibility: CAS keys cover final `.config`, initramfs, toolchain
  binary hashes, source keys; `KONTIKI_NO_CACHE=1` remains an independent
  clean build; release gate reuse is key-bound (validated in
  `test_build_cache.py`).

## 5. Remaining blockers (exact)

1. **History rewrite before any publication** — kernel candidate history
   still contains the per-device serial in pre-`faa3685` blobs (the HEAD
   tree is already redacted/operator-supplied). Execute
   `PUBLICATION_PLAN.md` (based on `docs/security/DEVICE_ID_CLEANUP_PLAN.md`)
   only under separate explicit permission. Nothing has been rewritten.
2. **FT5436 ENXIO root cause unresolved** — investigation continues on
   `audit/ft5436-independent` / `fix/ft5436-native` outside this
   consolidation; touchscreen stays OFFLINE, not in `integrated`.
3. **Hardware regression pending** for `integrated@7a4893e4…` and for the
   Opus `experimental-eink@be810f51…` image (both `VERIFIED_OFFLINE` here).
4. **Worktree retirement** — see `WORKTREE_CLEANUP_PLAN.md`; no removal
   performed. `kernel-qa` (detached HEAD) holds an untracked
   `HARDWARE_QA_REPORT.md` whose hash differs from the
   `qa-evidence/HARDWARE_QA_REPORT.md` copy — owner must reconcile before
   that worktree can be retired.
5. Optional carry-overs: system-wide `ccache` install needs the operator
   sudo password (binary already functional from the build cache);
   `qa-evidence/private/` and `eink-work/` are outside Git and must stay
   out of any publication.

## 6. Evidence labels for this consolidation

- Kernel candidate integration + gate + builds: `VERIFIED_OFFLINE`.
- Userspace candidate tests/repro: `VERIFIED_OFFLINE`.
- hw/edl candidates: `VERIFIED_OFFLINE`.
- Device claims: unchanged from base (`VERIFIED_DEVICE` only where the
  frozen evidence already had it). Nothing here is `VERIFIED_DEVICE`.
