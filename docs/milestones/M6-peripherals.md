# M6 — Frontlight, Buttons and Power-Button LED

Linux 6.12 RAM-only bring-up for the ONYX BOOX Kon-Tiki 2. This milestone is
offline only: no `VERIFIED_DEVICE` results.

## Evidence and limits

- **`VERIFIED_SOURCE` — frontlight:** The factory DTB (`lm3630a@38`) puts the
  LM3630A on I2C6, with HWEN on TLMM 76 and `onyx-vsys` on TLMM 40 (1.8 V,
  active high). The DTS models that rail as a fixed regulator without a GPIO
  hog, `regulator-boot-on` or `regulator-always-on`. The local driver patch
  enables `vdd-supply` before HWEN and holds it for the bound driver's
  lifetime. Revisit this ordering for suspend/resume. Stock also describes
  `onyx-vsys` as the upstream supply for the TLMM 35 E-Ink I/O rail; that
  consumer stays out of this build.
- **`VERIFIED_SOURCE` — buttons:** Factory PON power and resin map to
  `KEY_POWER` and `KEY_BACK`; volume-up is active-low on PM660L GPIO 7 with
  15 ms debounce. The new GPIO key does not opt into wakeup.
- **`VERIFIED_SOURCE` — power-button indicator:** Factory `qcom,leds@d000`
  references PM660L LPG channels 1 (blue), 2 (green), and 3 (red), not the
  LM3630A. This DTS leaves all three off by default. See also
  [GPIO_MAP.md](../hardware/GPIO_MAP.md).
- **`INFERRED`:** Frontlight bank A is cold white and B is warm. The LPG
  `qcom,power-source = <1>` is taken from mainline's Xperia Nile with the
  same PMIC; the factory DTB does not specify it.
- **`UNKNOWN`:** Actual bank colours, indicator operation, and PON
  long-press/reset behaviour under mainline. Both frontlight banks are set to
  brightness zero at startup, but the mainline full-scale current register
  setting is `0x1f` versus stock `0x0a`. Start low and avoid full brightness
  in a future separately authorized RAM-only test.

## Offline build and checks

Apply `tools/boot/patches/0002-backlight-lm3630a-vdd-supply.patch` to a
private Linux 6.12 source copy with the existing ARM64 early-BSS fix. With
LLVM and `bc` on `PATH`, use the pinned r5 `stock-geometry.img` as the
packaging template (not a raw factory partition dump):

```bash
BOARD_DTS=tools/boot/sdm636-onyx-kontiki2-peripherals.dts \
  bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" "$STOCK_GEOMETRY" \
  "$INITRAMFS" "$NEW_OUT" tools/boot/peripherals.config
python3 -m unittest discover -s tools/boot -v
```

The offline test checks the DTB, the `<8 4>` TLMM reservation, disabled
storage/display nodes, and patch applicability when local inputs are
available. `dtc` emits address-cell warnings for the LPG LED children, as
with the upstream Nile layout; schema validation was not run.
