# Hardware validation runbook: `integrated` RAM image

> Not executed. The integration was done without the physical device. Every result below
> is a **prediction to confirm**, and nothing here may be recorded as `VERIFIED_DEVICE` until
> a supervised run produces the evidence.

The `integrated` profile combines components that were each verified alone (SW_LID,
power domains/thermal/VADC, Power/Back, PM660L LPG, LM3630A at 12.5 mA, eMMC HS400 with the
locked read-only guard) but never together. Follow
[`docs/milestones/M2-handoff.md`](../milestones/M2-handoff.md) for every host step; this runbook only
adds what is specific to the combination. **RAM-only (`fastboot boot`) always; never `flash`,
`erase`, `oem`, relock or AVB changes.**

## 0. Before touching the device (host only)

1. `python3 tools/kbuild/kbuild.py release integrated` must pass (full offline gate, no skips,
   then build). Keep `build/integrated/manifest.json` with the run record.
2. `sha256sum -c` the image against `build/integrated/SHA256SUMS`; pass that digest as
   `EXPECTED_SHA256` in the M2 pre-boot check.
3. Confirm in `manifest.json`: `cmdline` contains `systemd.restore_state=0` and
   `systemd.gpt_auto=0` and no `mmc_core.ro_guard`; `profile.features` lists exactly
   `debian-ram, opp-thermal, lid, peripherals, emmc-ro`.
4. Prepare the host NCM capture and the rootfs upload exactly as for the r5 image
   (`tools/boot/watch_ncm_ssh.sh`). The bootstrap's 300 s watchdog reboots the reader if SSH never arrives.
5. Stock Android baseline over ADB (`Kon_Tiki2`, `sys.boot_completed=1`, `13752`) and the single-process
   Fastboot check from M2.

## 1. Boot and stop conditions

Boot with one `fastboot boot build/integrated/boot/kontiki2-integrated.img`.
**Abort and recover to Android** (M2 recovery workflow) on any of:
USB `05c6:900e`; no NCM `1d6b:0104` within 170 s; the frontlight lights without a write;
the power LED lights without a write; any kernel line containing `ro_guard blocked MMC_DATA_WRITE`
**while no test is running** (that would mean something tried to write); `Oops`/`BUG`/`WARNING`.
Do not retry a failed image: isolate one change first.

## 2. Checks (SSH, read-only unless stated)

| # | Check | Expected | Fail means |
|---|---|---|---|
| 1 | `cat /proc/cmdline` | contains `systemd.restore_state=0 systemd.gpt_auto=0`, no `ro_guard=` | wrong image |
| 2 | `dmesg \| grep -i 'ro_guard\|mmc1'` ; `cat /sys/module/mmc_core/parameters/ro_guard` | `Y`; `mmc HS400 enhanced strobe`, 8-bit, `DX68MB` | guard not built |
| 3 | `for d in /sys/block/mmcblk*; do cat $d/ro; done` and `.../force_ro` | all `1`; `boot0_ro`/`boot1_ro` = 1 | **stop; unplug** |
| 4 | `echo 0 > /sys/module/mmc_core/parameters/ro_guard`; `blockdev --setrw /dev/mmcblk1` | both rejected | **stop; guard weakened** |
| 5 | Mount nothing read-write. If a filesystem check is wanted: `mount -t ext4 -o ro,noload /dev/mmcblk1p10 /mnt` | mounts `ro,norecovery` | |
| 6 | `/sys/class/backlight/{warm,white}/{brightness,actual_brightness}` right after boot | `0` / `0` | frontlight auto-on |
| 7 | `i2cget`/regmap: `/sys/kernel/debug/regmap/0-0038/registers`: `REG_I_A (0x05)`, `REG_I_B (0x06)` | `0x0a`, `0x0a` (12.5 mA); `REG_FAULT 0x00`; `REG_CTRL` = `0x06` (bank A 0x04 + bank B 0x02 enable bits, set by `lm3630a_chip_init` for both DT `led@` children; brightness is still 0); `BRT_A/B` = 0 | current limit not applied |
| 8 | `cat /sys/kernel/debug/regulator/regulator_summary \| grep -E 'onyx-vsys\|l3\|l11\|l5\|l6\|l9\|l19\|s5'` | `onyx-vsys` enabled with 1 user (LM3630A); the others absent or `use 0` | unverified rail enabled |
| 9 | Write `16` then `0` to `warm`, then `white` (**one at a time, observe**) | independent, warm = amber, white = cold; `REG_I_*` stay `0x0a`; `REG_FAULT` 0 | |
| 10 | `evtest` on the three input nodes | Power -> `KEY_POWER`, bottom bezel -> `KEY_BACK`, cover -> `SW_LID` 1/0 (GPIO 105 raw 1 = open) | |
| 11 | `echo 64 > /sys/class/leds/red:status/brightness`, then 0; same for `blue` (green optional) | LED visible, then off | |
| 12 | `grep -E 'gpio-reserved\|gpio(8\|9\|10\|11)\b' /sys/kernel/debug/pinctrl/3100000.pinctrl/*` ; `cat /sys/kernel/debug/gpio` | `<8 4>` mask, GPIO 8-11 absent, GPIO 105 present | |
| 13 | `ls /sys/class/thermal`; `cat /sys/class/thermal/thermal_zone*/temp`; `cat /sys/kernel/debug/pm_genpd/pm_genpd_summary` | 11 zones, plausible values, rpmpd domains present | |
| 14 | `systemctl --failed`; `dmesg -l err,warn` | 0 failed units; no new errors compared with the M6 baseline (12 err/warn) | |
| 15 | 30-minute soak with SSH idle, cover toggled twice | uptime keeps growing; no suspend; no `ro_guard blocked` lines; SD/eMMC sizes unchanged | |

