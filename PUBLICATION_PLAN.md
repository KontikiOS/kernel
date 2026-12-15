# Publication Plan — Final Consolidation V2

Status: **PLAN ONLY — nothing executed.** No rewrite, no force-push, no
push. Execution requires the operator's separate explicit permission
(steps marked ◆). This plan operationalizes
`docs/security/DEVICE_ID_CLEANUP_PLAN.md` (integrated at `9517c86`) for the
V2 candidate set and adds the other repositories.

## 1. Candidates and unpublished history

| Repo | Candidate | Ahead of `origin/main` | Identifier audit result |
|---|---|---|---|
| `kernel` | `consolidation/final-v2@9517c86` (+ report commit) | 81 commits; **61 dependent** on dirty-direct commits (62/82 after the report commit — recompute at freeze) | serial present in pre-`faa3685` history blobs; HEAD tree already redacted/operator-supplied |
| `kontikios` | `consolidation/userspace-v2@2ad525e` | 27 commits | clean (operator scan of unpublished history, plan §1; re-verified patterns at execution) |
| `hw-discovery` | `consolidation/final-v2@d198102` | 10 commits (8 already on origin branches + 2 merges) | clean (same operator scan) |
| `edl-discovery` | `main@ebf1528` | 0 | already published |
| `.github` | `origin/main@07864ea` | 0 (local behind by 1) | already published |

## 2. Audit findings (kernel history — from the cleanup plan, re-verified)

- Per-device ADB/fastboot serial (8 hex digits, upper/lower/`0x` forms) and
  the same value as the eMMC CID serial segment occur in **history blobs**
  of dirty-direct commits `a808a8a`, `3822c85`, `1d6785c`, `0cb902b`,
  `059aa7f`, `9a7ca5b`, `3903fe3`, `2a3ea0f` (29 occurrences, 19 paths:
  milestone docs M4/M5/M6, `tools/qa/*`, QA examples/fixtures/runbook).
- No occurrence in any commit message; decimal encoding absent.
- HEAD tree of the candidate is clean: `faa3685` redacted milestone docs and
  moved QA to operator-supplied `expected_serial` (env/local config);
  fixtures use synthetic values. (Literal-value absence at HEAD was
  established by the operator audit; the exact strings stay operator-held
  and are never committed.)
- Negative results (searched, absent): WiFi/BT MACs, IMEI/ICCID/IMSI,
  `ro.serialno`/`androidboot.serialno`, Android IDs, device UUIDs.
  Public model/batch characteristics (eMMC manufacturer/OEM/product/rev,
  SoC/model strings, stock build number, USB VID:PID, project NCM IP)
  are kept.
- Independent re-check in V2: credential-pattern scan (private keys, cloud
  tokens, `password=`) over all five candidate HEAD trees — zero hits.
- Hash references a rewrite will break (fix in phase 2, §3 step 8):
  `integration/sources.json` (20 dependent commits), `EINK_INDEPENDENT_AUDIT.md`
  (`2b9fa59`), `tools/qa/QA_FRAMEWORK_AUDIT.md` (`9a7ca5b`, `0cb902b`, `059aa7f`),
  short refs in `INTEGRATION_MANIFEST.md`, `SUBSYSTEM_STATUS.md`,
  `STORAGE_SAFETY_AUDIT.md`, `docs/milestones/M5-emmc-ro.md`.

## 3. Exact sequence — kernel (mirror-clone rewrite)

Preconditions: V2 candidates frozen; FT5436 investigation owners frozen/
coordinated (their refs are preserved by the backup step and they rebase
onto rewritten refs afterwards); separate permission obtained ◆.

1. Record all local ref tips + candidate HEADs (SHA-256 manifest in the
   mirror workspace, never committed).
2. `git clone --mirror /home/pestix/code/KontikiOS/kernel/.git
   /tmp/opencode/kernel-cleanup-mirror` (SSD). Never rewrite in the live
   repo or any worktree.
