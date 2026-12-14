# Kon-Tiki 2 Audio Hardware & Linux 6.12 Bring-Up Analysis

Technical reference for enabling the internal mono speaker on the **ONYX BOOX Kon-Tiki 2** (`Kon_Tiki2`, Qualcomm SDM636, stock firmware `3.3.2-mc` build `13752`) under **Linux 6.12** and **Debian 13 (Trixie)**.

> [!IMPORTANT]
> **Verification Status Boundary:**
> - All stock hardware facts below are **`VERIFIED_SOURCE`** / **`VERIFIED_DEVICE`** from the local EDL dump (`mmcblk0_user_area.raw` GPT partitions `vendor`, `modem`, `dsp`), stock boot DTB (`konos-stock-boot-dtb.dts`), and stock kernel `4.4.194-perf` (`konos-stock-kernel.Image`).
> - Upstream/GlassineOS kernel driver behavior is **`VERIFIED_SOURCE`** from Linux `6.12.0` and `GlassineOS/linux` (`9737e10c`), with Note Air 1 runtime behavior marked **`COMMUNITY_REPORTED`**.
> - Physical audio playback on Kon-Tiki 2 under Linux 6.12 is **`UNVERIFIED`** (not yet executed on the physical reader).

---

## 1. Executive Summary

| Component | Kon-Tiki 2 Stock Hardware (`VERIFIED_SOURCE`) | Linux 6.12 Bring-Up Target |
|---|---|---|
| **Audio DSP** | Qualcomm Hexagon QDSP6 ADSP (`qcom,lpass@15700000`, PAS ID `1`, `adsp_fw_region@92a00000` `30 MiB`) | `qcom,sdm660-adsp-pas` (`qcom_q6v5_pas`), `lpass_smmu@5100000`, `adsp.mdt` + `.b00..b21` |
| **PD / Service Registry** | `modem:/image/adspr.jsn`, `adsps.jsn`, `adspua.jsn` (`msm/adsp/audio_pd`, `avs/audio`, QMI instance `74`) | In-kernel `qcom_pd_mapper` patched for `qcom,sdm636` + APR `qcom,protection-domain` |
| **Stock Sound Card** | `sdm660-snd-card-skush` (`qcom,sdm660-asoc-snd`, `onyx,audio-spk-mono`, `SEC_MI2S_RX` hook `onyx_set_awinic_dai_link_component`) | `qcom,sdm660-sndcard` (`sound/soc/qcom/sm8250.c` backport) |
| **Speaker Amplifier** | **Awinic AW88194** (`aw881xx_smartpa@34` on `blsp_i2c4` `0xc178000` @ `100 kHz`, chip ID `0x1806`, EFRL product ID `0x03`, driver `v0.1.6`) | `awinic,aw88194` (`sound/soc/codecs/aw88194.c` backport, `SND_SOC_AW88194`) |
| **Second Amp Slot** | `aw881xx_smartpa@35` (`sound-channel = "right"`, `gpio94`) — `status = "disabled"` | Omitted (`onyx,audio-spk-mono`) |
| **Audio Bus & Pins** | `SECONDARY_MI2S_RX` (`AFE_PORT_ID 0x1002`), `rx-lines = <0x02>` (SD1), TLMM `gpio24` (SCK), `gpio25` (WS), `gpio27` (SD1) | `q6afedai SECONDARY_MI2S_RX` (`qcom,sd-lines = <1>`), `1.536 MHz` BCLK (`48 kHz`, `S16_LE`, 2 ch) |
| **Reset GPIO** | TLMM **GPIO 65** (SOUTH tile, active-low, `2 mA`, `bias-pull-up`) | `reset-gpios = <&tlmm 65 GPIO_ACTIVE_LOW>` (`gpio-reserved-ranges = <0 65>, <66 48>`) |
| **Amp Firmware** | `/vendor/firmware/awinic/aw881xx_pid_xx_l_spk_reg.bin` (`140 B`), `aw881xx_pid_03_l_spk_fw.bin` (`2040 B`), `aw881xx_pid_03_l_spk_cfg.bin` (`924 B`) | `<prefix>_reg.bin`, `_fw.bin` (`DSPMADD 0x8c00`), `_cfg.bin` (`DSPMADD 0x8600`) |

---

## 2. Qualcomm ADSP, Remoteproc & Protection Domains