Items 3 and 4 are the fail-closed gate: the run is not a pass without them.
Also record: boot-image SHA-256, UTC, kernel `uname -a`, `zcat /proc/config.gz` is unavailable (no
`IKCONFIG`), so quote `manifest.json` instead.

## 3. Interactions to watch (new in this combination)

* **`onyx-vsys` vs eMMC activity**: the frontlight rail switches while HS400 transfers run. Read the
  first 64 MiB of `mmcblk1` (`dd ... of=/dev/null`, **read only**) while toggling the frontlight; expect
  no CRC/timeout lines in `dmesg`.
* **`pm660l_bob` load**: eMMC VCC (l4) and USB PHY (l7) hang on `bob`; check `regulator_summary` shows bob
  non-always-on and the USB link (NCM) stays up during the transfer.
* **`debugfs`**: `DEBUG_FS=y` is required by opp-thermal and was present in the verified storage run; the
  mmc debugfs `clock` file is a *host clock* knob, never a data path. Do not write to it.
* **systemd + block devices**: `systemd.gpt_auto=0` and the tmpfs root must keep systemd from mounting any partition.
  `findmnt` should show no `/dev/mmcblk*` mounts.

## 4. After the run

Return to stock Android per M2, confirm `Kon_Tiki2 / 1 / 13752`, then record the evidence in
[SUBSYSTEM_STATUS.md](SUBSYSTEM_STATUS.md) (promote `integrated` from `COMPONENTS_VERIFIED` to
`VERIFIED_DEVICE` only with items 1-15 recorded) and add a `docs/milestones/` entry.

## 5. Experimental profiles

Each `experimental-*` profile is run the same way on its own, **without eMMC**, and only after
`integrated` has passed. Per-feature expectations:

* `experimental-touchscreen`: `dmesg | grep ft5436` shows the staged probe (`chip id try`, `identified ... GENERIC_FT`)
  or the first failing stage with its `-errno`; `ts_vcc`/`ts_vdd` only appear in `regulator_summary` once the driver binds.
  Axis orientation is unknown: record, do not "fix" in DT during the run.
* `experimental-battery`: `power_supply` shows the fuel gauge and RRADC; no `smb2` node, no writes
  (`battery-diag.sh` is read-only). Do not plug charging experiments into this run.
* `experimental-wireless`: needs modem firmware in the rootfs; watch `pm660_l6`/`s5` in `regulator_summary`.
* `experimental-audio`: needs ADSP/AW88194 firmware; keep volume at zero for the first playback and
  start from the validation plan in `docs/audio/AUDIO_VALIDATION_PLAN.md`.
* `eink-probe`: stage-0 E-Ink bus diagnostic only (I2C8 + bridge/PMIC nodes, nothing powered,
  no DRM). Run before `experimental-eink` as stage H0e of
  `docs/research/eink-bringup-runbook.md`.
* `experimental-eink`: **not** a boot-and-check profile. Follow the staged runbook in
  `docs/research/eink-bringup-runbook.md` (H0e, H1, H3, then gated H5); HV stays disarmed
  until the reviewed H5 DT change. Never add it to `integrated`.
* `experimental-dvfs-ro`: read-only OSM/CPRh/PLL diagnostic. Run `tools/boot/dvfs-diag.sh` on device
  (or the debugfs files under `/sys/kernel/debug/kontiki2-dvfs/` in the order efuse → osm-pwrcl →
  osm-perfcl → pll-* → cprh-*) and record the full output. Expected: efuse speed-bin candidate 3,
  OSM `dt_compare mismatched=0`, PLL lock bits set, CPRh `loop_en=1` with stable corners, cpufreq
  directory still empty. Stop at the first hang/garbage/external abort, power-cycle to stock
  Android, and do not retry blindly. Nothing in this profile may write OSM/CPRh/PLL registers.
  See the staged runbook in `docs/milestones/M5-stage2-dvfs.md` (Stage D).
