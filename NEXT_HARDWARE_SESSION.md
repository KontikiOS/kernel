# NEXT_HARDWARE_SESSION — supervised order of tests

Branch `integration/overnight-all` (worktree `kernel-overnight`). Everything below is **offline-verified only**.
Nothing here was run on a device. Operator present for every stage; one experimental subsystem per boot.

Sources: `kernel-integration-eink@4b5d590` + E-Ink audit `6b938d1` + DVFS read-only `2ef8fd8` + FT5436 QA `b521173`.
Commit of this branch at build time: see `build/<profile>/manifest.json` (`git.commit`) and the table in
[INTEGRATION_MANIFEST.md](docs/integration/INTEGRATION_MANIFEST.md).

## Rules for the whole session (from AGENTS.md / QA brief)
* RAM-only `fastboot boot`. **No** flash, erase, eMMC write, GPT change, VCOM or charging-limit change, firmware calibration.
* **Never** activate: HV (MAX17135), SMB2 active charging, active DVFS, deep idle, suspend, PSCI retention (`idle-safe` needs separate approval), E-Ink HV.
* Before each boot: image sha256 equals the table below; Android reachable (`adb shell getprop ro.build.version.incremental` = `13752`, model `Kon_Tiki2`); strict `fastboot getvar` check passes; watcher `sudo -n /usr/local/bin/kontikios-watch-ncm 3-3 --fastboot-quirk` running in the background.
* After each run: return to Android (`systemctl reboot` from Debian rootfs, `reboot-android` from initramfs), confirm `13752`.
* Save per run: `dmesg`, `/proc/interrupts`, `/sys/kernel/debug/regulator/regulator_summary`, `/sys/kernel/debug/gpio`, thermal zones, the profile's diag output, Android-return info. Device clock is wrong: timestamp with host UTC.
* Do not fix drivers during the session. Record reproducible defects.

## Global abort criteria (stop, power down to Android, report)
hang or no NCM within the M2 window; unexplained reboot; any thermal zone > 70 °C or rising > 5 °C/min at idle; any write to eMMC (`ro_guard` messages, block device appearing in a no-storage profile); PMIC/regulator over-/under-voltage or `fault` messages; lost USB contact; any E-Ink rail enabled in a profile where it is not expected; any sign of HV (`hv_on=1`, VCOM/VPOS/VNEG enabled); backlight lit unexpectedly; battery current/voltage out of range.

## Images
| # | Profile | sha256 | Status |
|---|---|---|---|
| 1 | `diag-touchscreen` | `eac0214036ea620f8679e8364366501c02d1101760f550a831cb48c6c297ef67` | = QA v2, not yet booted |
| 2 | `experimental-dvfs-ro` | `59c89f1ef482e6d4187bc4e28d5616522bc6d5baf0d95a1f1d540130de8ccbbd` | not booted |
| 3 | `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` | = pre-audit build (bus-only, audit changes do not enter it) |
| 4 | `experimental-touchscreen` | `f8750b58958f591a1515cf2ac0fd6a466ac667152f7304ba6a8f6e86a1aa9a59` | = QA v2 (pinctrl+0019); ENXIO not fixed |
| 5 | `experimental-eink` | `68f0150b49420a5d431d22d85691615265a79c705887e3ce0b3265efa9b645e0` | audit-hardened; differs from pre-audit b1589a5d… by design |
| - | `integrated` | `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` | = hardware-verified image (bit-identical) |
| - | `experimental-battery` | `ddba9260cc46960ae3c6d292f8ff4b792445450329d7d35e112f6d23b6b62b14` | separate approval |
| - | `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` | separate approval; = integration-eink build |
| - | `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` | separate approval; = integration-eink build |
| - | `experimental-wireless` | `51c9d8ba377cd17e82074ac55455ebbfd99a8e51491114107f8e84ec86e0aac0` | separate approval |
| - | `experimental-audio` | `8b6939e40b90619c22bc584da2ae2d15f6efab8b886a79d1b9e94974132b18d4` | separate approval |
| - | `peripherals` | `670810d33cccc69f4b5bee9a5a6f15925230e827a86983d0bdeccc48315d3ff2` | verified components |
| - | `storage-ro` | `3b3600a2c000a5259cdc7e3a9182722a9c02c6c89b833840ff2af0a9cb9821e9` | verified components |
| - | `base` | `f46ffef80d7df9e6f9da7c81bbadb2c4329fcb8294dae62c96f560cbd6f7e5e4` | verified components |
| - | `recovery` | `1312ffdd1eaecb06a4eb8e7caf0a7eeb781bb9f0960907f530e23ae4bf093fd5` | control |

`integrated` must equal `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` (hardware-verified image): **confirmed bit-identical** on this branch (kbuild build --force, 2026-12-15); no regression from the E-Ink/DVFS/touchscreen additions

