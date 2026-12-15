# Device-identifier cleanup plan for unpublished kernel history

Status: **PLAN ONLY.** No history has been rewritten, no ref in the
existing repository has been changed, and nothing in this document is
approved for execution yet. Execution is gated on (a) completion of the
current consolidation work by the active agents and (b) a separate
explicit permission for the rewrite and the subsequent push.

This committed copy is intentionally redacted: it contains no actual
per-device identifier values. The exact strings to be replaced must be
supplied by the operator at execution time from the local (uncommitted)
sync report / operator runbook and must never be committed.

## 1. What was found

Audit scope: every Git object reachable from local kernel branches but
not from any remote branch (snapshot 2026-12-15 08:51 +01:00, 935 objects,
421 blobs), including commit messages of unpublished commits.

### Per-device identifiers — must be removed from published history

| Identifier | Variants present | Where |
|---|---|---|
| ADB/fastboot USB serial of the physical unit (8 hex digits) | upper-case bare form; lower-case `0x`-prefixed form (same numeric value as the eMMC serial) | milestone docs, QA framework code/defaults, QA examples, QA fixtures, QA runbook |
| eMMC CID serial segment (the same value embedded in the 32-hex-digit CID; hex characters 21–28 of the CID string) | as part of the full CID string | `docs/milestones/M5-emmc-ro.md` |
| Full eMMC CID string (unique only because it embeds the serial segment) | one occurrence | same file |

29 occurrences of the serial value across new blobs, in 19 distinct paths:

- `docs/milestones/M4-gpio.md`, `docs/milestones/M5-emmc-ro.md`,
  `docs/milestones/M6-peripherals.md`
- `tools/qa/FIRST_USE_RUNBOOK.md`, `tools/qa/README.md`,
  `tools/qa/qa.py`, `tools/qa/transports.py`, `tools/qa/test_qa.py`,
  `tools/qa/examples/plan-integrated.json`
- `tools/qa/fixtures/*/meta.json` (10 fixture directories)

No occurrence was found in any commit message. The decimal encoding of
the serial value does not occur.

### Public model/SoC/batch characteristics — keep

- eMMC manufacturer ID, OEM ID, product name, hardware/firmware revision
  and production-date batch fields (other CID segments, CSD and EXT_CSD
  capability fields): identical for every unit of the same chip batch.
- Product/model strings, SoC name, stock Android build number, USB
  VID:PID values: public model characteristics.
- The project USB-NCM gadget IP documented throughout the tree: a fixed
  project configuration address, already present on `origin/main`.
- Operator-host items such as the USB port path in examples: host-side
  configuration, not device identity (still better supplied via local
  config, see §3).

### Negative results (searched, absent in new objects)

WiFi/Bluetooth MAC addresses, IMEI/ICCID/IMSI values, `ro.serialno` /
`androidboot.serialno` values, Android ID values, device UUIDs, home
directory paths. The same serial scan over the unpublished history of
`hw-discovery` and `kontikios` is clean on every branch.

## 2. Affected refs and dependent commits

Commits that directly introduce the identifier ("dirty-direct",
`git log -G` evidence, snapshot 2026-12-15):

| Commit | Subject (short) |
|---|---|
| a808a8a | m4(gpio): verify TLMM/SW_LID/NCM reattach on device |
| 3822c85 | m6(peripherals): verify frontlight, buttons, power LED on device |
| 1d6785c | docs(storage): record physical device RO eMMC verification results |
| 0cb902b | qa: add hardware QA orchestrator core |
| 059aa7f | qa: add mock transports, offline fixtures and scenario tests |
| 9a7ca5b | qa: document framework and add example plan/campaign |
| 3903fe3 | qa: integrate QA framework; fix profile_info and policy parsing |
| 2a3ea0f | qa(audit): add framework audit report and first-use runbook |

A commit is *dependent* if it is a descendant of (or equal to) any
dirty-direct commit. 82 of 87 unpublished commits are dependent; every
dependent commit will receive a new SHA in a rewrite, so the
old→new mapping table will have ~82 rows.

