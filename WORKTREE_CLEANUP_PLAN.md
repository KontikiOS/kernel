# Worktree Cleanup Plan — Final Consolidation V2

Status: **PLAN ONLY.** Nothing was removed. Removal preconditions for every
MERGED/SUPERSEDED entry: (1) history rewrite + publication per
`PUBLICATION_PLAN.md` completed under separate permission, (2) operator
approval, (3) `git -C <repo> worktree remove <path>` from a clean tree
(branch refs in the main repository are NOT deleted by worktree removal and
stay available for audit). Sizes are `du -s` working-tree estimates
(1 GiB granularity, incl. each worktree's ignored `build/`; shared objects
under the main repo `.git` are not freed).

Disk now: 93G available / 79% used (458G). Estimated reclaim after
publication cleanup: **≈110 GiB** (kernel ≈104G, userspace ≈5G, hw ≈1G).

## kernel repository (`kernel/.git`, main worktree `kernel/`)

| Worktree | Branch / HEAD | Class | Reason / precondition | ~Size |
|---|---|---|---|---|
| `kernel/` | `gpio-bringup@7a98ac5` | KEEP | main repository worktree; all other worktrees link here | 14G |
| `kernel-final/` | `integration/final-consolidation@65624f5` | KEEP → ARCHIVE after publication | frozen candidate; protected `build/*/SHA256SUMS` + boot images are the hardware-baseline evidence store | 1G |
| `kernel-final-consolidation/` | `consolidation/final-v2` | ACTIVE | this consolidation candidate | 1G |
| `kernel-build-optimization/` | `infrastructure/build-optimization@160a670` | MERGED | fast-forwarded into candidate; removable after publication | 1G |
| `kernel-device-id-cleanup-plan/` | `security/device-id-cleanup-plan@de4a806` | MERGED | cherry-picked into candidate | 1G |
| `kernel-eink-opus-audit/` | `audit/eink-architecture@8056403` | KEEP → SUPERSEDED after rewrite | integrated source; keep until rewrite so its artifacts stay auditable | 4G |
| `kernel-ft5436-independent/` | `audit/ft5436-independent@15d1ba3` | BLOCKED | ongoing investigation, excluded by operator instruction; do not touch | 2G |
| `kernel-ft5436-native/` | `fix/ft5436-native@ef11f66` | BLOCKED | same unfinished FT5436 line (superset); do not touch | 23G |
| `kernel-qa/` | detached `@586d616` | BLOCKED | untracked `HARDWARE_QA_REPORT.md` (`0ff2c0b1…`) differs from `qa-evidence/` copy (`addaf268…`); owner must reconcile first | 1G |
| `kernel-audio-bringup/` | `audio-bringup@0a705e2` | MERGED | ancestor of candidate | 3G |
| `kernel-battery-bringup/` | `battery-bringup@60b1fce` | MERGED | ancestor | 3G |
| `kernel-charger-bringup/` | `charger-bringup@691d48a` | MERGED | monitor-only integrated; active-charging files stay on branch ref | 2G |
| `kernel-dvfs-bringup/` | `dvfs-bringup@2ef8fd8` | SUPERSEDED | renumbered into base (0018) | 7G |
| `kernel-eink-audit/` | `eink-audit@6b938d1` | SUPERSEDED | renumbered into base; Opus line supersedes | 5G |
| `kernel-eink-bringup/` | `eink-bringup@20f2041` | SUPERSEDED | renumbered into base | 5G |
| `kernel-idle-bringup/` | `idle-bringup@abb77c9` | MERGED | idle-safe integrated; deep-idle DTS stays on ref | 2G |
| `kernel-integration/` | `develop@586d616` | MERGED | ancestor | 9G |
| `kernel-integration-eink/` | `kernel-integration-eink@4b5d590` | MERGED | ancestor | 16G |
| `kernel-integration-next/` | `kernel-integration-next@6343e1f` | MERGED | ancestor | 16G |
| `kernel-overnight/` | `integration/overnight-all@91ad338` | MERGED | ancestor | 30G |
| `kernel-peripherals-bringup/` | `peripherals-bringup@2c16bf9` | MERGED | ancestor | 3G |
| `kernel-qa-audit/` | `qa/framework-audit@2a3ea0f` | SUPERSEDED | base carries superset (47 > 43 QA tests) | 4G |
| `kernel-qa-framework/` | `kernel-qa-framework@9a7ca5b` | SUPERSEDED | ancestor of qa/framework-audit line | 1G |
| `kernel-storage-audit/` | `kernel-storage-audit@2b0ff2f` | MERGED | integrated; blobs identical to base | 4G |
| `kernel-storage-bringup/` | `storage-bringup@1d6785c` | MERGED | ancestor | 3G |
| `kernel-suspend-research/` | `kernel-suspend-research@2889a72` | MERGED | integrated; diag script blob-identical | 1G |
| `kernel-touchscreen-audit/` | `ts-audit@ed5d1af` | SUPERSEDED | integrated part renumbered in base; FT line excluded/BLOCKED above | 11G |
| `kernel-touchscreen-bringup/` | `touchscreen-bringup@f9d5fbc` | MERGED | ancestor; base FT implementation preserved in candidate | 3G |
| `kernel-ts-qa/` | `qa/ft5436-enxio@b521173` | SUPERSEDED | subset of ts-audit line, integrated in base | 4G |
| `kernel-wireless-bringup/` | `wireless-bringup@bbbc5bb` | MERGED | ancestor (published) | 2G |

