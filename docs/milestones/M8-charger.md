# M8 Stage 2 — SMB2 Charging: Monitor-Only by Default, Active Control Blocked

Offline preparation of a **safe monitor-only** Qualcomm SMB2 charger
for the **ONYX BOOX Kon-Tiki 2 (SDM636, PM660)** under Linux 6.12,
plus a *compiled-out* experimental active-charging path.
**No physical device was used.** Hardware verification is pending a
separate supervised RAM-only boot (sequence in §7).

## 1. Evidence labels

- **`VERIFIED_SOURCE`**: factory DTB
  (`kernel/artifacts/analysis/m4/factory.dts`), Linux 6.12 sources,
  `hw-discovery/docs/hardware/power.md`, M8 battery milestone.
- **`VERIFIED_DEVICE`**: stock Android 13752 observations recorded in
  earlier milestones only.
- **`INFERRED`**: comparison of downstream vs upstream behaviour.
- **`UNKNOWN`**: not observable from sources available offline.

## 2. Factory SMB2 configuration (`VERIFIED_SOURCE`, factory.dts)

PM660 (SPMI USID 0) node `qcom,qpnp-smb2` (`qcom,pmic-revid 0x78`):

| Item | Factory value | Notes |
|---|---|---|
| `qcom,wipower-max-uw` | `0x4c4b40` = 5,000,000 µW | Wireless power ceiling (no receiver on this reader — `INFERRED` unused) |
| `qcom,thermal-mitigation` | `<0x2dc6c0 0x2625a0 0x1e8480 0x16e360 0xf4240 0x7a120>` = 3.0/2.5/2.0/1.5/1.0/0.5 A (µA) | 6-step thermal-mitigation current table. **Upstream has no thermal-mitigation support at all** |
| `onyx,hold-wakeup-in-charging` | present (boolean) | Factory/OEM wakeup policy while charging; upstream ignores it (`UNKNOWN` semantics) |
| PD PHY `qpnp-pdphy@1700` | `vbus-supply`/`vconn-supply` from SMB2 vbus/vconn regulators | USB-PD sink caps `<0x1388 0xbb8 0x2328 0xbb8>` (raw; encoding `UNKNOWN`, likely 5 V/9 V PDOs) |
| IIO channels | `charger_temp`, `charger_temp_max`, `usbin_i`, `usbin_v` (RRADC) | Upstream consumes only `usbin_i/v` (channels 3/4 of `pm660_rradc`) |

Sub-peripherals/IRQs (factory): `chgr@1000` (chg-error,
chg-state-change, step-chg\*), `otg@1100`, `bat-if@1200` (bat-temp,
bat-ocp, bat-ov, bat-low, bat-therm/id-missing, bat-terminal-missing),
`usb-chgpth@1300` (**usbin-plugin**, usbin-icl-change, type-c-change, …),
`dc-chgpth@1400`, `chgr-misc@1600` (**wdog-snarl/bark**, aicl-fail/done,
high-duty-cycle, input-current-limiting, temperature-change,
switcher-power-ok), `pdphy@1700`.

Battery profile (`4477022_idea_h6630_cholipower_3150mah_…`, see
M8-battery.md §3): max voltage **4,350,000 µV**, CC→CV threshold
**4340 mV** (`0x10f4`), FG recharge voltage **4300 mV** (`0x10cc`),
FG cutoff voltage **3300 mV** (`0xce4`), cutoff current raw `0x64`
(unit `UNKNOWN` offline), batt-id **100 kΩ**, beta 3440 K, capacity
**3150 mAh**.

**Absent from the factory DTB** (`VERIFIED_SOURCE`, searched):
explicit fast-charge current, pre-charge current, float voltage,
input-current-limit, JEITA thresholds, AICL thresholds and watchdog
timeout properties under `qpnp-smb2`. Those limits therefore live in
the *downstream driver's built-in defaults* and FG firmware profile —
which are **not available as auditable source offline** (`UNKNOWN`).
This is the central blocker for active control (§6).

