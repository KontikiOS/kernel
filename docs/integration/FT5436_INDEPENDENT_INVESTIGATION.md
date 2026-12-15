# FT5436 independent failure investigation (branch `ts-audit`)

Base: `qa/ft5436-enxio` @ `b521173` (worktree `kernel-touchscreen-audit`).
Scope: independent offline re-analysis of the ONYX BOOX Kon-Tiki 2 (SDM636)
FocalTech FT5436 probe (`edt_ft5x06 0-0008`, every register read `-ENXIO`).
No device was used. **Root cause is not proven on hardware**; this document
records new facts, proven software deviations, fixes, controlled experiment
variants and the next supervised hardware run.

Evidence labels: `VERIFIED_SOURCE` (stock DTB/Image/disassembly/mainline source),
`VERIFIED_DEVICE` (existing QA logs only), `INFERRED`, `UNKNOWN`.

> **Hardware update (2026-12-15):** a supervised RAM-only boot of the enhanced
> `diag-touchscreen` image `90f0f832…` (run4, logs in
> `qa-evidence/touchscreen/run4-20261215T060929Z/`) completed `fastboot boot`
> but produced no USB/NCM/ADB before the device was manually recovered to
> Android `13752`. The offline regression investigation is in
> [`FT5436_DIAG_REGRESSION.md`](FT5436_DIAG_REGRESSION.md): patch `0016` called
> its early diagnostic before `tsdata->client` was assigned (verified source
> defect), and the same defect existed in `eac02140…`. The plan below is
> superseded by the minimal `diag-touchscreen-l11` image and the separate
> `diag-touchscreen-l11-stockseq` controlled profile; **no further hardware
> boot without explicit permission**.

## 1. What the `-ENXIO` actually proves

`i2c_qup` returns `-ENXIO` only through `qup_i2c_wait_for_complete()`:

```c
if (qup->bus_err || qup->qup_err)
        ret = (qup->bus_err & QUP_I2C_NACK_FLAG) ? -ENXIO : -EIO;
```

Thus the five (and diagnostic twelve) `-6` failures are **hardware NACKs seen by
the QUP address phase**, not timeouts, bus-busy/arbitration errors or a missing
IRQ: `QUP_I2C_STATUS` had the NACK bit set, `qup_i2c_bus_active()` returned idle,
and the interrupt count equals the number of transfers. A powered-but-silent or
unpowered/high-Z slave both produce this clean NACK. The QUP controller itself
is generating a valid START + address byte.

Mainline `i2c-qup` builds the address with `i2c_8bit_addr_from_msg()`
(`0x08 << 1 = 0x10` on the wire). Stock `fts_read()`/`fts_write()` also use
`client->addr` (7-bit `0x08`) in two-message repeated-start transfers; the
normal stock probe reads `0xA3` and `0x9F` through that exact path.
**No address, 7/8-bit, transfer-format or bus-scan discrepancy exists.**

Note on debugfs: `pinctrl-msm`'s `msm_gpio_dbg_show_one()` prints a separately
tracked `in`/`out` bit; its `in low` for `gpio14/15` in I2C function is not a
measurement of SDA/SCL idle level (the working I2C6 pins show the same string).
Do not use that line to conclude the bus is low.

## 2. Stock call graph, including early board code

`VERIFIED_SOURCE` from the stock 4.4.194 Image disassembly (symbols from
`fts_*`/`onyx_tp_*`/strings):