- **Remoteproc node (`VERIFIED_SOURCE`):** Stock DTB `qcom,lpass@15700000` (`qcom,pas-id = <1>`, `qcom,smem-id = <423>`, `qcom,sysmon-id = <1>`, `qcom,ssctl-instance-id = <0x14>`, `qcom,firmware-name = "adsp"`) maps directly to upstream `sdm630.dtsi` `adsp_pil: remoteproc@15700000` (`compatible = "qcom,sdm660-adsp-pas"`).
- **Memory carveout (`VERIFIED_SOURCE`):** Stock DTB `adsp_fw_region@92a00000` (`reg = <0x00 0x92a00000 0x00 0x1e00000>`, `30 MiB`, `no-map`) matches `sdm630.dtsi` `adsp_region: adsp@92a00000` identically.
- **LPASS SMMU (`VERIFIED_SOURCE`):** `q6asmdai` requires `iommus = <&lpass_smmu 1>;` (`iommu@5100000`, `qcom,sdm630-smmu-v2`, handled by `arm-smmu-qcom.c` where 14 CBs are clamped to 13 for SDM630/SDM660 LPASS). In Linux `6.12.0`:
  1. `lpass_smmu` is `status = "disabled"` by default in `sdm630.dtsi` and must be enabled in board DTS.
  2. `lpass_smmu` is missing `clocks = <&gcc GCC_HLOS1_VOTE_LPASS_ADSP_SMMU_CLK>` and `power-domains = <&gcc HLOS1_VOTE_LPASS_ADSP_GDSC>` (upstream commit `a044cc859dc9` + GCC vote clock commits `ab6d91d141a8` / `d9f1c08cf264`).
- **PD Mapper & Service Registry (`VERIFIED_SOURCE`):** The `modem` partition (`::image/`) contains `adspr.jsn` (`msm/adsp/root_pd`), `adsps.jsn` (`msm/adsp/sensor_pd`), and `adspua.jsn` (`msm/adsp/audio_pd`, service `avs/audio`, `qmi_instance_id = 74`).
  - Linux `6.12.0` `drivers/soc/qcom/qcom_pd_mapper.c` already defines `adsp_audio_pd` (`instance_id = 74`, `"avs/audio"`), `adsp_root_pd`, and `adsp_sensor_pd`, **but** omits `qcom,sdm630` and `qcom,sdm636` in `qcom_pdm_domains[]`.
  - Linux `6.12.0` `sdm630.dtsi` also omits `qcom,protection-domain = "avs/audio", "msm/adsp/audio_pd";` on `q6afe`, `q6asm`, and `q6adm`. Without both fixes, APR audio services fail to synchronize with ADSP `audio_pd` or open AFE ports/clocks.
- **DSP partition (`VERIFIED_SOURCE`):** The `dsp` ext4 partition (`16 MiB`) contains ADSP dynamic shared libraries under `/adsp/` (`fastrpc_shell_0`, decoders, `map_AVS_SHARED_LIBS_660.adsp.prodQ.txt`). These are for FastRPC / QTI audio offload decoders and are not required for basic `Q6ASM` linear PCM playback (`MultiMedia1` -> `Q6AFE`).

---

## 3. Factory Sound Card (`sdm660-snd-card-skush`)

In `konos-stock-boot-dtb.dts` (lines `11306..11339`):
- `sound { compatible = "qcom,sdm660-asoc-snd"; qcom,model = "sdm660-snd-card-skush"; qcom,wsa-disable; onyx,audio-spk-mono; ... }`
- Stock `vendor/etc/audio_platform_info_skush_onyx.xml` routes `SND_DEVICE_OUT_SPEAKER` to `interface="SEC_MI2S_RX"`, and `vendor/etc/mixer_paths_skush_onyx.xml` sets `SEC_MI2S_RX Audio Mixer MultiMedia1` (adding `aw881xx_mode_switch_l = spk`, `aw881xx_rx_volume_l = 84` vs generic `mixer_paths_skush.xml`).
- Stock `konos-stock-kernel.Image` binds the speaker via `onyx_set_awinic_dai_link_component` (symbol at file offset `0x1114010`), replacing the `SEC_MI2S_RX` stub codec with `aw881xx_smartpa_l` (`aw881xx-aif-l`).
- `vendor/etc/acdbdata/QRD/sdm660-snd-card-skush/` holds QTI ACDB calibration (`QRD_SKUSH_Speaker_cal.acdb`, etc.) consumed by Android's `audio.primary.sdm660.so`. Upstream Linux QDSP6 (`q6afe`/`q6adm`/`q6asm`) does not use ACDB blobs.

---

## 4. Speaker Amplifier Identification (`aw881xx_smartpa` @ `0x34`)