Stock snapshot (`VERIFIED_DEVICE`, hw-discovery M0): USB powered,
status charging, health good, level 72 %, 4118 mV, 25.0 °C,
**max charging current 500,000 µA** (reported limit at that moment,
not a measured draw; the attached source type then is `UNKNOWN`).

## 3. Upstream Linux 6.12 SMB2 driver (`VERIFIED_SOURCE`)

`qcom_pmi8998_charger.c` binds `qcom,pm660-charger`/`qcom,pmi8998-charger`
(`reg 0x1000`, `CONFIG_CHARGER_QCOM_SMB2`). PM660 DTS IRQs:
`usb-plugin` (0x13/4), `bat-ov` (0x12/2), `wdog-bark` (0x16/1),
`usbin-icl-change` (0x13/6) — all four exist in the factory map above.

Probe/active behaviour (all writes, therefore unsafe by default):

- `smb2_init_hw()` applies `smb2_init_seq`: enables charging
  (`CHARGING_ENABLE_CMD`), pre-charge **500 mA**, fast-charge cap
  **1 A** (`1000000/CURRENT_SCALE_FACTOR`, scale 25,000 µA/LSB),
  disables the charger watchdog (`SNARL_BARK_BITE_WD_CFG=0`), enables
  AICL, sets USB51 SDP mode, Type-C/VCONN and FG-update bits.
- Float voltage written from `simple-battery`
  `voltage_max_design_uv`: `(uv − 3487500)/7500 + 1` → for the Kon-Tiki
  2 design value 4,350,000 µV the register value is **116**. Whether
  this PMI8998-derived encoding is correct for PM660 is `UNKNOWN`
  (factory CC→CV threshold is 4340 mV, §2).
- Status work (on `usb-plugin`, 1.5 s delay): APSD read, **APSD rerun
  write** on timeout, **input-current-limit write** by charger type
  (SDP 500 mA / CDP 1.5 A / DCP 1.5 A — upstream constants, not
  factory-verified for this reader).
- `wdog-bark` handler **pets the watchdog** (`regmap_write` of
  `BARK_BITE_WDOG_PET` — note: upstream writes `0x643` *without*
  `chip->base`; suspected upstream bug, `UNKNOWN`).
- Reported properties: `online` (power-path status), `status`
  (charger state machine), `health`, `usb_type` (APSD),
  `current_max` (ICL_STATUS, read) / `current_now` / `voltage_now`
  (RRADC IIO, gated on status==CHARGING), manufacturer/model.
- **Bug fixed by this stage**: `health` used an exact-match `switch`
  on a bitmask register; combined bits fell through to GOOD. Now
  evaluated as bitmask tests (OV > too-hot > too-cold > soft limits).

Suspend/shutdown (upstream): **no PM hooks at all**. The only PM
interaction is `dev_pm_set_wake_irq(usb-plugin)`. Device behaviour
with AP suspended/off is therefore whatever the PMIC/FG firmware
were left programmed with (`UNKNOWN` on Kon-Tiki 2; SMB2 hardware
JEITA/termination is autonomous by design — `INFERRED`).

## 4. Stage 2 implementation (monitor-only by default)