1. `fts_ts_probe()` (`device_initcall`; built-in):
   - allocates data/workqueue/input, parses DT (`onyx_tp_dt_parse`: `vdd`,
     `vcc`, `irq_gpio`, `rst_gpio`, `vdd-ctrl-gpio`, `vcc-ctrl-gpio`,
     `vcc-max-microvolt` default 3,000,000), reads `focaltech,chip_type`
     (`0x54360402`, bit 11 = 0), sets up input.
   - `onyx_tp_hw_init(&tp->hw, 1)`:
     - requests IRQ/RST/VCC-ctrl/VDD-ctrl GPIOs;
     - `onyx_tp_regulator_init(vdd, 1800000)` and `(vcc, 3000000)`;
     - io-init: IRQ **input**, RST **output raw 1**, VCC-ctrl **output raw 1**
       (TLMM61), VDD-ctrl **output raw 1** (TLMM62);
     - `onyx_tp_power(&tp->hw, 1)`: `regulator_enable(vdd)` then
       `regulator_enable(vcc)`, then re-writes both ctrl GPIOs raw 1.
   - `fts_reset_proc(200)`: RST raw 0 -> `msleep(1)` -> raw 1 -> `msleep(200)`.
   - `fts_wait_tp_to_valid()`: 5 x (`fts_read_reg(0xA3)`, `fts_read_reg(0x9F)`);
     any error / non-matching pair -> `msleep(200)`.
   - `fts_get_chip_types()` matches `{0x56,0x82}`, `{0x58,0x22}`,
     `{0x54,0x22}` (FT5436 entry flags `0x02`, no HID bit 11).
   - Success path jump goes straight to logging/`fts_ts_save_tp_info()`:
     **no `{0x55,0xAA}` write, no `fts_hid2std()`, no configuration writes and
     no firmware load before the first ACK.** `{0xEB,0xA5,0x09}`/`{0x55,0xAA}`
     belong to HID/boot-id paths only; recorded as a correction already captured
     by patch 0015 and independently re-checked in the disassembly.
2. Stock callers of `onyx_tp_hw_init/power` are the other touch drivers
   (`wacom_i2c_probe`, `cyttsp5_init`, `elan_ts_probe`, `pt_init`) and their
   remove/suspend/resume paths. No early board initcall powers the FT5436 or
   toggles its four pins (`onyx_power_init` is the suspend/resume
   regulator/GPIO freeze framework; `onyx_power_hs` is a suspend GPIO list, not
   boot init).
3. Shared stock consumers of `pm660_l11` (`vdd1v8`) at boot: `tc358762@0b`,
   `max17135@48` (`vddi2c`), MDSS DSI `wqhd-vddio`, camera template (unpopulated),
   wacom/tsc (no driver/disabled). `pm660l_l3` is touch/wacom only. The stock
   E-Ink/display stack is already active when stock touch probes, but the stock
   touch driver still requests its own rails and controls its own switches.
4. Stock DTB has **no pinctrl on `focaltech@08`**; `cap_touch` is referenced
   only by disabled `tsc@24`, and `ts_mux/ts_active` is unreferenced. Mainline's
   `ts_default` (gpio, 4 mA, pull-up) is equivalent within the evidence; the
   I2C4 function/slots (`gpio14/15` func2 = `blsp_i2c4`) match the stock DTB.

## 3. Power rails and downstream vs mainline RPM driver

Actual OTA boot DTB (`konos-stock-boot-dtb.dts`, not the temporary
`/tmp/opencode/ref/leaf-stock.dts` variant) confirms:

| Signal | Stock DT | GPIO | Parent / RPM resource |
|---|---|---|---|
| `vdd-supply` | phandle `0x187` = `pm660_l11` (1.78-1.95 V range) | TLMM **62** `vdd-ctrl-gpio` flag 0 (active-high) | `s4a` 1.805-2.04 V, always-on |
| `vcc-supply` | phandle `0x193` = `pm660l_l3` (1.70-3.60 V range) | TLMM **61** `vcc-ctrl-gpio` flag 0 (active-high) | `pm660l_bob` 3.3-3.6 V -> `vph_pwr` |
| reset | `rst_gpio` flag 1 (active-low) | TLMM **66** | raw 1 = released, 0 = asserted |
| IRQ | `irq_gpio` flag 1 | TLMM **67** | edge/falling |

Mapping is correct in mainline (`l11` LDOA **11**, `l3` LDOB **3**, `bob` BOBB
**1**; supply names `vdd_l8_l9_l10_l11_l12_l13_l14` and
`vdd_l3_l5_l7_l8` resolve on `regulators-1`/`regulators-0`). In run 2,
`regulator_pm660l_l7` / `pm660l_l7` stayed enabled (`l7 enabled 2700000`)
because USB PHY `vdda-phy-dpdm-supply` uses it; l7 carries the **same**
`vdd_l3_l5_l7_l8-supply = <&vreg_bob>` property as l3, so the software
`l3/l7 -> bob` parent chain is exercised by the verified USB path. The storage
profile also uses `bob` for `pm660l_l4` (`VERIFIED_DEVICE`). `l11`'s parent
`s4a` is `regulator-always-on`. Framework state is still **not a hardware
voltage measurement**.

