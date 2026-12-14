# M9 — CPU Idle, PM660 RTC & Wakeup Sources (Kon-Tiki 2, Linux 6.12)

Offline preparation of CPU idle states, the PM660 RTC alarm, and the
wakeup-source map for the ONYX BOOX Kon-Tiki 2 (`SDM636`). No physical
device was used in this milestone; every hardware-facing claim below
is labelled and the supervised RAM-only validation sequence is in §8.

## 1. Evidence labels & scope gates

- **`VERIFIED_SOURCE`**: read directly from local Linux 6.12 sources,
  the Kon-Tiki 2 review/battery DTS stack, the stock factory DTB
  (`kernel/artifacts/analysis/m4/factory.dts`), or `hw-discovery` docs.
- **`VERIFIED_DEVICE`**: observed on the physical Kon-Tiki 2 (stock
  Android `13752` or earlier KontikiOS RAM boots, M2/M4/M5).
- **`INFERRED`**: derived from source comparison, not yet observed.
- **`UNKNOWN`**: not probed; listed explicitly in §9.

Hard gates for this milestone (unchanged from M5/M8):

1. No OSM/CPRh/DVFS work (that is M5 Stage 2, out of scope here).
2. No unconfirmed deep idle state is reachable in the default image:
   the shipped DTS exposes only CPU retention states (§5).
3. No automatic/system suspend: `CONFIG_SUSPEND` and
   `CONFIG_PM_AUTOSLEEP` stay unset. Wakeup sources are mapped and
   published in sysfs now; suspend-to-RAM is a later, separately
   gated stage (§8 stage E is preparation only).
4. RAM-only `fastboot boot` remains the only hardware path; this
   branch booted nothing.

## 2. CPU idle: stock cpuidle, PSCI, RPM-SMD (VERIFIED_SOURCE)

### 2.1 Upstream Linux 6.12 already describes SDM630 idle states

`arch/arm64/boot/dts/qcom/sdm630.dtsi` (included via `sdm636.dtsi` →
`sdm660.dtsi`, which deletes only `operating-points-v2`, never the
idle states) defines a PSCI firmware node (`compatible =
"arm,psci-1.0"`, `method = "smc"`) and a flat `idle-states` block with
`entry-method = "psci"`. Each CPU node (`CPU0..3` = `cpu@100..103`,
`CPU4..7` = `cpu@0..3` in DT labelling — note the M5 numbering
inversion vs runtime logical IDs) lists five `arm,idle-state` nodes:

| State (DT name) | `arm,psci-suspend-param` | Entry/exit latency (µs) | Min residency (µs) |
|---|---|---|---|
| `pwr-retention` | `0x40000002` | 338 / 423 | 200 |
| `pwr-power-collapse` | `0x40000003` | 515 / 1821 | 1000 |
| `perf-retention` | `0x40000002` | 154 / 87 | 200 |
| `perf-power-collapse` | `0x40000003` | 262 / 301 | 1000 |
| `pwr-cluster-dynamic-retention` | `0x400000F2` | 284 / 384 | 9987 |
| `pwr-cluster-retention` (×2) | `0x400000F3`, `0x400000F4` | 338 / 423, 515 / 1821 | 9987 |
| `perf-cluster-dynamic-retention` | `0x400000F2` | 272 / 329 | 9987 |
| `perf-cluster-retention` (×2) | `0x400000F3`, `0x400000F4` | 332 / 368, 545 / 1609 | 9987 |

All ten states were reproduced verbatim in the compiled
`board.dtb` of the §7 build (`idle-state-name` strings present);
the safe DTS references only the two `…_CPU_SLEEP_0` retention
states (§5), the rest stay defined but unreachable.

### 2.2 Driver selection (mainline, no patch)

- `CONFIG_ARM_PSCI_CPUIDLE` (`drivers/cpuidle/cpuidle-psci.c`) is the
  matching driver for `entry-method = "psci"` DT states on arm64; it
  selects `DT_IDLE_STATES`/`CPU_IDLE_MULTIPLE_DRIVERS`. Its
  `CONFIG_ARM_PSCI_CPUIDLE_DOMAIN` sibling implements the
  *hierarchical* (genpd) layout; SDM630 uses the *flat* layout, so
  the domain driver stays off (`# CONFIG_ARM_PSCI_CPUIDLE_DOMAIN is
  not set`). `CONFIG_CPU_IDLE_GOV_MENU=y` provides the tickless
  governor; `CONFIG_NO_HZ_IDLE=y` makes the menu governor applicable.
