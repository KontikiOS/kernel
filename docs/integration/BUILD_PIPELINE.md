# Build pipeline (`kbuild`)

`python3 tools/kbuild/kbuild.py` is the only supported way to produce a Kon-Tiki 2 RAM image.
`tools/boot/build_ram_kernel.sh` still exists for the historical M2-M5 records but refuses to
run (it let earlier agents build kernels without `trixie-ram.config`, so PID 1 rebooted at once).

```sh
python3 tools/kbuild/kbuild.py profiles -v      # what exists
python3 tools/kbuild/kbuild.py lint             # static checks, no toolchain needed
python3 tools/kbuild/kbuild.py inputs           # verify every pinned external input
python3 tools/kbuild/kbuild.py test             # full offline gate (no skips allowed)
python3 tools/kbuild/kbuild.py build integrated # build + verify + package
python3 tools/kbuild/kbuild.py release integrated   # test gate, then build
python3 tools/kbuild/kbuild.py verify integrated    # re-verify an existing build dir
```

Output goes to `build/<profile>/` (git-ignored): `boot/kontiki2-<profile>.img`,
`manifest.json`, `SHA256SUMS`, `build.log`, and `out/` (the kernel `O=` tree with `.config`,
`vmlinux`, `board.dtb`, `board.preprocessed.dts`, `board.decompiled.dts`).

## What is pinned

[`integration/pins.json`](../../integration/pins.json) pins, by SHA-256, the Linux 6.12 tarball,
the stock boot-image geometry template, the Debian trixie bootstrap initramfs (`trixie-r5-xz`) and
`qemu-aarch64-static`; and by version, the LLVM toolchain (clang and lld 23.1.5, with the matching `bc`). Inputs live outside git (`artifacts/inputs/...` or the private store of
the main `kernel` worktree; `KONTIKI_INPUT_<NAME>` overrides). A hash mismatch is an error, never
a fallback. The kernel source tree is provided by the content-addressed shared read-only source cache
(`cache.shared_src`, default; see [`BUILD_CACHE_ARCHITECTURE.md`](BUILD_CACHE_ARCHITECTURE.md)),
keyed by the pinned tarball SHA-256 plus the ordered patch hashes and verified against a
deterministic full-tree digest on every cache hit. The pristine master and patched trees are
read-only (`0555`/`0444`), publication is tmp-dir + atomic rename under a per-key lock, and
builds use separate per-profile `O=` trees, so shared source is never modified in place.
`KONTIKI_NO_CACHE=1` / `KONTIKI_NO_SHARED_SRC=1` force a per-profile/pristine extract instead.
Patches are pinned too: [`tools/boot/patches/series.json`](../../tools/boot/patches/series.json)
lists them in application order with a SHA-256 each; `patch -F0` (no fuzz) is used, an
unlisted `.patch` file is an error, and a patch edited without updating the series fails the
lint.

## Steps and gates

1. **Static lint** - profile resolution; config fragments parse and any conflicting symbol must be
   declared in `config_overrides` with a reason (a stale override is also an error); policy bans
   (`MODULES`, `DRM`, `FB`, `PM_AUTOSLEEP`, `SUSPEND`, `HIBERNATION`, `CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`, `MMC_TEST`,
   `MMC_CRYPTO`, `BLK_DEV_LOOP`, TLMM diag) plus the feature-scoped SMB2 rule
   (`CHARGER_QCOM_SMB2` only in `charging-monitor`); storage coherence; forbidden command-line tokens; DTS fragment collision lint;
   patch series integrity. `BLOCKED` profiles stop here.
2. **Inputs** - hashes, toolchain versions, host tools; the initramfs must contain the Debian hand-off
   (`init` verifying `VERSION_CODENAME=trixie` and `/newroot/sbin/init`, BusyBox, Dropbear).
3. **Source** - resolve the verified read-only shared tree (or extract a per-profile copy when
   the cache is disabled), check `6.12.0`, confirm the patch series matches the profile's patch
   groups with `patch -F0`, check the arm64 early-BSS fix (`363cd2b81cfd`) landed. A
   missing/tampered marker or full-tree digest mismatch is a cache miss that rebuilds under the
   per-key lock, never a silent reuse.
