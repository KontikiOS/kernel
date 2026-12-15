# Hardware subsystem status

Evidence labels: **`VERIFIED_DEVICE`** (observed on the reader), **`VERIFIED_SOURCE`**
(factory DTB / source), **`OFFLINE`** (builds and DTB checks only), **`UNKNOWN`**, **`BLOCKED`**.
"In `integrated`" means the component is part of the combined image; that image itself has
not yet been run (see the runbook). Last updated in `kernel-overnight` (branch `integration/overnight-all`: E-Ink audit + DVFS read-only + FT5436 QA work on
`kernel-integration-eink` `4b5d590`; hardware QA results of 2026-12-14 included; component heads are in
[INTEGRATION_MANIFEST.md](INTEGRATION_MANIFEST.md)).

| Subsystem | Branch / head | Evidence | Profile(s) | In `integrated` | Open items |
|---|---|---|---|---|---|
| Linux 6.12 RAM boot, Debian 13 systemd | gpio-bringup `7a98ac5` | `VERIFIED_DEVICE` (r5, 30 min) | all | yes | |
| USB NCM / SSH | gpio-bringup | `VERIFIED_DEVICE` | all | yes | |
| TLMM reservation `<8 4>` | gpio-bringup | `VERIFIED_DEVICE` (all 110 lines read) | base and up | yes | `recovery` keeps `<0 114>` |
| SW_LID (GPIO 105) | gpio-bringup | `VERIFIED_DEVICE` | base and up | yes | no wakeup, no autosleep |
| RPM power domains, CPUfreq/OPP, TSENS, PM660 VADC | gpio-bringup | `VERIFIED_DEVICE` (Stage 1) | base and up | yes | no OSM/DVFS (`M5` gap) |
| Power and Back keys | peripherals-bringup `2c16bf9` | `VERIFIED_DEVICE` | peripherals, integrated | yes | long-press PON reset `UNKNOWN` |
| PM660L LPG power-button LED | peripherals-bringup | `VERIFIED_DEVICE` (blue, red visual; green sysfs only) | peripherals, integrated | yes | green visual `UNKNOWN`; `power-source` `INFERRED` |
| LM3630A frontlight, 12.5 mA | peripherals-bringup | `VERIFIED_DEVICE` (`REG_I_A/B=0x0a`, dark at boot) | peripherals, integrated | yes | needs `systemd.restore_state=0` (in cmdline) |
| eMMC HS400, read-only guard `LOCKED` | storage-bringup `1d6785c` | `VERIFIED_DEVICE` | storage-ro, integrated | yes | guard hardened in storage-audit `aa97863` (CMD44, CMD6): QEMU adversary PASS (`VERIFIED_OFFLINE`), the resulting `integrated` image `7a4893e4…` is **not** hardware-verified; `VERIFIED_DEVICE` applies to the old `2059c73d…` image only |
| FT5436 touchscreen | touchscreen-bringup `f9d5fbc`, ts-qa `b521173`, ts-audit `a786c59` | `VERIFIED_DEVICE`: legacy `3e1f5c94…` booted with SSH/NCM and probe `-ENXIO`. Attempt with `90f0f832…` lost USB/NCM; NULL dereference is `VERIFIED_SOURCE`, hardware causality `UNKNOWN`. Fixed enhanced diagnostic and both legacy experiments are `VERIFIED_OFFLINE` only | experimental-touchscreen, diag-touchscreen\*, diag-touchscreen-l11\* | no | ENXIO root cause and axis mapping `UNKNOWN`; next approved experiment is `diag-touchscreen-l11`. `eac02140…` was never verified on device |
| Battery fuel gauge + RRADC (monitor-only) | battery-bringup `60b1fce` | `OFFLINE` (FG **reading** verified on device 2026-12-14; current sign unconfirmed, `current_now` nearly static +3.4 mA, RRADC `usbin_i` scale unverified) | experimental-battery, charging-monitor, idle-safe | no | device-chemistry from the M8 review |
| Charging reporting (SMB2 monitor-only) | charger-bringup `691d48a` | `OFFLINE` | charging-monitor | no | active charging control deliberately **not** integrated: ACTIVE_EXPERIMENTAL policy-forbidden, no active DT property |
| CPU idle (retention-only) + PM660 RTC | idle-bringup `abb77c9` | `OFFLINE` | idle-safe | no | deep power-collapse/cluster states and wakeup-source deliberately not integrated; no suspend |
| SDM636 OSM/CPRh read-only diagnostic (patch 0018) | dvfs-bringup `2ef8fd8` | `OFFLINE` | experimental-dvfs-ro | no | hardware readback not run; active scaling `BLOCKED` (see `docs/milestones/M5-stage2-dvfs.md`) |
| WCN3990 Wi-Fi / Bluetooth | wireless-bringup `bbbc5bb` | `OFFLINE` | experimental-wireless | no | firmware, `pm660_l6` sharing with DSI |
| ADSP, Q6 audio, AW88194 | audio-bringup `0a705e2` | `OFFLINE` | experimental-audio | no | firmware, validation plan |
| E-Ink (ED078KH4, TC358762, MAX17135) | eink-bringup `20f2041` + audit `6b938d1` | `OFFLINE`, independent audit fixes integrated (fail-closed HV, DSI post_disable 0017, PMIC pins, l1 floor, WBF CRC/SEPDC) (K2 link driver + factory bridge table + SEPDC tools build; never run on device) | experimental-eink, eink-probe (stage-0) | no | HV disarmed until DVR is read on hardware (runbook H2/H5); GRB wire order unverified; see `docs/research/eink-k2-stack.md` |
| Active CPUFreq/OSM DVFS | - | `BLOCKED` | experimental-dvfs-active (refuses to build) | no | OSM ownership + CPRh regulator + clock ownership unproven; `CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL` policy-forbidden |
| Suspend / resume | suspend research (this branch) | `UNKNOWN` | - | no | `CONFIG_SUSPEND`/`CONFIG_HIBERNATION`/`CONFIG_PM_AUTOSLEEP` policy-forbidden in every profile (wireless formerly resolved with suspend on — fixed); read-only `suspend-diag.sh` + `docs/suspend/` staged runbook; firmware `SYSTEM_SUSPEND` support and OSM resume are the named blockers |
| GPU, camera, modem data | - | not attempted | - | no | |