- PSCI itself needs no config action: `CONFIG_ARM_PSCI_FW` is a
  promptless bool selected by arm64, and the device already enters
  via PSCI `CPU_ON` on every RAM boot (`VERIFIED_DEVICE`, M2).
  Whether Kon-Tiki 2 firmware accepts `CPU_SUSPEND` with the above
  parameters is **`UNKNOWN`** until §8 stage A.
- `CONFIG_PM_DEBUG=y` (on top of M5 `CONFIG_DEBUG_FS=y`) exposes
  `/sys/kernel/debug/wakeup_sources` for the runbook.

### 2.3 RPM-SMD has no idle role upstream (VERIFIED_SOURCE)

There is no RPM-SMD CPU-idle driver in Linux 6.12 for SDM660:
`drivers/cpuidle/` contains only `cpuidle-qcom-spm.c` (legacy
Krait/MSM SPM, not SDM660). RPM-SMD on this SoC carries clocks,
regulators and `qcom-rpmpd` power domains (M5 Stage 1,
`VERIFIED_DEVICE`); low-power CPU/cluster states are entered through
PSCI `CPU_SUSPEND`, with firmware performing any RPM-side collapse.
Stock Android instead used the vendor `msm_idle` driver exposing
`wfi`/`ret`/`pc` states on CPU0 (42/63/376 µs) and CPU4 (39/60/324 µs)
with only `pc` counters advancing in the M0 snapshot
(`VERIFIED_DEVICE`, hw-discovery `power.md`). The stock numbers are
a sanity reference for §8 residency expectations; they do not map
1:1 onto the PSCI parameter encoding.

## 3. PM660 RTC & alarms (VERIFIED_SOURCE)

- Upstream `pm660.dtsi` already describes the RTC:
  `rtc@6000` under `pmic@0`, `compatible = "qcom,pm8941-rtc"`,
  `reg = <0x6000>, <0x6100>` (`rtc`/`alarm` regions), IRQ
  `<0 0x61 1 IRQ_TYPE_EDGE_RISING>` (SPMI IRQ 97). No `status =
  "disabled"` — the node is enabled by default once the driver is
  compiled; our DTS sets `status = "okay"` + `wakeup-source;`
  explicitly.
- Driver: `drivers/rtc/rtc-pm8xxx.c` (`CONFIG_RTC_DRV_PM8XXX`,
  depends `MFD_SPMI_PMIC`, already `=y` in `mainline-probe.config`).
  It implements `set_alarm` (writes the alarm registers, toggles
  `alarm_en`), alarm IRQ handling, and unconditionally calls
  `device_init_wakeup(&pdev->dev, 1)` at probe — so a booted system
  has a wakeup-capable RTC whose alarm can be armed from userspace
  (`/sys/class/rtc/rtc0/wakealarm`, `RTC_SET_ALARM` ioctls).
- Factory corroboration: stock DTB carries `qcom,pm660_rtc`
  (`qcom,qpnp-rtc`, `…_rw@6000`, `…_alarm@6100`,
  `qcom,qpnp-rtc-alarm-pwrup = <0x00>`) — the same two register
  windows (`VERIFIED_SOURCE`). Alarm-power-up is off in factory DT,
  matching a plain wakeup-alarm semantic (`INFERRED`).
- Gaps: end-to-end behaviour on Kon-Tiki 2 (SPMI IRQ delivery to the
  AP, alarm accuracy, RTC time validity after ABL entry, whether the
  32 kHz domain survives PSCI cluster states) is **`UNKNOWN`** until
  §8 stage B. `idle-diag.sh` only *reads* RTC attributes; arming an
  alarm is a deliberate runbook step over SSH.

## 4. Wakeup-source map

