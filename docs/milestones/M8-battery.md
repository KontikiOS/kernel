# M8 — Battery, Fuel Gauge & Charging Monitoring (Monitor-Only)

This document records the offline investigation and the monitor-only RAM
image prepared for **battery / fuel-gauge / charger monitoring** on the
**ONYX BOOX Kon-Tiki 2 (SDM636, PM660 + PM660L)** under Linux 6.12.
**No physical device was used for M8.** Hardware verification is pending
a separate supervised RAM-only boot.

## 1. Evidence Labels

- **`VERIFIED_DEVICE`**: Observed directly on the physical Kon-Tiki 2
  (stock Android 13752, or M2–M5 RAM boots).
- **`VERIFIED_SOURCE`**: Extracted directly from the factory DTB
  (`artifacts/analysis/m4/factory.dts`), Linux 6.12 sources, stock
  documentation (`hw-discovery/docs/hardware/power.md`), or the
  downstream `sdm660-mainline` tree (fetched read-only, host-side).
- **`INFERRED`**: Derived by comparing downstream and upstream behavior.
- **`UNKNOWN`**: Not yet probed on hardware.

## 2. Factory Power Architecture (`VERIFIED_SOURCE`, factory.dts)

PM660 slave @ SPMI USID 0 (`qcom,pm660@0`); PM660L @ USID 1 carries only
regulators/LPG — no battery peripherals.

| Peripheral | Factory address | Factory compatible | IRQs (factory) | Role |
|---|---|---|---|---|
| SMB2 charger (`chgr`) | `0x1000` | `qcom,qpnp-smb2` (children below) | chg-error, chg-state-change, step-chg\* | Battery charging control |
| └ `otg` | `0x1100` | — | otg-fail, otg-overcurrent, … | USB OTG boost |
| └ `bat-if` | `0x1200` | — | bat-temp, bat-ocp, bat-ov, bat-low, bat-therm-or-id-missing, bat-terminal-missing | Battery interface faults |
| └ `usb-chgpth` | `0x1300` | — | usbin-collapse/-lt-3p6v/-uv/-ov/**-plugin**/-src-change/-icl-change, type-c-change | USB input path; `usbin-plugin` is the cable-online IRQ |
| └ `dc-chgpth` | `0x1400` | — | dcin-\* | DC input path (unused on this reader) |
| └ `chgr-misc` | `0x1600` | — | wdog-snarl/bark, aicl-fail/done, high-duty-cycle, input-current-limiting, temperature-change, switcher-power-ok | Watchdog/AICL |
| PD PHY | `0x1700` | `qcom,qpnp-pdphy` | sig/msg tx/rx | USB-PD (**not monitored in M8**) |
| VADC (`qpnp-adc-tm-hc`) | `0x3400` | `qcom,qpnp-adc-tm-hc` | eoc | Thermistors: xo/msm/quiet/emmc/pa_therm0, `vph_pwr`; **no battery thermistor channel in factory VADC list** |
| FG SoC (`fg-batt-soc`) | `0x4000` | `qcom,fg-gen3` | soc-update, soc-ready, bsoc/msoc-delta, msoc-low/empty/high/full | Algorithmic SoC |
| FG batt-info | `0x4100` | `qcom,fg-gen3` | vbatt-pred-delta, vbatt-low, esr-delta, batt-missing, batt-temp-delta | Battery info / JEITA |
| FG memif | `0x4400` | `qcom,fg-gen3` | ima-rdy, mem-xcp, dma-grant | Firmware SRAM parameter interface |
| RRADC | `0x4500` | `qcom,rradc` | — | USB-in I/V, charger temp, batt-id/therm, PMIC die temp |

Factory FG properties: `qcom,rradc-base = <0x4500>`, ESR timers
awake `60/60 s`, asleep `256/256 s`, charging `0/96 s`,
`cycle-counter-en`, `fg-force-load-profile`, `hold-soc-while-full`,
`linearize-soc`, recharge SoC threshold `0x63` (99 %), cutoff current
`0x64`, recharge voltage `0x10cc` (4300 mV), cutoff voltage `0xce4`
(3300 mV). **None of these are written by M8.**

Battery temperature in the factory stack comes from the FG firmware
(BATT_TEMP parameter via memif, fed by the RRADC battery-thermistor
input), not from a PM660 VADC channel (`VERIFIED_SOURCE` + `INFERRED`).

## 3. Battery Profile (`VERIFIED_SOURCE`, factory `/qcom,battery-data`)

Profile node `4477022_idea_h6630_cholipower_3150mah_pm660_averaged_masterslave_mar27th2020`:

