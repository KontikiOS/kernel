# Kon-Tiki 2 E-Ink hardware bring-up runbook (staged, supervised)

> Not executed. This runbook is the **only** authorized path from the offline
> `experimental-eink` image to a first pixel. Every stage stops at its gate;
> a failed gate means *stop and record*, never "try a different voltage/timing".
> RAM-only (`fastboot boot`) always — see `docs/milestones/M2-handoff.md` for
> the host procedure, stock-Android checks and recovery. Never `flash`/`erase`.
>
> Independent audit findings and fixes are in
> [`EINK_INDEPENDENT_AUDIT.md`](../../EINK_INDEPENDENT_AUDIT.md).

Global abort rules (from `hw-discovery/docs/display/FIRST_PIXEL_PLAN.md`):

* HV stays off until stage H5. With `hv=0` the driver performs PMIC reads only
  and never writes ENABLE/DVR/timing/NVM registers; its only PMIC write path
  is ENABLE (`0x09`) bits 0/1 and only when `hv=1` has passed every gate.
  ENABLE is read before V3P3/VDD is enabled; if it is unreadable or any bit
  0/1 is set, the driver leaves V3P3 off (hv=0 logs `pre-flight SKIPPED`; hv=1
  refuses) instead of risking a retained stale enable bit.
* Abort on: unexpected GPIO ownership/level (especially 93/106/35/40/42/43/45/55),
  PMIC ID/DVR/timing mismatch, FAULT≠0, missing power-good, DSI clock/transfer
  error, bridge read-back mismatch, unexpected rail, unexpected image,
  abnormal current/heat. Do not retry by changing VCOM, timings or polarity.
* Keep `gpio-reserved-ranges = <8 4>` (develop baseline) and the frontlight
  invariants (`systemd.restore_state=0`, 12.5 mA) in every stage.
* Record every stage with UTC time, image SHA-256, `manifest.json` SHA-256,
  `dmesg` excerpt, regulator summary, GPIO snapshot and raw observations.
  No result from this runbook is `VERIFIED_DEVICE` until recorded from a
  supervised run; never infer hardware behavior from the offline tools.

## H0 — host preparation (no device)

1. `python3 tools/kbuild/kbuild.py release experimental-eink` (full offline
   gate, no skips) and record `build/experimental-eink/manifest.json` +
   SHA-256.
2. Confirm in the manifest: features `debian-ram, opp-thermal, lid, peripherals,
   eink`; patches include `0015`, `0016` and `0017`; cmdline has **no**
   `hv=1`, no `mmc_core.ro_guard`; storage absent. Check the `dt_fragments`
   hashes match the audited files (`frag-eink`, `kontiki2-regulators`).
3. Confirm the built DTB has `onyx,expected-vcom-dvr` **absent**,
   `qcom,cmd-rgb-swap-grb` **absent**, no E-Ink rail always-on/boot-on,
   `pm660_s5` floor 1.328 V and `pm660l_l1` floor 0.88 V.
4. Stock Android baseline over ADB (`Kon_Tiki2`, `sys.boot_completed=1`, `13752`)
   and the single-process Fastboot check from M2.
5. Host-side SEPDC sanity (no device): run `python3 -m unittest
   tools/boot/test_eink.py -v` and keep the output with the run record.

## H0e — stage-0 bus diagnostic (`eink-probe` image, before H1)

Boot `kontiki2-eink-probe.img` once. This image isolates the I2C8 bus/DT
half from panel probing: MDSS/DSI and the panel are absent, no E-Ink rail
is emitted and no GPIO is driven, so nothing on the display stack can
power up. Expected:

* NCM/SSH up within the M2 window; `/sys/bus/i2c/devices/` shows
  `8-000b` and `8-0048` (no driver bound is expected and correct).
* `regulator_summary`: no `epd_vddio`, no pm660l_l8/pm660_l11/pm660_s5
  entries at all (bus only). Frontlight brightness 0/0.

Stop conditions: same as H1. Record this stage in the milestone entry
before proceeding to H1.

## H1 — boot the image, link must stay quiet (no modeset, no HV)

Boot `kontiki2-experimental-eink.img` once. Expected:

* NCM/SSH up within the M2 window; `dmesg` shows the K2 link probe
  (`285x1423 RGB888, DSI cmd mode, 2 lanes; bridge 8-000b, pmic 8-0048; hv=0,
  expected_dvr=-1`) or a clean `-EPROBE_DEFER`/error — record whichever occurs.
* `cat /sys/kernel/debug/regulator/regulator_summary`: `epd_vddio`,
  `onyx-vsys`, pm660l_l8 (`l8` under regulators-0), pm660_l11, pm660_l6/s5 all
  **off** (use 0); `pm660l_l1` is not required by the e-ink link until modeset.
  Frontlight brightness 0/0. If any E-Ink rail is on: abort.
* `cat /sys/kernel/debug/gpio`: GPIOs 35, 40, 42, 43, 45, 55, 93, 106 owned as
  expected and low (42 is active-low asserted = physical low), 52 input. The
  link driver requests 93/106 output-low at probe; verify they did not move.