- **I2C Bus & Address (`VERIFIED_SOURCE`):** `blsp_i2c4` (`i2c@c178000`, TLMM `gpio14`/`gpio15`), stock frequency `0x186a0` (`100 kHz`), device node `aw881xx_smartpa@34` (`reg = <0x34>`, `compatible = "awinic,aw881xx_smartpa_l"`, `sound-channel = "left"`, `status = "okay"`). Node `@35` (`right`, `gpio94`) is `status = "disabled"`.
- **Exact Silicon & Variant (`VERIFIED_SOURCE`):** Disassembly of `aw881xx_read_chipid` (`0xc3cbc0`) and `aw881xx_read_product_id` (`0xc3cb1c`) in `konos-stock-kernel.Image` (`aw881xx` driver `v0.1.6`) confirms:
  - Register `0x00` (`AW88194_REG_ID`) is checked strictly against **`0x1806`** (**Awinic AW88194**).
  - Register `0x79` (`EFRL`, lower 4 bits) selects product ID **`0x01`** or **`0x03`** (defaulting to `0x03`).
  - `/vendor/firmware/awinic/` ships **`aw881xx_pid_03_l_spk_fw.bin`** (`2040 B`), **`aw881xx_pid_03_l_spk_cfg.bin`** (`924 B`), and **`aw881xx_pid_xx_l_spk_reg.bin`** (`140 B`, 35 little-endian `<reg, val>` pairs).
- **Reset & Interrupt (`VERIFIED_SOURCE`):** `reset-gpio = TLMM 65` (SOUTH tile, active-low, `2 mA`, `bias-pull-up`). No IRQ GPIO is wired (`monitor-flag = <1>`, `monitor-timer-val = <30000>` ms timer polling in vendor driver). No controllable PMIC supply property is defined in stock DT (`VPH_PWR` board rail).
- **Speaker Protection & Calibration (`VERIFIED_SOURCE`):**
  - `aw881xx_pid_xx_l_spk_reg.bin` programs `SYSCTRL (0x04) = 0x6440` (`DSP_BYPASS = 0`, so the internal DSP protection is **active**), `I2SCTRL (0x05) = 0x0c08` (`CHS = 3` mono `(L+R)/2`, STD I2S, `16-bit`, `32FS`, `48 kHz`), `HAGCCFG1..8 (0x09..0x10)`, `SYSCTRL2 (0x11) = 0x13e4`, and `BSTCTRL1..3 (0x60..0x62)` / `ISECTRL1 (0x6b)` / `SADCCTRL (0x6c)`.
  - `aw881xx_pid_03_l_spk_cfg.bin` contains the vendor DSP configuration with default nominal speaker DC resistance `Re` at `0x8677` (`AW88194_DSP_REG_CFG_ADPZ_RE`) = `0x6ccd` (`27853` in Q12 ≈ `6.80 Ω`).
  - Stock kernel optionally reads unit-specific `Re` from `/mnt/vendor/persist/factory/audio/aw_cali.bin` (`0x160bd13`); our Linux `6.12` driver does not read `persist` and relies verbatim on the vendor `_reg.bin`, `_fw.bin`, and `_cfg.bin` without modifying boost/Vmax/Ipeak registers.

---

## 5. ASoC, MI2S, SLIMbus, Codec & DSP Topology

- **Speaker Playback Path:**
  `MultiMedia1` (`q6asmdai MSM_FRONTEND_DAI_MULTIMEDIA1`, `Q6ASM_DAI_RX`) → `Q6ADM` (`q6routing`, mixer control `'SEC_MI2S_RX Audio Mixer MultiMedia1'`) → `SECONDARY_MI2S_RX` (`q6afedai`, AFE port `0x1002`, `qcom,sd-lines = <1>`) → `aw88194` @ `0x34` (`SPK`).