Affected local refs (tip tree or history contains the identifier;
dependent/unpublished counts at snapshot):

| Ref | Dirty ancestors | Dependent / unpublished |
|---|---|---|
| battery-bringup | a808a8a | 4/8 |
| charger-bringup | a808a8a | 5/9 |
| develop | a808a8a, 3822c85, 1d6785c | 25/30 |
| dvfs-bringup | a808a8a, 3822c85, 1d6785c | 27/32 |
| eink-audit | a808a8a, 3822c85, 1d6785c | 35/40 |
| eink-bringup | a808a8a, 3822c85, 1d6785c | 30/35 |
| gpio-bringup | a808a8a | 2/6 |
| idle-bringup | a808a8a, 3822c85, 1d6785c | 19/24 |
| integration/final-consolidation | a808a8a, 3822c85, 1d6785c, 3903fe3 | 48/53 |
| integration/overnight-all | a808a8a, 3822c85, 1d6785c | 41/46 |
| kernel-integration-eink | a808a8a, 3822c85, 1d6785c | 27/32 |
| kernel-integration-next | a808a8a, 3822c85, 1d6785c | 26/31 |
| kernel-qa-framework | a808a8a, 3822c85, 1d6785c, 0cb902b, 059aa7f, 9a7ca5b | 30/35 |
| kernel-storage-audit | a808a8a, 3822c85, 1d6785c | 30/35 |
| kernel-suspend-research | a808a8a, 3822c85, 1d6785c | 30/35 |
| peripherals-bringup | a808a8a, 3822c85 | 5/9 |
| qa/framework-audit | a808a8a, 3822c85, 1d6785c, 0cb902b, 059aa7f, 9a7ca5b, 2a3ea0f | 32/37 |
| qa/ft5436-enxio | a808a8a, 3822c85, 1d6785c | 33/38 |
| storage-bringup | 1d6785c | 1/1 |
| touchscreen-bringup | a808a8a | 5/9 |
| ts-audit | a808a8a, 3822c85, 1d6785c | 34/39 |

Plus the detached `kernel-qa` worktree HEAD, which equals the affected
`develop` tip. Clean refs (no action): `main`, `audio-bringup`,
`wireless-bringup` (the latter two already published).

Snapshot caveat: `integration/final-consolidation` and
`qa/framework-audit` were still moving at snapshot time; their rows
must be re-measured at execution time.

### References to commit IDs that a rewrite will break

Full 40-hex references to dependent commits exist in unpublished blobs:

- `integration/sources.json` — 20 dependent commits (component heads
  and merge commits), plus 1 independent commit whose hash will not
  change (it predates all dirty-direct commits);
- `EINK_INDEPENDENT_AUDIT.md` — references the dependent `2b9fa59`;
- `tools/qa/QA_FRAMEWORK_AUDIT.md` — full reference to `9a7ca5b`, short
  references to `0cb902b` and `059aa7f`.

Short-hash references additionally exist in
`docs/integration/INTEGRATION_MANIFEST.md` (`1d6785c`, `cf6f81d`,
`91ad338`, `b8ee16d`), `docs/integration/SUBSYSTEM_STATUS.md`
(`1d6785c`) and `docs/storage-audit/STORAGE_SAFETY_AUDIT.md`
(`1d6785c`, `docs/milestones/M5-emmc-ro.md`).

These references cannot be fixed inside the rewritten commits (the new
hashes do not exist yet while rewriting); they are fixed afterwards
in dedicated fixup commits, phase 2 of §4.

## 3. Replacement rules

Apply by file class; exact literal strings come from the operator-held
runbook only.

- **Historical milestone docs (M4/M6 ADB baseline, M5 eMMC block):**
  replace the serial with an explicit redaction marker
  (`<device-serial-redacted>`), do not invent a different device's
  value — these records document checks actually performed. Keep all
  public eMMC fields. For the CID string, mask exactly the serial
  segment (hex characters 21–28) with `XXXXXXXX` and keep the public
  segments, preserving length and format.