Reconstructed from factory DTB, GPIO_MAP, M4 device data, and 6.12
driver sources. "Driver honours wakeup" = the 6.12 driver actually
registers a wakeup source / `enable_irq_wake` path; with
`CONFIG_SUSPEND` off these properties publish capability in sysfs
and take effect once a suspend stage exists (`INFERRED`).

| Source | Path / pin | Code / IRQ | Driver honours wakeup? | Evidence |
|---|---|---|---|---|
| Power button | PM660 PON `kpdpwr` (SPMI `<0 8 0>`) | `KEY_POWER` (116, `0x74`) | Yes — `pm8941-pwrkey` calls `device_init_wakeup(1)`, `enable_irq_wake` in its PM hooks | Factory `qcom,pon_1` code `0x74` `VERIFIED_SOURCE`; `qpnp_pon` enumerated `VERIFIED_DEVICE` (stock) |
| Back button | PM660 PON `resin` (SPMI `<0 8 1>`) | `KEY_BACK` (158, `0x9e`) | Yes (same driver) | Factory `qcom,pon_2` `0x9e` `VERIFIED_SOURCE`; `RESIN` listed in GPIO_MAP `VERIFIED_DEVICE` |
| Cover / SW_LID | TLMM GPIO105, active-low, pull-up | `EV_SW`/`SW_LID` (0), IRQ 41 | Yes — `gpio-keys` reads `wakeup-source`, `device_init_wakeup` + `enable_irq_wake` | M4 30-min soak transitions `VERIFIED_DEVICE`; upstream lid DTS node flow |
| Touchscreen wake | FT5436 IRQ TLMM67 (BLSP I2C4 `@08`) | EDGE_FALLING | **No** — `edt-ft5x06` 6.12 has suspend/resume but no `enable_irq_wake`/`device_init_wakeup`; node also lives in a sibling DTS stack, not the idle stack | Node `VERIFIED_SOURCE` (develop touchscreen DTS); wake = `UNKNOWN`, needs a future driver patch (§5) |
| USB attach/session | `usb3_dwc3` (QUSB2 HS peripheral in review DTS) | DWC3 wakeup | Partially — DWC3 core reads `device_may_wakeup()` into `dwc->sys_wakeup` and gates suspend paths on it; gadget connect-wake from SoC suspend unproven | Driver plumbing `VERIFIED_SOURCE`; end-to-end `INFERRED`/`UNKNOWN`. Charger-IRQ wake path belongs to the charger branch (unmerged) |
| RTC alarm | PM660 RTC alarm SPMI IRQ 97 | alarm expiry | Yes — `rtc-pm8xxx` `device_init_wakeup(1)` at probe | §3; end-to-end `UNKNOWN` |
| Volume-up (not enabled) | PM660L GPIO7, `KEY_VOLUMEUP` (115) | `gpio-keys/vol_up` in factory DT | Yes (gpio-keys) | Factory node present `VERIFIED_SOURCE`; a physical VolUp button on Kon-Tiki 2 is **not** confirmed — intentionally not enabled here |

Stock Android corroborates the physical set: input nodes
`qpnp_pon`, `onyx-hall` (with `power/wakeup=enabled`),
`fts_ts` are enumerated `VERIFIED_DEVICE` (hw-discovery `touch.md`),
and stock config shows `CONFIG_SUSPEND`/`PM_AUTOSLEEP` present but
with no verified suspend cycles (`VERIFIED_DEVICE` absence).

## 5. Design: safe default, gated deep variant, zero kernel patches

All required functionality is mainline 6.12, so this branch ships
**no kernel patch** — only DTS property overrides on existing nodes
and a config fragment. (Re-verified against the §7 build: every
driver below is upstream; the only applied patch remains the M8
battery-monitor backport inherited from the baseline recipe.)

- `tools/boot/dts/frag-idle-safe.dtsi` (profile `idle-safe`, on
  peripherals+battery): restricts every CPU's `cpu-idle-states` to
  its cluster retention state (`PERF_CPU_SLEEP_0` / `PWR_CPU_SLEEP_0`
  only, psci-suspend-param `0x40000002`) and enables the PM660 RTC.
  PON Power/Back and the TLMM105 `SW_LID` come unchanged from
  `frag-buttons-led.dtsi`/`frag-lid.dtsi`. Deliberate deviation from
  the bring-up branch: **no `wakeup-source;` anywhere** — SUSPEND
  stays off, so it would only publish sysfs wakeup capability, and
  integration policy forbids unverified wakeup-sources in every
  profile (enforced in `checks.dtb_generic`). The rtc-pm8xxx driver
  calls `device_init_wakeup()` itself at probe.
