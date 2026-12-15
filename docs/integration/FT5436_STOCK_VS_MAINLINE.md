# FT5436: stock call graph vs mainline (offline, from the stock kernel image)

Source: `hw-discovery/artifacts/analysis/konos-stock-kernel.Image` (sha256 `c7ca649b…0fc4`, decompressed arm64 Image,
Focaltech V3.2 20200422 + Onyx glue), disassembled with `llvm-objdump`. Image offset `0x76f25c` = VA `0xffffff800887f25c`
(VA = offset + `0xffffff8008080000`). Function names come from `__func__` strings and error-message xrefs (the image has no
usable kallsyms in this extraction). Static analysis only: nothing here was observed on the device except where stated.

## Facts (proven by disassembly or stock DTB)
| # | Fact | Evidence |
|---|---|---|
| F1 | Call order: `fts_ts_probe` -> `onyx_tp_dt_parse` -> workqueue/bus init -> input setup -> **`onyx_tp_hw_init`** -> (reset + id poll) | xrefs `0x7858fc`, `0x785dc8` |
| F2 | `dt_parse`: `onyx-tp,irq_gpio`, `rst_gpio`, `vdd-ctrl-gpio`, `vcc-ctrl-gpio`; regulators `vdd`, `vcc`; `vcc-max-microvolt` default 3 000 000 | `0x76f040..0x76f1a8` |
| F3 | The parser stores `level = (~dt_flags) & 1`: vdd/vcc-ctrl flags 0 => **drive 1 to enable (active-high)**; rst flags 1 => level 0 | `0x76ecdc` (`mvn`/`and #1`) |
| F4 | `vdd` = pm660_l11 (1.8 V, DT phandle 0x187), `vcc` = pm660l_l3 (3.0 V, phandle 0x193); TLMM 62 gates vdd, TLMM 61 gates vcc | stock DTB lines 9275-9285, rpm nodes |
| F5 | `hw_init`: request 4 GPIOs; `regulator_set_voltage(vdd, 1.8 V)`, `(vcc, 3.0 V)`; then `io_init`: irq **input**, rst **output 1**, vcc_ctrl **output 1**, vdd_ctrl **output 1**; then `onyx_tp_power(1)` | `0x76f378..0x76f6fc` |
| F6 | `onyx_tp_power(1)`: `regulator_enable(vdd)`, `regulator_enable(vcc)`, then the two switch GPIOs; **no delay** in the function | `0x76f25c..0x76f374` |
| F7 | `fts_reset_proc(200)`: rst output 0, msleep(1), rst output 1, msleep(200); skipped when chip flag bit 11 (HID) is set; FT5436 entry flags = 2 so it runs | `0x784120`, `0x786048` |
| F8 | ID poll, 5 x (read **0xA3**, read **0x9F**; any error or zero => msleep(200)); `fts_get_chip_types(idh, idl, fw_valid=1)` table: `{0x56,0x82 fl 0x87}`, `{0x58,0x22 fl 1}`, `{0x54,0x22 fl 2}` | `0x786084..0x7860d8`, `0x783e64` |
| F9 | The `{0x55,0xAA}` write + read of 0x90 is only the **invalid-firmware boot-id query** (after 1000 ms of failed polls); not on the normal path. Normal path then reads fw ver 0xA6, vendor id 0xA8, product id 0xAD | `0x7860e0..0x786200`, `0x7851a8` |
| F10 | I2C transfers use `i2c_transfer` with `msg.addr = client->addr` (`ldrh [client,#2]`), 7-bit, write msg then read msg (repeated start), 3 retries; no code writes `client->addr`; the `0x38` constants are firmware command ids | `0x78b878`, scan of `0x783000..0x7a0000` |
| F11 | `client->addr` is the DT `reg = <0x08>`; stock Android binds `fts_ts` at `4-0008` on this unit (`VERIFIED_DEVICE`, hw-discovery) so the chip answers at 0x08 when powered by stock | hw-discovery/docs/hardware/touch.md |
| F12 | The stock `focaltech@08` node has **no pinctrl**; `cap_touch` (pull-up, 4 mA on 61/62/66/67) is referenced only by the disabled `tsc@24` node | stock DTB lines 9275-9310, 12445 |
| F13 | Stock I2C4 pin state `i2c_4_active`: 12 mA + pull-up (now matched in the DT) | stock DTB line 12939 |
| F14 | Mainline `qcom_smd-regulator`: `enable` sends SWEN, and UV only if a voltage was set before; the core sends the raw constraint minimum at enable. The original DT floor 1.78 V was off the 8 mV LDO grid and below FT5436 IOVCC min; corrected to 1.80 V in `ts-audit` (see `FT5436_INDEPENDENT_INVESTIGATION.md`) | `drivers/regulator/qcom_smd-regulator.c` |

