# Branch Integration Matrix — Final Consolidation V2

Method: for each local branch, `git cherry <base> <branch>` patch-equivalence
plus blob-level comparison of every path touched by non-equivalent commits
(identical / different / branch-only). "Integrated-semantic" means the same
content reached the candidate through cherry-pick/renumbering in an earlier
integration stage; the branch itself is retained untouched as a ref.

## kernel (base `integration/final-consolidation@65624f5`)

| Branch | HEAD | Relation to base | Disposition |
|---|---|---|---|
| `main` | `3da17d0` | published ancestor | PUBLISHED-BASE (rewrite target, see plan) |
| `audio-bringup` | `0a705e2` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `gpio-bringup` | `7a98ac5` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `battery-bringup` | `60b1fce` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `peripherals-bringup` | `2c16bf9` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `wireless-bringup` | `bbbc5bb` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `storage-bringup` | `1d6785c` | ancestor (0 unique) | INTEGRATED (ancestry); dirty-direct for cleanup plan |
| `touchscreen-bringup` | `f9d5fbc` | ancestor (0 unique) | INTEGRATED (ancestry); base FT preserved in V2 |
| `develop` | `586d616` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `kernel-integration-next` | `6343e1f` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `kernel-integration-eink` | `4b5d590` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `integration/overnight-all` | `91ad338` | ancestor (0 unique) | INTEGRATED (ancestry) |
| `integration/final-consolidation` | `65624f5` | the base | INTEGRATED (base) |
| `infrastructure/build-optimization` | `160a670` | direct descendant (+4) | INTEGRATED (fast-forward; scheduler/CAS/shared-src/gate keys) |
| `audit/eink-architecture` | `8056403` | +4 on `faa3685` (base parent) | INTEGRATED (cherry-picks `fa3d5b6`, `8bd6fb9`, `5829194`, `1646d4f`; build-opt `patched_tree` kept, DeepSeek tests ported) |
| `security/device-id-cleanup-plan` | `de4a806` | +1 doc | INTEGRATED (cherry-pick `9517c86`) |
| `eink-bringup` | `20f2041` | +5 patch-ids changed by renumbering | SUPERSEDED — content integrated renumbered (0014→0015 etc.) via `kernel-integration-eink` line; superseded for E-Ink by Opus audit integration |
| `eink-audit` | `6b938d1` | +8, −2 patch-equivalents | SUPERSEDED — same renumbered integration; remaining deltas are base-newer (PMIC pins, WBF CRC equivalents in base) |
| `charger-bringup` | `691d48a` | +2 | INTEGRATED-SEMANTIC (monitor-only SMB2 = base patch 0014, `charging-monitor`); active-charging DTS/config (`charger-active.*`, 0003 patch) deliberately NOT integrated — active control is policy-forbidden; preserved on branch ref |
| `dvfs-bringup` | `2ef8fd8` | +1 | SUPERSEDED — integrated renumbered 0015→0018 in base; active DVFS remains BLOCKED |
| `idle-bringup` | `abb77c9` | +2 | INTEGRATED-SEMANTIC (retention-only idle = base `idle-safe`); deep-idle DTS (`*-idle-deep.dts`, retained cpuidle states) deliberately NOT integrated (no deep idle/suspend activation) |
| `kernel-qa-framework` | `9a7ca5b` | +3 | SUPERSEDED by `qa/framework-audit` line as integrated in base |
| `qa/framework-audit` | `2a3ea0f` | +5 | INTEGRATED-SEMANTIC — base carries the framework with audit fixes superseded (`qa_checks.py` rename, freeze fixes; base `test_qa.py` 47 tests > audit branch 43) |
| `kernel-storage-audit` | `2b0ff2f` | +3 | INTEGRATED — `aa97863` in base (`41422f3`); adversary C file and audit docs blob-identical to base (verified by rev-parse) |
| `kernel-suspend-research` | `2889a72` | +3 | INTEGRATED — fail-closed policy (`fd97fc0`), docs (`772d96a`), `suspend-diag.sh` blob-identical |
| `ts-audit` | `ed5d1af` | +11 | SUPERSEDED-PARTIAL — `b8ee16d`/`a786c59` integrated renumbered in base (`9ecf443`, `6673bdc`); later FT investigation excluded (below) |
| `qa/ft5436-enxio` | `b521173` | +7 | SUPERSEDED — subset of ts-audit line; chip-id/diag content integrated in base (`96fbf61`) |
| `audit/ft5436-independent` | `15d1ba3` | +17 | **EXCLUDED by operator instruction** — investigation ongoing; branch + worktree `kernel-ft5436-independent` untouched, nothing transferred |
| `fix/ft5436-native` | `ef11f66` | +31 (superset of independent) | **EXCLUDED** — continuation of the same unfinished FT5436 investigation; base touchscreen preserved bit-identically; integrate later, separately |