* `/sys/class/drm/` shows the DSI connector; **no modeset has happened yet**, so
  the bridge is still unpowered and no PMIC I2C transaction has occurred.
  Do **not** run a modeset in H1.
* No `TC358762 up`, no `MAX17135` log lines yet (except probe's `hv=0` summary).

Stop conditions: no NCM in 170 s, `05c6:900e`, Oops/WARNING, frontlight or LED
on without a write, any unknown GPIO owner or high level. Recover to stock
Android per M2 and record the stage.

## H2 — stock read-only observations (stock Android, separate authorization)

Settle the offline unknowns **without writing anything**. These are not part of
the RAM-boot image run and need their own supervised session:

1. **MAX17135 VCOM:** read DVR `0x08` decoding (factory pass-2 table
   −3.05 V..−0.5 V, 10 mV/code) via the stock regulator/hwmon interface.
   Record the raw byte. Only then may a reviewed commit add
   `onyx,expected-vcom-dvr = <0xNN>;` to `frag-eink.dtsi`.
2. **TC358762 after stock boot:** read-only dump of all registers used by the
   recovered table, especially `0x0470` (SYSPLL3), `0x0114`, `0x0164/0x0168`,
   `0x047c`, `0x04a0`, `0x0410/0x0418/0x0400`; also capture the stock MDSS
   command-mode `CMD_CFG0`/`DISP_CC` color-order register if accessible.
   Compare with `tc358762_reg_2200x1650_f133_90hz` and the recovered
   `2200x1650` label assumption. **Do not write** `0x0470`: its bit fields are
   `UNKNOWN` and the write path is not LPM-safe.
3. **Thermal zones:** `battery`/`emmc_therm` raw `temp` units and factor
   behavior plus MAX17135 `temp_input1/2`; record values at two temperatures if
   safely possible. Do not trust a bin until units are confirmed.
4. **Waveform source:** identify which `.wbf` path stock userspace loads
   (`/onyxconfig/waveform/waveform.wbf` vs `/waveform/eink_waveform.wbf`) and
   its SHA-256; compare with the recovered K2 WBF
   `4860192fc9a670fae8cc5f3db4e7fd7f49aa6db5c8f127eef31688d0ebcb0589`
   (284,075 bytes, 8 modes, 14 bins). Inspect the file offline only with
   `tools/boot/eink/wbf.py`; never commit proprietary firmware.
5. **Stock E-Ink pin states and rails:** record `/sys/kernel/debug/gpio` and
   regulator states with the display in its normal white state; confirm 93/106
   are low and whether TC358762 `panelvdd` (pm660l_l8) is on during normal
   operation.

## H3 — low-voltage link only (`hv=0`, no drive frames)

Use a reviewed image that still has **no** `onyx,expected-vcom-dvr` and `hv`
unset (default). This stage only powers the bridge's low-voltage supplies
(vdd1v8, vddc, vddio/onyx-vsys) and runs PMIC reads; V3P3 is pulsed read-only
for pre-flight in `enable` and HV never arms.

1. First confirm only the probe happened, then trigger exactly one modeset to
   the wire mode without attaching a framebuffer/plane update (no frame
   commit). Capture:
   * `TC358762 up: id 0x6200, K2 factory table verified`, or the first failing
     register/errno — stop there if it fails. All 21 table read-backs must pass
     (STARTPPI/STARTDSI `0x0104`/`0x0204` self-clear excepted).
   * `hv=0: rails stay off; MAX17135 pre-flight …` with the **complete**
     read-only dump: id/rev, DVR, ENABLE, FAULT, temp and all eight timing
     bytes `{0,10,20,25,0,3,10,20}`. DVR must equal H2; timing bytes must match
     factory; ENABLE bits 0/1 must be 0; FAULT must be 0. A FAILED line is data,
     not a retry cue.
   * Confirm no writes occur: `i2cdetect`/I2C trace or driver audit shows only
     reads in this stage; no ENABLE write at all. If the log says
     `pre-flight SKIPPED` (ENABLE read failed / stale bits), stop and record:
     do not power V3P3 by hand; settle it read-only in H2.
2. **DSI verification:** read `/sys/kernel/debug/clk/clk_summary` (or
   equivalent) for `MDSS_PCLK0_CLK` and `MDSS_BYTE0_CLK` while the mode is
   active: both must be enabled; pclk within ±3 % of the mode clock
   (`htotal * 1426 * refresh / 1000` kHz, default 39.785 MHz at 310/90) and
   byte clock within ±3 % of 1.5 × pclk (RGB888, 2 lanes). Read the DSI error
   counters/`dmesg`; any DSI/PHY error or PLL failure is an abort. Check
   `/sys/kernel/debug/regulator/regulator_summary` shows `pm660l_l1` at
   0.880–0.925 V (never 0.80 V) and `pm660_l6`, `pm660_s5` at their e-ink
   floors. The driver's `link_refusals` must remain 0 with `hv=0`;
   `hv=1` link checks are exercised only in H5.
3. **Wire format check (still low voltage):** only after the above passes and
   with an explicitly approved neutral pattern (e.g. all-white INIT source
   plane with zeroed drive phases first, so no panel drive is requested), capture
   DSI traffic or TC358762 outputs and compare against `tools/boot/eink/epdc.py`
   for exact 285×1423 word geometry, row mirror, bit packing, control template
   and byte order. The K2 factory command-mode profile declares
   `qcom,mdss-dsi-color-order = "rgb_swap_grb"` while the shipped fragment
   leaves `qcom,cmd-rgb-swap-grb` off; decide GRB with evidence in this stage
   and add the DT property only by a separate reviewed commit. Also verify the
   DSI pane is really 285×1423 (not the stock DTB's 1872×1404 profile) and that
   row orientation/control bits match; any mismatch stops before H5.
4. Check frontlight stays dark and `onyx-vsys` powers off when the mode ends.
   After disable/unprepare: `epd_vddio`, `onyx-vsys`, v3p3 (pm660l_l8),
   vdd1v8 (pm660_l11) and vddc are off; mode0/reset/osc low/asserted.

Abort on any bridge read-back mismatch, clock error, unexpected rail/GPIO,
toggle without an explicit pattern approval, or DSI error.

## H4 — waveform/temperature policy sign-off (host only)

Using only H2/H3 evidence:

* Choose the temperature source and units; confirm selected bins at every
  boundary with `tools/boot/eink/wbf.py` (this parser now verifies both the
  header CRC-32 and all 120 table check bytes) and record the chosen mode/temp.
* Re-check the WBF hash of the file stock loads; verify mode numbering matches
  `MODE_*` (INIT 0, DU 1, GC16 2, A2 6, DU4 7) and the frame-rate byte
  `0x85` (85 Hz) versus the mode `refresh` parameter (default 90 Hz from
  factory `/eink-timings`). Resolve this pace/rate question by measurement in
  H3/H4; do not guess a higher rate.
* Confirm the corrected SEPDC level mapping (16 panel levels 0..30, even),
  DC stats sign (phase 2 white-ward `+1`, phase 1 black-ward `-1`) and
  transition-weighted DC report. Review the first-frame INIT white LUT DC sums
  and state-initialization policy (unknown initial pixel state; do not assume
  the panel is white before INIT).
* Sign off the neutral first-frame bytes (checksum/size) and abort thresholds
  (temperature, current, FAULT, power-good, max on-time).

No device changes in this stage.

## H5 — first HV frame (independent admission gates)

All gates below are independent and mandatory; failing or missing any one means
stop and recover to stock — never arm HV with a manual workaround.

| Gate | Required evidence |
|---|---|
| G1 VCOM | H2 raw DVR byte recorded; reviewed commit adds `onyx,expected-vcom-dvr = <0xNN>` matching it; no other PMIC NVM/DVR/timing write exists in the source |
| G2 Bridge | H3 `TC358762 up: id 0x6200, K2 factory table verified`, all 21 registers read back, ID `0x6200`; `SYSPLL3 0x0470` factory-vs-stock evidence or H3 DSI clock proof signed off |
| G3 DSI | H3 both link clocks enabled at expected rates, no DSI/PHY error, `pm660l_l1` floor 0.88 V, `pm660_s5` 1.328 V, `pm660_l6` 1.2-1.37 V |
| G4 PMIC preflight | product id/rev match, all 8 timing bytes match factory `{0,10,20,25,0,3,10,20}`, ENABLE bits 0/1 are 0 before enable, FAULT=0 before and after, power-good asserted within `MAX_WAIT_MS*20` ms; any timeout always refuses |
| G5 Wire/SEPDC | H3 byte-for-byte wire comparison passed for geometry/orientation/control/packing; GRB decision committed; SEPDC level/DC checks signed off; confirmed WBF hash and bin; temperature units confirmed |
| G6 Operator | separate reviewed commit for the expected DVR, one supervised RAM-only boot with `hv=1` passed explicitly as a kernel module parameter (not profile cmdline), explicit operator approval, current/thermal observation ready |

Rails-up must show power-good within the timeout, FAULT=0 before/after
`VCOM_EN`, and the backstop must drop the rails `hv_max_ms` after rails-up.
The driver now refuses HV unless the bridge prepare succeeded, both link clocks
are enabled at the expected rates, expected DVR matches, POK is present, and
all PMIC checks pass; rails-off must be confirmed (ENABLE read-back clear or
V3P3 removed), else the backstop re-arms. First frame: a single INIT (mode 0)
white update rendered by `epdc.py` from the confirmed WBF at the confirmed bin,
with a known starting state policy. Any fault, missing power-good, unexpected
image, abnormal current/heat: stop, rails down via the driver path, recover per
M2, do not retry with edits.

Stages H6+ (black, checkerboard, grayscale, partial, latency) follow
`FIRST_PIXEL_PLAN.md` stages 8–12 verbatim; each is a separate supervised run.