Patch `tools/boot/patches/0014-power-supply-qcom-smb2-monitor.patch`
(group `charger-monitor`; applies on Linux 6.12 + M8 patch 0006, the
unified renumbering of the bring-up branch's 0002), files:

- `drivers/power/supply/qcom_pmi8998_charger.c` — new `monitor_only`
  mode (default):
  - DT `qcom,monitor-only` (shipped DTS) or *absence* of any mode
    property ⇒ monitor-only. `qcom,active-charging-experimental`
    additionally requires `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`
    (new Kconfig, default `n`); both properties together, or active
    requested without the config, **fail probe with `-EINVAL`**
    instead of silently changing mode.
  - Monitor-only probe: **no `smb2_init_hw()`**, no float-voltage
    write, no setters (`desc->set_property`/`property_is_writeable`
    cleared, so userspace cannot write `current_max`); missing
    battery-info is non-fatal (warn only).
  - Monitor-only runtime: status work only calls
    `power_supply_changed()` (no APSD rerun, no ICL write);
    `wdog-bark` logs and notifies **without petting** (a bite stops
    charging — fail-safe direction; whether the watchdog is even
    enabled when Linux boots is `UNKNOWN`).
  - IRQ handling otherwise unchanged: `bat-ov` (read + notify),
    `usb-plugin` (notify + delayed work; wake IRQ), `usbin-icl-change`
    (notify). All request failures remain fatal via `dev_err_probe`.
  - No suspend/resume/shutdown hooks added (comment in probe):
    monitor-only keeps no state and writes nothing; in active mode
    nothing would stop/restore PMIC config across suspend/shutdown.
- `drivers/power/supply/Kconfig`, DT binding
  `qcom,pmi8998-charger.yaml`: new symbols/properties incl. warnings.
- `tools/boot/dts/frag-charger-monitor.dtsi` — on top of
  `frag-battery.dtsi`: `&pm660_charger` okay with `qcom,monitor-only`,
  `monitored-battery = <&battery>`. The board baseline disables the
  charger in every other profile.
- `tools/boot/charger.config` (SMB2=y, active unset). The bring-up
  branch's active variant (`charger-active.config` + active DTS,
  `DO NOT BOOT`) is **not integrated**: the patch keeps the gated
  active code path, but `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`
  is policy-forbidden in every profile and no integrated DTS carries
  `qcom,active-charging-experimental`, so active mode cannot be
  built or requested. Bringing it in would need its own reviewed
  change clearing the blockers below.
- `tools/boot/charger-diag.sh` — read-only NDJSON sampler for the
  charger psy + battery psy.
- `tools/boot/test_charger.py` — offline tests (§5).

Interaction with the M8 fuel gauge: the FG psy (Battery) and charger
psy (USB) are independent; no `power-supplies` link is added (the
monitor-only FG driver does not consume one). FG `status` derives
from FG current sign; charger `status`/`health`/`online` now come
from SMB2 registers, closing the M8 gap (§5.1/§5.2 of M8-battery.md).
Both drivers share the RRADC IIO provider (charger: `usbin_i/v`).

## 5. Build & offline verification (`VERIFIED_SOURCE`, host-only)

Monitor RAM image via the unified pipeline (the only supported
build; `build_ram_kernel.sh` refuses to run):

```sh
python3 tools/kbuild/kbuild.py release charging-monitor --force
```

Result: `.config` has `CONFIG_CHARGER_QCOM_SMB2=y`,
`# CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL is not set`,
`CONFIG_BATTERY_QCOM_PM660_FG=y`, BLOCK/MMC/MODULES/DRM unset;
Result: `.config` has `CONFIG_CHARGER_QCOM_SMB2=y`,
`# CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL is not set`,
`CONFIG_BATTERY_QCOM_PM660_FG=y`, BLOCK/MMC/MODULES/DRM unset;
`smb2_probe`/`fg_probe`/`rradc_probe` symbols present. SHA-256:
Image `25cf993b…`, Image.gz `c10d87ac…`, board.dtb `c9034bc0…`,
boot image `d24588ed…`, .config `245cc270…` (full hashes in the
gitignored build `SHA256SUMS`). DTB: `charger@1000` okay +
`qcom,monitor-only;`, FG okay, `gpio-reserved-ranges <8 4>` kept.

The active variant was compile-checked on the bring-up branch only;
it is not integrated here (see above) and must never be booted.

Tests: `python3 tools/kbuild/kbuild.py test` (full offline gate, no
skips). Charger coverage: `tools/boot/test_charger.py` (config/DTS/
patch-structure invariants, diag read-only), patch 0006→0014
application to pristine 6.12 (TestPatchApplication), and DTB-level
monitor-only/no-active checks plus negative controls in
`tools/kbuild/test_dtb.py` / `checks.charging_monitor_only`.

