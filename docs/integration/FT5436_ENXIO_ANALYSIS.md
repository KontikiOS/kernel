# FT5436 probe ENXIO (-6): offline analysis (branch `qa/ft5436-enxio`)

Device evidence (`experimental-touchscreen` run, 2026-12-14): `read 0xa3 try 0..4: -6` at i2c0-0x08, rails enabled, reset pulse done.
No new hardware experiments were made for this analysis.

| Item | Stock (`hw-discovery` stock DTB + M7 notes) | Mainline profile | Verdict |
|---|---|---|---|
| Address | `focaltech@08`, `reg = <0x08>`, no 0x38 scan | `reg = <0x08>` | match |
| Bus / clock | c178000, 100 kHz | c178000, 100 kHz | match |
| Rails | pm660_l11 (vdd, 1.8 V) / pm660l_l3 (vcc) behind TLMM 62 / 61, active-high, rails before reset | same, `ts_vdd`/`ts_vcc` fixed regulators, 5 ms startup | match (actual RPM rail voltage never read back) |
| Reset | TLMM 66, raw 0 for 1 ms, raw 1, 200 ms, then 0xA3/0xA4 | `edt_ft5436_reset()` identical | match |
| IRQ | TLMM 67, active-low | falling edge | match |
| **I2C pinctrl gpio14/15** | `i2c_4_active`: 12 mA, pull-up | **2 mA, bias-disable (SoC default)** | **MISMATCH, fixed in d057755** |

Only the pinctrl differs. It is a plausible, not proven, cause of the NACK; the older M7 DTB-only check
(pull-up added, same failure) predates the FT5436-specific sequence and did not change drive strength to 12 mA.

Next boot order (one at a time, each needs approval):
1. `experimental-touchscreen` rebuilt from this branch (pinctrl fix only).
2. If still -6: `diag-touchscreen` (log rail/reset state, retry 0xA3 with reset low 20/100/300 ms and wait 200-1000 ms; reset GPIO only, no bus writes, no voltage changes).
3. Still unexplained: read back RPM l3/l11 voltages and compare timing with a stock logic-analyser trace; no bus scan.

# Related QA findings
* **LM3630A `REG_CTRL` = 0x06** is correct: both DT banks enable (0x04 + 0x02) in `lm3630a_chip_init`, brightness 0. Runbook corrected (1c98b29).
* **`mmc1: Reset 0x1 never completed`** (eMMC c0c4000, 0.378 s): the first `SDHCI_RESET_ALL` in `sdhci_add_host` waits the full 100 ms
  (message ~100 ms after the add_host start), then the same probe succeeds (HS400 ES, card ro). Present state shows the
  bootloader-initialised controller. Not reproduced or root-caused offline; no write risk (ro guard). Treat as INFO.