3. In the mirror: create `refs/backup/pre-cleanup/<branch>` for every
   affected ref (list in cleanup plan §2, re-measured at freeze, plus
   `consolidation/final-v2` and the detached `develop` tip); `git bundle`
   all refs with SHA-256 recorded; abort if any backup ref ≠ recorded tip.
4. Install `git filter-repo` into a venv inside the mirror workspace
   (not present on this host); record its version.
5. Build replace-text rules **only** from operator-held literals
   (upper-case serial, lower-case serial, `0x<lower>` form, full CID,
   CID-segment masking regex per plan §3). Rules file stays in the mirror
   workspace, never committed. Replacement policy per file class:
   milestone docs → `<device-serial-redacted>` (CID segment → `XXXXXXXX`,
   length preserved); QA code already operator-supplied at HEAD (nothing
   to do); fixtures → `MOCK-SERIAL` (already synthetic at HEAD).
6. ◆ Run filter-repo with `--replace-text` restricted to the affected refs
   (+ candidate), preserving merge topology. Review pruned-commit list.
7. Verify in the mirror: zero identifier-pattern hits over every rewritten
   ref; per-ref old-vs-new tree diffs touch only plan §1 files; parent-count
   graph shape unchanged; offline gate on rewritten candidate =
   239 tests, 0 failed, 0 skipped (same command as V2 validation); spot
   rebuild `integrated` → hashes must remain `28f1c109…`/`7a4893e4…`
   (rewrite changes commit ids, not trees).
8. Phase 2 fixup commits (one per affected integration ref, on rewritten
   tips): regenerate `integration/sources.json` from new tips; remap
   full/short hash references in `INTEGRATION_MANIFEST.md`,
   `SUBSYSTEM_STATUS.md`, `STORAGE_SAFETY_AUDIT.md`,
   `EINK_INDEPENDENT_AUDIT.md`, `tools/qa/QA_FRAMEWORK_AUDIT.md` via the
   exported commit-map (~62 rows expected for the candidate line).
9. `git push --dry-run` from the mirror; record create vs non-fast-forward
   per ref. Expected: never-published refs = creates; rewritten
   `gpio-bringup` and `storage-bringup` (already on origin) = force needed;
   `consolidation/final-v2 → main` = force-with-lease (origin/main exists).
10. ◆ Separate explicit permissions, each its own decision: (a) force-push
    the rewritten already-published refs with `--force-with-lease`;
    (b) push rewritten candidate as `main` with `--force-with-lease`;
    (c) `develop` remains protected until its owner approves.
11. ◆ Push from the mirror; verify every remote SHA via `ls-remote`;
    publish the old→new mapping table (operator-held until this point).
12. Coordinated with worktree owners: refresh the live repo refs from the
    mirror, then retire worktrees per `WORKTREE_CLEANUP_PLAN.md`.
    Rollback at any time before step 11: delete the mirror — the live
    repository was never modified.

## 4. Exact sequence — kontikios / hw-discovery (no rewrite expected)

1. Re-run the identifier pattern scan over unpublished commits
   (`origin/main..<candidate>` blobs) in a mirror clone; expect zero hits
   (operator audit §2). If anything hits, stop and extend §3 procedure to
   that repo before pushing.
2. `git push origin consolidation/userspace-v2` /
   `git push origin consolidation/final-v2` (new branches; fast-forward
   safe). ◆ permission required.
3. ◆ Promote to `main`: kontikios `main` fast-forwards to the candidate
   (candidate is linear descendant of `userspace`, which sits on
   `origin/main` ancestry); hw-discovery `main` fast-forwards to the merge
   candidate. Verify with `ls-remote`; retire merged worktrees per plan.

## 5. edl-discovery / .github

Already published (`origin/main` = candidate). Optional tidy: fast-forward
local `.github/main` to `origin/main@07864ea` (1 commit, no risk). Nothing
else required.

## 6. Explicit non-goals for V2

No rewrite executed, no push, no force-push, no ref deletion, no worktree
removal, no device access. Exact identifier strings never enter any
committed file, this plan included.
