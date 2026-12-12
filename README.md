# KontikiOS — `kernel`

> [!WARNING]
> **Experimental & under active development.** This repository holds early RAM-only Linux mainline bring-up experiments for the **ONYX BOOX Kon-Tiki 2**. Debian userspace, E-Ink display output, Wi-Fi/Bluetooth, suspend, and USB NCM networking are **NOT** working on physical hardware yet.

---

## Purpose & Current Milestone

- **Purpose:** Host Linux mainline bring-up experiments, kernel configurations, Qualcomm SDM636 Device Tree (DTS) work, early boot diagnostic probes, and reproducible RAM-only `boot.img` packagers for KontikiOS.
- **Target device:** **ONYX BOOX Kon-Tiki 2** (`Kon_Tiki2`, Qualcomm SDM636, unlocked bootloader `fastboot unlocked=yes`, stock `3.3.2-mc` Android 10 build `13752` as `boot` host/fallback).
- **Kernel baseline:** Upstream **Linux 6.12** (`linux-6.12.tar.xz`, verified with Greg Kroah-Hartman PGP WKD signature, vs stock vendor `4.4.194-perf`), built with [`tools/boot/mainline-probe.config`](tools/boot/mainline-probe.config) (`CONFIG_BLOCK=n`, `CONFIG_MMC=n`, `CONFIG_DRM=n`, `ARM64_VA_BITS_48`, `RELOCATABLE=y`, built-in `CONFIG_INITRAMFS_SOURCE`) and review DTS [`tools/boot/sdm636-onyx-kontiki2-review.dts`](tools/boot/sdm636-onyx-kontiki2-review.dts).
- **Current milestone (M2 — Headless RAM Bring-Up):**
  - ABL accepts unsigned legacy v0 `boot.img` packages over `fastboot boot` cleanly without touching flash.
  - Because stock ABL injects `skip_initramfs` into DT `/chosen/bootargs`, external `fastboot` ramdisks are bypassed by stock kernels; mainline embeds `initramfs` into `Image.gz` (`CONFIG_INITRAMFS_SOURCE`).
  - Through iterative hardware probes (`diag-primary-entry-v4` → `diag-pre-mmu-v4` → `diag-pre-sctlr-v4` → `diag-idmap-ng0-v4` → `diag-ng0-high-v4` → `diag-ng0-start-v4`), execution on the physical Kon-Tiki 2 was verified step-by-step up to **`start_kernel` entry** (after `finalise_el2`, returning via PSCI reset marker to stock Android in `26.26 s`!).
  - **Current blocker:** Launching full uninstrumented kernel execution past `start_kernel` (`diag-ng0-init-v4`) transitioned the USB port to diagnostic mode `05c6:900e` at `t=89.88 s` and did not bring up USB NCM (`1d6b:0104`) or auto-reboot within `170 s` (manual Power recovery restored stock Android cleanly). Exact post-`start_kernel` halt location and hardware DWC3 USB PHY bring-up remain `UNKNOWN`.

## QEMU Results vs. Physical Hardware Results

| Component / Test | Host / QEMU 11.1.4 (`virt`) | Physical Kon-Tiki 2 (`VERIFIED_DEVICE`) |
|---|---|---|
| Stock `boot.img` & `mainline-v4` `fastboot boot` acceptance | — | **Confirmed** (`Sending OKAY` / `Booting OKAY`, RAM-only) |
| Entry at `primary_entry`, `__enable_mmu`, `__pi_early_map_kernel`, `__primary_switched`, **`start_kernel` entry** | **Confirmed** (`PSCI SYSTEM_RESET`, exit 0) | **Confirmed** (`diag-ng0-start-v4` returned Android in `26.26 s` via reset marker) |
| Full `start_kernel` execution to `/init` (`PID 1`, `UID 0`) | **Confirmed** (`konos-ram-probe-v1 pid=1 uid=0` in serial log) | **Blocker / `UNKNOWN`** (`diag-ng0-init-v4` hit `05c6:900e` at `89.88 s`; manual Power recovery) |
| Debian 13 ARM64 `dash` + `libc6` + `syscall_smoke` (`getrandom`/`futex`) | **Confirmed** (`konos-debian13-dash-ok`, `konos-syscall-smoke-ok`) | **Not run on device** |
| E-Ink (`ED078KH4`), touchscreen, frontlight, USB NCM (`1d6b:0104`), Wi-Fi/BT | Not modeled in QEMU (`virt`) | **Disabled / Not yet working on mainline** |

---

