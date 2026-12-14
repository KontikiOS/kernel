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

## Offline build and checks
Apply `tools/boot/patches/0001-touchscreen-edt-ft5x06-ft5436.patch`
to a private Linux 6.12 source copy with the existing ARM64
early-BSS fix. With LLVM and `bc` on `PATH`, use the pinned r5
`stock-geometry.img` as the packaging template (not a raw factory
partition dump):
```bash
BOARD_DTS=tools/boot/sdm636-onyx-kontiki2-touchscreen.dts \
  bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" "$STOCK_GEOMETRY" \
  "$INITRAMFS" "$NEW_OUT" tools/boot/touchscreen.config
python3 -m unittest discover -s tools/boot -v
```
The offline build produced a RAM-only `boot.img`-style image with
`CONFIG_TOUCHSCREEN_EDT_FT5X06=y`, `CONFIG_INPUT_TOUCHSCREEN=y`,
`CONFIG_I2C_QUP=y`, `CONFIG_REGMAP_I2C=y`, and
`BLOCK`/`MMC`/`MODULES`/`DRM`/`FB` all unset; the DTB contains
`touchscreen@08` (`focaltech,ft5436`, size 1872x1404) on
`i2c@c178000`. The offline test checks the DTB, the `<8 4>` TLMM
reservation, disabled storage/display nodes, and patch
applicability when local inputs are available. No device test was
run; all hardware behaviour above remains `UNKNOWN` until an
authorized RAM-only `fastboot boot` check.