Downstream 4.4 `rpm_vreg_*` vs mainline `qcom_smd-regulator`:

* Stock `qcom,set = <3>` sends both active and sleep RPM state requests;
  mainline sends only `QCOM_SMD_RPM_ACTIVE_STATE` (valid while active; other
  rails, including eMMC, work with active-only).
* Mainline `rpm_reg_set_voltage()` stores the raw constraint minimum in `uV`
  and sends `SWEN`+`UV` in one request at enable. It does not write the
  `selector` output of `set_voltage`, so core's `best_val = list_voltage(selector)`
  uses an uninitialized stack selector (harmless here because no ramp delay and
  no consumer uses that notifier value, but a real upstream driver defect).
* **Proven deviation fixed in this branch:** mainline sent `UV = 1780000` for
  `pm660_l11` (DT minimum). `pm660_ht_lvpldo` is 1504 mV + 8 mV/step, so
  1.78 V is not a valid step (1.776 / 1.784 V are adjacent), and FT5436's
  datasheet gives IOVCC min **1.8 V** (`VDD3` 2.7-3.6 V). Stock
  `onyx_tp_regulator_init()` explicitly requests `vdd = 1800000` (valid step
  37). The DT floor is now `1800000` (range 1.8-1.95 V, shared with E-Ink
  `vdd1v8`). Caveat: the device already boots with `l10/l13` at 1.78 V and
  eMMC works with non-step `l8=1.75 V`, so an invalid step alone is not proven
  fatal; this is a proven software/spec deviation, not yet a proven NACK cause.
* Stock DT has `pm660l_bob` `qcom,init-bob-mode = <2>`, PWM threshold, etc.;
  mainline models BOB voltage/enable only. The eMMC `l4` path exercises BOB on
  mainline and is `VERIFIED_DEVICE`, which lowers the probability that missing
  BOB mode is the blocker.

## 4. Power/reset sequencing: correction and actual difference

**Correction to `FT5436_STOCK_VS_MAINLINE.md`/prior QA:** mainline does *not*
hold reset asserted during regulator power-up. In the patched probe,
`devm_gpiod_get_optional(reset, GPIOD_OUT_HIGH)` (raw low = assert for
ACTIVE_LOW) is called **after** both `regulator_enable()` calls. Before that,
the owner is `pinctrl-0 = ts_default` (function gpio, 4 mA, pull-up; direction
left at reset/bootloader value, normally input/pull-up). Reset is therefore
not requested/driven by the driver during rail ramp; its state there is
pull-up/bootloader-dependent.

Actual stock vs mainline operation order:

| Step | Stock `onyx_tp_hw_init` + `fts_reset_proc(200)` | Mainline `edt-ft5x06` (`ft5436`) |
|---|---|---|
| pre-power pins | IRQ input; RST raw **1**; TLMM61/62 raw **1** | `ts_default` mux/pull-up; fixed regulators already probed output **low** |
| rail voltage | `set_voltage`: 1.8 V / 3.0 V | DT constraints: l11 now 1.8 V, l3 3.0 V |
| rail enable | vdd (l11) then vcc (l3) | iovcc -> parent l11, GPIO62 high, wait 5 ms; usleep; vcc -> parent bob/l3, GPIO61 high, wait 5 ms |
| pre-reset state | RST stays raw 1; switches stay high | RST not owned (pull-up/unknown), switches now high |
| reset | raw 0 -> `msleep(1)` -> raw 1 -> `msleep(200)` immediately after rails | request reset `GPIOD_OUT_HIGH` = raw 0; `msleep(1)` (~10 ms with HZ) -> raw 1 -> `msleep(200)` (~10 ms after rails already up) |
| poll | 0xA3/0x9F, 5 x 200 ms | 0xA3/0x9F, 5 x 200 ms |

New facts: stock **does** actively drive RST and both load switches high before
`onyx_tp_power()` enables PMIC rails; stock also re-writes switches high after
enabling rails and has no setup delay. Mainline drives switches high only
after the parent rail enable, and does not actively release RST before power
(prior fix/pretest H2 wording overclaimed reset-low-during-power). Mainline
adds ~10 ms of fixed-regulator startup delays before reset.

