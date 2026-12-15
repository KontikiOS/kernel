# Power rails and shared resources

Single reference for every rail and shared line that more than one subsystem
touches. The rails themselves are defined once, in
[`kontiki2-regulators.dtsi`](../../tools/boot/dts/kontiki2-regulators.dtsi) (RPM regulators)
and in `rail-*.dtsi` (GPIO-switched rails). Evidence labels follow the repository
convention: `VERIFIED_DEVICE`, `VERIFIED_SOURCE`, `INFERRED`, `UNKNOWN`.

## Rule

A rail that is unverified, or consumer-switched, must **not** appear in a DTB
that does not use it, and must never be `regulator-always-on` / `regulator-boot-on`.
`kontiki2-regulators.dtsi` emits optional rails only when a fragment announces them with
`#define KONTIKI2_RAIL_<NAME>`. `kbuild` fails the build if a frontlight, touchscreen or
`onyx-vsys` rail is always-on (see `checks.py`).

## Always present (verified)

| Rail | Node | Range | Consumers | Notes |
|---|---|---|---|---|
| `vph_pwr` | fixed | - | all PMIC supplies | always-on, board input |
| `pm660l_s2` | `vreg_s2b_1p05` | 1.05 V | parent of pm660l l1/l9/l10 and pm660 l5 | `VERIFIED_DEVICE` |
| `pm660l_l1` | `vreg_l1b_0p925` | 0.80-0.925 V (0.88-0.925 V with `KONTIKI2_RAIL_EINK_DSI`) | USB QUSB2 PHY `vdd`; E-Ink DSI PHY `vcca` when EINK_DSI is defined | `VERIFIED_DEVICE` / `VERIFIED_SOURCE` |
| `pm660l_l7` | `vreg_l7b_3p125` | 2.70-3.125 V | USB QUSB2 PHY `vdda-phy-dpdm` | `VERIFIED_DEVICE` |
| `pm660l_bob` | `vreg_bob` | 3.3-3.6 V | parent of pm660l l3/l4/l7, pm660 l15-l19 | only wireless keeps it always-on |
| `pm660_s4` | `vreg_s4a_2p04` | 1.805-2.04 V | parent of pm660 l8-l14 | always-on |
| `pm660_l10` | `vreg_l10a_1p8` | 1.78-1.95 V | USB PHY `vdda-pll` | always-on |
| `pm660_l13` | `vreg_l13a_1p8` | 1.78-1.95 V | LPDDR4 rail; also BT `vddio` | never turn off |

## Optional rails

| Rail | Macro | Range | Consumers | Status |
|---|---|---|---|---|
| `pm660l_l4` | `EMMC` | 2.944-2.952 V | eMMC VCC | `VERIFIED_DEVICE` |
| `pm660_l8` | `EMMC` | 1.75-1.80 V | eMMC VCCQ | `VERIFIED_DEVICE` |
| `pm660l_l3` | `TOUCH` | 3.0 V | `ts_vcc` (behind TLMM 61) | `VERIFIED_SOURCE` |
| `pm660_l11` | `TOUCH` or `EINK` | 1.80-1.95 V (stock LDO range 1.78-1.95 V; software floor 1.80 V per FT5436 IOVCC min and stock request; the floor applies to every profile that has `TOUCH` or `EINK`) | `ts_vdd` (behind TLMM 62); **also E-Ink bridge/PMIC `vdd1v8`** | `VERIFIED_SOURCE` |
| `pm660l_l8` | `EINK` | 3.0 V fixed | MAX17135 `vdd` (V3P3) via panel `v3p3-supply` | `VERIFIED_SOURCE` (factory DT) |
| `pm660_s5` | `WIRELESS` or `EINK_DSI` | 1.224-1.35 V (floor 1.328 V with `EINK_DSI`) | parent of pm660_l6 | `VERIFIED_SOURCE` |
| `pm660_l5` | `WIRELESS` | 0.848 V | WCN3990 CX/MX | `VERIFIED_SOURCE` |
| `pm660_l6` | `WIRELESS` or `EINK_DSI` | 1.2-1.37 V | WCN3990 RFA, BT `vddrf`; **also stock MDSS DSI0 `vdda-1p2`** | `VERIFIED_SOURCE` |
| `pm660_l9` | `WIRELESS` | 1.75-1.9 V | WCN3990 XO, BT `vddxo` | `VERIFIED_SOURCE` |
| `pm660_l19` | `WIRELESS` | 3.312-3.4 V | WCN3990 ch0, BT `vddch0` | `VERIFIED_SOURCE` |

## GPIO-switched rail

| Rail | File | Control | Consumers |
|---|---|---|---|
| `onyx-vsys` 1.8 V | `rail-onyx-vsys.dtsi` | TLMM 40, active-high | LM3630A `vdd` (`VERIFIED_DEVICE`); stock also feeds the 3.3 V E-Ink `vddio` switch (TLMM 35 -> TC358762, MAX17135) and the camera template |

Defined once and included (guarded) by every consumer. No always-on, no boot-on.
When E-Ink is brought up, its `vddio` fixed regulator must take `vin-supply = <&onyx_vsys>`
and must be sequenced **after** the frontlight consumer logic has been reviewed: turning
`onyx-vsys` on powers the E-Ink bridge's I/O domain.