## Operation-by-operation
| Step | Stock | Mainline (this branch) | Status |
|---|---|---|---|
| address | 0x08, 7-bit, no change | 0x08 | same |
| bus | c178000, 100 kHz, pin 12 mA + pull-up | c178000, 100 kHz, 12 mA + pull-up (since d057755) | same |
| pre-power pins | irq input, rst **high**, switches **high before rails** (`onyx_tp_hw_init` drives all three raw 1 before `onyx_tp_power`) | rst left to `ts_default` pull-up/bootloader (driver requests it only **after** rails, with GPIOD_OUT_HIGH), switches follow their regulator | **differs** (prior doc wrongly said mainline holds reset low during power-up; see `FT5436_INDEPENDENT_INVESTIGATION.md`) |
| IOVCC / vdd (1.8 V) | regulator_enable first | `regulator_enable(iovcc)` first, then 10-100 us | same order |
| VCC / vcc (3.0 V) | second | second | same |
| rail voltage request | set 1.8 V / 3.0 V explicitly | l11: 1.80 V (fixed from 1.78 V), l3: 3.0 V | now same request; earlier 20 mV difference fixed |
| switch GPIO vs rail | switch driven **before** regulator enable and re-written after regulator enable | regulator-fixed: parent first, then switch, 5 ms startup | **differs** (isolated by `diag-touchscreen-stockseq`) |
| delay after power | none; probe continues (input setup, ms) | 5 ms startup per rail (~10 ms), then reset pulse | unknown effect |
| reset | out 0, 1 ms, out 1, 200 ms | same (`edt_ft5436_reset`) | same |
| ID read | 0xA3 then **0x9F** | 0xA3 then 0xA4 (**bug fixed in 0019**) | fixed (not the cause of the NACK) |
| id table | 0x56/0x82, 0x58/0x22, 0x54/0x22 | wrong second pair (fixed in 0019) | fixed |
| post-ID | read 0xA6/0xA8/0xAD; **no config writes** | wrote `{0x55,0xAA}` (removed in 0019) | fixed |
| IRQ pin | gpio input, no bias | pull-up 4 mA (pinctrl) | **differs** (cannot affect I2C ACK) |
| TLMM 61/62 bias | none (no pinctrl) | pull-up 4 mA | **differs** |

## Evidence from the four device runs (software state only)
* Probe at 0x08: NACK (`-6`) on every transfer; `i2c_qup` interrupt count equals the number of transfers (5, then 17 = 5 + 12), so the controller completes each address phase and sees NACK.
* Reset low 1/20/100/300 ms and wait 200-1000 ms: no change.
* Pinctrl 12 mA + pull-up applied (`gpio14/15 func2 12mA pull up`): no change.
* `ts_vcc`/`ts_vdd` report enabled 3.0 V/1.8 V at identify time (framework value, not measured).

## Excluded (with the reason)
* Wrong 7-bit/8-bit address or an address change in init: F10/F11.
* Reset polarity inversion: stock raw 0 -> raw 1 equals ours; GPIO66 reads raw high after release.
* Switch polarity: F3, active-high in both.
* Regulator order (vdd/IOVCC before vcc): same in both.
* Reset pulse length/wait: swept, no effect (do not repeat).
* I2C pin drive/pull: matched to stock, no effect.
* Controller unable to talk at all: bus completes addresses with NACK, not a timeout or arbitration loss.

## Open hypotheses (none proven)
* H1 The chip is not actually powered/enabled: rails are only observed through the framework (RPM firmware owns l3/l11; never read back). New diagnostic (`0020`) logs raw TLMM 61/62/66/67 and parent l3/l11 state at every stage.
* H2 (**corrected**) Mainline does not drive reset low during power-up: it requests reset only after the rails are enabled. Stock actively drives reset high and switches 61/62 high before enabling the rails; this pre-power order (not "reset asserted during power") is the untested difference, isolated by experimental profile `diag-touchscreen-stockseq`.
* H3 The DT `focaltech@08` address is right for the running firmware but the chip needs a longer interval between power-up and the first reset than the framework gives (stock probe spends several ms in input setup first). Weak: reset+wait sweep already covers up to 1.3 s.
* H4 Missing physical dependency (display/E-Ink FPC power) not described in the stock DT. No evidence either way.

## Read-only PMIC / QUP diagnostics
* QUP: implemented in `0020`. After the first and last NACK it resumes the QUP via runtime PM (clocks on), maps `0xc178000` and reads `CONFIG/STATE/IO_MODE/OPERATIONAL/ERROR_FLAGS/ERROR_FLAGS_EN/I2C_CLK_CTL/I2C_STATUS`. No FIFO or reset register is touched. Must not be read with the clocks gated (hang).
* PMIC: LDO status could be read over SPMI (PM660 LDOn base `0x14000 + 0x100*(n-1)`, STATUS1 `+0x08`, VOLTAGE_CTL2 `+0x41`), but RPM owns these regulators and SPMI arbiter ownership/permissions are unverified on this device. Not implemented; a whole-regmap debugfs dump is rejected because it reads every PMIC register including interrupt latches.
* Physical rail voltage cannot be measured without hardware access; the diagnostic labels all rail values as software state.
