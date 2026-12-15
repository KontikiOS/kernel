# KontikiOS Build Infrastructure — Performance Report (updated 2026-12-15)

- Worktree: `kernel-build-optimization`, branch `infrastructure/build-optimization`,
  base `65624f5` (`integration/final-consolidation`, tag `final-consolidation-audit-freeze`).
- Evidence: `VERIFIED_OFFLINE` throughout. No device, ADB/fastboot/EDL, or other
  agent's worktree was touched. Measurements below were taken on the Endbook
  (i5-1135G7 4C/8T, 30 GiB RAM, NVMe) with no other builds running.
- Companion docs: `ARTIFACT_INVENTORY.md` (+ `.json`), `DISK_CLEANUP_REPORT.md`,
  `docs/integration/BUILD_CACHE_ARCHITECTURE.md`, `docs/integration/BUILD_OPTIMIZATION.md`.

## Executive summary

The bottleneck was never the hardware (RAM/swap/SSD/thermals all had headroom);
it was that every profile build deleted and recompiled a ~990-object kernel
from scratch, duplicated the 1.5 GiB source tree per profile, and ran the
217-test offline gate before every profile. After this change:

- **33.8 GiB freed** in frozen `kernel-final/build` (35G → 696M; disk avail
  89G → 124G) with all 18 profiles' `SHA256SUMS` still verifying.
- **Shared immutable src** per patch set (14 sets) replaces 18+ copies
  (hardlink copies of a read-only pristine master; mutually exclusive patch
  chains get separate trees, per the E-Ink audit fix `8056403` semantics);
  **content-addressed CAS** reuses `Image`/DTB/boot-image for identical
  compile inputs (DT-only profiles skip compilation entirely: 383.7 s → 5.6 s).
  ccache 4.14.4 is wired in but **opt-in** after measurement showed ~0
  neighbour hit rate (autoconf.h + srctree paths in its key) — see Validation.
- **Scheduler in kbuild**: per-task slots (max 2 builds) + global thread-token
  budget; `testenv` dtc no longer bypasses with `-j8`; bounded waits, no leaks.
- **Release gate once per input-key**; `campaign` builds many profiles under
  one gate with per-profile timeouts and a single manifest.
- Reproducibility is *checked*, not assumed: cold/warm/DT-only rebuilds must
  reproduce baseline `Image` sha256 exactly (see Validation).

## Measured `-j` scaling (Endbook, no other builds running)

Harness: `/tmp/opencode/bench.py` (wall + `/proc/stat` busy + 3 s sampler for
clang/ld.lld RSS, `sensors` temp, cpufreq). Solo rows used `KONTIKI_NO_CACHE=1`
and — due to a `Toolchain.bin` regression present only during those four runs —
terminated at the post-compile symbol check (compile+link complete, DT/package
excluded, ~2 s). The bug was diagnosed from a foreground rerun, fixed, and all
pair/validation rows below are complete `rc=0` builds. Swap stayed at the
20 MiB baseline throughout (not sampled per-run: `UNKNOWN`, bounded by
28 GiB available RAM). Peak sampled clang+ld RSS never exceeded 1.7 GiB.

| Run | Wall s | CPU busy % | Peak RSS MiB | Max °C | Avg MHz |
|---|---|---|---|---|---|
| solo `peripherals` -j2 | 424.5 | 27.4 | 430 | 79 | 1990 |
| solo `peripherals` -j4 | 311.8 | 48.0 | 794 | 78 | 1685 |
| solo `peripherals` -j6 | **235.8** | 69.0 | 1136 | 74 | 2113 |
| solo `peripherals` -j8 | 295.6 | 91.7 | 1474 | 86 | 1626 |
| pair -j2 + -j2 (peripherals+battery) | 592.6 | 50.4 | 878 | 84 | 1710 |
| pair -j4 + -j4 | 526.5 | 92.2 | 1700 | 71 | 1746 |

Read-out: solo optimum is **-j6** (4 physical cores + 2 HT threads; -j8 is
*slower* — HT contention plus thermal/power sag to 1626 MHz at 86 °C).
Pair throughput saturates the machine either way (2×-j4 only 11% ahead of
2×-j2 while busy hits 92%). Chosen global budget: **6 thread tokens across
≤2 builds** (scheduler default; solo builds get all 6, pairs split 3+3) —
recorded in workspace `AGENTS.md` (only the resource-management rules changed).

