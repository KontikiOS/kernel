# Kon-Tiki 2 E-Ink hardware bring-up runbook (staged, supervised)

> Not executed. This runbook is the **only** authorized path from the offline
> `experimental-eink` image to a first pixel. Every stage stops at its gate;
> a failed gate means *stop and record*, never “try a different voltage/timing”.
> RAM-only (`fastboot boot`) always — see `docs/milestones/M2-handoff.md` for
> the host procedure, stock-Android checks and recovery. Never `flash`/`erase`.

Global abort rules (from `hw-discovery/docs/display/FIRST_PIXEL_PLAN.md`):

* HV stays off until stage H5. A driver reporting `hv=0` must not write PMIC
  ENABLE/DVR/timing registers as a side effect (verified in the driver source).
* Abort on: unexpected GPIO ownership, PMIC ID/DVR/timing mismatch, FAULT≠0,
  power-good timeout, DSI clock/transfer error, unexpected image, abnormal
  current/heat. Do not retry by changing VCOM, timings or polarity.
* Keep `gpio-reserved-ranges = <8 4>` (develop baseline) and the frontlight
  invariants (`systemd.restore_state=0`, 12.5 mA) in every stage.

## H0 — host preparation (no device)

1. `python3 tools/kbuild/kbuild.py release experimental-eink` (full offline
   gate, no skips) and record `build/experimental-eink/manifest.json` + SHA-256.
2. Confirm in the manifest: features `debian-ram, opp-thermal, lid, peripherals,
   eink`; patches include `0015`/`0016`; cmdline has **no** `hv=1` and no
   `mmc_core.ro_guard`; storage absent.
3. Stock Android baseline over ADB (`Kon_Tiki2`, `sys.boot_completed=1`, `13752`)
   and the single-process Fastboot check from M2.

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

## H1 — boot the image, link must stay quiet

Boot `kontiki2-experimental-eink.img` once. Expected:

* NCM/SSH up within the M2 window; `dmesg` shows the K2 link probe
  (`285x1423 RGB888, DSI cmd mode, 2 lanes; bridge 8-000b, pmic 8-0048; hv=0,
  expected_dvr=-1`) or a clean `-EPROBE_DEFER`/error — record whichever occurs.
* `cat /sys/kernel/debug/regulator/regulator_summary`: `epd_vddio`,
  `onyx-vsys`, pm660l_l8 (`l8` under regulators-0), pm660_l11, pm660_l6/s5 all
  **off** (use 0). Frontlight brightness 0/0. If any E-Ink rail is on: abort.
* `/sys/class/drm/` shows the DSI connector; no modeset has happened yet, so
  the bridge is still unpowered. Do **not** run a modeset in H1.

Stop conditions: no NCM in 170 s, `05c6:900e`, Oops/WARNING, frontlight or LED
on without a write. Recover to stock Android per M2 and record the stage.

## H2 — read-only PMIC/bridge facts (stock Android, separate authorization)

These settle the offline unknowns without writing anything; they are **not**
part of the RAM-boot image run and need their own supervised session:

1. MAX17135 VCOM: read DVR `0x08` decoding (factory pass-2 table
   −3.05 V..−0.5 V, 10 mV/code) via the stock regulator/hwmon interface.
   Record the raw byte. Only then may a reviewed DT change add
   `onyx,expected-vcom-dvr = <0xNN>;` to `frag-eink.dtsi`.
2. TC358762 register dump after a stock boot (read-only, incl. `0x0470`)
   compared with the recovered `2200x1650_f133_90hz` table.
3. Thermal zones `battery`/`emmc_therm` raw `temp` units + MAX17135
   `temp_input1/2`; waveform path stock userspace loads (hash vs the
   recovered WBF `4860192f…b0589`).

## H3 — low-voltage link only (`hv=0`, no drive frames)

With a reviewed image that still has no `onyx,expected-vcom-dvr` and `hv`
unset, trigger exactly one modeset to the wire mode (e.g. via the DRM
connector) and capture:

* dmesg `TC358762 up: id 0x6200, K2 factory table verified` or the first
  failing register/errno — stop there if it fails.
* `hv=0: rails stay off; MAX17135 pre-flight …` log line with the DVR byte
  (must equal the H2 reading). A pre-flight failure is data, not a retry cue.
* DSI pclk/byte-clock rates vs the mode (link check refusal counter stays 0
  for HV purposes — HV is off regardless).
* Wire byte order / row direction: capture DSI traffic or bridge outputs
  against `tools/boot/eink/epdc.py` output for a known pattern and decide
  the GRB question with evidence before H5. Until then
  `qcom,cmd-rgb-swap-grb` stays out of the fragment.

Abort on any bridge read-back mismatch, clock error, or unexpected rail.

## H4 — waveform/temperature policy sign-off (host)

Using only H2/H3 evidence: pick the temperature source and units, confirm the
selected bin at boundaries with `tools/boot/eink/wbf.py`, and re-check the
WBF hash of the file stock loads. No device changes in this stage.

## H5 — first HV frame (only after H0–H4 are recorded)

Requires a reviewed commit that adds `onyx,expected-vcom-dvr` (from H2) to the
fragment; `hv=1` is still passed explicitly for that one supervised boot
(module parameter, not profile cmdline). Rails-up must show power-good within
`max_wait`, FAULT=0 before and after, and the backstop must drop the rails
`hv_max_ms` after the frame. First frame: a single INIT (mode 0) white
update rendered by `epdc.py` from the confirmed WBF at the confirmed bin.
Any fault, missing power-good, unexpected image or abnormal current: stop,
rails down via the driver path, recover per M2, do not retry with edits.

Stages H6+ (black, checkerboard, grayscale, partial, latency) follow
`FIRST_PIXEL_PLAN.md` stages 8–12 verbatim; each is a separate supervised run.
