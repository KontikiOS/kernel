# Hardware subsystem status

Evidence labels: **`VERIFIED_DEVICE`** (observed on the reader; tied to the recorded image
SHA-256, never transferred to a rebuild), **`VERIFIED_SOURCE`** (factory DTB / source),
**`VERIFIED_OFFLINE`** / **`OFFLINE`** (builds, static/DTB or QEMU checks only), **`UNKNOWN`**,
**`BLOCKED`**. Profile status `COMPONENTS_VERIFIED` means each component has device evidence
but the **current combined/rebuild image** is only `VERIFIED_OFFLINE` until the combined
hardware regression passes (see `PROFILES.md` and the runbook).
"In `integrated`" means the component is part of the combined image. Last updated for the
final-v2 remediation on branch `audit/kernel-final-v2` (worktree
`/home/pestix/code/KontikiOS/kernel-final-review`; full offline gate 0 failed, 0 skipped — exact
test count/hashes in `KERNEL_REMEDIATION_REPORT.md`). Hardware QA results of 2026-12-14 are
carried over unchanged; **no physical device access was performed** during the audit or
remediation. Only the historical combined image `2059c73d…` is `VERIFIED_DEVICE`; all current
rebuilt images are `VERIFIED_OFFLINE` pending hardware regression. Component heads are in
[INTEGRATION_MANIFEST.md](INTEGRATION_MANIFEST.md).

| Subsystem | Branch / head | Evidence | Profile(s) | In `integrated` | Open items |
|---|---|---|---|---|---|
| Linux 6.12 RAM boot, Debian 13 systemd | gpio-bringup `002b4bb` | `VERIFIED_DEVICE` (r5, 30 min) | all | yes | |
| USB NCM / SSH | gpio-bringup | `VERIFIED_DEVICE` | all | yes | |
| TLMM reservation `<8 4>` | gpio-bringup | `VERIFIED_DEVICE` (all 110 lines read) | base and up | yes | `recovery` keeps `<0 114>` |
| SW_LID (GPIO 105) | gpio-bringup | `VERIFIED_DEVICE` | base and up | yes | no wakeup, no autosleep |
| RPM power domains, CPUfreq/OPP, TSENS, PM660 VADC | gpio-bringup | `VERIFIED_DEVICE` (Stage 1) | base and up | yes | no OSM/DVFS (`M5` gap) |
| Power and Back keys | peripherals-bringup `59d19a4` | `VERIFIED_DEVICE` | peripherals, integrated | yes | long-press PON reset `UNKNOWN` |
| PM660L LPG power-button LED | peripherals-bringup | `VERIFIED_DEVICE` (blue, red visual; green sysfs only) | peripherals, integrated | yes | green visual `UNKNOWN`; `power-source` `INFERRED` |
| LM3630A frontlight, 12.5 mA | peripherals-bringup | `VERIFIED_DEVICE` (`REG_I_A/B=0x0a`, dark at boot) | peripherals, integrated | yes | needs `systemd.restore_state=0` (in cmdline) |
| eMMC HS400, read-only guard `LOCKED` | storage-bringup `324d238` | `VERIFIED_DEVICE` (historical M5 baseline only) | storage-ro, integrated | yes | guard hardened in final-v2 audit (CMD6/CMD44/`BUS_TEST_W`, retry-bypass and init-card fixes): compiled predicate harness in full gate + QEMU virt adversary PASS (`VERIFIED_OFFLINE`: kernel Image `21fc1c1f…`, backing `emmc.img` SHA-256 unchanged `55efd7ce…`). Current rebuilt `integrated`/`storage-ro` images are **not** hardware-verified; `VERIFIED_DEVICE` applies only to old `2059c73d…`; hardware regression pending |
| FT5436 touchscreen | touchscreen-bringup `b63326e`, ts-qa `b521173`, ts-audit `a786c59` (base `600f8b3` implementation preserved unchanged in V2) | `VERIFIED_DEVICE`: legacy `3e1f5c94…` booted with SSH/NCM and probe `-ENXIO`. Attempt with `90f0f832…` lost USB/NCM; NULL dereference is `VERIFIED_SOURCE`, hardware causality `UNKNOWN`. Fixed enhanced diagnostic and both legacy experiments are `VERIFIED_OFFLINE` only. V2 rebuilds are bit-identical to the frozen base (`experimental-touchscreen` `dc61187f…`, `diag-touchscreen` `17022eb5…`) | experimental-touchscreen, diag-touchscreen\*, diag-touchscreen-l11\* | no | ENXIO root cause and axis mapping `UNKNOWN`. The ongoing investigations on `audit/ft5436-independent` and `fix/ft5436-native` are **excluded from V2 by operator decision** (unfinished; branches/worktrees untouched) and will be integrated separately when the root cause is resolved. `eac02140…` was never verified on device |
| Battery fuel gauge + RRADC (monitor-only) | battery-bringup `037da13` | `OFFLINE` (FG **reading** verified on device 2026-12-14; current sign unconfirmed, `current_now` nearly static +3.4 mA, RRADC `usbin_i` scale unverified) | experimental-battery, charging-monitor, idle-safe | no | K6 remediation adds `CHARGE_FULL_DESIGN`/`VOLTAGE_{MIN,MAX}_DESIGN` from the bound `monitored-battery`; device-chemistry from the M8 review |
| Charging reporting (SMB2 monitor-only) | charger-bringup `691d48a` | `OFFLINE` | charging-monitor | no | active charging control deliberately **not** integrated: ACTIVE_EXPERIMENTAL policy-forbidden, no active DT property |
| CPU idle (retention-only) + PM660 RTC | idle-bringup `abb77c9` | `OFFLINE` | idle-safe | no | deep power-collapse/cluster states and wakeup-source deliberately not integrated; no suspend |
| SDM636 OSM/CPRh read-only diagnostic (patch 0018) | dvfs-bringup `2ef8fd8` | `OFFLINE` | experimental-dvfs-ro | no | hardware readback not run; active scaling `BLOCKED` (see `docs/milestones/M5-stage2-dvfs.md`) |
| WCN3990 Wi-Fi / Bluetooth | wireless-bringup `bbbc5bb` | `OFFLINE` | experimental-wireless | no | firmware, `pm660_l6` sharing with DSI |
| ADSP, Q6 audio, AW88194 | audio-bringup `0a705e2` | `OFFLINE` | experimental-audio | no | K7 remediation adds remove/shutdown mute+powerdown; firmware and validation plan still open |
| E-Ink (ED078KH4, TC358762, MAX17135) | eink-bringup `20f2041` + audit `6b938d1` + Opus architecture audit `audit/eink-architecture@8056403` | `OFFLINE`, independent audit fixes integrated (fail-closed HV, DSI post_disable 0017, PMIC pins, l1 floor, WBF CRC/SEPDC) plus Opus V2 integration: K2 325x1423 wire mode, MD0 only after rails-up, rails-off only by ENABLE read-back (0015), `/eink-timings`-derived wire template + cross-check tools, architecture/electrical-safety audits. Final-v2 remediation (K1/K2/K3): both VCOM_EN/EN clears attempted with combined errors, V3P3 disable failure keeps state and returns error/retries, MD0 cleared before rails-down in all teardown paths, bridge never dropped while rails-off unconfirmed, real `PTR_ERR`/`dev_err_probe` propagation. `experimental-eink` rebuilt `VERIFIED_OFFLINE` (digest in manifest/report); never run on device in audit/remediation | experimental-eink, eink-probe (stage-0) | no | HV disarmed until DVR is read on hardware (runbook H2/H5); GRB wire order unverified; void `remove`/`shutdown` cannot refuse devm release on unconfirmed rails (documented residual limitation); see `docs/research/eink-k2-stack.md` and `EINK_ARCHITECTURE_AUDIT.md` |
| Active CPUFreq/OSM DVFS | - | `BLOCKED` | experimental-dvfs-active (refuses to build) | no | OSM ownership + CPRh regulator + clock ownership unproven; `CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL` policy-forbidden |
| Suspend / resume | suspend research (this branch) | `UNKNOWN` | - | no | `CONFIG_SUSPEND`/`CONFIG_HIBERNATION`/`CONFIG_PM_AUTOSLEEP` policy-forbidden in every profile (wireless formerly resolved with suspend on — fixed); read-only `suspend-diag.sh` + `docs/suspend/` staged runbook; firmware `SYSTEM_SUSPEND` support and OSM resume are the named blockers |
| GPU, camera, modem data | - | not attempted | - | no | |