FT5436 datasheet (`D-FT5436-DataSheet-V1.0`, §3.5): VDD3/VDD must rise with
≤5 ms rise time; RST should be low before power and low ≥1 ms after VDD;
reporting starts ≤200 ms after reset; Monitor mode closes the serial port and
**reset is the documented way back to Active mode**. Mainline's post-power low
pulse is comfortably ≥1 ms (observed ~10 ms from HZ granularity) and was
swept 20/100/300 ms in the prior diagnostic without cascading failure; that
does not test the *pre-power* state or switch-before-rail order.

### 4.1 New facts not present in the previous QA reports

1. `-ENXIO` is specifically `qup->bus_err & QUP_I2C_NACK_FLAG`; the QUP
   address phase completes with a clean NACK and the bus returns idle, so it is
   not a timeout/arbitration/QUP-stuck failure.
2. Mainline requests/acquires reset only **after** both regulators are enabled;
   the prior H2 statement that mainline holds reset asserted during power-up is
   not supported by the patched probe order. The actual difference is stock
   actively driving reset high pre-power vs mainline leaving it to pinctrl
   pull-up/bootloader state until after rails.
3. Stock does drive the two load-switch GPIOs high before `onyx_tp_power()` in
   `onyx_tp_hw_init`, then re-writes them high after regulator enable (two
   writes), with no fixed-regulator startup delay; mainline's switches rise
   only after each parent rail enable and core adds 5 ms startup delays per
   rail (~10 ms before reset).
4. l11 was requested at 1.78 V (raw constraint min, not an 8 mV step and below
   FT5436 IOVCC min 1.8 V / stock 1.8 V request); fixed in this branch. Also
   documented: mainline `rpm_reg_set_voltage()` leaves the core `selector`
   uninitialized and sends only active RPM state (stock sends active+sleep).
5. Run 2's `bob enabled` after touch failure is explained by l7 (USB PHY,
   `vdda-phy-dpdm-supply`, summary `l7 enabled 2700000`), which shares the same
   `vdd_l3_l5_l7_l8-supply = <&vreg_bob>` property as l3; storage `l4` also
   exercises BOB on mainline. The l3->bob parent property itself is therefore
   proven to resolve/enable on verified paths.
6. Stock normal probe path performs **no** `0xA4` read, `{0x55,0xAA}` write,
   HID-to-std write or firmware/calibration write before the first ACK; the
   previous branch's 0015 correction is independently confirmed from the
   disassembly. (The stock failure-only path after 5 bad polls does test
   `chip_type` bits 10/11 and can issue `fts_hid2std`, but cannot explain the
   first-read NACK.)
7. `pinctrl-msm` debugfs `in low` on I2C function pins (gpio14/15 and working
   gpio22/23) does not prove the bus is low; `msm_gpio_dbg_show_one()` prints a
   raw bit not the I2C pad state.
8. Actual OTA boot DTB (`konos-stock-boot-dtb.dts`) display coords are
   1872x1404 (`0x750` x `0x57c`); `/tmp/opencode/ref/leaf-stock.dts` is a
   different variant (1264x1680/`coords-flip`). GPIO/rail mappings were checked
   against the actual boot DTB; do not reuse leaf's coords/props.
9. FT5436 datasheet facts relevant to the failure: IOVCC 1.8-3.6 V, VDD3
   2.7-3.6 V; RSTN is active-low and must be low before power and >=1 ms after
   VDD; reporting starts <=200 ms after reset; Monitor mode closes the serial
   port, and reset is the documented exit to Active mode.
10. `onyx_power_hs` is a suspend GPIO list (`suspend-gpio-lists`), not an early
    boot touch initializer; no other stock initcall touches the FT5436 pins.

## 5. Ranked hypotheses (evidence for / against)

