# M6 — Frontlight, Buttons and Power-Button LED

Linux 6.12 RAM-only bring-up for the ONYX BOOX Kon-Tiki 2. Hardware validation
completed on the physical unit (`<device-serial-redacted>`, stock Android `13752`).

## Evidence and limits

- **`VERIFIED_DEVICE` — frontlight (`LM3630A @ 0x38` on I2C6):**
  - `onyx-vsys` (TLMM 40, `1800 mV`) is acquired and enabled as `0-0038-vdd`
    before `HWEN` (TLMM 76, `out high`), with no `always-on`/`boot-on`/`gpio-hog`.
  - Chip revision `0x02` (`REG_REVISION = 0x1f`) probed cleanly (`LM3630A backlight
    register OK.`), `REG_FAULT = 0x00`.
  - **Physical bank mapping:** Bank A (`led@0`) is **warm** (amber/yellow) and
    Bank B (`led@1`) is **cold white** — swapped relative to the initial
    `lm3630,bank_swap = <0>` inference. Labels in
    [`sdm636-onyx-kontiki2-peripherals.dts`](../../tools/boot/sdm636-onyx-kontiki2-peripherals.dts)
    are updated accordingly (`led@0` = `"warm"`, `led@1` = `"white"`).
  - Independent channel control (`0` / `4` / `16` / `24`) and full off
    (`REG_CTRL = 0x00`, `REG_BRT_A = 0x00`, `REG_BRT_B = 0x00`) verified via
    sysfs and `/sys/kernel/debug/regmap/0-0038/registers`.
  - **Factory current discrepancy (`VERIFIED_DEVICE` + `VERIFIED_SOURCE`):**
    Mainline `lm3630a_bl.c` hardcodes `REG_I_A (0x05) = 0x1f` and
    `REG_I_B (0x06) = 0x1f` (`28.25 mA` full-scale) vs. factory DTB
    `lm3630,max_current = <0x0a>` (`12.5 mA`). Testing stayed at low brightness
    (`<= 24`); patching full-scale current support is recommended before high
    brightness use. Also note `systemd-backlight@.service` raises `0` to `12`
    (~5%) during Debian systemd startup unless masked/configured.
- **`VERIFIED_DEVICE` — physical buttons (`evdev`):**
  - Power button → `/dev/input/event0` (`pm8941_pwrkey`), `KEY_POWER` (`val=1/0`).
  - Bottom-bezel button → `/dev/input/event1` (`pm8941_resin`), `KEY_BACK` (`val=1/0`).
  - Only **two** physical buttons exist on the Kon-Tiki 2 chassis; factory
    `gpio_keys/vol_up` (`pm660l_gpios 7`, `/dev/input/event2`) has no physical
    key on this unit.
- **`VERIFIED_DEVICE` — power-button indicator (`PM660L LPG`):**
  - `blue:status` (LPG channel 1) and `red:status` (LPG channel 3) visually
    confirmed on the power button LED (`brightness = 64` -> `0`).
  - `green:status` (LPG channel 2) verified via sysfs write/readback (`32` -> `0`);
    visual emission `UNKNOWN` (not separately observed).
- **`VERIFIED_DEVICE` — TLMM / `SW_LID` / stability soak:**
  - `3100000.pinctrl` preserves `gpio-reserved-ranges = <8 4>` (`gpio8..11`
    omitted in debugfs), and `gpio105` remains `in high func0 2mA pull down`
    (no regression; note `peripherals.dts` inherits from `review.dts`, so the
    `SW_LID` input node from `lid.dts` is not included in this build).
  - 60 s post-test stability soak (`uptime 588.53 s`): `0` new kernel
    errors/warnings (`err_warn_before=12 err_warn_after=12`), `0` failed systemd
    units, `REG_FAULT = 0x00`, clean return to stock Android `13752`.
- **`UNKNOWN`:** Long-press PON reset behaviour under mainline (`not tested`).

## Offline and device build

Apply `tools/boot/patches/0002-backlight-lm3630a-vdd-supply.patch` to a
private Linux 6.12 source copy with the existing ARM64 early-BSS fix.
When building with the Debian Trixie initramfs (`initramfs.cpio.xz`), include
`tools/boot/trixie-ram.config` and `tools/boot/opp-thermal.config` alongside
`tools/boot/peripherals.config` (the original `m6/build` omitted
`trixie-ram.config`, leaving `DEVTMPFS`, `CGROUPS`, `UNIX`, and `NETDEVICES`
disabled so PID 1 rebooted immediately):

```bash
BOARD_DTS=tools/boot/sdm636-onyx-kontiki2-peripherals.dts \
  bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" "$STOCK_GEOMETRY" \
  "$INITRAMFS" "$NEW_OUT" tools/boot/trixie-ram.config \
  tools/boot/opp-thermal.config tools/boot/peripherals.config
python3 -m unittest discover -s tools/boot -v
```

Verified RAM boot image (`build-trixie/boot/konos-mainline-probe.img`):
SHA-256 `cd4a586024cd6ebf3e47a71c493106c11eebbc2b78ba446fe11290bbd0e9348a`.