## Shared-rail hazards that the integration encodes

1. **`pm660_l6` / `pm660_s5` / `pm660l_l1`: wireless vs E-Ink DSI.** Wireless and
   DSI0 share l6/s5, and the DSI PHY `vcca` (factory `vdda-0p9`) shares l1b with the
   USB QUSB2 PHY. When E-Ink is selected, defining `KONTIKI2_RAIL_EINK_DSI` raises the
   s5 floor from 1.224 V to 1.328 V (Note Air value, DSI PLL margin when the radio rail
   drops) and the l1b floor from 0.80 V to the factory 0.88 V (the mainline 14nm PHY
   only load-votes; at 0.80 V it failed to lock and over-drove the panel on NA1).
2. **`pm660_l11`: touchscreen VDD vs E-Ink `vdd1v8`.** One definition, never always-on,
   constraints identical for both users. Do not narrow its range for one consumer. Since final-consolidation the floor is 1.80 V (was 1.78 V, off the 8 mV step grid and below FT5436 IOVCC min); it applies to every profile that defines `KONTIKI2_RAIL_TOUCH` or `KONTIKI2_RAIL_EINK` (touchscreen profiles, `experimental-eink`) and to no other profile; `integrated`, `peripherals`, `eink-probe`, `idle-safe` are bit-identical to before. 1.80 V is software state only, never measured.
3. **`onyx-vsys`: frontlight vs E-Ink `vddio` vs camera.** See above.
4. **`pm660_l13`: LPDDR4 + BT `vddio`.** Always-on and boot-on. `regulator-allow-set-load`
   is added only with the wireless rail group.
5. **`pm660l_bob`: parent of eMMC VCC, touch VCC, USB PHY and WCN3990 ch0.** Kept
   non-always-on except in the wireless profile, as in the source branches.
6. **BLSP I2C4: touchscreen (0x08) and AW88194 (0x34).** One definition in
   `bus-blsp-i2c4.dtsi` at the **stock 100 kHz**. The touchscreen branch used 400 kHz; it was
   not the stock value and its own 100 kHz control failed identically, so 400 kHz is not carried over.
7. **Frontlight (`LM3630A`, I2C6) shares no rail with touch.** It does share `onyx-vsys` with E-Ink.

## TLMM lines claimed by fragments

`kbuild` checks, on every DTB, that no TLMM line is a GPIO of two consumers and that no pin
sits in two enabled pinctrl states.

| GPIO | Fragment | Use |
|---|---|---|
| 8-11 | board | reserved (BLSP3, TZ/XPU) via `gpio-reserved-ranges = <8 4>` |
| 14, 15 | `bus-blsp-i2c4` | I2C4 SDA/SCL (pinmux, not GPIO) |
| 16-19 | wireless | BLSP2 UART1 (BT) (pinmux) |
| 22, 23 | frontlight | I2C6 (pinmux) |
| 24, 25, 27 | audio | secondary MI2S (pinmux) |
| 35 | eink | `epd_vddio` 3.3 V switch (vin = onyx-vsys) |
| 40 | `rail-onyx-vsys` | `onyx-vsys` enable |
| 42, 43, 45, 55 | eink | TC358762 reset / mode0 / vddc-enable / osc-enable |
| 52 | eink | MAX17135 power-good (input) |
| 61, 62 | touchscreen | VCC / VDD switches |
| 65 | audio | AW88194 reset |
| 66, 67 | touchscreen | RST / IRQ |
| 76 | frontlight | LM3630A HWEN |
| 105 | lid | Hall sensor (SW_LID) |
| 114-116, 120 | emmc | SDC1 pad group (pinconf, outside the GPIO mask) |

`charging-monitor` and `idle-safe` claim **no new rail, GPIO or I2C
address**: the SMB2 charger is an SPMI PMIC child reusing the RRADC IIO
channels (`usbin_i`/`usbin_v`) already claimed by `frag-battery`
(read-only in monitor mode), and idle uses PSCI plus the PM660 RTC
(SPMI child); PON keys and GPIO 105 remain claimed by
`frag-buttons-led`/`frag-lid` exactly as before.

`experimental-eink` claims TLMM 35/42/43/45/52/55 (unique, factory map),
BLSP I2C8 at 100 kHz (bridge `0x0b`, PMIC `0x48`, defined once in
`bus-blsp-i2c8.dtsi`), the shared rails `pm660_l11` (with touch),
`pm660_s5`/`pm660_l6` (with wireless/BT; s5 floor 1.328 V) and
`onyx-vsys` (with the frontlight: enabling `epd_vddio` powers the
frontlight VDD domain, LM3630A stays dark via HWEN/brightness-0), plus
the E-Ink-only `pm660l_l8` 3.0 V. No E-Ink rail is
always-on/boot-on and HV cannot arm without `onyx,expected-vcom-dvr`
(absent in DT). The stage-0 `eink-probe` profile emits none of these
rails and drives no GPIO. Panel clocks are the MDSS `pclk`/`byte`
clocks (`&mmcc`), used by no other fragment; the panel polls
power-good (no interrupt), so no IRQ is claimed.
