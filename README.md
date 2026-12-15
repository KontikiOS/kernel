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
| [TLMM GPIO105](docs/milestones/M4-gpio.md) & [`GPIO_MAP.md`](docs/hardware/GPIO_MAP.md) | `lid_probe` + DT/config + watcher/reboot offline tests pass (`12/12`) | **Confirmed (`Exp 1` & `Exp 2`, 30-min soak):** `<8 4>` boots cleanly; all 110 lines (`0–7, 12–113`) read safely; `EV_SW`/`SW_LID` transitions (`SW_LID=1/0`, IRQ 41 `0->4`) + `up=1956.90 s` stable; Android ADB returned |
| Debian 13 ARM64 `dash` + `libc6` + `syscall_smoke` (`getrandom`/`futex`) | **Confirmed** (`konos-debian13-dash-ok`, `konos-syscall-smoke-ok`) | **Not run on device** |
| [Frontlight, physical buttons and power-button LED](docs/milestones/M6-peripherals.md) | Offline Linux 6.12 build and DTB checks | **Not run on device** |
| E-Ink (`ED078KH4`), touchscreen, Wi-Fi/BT | Not modeled in QEMU (`virt`) | **Disabled / Not yet verified on mainline** |

---

## Build Prerequisites, Toolchain & Boot Procedure