## Integration-level evidence

| Claim | How it was checked | Level |
|---|---|---|
| Unified DT is equivalent to each branch DT | node-by-node, phandle-normalised comparison of the legacy and new DTBs | offline |
| `integrated` has no unverified driver/node/rail | profile definition, symbol check on `vmlinux`, DTB `owns_nodes` and rail checks | offline |
| eMMC guard is preserved | patch content test, final `.config` (`LOCKED=y`), DT<->config pairing, `mmc_ro_guard*` symbols, command line, compiled guard-predicate harness in full gate, and QEMU virt adversary PASS (kernel `21fc1c1f…`, `emmc.img` SHA-256 `55efd7ce…` unchanged) | `VERIFIED_OFFLINE` (virtual SDHCI/eMMC only; hardware regression pending) |
| Frontlight cannot come on / exceed 12.5 mA | DTB check (<=12500 µA, brightness 0, vsys not always-on) + `restore_state=0` in the image | offline |
| Historical `integrated` image `2059c73d…` boots and passes combined checks | hardware QA 2026-12-14: PASS, 31-min soak (caveat: `mmc1: Reset 0x1 never completed` at 0.378 s, probe then OK; HS400 ES, ro) | `VERIFIED_DEVICE` **for `2059c73d…` only** |
| `integrated` storage-hardened candidates (`7a4893e4…` and final-v2 rebuild) | each rebuild differs from the old verified image/different guard fixes; full gate + compiled/QEMU storage-guard checks are offline evidence | `VERIFIED_OFFLINE`; **hardware regression required for current image** |

Final-v2 remediation: `CONFIG_SUSPEND`/`HIBERNATION` forbidden in all profiles (suspend `UNKNOWN`, research in `docs/suspend/`); QA orchestrator fail-closed policy/provenance/resume fixes are `VERIFIED_OFFLINE` with mocks (real transport still unverified); eMMC guard hardening has compiled predicate + QEMU virt PASS (`VERIFIED_OFFLINE`), with **hardware regression still required** for the current rebuilt image. Full mapping in `KERNEL_REMEDIATION_REPORT.md`. Do not boot images with the previous enhanced FT5436 diagnostic; see the [image inventory](INTEGRATION_MANIFEST.md#audit-freeze) and [branch table](BRANCH_STATUS.md).