| Parameter | Factory value | Decoded | M8 use |
|---|---|---|---|
| `qcom,nom-batt-capacity-mah` | `0xc4e` | **3150 mAh** | `charge-full-design-microamp-hours = <3150000>` |
| `qcom,max-voltage-uv` | `0x426030` | **4350000 µV (4.35 V)** | `voltage-max-design-microvolt = <4350000>` (design/info only — **not** a charging limit write) |
| cutoff (`fg-cutoff-voltage`) | `0xce4` mV | **3300 mV** | `voltage-min-design-microvolt = <3300000>` (design/info) |
| `qcom,batt-id-kohm` | `0x64` | 100 kΩ | RRADC batt-id expected range; not used for control |
| `qcom,battery-beta` | `0xd70` | 3440 K | FG firmware thermistor conversion (internal) |
| `qcom,fg-cc-cv-threshold-mv` | `0x10f4` | 4340 mV | Constant-current→constant-voltage threshold (charger; not touched) |
| `qcom,fg-profile-data` | 55×u32 blob | — | **Not loaded by M8** (would be a calibration/profile write) |
| `qcom,checksum` / gui-version | `0x76a5` / PM660GUI 0.0.0.45 | — | record only |

Cell chemistry `VERIFIED_DEVICE`: Li-ion (`dumpsys battery`, stock).
Stock snapshot (`VERIFIED_DEVICE`, hw-discovery M0): level 72 %,
4118 mV, 25.0 °C, charge counter 2 161 643 µAh, max charging current
500 000 µA (limit, not measured draw).

## 4. Upstream Linux 6.12 Availability (`VERIFIED_SOURCE`)

| Driver | 6.12 status | Probe writes? | M8 decision |
|---|---|---|---|
| `qcom_pmi8998_charger.c` (`qcom,pm660-charger`, reg `0x1000`, 4 IRQs) | Present (`CHARGER_QCOM_SMB2`) | **Yes — unsafe for monitor-only:** `smb2_init_seq` enables charging (`CHARGING_ENABLE_CMD`), forces fast-charge current to 1 A, sets float voltage from `voltage_max_design_uv`, AICL re-run writes on status work, watchdog petting | **Kept disabled** in DTS + `# CONFIG_CHARGER_QCOM_SMB2 is not set` |
| `qcom-spmi-rradc.c` (`qcom,pm660-rradc`, reg `0x4500`) | Present (`QCOM_SPMI_RRADC`) | Only optional `RR_ADC_BATT_ID_CFG` settling-time write **iff** `qcom,batt-id-delay-ms` is present (absent in M8 DTS → no writes) | **Enabled** — USB-in I/V, batt-id/therm, die/chg temp via IIO |
| `qcom-spmi-adc5.c` (PM660 VADC @0x3100) | Present, M5-verified | n/a (readings taken on demand) | Already in M5 baseline; unchanged |
| Gen3 fuel gauge (`qcom,pmi8998-fg` / `qcom,fg-gen3`) | **Absent in 6.12 and in torvalds/master** (404 verified host-side); exists only in downstream trees (`sdm660-mainline`, `sdm845-mainline`) | Downstream probe writes `MEM_INTF_IMA_CFG` + DMA-clear (`pmi8998_fg_clear_ima`, IACS sequence) | **Backported stripped** (see §5) |

## 5. M8 Implementation (Monitor-Only by Construction)

Files:

- `tools/boot/patches/0002-power-supply-qcom-pm660-fg-monitor.patch` —
  new `drivers/power/supply/qcom_pm660_fg.c` (read-only backport of
  sdm660-mainline `pmi8998_fg.c`, GPL-2.0-only, memory-interface init
  removed), Kconfig/Makefile entries, `pm660_fg: battery@4000`
  (`qcom,pmi8998-fg`, `soc-delta` IRQ = SPMI 0x40 bit 3 rising) in
  `pm660.dtsi` (disabled by default), DT binding YAML.
- `tools/boot/sdm636-onyx-kontiki2-battery.dts` — includes the M5
  Stage-1 DTS (preserves `<8 4>`), adds `simple-battery` node (§3),
  enables `pm660_rradc` + `pm660_fg` with `monitored-battery`,
  explicitly disables `pm660_charger`.
- `tools/boot/battery.config` — `CONFIG_POWER_SUPPLY=y`,
  `CONFIG_BATTERY_QCOM_PM660_FG=y`, `CONFIG_QCOM_SPMI_RRADC=y`;
  charger driver explicitly unset. Merged over the M5
  `opp-thermal.config` chain (`mainline-probe` + opp-thermal + battery).
- `tools/boot/battery-diag.sh` — read-only NDJSON sampler (§6).
- `tools/boot/test_battery.py` — offline tests (§7).

### 5.1 Safety properties of the FG backport

- Probe performs **zero register writes**: no memif IMA/DMA setup, no
  IACS clear sequence, no profile load. The offline test asserts the
  absence of `regmap_write` / `regmap_update_bits` / `.set_property` /
  memif-init symbols in driver code.
- Reads are the downstream driver's cached-parameter reads
  (`regmap_bulk_read`): monotonic SoC @FG+0x009 (dual-byte min),
  BATT_TEMP @+0x150 (×10/4 − 2730 → tenths °C), BATT_CURRENT @+0x1a2
  (×488281/1000 µA, sign-flipped to PSY convention), BATT_VOLTAGE
  @+0x1a0 (×122070/1000 µV), JEITA thresholds @+0x162..0x165
  (0.5 °C steps, −30 °C base).