| Rank | Hypothesis | For | Against / status |
|---|---|---|---|
| 1 | **Pre-power sequence**: stock drives switches 61/62 and reset high before PMIC rails; mainline turns switches on after parent rails and does not actively drive reset high pre-power | Disassembly confirms exact stock difference; fixed-reg/enable ordering verified; FT5436 has mode/reset sensitivity; new `diag-touchscreen-stockseq` isolates it | Final steady-state pins are the same; switches are simple enables and reset is pulsed correctly after power; datasheet actually asks reset low before power (stock high); no device run yet |
| 2 | **IOVCC request**: mainline asked l11 for 1.78 V (off 8 mV grid, below FT5436 IOVCC min 1.8 V/stock 1.8 V) | Proven code diff; datasheet min; fixed to 1.8 V; `diag-touchscreen` retests | 20 mV is small; l10/l13 1.78 V boot and eMMC non-step l8 works; IOVCC only feeds I/O; RPM rounding unknown |
| 3 | **Rail/switch actually off despite software state**: RPM ACK/framework not proof of physical voltage; GPIO61/62 may not sink/source correctly at the pad | QUP clean NACK is equally consistent with unpowered high-Z chip; no physical measurement; stock shares l11 with E-Ink/display and mainline profile has those drivers absent | RPM SWEN/UV accepted without error; `bob` enable chain executes; storage uses same driver/BOB for eMMC; raw pad reads from updated diag pending |
| 4 | **Reset/FPC/shared-dependency**: reset doesn't reach chip or a display/E-Ink FPC supply/level-shifter is missing in mainline profile | l11 is shared with E-Ink bridge/PMIC; touch profile leaves GPIO35 E-Ink 3.3 V off; no schematic-level proof FPC is independent; datasheet reset is only exit from Monitor | Stock touch node has direct GPIO66 reset and its own l11/l3/61/62; mainline enables l11 and onyx-vsys (frontlight); no DT relation to GPIO35; reset pulse pad read pending |
| 5 | **I2C QUP4 controller/clock/pin**: wrong divider/clock, PIO/tag mode, or bus electrical issue | Pinctrl was initially wrong (fixed); QUP4 uses BLSP1 clock path distinct from working QUP2/i2c6; QUP4 clock rates not yet measured on device | `-ENXIO` proves clean NACK, not timeout/arbitration; pinctrl 12 mA+pull-up matches stock and still NACKs; LM3630A works with same QUP driver on i2c6; static clock tables 19.2/50 MHz and tag address encoding are correct; enhanced diag logs core/iface rates and `QUP_HW_VERSION`/`CLK_CTL` |
| 6 | **Wrong address / firmware/bootloader state**: chip at 0x38/boot mode or left in Monitor mode | FT5436 datasheet/generic modules use 0x38; bootloader/Android may leave chip powered in some mode | Stock `VERIFIED_DEVICE` binds `4-0008`; stock DTF `reg=<0x08>`; stock probe talks 0x08 directly; no bus scan/address write; mainline never writes before first NACK; reset should force Active; no evidence for 0x38 |

Excluded/refuted by independent evidence: address/7-8-bit mismatch and config
writes before ACK (F10/F11 and normal-path disassembly), reset low pulse length
and post-reset wait (sweeps plus datasheet ≥1 ms/≤200 ms), switch polarity
(raw high = enable in both), rail enable order vdd before vcc (both same),
pinctrl 12 mA/pull-up as sole cause (fixed, still NACK), `bob` parent missing
(eMMC l4 uses same parent; `bob` enabled in framework), stock `{0x55,0xAA}` /
`0xA4` bugs (already corrected in 0015; independently confirmed normal path
does neither), debugfs "in low" as bus-stuck evidence (invalid for func2).

## 6. Changes implemented in `ts-audit`

1. **Proven rail/voltage deviation fixed**: `pm660_l11` minimum raised from
   `1780000` to `1800000` (valid 8 mV step, matches stock 1.80 V request and
   FT5436 IOVCC min); `POWER_RAILS.md` updated. Applies to every touch profile.
2. **Diagnostic patch 0016 enhanced** (still read-only):
   - QUP dump now also logs `QUP_HW_VERSION` (0x30), `QUP_I2C_MASTER_GEN`
     (0x408) and the QUP `core`/`iface` clock rates via `clk_get_rate()`;
   - comment records that the QUP NACK/error bits are cleared by the interrupt
     handler before the dump, so `-ENXIO` came from the handler path.
   - Existing raw pad snapshots of TLMM 61/62/66/67 and framework state of
     `ts_vcc/vcc`, `ts_vdd/iovcc`, `l3`, `l11` are retained (pad `in_bit` is
     what `msm_gpio_get()` returns even for outputs; 0016 uses direct
     `gpio_to_desc`, so it reads real pad levels for unrequested pins too).