## Validation (hash equality vs independent baselines)

Baselines are the frozen `kernel-final` artifacts (their `SHA256SUMS`
recomputed OK): `peripherals` Image `df197a36…`, boot `670810d3…`;
`eink-probe` Image `df197a36…` (same), boot `3bbb2889…`;
`experimental-battery` Image `f4de47ba…`, boot `ddba9260…`.

All runs `--force`, `-j4`, cache root cleared of ccache/CAS before the cold run.
Every `Image`/`boot` sha256 below matched its frozen baseline **exactly**
(bit-identical reproduction through CAS, ccache and the scheduler):

| # | Scenario | Wall | CAS | Image/boot result |
|---|---|---|---|---|
| 1 | Cold `peripherals` (shared src, ccache cold) | 383.7 s (compile 366.4) | miss | `df197a36…` / `670810d3…` ✓ |
| 2 | Repeat `peripherals` unchanged | **5.7 s** | image+dtb+boot hit | identical ✓ |
| 3 | Neighbour `experimental-battery`, CAS off, ccache warm | 382.4 s (compile 361.1) | miss | `f4de47ba…` / `ddba9260…` ✓ — ccache saved ~0s (see below) |
| 4 | DT-only `eink-probe` after `peripherals` | **5.6 s** | image hit, dtb/boot miss | Image `df197a36…` ✓, boot `3bbb2889…` ✓ |
| 5 | Repeat `peripherals` again | **5.6 s** | hit | identical ✓ |

ccache find: 498 hits / 2450 cacheable calls in the cold build were
intra-build self-hits; the warm neighbour build gained **~0 s** (361.1 s vs
366.4 s compile). Cause, verified from `.cmd` files: ccache's key includes
`autoconf.h` content (any config delta busts every TU) and the per-patch-set
srctree absolute path in `-I` args/source path (kbuild `realpath`s the tree —
a symlink-normalisation experiment confirmed the symlink path does not
survive). ccache is therefore **opt-in** (`KONTIKI_CCACHE=1`); the CAS is the
effective reuse mechanism (383.7 s → 5.7 s).

## Campaign & gate reuse

`kbuild.py campaign peripherals experimental-battery -j4` (bench wall 374.2 s):
full offline gate ran **once** (~117 s; 232 tests, 0 failed, 0 skipped in a
direct rerun), then `peripherals` via CAS hit (6.3 s) and
`experimental-battery` compiled + stored (250.7 s) — manifest
`build/campaign-20261215T165212.json`, both hashes exact. A following
`kbuild.py release eink-probe --force -j4` printed
`offline gate reused (key 9dc0a77e…)` and built via CAS in seconds (rc=0):
the gate is skipped only on an identical input key, never on changed inputs.

Final disk state after all validation activity: 115G available (74% used);
build cache `/tmp/opencode/kontikios-build-cache` = 5.3G real (`du`), of
which two pre-hardlink real-copy src trees are 3.1G (convertible by deleting
and recreating those cache entries; left as-is, `cache verify` = 27 entries,
0 corrupt).

## Cache hit expectations proven by object analysis

sha256 of every `.o` in frozen trees: `peripherals` vs `experimental-battery` /
`-dvfs-ro` / `diag-touchscreen` share 980/988 identical objects. That is the
ccache ceiling for neighbour profiles (~99% of TUs); measured hit rates are
in the validation table above (C3 warm-ccache run).

## Disk state

See `DISK_CLEANUP_REPORT.md` and `ARTIFACT_INVENTORY.md`. Headline: workspace
children are dominated by per-worktree `build/` trees; the single biggest
safe win (frozen candidate source copies) is taken; other agents' trees are
listed as owner-actionable candidates, not deleted here.

## Risks / invariants

- Keys include tarball, ordered patch hashes, **final** `.config`, initramfs,
  toolchain binary hashes (not just versions), repro env, `ARCH`/`LLVM`.
  Missing any of these would be a false-hit bug; unit tests pin each one.
- Cache hits never skip safety gates; `KONTIKI_NO_CACHE=1` is a full clean build.
- Shared src is read-only and per-patch-set; `O=` dirs are never shared.
- `cache gc` touches only the cache root; protected evidence is outside it.
- Remaining `UNKNOWN`s are listed in the final report to the operator.