## Order
Stages 1-3 are low risk. Stages 4+ each need an explicit go from the operator after reading the previous result.

### Stage 0 — host and device preflight (no boot)
1. `git -C kernel-overnight status` clean; `python3 tools/kbuild/kbuild.py verify <profile>` for each image to be booted; `sha256sum` against the table.
2. ADB: `Kon_Tiki2`, `1`, `13752`; battery > 40 %; device on stable USB.
3. Strict fastboot check as in the QA procedure; `fastboot getvar` only, never `flash`/`erase`/`oem`.

### Stage 1 — `diag-touchscreen` (FT5436 ENXIO, highest value)
Why first: it is the only failing subsystem and the diagnostic is read-only.
* Boot `diag-touchscreen`; upload rootfs; `touch /run/rootfs.ready`.
* Collect: `dmesg | grep -i 'ft5436\|edt\|i2c_qup\|ts_v'`, `/proc/interrupts` (i2c_qup IRQ count), `regulator_summary` (`ts_vcc`, `ts_vdd`, `l3`, `l11`).
* Expected from the diag (patch 0020): timestamped lines `ft5436-diag <stage> t=…us rst66= irq67= sw61= sw62= | ts_vcc … | l3 … l11 …` at stages `pre-iovcc, post-iovcc, post-vcc, reset-acquired, rst-pre, rst-low, rst-high, rst-high+200, read-fail, final-fail` and `ft5436-diag qup after-nack cfg/state/io/oper/err/erren/clk/i2cstat`.
* Decision table (record, do not act on the device):
  * sw61/sw62 raw ≠ 1 or l3/l11 not enabled during probe ⇒ H1 (power not applied).
  * rails and switches fine, reads still −6 ⇒ H2 (power-up with reset asserted) or H4; next offline step: stock-like power-up order patch.
  * any read returns 0 / garbage / success ⇒ chip alive: report register values; do not continue touch input yet.
* Abort: any hang in I2C (QUP register reads are done only after a runtime-PM resume; a hang there is a defect to report), thermal limit, unexpected regulator state.
* Return to Android.

### Stage 2 — `experimental-dvfs-ro` (read-only OSM/CPRh/PLL)
* Boot; run `tools/boot/dvfs-diag.sh` on device (or read `/sys/kernel/debug/kontiki2-dvfs/` in order efuse → osm-pwrcl → osm-perfcl → pll-* → cprh-*).
* Expected: efuse speed-bin candidate 3, OSM `dt_compare mismatched=0`, PLL lock bits set, CPRh `loop_en=1` with stable corners, `/sys/devices/system/cpu/cpufreq` still empty.
* Abort at the first hang, garbage or external abort; power-cycle to stock Android; do not retry blindly. **No active scaling, ever, in this session.**

### Stage 3 — `eink-probe` (stage H0e, bus only, nothing powered)
* Boot; expect `8-000b` and `8-0048` under `/sys/bus/i2c/devices/` (no driver bound).
* `regulator_summary`: no `epd_vddio`, no pm660l_l8 / pm660_l11 / pm660_s5 users. Frontlight 0/0.
* Abort: any E-Ink rail enabled, any GPIO of the E-Ink set driven.

### Stage 4 — `experimental-touchscreen` v-next (only if Stage 1 identified a cause and a fix was built offline)
Do **not** boot the current `experimental-touchscreen` expecting a fix: it contains 0019 + pinctrl only; the ENXIO is not addressed.

### Stage 5 — `experimental-eink` H1 (boot-only, `hv=0`, needs explicit approval + `docs/research/eink-bringup-runbook.md` H0..H1)
* Expected: K2 link probe (`285x1423 RGB888, DSI cmd mode, 2 lanes; bridge 8-000b, pmic 8-0048; hv=0, expected_dvr=-1`) or clean `-EPROBE_DEFER`; GPIO 93/106 held low; `epd_vddio`, V3P3 off.
* Abort: any HV rail, `hv_on`, VCOM, panel flashing, over-temperature. H3 (one `hv=0` modeset) and H5 (HV) are **separate** approvals and not part of this session.

### Not in this session without separate approval
`idle-safe` (PSCI retention, RTC), `charging-monitor`, `experimental-wireless`, `experimental-audio`, battery discharge run (current sign), E-Ink H3/H5, `integrated` soak repeat with SDHCI logging (defect D-1).

## Prerequisite / defect list carried over
* D-1 `mmc1: Reset 0x1 never completed` (integrated, 0.378 s, probe OK afterwards) — root cause open.
* D-4 FT5436 NACK — Stage 1.
* D-5 battery `current_now` nearly static (+3.4 mA); RRADC `usbin_i` scale unverified.
* Rails are known only as framework state, never measured.
