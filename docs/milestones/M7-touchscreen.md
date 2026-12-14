# M7 — Touchscreen (FocalTech FT5436)
Linux 6.12 RAM-only bring-up for the ONYX BOOX Kon-Tiki 2. Offline only:
no `VERIFIED_DEVICE` results (no physical device was used).

## Evidence and limits
- **`VERIFIED_SOURCE` — chip identity:** The factory DTB node
  `focaltech@08` (`compatible = "focaltech,fts"`, `reg = <0x08>` on
  `i2c@c178000`) carries `focaltech,chip_type = <0x54360402>` and
  `focaltech,display-coords = <0x00 0x00 0x750 0x57c>` (1872x1404).
  The stock kernel (`Focaltech V3.2 20200422`, driver `fts_ts`)
  contains `onyx_ft5436_fw_check` and an `FT5436_module_list`, i.e.
  the factory firmware-update path names the FT5436 explicitly.
  FT5426 is a different SKU (upstream binds it with 10 points);
  this work does **not** alias FT5436 to `focaltech,ft5426`.
- **`VERIFIED_SOURCE` — report format (stock `fts_irq_handler`):**
  the working-mode interrupt reads register `0x00` for
  `3 + 6 * max_points` bytes; byte 2 low nibble is the point count
  (0x0f = no touch / recovery error path), and each 6-byte point at
  offset `3 + 6*i` decodes as: event bits 7:6 of byte 0,
  `X = ((b0 & 0x0f) << 8) | b1`, `id = (b2 >> 4) & 0x0f`,
  `Y = ((b2 & 0x0f) << 8) | b3`, pressure `b4 >> 4`,
  touch-major `b5 >> 4`. That is exactly the `GENERIC_FT` layout
  mainline `edt-ft5x06` already parses (`tdata_cmd = 0x00`,
  `tdata_offset = 3`, `point_len = 6`), so no report-format patch
  is needed. Stock stores points as `int` in a per-point struct
  `{x, y, event, id, pressure, major}` at strides 4 — consistent.
- **`VERIFIED_SOURCE` — identification:** stock waits for the chip
  to report register `0xA3` / `0xA4` (5 tries x 200 ms `msleep`,
  then matches against a {0x56,0xa2} / {0x58,0x22} / {0x54,0x22}
  table, `fts_get_chip_types`); mainline `edt-ft5x06` identification
  instead reads `0xBB` (22 bytes) then `0xA6`/`0xA8`. A non-EDT
  firmware falls through to `GENERIC_FT` without failing probe, so
  an FT5436 that does not answer `0xBB` with an EDT string is still
  probed. Stock also writes `0x55 0xaa` to register `0x00` (and
  reads back 2 bytes after 12 ms) to enter/confirm standard mode
  (`fts_hid2std` writes `0xeb 0xa5 0x09` then reads `0x00` when the
  HID bit is set). `edt-ft5x06` needs no mode entry, so no such
  write is added; if probe reports on device differ, this is the
  first register sequence to revisit.
- **`VERIFIED_SOURCE` — power/reset/irq:** stock `vdd-supply` is
  `pm660_l11` (1.8 V) and `vcc-supply` is `pm660l_l3` (3.0 V in use,
  stock range 1.7-3.6 V), gated by TLMM 62 (VDD) and TLMM 61 (VCC)
  switches (`onyx-tp,vdd-ctrl-gpio` / `onyx-tp,vcc-ctrl-gpio`,
  active-high flag 0). IRQ is TLMM 67 and RST is TLMM 66, both
  stock flag 1 (active-low). The DTS models the rails as
  GPIO-fixed regulators on their RPM parents (no hog, no
  always-on/boot-on) and feeds edt-ft5x06 `vcc`/`iovcc` from them,
  mirroring upstream `sdm630-sony-xperia-nile` except for the
  Kon-Tiki 2 switches. `pm660_l11` is added to the review-DT
  `regulators-1` node; `regulators-0` gains `pm660l_l3` at 3.0 V.
- **`VERIFIED_SOURCE` — slots:** stock defaults to 10 touch points
  (probe: `max_touch_number` from DT, clamped to 10) and reports
  `ABS_MT_SLOT` state through `input_mt_report_slot_state`-equivalent
  calls with `id` from the report (0-9). The patch therefore binds
  `focaltech,ft5436` to `edt_ft5506_data` (10 points).
- **`INFERRED`:** `IRQ_TYPE_EDGE_FALLING` on TLMM 67. The stock
  driver requests the IRQ programmatically; the factory DTB does
  not carry an `interrupts` property for this node. Mainline falls
  back to `IRQF_TRIGGER_FALLING` when the type is `NONE`, so either
  works; edge-falling is stated explicitly. Axis orientation
  (inverted/swapped vs the panel) is **unknown** and deliberately
  left unflagged: stock applies its own display-coords transform
  and optional flip properties, none of which are in the Kon-Tiki 2
  DTB node.
- **`UNKNOWN`:** Whether the FT5436 firmware answers mainline's
  `0xBB`/`0xA6` identification reads (probe would still succeed via
  `GENERIC_FT`), the true panel-to-touch axis mapping, suspend/
  resume and gesture/pen behaviour (out of scope; stock has
  `focaltech,pen-enable` neighbours for other boards), and any
  firmware-update dependency. The stock firmware blob is never
  loaded here.