**Physical verification: not performed** (per task constraints).

## 6. Active-charging blockers (why it stays disabled)

1. **Factory current/voltage defaults are not in DT** (§2): downstream
   fast-charge, pre-charge, float and ICL defaults are `UNKNOWN`;
   upstream constants (1 A cap, 500 mA pre-charge, SDP/CDP/DCP
   0.5/1.5/1.5 A) are PMI8998-derived, not Kon-Tiki 2-verified.
2. **Float encoding for PM660 unverified** (upstream formula vs
   factory 4340 mV CC→CV threshold, §3).
3. **Thermal mitigation unsupported upstream**: factory 3.0→0.5 A
   6-step table has no mainline consumer; enabling charging without
   it removes a factory safety layer.
4. **JEITA**: thresholds live in FG firmware parameters / downstream
   defaults (`UNKNOWN` values and which block owns them on PM660);
   upstream `JEITA_EN_CFG` handling is absent from the init sequence.
5. **Watchdog policy**: factory timeouts/petting cadence `UNKNOWN`;
   upstream disables it at probe and its pet write lacks `chip->base`.
6. **AP-off/suspend behaviour unverified**: no PM hooks upstream;
   whether SMB2+FG charge autonomously and safely with the AP off,
   and what `onyx,hold-wakeup-in-charging` requires, is `UNKNOWN`.

Until 1–6 are cleared with hardware data, active mode must remain
exactly as shipped: code present, config default off, DT property
absent from every default DTS, probe refusing partial activation.

## 7. Future hardware validation sequence (supervised, RAM-only)

Prerequisites: stock Android verified via ADB (`Kon_Tiki2`,
`sys.boot_completed=1`, build 13752) before/after; off-host EDL
backup exists; `fastboot boot` only (never flash); single-single
diagnostic change per boot; timeouts on all host commands.

1. **Monitor smoke (unplugged→plug)**: boot monitor image, cable
   unplugged first. Expect `pm660-charger` psy present, `online=0`,
   status discharging; dmesg `monitor-only: no charging control
   writes at probe`; FG capacity tracks stock values.
2. **Plug event**: attach USB; expect `online=1`, status transitions,
   `usb_type` settles, `current_now`/`voltage_now` (RRADC) non-zero
   while charging, `current_max` readable and unchanged across
   samples (proves no ICL writes); unplug returns to discharging.
   Record whether charging continues autonomously under Linux
   (stock-charged state) — this distinguishes AP-owned vs HW-owned
   charging today (`UNKNOWN` until this step).
3. **Watchdog observation**: ≥30 min plugged soak; watch for
   `wdog bark (monitor-only, not petting)` and any charge stop
   (bite). If bite stops charging, decide petting policy *with data*
   before any active work.
4. **Suspend/shutdown probes** (separate boots, one change each):
   `systemctl suspend` with cable plugged (wake on plug/unplug via
   wake IRQ?), controlled reboot to Android (confirm charge state
   and ADB return), and AP-off charge observation with the cable
   attached and the reader otherwise idle.
5. **Thermal/JEITA**: only after steps 1–4, ambient-varied soaks
   comparing FG `temp`/`health` vs stock Android thresholds; no
   artificial heating/cooling beyond safe ambient ranges.
6. **Active mode gate (not integrated)**: only with measured factory
   defaults for §6.1–6.5 (e.g. from a stock capture of SMB2 registers)
   may a separate reviewed change integrate an active config fragment
   + DTS (the bring-up branch's `charger-active.config`/active DTS
   were deliberately not carried over) and build it for a supervised
   RAM boot, starting at the most conservative limits.

Any unresponsive boot: follow the M2 recovery guide (power-button
reset → stock Android → confirm ADB) and do not repeat the image
blindly.