## Build Prerequisites, Toolchain & Boot Procedure

### Toolchain & Prerequisites (Host Build)
- Tested host toolchain: **`clang` `23.1.5` (`LLVM=1`)**, `lld`, `llvm-objcopy`, `llvm-nm`, `llvm-objdump`, `dtc` (`1.7.0`), Python `3.10+`, `adb`, `fastboot` (`37.0.1-android-tools`), `qemu-aarch64-static`, `qemu-system-aarch64` (`11.1.4`).
- External inputs stored privately in `artifacts/` (never committed): `linux-6.12.tar.xz` (`b1a2562b...`), stock OTA `boot.img`, Debian 13 `busybox-static`, `dash`, and `libc6` `.deb`s (see [M2 Report](docs/milestones/M2-ram-bringup.md#host-reproducibility-build--qemu)).

### Host Unit Tests & Current Boot Workflow
```sh
# 1. Verify mainline boot & ram-probe image packagers offline
python3 -m unittest discover -s tools/boot -v
```
- **Physical RAM-only boot safety rules:** Never use `fastboot flash` or `erase`. Always check `adb` state (`Kon_Tiki2`, `sys.boot_completed=1`, `13752`), apply the host USB `18d1:d00d:k` quirk *before* Fastboot connects if separate `getvar` calls stall, query `fastboot getvar unlocked getvar product` in a **single** process, and observe the full procedure in [M2 Handoff & Recovery Guide](docs/milestones/M2-handoff.md).
- **Manual recovery from unresponsive probe or `05c6:900e`:** Hold **Power ~20 s** until hardware reset, release, wait a few seconds, then hold **Power ~3 s** to boot back into stock Android, and confirm `adb get-state` before any further step. Keep an off-host EDL backup (`KontikiOS/edl-discovery`) before testing hardware.

---

## Repository Structure

- [`docs/research/mainline-feasibility.md`](docs/research/mainline-feasibility.md) — Linux 6.12 `sdm636.dtsi` vs Note Air 1 (`GlassineOS/linux`) and Kon-Tiki 2 subsystem portability assessment
- [`docs/milestones/M2-ram-bringup.md`](docs/milestones/M2-ram-bringup.md) — Complete M2 experimental log: QEMU verification, DT memory/USB audit, BSS early-load diagnosis (`363cd2b81cfd`), all `diag-*` SHA-256s/offsets, and build reproduction scripts
- [`docs/milestones/M2-handoff.md`](docs/milestones/M2-handoff.md) — Hardware RAM-boot safety protocol, single-process Fastboot verification, and manual recovery guide
- [`tools/boot/`](tools/boot/):
  - `sdm636-onyx-kontiki2-review.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — minimal RAM-only DTS (`qusb2phy0`/`usb3_dwc3` high-speed peripheral; `sdhc_*`/`mdss`/`gpu`/`remoteproc_*` disabled)
  - `mainline-probe.config` — minimal `allnoconfig` fragment (`69` options, block/MMC/DRM/MSM serial disabled, `PANIC_TIMEOUT=10`)
  - `build_mainline_boot.py` & `build_ram_probe.py` — legacy v0 image packagers (`4` unit tests)
  - `ram-init.sh`, `syscall_smoke.c`, `sctlr-roundtrip.S` — minimal PID 1 USB NCM/HTTP watchdog init (`100 s`), `getrandom`/`futex` check, and idmap MMU roundtrip probe

## Licensing & Attribution

- [`tools/boot/sdm636-onyx-kontiki2-review.dts`](tools/boot/sdm636-onyx-kontiki2-review.dts) carries **`SPDX-License-Identifier: GPL-2.0-only`** (matching upstream Linux `arch/arm64/boot/dts/qcom/*.dtsi`).
- Remaining original tooling and docs in `tools/boot/` and `docs/` do not yet carry a repository-wide `LICENSE` file (owner selection pending; **`GPL-2.0-only`** is recommended for `KontikiOS/kernel` given Linux DTS/Kconfig/kernel-header alignment).

## Related KontikiOS Repositories

- [`KontikiOS/kontikios`](https://github.com/KontikiOS/kontikios) — OS architecture, roadmap, Debian feasibility, and safety invariants
- [`KontikiOS/hw-discovery`](https://github.com/KontikiOS/hw-discovery) — Hardware specifications, stock boot chain, partition layout, and OTA analysis
- [`KontikiOS/edl-discovery`](https://github.com/KontikiOS/edl-discovery) — Qualcomm EDL recovery, backups, and bounded write/restore validation