- The bring-up branch's deep variant (`-idle-deep.dts`, full
  five-state list per CPU) is **not integrated**:
  power-collapse/cluster states stay disabled and unreachable. It
  remains gated behind §8 stages A–C in a separate reviewed change.
- `tools/boot/idle.config` — the incremental fragment only:
  `CPU_IDLE` + menu governor + `ARM_PSCI_CPUIDLE` (flat layout),
  `NO_HZ_IDLE`, `PM_DEBUG`, `RTC_CLASS`/`RTC_DRV_PM8XXX`, and explicit
  `# CONFIG_SUSPEND is not set` / `# CONFIG_PM_AUTOSLEEP is not set`.
  `INPUT`/`INPUT_MISC`/`INPUT_PM8941_PWRKEY`/`KEYBOARD_GPIO` already
  come from `peripherals.config`/`lid.config` in the unified tree.

Future candidate patch (not in this branch): add `enable_irq_wake`
+ `device_init_wakeup` under `wakeup-source` to `edt-ft5x06`. It is
deferred deliberately: the touchscreen driver is a sibling-branch
backport, and its suspend path also powers the touch rails — wake
semantics need hardware data first (§8 stage D note).

## 6. Diagnostics

`tools/boot/idle-diag.sh [interval_s] [samples]` (default 5 s × 12)
is read-only NDJSON (never writes sysfs, never arms an alarm):

- `cpu_idle`: per-CPU cumulative `[time_us, usage]` for every
  `cpuidle/state*` plus `current_driver`/`current_governor_ro`.
  Residency = Δ`time` / (Δuptime × 1e6) per state between samples;
  idle entry rate = Δ`usage` / Δt.
- `wakeup_sources`: `/sys/kernel/debug/wakeup_sources` rows
  (name, active_count, total_time_ms) when readable.
- `rtc`: per-`rtcN` name, time/date, `since_epoch`, `wakealarm`,
  `alarm_time` (reported, never set here).
- `input_wakeup`: input devices publishing `power/wakeup=enabled`
  (expect `pm8941-pwrkey`, resin, gpio-keys once probed).
- `battery`: FG psy capacity/voltage/current/charge_now/status for
  energy correlation. Caveat: over USB-NCM the FG sees charge
  current, so absolute draw needs the §8 stage-C disconnected
  protocol; within-boot deltas still expose idle-vs-busy trends.

## 7. Build & offline verification (`VERIFIED_SOURCE`, host-only)

RAM image via the unified pipeline (the only supported build;
`build_ram_kernel.sh` refuses to run):

```sh
python3 tools/kbuild/kbuild.py release idle-safe --force
```

Verified offline:

- `.config`: `CONFIG_CPU_IDLE=y`, `CONFIG_ARM_PSCI_CPUIDLE=y`,
  `# CONFIG_ARM_PSCI_CPUIDLE_DOMAIN is not set`,
  `CONFIG_RTC_DRV_PM8XXX=y`, `CONFIG_INPUT_PM8941_PWRKEY=y`
  (via peripherals), `CONFIG_PM_DEBUG=y`;
  `# CONFIG_SUSPEND is not set`, `# CONFIG_PM_AUTOSLEEP is not set`;
  `BLOCK/MMC/MODULES/DRM/FB` unset.
- `vmlinux` symbols (kbuild gate): `psci_cpuidle_driver`,
  `pm8xxx_rtc_driver`, `pm8941_pwrkey_driver`, `fg_driver`.
- Decompiled DTB (`checks.idle_retention_only`): one
  `cpu-idle-states` entry per CPU (8×1), each resolving to a
  retention state with psci-suspend-param `0x40000002`, no
  `wakeup-source;` anywhere, pwrkey `linux,code = <0x74>`,
  resin `<0x9e>`, SW_LID gpios
  `<105 GPIO_ACTIVE_LOW>` with `EV_SW`, `gpio-reserved-ranges =
  <0x08 0x04>` preserved, charger still disabled.