## Integration-level evidence

| Claim | How it was checked | Level |
|---|---|---|
| Unified DT is equivalent to each branch DT | node-by-node, phandle-normalised comparison of the legacy and new DTBs | offline |
| `integrated` has no unverified driver/node/rail | profile definition, symbol check on `vmlinux`, DTB `owns_nodes` and rail checks | offline |
| eMMC guard is preserved | patch content test, final `.config` (`LOCKED=y`), DT<->config pairing, `mmc_ro_guard*` symbols, command line | offline (QEMU harness not run) |
| Frontlight cannot come on / exceed 12.5 mA | DTB check (<=12500 µA, brightness 0, vsys not always-on) + `restore_state=0` in the image | offline |
| `integrated` image boots and passes the combined checks | hardware QA 2026-12-14: PASS, 31-min soak (caveat: `mmc1: Reset 0x1 never completed` at 0.378 s, probe then OK; HS400 ES, ro) | `VERIFIED_DEVICE` |
| `integrated` on `integration/final-consolidation` | sha256 `7a4893e4…` (storage-hardened candidate; differs from verified `2059c73d…` only through patch 0004) | `VERIFIED_OFFLINE`; **hardware regression required** |

Final consolidation: `CONFIG_SUSPEND`/`HIBERNATION` forbidden in all profiles (suspend `UNKNOWN`, research in `docs/suspend/`); QA orchestrator includes `qa/framework-audit@2a3ea0f` (`VERIFIED_OFFLINE` with mocks; real transport unverified); eMMC guard CMD44/CMD6 hardening remains `VERIFIED_OFFLINE`. Do not boot images with the previous enhanced FT5436 diagnostic; see the [image inventory](INTEGRATION_MANIFEST.md#audit-freeze) and [branch table](BRANCH_STATUS.md).