## Offline build and device probe (`VERIFIED_DEVICE` blocker)
Apply `tools/boot/patches/0001-touchscreen-edt-ft5x06-ft5436.patch`
to a private Linux 6.12 source copy with the existing ARM64
early-BSS fix. Include `tools/boot/trixie-ram.config` and
`opp-thermal.config` alongside `tools/boot/touchscreen.config` when
building with `initramfs.cpio.xz`:
```bash
BOARD_DTS=tools/boot/sdm636-onyx-kontiki2-touchscreen.dts \
  bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" "$STOCK_GEOMETRY" \
  "$INITRAMFS" "$NEW_OUT" tools/boot/trixie-ram.config \
  opp-thermal.config tools/boot/touchscreen.config
python3 -m unittest discover -s tools/boot -v
```
- **Rebuilt Debian RAM image (`build-trixie/boot/konos-mainline-probe.img`, SHA-256 `c5ab8069601c556a8abf25af53b9564ce1acd83ac7dde85ab7ef136a9b95b4b3`):**
  - Booted cleanly via `fastboot boot` to Debian 13.8 systemd (`0` failed units).
  - `c178000.i2c` (`i2c-0`), `ts_vcc` (`pm660l_l3` 3.0 V / TLMM 61), `ts_vdd` (`pm660_l11` 1.8 V / TLMM 62), `reset` (TLMM 66), and `irq` (TLMM 67) instantiated without regulator/GPIO errors.
  - **Blocker (`VERIFIED_DEVICE`):** `edt_ft5x06 0-0008: touchscreen probe failed` in `edt_ft5x06_ts_identify()` after a single `i2c_qup` IRQ (`GICv3 130`, `count = 1`), leaving `/proc/bus/input/devices` empty and releasing `ts_vcc`/`ts_vdd`.
  - A secondary DTB-only check adding `i2c4_default` `bias-pull-up` (`12 mA`, matching `factory.dts`) and `clock-frequency = <100000>` produced the identical failure (`edt_ft5x06 0-0008: touchscreen probe failed`, `i2c_qup` count = `1`).
  - **Next step:** Instrument the exact `-errno` returned by `regmap_bulk_read(0xBB)` and/or add the stock `0x55 0xaa` / `0xA3` init sequence (and check whether `fts_ts` probes `0x08` directly or switches/scans `0x38`). Cleanly returned to stock Android `13752`.

## FT5436-specific probe (offline, no device test)
Root cause from `VERIFIED_SOURCE` (stock `fts_ts_probe` →
`onyx_tp_hw_init` → `onyx_tp_power` → `fts_reset_proc` →
`fts_wait_tp_to_valid` → `fts_hid2std`):

- Stock enables both rails **before** reset (`onyx_tp_power`
  enables `vdd`/`vcc` regulators, then the TLMM 61/62 switches),
  `fts_reset_proc(200)` drives reset raw 0 for 1 ms, raw 1, then
  sleeps 200 ms, and `fts_wait_tp_to_valid` polls `0xA3`/`0xA4`
  (5 tries x 200 ms) until both are non-zero and match a
  `fts_get_chip_types()` entry — only then does it touch `0x00`.
  Upstream `edt-ft5x06` instead pulses the pin (logical 0 after
  GPIO_ACTIVE_LOW deconvolution; GPIOD_OUT_HIGH initial) for
  300 ms and immediately reads `0xBB`, so the just-powered chip
  NAKs the first transaction — consistent with exactly one
  `i2c_qup` IRQ and `touchscreen probe failed`.
- Stock reaches the chip at `0x08` directly (`i2c_transfer`,
  3 retries, no regmap cache); there is no `0x38` scan. Bus clock
  in stock DTS is `0x186a0` Hz; the secondary 100 kHz / pull-up
  DTB check failing identically rules pinctrl/clock out.

The patch now adds `edt_ft5436_data` (`.ft5436 = true`, 10 points)
and an FT5436-only `edt_ft5436_identify()`:

1. `fts_reset_proc` pulse after power-up (skips the upstream
   pre-identify reset for this chip only).
2. `0xA3`/`0xA4` poll with per-try `-errno` logging, matched
   against `{0x56,0xA2,0x82}` / `{0x58,0x22,0x22}` /
   `{0x54,0x22,0x22}`.
3. `fts_hid2std` (`{0xEB,0xA5,0x09}` → reg `0x00`, 10 ms, read
   `0x00`) only when flags bit 11 (HID) is set.
4. Standard-mode entry `{0x55,0xAA}` → reg `0x00`, 12 ms, then
   2-byte readback of register `0x90` (must be non-zero).

Every probe stage now logs `dev_info`/`dev_warn`/`dev_err` with
the exact `-errno` and the I2C address (`0x08`); the generic
upstream identify error line is kept for other controllers. No
firmware flashing, no calibration/boot-register writes. Axis
orientation remains `UNKNOWN`.

Full-config offline build (`trixie-ram.config` +
`opp-thermal.config` + `touchscreen.config`, trixie initramfs):
`konos-mainline-probe.img` SHA-256
`5319058d5f607c63bf22015509511826d7e53cee4518466461bab1c275d067d2`;
`TOUCHSCREEN_EDT_FT5X06=y`, `I2C_QUP=y`, `REGMAP_I2C=y`,
CPUfreq/TSENS enabled, `BLOCK`/`MMC`/`MODULES`/`DRM`/`FB` unset.
All 19 offline tests pass (3 skipped for absent local inputs in
other suites). The next authorized device boot should show either
`ft5436: chip id try …` / `identified … (GENERIC_FT)` or the
first failing stage with its `-errno`.