- Tests: `python3 tools/kbuild/kbuild.py test` (full offline gate,
  no skips). Idle coverage: `tools/boot/test_idle.py` (config/DTS
  invariants, deep variant absent, diag read-only) and DTB-level
  retention-only checks plus a deep-state negative control in
  `tools/kbuild/test_dtb.py` / `checks.idle_retention_only`.

**Physical verification: not performed in M9** (per task constraints).

## 8. Hardware validation runbook (supervised RAM-only, future)

Prerequisites for every stage: stock Android verified via ADB
(`Kon_Tiki2`, `sys.boot_completed=1`, build `13752`) before/after;
off-host EDL backup exists; `fastboot boot` only (never flash);
explicit timeouts; one diagnostic change per boot; any hang →
M2 recovery (Power ~20 s reset → stock Android → confirm ADB), and
the image is not retried blindly.

- **Stage A — retention-idle smoke (safe image):** boot the §7
  image; expect NCM SSH up, `cpuidle/current_driver` = `psci`,
  governor `menu`. Run `idle-diag.sh 5 12` at idle: expect the
  single retention state accumulating `time`/`usage` on all 8 CPUs
  with **no** power-collapse/cluster rows, `wakeup_sources` present,
  0 failed systemd units. *Fail criteria:* NCM drops, counters
  frozen at 0 with high steal, or any `05c6:900e` — revert to the
  M8 battery image and bisect by removing `idle.config` only.
- **Stage B — inputs & RTC:** expect `rtc0` = PM660 (`pm8xxx`),
  `/proc/interrupts` showing SPMI IRQ 97 and PON IRQs; `idle-diag`
  `input_wakeup` lists pwrkey/resin/gpio-keys as `enabled`; Power
  and Back emit `KEY_POWER`/`KEY_BACK` (evtest), cover emits
  `SW_LID` transitions (M4 polarity). Then, as the single deliberate
  write: arm `wakealarm` ≈ +2 min, idle the device, confirm the
  alarm IRQ fires and `since_epoch` tracks host time; disarm after.
  *Fail criteria:* fast IRQ storm from PON/RTC → disable that node
  in DTS variant and re-run stage A only.
- **Stage C — energy sanity:** with `idle-diag` + `battery-diag.sh`
  concurrent, compare FG `current_now`/`charge_now` deltas between
  busy (SSH load) and idle periods. Note the NCM/USB charging bias
  (§6): record capacity slope over a ≥30 min idle soak and, between
  boots, charge_now deltas with USB disconnected (device off/NCM
  down) as the disconnected-draw estimate. No numeric pass bound is
  set in advance (`UNKNOWN` baseline) — the deliverable is data.
- **Stage D — deep idle (gated, not integrated):** only after A–C
  pass may a separate reviewed change integrate the deep variant
  (compile first, new hash recorded), then boot it supervised.
  Expect residency appearing in `*-power-collapse` and
  `*-cluster-*` states and correct wake on lid/RTC/USB events.
  *Fail criteria:* hang, lost NCM, or frozen counters → discard the
  deep variant; do not iterate on hardware without a new hypothesis.
  Touchscreen wake stays out of scope until the §5 future patch.
- **Stage E — suspend (separate future milestone):** enabling
  `CONFIG_SUSPEND` and testing `mem` wake from RTC/lid/PON/USB is
  **not** part of this branch; entries here only prepare the map.

## 9. UNKNOWN / blockers

1. Kon-Tiki 2 firmware acceptance of PSCI `CPU_SUSPEND` params
   (`0x40000002` retention first; deep params gated in §8D).
2. PM660 RTC alarm IRQ delivery + time validity across boots.
3. Whether `wakeup-source` on `usb3_dwc3` yields gadget
   connect-wake in any future suspend stage (USB2-only PHY build).
4. Touchscreen wake path (driver lacks `enable_irq_wake`; §5).
5. Physical presence/role of the factory `KEY_VOLUMEUP` node.
6. Absolute idle draw on battery (measurement protocol in §8C;
   USB-NCM bias unresolved by design).
7. Any suspend-to-RAM behaviour (deliberately unimplemented here).
