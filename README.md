# KontikiOS — `kernel`

> [!WARNING]
> **Experimental & under active development.** The **ONYX BOOX Kon-Tiki 2** has booted Linux 6.12 and [Debian 13 with systemd in RAM](docs/milestones/M2-ssh-debian.md#trixie-r4-debian-on-the-reader) over USB NCM. E-Ink, Wi-Fi/Bluetooth and suspend are not yet verified.

---

## Purpose & Current Milestone

- **Purpose:** Host Linux mainline bring-up experiments, kernel configurations, Qualcomm SDM636 Device Tree (DTS) work, early boot diagnostic probes, and reproducible RAM-only `boot.img` packagers for KontikiOS.
- **Target device:** **ONYX BOOX Kon-Tiki 2** (`Kon_Tiki2`, Qualcomm SDM636, unlocked bootloader `fastboot unlocked=yes`, stock `3.3.2-mc` Android 10 build `13752` as `boot` host/fallback).
- **Kernel baseline:** Upstream **Linux 6.12** (`linux-6.12.tar.xz`, verified with Greg Kroah-Hartman PGP WKD signature, vs stock vendor `4.4.194-perf`), built with [`tools/boot/mainline-probe.config`](tools/boot/mainline-probe.config) (`CONFIG_BLOCK=n`, `CONFIG_MMC=n`, `CONFIG_DRM=n`, `ARM64_VA_BITS_48`, `RELOCATABLE=y`, built-in `CONFIG_INITRAMFS_SOURCE`) and review DTS [`tools/boot/sdm636-onyx-kontiki2-review.dts`](tools/boot/sdm636-onyx-kontiki2-review.dts).
- **Current milestone (M2 — Headless RAM Bring-Up):**
  - ABL accepts unsigned legacy v0 `boot.img` packages over `fastboot boot` cleanly without touching flash.
  - Because stock ABL injects `skip_initramfs` into DT `/chosen/bootargs`, external `fastboot` ramdisks are bypassed by stock kernels; mainline embeds `initramfs` into `Image.gz` (`CONFIG_INITRAMFS_SOURCE`).
  - [Inline RAM markers](docs/milestones/M2-evidence.md#virtual-reset-markers) can now test progress after identity map removal. Automatic Android return is indirect evidence, not a physical CPU trace.
  - **Verified on the reader:** [Linux 6.12 `/init` and HTTP over USB NCM](docs/milestones/M2-evidence.md#physical-init-and-usb-ncm) with a diagnostic TLMM GPIO mask. The 100 s watchdog returned safely to stock Android.

## QEMU Results vs. Physical Hardware Results

| Component / Test | Host / QEMU 11.1.4 (`virt`) | Physical Kon-Tiki 2 (`VERIFIED_DEVICE`) |
|---|---|---|
| Stock `boot.img` & `mainline-v4` `fastboot boot` acceptance | — | **Confirmed** (`Sending OKAY` / `Booting OKAY`, RAM-only) |
| Entry at `primary_entry`, `__enable_mmu`, `__pi_early_map_kernel`, `__primary_switched`, **`start_kernel` entry** | **Confirmed** (`PSCI SYSTEM_RESET`, exit 0) | **Confirmed** (`diag-ng0-start-v4` returned Android in `26.26 s` via reset marker) |
| `setup_arch` after `parse_early_param` | **Confirmed** (8 traces; missing FDT blocked the marker) | **Inferred** (`diag-ng0-params-v4` returned Android in `26.24 s`; no CPU trace) |
| After `cpu_uninstall_idmap()` | **Confirmed** (8 traces, high-address SMC) | **Inferred** (`noid`, Android in `26.25 s`) |
| Return from `setup_arch()` | **Confirmed** (8 traces including board DTB with `virt` RAM) | **Inferred** (`arch`, Android in `26.67 s`) |
| After scheduler setup, before `init_IRQ()` | **Confirmed** (8 traces) | **Inferred** (`preirq`, Android in `26.69 s`) |
| Before local IRQ enable | **Confirmed** (8 traces with `virt` GICv3 and timer) | **Inferred** (`unmask`, Android in `26.68 s`) |
| `rest_init()` entry | **Confirmed** (8 traces after local IRQ enable) | **Inferred** (`rest`, Android in `26.21 s`) |
| Kernel init task, before `smp_init()` | **Confirmed** (8 traces past `kthreadd_done`) | **Inferred** (`presmp`, Android in `26.68 s`) |
| Before `do_basic_setup()` | **Confirmed** (8 single-vCPU traces and 4-vCPU `virt`) | **Inferred** (`basic`, Android in `25.74 s`) |
| `do_basic_setup()` without `do_initcalls()` | **Confirmed** (8 traces, no dispatch in this interval) | **Inferred** (`preloop`, Android in `26.74 s`) |
| After initcall levels 0–1 | **Confirmed** (8 traces, 28 targets checked) | **Inferred** (`prepostcore`, Android in `26.67 s`) |
| After initcall levels 0–2 | **Confirmed** (8 traces, 45 targets checked) | **Inferred** (`prearch`, Android in `26.69 s`) |
| Through 11 of 12 `arch` entries | **Confirmed** (8 traces, 56 targets checked) | **Inferred** (`arch11`, Android in `26.69 s`) |
| All 57 entries without default platform population | **Confirmed** (8 traces) | **Inferred** (`nopop`, Android in `26.23 s`) |
| All 57 entries with root children only | **Confirmed** (8 traces, no bus recursion) | **Inferred** (`rootonly`, Android in `26.69 s`) |
| After all 180 initcalls, before waiting for initramfs | **Confirmed** (8 traces, TLMM mask) | **Inferred** (`maskall`, Android in `26.82 s`) |
| After initcall levels 0–5 only | **Confirmed** (8 traces, loop counter checked) | **Stop** (`predev`, `05c6:900e` by `93.25 s`) |
| After initcall levels 0–3 only | **Confirmed** (8 traces, 57 targets checked) | **Stop** (`presubsys`, `05c6:900e` at `89.88 s`) |
| Full `start_kernel` execution to `/init` (`PID 1`, `UID 0`) | **Confirmed** (`konos-ram-probe-v1 pid=1 uid=0` in serial log) | **Confirmed** (`maskinit`, HTTP marker, Android in `126.66 s`) |
| USB NCM (`1d6b:0104`) | SDM636 USB controller not emulated | **Confirmed** (HTTP at `192.168.249.2:8080`) |
| Debian 13 tmpfs root, systemd PID 1, SSH/SFTP | **Confirmed** (virtio) | **Confirmed** ([r5](docs/milestones/M2-ssh-debian.md#trixie-r5-keep-tmpfiles-cleanup-on-a-blockless-kernel), 30 minutes over NCM, CPUs `0-7`) |
| [TLMM GPIO105](docs/milestones/M2-evidence.md#gpio105-only-ram-probe) | Not modeled | **Boot confirmed** with only GPIO105 unreserved; cover events untested |
| Debian 13 ARM64 `dash` + `libc6` + `syscall_smoke` (`getrandom`/`futex`) | **Confirmed** (`konos-debian13-dash-ok`, `konos-syscall-smoke-ok`) | **Not run on device** |
| E-Ink (`ED078KH4`), touchscreen, frontlight, Wi-Fi/BT | Not modeled in QEMU (`virt`) | **Disabled / Not yet verified on mainline** |

---

## Build Prerequisites, Toolchain & Boot Procedure

### Toolchain & Prerequisites (Host Build)
- Tested host toolchain: **`clang` `23.1.5` (`LLVM=1`)**, `lld`, `llvm-objcopy`, `llvm-nm`, `llvm-objdump`, `dtc` (`1.7.0`), Python `3.10+`, `adb`, `fastboot` (`37.0.1-android-tools`), `qemu-aarch64-static`, `qemu-system-aarch64` (`11.1.4`).
- External inputs stored privately in `artifacts/` (never committed): `linux-6.12.tar.xz` (`b1a2562b...`), stock OTA `boot.img`, Debian 13 `busybox-static`, `dash`, and `libc6` `.deb`s (see [M2 Report](docs/milestones/M2-ram-bringup.md#5-host-reproducibility-build--qemu)).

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
- [`docs/audio/AUDIO_HARDWARE_AND_BRINGUP.md`](docs/audio/AUDIO_HARDWARE_AND_BRINGUP.md) — ADSP/remoteproc, `sdm660-snd-card-skush`, AW88194 (`0x34`), firmware, Linux 6.12 backports, and `pm660_l6` cross-subsystem dependency
- [`docs/audio/AUDIO_VALIDATION_PLAN.md`](docs/audio/AUDIO_VALIDATION_PLAN.md) — staged RAM-only hardware validation runbook for Kon-Tiki 2 speaker playback
- [M2 overview](docs/milestones/M2-ram-bringup.md) — probe results, DT memory/USB audit and host build outline
- [M2 diagnostic evidence](docs/milestones/M2-evidence.md) — idmap and FDT controls, QEMU traces, physical boot timeline and the original full lab record
- [`docs/milestones/M2-handoff.md`](docs/milestones/M2-handoff.md) — Hardware RAM-boot safety protocol, single-process Fastboot verification, and manual recovery guide
- [`tools/boot/`](tools/boot/):
  - `sdm636-onyx-kontiki2-review.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — minimal RAM-only DTS (`qusb2phy0`/`usb3_dwc3` high-speed peripheral; `sdhc_*`/`mdss`/`gpu`/`remoteproc_*` disabled)
  - `sdm636-onyx-kontiki2-audio.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — isolated ADSP + `SECONDARY_MI2S_RX` + AW88194 (`@34`, GPIO 65 reset) speaker bring-up DTS (`gpio-reserved-ranges = <0 65>, <66 48>`)
  - `mainline-probe.config` — minimal `allnoconfig` fragment (`69` options, block/MMC/DRM/MSM serial disabled, `PANIC_TIMEOUT=10`)
  - `audio.config` & `audio-modules.config` — built-in (`=y`) RAM-only and Debian 13 modular (`=m`) ADSP/QDSP6/SM8250/AW88194 kernel config fragments
  - `patches/0001..0007` — Linux `6.12` backport patches (`qcom_pd_mapper` SDM630/SDM636 match, `gcc-sdm660` LPASS/CDSP vote clocks & GDSCs, `sdm630.dtsi` APR PD & `lpass_smmu` clocks, `q6afe`/`q6asm-dai` reliability fixes, `sm8250` `qcom,sdm660-sndcard` + `SECONDARY_MI2S_RX` shutdown fix, `aw88194` smart PA driver, Kon-Tiki 2 audio DTS)
  - `build_mainline_boot.py`, `build_ram_probe.py`, & `test_audio_build.py` — legacy v0 image packagers (`5` unit tests) and audio DTS/config/patch/UCM2 checks (`3` unit tests)
  - `audio-diag.sh` — read-only on-device ADSP/remoteproc/I2C/ALSA diagnostic script
  - `ram-init.sh`, `syscall_smoke.c`, `sctlr-roundtrip.S` — minimal PID 1 USB NCM/HTTP watchdog init (`100 s`), `getrandom`/`futex` check, and idmap MMU roundtrip probe
- [`tools/audio/`](tools/audio/):
  - `ucm2/` & `asound-speaker-init.sh` — minimal ALSA UCM2 profile (`Onyx-KonTiki2.conf`, `HiFi.conf`) and `amixer` speaker routing script for Debian 13

## Licensing & Attribution

- Original host utilities and tests in `tools/boot/` are **MIT**; see [`LICENSE`](LICENSE) and file-level SPDX notices.
- Kernel DTS and config are **GPL-2.0-only**; see [`COPYING`](COPYING) and their SPDX notices. Third-party Linux source is not included.
- Original documentation is **CC-BY-SA-4.0**; see [`LICENSE-DOCS`](LICENSE-DOCS). These licenses do not cover third-party firmware, binaries or cited source material.

## Related KontikiOS Repositories

- [`KontikiOS/kontikios`](https://github.com/KontikiOS/kontikios) — OS architecture, roadmap, Debian feasibility, and safety invariants
- [`KontikiOS/hw-discovery`](https://github.com/KontikiOS/hw-discovery) — Hardware specifications, stock boot chain, partition layout, and OTA analysis
- [`KontikiOS/edl-discovery`](https://github.com/KontikiOS/edl-discovery) — Qualcomm EDL recovery, backups, and bounded write/restore validation
