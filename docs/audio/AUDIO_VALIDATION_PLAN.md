# Kon-Tiki 2 Audio Hardware Validation Plan

Staged, strictly RAM-only (`fastboot boot`) validation runbook for the internal **AW88194** speaker on **ONYX BOOX Kon-Tiki 2** (`Kon_Tiki2`).

> [!CAUTION]
> **Safety Rules:**
> - **RAM-only:** Boot exclusively with `fastboot boot`. Never run `fastboot flash`, `fastboot erase`, or unlock/AVB changes.
> - **Always verify Android health first & last:** Confirm `adb get-state` (`Kon_Tiki2`, `sys.boot_completed=1`, build `13752`) before and after every probe; use the [M2 Handoff & Recovery Guide](../milestones/M2-handoff.md) (`Power ~20 s` → `Power ~3 s`) if an image hangs.
> - **Speaker protection:** Never bypass AW88194 DSP (`SYSCTRL.DSP_BYPASS` stays `0`), never modify `HAGCCFG*`/`BSTCTRL*` outside the vendor `aw881xx_pid_xx_l_spk_reg.bin`, and start playback tests exclusively with a **`-20 dBFS`** (`0.1` amplitude) `48 kHz` stereo `S16_LE` test tone.

---

## Stage 0 — Isolated GPIO 65 Unreserve Check

**Goal:** Confirm that unreserving TLMM **GPIO 65** (`gpio-reserved-ranges = <0 65>, <66 48>`) does not trigger the M2 `msm_gpio_get_direction()` boot stall before loading any ADSP or I2C audio drivers.

1. Keep `&adsp_pil`, `&blsp_i2c4`, and `&sound` disabled in a temporary test DTB (changing only `&tlmm { gpio-reserved-ranges = <0 65>, <66 48>; };` vs the verified M2 `trixie-gpio105` baseline).
2. Boot via `fastboot boot` over USB NCM SSH.
3. **Pass criteria:** Device reaches Debian 13 `systemd` + USB NCM SSH cleanly within normal boot time (~30 s) and returns cleanly to stock Android on reboot.

---

## Stage 1 — ADSP Remoteproc, LPASS SMMU & PD-Mapper Bring-Up

**Goal:** Verify `adsp_pil` boots `adsp.mdt`, `lpass_smmu` attaches, and APR services (`q6afe`, `q6asm`, `q6adm`) bind via `qcom_pd_mapper` without hanging or crashing ADSP.

1. Stage `qcom/sdm636/onyx/kontiki2/adsp.{mdt,b00..b21}` under `/lib/firmware/`.
2. Boot `Image.gz` (built with `mainline-probe.config` + `trixie-ram.config` + `audio.config` and patches `0001..0007`) with `sdm636-onyx-kontiki2-audio.dtb`.
3. Run `tools/boot/audio-diag.sh` over USB NCM SSH.
4. **Pass criteria:**
   - `/sys/class/remoteproc/remoteproc*/state` shows `running` for `adsp` (`15700000.remoteproc`).
   - `dmesg` shows `qcom_pd_mapper` matched `qcom,sdm636`, `apr` channels opened, and no `lpass_smmu` / `q6afe` / `q6asm` probe errors.

---

## Stage 2 — AW88194 I2C Probe & ALSA Card Registration

**Goal:** Verify `blsp_i2c4` (`100 kHz`), GPIO 65 active-low reset, AW88194 chip ID `0x1806`, and `qcom,sdm660-sndcard` registration.

1. Stage `aw88194_spk_{reg,fw,cfg}.bin` under `/lib/firmware/qcom/sdm636/onyx/kontiki2/`.
2. Boot and inspect `audio-diag.sh` output.
3. **Pass criteria:**
   - I2C device `4-0034` binds to driver `aw88194`.
   - `dmesg` prints `AW88194 (0x1806), firmware qcom/sdm636/onyx/kontiki2/aw88194_spk_*.bin`.
   - `/proc/asound/cards` lists card `0`: `sdm660` / `ONYX BOOX Kon-Tiki 2`, with `MultiMedia1` playback PCM `hw:0,0`.

---

## Stage 3 — Attenuated Playback, DSP Watchdog & ADSP Sleep Check

**Goal:** Verify `SECONDARY_MI2S_RX` clock (`1.536 MHz`), AW88194 cold-start firmware/config load (`0x8c00`/`0x8600`), audible mono speaker output without clipping, and clean clock shutdown.

1. Enable routing via ALSA mixer (or Debian 13 UCM2 under `/usr/share/alsa/ucm2/`):
   ```sh
   sh tools/audio/asound-speaker-init.sh
   ```
2. Generate a safe **`-20 dBFS`** (`0.1` peak amplitude), 2-second, `48 kHz`, stereo `S16_LE` `440 Hz` sine WAV (e.g., via `python3` `wave`/`math`) and play it once:
   ```sh
   aplay -D plughw:0,0 -f S16_LE -r 48000 -c 2 test-minus20dbfs.wav
   ```
3. **Pass criteria:**
   - `dmesg` prints `profile, DSP firmware and config loaded (DSP on)` (no `no I2S clock`, no `DSP watchdog not running`, no `q6asm_dai_prepare` format failure).
   - Clean, undistorted `440 Hz` tone audible from the internal speaker.
   - After `aplay` exits, `sm8250_snd_shutdown` disables `Q6AFE_LPASS_CLK_ID_SEC_MI2S_IBIT` (`freq = 0`), leaving no active audio clocks in ADSP.
4. **Debian 13 PipeWire / UCM2 check:** Install `tools/audio/ucm2/*` into `/usr/share/alsa/ucm2/`, restart `pipewire` / `wireplumber`, and verify `wpctl status` exposes the `ONYX BOOX Kon-Tiki 2` Speaker sink and volume scaling works without clipping.
