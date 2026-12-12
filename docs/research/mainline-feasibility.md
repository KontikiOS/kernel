# Mainline Linux Feasibility & Portability Assessment

**`VERIFIED_SOURCE`:** Linux `v6.12` already includes [`sdm636.dtsi`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm636.dtsi), [`sdm660.dtsi`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm660.dtsi), Sony Xperia 10 Plus (`sdm636-sony-xperia-ganges-mermaid`), and Xiaomi Redmi Note 7 (`sdm660-xiaomi-lavender`). Upstream SoC support does **not** certify the ONYX BOOX Kon-Tiki 2 board; no Kon-Tiki 2 DTS exists in upstream Linux v6.12.
The [`GlassineOS/linux`](https://github.com/GlassineOS/linux/tree/9737e10c1c8511b147fc5183e4f3d90ac1494c86) SDM660 branch and [`sdm636-onyx-noteair.dts`](https://github.com/GlassineOS/linux/blob/9737e10c1c8511b147fc5183e4f3d90ac1494c86/arch/arm64/boot/dts/qcom/sdm636-onyx-noteair.dts) provide a closer reference baseline (downstream-patched newer kernel, not pure upstream).

| Subsystem | Comparison vs. Note Air 1 (`GlassineOS`) | Porting Strategy |
|---|---|---|
| CPU / PMIC / eMMC | `VERIFIED_DEVICE`: Kon-Tiki 2 uses `SDM636` + `PM660`/`PM660L` and `512` B eMMC sectors. `VERIFIED_SOURCE`: Note Air 1 / SDM636 drivers exist. | `INFERRED`: Reuse SoC drivers, clocks, `SPMI`/`RPM`/`PSCI`; verify exact regulators, `reserved-memory`, boot chain, and ICE without copying donor OPP or DDR timings. |
| E-Ink Panel | `VERIFIED_DEVICE`: `ED078KH4`, `1872×1404`, `TC358762` @ `0x0b`, `MAX17135` @ `0x48` (physical matrix/timings differ from Note Air 1's `10.3"` `ES103TC2`/`ES103TD1C1` `COMMUNITY_REPORTED`). | `INFERRED`: Reuse DRM MDSS/DSI link architecture, safe power sequencing, and `GlassineOS/epd` CPU waveform scheduler; require Kon-Tiki 2 link timings, WBF, and panel config (`tc358762` upstream is not drop-in for custom command mode). |
| Touch & Hall | `VERIFIED_DEVICE`: FocalTech @ `0x08`, Wacom unbound (Note Air uses `cypress,tt21000` + Wacom pen). | `INFERRED`: Validate `edt-ft5x06` / FocalTech protocol, IRQ/reset, coordinate transform, and Hall GPIO polarity/debounce from Kon-Tiki 2 DT. |
| Frontlight & PM | `VERIFIED_DEVICE`: Dual-channel `LM3630A` @ `0x38`. `COMMUNITY_REPORTED`: Note Air achieves deep SoC idle and Hall wake. | `INFERRED`: Reuse upstream [`lm3630a_bl`](https://github.com/torvalds/linux/blob/v6.12/drivers/video/backlight/lm3630a_bl.c); verify channel routing and suspend behavior independently. |
| Wireless / DSP | `VERIFIED_DEVICE`: `icnss` + `WCN3990` BT node; Note Air uses OEM radio blobs + QRTR helpers (`COMMUNITY_REPORTED`). | `INFERRED`: Extract board config/firmware legally from device/exact OTA; verify `rmtfs`/TFTP/`pd-mapper` transport; never reuse another device's NVM. |

**Recommended Bring-Up Order (`INFERRED`):**
1. Audit DT memory/regulators and boot a RAM-only headless probe after verifying clean reset return.
2. Debug via USB gadget / `ramoops` / SSH unless UART pads are safely documented.
3. Add read-first eMMC, input, and frontlight.
4. Validate idle/suspend *before* powering HV panel rails; bring up E-Ink only with verified `ED078KH4` WBF/VCOM bounds.
5. Add wireless/ALSA/GPU. Avoid `/dev/mem` pokes, blind register scans, generic `MAX17135` writes, or ABL changes. `UNKNOWN`: whether pure upstream Linux can boot without local DRM/DSI/PM patches.