### Toolchain & Prerequisites (Host Build)
- Tested host toolchain: **`clang` `23.1.5` (`LLVM=1`)**, `lld`, `llvm-objcopy`, `llvm-nm`, `llvm-objdump`, `dtc` (`1.7.0`), Python `3.10+`, `adb`, `fastboot` (`37.0.1-android-tools`), `qemu-aarch64-static`, `qemu-system-aarch64` (`11.1.4`).
- External inputs stored privately in `artifacts/` (never committed): `linux-6.12.tar.xz` (`b1a2562b...`), stock OTA `boot.img`, Debian 13 `busybox-static`, `dash`, and `libc6` `.deb`s (see [M2 Report](docs/milestones/M2-ram-bringup.md#5-host-reproducibility-build--qemu)).

### Host Unit Tests & Current Boot Workflow
```sh
# Integrated build pipeline (develop): one command per profile, see docs/integration/
python3 tools/kbuild/kbuild.py profiles -v
python3 tools/run_offline_tests.py            # full gate: fails on missing inputs, never skips
python3 tools/kbuild/kbuild.py release integrated
```
**Status of this branch (`integration/final-consolidation`):** single offline-verified integration candidate (191 offline tests, all profiles built). The only hardware-verified image is the older `integrated` `2059c73d…bf40f`; the `integrated` built here (`7a4893e4…`) carries the storage-audit guard fix and needs a hardware regression run. FT5436 ENXIO, E-Ink HV, active DVFS and suspend remain open/blocked. See [docs/integration/BRANCH_STATUS.md](docs/integration/BRANCH_STATUS.md), [INTEGRATION_MANIFEST.md](docs/integration/INTEGRATION_MANIFEST.md) and [NEXT_HARDWARE_SESSION.md](NEXT_HARDWARE_SESSION.md).
`tools/boot/build_ram_kernel.sh` is deprecated and exits unless `KONTIKI_LEGACY_BUILD=1`. Integration architecture, profiles, power rails, the hardware runbook and the subsystem status table: [`docs/integration/`](docs/integration/README.md).
- **Physical RAM-only boot safety rules:** Never use `fastboot flash` or `erase`. Always check `adb` state (`Kon_Tiki2`, `sys.boot_completed=1`, `13752`), apply the host USB `18d1:d00d:k` quirk *before* Fastboot connects if separate `getvar` calls stall, query `fastboot getvar unlocked getvar product` in a **single** process, and observe the full procedure in [M2 Handoff & Recovery Guide](docs/milestones/M2-handoff.md).
- **Manual recovery from unresponsive probe or `05c6:900e`:** Hold **Power ~20 s** until hardware reset, release, wait a few seconds, then hold **Power ~3 s** to boot back into stock Android, and confirm `adb get-state` before any further step. Keep an off-host EDL backup (`KontikiOS/edl-discovery`) before testing hardware.

---

## Repository Structure

- [`docs/hardware/GPIO_MAP.md`](docs/hardware/GPIO_MAP.md) — Complete 114-line Kon-Tiki 2 TLMM GPIO map, subsystem pinouts, and protected-range analysis
- [`docs/milestones/M4-gpio.md`](docs/milestones/M4-gpio.md) — M4 TLMM hang root cause, diagnostic patch, `GPIO105` Hall measurements, and `SW_LID` bring-up
- [`docs/research/mainline-feasibility.md`](docs/research/mainline-feasibility.md) — Linux 6.12 `sdm636.dtsi` vs Note Air 1 (`GlassineOS/linux`) and Kon-Tiki 2 subsystem portability assessment
- [`docs/audio/AUDIO_HARDWARE_AND_BRINGUP.md`](docs/audio/AUDIO_HARDWARE_AND_BRINGUP.md) — ADSP/remoteproc, `sdm660-snd-card-skush`, AW88194 (`0x34`), firmware, Linux 6.12 backports, and `pm660_l6` cross-subsystem dependency
- [`docs/audio/AUDIO_VALIDATION_PLAN.md`](docs/audio/AUDIO_VALIDATION_PLAN.md) — staged RAM-only hardware validation runbook for Kon-Tiki 2 speaker playback
- [`docs/research/eink-driver-readiness.md`](docs/research/eink-driver-readiness.md) — earlier offline assessment (superseded; kept for the record)
- [`docs/research/eink-k2-stack.md`](docs/research/eink-k2-stack.md) — the `experimental-eink` display stack (MDSS/DSI + TC358762 + MAX17135 + SEPDC tools), fail-closed HV policy and remaining blockers; [staged hardware runbook](docs/research/eink-bringup-runbook.md)
- [M2 overview](docs/milestones/M2-ram-bringup.md) — probe results, DT memory/USB audit and host build outline
- [M2 diagnostic evidence](docs/milestones/M2-evidence.md) — idmap and FDT controls, QEMU traces, physical boot timeline and the original full lab record
- [`docs/milestones/M2-handoff.md`](docs/milestones/M2-handoff.md) — Hardware RAM-boot safety protocol, single-process Fastboot verification, and manual recovery guide
- [`docs/milestones/M5-cpufreq-thermal.md`](docs/milestones/M5-cpufreq-thermal.md) — M5 CPU frequency scaling, OPP, RPM-SMD, regulator & thermal analysis (`Stage 1` `VERIFIED_DEVICE`: `qcom-rpmpd`, 11 thermal zones, PM660 VADC live)
- [`docs/milestones/M5-stage2-dvfs.md`](docs/milestones/M5-stage2-dvfs.md) — M5 Stage 2 SDM636 OSM/CPRh research (`OFFLINE`): factory/stock register map, 5-field LUT decode, TZ-ownership analysis, read-only `experimental-dvfs-ro` diagnostic (patch 0015); active scaling `BLOCKED` pending hardware readback
- [`docs/milestones/M6-peripherals.md`](docs/milestones/M6-peripherals.md) — M6 frontlight, physical buttons and power-button LED (offline only)
- [`docs/milestones/M8-battery.md`](docs/milestones/M8-battery.md) — M8 monitor-only battery/FG/charger analysis: factory PMIC peripherals, 3150 mAh profile, read-only FG backport, charger probe-write blocker (offline-verified, no device boot)
- [`docs/milestones/M8-charger.md`](docs/milestones/M8-charger.md) — M8 Stage 2 monitor-only SMB2 charger (`charging-monitor` profile; active charging deliberately not integrated)
- [`docs/milestones/M9-idle-rtc-wakeup.md`](docs/milestones/M9-idle-rtc-wakeup.md) — M9 retention-only PSCI cpuidle + PM660 RTC (`idle-safe` profile; deep idle deliberately not integrated)
- [`tools/boot/`](tools/boot/):
  - `sdm636-onyx-kontiki2-review.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — preserved recovery RAM-only DTS (`<0 114>`; `qusb2phy0`/`usb3_dwc3` high-speed peripheral; `sdhc_*`/`mdss`/`gpu`/`remoteproc_*` disabled)
  - `sdm636-onyx-kontiki2-tlmm-diag.dts` & `sdm636-onyx-kontiki2-lid.dts` — verified `<8 4>` TLMM reservation and `EV_SW`/`SW_LID` `gpio-keys` DTS
  - `sdm636-onyx-kontiki2-opp-thermal.dts` & `opp-thermal.config` — Stage 1 M5 `PM_OPP` / `qcom-rpmpd` / `tsens-v2` / `pm660` thermal DTS + config (`<8 4>` preserved)
  - `sdm636-onyx-kontiki2-peripherals.dts`, `peripherals.config` & `patches/0002-backlight-lm3630a-vdd-supply.patch` — M6 peripherals and consumer-managed frontlight VDD
  - `sdm636-onyx-kontiki2-battery.dts`, `battery.config`, `battery-diag.sh`, `patches/0002-power-supply-qcom-pm660-fg-monitor.patch` — M8 monitor-only FG (read-only backport) + RRADC, `simple-battery` 3150 mAh; SMB2 charger disabled
  - `mainline-probe.config`, `tlmm-diag.config`, `lid.config` — `allnoconfig` fragments (block/MMC/DRM/MSM serial/autosleep disabled)
  - `patches/0001-pinctrl-msm-tlmm-diag.patch` — opt-in single-pin TLMM MMIO read diagnostic (`CONFIG_PINCTRL_MSM_TLMM_DIAG`)
  - `build_mainline_boot.py` & `build_ram_probe.py` — legacy v0 image packagers
  - `ram-init.sh`, `syscall_smoke.c`, `lid_probe.c`, `tlmm-diag.sh`, `lid-diag.sh`, `opp-thermal-diag.sh`, `watch_ncm_ssh.sh`, `ssh_reboot_android.sh`, `sctlr-roundtrip.S` — init/diagnostics, NCM watcher/reboot, and QEMU/host helpers
  - `sdm636-onyx-kontiki2-review.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — minimal RAM-only DTS (`qusb2phy0`/`usb3_dwc3` high-speed peripheral; `sdhc_*`/`mdss`/`gpu`/`remoteproc_*` disabled)
  - `sdm636-onyx-kontiki2-emmc-ro.dts`, `emmc-ro.config`, `patches/0001-mmc-add-fail-closed-read-only-guard.patch` / `patches/0002-kontiki2-emmc-ro-dts.patch`, `emmc-qemu-virt.config`, `emmc_ro_adversary.c`, and `test_emmc_ro_qemu.sh` — isolated read-only eMMC bring-up DTS, config fragment, Linux 6.12 `CONFIG_MMC_RO_GUARD` patch, and QEMU virtual eMMC adversarial test harness (QEMU-verified only; unverified on physical hardware)
  - `sdm636-onyx-kontiki2-wireless.dts` (`SPDX-License-Identifier: GPL-2.0-only`) — isolated Kon-Tiki 2 WCN3990 Wi-Fi/BT RAM-boot DTS (`remoteproc_mss`, `wifi@18800000`, `blsp2_uart1` Bluetooth, `gpio-reserved-ranges = <0 114>`, `sdhc_*`/`mdss` disabled)
  - `mainline-probe.config` — minimal `allnoconfig` fragment (`69` options, block/MMC/DRM/MSM serial disabled, `PANIC_TIMEOUT=10`)
  - `wireless.config` & `wireless-modules.config` — built-in (`=y`) and Debian 13 modular (`=m`) WCN3990/ath10k/hci_qca/QMI/QRTR/IOMMU kernel config fragments
  - `patches/0001..0003` — Linux `6.12` backport patches (`qcom_pd_mapper` SDM630/SDM636 match, `sdm630.dtsi` WCN3990 node, Kon-Tiki 2 wireless DTS)
  - `build_mainline_boot.py`, `build_ram_probe.py`, & `test_wireless_build.py` — legacy v0 image packagers (`4` unit tests) and wireless DTS/config/patch checks (`3` unit tests)
  - `wireless-diag.sh` — read-only on-device Wi-Fi/Bluetooth/remoteproc/QRTR/IOMMU diagnostic script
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
