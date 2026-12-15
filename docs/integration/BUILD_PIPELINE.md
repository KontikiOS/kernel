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
a fallback. The kernel source tree is **extracted fresh from the tarball into `build/<profile>/`**; no shared or
pre-patched source tree is ever read or modified. Patches are
pinned too: [`tools/boot/patches/series.json`](../../tools/boot/patches/series.json) lists them in
application order with a SHA-256 each; `patch -F0` (no fuzz) is used, an unlisted `.patch`
file is an error, and a patch edited without updating the series fails the lint.

## Steps and gates

1. **Static lint** - profile resolution; config fragments parse and any conflicting symbol must be
   declared in `config_overrides` with a reason (a stale override is also an error); policy bans
   (`MODULES`, `DRM`, `FB`, `PM_AUTOSLEEP`, `SUSPEND`, `HIBERNATION`, `CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`, `MMC_TEST`,
   `MMC_CRYPTO`, `BLK_DEV_LOOP`, TLMM diag) plus the feature-scoped SMB2 rule
   (`CHARGER_QCOM_SMB2` only in `charging-monitor`); storage coherence; forbidden command-line tokens; DTS fragment collision lint;
   patch series integrity. `BLOCKED` profiles stop here.
2. **Inputs** - hashes, toolchain versions, host tools; the initramfs must contain the Debian hand-off
   (`init` verifying `VERSION_CODENAME=trixie` and `/newroot/sbin/init`, BusyBox, Dropbear).
3. **Source** - extract, check `6.12.0`, apply the series for the profile's patch groups, check the arm64
   early-BSS fix (`363cd2b81cfd`) landed.
4. **Config** - `allnoconfig` with the ordered fragments (`mainline-probe` -> `trixie-ram` ->
   features, declared overrides last); `RD_XZ` + `olddefconfig` as in the proven r5 build.
   **Every symbol the fragments requested must hold in the final `.config`** (Kconfig silently
   drops options with missing dependencies), the Debian-required list must hold, forbidden symbols
   must be absent, and storage options must exist only in storage profiles with the locked guard.
5. **Build** - `make Image scripts_dtc` (clang/lld, `LLVM=1`, fixed `KBUILD_BUILD_*`); the embedded
   initramfs must equal the pinned archive.
6. **vmlinux symbols** - `llvm-nm`: each selected feature's drivers must be present; drivers of
   non-selected non-base features (touchscreen, fuel gauge, wireless, audio, SMB2 charger) must be absent.
7. **DTB** - generated DTS preprocessed with the pinned clang and compiled with the dtc of that tree;
   TLMM mask, owned/always-disabled nodes, duplicate GPIO/pin/I2C claims, rail flags and the
   named checks (`frontlight_safety`, `emmc_fail_closed`, `battery_monitor_only`) run on the result.
   **DT <-> config pairing**: an enabled `sdhc_1` without `CONFIG_MMC_RO_GUARD_LOCKED=y` is refused,
   as is built-in MMC with a disabled controller.
8. **Package** - `Image.gz-dtb` via the existing validated packager; the finished legacy-v0 image is
   re-parsed and its command line compared with the plan (no `mmc_core.ro_guard`, no extra areas).
9. **Manifest** - `manifest.json` records the integration commit (and dirty flag), every component
   branch head (`integration/sources.json`), tarball and toolchain versions, each applied patch
   and fragment hash, the DT fragment hashes, initramfs hash, command line, outputs and the
   checks that passed; `SHA256SUMS` covers `.config`, fragment, `Image`, `Image.gz`, `board.dtb`,
   preprocessed DTS, initramfs, `Image.gz-dtb` and the boot image.

## No silent skips

`tools/run_offline_tests.py` runs every suite. In the default `full` tier any skipped test, any
error, or an empty suite fails the run. Tests that need pinned inputs (`testenv.needs_inputs`)
**error** when an input is missing. The only way not to run them is `--tier static`
(used by CI, which has no private inputs); it prints every skipped test as `NOT RUN`
and cannot be confused with the gate. `kbuild release` runs the full tier first.

## Reproducibility

The environment (`TZ`, `LC_ALL`, `KBUILD_BUILD_*`), gzip (`-n -9`, mtime 0), the source, the
patch order and the fragment order are fixed, so two builds of one commit on one toolchain
should be bit-identical. See the integration milestone for what was actually compared.

## Limits

* The toolchain bundle and the initramfs are private inputs; a fresh checkout cannot run `build`
  until they are placed under `artifacts/inputs/` (see `pins.json`).
* QEMU is not installed on the integration host, so the adversarial eMMC harness
  (`tools/boot/test_emmc_ro_qemu.sh`) was not re-run for the integrated image; the guard is
  checked through patch content, final config, DT/config pairing, symbols and command line.
