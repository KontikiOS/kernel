# Battery, Charging, PMIC, Thermal & RTC — Hardware Validation Runbook

Monitor-only RAM validation plan for ONYX BOOX Kon-Tiki 2 (`SDM636`, `PM660` + `PM660L`).

> **Hard Safety Gates (all remain BLOCKED until separate authorization):**
> - No active charging control (`CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL` forbidden in every profile).
> - No PMIC register writes, voltage changes, DVFS, deep idle, or `CONFIG_SUSPEND` / `PM_AUTOSLEEP`.
> - RAM-only `fastboot boot` only (never flash) and only after stable USB `3-3` recovery + owner sign-off.
> - Do not print or commit `androidboot.serialno`, SoC serials, or private identifiers.

## Profiles & Separate Images

| Profile | Boot Image SHA-256 | Purpose | Safety Guarantee |
|---|---|---|---|
| `experimental-battery` | `a1ee50d3899be11f70e9e2d9847ff682995528cb6f7a673a3ca5da9bf1c9b5c0` | `qcom_pm660_fg` (read-only) + `pm660_rradc` + `hwmon` (`POWER_SUPPLY_HWMON`, `THERMAL_HWMON`) | Zero probe writes; SMB2 charger disabled |
| `charging-monitor` | `b93852f0ded35a5cdc41ea7252ee43298d24c4ef390ca0cb6d7c51d0ad61c9ef` | `experimental-battery` + `qcom_pmi8998_charger` (`qcom,monitor-only`) + patch `0028` (`typec_status`, online VBUS gating) | Zero charging/ICL/APSD/watchdog writes; `set_property = NULL` |
| `idle-safe` | `d3b0eb11217786ad9804b0fe9b4c621ad30a341b79f234fc14f7f4436afa9f9d` | `experimental-battery` + retention-only PSCI cpuidle (`0x40000002`) + `pm8xxx_rtc` (`rtc@6000`, `RTC_INTF_SYSFS/PROC/DEV=y`) | No deep idle, no suspend, no `allow-set-time`, no `HCTOSYS`/`SYSTOHC` |

## Pre-Flight (Stock Android Baseline)

1. Confirm USB `3-3` is `18d1:4ee2`, `quirks=[]`, `Kon_Tiki2`, `sys.boot_completed=1`.
2. Record stock `dumpsys battery` (redacting serials): `level`, `voltage` (mV), `temperature` (0.1 °C), `Charge counter` (µAh), `USB powered`, `Max charging current`, `status`, `health`.
3. Record stock UTC time (`date -u +%s`).

## Stage 1 — Fuel Gauge & `hwmon` (`experimental-battery`)

1. Boot `kontiki2-experimental-battery.img` in RAM (`fastboot boot`, via `kontikios-watch-ncm 3-3 --fastboot-quirk`).
2. Run `sh tools/boot/power-monitor-diag.sh 5 6` (read-only NDJSON).
3. Verify:
   - `qcom-battery`: `capacity` within ±2 % of stock, `voltage_now` (µV) matches stock mV within ±60 mV, `temp` (0.1 °C) matches stock within ±2.0 °C, `current_now` (µA) sign convention (`> 0` charging, `< 0` discharging).
   - `charge_full_design=3150000`, `voltage_min_design=3300000`, `voltage_max_design=4350000`, `technology=Li-ion`.
   - `charge_now`/`charge_full`: absent upstream (`UNKNOWN`, stored in SRAM `0x4400` requiring forbidden IMA writes).
   - `/sys/class/hwmon/hwmon*` exposes `qcom-battery` (`in0_input`, `curr1_input`, `temp1_input`) and thermal zones.
   - Missing/open sensor handling: verify `pa_therm0/1` (`-40000` m°C) flagged `valid: false`.
   - Confirm `soc-delta` IRQ present in `/proc/interrupts`.
4. Reboot cleanly to stock Android and verify `18d1:4ee2`, `quirks=[]`.

## Stage 2 — Charging, USB-C & PMIC Events (`charging-monitor`)

1. Boot `kontiki2-charging-monitor.img` in RAM.
2. Run `sh tools/boot/charger-diag.sh 3 10` and `udevadm monitor --subsystem-match=power_supply` (background, 20 s).
3. Check `/sys/class/power_supply/pm660-charger`:
   - `online=1`, `status`, `health` (bitmask), `usb_type` (`SDP`/`CDP`/`DCP`), `current_max` (ICL in µA), `voltage_now` (~5 V even at `Full`/`Not charging` thanks to patch `0028`).
   - Confirm write rejection on `current_max` (no `set_property` in monitor-only mode).
4. Read `/sys/kernel/debug/*/typec_status`:
   - `ufp_rd_mode` (`RdStd`/`Rd1.5A`/`Rd3.0A`), `cc_attached`, `cc_orientation`, `vbus_status`, `vbus_error`, `legacy_cable`, `vconn_overcurr`.
   - Record `/proc/interrupts` counts for `usb-plugin`, `bat-ov`, `wdog-bark`, `usbin-icl-change`.
5. Note: physical unplug/replug test requires an operator present. Never trigger unmonitored unplug tests remotely.
6. Reboot cleanly to stock Android.

## Stage 3 — Thermal Inventory & Protections (any monitoring profile)

1. Verify all 11 SoC/PMIC thermal zones (`aoss`, `cpuss0/1`, `cpu0..3`, `pwr-cluster`, `gpu`, `pm660l-thermal`, `pm660-thermal`) + `qcom-battery` (12 total).
2. Verify PM660 VADC thermistors (`die_temp`, `emmc_therm`, `msm_therm`, `quiet_therm`, `xo_therm`) agree with stock/ambient within ±3 °C; `pa_therm0/1` (`-40000`) remain flagged invalid/unpopulated.
3. Verify `trip_point_*_temp` values match `sdm630.dtsi` / `pm660.dtsi` (`cpu0..3`/`pwr-cluster` 70 °C passive, `gpu` 85 °C passive, `aoss` 105 °C hot, `cpuss0/1` 125 °C hot, `pm660` 95 °C passive); note `cooling-maps` stay empty until DVFS Stage 2 (`BLOCKED`).

## Stage 4 — RTC Capabilities & Limitations (`idle-safe`)

1. Boot `kontiki2-idle-safe.img` in RAM.
2. Read `/sys/class/rtc/rtc0/{name,time,date,since_epoch,wakealarm,alarm_time}` via `power-monitor-diag.sh`.
3. Compare `since_epoch` against stock UTC recorded in Pre-Flight (persistence across reboot).
4. **Known Qualcomm `rtc-pm8xxx` limitations (`VERIFIED_SOURCE`):**
   - `allow-set-time` is absent and no `nvmem-cell` `"offset"` is wired -> `hwclock -w` / `RTC_SET_TIME` returns `-ENODEV` (read-only time on Kon-Tiki 2).
   - 1-second hardware resolution; `qcom,qpnp-rtc-alarm-pwrup = <0x00>` in factory DT (alarm wakes AP, does not power-on from S5).
   - With `CONFIG_SUSPEND` unset, `wakealarm` can only test foreground IRQ delivery (`pm8xxx_rtc_alarm` count in `/proc/interrupts`), never suspend wake.
5. Reboot cleanly to stock Android and verify `18d1:4ee2`, `quirks=[]`, `sys.boot_completed=1`.