- `power_supply` properties: `capacity`, `voltage_now`, `current_now`,
  `temp`, `temp_min/max`, `temp_alert_min/max`, `status` (derived from
  current sign only), `present`, `technology`, plus battery-info
  properties (`charge_full_design`, `voltage_{min,max}_design`) via
  the 6.12 core from the `simple-battery` node.
- **Not reported:** `charge_now` / `charge_full` (no coulomb counter is
  exposed by this driver; stock Android's charge counter comes from
  the downstream FG driver — `UNKNOWN` mainline equivalent),
  `health` (no FG health source without the charger), USB `online`
  (authority is the disabled SMB2 charger; RRADC `usbin_i/v` IIO
  channels are the monitor-only substitute).

### 5.2 Known limitations / blockers

1. **Active charging control is a blocker, by design.** Enabling
   `pm660_charger` today would run `smb2_init_hw()` (enables charging,
   caps fast-charge at 1 A, programs float voltage) — violates the
   monitor-only safety constraint. Any future charging work needs a
   separate hardware-validated milestone.
2. **USB online / health** require either the SMB2 charger psy or a
   dedicated read-only Type-C/USBIn monitor. M8 uses RRADC IIO as the
   interim signal (`UNKNOWN` on hardware until first boot).
3. **`charge_full` learning / ageing data** (FG cycle counter, ESR)
   is firmware-internal; not exposed read-only upstream.
4. **FG parameter freshness:** values are firmware-cached; on a cold
   PM660 the ESR/SoC parameters may be stale until the FG firmware
   refreshes them (`INFERRED`, needs device check).
5. PD PHY (`0x1700`) is out of scope; USB-C contract state is
   `UNKNOWN` under mainline.

## 6. Diagnostic Script

`tools/boot/battery-diag.sh [interval_s] [samples]` (defaults 5 s × 12)
emits one NDJSON line per sample: timestamp/uptime, battery psy
properties (when present), USB psy, IIO RRADC/VADC channels, and
battery/PM660 thermal zones. It only reads files — safe to run under
stock Android (UID 2000, where available) and KontikiOS for
like-for-like comparison. Example field mapping vs stock
`dumpsys battery`: `capacity`↔level, `voltage_now`↔voltage,
`temp`↔temperature (tenths °C), `current_now`↔(derived) vs stock
charge counter (µAh, not available mainline — see §5.1).

## 7. Build & Offline Verification (`VERIFIED_SOURCE`, host-only)

Build (same verified flow as M5, patched tree + M5 initramfs):

```sh
tar -xf linux-6.12.tar.xz -C linux-6.12-patched --strip-components=1
# apply 363cd2b81cfd early-BSS fix (cp cpufeature.c from M5 inputs)
patch -p1 < tools/boot/patches/0002-power-supply-qcom-pm660-fg-monitor.patch
BOARD_DTS=tools/boot/sdm636-onyx-kontiki2-battery.dts \
  bash tools/boot/build_ram_kernel.sh <patched> <stock-boot.img> \
  <baseline-initramfs.cpio.xz> <out> \
  tools/boot/opp-thermal.config tools/boot/battery.config
```

Result (host build, `LLVM=1`, clang 23.1.5):

- Image SHA-256 `7a3a1f180cbd04380003e0b4c62bd238e341cca0a46967506f969067c6d6d844`
- board.dtb SHA-256 `778797cae9c34e62330c55a8e9f6720e3045ae85fa1284c87823486c695843ff`
- `boot/konos-mainline-probe.img` SHA-256 `ddd1a678713a9fabcc8dd42767052d41ba753d08c8ae9b0896a4141b3acef8a9`
- `.config`: `CONFIG_BATTERY_QCOM_PM660_FG=y`, `CONFIG_QCOM_SPMI_RRADC=y`,
  `CONFIG_POWER_SUPPLY=y`; `# CONFIG_CHARGER_QCOM_SMB2 is not set`,
  `BLOCK/MMC/MODULES/DRM` unset.
- `vmlinux` symbols: `fg_probe`, `rradc_probe` present; no `smb2_probe`.
- DTB: `battery@4000` (FG, okay, monitored-battery), `adc@4500`
  (RRADC, okay), `charger@1000` **disabled**, `simple-battery`
  3150000 µAh / 3300000–4350000 µV, `gpio-reserved-ranges <8 4>`.

Offline tests: `python3 -m unittest discover -s tools/boot -k battery`
(5 tests: config/DTS invariants, no-write source audit, diag syntax +
read-only check, patch applies cleanly to pristine 6.12, DTB compiles
with charger disabled). Full boot suite must remain green.

**Physical verification: not performed in M8** (per task constraints).
First-boot checklist for the supervised RAM boot: confirm
`/sys/class/power_supply/qcom-battery/{capacity,voltage_now,current_now,temp}`
track stock Android values, RRADC `in_usbin_i/v` responds to cable
plug/unplug, and no charger-related dmesg writes occur.