All kernel worktrees are clean (`git status --porcelain` empty) except
`kernel-qa` (one untracked file, above). No build/test processes were
running during inventory (checked twice).

## kontikios repository (`kontikios/.git`)

| Worktree | Branch | Class | ~Size |
|---|---|---|---|
| `kontikios/` | `storage-architecture@f4dfe74` | KEEP (main repo) | 1G |
| `kontikios-final-consolidation/` | `consolidation/userspace-v2@2ad525e` | ACTIVE | 2G |
| `kontikios-integration/` | `userspace@6996fd5` | SUPERSEDED after candidate acceptance | 1G |
| `kontikios-installer/` | `installer/transactional-rootfs@4589273` | SUPERSEDED (patch-equivalent in candidate) | 1G |
| `kontikios-linux-hal/` | `kontikios-linux-hal@534f884` | SUPERSEDED (patch-equivalent) | 1G |
| `kontikios-sdk/` | `qa/arm64-offline-build@de57178` | SUPERSEDED (patch-equivalent; note worktree name vs branch mismatch is pre-existing) | 2G |
| `kontikios-wireless/` | `wireless-bringup@607f9bd` | MERGED (cherry-picked) | 1G |

## hw-discovery / edl-discovery / .github

| Worktree | Branch | Class | ~Size |
|---|---|---|---|
| `hw-discovery/` | `eink-research@41417fc` | KEEP (main repo; its branch is merged into candidate) | 1G |
| `hw-discovery-consolidation/` | `consolidation/final-v2@d198102` | ACTIVE | 1G |
| `hw-discovery-wireless/` | `wireless-research@58fe243` | MERGED | 1G |
| `edl-discovery/` | `main@ebf1528` | KEEP (candidate itself, published) | 1G |
| `.github/` | `main@bdc6447` (behind origin by 1) | KEEP (fast-forward to origin when convenient; no content risk) | small |

## Non-Git directories (not worktrees — do not `git worktree remove`)

| Path | Class | Reason | ~Size |
|---|---|---|---|
| `qa-evidence/` | KEEP | raw hardware evidence incl. `private/` (SSH client keys/hosts — never commit/publish); referenced by kernel docs (`qa-evidence/touchscreen/run5…` etc.) | 1G |
| `eink-work/` | ARCHIVE | third-party/reference material (glassine/inkwave/swtcon trees); not a KontikiOS repo worktree; keep outside Git | 5G |

## Required-before-removal checklist (per MERGED/SUPERSEDED worktree)

1. Publication rewrite done and pushed (refs remapped; see
   `PUBLICATION_PLAN.md`) — otherwise removal strands the only checkout of
   pre-rewrite SHAs cited in docs (`integration/sources.json` etc.).
2. `git status` clean in that worktree (ignored `build/` is fine).
3. Branch ref retained in main repo (default `git worktree remove` keeps
   it) until the operator approves ref retirement separately.
4. For `kernel-final/`: copy/verify `build/*/SHA256SUMS` + boot images into
   the long-term evidence store first, then reclassify ARCHIVE.
