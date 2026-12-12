# M2 — RAM-Only Linux Mainline Bring-Up Log

**Period:** `2026-12-11` – `2026-12-12` · **Target:** ONYX BOOX Kon-Tiki 2 (`Kon_Tiki2`, Android 10 `3.3.2-mc`, build `13752`, unlocked bootloader `sdm660` / `unlocked=yes`).
**Scope:** Strictly RAM-only `fastboot boot` probes with zero persistent flash writes (`CONFIG_BLOCK=n`, `CONFIG_MMC=n`, `sdhc_1`/`sdhc_2`/`mdss` disabled in review DTS). Magisk and EDL backups are separate workflows (`KontikiOS/edl-discovery`).

> [!IMPORTANT]
> **QEMU vs. Physical Hardware Boundary:**
> - **Host QEMU 11.1.4 (`virt`) verified:** Full `Image.gz` (`Linux 6.12` `LLVM=1`), built-in `initramfs` (`tools/boot/ram-init.sh` → `konos-ram-probe-v1 pid=1 uid=0`), Debian 13 ARM64 dynamic `dash` (`konos-debian13-dash-ok`), `getrandom(2)`/`futex(2)` (`konos-syscall-smoke-ok`), and 100 s watchdog reboot. QEMU does **not** emulate Kon-Tiki 2 ABL, SDM636 PMIC/USB PHY, or E-Ink.
> - **Physical Kon-Tiki 2 (`VERIFIED_DEVICE`):** [Linux 6.12 reached `/init` as PID 1 and served HTTP over USB NCM](M2-evidence.md#physical-init-and-usb-ncm) from RAM. The watchdog returned to stock Android without Power. Debian rootfs and SSH were not tested.
> - **Historical stop:** Unmasked `diag-ng0-init-v4`, `predev` and `presubsys` showed `05c6:900e`. Do not repeat them. The successful probe reserves all 114 TLMM lines in the DTB; individual inaccessible GPIOs are still unknown.

---

## 1. Initial RAM Probe Baseline (`v1` Stock Payload)

- **Stock control (`18:50:58 UTC`, `VERIFIED_DEVICE`):** Re-verified OTA `boot.img` (`12,973,352` B, `bfb6f6e5...`); `fastboot boot` returned `OKAY` and booted stock Android (`uptime 19.70 s`).
- **Stock kernel + appended DTB inspection (`VERIFIED_SOURCE`):** `tools/root/inspect_image.py` + `tools/discovery/inspect_boot.py` confirmed identical `Image` (`35,285,000` B, SHA-256 `13980d0b2c3922fd9cc726cb189173616e3c39f3305852d7212af331cb49a412`), `gzip` payload (`12,965,103` B, `bc7a1e37...`), and DTB (`300,808` B, SHA-256 `f41ce09a488883e0ec7df9433340e401c29bb9b4562c26edbe38330a796d4f12`).
- **BusyBox static initramfs (`v1`):** Built from Debian 13 ARM64 `busybox-static_1:1.37.0-6+b9_arm64.deb` (`c833be48abfa16bc19c4966ec93e289ff1ce5d2f1476cad3a57bd105378cd15c`, verified via Debian Archive `InRelease` + `readelf` no `PT_INTERP`) using `tools/boot/build_ram_probe.py`. Added `rdinit=/init konos_probe=1`, initramfs size `1,016,900` B (`konos-ram-probe.img` `5ec1395e9f95b997bd17f2ad2e54cf42ae8142a24a6a38dc0c8de0e98670cbc1`).
- **Physical `v1` run (`18:53:59–18:54:34 UTC`, `VERIFIED_DEVICE`):** `fastboot boot` → `Sending`/`Booting OKAY`, booted stock Android in `19.82 s` (faster than 100 s probe watchdog). Live DT `/chosen/bootargs` showed `konos_probe=1`, `rdinit=/init`, **and `skip_initramfs`**, while `linux,initrd-end - linux,initrd-start == 1,016,900 B` — proving ABL accepts unsigned legacy v0 images and passes the external ramdisk range, but `skip_initramfs` causes the stock kernel to bypass external initramfs (`LineageOS` `init/initramfs.c`).

---

## 2. Linux `6.12` Mainline `Image.gz` + Review DTS (`v2`–`v4`)

- **Upstream kernel input (`VERIFIED_SOURCE`):** `linux-6.12.tar.xz` (`b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb`, PGP verified via kernel.org WKD Greg Kroah-Hartman `647F28654894E3BD457199BE38DBBDC86092693E`), compiled with `ARCH=arm64 LLVM=1` (`clang 23.1.5`) + `CONFIG_INITRAMFS_SOURCE` so built-in `initramfs` runs even when `skip_initramfs` is set.
- **DT memory & USB PHY audit (`VERIFIED_DEVICE` + `VERIFIED_SOURCE`):**
  - Stock Android reports two RAM banks totaling `3,197,894,656` B; all 10 `reserved-memory` ranges fit cleanly (`splash_region` length in live DT is `0x2300000` vs `0x23ff000` in OTA DTB at same base).
  - USB2 PHY regulators mapped from stock DT: `PM660L L1` (`800–925 mV`), `PM660 L10` (`1.78–1.95 V`), `PM660L L7` (`2.70–3.125 V`).
  - [`tools/boot/sdm636-onyx-kontiki2-review.dts`](../../tools/boot/sdm636-onyx-kontiki2-review.dts): strips out-of-range `zap_shader_region`, retains `15` `no-map` regions covering `stock-memory-v1.json`, configures `&qusb2phy0` + `&usb3_dwc3` (`high-speed`, `dr_mode="peripheral"`, `qcom,select-utmi-as-pipe-clk`, no `extcon` → `sw_vbus` override), and disables `usb3_qmpphy`, `usb2`, `sdhc_1`, `sdhc_2`, `mdss`, `adreno_gpu`, `venus`, `remoteproc_mss`, `adsp_pil`.

| Build | Image SHA-256 (`konos-mainline-probe.img`) | Key Configuration / Changes | Device Outcome (`VERIFIED_DEVICE`) |
|---|---|---|---|
| `mainline-debian` | `Image.gz`: `6028a7a0...` | Embedded `dash` + `libc6` + `syscall_smoke` + `ram-init.sh` | **QEMU only:** `konos-debian13-dash-ok`, `konos-syscall-smoke-ok`, `pid=1 uid=0`, 100 s reboot (`0`). |
| `mainline-boot-v2` | `8b9dfd42e6d4b4b375e420ea2ec0c78a69caaa0246a7be8004b35e273a92cdad` (`4,096,000` B) | First BOOX `6.12` probe (`VA_BITS_52`, `splash@9d400000`) | `19:52:20 UTC`: `OKAY`, hung >140 s; manual Power reset restored Android (`console-ramoops-0` created). |
| `mainline-boot-v3` | `05bd1dc7f3655e57865e59d8c356ba9ddbd5498ac5608559e95ecc7a26db1784` (`4,112,384` B, DTB `30dbd98f...`) | `splash_region@9d400000`, `ARM64_VA_BITS_48`, `RELOCATABLE=y` | `21:12:00 UTC`: `OKAY`, hung ~140 s; manual Power reset restored Android (`pstore` empty). |
| `mainline-boot-v4` | `a2827980a340555e9b56b894381be2f8eec06512b02fedafd66266b8e1d1470f` (`4,108,288` B, `Image.gz` `812611fe...`, `Image` `366b2987...`) | Disabled `CONFIG_SERIAL_MSM` (avoid early UART2 clock spin in `__msm_console_write`), set `CONFIG_PANIC_TIMEOUT=10`, clean cmdline `rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10` | No NCM or Android in ~140 s; isolated early-boot diagnosis started from `Image.v4`. |

---

## 3. Physical Early-Boot & MMU Boundary Isolation (`Image.v4` Instrumentation)

For the full-size v4 series, the **original uncompressed** `Image.v4` is `7,534,600` B, SHA-256 `366b29878900f4dfc44de3e1b753423debde5d12bacacfb1e999921156ea933c`, header `image_size=0x7a0000`. The table identifies **packed boot images**, not the original Image. Earlier standalone controls used different payloads. The final `diag-ng0-init-v4` has no reset marker.

| Probe | Checkpoint / Patch (Offsets relative to `_text`) | Boot SHA-256 | Hardware Outcome (`VERIFIED_DEVICE`) |
|---|---|---|---|
| `psci-stub-boot` | Standalone minimal ARM64 Image issuing PSCI `SYSTEM_RESET` | `6aff5c4ed241467c13bd0f81fed4bf7d19bc5c3c9d3afc8cbc95945637f0969f` | Returned Android USB at `25 s` without Power |
| `diag-kinit-boot` | `emergency_restart()` after `kthreadd_done` | `e6a36b177b610244cb37bb758cf43ced9008cdcede4bb0342f4d94ba1c7f1c06` | No NCM or Android; reset handler unverified |
| `diag-startk-boot` | `emergency_restart()` after `setup_arch()` | `6866245fdaabc7d211ee649d6d0375579ce1bf2a9f3cff9ec84b313b05ab0463` | No NCM or Android in ~60 s; reset handler unverified |
| `diag-startkernel-smc` | Direct `smc #0` at `start_kernel()` entry (`22:04 UTC`) | `c9994f13c9d9085e917ca7dfb422b9a26936f325892f645cbf2fb50683e241a5` | Hung `65 s+`; manual Power reset |
| `diag-primary-entry-v4` | `52 B` reset stub at `primary_entry` (`+0x3d4038`) | `c68c1c72d4f499f572a2366a851da6a1c6b9a756a88f031c18d5c9fba03049e2` | **Returned Android (`26 s`, `22:20:52 UTC`)** |
| `diag-pre-mmu-v4` | Reset stub before `__enable_mmu` in `__primary_switch` (`+0x3d43fc`) | `c554989d2946b658ea57f24b31bed6a22e7fe1bf9c2c2a39a4c946eed6c79bc3` | **Returned Android (`27 s`, `22:28:10 UTC`)** |
| `diag-post-mmu-v4` | `__enable_mmu` return (`+0x3d4408`) checked `EL1` + `SCTLR.M=1` at `+0x3d4540` | `c0477fdfc1445c63a8a86af938c2b557d0ed7c830252c0648601ddf8e3ffa5a9` | Hung `75 s`; manual Power (`22:52:41 UTC`) |
| `diag-pre-sctlr-v4` | Branch at `msr SCTLR_EL1, x0` (`+0x3d43b8` → `+0x3d4540`) after `TTBR0/1`+`isb` | `07c8453d3854dcc105931ed17ecc2922d0f1d6cee537ff9f9ab3e1e161a764af` | **Returned Android (`27 s`, `23:07:20 UTC`)** |
| `diag-sctlr-roundtrip-v4` | [`tools/boot/sctlr-roundtrip.S`](../../tools/boot/sctlr-roundtrip.S): check `M: 0 → 1 → 0`, restore, reset | `2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21` | Hung `75 s` (`2026-12-12 14:00:57 UTC`); manual Power |
| `diag-sctlr-noi-v4` | Same roundtrip with `I=0, M=C=1` | `4f1ff6b840303ab9959a8381f3418bfc4c8e1d55502ba005f7ffaa0eaac33b19` | Hung `75 s` (`14:18:37 UTC`); manual Power |
| `diag-sctlr-nom-v4` | Same roundtrip with `M=0` (translation disabled) | `cbef75557063c3aa888811b623d53557552f16e6a3e2066857e71a86ad08236e` | **Returned Android (`26.18 s`, `14:36:15 UTC`)** |
| `diag-sctlr-noc-v4` | Same roundtrip with `M=1, C=I=0` | `24d69a5d3b2b366e8431876cfb005c97ad6306cdd4dd5d073b9f9eb2077f906b` | Hung `75 s` (`14:45:18 UTC`); manual Power |
| **`diag-idmap-ng0-v4`** | Zeroed uninitialized BSS read (`arm64_use_ng_mappings` at `+0x3e5344`) in `create_init_idmap`, `M=C=I=1` | `ffff0f7deb47a3765dc50c38bf825618932fc8440bb2e1e245932e71c57fd92c` | **Returned Android (`26.68 s`, `14:55:25 UTC`)** |
| **`diag-ng0-pre-ret-v4`** | `ng0` executing full `__enable_mmu` through `ic iallu` + barriers | `f9b0f8aa475c1403a55c8deee70e2520f1a9991f80846f381a03a18571473473` | **Returned Android (`25.29 s`, `15:06:25 UTC`)** |
| **`diag-ng0-post-ret-v4`** | Normal `ret` from `__enable_mmu`, marker at return address `+0x3d4408` | `71bef18ce73698ff3d03f08f518d3be8ce87f65f2fe2f6a4095051994e48b1c0` | **Returned Android (`26.22 s`, `15:16:57 UTC`)** |
| **`diag-ng0-post-map-v4`** | Zeroed 2nd early BSS read (`+0x3e4eb0`), marker after `__pi_early_map_kernel` (`+0x3d4420`) | `91f6647c4066b3160209d0d44100beb39e6a23f1daba6bc2ee9670f49660e9cf` | **Returned Android (`25.21 s`, `15:27:52 UTC`)** |
| **`diag-ng0-high-v4`** | Entered high VA `__primary_switched` after `bti c`, branched back to idmap via `x16` | `1de5ad053eaf3da96c84766a1118de73ec3fe999cf07a5cb125a7f397b054548` | **Returned Android (`26.28 s`, `15:36:07 UTC`)** |
| **`diag-ng0-start-v4`** | Full `__primary_switched` + `finalise_el2`, marker replacing first instruction of `start_kernel` (`+0x3e02b4`) | `72edfb3ec4c6c17b7a1fa7ce888ca48a9bcbc9438c43734d79791fb3b92b278d` | **Returned Android (`26.26 s`, `15:48:24 UTC`)** |
| **`diag-ng0-init-v4`** | Full `Image.v4` with only the 2 early BSS reads (`+0x3e5344`, `+0x3e4eb0`) zeroed; no marker | `b52c332964d20669f7abd8850253f741388b530876b59c85fcafabb372cd0974` | `15:53:51 UTC`: `t=89.88 s` enumerated USB `05c6:900e` (no NCM/Android in `170 s`); Power restored Android (`15:57:58 UTC`). |
| **`diag-ng0-params-v4`** | Moved `br x27` from `start_kernel` entry to `+0x3e30ec` inside `setup_arch` | `51ceff15ea7f99451449b61d4dee05f9f6fee131bdf961e9e51359d3d5833d2d` | `19:55:43 UTC`: both `OKAY`, exit 0; stock Android verified in `26.24 s` without Power. |
| `diag-ng0-noid-v4` | [Inline PSCI](M2-evidence.md#virtual-reset-markers) at `+0x3e3194` after `cpu_uninstall_idmap()` | `146202e9018cb9508163e20809fe1fc9c5606ae51778bff85c0a0e769c7d799f` | `20:02:10 UTC`: Android verified in `26.25 s` without Power. |
| `diag-ng0-arch-v4` | Inline PSCI at `+0x3e0308`, return from `setup_arch()` | `15f1c8a00a35a9ec099f5c6648846458cc3ee1eb761708650206b32d0afaabc8` | `20:04:19 UTC`: Android verified in `26.67 s` without Power. |
| `diag-ng0-preirq-v4` | Inline PSCI at `+0x3e0418`, before `init_IRQ()` | `1e6bc4e326b173b860e4cc7e4576f49b13e80ec2aa5cd69a462137a4d049bbd4` | `20:05:48 UTC`: Android verified in `26.69 s` without Power. |
| `diag-ng0-unmask-v4` | Inline PSCI at `+0x3e0448`, instead of enabling local IRQs | `426e90aa0308496a7175d50dbe14c0457d28b4f8835e13631b700223d27f264e` | `20:07:23 UTC`: Android verified in `26.68 s` without Power. |
| `diag-ng0-rest-v4` | Inline PSCI at `+0x344368`, `rest_init()` entry | `0210d8f0c7cd2c094b2c50d818f5fa3bb7ca7163008b508507eaeeb0eddbcfdc` | `20:08:41 UTC`: Android verified in `26.21 s` without Power. |
| `diag-ng0-presmp-v4` | Inline PSCI at `+0x3e0e28`, before `smp_init()` | `7f62e1747d10fed58258bebd55fa4d57ee2560a76e3a90dcf20dcb80220b9d71` | `20:10:12 UTC`: Android verified in `26.68 s` without Power. |
| `diag-ng0-basic-v4` | Inline PSCI at `+0x3e0e3c`, before `do_basic_setup()` | `b9de0377eb63ae1ea2462b6ff09394cca69c0942c0ea195d929ea34be221d345` | `20:11:28 UTC`: Android verified in `25.74 s` without Power. |
| `diag-ng0-predev-v4` | Levels 0–5 only, inline PSCI at `+0x3e0e40` | `dae196fff6701e3fc2716de3ab747d58a30d9d9bc022ad4908c4531873ae4f1f` | `20:13:11 UTC`: no Android in 75 s, `05c6:900e` observed by +93.25 s. **Stop.** |
| `diag-ng0-presubsys-v4` | Levels 0–3 only, same marker at `+0x3e0e40` | `2ea83379852bd508d110345d8156ac06aa86c13651861802ea732a5044dbe533` | `20:25:37 UTC`: `05c6:900e` at +89.88 s, no Android in 120 s. **Stop.** |
| `diag-ng0-preloop-v4` | [Skip `do_initcalls()`](M2-evidence.md#prelude-control), same marker at `+0x3e0e40` | `9d785b4947e8eb15e695ee509947a338d30e3a66e8496a2b1e35322475c3b287` | `20:30:01 UTC`: Android verified in `26.74 s` without Power. |
| `diag-ng0-prepostcore-v4` | [Levels 0–1 only](M2-evidence.md#splitting-the-first-57-entries), 28 entries | `f1683f4ac54f5326d5c0a9a6538caabe8b0cfbb5946ee8febd9010f0b8637146` | `20:31:41 UTC`: Android verified in `26.67 s` without Power. |
| `diag-ng0-prearch-v4` | Levels 0–2 only, 45 entries | `c709103a54acc93e7b821936b447197f27c8bd8335d2711cb69666c129b1b8a6` | `20:33:43 UTC`: Android verified in `26.69 s` without Power. |
| `diag-ng0-arch6-v4` | First 6 of 12 `arch` entries, 51 total | `95f53f8fa3810bd77941acbf2cc3897cb44b7a727b6fd826d692070e8c5c8081` | `20:35:34 UTC`: Android verified in `25.75 s` without Power. |
| `diag-ng0-arch9-v4` | First 9 of 12 `arch` entries, 54 total | `710892191c0c4c72f7f7e8d8e31c0c837e3a4cbc499be8267274f91e91b82014` | `20:36:58 UTC`: Android verified in `26.75 s` without Power. |
| `diag-ng0-arch11-v4` | First 11 of 12 `arch` entries, 56 total | `2ce7715d5aca82deb9ca08fe91cb40ea672f19707f2e27705ad1b15ea236e0ad` | `20:38:21 UTC`: Android verified in `26.69 s` without Power. |
| `diag-ng0-nopop-v4` | All 57 entries, [skip default platform population](M2-evidence.md#default-platform-population) | `a4bb455e83af99304358bc4cd39784ccb34fc3f95d3426b47d635785f4a1cdac` | `20:40:33 UTC`: Android verified in `26.23 s` without Power. |
| `diag-ng0-rootonly-v4` | All 57 entries, root children without bus recursion | `2de1c28117801165afc8f0c81f9f638c10ae3c923f178a61b56a0a3f4a9aa595` | `20:42:22 UTC`: Android verified in `26.69 s` without Power. |
| `diag-ng0-defergcc-v4` | Full recursion, [defer GCC only](M2-evidence.md#defer-gcc-only) | `11e5d4cef18154a45f69a362b1542b07944cf99be47208df487bff7e55a2bfca` | `20:51:18 UTC`: `05c6:900e` at +89.88 s, no Android in 120 s. **Stop.** |
| `diag-ng0-deferpin-v4` | Full recursion, [defer pinctrl only](M2-evidence.md#defer-pinctrl-only) | `019552e31994253faed5433e38ce9637aae9ac5742673042799fa2266ef36c93` | `20:55:09 UTC`: Android verified in `26.69 s` without Power. |
| `diag-ng0-nodirread-v4` | [Replace only the GPIO direction read](M2-evidence.md#gpio-direction-reads) | `7a7eef691ab81ef117cd118250bd0372549824b771496439d02107dd33513ae3` | `20:57:28 UTC`: Android verified in `26.73 s` without Power. |
| `diag-ng0-maskgpio-v4` | Levels 0–3, [reserve all TLMM lines via DTB](M2-evidence.md#reserve-tlmm-gpios-in-the-probe-dtb) | `be0e6ac241b8d5264bd32ccb3a2678a1dc899012d81b6c6c35f9b3475485015f` | `21:00:59 UTC`: Android verified in `25.74 s` without Power. |
| `diag-ng0-maskpredev-v4` | Levels 0–5 with the same TLMM mask | `b93a9ec5c7297cf3d8141c337e2ad82aea381f41ce676a21b255997483c761e1` | `21:02:36 UTC`: Android verified in `25.72 s` without Power. |
| `diag-ng0-maskprelate-v4` | Levels 0–6 with the same TLMM mask | `d03fe40cd1ab22b1a7259aa94c3a16d86f4106a82ba0e725b954fde0d19ea183` | `21:04:17 UTC`: Android verified in `26.78 s` without Power. |
| `diag-ng0-maskall-v4` | All levels with the same mask, [PSCI before waiting for initramfs](M2-evidence.md#all-initcalls-with-the-tlmm-mask) | `0d7f50a0f7c0db5a07ae4045e15895f44591e8503ede96fe7f6dddf9ea32d2af` | `21:11:20 UTC`: Android verified in `26.82 s` without Power. |
| `diag-ng0-maskinit-v4` | Same mask, [no PSCI marker](M2-evidence.md#physical-init-and-usb-ncm) | `932a95ed089985c5da304315019e846e7f686867a6a738df4fb3abef2765505f` | `21:44:08 UTC`: USB NCM at +2.01 s, HTTP confirmed PID 1, stock ADB at +126.66 s without Power. |
| `ssh-board` | [SSH/SFTP probe with the TLMM mask and watchdog](M2-ssh-debian.md#first-physical-attempt-fastboot-transfer-interrupted) | `73de75b47123d3164079ec6e91994b03335730ff2dd488fb53f8f67f78f8ce16` | `22:23:21 UTC`: USB disconnected during `Sending`; returned to Fastboot, no Linux marker. Stock ADB verified after `fastboot reboot`. |
| `ssh-board-xz` | [Same SSH archive bytes after decompression, unchanged masked DTB](M2-ssh-debian.md#smaller-ssh-image-and-physical-result) | `47cd24feb0c5520eeff1d1580fa0b4ba3d51c913fb14ce029749ac63276d8736` | `22:43:34 UTC`: Fastboot OKAY, USB NCM and SSH, real PTY, matching 64 KiB SFTP round trip. Stock ADB verified at +33.76 s after the SSH reboot request. |
| `ssh-board-xz-300` | [Same SSH probe with a 300 s watchdog](M2-ssh-debian.md#three-minute-ssh-attempt-and-watchdog-recovery) | `bcace22140bf6284b8308beaffa29173a267d13c6bb233f100d32931e4f0edc6` | `22:55:40 UTC`: Wrong key rejected and 8 CPUs online; sustained SSH timed out. NCM remained enumerated until the watchdog, stock ADB verified at +327.52 s. |
| `ssh-board-xz-300-nm` | [Identical image, host NCM temporarily unmanaged](M2-ssh-debian.md#sustained-ssh-after-isolating-host-networkmanager) | `bcace22140bf6284b8308beaffa29173a267d13c6bb233f100d32931e4f0edc6` | `23:05:05 UTC`: Single SSH session lasted 180.02 s; NCM disappeared at +188.34 s after the SSH reboot request and stock ADB was verified at +212.60 s. |

### Early BSS reads: source defect and QEMU reproduction
**`VERIFIED_SOURCE`:** In Linux `v6.12`, [`arm64_use_ng_mappings`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/cpufeature.c#L114) defaults to `false` in `.bss`, yet the v4 Image reads it twice before clearing `.bss`. The [QEMU controls](M2-evidence.md#why-the-first-translation-failed-in-qemu) show how the byte value and load address affect the result. Neither was measured on BOOX.

---

## 4. Next Steps: Debian 13 ARM64 & Kernel Debug

- See the [rebuild and SSH/Debian follow-up](M2-ssh-debian.md) for the preserved physical control and source build results.
- **Verified offline host rootfs chain:** Extracted Debian 13 `dash` `0.5.12-12` (`ce4c8688...`) and `libc6` `2.41-12+deb13u5` (`0966fc3d...`) with `lib -> usr/lib`, verified via `qemu-aarch64-static` + `qemu-system-aarch64` alongside [`tools/boot/syscall_smoke.c`](../../tools/boot/syscall_smoke.c) (`getrandom`/`futex`).
- **Next bring-up actions:**
  1. Reproduce the successful RAM boot from source with [`363cd2b81cfd`](https://github.com/torvalds/linux/commit/363cd2b81cfdf706bbfc9ec78db000c9b1ecc552). Keep the all-line mask diagnostic until individual GPIOs are verified.
  2. Verify Debian userspace and SSH over the known working NCM link while keeping storage and the display disabled.

---

## 5. Host Reproducibility (Build & QEMU)

Historical host build outline, **not a standalone script**. The [original input manifest and build notes](https://github.com/KontikiOS/kernel/blob/a8cadda5a08a4fd46402a476ae63d243c03c6010/docs/milestones/M2-ram-bringup.md#L1313-L1352) include full Debian package hashes. Use a private working directory under `artifacts/`, resolve `tools/boot` relative to this repository and run kernel build steps in the separate Linux tree. Each packager requires a **new** output directory. No physical device is needed.

```sh
# 1. Unit tests for image packagers
python3 -m unittest discover -s tools/boot -v

# 2. Build BusyBox initramfs probe + Debian dash/syscall smoke cpio
python3 tools/boot/build_ram_probe.py STOCK_BOOT BUSYBOX OUT_DIR
gzip -dc OUT_DIR/initramfs.cpio.gz > probe.cpio
clang --target=aarch64-linux-gnu -Os -ffreestanding -fno-stack-protector -nostdinc -nostdlib -static -fuse-ld=lld \
  tools/boot/syscall_smoke.c -o syscall_smoke
# Pack dash + libc.so.6 + ld-linux-aarch64.so.1 + syscall_smoke + /debian-smoke via gen_init_cpio -t 0 > debian.cpio
cat probe.cpio debian.cpio > combined.cpio

# 3. Build Linux 6.12 Image.gz with mainline-probe.config (with deterministic KBUILD_BUILD_* for hash reproducibility)
KCONFIG_ALLCONFIG=tools/boot/mainline-probe.config make ARCH=arm64 LLVM=1 allnoconfig
# Set CONFIG_INITRAMFS_SOURCE=".../combined.cpio" and build Image.gz

# 4. Run full QEMU virt smoke test
qemu-system-aarch64 -machine virt -cpu cortex-a53 -m 256M -display none -monitor none \
  -serial file:virt.log -no-reboot -kernel Image.gz \
  -append 'console=ttyAMA0 rdinit=/debian-smoke skip_initramfs konos_probe=1'
# Expect: konos-debian13-dash-ok -> konos-syscall-smoke-ok -> konos-ram-probe-v1 pid=1 uid=0

# 5. Preprocess & compile review DTS, then package legacy v0 boot.img
clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
  -I<linux>/arch/arm64/boot/dts -I<linux>/include \
  tools/boot/sdm636-onyx-kontiki2-review.dts | \
  <linux>/scripts/dtc/dtc -I dts -O dtb -o board.dtb -
python3 tools/boot/build_mainline_boot.py STOCK_BOOT Image.gz board.dtb MAINLINE_OUT_DIR
```

### Offline `diag-pre-sctlr-v4` & `diag-sctlr-roundtrip-v4` Verification

From verified `Image.v4` (`SHA-256: 366b29878900f4dfc44de3e1b753423debde5d12bacacfb1e999921156ea933c`), `diag-pre-sctlr-v4` (`07c8453d...`) patches `msr SCTLR_EL1, x0` at `0x3d43b8` to branch to the `52 B` PSCI reset stub at `0x3d4540`, and `diag-sctlr-roundtrip-v4` (`2d6a4c74...`) prepends the compiled relocation-free `64 B` `.text` section of [`tools/boot/sctlr-roundtrip.S`](../../tools/boot/sctlr-roundtrip.S) across `[0x3d4540, 0x3d45b4)`. (Use the upstream BSS fix [`363cd2b81cfd`](https://github.com/torvalds/linux/commit/363cd2b81cfdf706bbfc9ec78db000c9b1ecc552) for new builds rather than re-running legacy diagnostic images.)