- **MI2S Clocking:** ADSP is I2S clock master (`SND_SOC_DAIFMT_BP_FP`); AW88194 is I2S slave (`SND_SOC_DAIFMT_BC_FC | SND_SOC_DAIFMT_I2S | SND_SOC_DAIFMT_NB_NF`). `sm8250.c` configures `Q6AFE_LPASS_CLK_ID_SEC_MI2S_IBIT` at `1,536,000 Hz` (`48 kHz * 16 bit * 2 ch = 32*fs`) on startup and disables it (`0 Hz`) on shutdown so ADSP can enter sleep. AW88194's internal PLL locks directly to BCLK (no external MCLK pin needed).
- **Internal Codec & SLIMbus (Deferred / Out of Scope for Speaker):**
  - Stock DT enables LPASS digital codec (`0x152c0000`) + PM660 analog codec (`0xf000`) over PDM (`INT0_MI2S_RX`, `INT3_MI2S_TX`) for DMIC/headset/USB-C analog audio (`qcom,usbc-analog-en1_gpio`, `en2_n_gpio`). `sdm630.dtsi` in Linux `6.12` lacks `qcom,sdm660-lpass-lpi-pinctrl` (only newer SoCs have `pinctrl-*-lpass-lpi.c` upstream); DMIC/headset bring-up can be layered separately later without affecting speaker playback.
  - `slim@151c0000` (WCD9335/WCD934x) is disabled/unused on Kon-Tiki 2. `slim@15240000` (`qcom,btfmslim_slave`) is WCN3990 BT/FM SCO audio, not speaker output.

---

## 6. GPIOs, Clocks & Regulators

- **TLMM GPIOs (`VERIFIED_SOURCE`):**
  - `gpio24`, `gpio25`, `gpio27` (`function = "sec_mi2s"`, `8 mA`, `bias-disable`) — `SEC_MI2S` SCK, WS, SD1. (`gpio26` is SD0, unused when `rx-lines = <0x02>` / `qcom,sd-lines = <1>`.)
  - `gpio14`, `gpio15` (`function = "blsp_i2c4"`, `2 mA`) — `blsp_i2c4` SDA/SCL.
  - `gpio65` (`function = "gpio"`, `2 mA`, `bias-pull-up`) — `aw88194` active-low hardware reset. **Note:** `sdm636-onyx-kontiki2-review.dts` sets `gpio-reserved-ranges = <0 114>` to avoid TZ/XPU faults on unisolated lines; `sdm636-onyx-kontiki2-audio.dts` narrows this to `<0 65>, <66 48>` so `gpiolib` only probes GPIO 65.
- **Clocks & Power Domains (`VERIFIED_SOURCE`):** `RPM_SMD_XO_CLK_SRC` & `SDM660_VDDCX` (`adsp_pil`), `GCC_HLOS1_VOTE_LPASS_ADSP_SMMU_CLK` & `HLOS1_VOTE_LPASS_ADSP_GDSC` (`lpass_smmu`), `GCC_BLSP1_QUP4_I2C_APPS_CLK` & `GCC_BLSP1_AHB_CLK` (`blsp_i2c4`), `Q6AFE_LPASS_CLK_ID_SEC_MI2S_IBIT` (`1.536 MHz`, APR).

---

## 7. Cross-Subsystem Regulator Dependency: `pm660_l6` / `pm660_s5`

> [!WARNING]
> **Shared Regulator Constraint for Wireless + Display Integration (`pm660_l6` / `pm660_s5`):**
> Although **audio does not consume `pm660_l6`** (ADSP uses `SDM660_VDDCX`, `lpass_smmu` uses `HLOS1_VOTE_LPASS_ADSP_GDSC`, and AW88194 uses board `VPH_PWR`), other Kon-Tiki 2 subsystems share `pm660_l6` and its parent `pm660_s5`!

From `konos-stock-boot-dtb.dts` (`VERIFIED_SOURCE`) and `GlassineOS/linux` Note Air 1 findings (`COMMUNITY_REPORTED`):
1. **`pm660_s5`** (`vdd_l1_l6_l7-supply`, stock `1.224–1.350 V`) feeds **`pm660_l6`** (`1.200–1.370 V`, `phandle 0x1cf` / pin-ctrl `0xf9`).
2. **Stock `pm660_l6` consumers (`konos-stock-boot-dtb.dts`):**
   - **Wi-Fi (WCN3990):** `qcom,icnss@18800000` → `vdd-1.3-rfa-supply` (`pm660_l6_pin_ctrl`, `0xf9`, line `5762`)
   - **Bluetooth (WCN3990):** `bt_wcn3990` → `qca,bt-vdd-pa-supply` (`pm660_l6`, `0x1cf`, line `15116`)
   - **Display (MDSS DSI0):** `qcom,mdss_dsi@0` → `vdda-1p2-supply` (`pm660_l6`, `0x1cf`, line `12032`)
   - **Camera CSID (`0..3`):** `qcom,mipi-csi-vdd-supply` (`pm660_l6`, `0x1cf`, lines `10000..10066`)