Detached HEAD: `kernel-qa` worktree at `586d616` (= `develop`) with one
untracked file (`HARDWARE_QA_REPORT.md`, hash `0ff2c0b1…`, differs from
`qa-evidence/HARDWARE_QA_REPORT.md` `addaf268…`) — BLOCKED, owner reconciles.

## kontikios / userspace (base `userspace@6996fd5`)

| Branch | HEAD | Relation | Disposition |
|---|---|---|---|
| `main` | `a6fb2bf` | published ancestor | PUBLISHED-BASE |
| `userspace` | `6996fd5` | the base | INTEGRATED (base) |
| `sdk-bootstrap` | `c6fd69b` | 8 patch-equivalents (−) | INTEGRATED-SEMANTIC (in base) |
| `qa/arm64-offline-build` | `de57178` | 11 equivalents (−) | INTEGRATED-SEMANTIC (in base) |
| `kontikios-linux-hal` | `534f884` | 12 equivalents (−) | INTEGRATED-SEMANTIC (in base) |
| `installer/transactional-rootfs` | `4589273` | 9 equivalents (−) | INTEGRATED-SEMANTIC (in base) |
| `storage-architecture` | `f4dfe74` | 5 equivalents (−) | INTEGRATED-SEMANTIC (in base) |
| `wireless-bringup` | `607f9bd` | +2 (docs + configs, branch-only files) | INTEGRATED (cherry-picks `f566c76`, `2ad525e`; README resolved) |

## hw-discovery (base `main@6429488`)

| Branch | HEAD | Relation | Disposition |
|---|---|---|---|
| `main` | `6429488` | published base | PUBLISHED-BASE |
| `eink-research` | `41417fc` | +7, disjoint files | INTEGRATED (merge `0870776`) |
| `wireless-research` | `58fe243` | +1, disjoint files | INTEGRATED (merge `d198102`) |

## edl-discovery / .github

| Repo | Ref | Disposition |
|---|---|---|
| `edl-discovery` | `main@ebf1528` (= origin) | candidate unchanged; 27 tests OK |
| `.github` | `origin/main@07864ea` | candidate already published; local `main@bdc6447` is its parent — no action |

## Semantic conflicts found and resolved

1. **E-Ink patch numbering**: base renumbered the eink-audit patches
   (0014/0015/0016 → 0015/0016/0017); Opus `99a057a` edits 0015 in its own
   numbering, which maps to the same filename in base — cherry-pick was
   clean and reproduces the opus-audit image `be810f51…` bit-identically.
2. **`testenv.patched_tree` duplication**: build-optimization and DeepSeek
   `8056403` implement the same per-patch-set semantics. Kept the
   cache-backed build-opt implementation; ported DeepSeek's two
   `test_dtb.py` regression tests (union-fails, tree scoping/reuse).
3. **FT5436 native diagnostics vs base touchscreen**: native patches were
   written against bc19 reset-error changes and a restructured
   `touchscreen` feature. Per operator instruction the whole line is
   excluded from V2; base touchscreen bits are unchanged (hash-proven).
4. **Userspace/hw README conflicts** (wireless sections vs storage/display
   sections): resolved by keeping both listings; no content lost.
5. **QA module rename** (`checks.py` → `qa_checks.py` in base freeze):
   audit-branch files differ by name only for the moved module; base
   supersedes (more tests, same checks).