3. **Controlled experiment variant `diag-touchscreen-stockseq`**:
   - feature/profile `touchscreen-stockseq` + `frag-touchscreen-stockseq.dtsi`
     sets `kontiki,pre-power-gpio-high` on `ts_vcc`/`ts_vdd` and
     `kontiki,ft5436-stockseq` on `touchscreen@08`;
   - patch 0017 makes `regulator-fixed` request those enable GPIOs already high
     (switches 61/62 high before parent rails are enabled) and makes the
     FT5436 probe request active-low reset with `GPIOD_OUT_LOW` (raw high)
     before `regulator_enable()`;
   - it is opt-in via patch group/feature, so `touchscreen-diag`,
     `experimental-touchscreen` and verified profiles are unchanged.
4. **Offline tests**: `tools/boot/test_touchscreen.py` checks l11 floor/step,
   stockseq fragment/patch invariants and enhanced diag fields;
   `tools/kbuild/test_dtb.py` verifies the stockseq properties appear only in
   its profile and all profile DTBs still pass checks.

Build/verification results for this branch are recorded below and in the final
report; no hardware validation was performed.

## 7. Next supervised hardware experiment (RAM-only, one variable per run)

Preconditions: stock Android build `13752` confirmed before/after; `fastboot
boot` RAM-only only; explicit timeouts; no flash/erase/eMMC writes; no bus scan,
no voltage/delay blind sweeps, no firmware writes.

> Superseded 2026-12-15: do not boot the enhanced `diag-touchscreen`
> (`90f0f832…`) or `diag-touchscreen-stockseq` images until re-reviewed; use
> the minimal legacy-profile image `diag-touchscreen-l11` (and only after
> permission). The text below is kept as the original offline plan.
>
> 1. **Run A — updated `diag-touchscreen`** (standard mainline sequence + l11
>    floor 1.8 V + enhanced read-only diagnostics). Compare directly with the
>    prior `-ENXIO` runs; the only functional change is l11 1.80 V (logging is
>    read-only).
   - If chip ACKs / binds → **H2 (VDD/VCC/IOVCC voltage) proven**, finish touch
     validation (ID/FW/input, raw events, orientation) and keep the l11 fix.
   - If still NACK, read these lines before any further boot:
     - `ft5436-diag pre-iovcc/post-iovcc/post-vcc/reset-acquired/rst-pre/rst-low/rst-high/rst-high+200`:
       `sw61/sw62` must become 1 after post-vcc; `rst66` must follow 1 -> 0
       (rst-low) -> 1; a mismatch between commanded and pad raw seems an
       electrical/pin issue.
     - `irq67`: if it changes from 0 (unpowered clamp) at pre-iovcc to 1 after
       power/reset, the IOVCC/VDD rail is physically present and the chip is not
       asserting INT; static 0 with power can mean unpowered clamp or active
       assertion — correlate with `rst66`/`sw61/sw62`.
     - `l3/l11`: framework enabled/voltage should be 1/1800 and 1/3000 mV; this
       is software only.
     - `ft5436-diag qup ... hw/cfg/state/io/oper/err/erren/clk/i2cstat/gen` +
       `core_hz/iface_hz`: verify divider `clk` matches ~100 kHz from the
       reported source clock and controller state is sane; remember NACK bits
       were already cleared by IRQ.
2. **Run B — `diag-touchscreen-stockseq`** (same diagnostic + l11 1.8 V, only
   added variable is stock pre-power reset/switch high order).
   - If Run A failed and Run B ACKs → **H1 (pre-power sequencing) proven**:
     refine to minimal required part (switch pre-enable vs reset pre-release),
     then remove the opt-in experiment and integrate the validated order.
3. **If both still NACK with diag showing pads/power/QUP sane**: stop software
   sweeps and request a supervised physical measurement (logic analyser on
   IOVCC, VDD3, SDA/SCL, RSTN, INT while booting stock vs mainline) and a
   read-only check of whether any E-Ink/display FPC rail (e.g. GPIO35 3.3 V
   vddio) is required by the touch FPC. Do not probe SPMI arbiter blindly and
   do not scan I2C addresses.

