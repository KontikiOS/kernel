# Disk Cleanup Report — Phase 1/2 (2026-12-15)

Evidence: `VERIFIED_OFFLINE` (hash recomputation + `df`/`du` on allocated blocks).

## Protected artifacts verified BEFORE any deletion

Every `SHA256SUMS` in the three frozen/audit build trees was recomputed and
matched (9/9 files per profile, 0 bad, 0 missing) **before and after** cleanup:

| Worktree@HEAD | Profiles | Notes |
|---|---|---|
| `kernel-final` @ `65624f5` (`final-consolidation-audit-freeze`) | 18 | incl. integrated `7a4893e4…f98d` (hash recomputed from file) |
| `kernel-eink-opus-audit` @ `8056403` | `experimental-eink` | image `be810f51…759a` recomputed ✓ |
| `kernel-ft5436-independent` @ `f5011ed` | `diag-touchscreen-qup` | image `a2c3752d…80c8` recomputed ✓ |
| `kernel-integration` (old baseline) | `integrated` | image `2059c73d…bf40f` recomputed from file ✓ |

All 18 final-consolidation boot images, manifests, `SHA256SUMS`, effective
`.config`s, DTBs, preprocessed/decompiled DTS and `vmlinux` remain in place
under `kernel-final/build/<profile>/` (now gitignored-tree `696M` total).
Stock firmware / pinned inputs live in `kernel/artifacts/analysis` (14 GiB)
and were not touched; no EDL/firehose dump was found outside it, and none was
modified. All worktrees were clean (`git status` empty) at inventory time.

## Dry-run (exact paths, recorded before deletion)

`/tmp/opencode/cleanup-dryrun-kernel-final.txt` (33.81 GiB allocated):

- `kernel-final/build/<profile>/linux-6.12/` ×18 (1.567 GiB each) — extracted
  copies of the pinned `linux-6.12.tar.xz` (`pins.json` sha256
  `b1a2562b…`): REPRODUCIBLE verbatim by `extract()`.
- `kernel-final/build/<profile>/out/` intermediates ×18 (~0.12–0.18 GiB
  each, ~3.9k files/profile) — `.o/.a/.cmd`/host-tool objects: REPRODUCIBLE
  by `make`. Kept in every `out/`: `.config`, `fragment`, `Image`,
  `Image.gz`, `vmlinux`, `board.dtb`, `board.preprocessed.dts`,
  `board.decompiled.dts`, generated `<profile>.dts`, `initramfs.cpio.xz`,
  `usr/initramfs_inc_data`, `scripts/dtc/dtc` (everything `SHA256SUMS` lists
  plus what `kbuild verify` needs).
- `kernel-final/build/cache/{linux-6.12,linux-6.12-allpatches,dtc-out,.lock,allpatches.log}`
  (3.14 GiB) — test-environment trees, recreated on demand by `testenv.py`.

Preconditions checked: no `kbuild`/`make` process running, no process with
cwd/cmdline under `kernel-final/build`, load idle, `git status` clean.

## Deleted and measured effect

| | Before | After |
|---|---|---|
| `df /` avail (458G/) | 89G (80% used) | **124G (72% used)** |
| `kernel-final/build` (`du`) | 35G | **696M** |

Freed ≈ **35 GiB** on the filesystem (33.81 GiB dry-run allocation in
`kernel-final` plus cache created concurrently by this task's own smoke
tests, netted by `df`). Post-delete re-verification: all 18 profiles still
`ok=9 bad=0 miss=0` against their `SHA256SUMS`.

## Deliberately NOT deleted (candidates for their owners / UNKNOWN)

Reproducible-in-principle but left untouched — other agents' worktrees
(hard constraint: never modify another agent's worktree) and shared
read-only research artifacts (`/home/pestix/tmp/opencode` is treated
read-only per `AGENTS.md`). From `ARTIFACT_INVENTORY.json`:

- Other worktrees' `build/` source copies and rust `target/` dirs
  (`kernel-overnight/build` ~29 GiB allocated, `kernel-integration-eink/-next`
  ~15 GiB each, `kontikios-sdk/target` 1.6G, `kontikios-linux-hal/target`
  0.77G): each owner can free the same way — keep `boot/`, manifest,
  `SHA256SUMS`, `.config`, DTB, `Image`, `vmlinux`, `scripts/dtc/dtc`;
  delete `linux-6.12/` copies + `out/` intermediates, then re-run the
  `SHA256SUMS` check (script pattern in this report). Note
  `kernel-eink-opus-audit/build` looks 30G apparent but only ~3.3G allocated:
  its trees are already hardlink-deduped (18 links/file) — deleting copies
  there frees almost nothing.
- `/home/pestix/tmp/opencode` stock images (`system.img`, `system.new.dat`
  2.74G each, `update.zip` 1.8G, `vendor.*`): PROTECTED/UNKNOWN provenance —
  kept.
- Deleted-but-open files: only `/memfd:` shm objects of desktop services;
  no build files held open. Git object store is shared and tiny
  (`kernel/.git` 13M) — no `gc` needed or performed.