- **QA code:** remove the hardcoded `--expected-serial` default and the
  mock-transport fallback value. Resolution order for the real serial:
  explicit CLI flag → environment variable → untracked local config
  (next bullet) → fail closed for `--real` runs. MockTransport and
  offline tests must use a fictional fixture constant only.
- **Local device configuration:** committed
  `tools/qa/device.local.example.json` (placeholder values only) +
  gitignored `tools/qa/device.local.json` (operator-local real values:
  serial, SSH key path, USB port). Add the local file to `.gitignore`
  in the same fixup that introduces the mechanism.
- **QA examples and fixtures:** `examples/plan-integrated.json` gets a
  placeholder (`null` or `<set-by-operator>`); every fixture
  `meta.json` gets `"serial": "MOCK-SERIAL"` (fictional); `test_qa.py`
  uses the same fictional constant. No fixture may contain a real
  device value, and no code may require one offline.

## 4. Rewrite procedure (separate mirror clone)

Preconditions: consolidation finished; all affected worktree owners
frozen and coordinated; separate permission obtained; tips re-recorded.

1. Clone a mirror: `git clone --mirror <local kernel git dir>
   /tmp/opencode/kernel-cleanup-mirror` (SSD). Never run the rewrite in
   the existing repository or its worktrees.
2. Backup refs in the mirror, before any rewrite:
   `refs/backup/pre-cleanup/<branch>` for every affected ref (and the
   detached develop tip), plus a `git bundle` of all refs with SHA-256
   recorded alongside. Abort if any backup ref does not resolve to the
   recorded tip.
3. Tooling: `git filter-repo` is not installed in this environment at
   plan time. Install it into a venv inside the mirror workspace (or
   vendor fast-export/fast-import scripting) and record the version.
4. Build the replace-text rules file from operator-held exact strings:
   literal upper-case serial, literal lower-case serial,
   `0x<lower-case serial>`, full CID literal, and a regex masking the
   CID serial segment. The rules file stays in the mirror workspace
   and is never committed.
5. Run filter-repo restricted to the affected refs with
   `--replace-text`, preserving merge topology. Inspect the dropped /
   pruned commit list before accepting.
6. Export the mapping: filter-repo's `commit-map` → old SHA → new SHA
   table, filtered to changed entries (~82 rows expected). Store the
   table in the mirror workspace; only publish it after the push phase.
7. Verify in the mirror:
   - identifier patterns (serial in any case/`0x` form, CID prefix,
     masked-segment residue) return zero hits over every rewritten ref;
   - per-ref tree diff old-vs-new touches only the files in §1;
   - commit graph shape (parent counts per ref) unchanged;
   - offline QA tests pass on the rewritten QA/integration refs.
8. Phase 2 — hash-reference fixup commits (one per affected integration
   ref, on top of the rewritten tips): regenerate `integration/
   sources.json` heads from the new tips; rewrite full and short hash
   references in `INTEGRATION_MANIFEST.md`, `SUBSYSTEM_STATUS.md`,
   `STORAGE_SAFETY_AUDIT.md`, `EINK_INDEPENDENT_AUDIT.md` and
   `tools/qa/QA_FRAMEWORK_AUDIT.md` through the mapping table.
9. Dry-run push (`git push --dry-run`) from the mirror and record, per
   ref, whether it is a create or a non-fast-forward. Expected:
   never-published refs are creates; `gpio-bringup` and
   `storage-bringup` already exist on the remote and their rewritten
   tips will not be fast-forwards — those two later require explicit
   `--force-with-lease` permission, handled separately, never bundled.
   `develop` additionally remains protected until its owner approves.
10. Only after separate approval: push from the mirror, verify every
    remote SHA with `ls-remote`, then — coordinated with worktree
    owners — refresh the main repository refs from the mirror and
    retire the pre-cleanup worktrees. Rollback at any point before
    step 10 is trivial: delete the mirror; the existing repository was
    never modified.

## 5. Explicit non-goals for this task

No rewrite, no ref deletion, no worktree modification, no push.
The local sync report (uncommitted, workspace root) carries the exact
identifier values and the execution checklist for the operator.