4. **Config** - `allnoconfig` with the ordered fragments (`mainline-probe` -> `trixie-ram` ->
   features, declared overrides last); `RD_XZ` + `olddefconfig` as in the proven r5 build.
   **Every symbol the fragments requested must hold in the final `.config`** (Kconfig silently
   drops options with missing dependencies), the Debian-required list and the shared
   `policy.feature_required_config` driver-symbol table (also consumed by QA) must hold,
   forbidden symbols must be absent (including `=m` values), and storage options must exist only
   in storage profiles with the locked guard.
5. **Build** - build into a unique temp work dir under the per-profile lock and scheduler budget,
   then publish atomically (last good `build/<profile>/` survives a failed/interrupted build);
   `make Image scripts_dtc` runs with a sanitized environment allowlist (clang/lld, `LLVM=1`,
   fixed `KBUILD_BUILD_*`); the embedded initramfs must equal the pinned archive.
6. **vmlinux symbols** - `llvm-nm`: each selected feature's drivers must be present; drivers of
   non-selected non-base features (touchscreen, fuel gauge, wireless, audio, SMB2 charger) must be absent.
7. **DTB** - generated DTS preprocessed with the pinned clang and compiled with the dtc of that tree;
   TLMM mask, owned/always-disabled nodes, duplicate GPIO/pin/I2C claims, rail flags and the
   named checks (`frontlight_safety`, `emmc_fail_closed`, `battery_monitor_only`) run on the result.
   **DT <-> config pairing**: an enabled `sdhc_1` without `CONFIG_MMC_RO_GUARD_LOCKED=y` is refused,
   as is built-in MMC with a disabled controller.
8. **Package** - `Image.gz-dtb` via the existing validated packager; the finished legacy-v0 image is
   re-parsed and its kernel/DTB payload bytes and command line are compared with the plan (no
   `mmc_core.ro_guard`, no extra/ramdisk payload, full forbidden-token check).
9. **Manifest** - `manifest.json` records the integration commit plus dirty flag **and**
   `tracked_diff_sha256`/`untracked` hashes, every component branch head
   (`integration/sources.json`), tarball/toolchain/host-tool versions, each applied patch and
   config-fragment hash, the explicit DTS source hash or DT fragment hashes, the preprocessed
   (and decompiled, when produced) DTS hashes, initramfs hash, command line, outputs, cache
   keys and the checks that passed; `SHA256SUMS` covers `.config`, fragment, `Image`, `Image.gz`,
   `board.dtb`, preprocessed DTS, initramfs, `Image.gz-dtb` and the boot image.

## No silent skips

`tools/run_offline_tests.py` runs every suite. In the default `full` tier any skipped test, any
error, or an empty suite fails the run. Tests that need pinned inputs (`testenv.needs_inputs`)
**error** when an input is missing. The mandatory storage-guard check compiles the actual
guard predicate functions extracted from patch 0004 and exercises the fail-closed decision
table; the full QEMU virt eMMC adversary is an additional opt-in run (`KONTIKI_EMMC_QEMU_IMAGE`
and `KONTIKI_EMMC_QEMU_INITRAMFS` for the Python wrapper, or `tools/boot/test_emmc_ro_qemu.sh`
directly). The only way not to run pinned-input tests is `--tier static` (used by CI, which has
no private inputs); it prints every skipped test as `NOT RUN` and cannot be confused with the
gate. `kbuild release` runs the full tier first; the release gate key covers full working-tree
content plus resolved pinned-input/toolchain/host-tool identity and the record is written
atomically under a lock.

## Reproducibility

The environment (`TZ`, `LC_ALL`, `KBUILD_BUILD_*`), gzip (`-n -9`, mtime 0), the source, the
patch order and the fragment order are fixed, so two builds of one commit on one toolchain
should be bit-identical. See the integration milestone for what was actually compared.

## Limits

* The toolchain bundle and the initramfs are private inputs; a fresh checkout cannot run `build`
  until they are placed under `artifacts/inputs/` (see `pins.json`).
* The full QEMU virt eMMC adversary (`tools/boot/test_emmc_ro_qemu.sh`) is opt-in and not run
  by the default full gate (the compiled predicate harness is always run). Remediation ran it
  separately against a QEMU-only kernel built from the remediated patch set: PASS with
  unchanged backing image SHA-256 (see `KERNEL_REMEDIATION_REPORT.md` and
  `SUBSYSTEM_STATUS.md`). That validates the virtual SDHCI/eMMC path only — not the reader's
  Samsung eMMC/firmware and not hardware; physical hardware regression remains pending.