3. **Integration Hazard (`COMMUNITY_REPORTED`):** On Note Air 1 (same `SDM636 + PM660 + WCN3990 + MDSS DSI0` power tree), disabling Wi-Fi/BT while DSI0 was active dropped `pm660_s5` from `1.328 V` to `1.296 V`, breaking DSI0 PLL lock and stalling the display.
4. **Required Integration Rule:** When merging `wireless-bringup`, `eink-bringup`, and `audio-bringup` into a unified Kon-Tiki 2 DTS:
   - Bind MDSS DSI0 `vdda-supply` to `&vreg_l6a_1p3` (alongside `&wifi vdd-1.3-rfa-supply` and `bluetooth vddrf-supply`), and
   - Raise `vreg_s5a_1p35` `regulator-min-microvolt` from `1224000` to **`1328000`** (`1.328–1.350 V`) so radio power-down cannot sag `pm660_s5` below the DSI0 PLL floor.

---

## 8. Upstream SDM660 Audio, GlassineOS, postmarketOS & Linux 6.12 Backports

- **Upstream Linux `6.12.0` (`VERIFIED_SOURCE`):** Includes `sdm630.dtsi` `adsp_pil`, `q6afe`/`q6asm`/`q6adm`, `lpass_smmu`, and `sound/soc/qcom/sm8250.c`, **but lacks**:
  1. `qcom,sdm630`/`qcom,sdm636` in `qcom_pd_mapper.c` (`tools/boot/patches/0001`).
  2. `GCC_HLOS1_VOTE_LPASS_ADSP_SMMU_CLK` & `HLOS1_VOTE_LPASS_ADSP_GDSC` in `gcc-sdm660` (`tools/boot/patches/0002`, upstream `ab6d91d141a8` + `d9f1c08cf264`).
  3. `lpass_smmu` clocks/GDSC (`a044cc859dc9`) & APR `qcom,protection-domain` in `sdm630.dtsi` (`tools/boot/patches/0003`).
  4. `q6afe_set_lpass_clock()` settle retry and `q6asm_dai_prepare()` cleanup (`tools/boot/patches/0004`).
  5. `qcom,sdm660-sndcard`, `SECONDARY_MI2S_RX`, `S16_LE` backend fixup, and MI2S BCLK disable on shutdown in `sm8250.c` (`tools/boot/patches/0005`).
  6. `aw88194` codec driver (`tools/boot/patches/0006`).
  7. Board DTS `sdm636-onyx-kontiki2-audio.dts` (`tools/boot/patches/0007`).
- **GlassineOS (`VERIFIED_SOURCE`):** `GlassineOS/linux` (`9737e10c`) targets Note Air 1 (`aw88194` at `0x35`, `gpio94`, plus `lpass_codec` DMIC4) on a newer kernel with `pinctrl-sdm660-lpass-lpi` and `usb_offload_utils`. We backported its `aw88194.c` (with hardened cold-start error mute/powerdown, explicit regmap endianness, and `8000 Hz -> SR=0`), `q6afe` retry, `q6asm-dai` cleanup, and `sm8250` `SECONDARY_MI2S_RX` shutdown fix cleanly to Linux `6.12.0`.
- **postmarketOS / `sdm660-mainline`:** Uses the same `qcom,sdm660-adsp-pas` + `qcom,protection-domain` + `qcom_pd_mapper` / `pd-mapper` + `qcom,sdm660-sndcard` (`sm8250.c`) + ALSA UCM2 stack on SDM660 devices (e.g. `xiaomi-lavender` / `sdm630-sony-xperia-nile`).

---

## 9. Required Firmware Staging (Debian 13 / Initramfs)

Extract non-unique firmware **only** from the device's `modem` and `vendor` partitions (never commit proprietary binaries to Git):

| Target Path under `/lib/firmware/` | Source Partition & File | Size |
|---|---|---|
| `qcom/sdm636/onyx/kontiki2/adsp.mdt`, `adsp.b00`..`adsp.b21` | `modem:/image/adsp.{mdt,b00..b21}` | ~10.0 MiB total |
| `qcom/sdm636/onyx/kontiki2/aw88194_spk_reg.bin` | `vendor:/firmware/awinic/aw881xx_pid_xx_l_spk_reg.bin` | `140` B |
| `qcom/sdm636/onyx/kontiki2/aw88194_spk_fw.bin` | `vendor:/firmware/awinic/aw881xx_pid_03_l_spk_fw.bin` | `2040` B |
| `qcom/sdm636/onyx/kontiki2/aw88194_spk_cfg.bin` | `vendor:/firmware/awinic/aw881xx_pid_03_l_spk_cfg.bin` | `924` B |