Success criteria: address 0x08 ACK on first 0xA3 read; logs `ft5436: chip id
try 0: 0x54/0x22`; `ft5436: identified`; input device `edt_ft5x06` registered.
Failure reporting must preserve raw `dmesg` diag lines, IRQ count, regulator
summary and Android 13752 check.

## 8. Offline verification (`VERIFIED_OFFLINE`)

All executed in worktree `kernel-touchscreen-audit`, branch `ts-audit` (base
`qa/ft5436-enxio@b521173`), no device access:

- `python3 tools/kbuild/kbuild.py lint`: all non-eink profiles ok (eink stays
  `BLOCKED` as before).
- `python3 tools/run_offline_tests.py --tier full`: **118 tests, 0 failed,
  0 skipped** (46 boot + 72 kbuild). Includes patched-tree `test_dtb.py`
  compile of every profile DTB (stockseq properties only in
  `diag-touchscreen-stockseq`, l11 min `0x1b7740` = 1,800,000 uV) and
  `test_touchscreen.py` invariants for 0015/0016/0017 and the fragment.
- `python3 tools/kbuild/kbuild.py build diag-touchscreen -j2`: built, checks
  `static-lint, final-config, vmlinux-symbols, dtb, dt-config-pairing,
  boot-image` all passed.
  - `build/diag-touchscreen/boot/kontiki2-diag-touchscreen.img`
    sha256 `90f0f8328a3ac86e77bb2edeebb78e602ee157248b05bdb72d6bff3128778b37`
  - `out/Image` sha256 `00e8b8bd036781dd996149ac111875dbd4b9b7f153226021ca880f9de2257ca8`
  - `out/board.dtb` sha256 `4a7f695e14df548dd072e81a2f86d55b264f2b5afb87bc5300e1db556f91fac7`
- `python3 tools/kbuild/kbuild.py build diag-touchscreen-stockseq -j2`: built,
  same six checks passed.
  - `build/diag-touchscreen-stockseq/boot/kontiki2-diag-touchscreen-stockseq.img`
    sha256 `4b55f613dcc283c837f78473b01b7ba2ec8785f8cea004843b7c2ec22c7706d1`
  - `out/Image` sha256 `500e1f088afed746d7d232802bfbf83c11edcd463d4441e53812af750f554994`
  - `out/board.dtb` sha256 `78f96c6b621d71cde0f5731dd3e2b608bd1158873b2fba702b0647d038673def`
- Patches/dts source sha256:
  `0016` `930332e71a97b810424b081e96ccedcec96a4e94cac12af7a6d366ffcff528f6`,
  `0017` `e84aeb13544f13a9061f9f723e6fb856cfae3df313318f00eac6c66de88d11e0`,
  `frag-touchscreen-stockseq.dtsi`
  `d190c1d689914dfcf5a4097babcbad5599994ed065031f46bbe3f8c68e1674ce`,
  `kontiki2-regulators.dtsi`
  `86a40bf771e4bbf9402fef254f61561c66709a1da80589e64c6c476cd1584cf4`.
- Decompiled stockseq DTB verified: l11 min `0x1b7740` (1.80 V),
  `kontiki,pre-power-gpio-high` on both fixed regulators,
  `kontiki,ft5436-stockseq` on `touchscreen@08`; standard `diag-touchscreen`
  DTB contains none of those stockseq properties.
- Not run: any device boot, QEMU smoke beyond test suite, or kernel run.
  Hardware behavior of both images is `UNKNOWN` until the supervised run.

## 9. Limits

- Physical rail voltage, FPC wiring, RPM firmware acceptance of 1.78 V, and
  bootloader GPIO/rail state remain `UNKNOWN` offline; no device test was run
  here.
- The l11 change and stockseq variant are committed as software changes but
  are `OFFLINE`/`EXPERIMENTAL` until a supervised hardware run confirms them.
- QUP NACK error flags cleared by the interrupt handler mean 0016's `err` /
  `i2cstat` fields are post-clear snapshots; the `-ENXIO` code path is the
  authoritative NACK evidence.
