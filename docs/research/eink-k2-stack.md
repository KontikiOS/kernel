# Kon-Tiki 2 E-Ink display stack (`experimental-eink`)

Status: **`OFFLINE`** — builds and passes the full `kbuild` gate; **never run on
the device**. The previous decision in [eink-driver-readiness.md](eink-driver-readiness.md)
("no K2 patch is staged") is superseded by the factory static analysis in
`hw-discovery/docs/display/K2_FACTORY_STATIC_ANALYSIS.md`, which recovered the
`timing_index = 3` TC358762 table and the waveform header/checksum semantics.

## Independent audit update

The independent audit in [`EINK_INDEPENDENT_AUDIT.md`](../../EINK_INDEPENDENT_AUDIT.md)
found and fixed fail-closed gaps before any hardware run: enable now refuses
without a successfully prepared bridge and enabled link clocks at the expected
rates; a missing MAX17135 power-good is always fatal; PMIC pre-flight logs all
read-only fields before refusing; rails-off must be confirmed (with backstop
retry); cleanup/shutdown turn both HV and bridge off; MAX17135 wakeup/VCOM_CTRL
pins are owned low; the DSI PHY l1 supply floor is raised to the factory 0.88 V
under `KONTIKI2_RAIL_EINK_DSI`; MSM DSI post_disable only undoes a successful
pre_enable (patch 0016); and the host WBF/SEPDC tools verify the header CRC-32,
refuse corrupt extracts, map grayscale to the panel's 16 levels (0..30, even),
and report sign-correct transition-weighted DC sums. Still `OFFLINE` — none of
this has been run on the device; see the updated runbook and audit report.

## What is in the profile

`experimental-eink` = `peripherals` + feature `eink` (no storage). Building it
is the only supported path (`python3 tools/kbuild/kbuild.py build experimental-eink`).
An earlier, safer rung exists for the bus/DT half alone: `eink-probe` =
`peripherals` + feature `eink-probe` (`frag-eink-probe`, stage H0e in the
runbook) — I2C8 + bridge/PMIC nodes, no panel, no rails, no DRM. HV (stage
H5) is deliberately not a profile: it needs a reviewed DT change first.

| Stage | Component | Evidence |
|---|---|---|
| 1 | `panel-onyx-k2-link` (patch 0015): DSI command-mode panel driver, TC358762 I2C programming with the factory `2200x1650_f133_90hz` table (21 pairs; differs from the Note Air table in `0x0164`/`0x0168` = `0x29`, `0x0114` = `8`, `0x0470` SYSPLL3 = `0xfc820000`) | table `VERIFIED_SOURCE` (factory kernel); driver adaptation `OFFLINE` |
| 1 | MAX17135 sequencing inside the same driver: the **only** write is `ENABLE` `0x09` bits 0/1; read-only pre-flight (ID, DVR, timing bytes `{0,10,20,25}/{0,3,10,20}`, FAULT, ENABLE), power-good wait, `hv_max_ms` backstop | timings/GPIOs `VERIFIED_SOURCE` (factory DTB); sequence `INFERRED` from stock-derived NA1 driver |
| 1 | patch 0016: opt-in `qcom,cmd-rgb-swap-grb` in `dsi_host.c` (default RGB order unchanged) | `VERIFIED_SOURCE` for NA1 stock (`CMD_CFG0=0x40008`); K2 adoption `UNKNOWN` |
| 2 | `frag-eink.dtsi`: MDSS/DSI0 + PHY on, TC358762 `8-000b`, MAX17135 `8-0048` @100 kHz, factory GPIOs 35/42/43/45/52/55; rails gated by `KONTIKI2_RAIL_EINK` / `KONTIKI2_RAIL_EINK_DSI` in `kontiki2-regulators.dtsi` (pm660l_l8 3.0 V, pm660_l11 shared, s5 floor 1.328 V) | `VERIFIED_SOURCE` (factory DTB map); pinctrl ownership `UNKNOWN` |
| 3 | Host SEPDC tools `tools/boot/eink/` (`wbf.py`, `epdc.py`): WBF parse with the 120-entry check-byte report, temperature-bin selection, LUT render to 285×1423 wire words with the engine control template | parser reproduced on the recovered K2 WBF offline (8 modes, 14 bins, 120/120 checks pass, mode 0 @24–27 °C = 105 frames); wire geometry for K2 `UNKNOWN` |
| 4 | DRM/KMS surface: the panel presents the 285×1423 RGB888 wire mode; one commit = one wire frame. `CONFIG_DRM` is allowed **only** via the eink feature's `allow_forbid_config` exception | `OFFLINE` |

## Integration note (kernel-integration-eink, on kernel-integration-next `6343e1f`)

The stack above was ported unchanged (driver, host tools) from
`eink-bringup@20f2041`; only integration plumbing moved: the link patch is
`0015` and the GRB opt-in `0016` (charger keeps `0014`), I2C8 + children
live in the shared `bus-blsp-i2c8.dtsi`, and the central regulators gained
the guarded `KONTIKI2_RAIL_EINK` (`pm660l_l8`) / `KONTIKI2_RAIL_EINK_DSI`
(`pm660_s5` floor) rails alongside the existing wireless/touch groups.
`integrated` is unchanged (bit-identical, see INTEGRATION_MANIFEST.md).

## Fail-closed invariants (tested, not conventions)

* HV cannot arm in the shipped profile: the fragment sets **no**
  `onyx,expected-vcom-dvr`, and the driver refuses HV without a DT expectation
  matching the DVR read from the PMIC. The real factory DVR is unknown offline
  and must be read on hardware first (runbook stage H2), then entered into the
  DT by a reviewed change — never guessed.
* No code path writes MAX17135 `0x08` (DVR), `0x0C` (NVM program) or timing
  registers `0x10–0x17`. Stock would reprogram NVM on a timing mismatch; we refuse.
* `hv` module parameter defaults to off; with `hv=0` the enable path runs the
  PMIC pre-flight read-only and logs DVR/timings. No `hv=1` token is in the profile cmdline.
* No E-Ink rail is `always-on`/`boot-on` (`eink_fail_closed` DTB check + `NEVER_ALWAYS_ON`).
* The GRB wire byte order is **not** enabled in DT until observed on the wire
  (low-voltage stage); `qcom,cmd-rgb-swap-grb` stays a driver-side opt-in.
* SYSPLL3 (`0x0470`) is written as part of the recovered factory table on
  bridge bring-up; its bit fields are `UNKNOWN` upstream (see factory analysis).

## Known adaptation issue (SEPDC)

The Kon-Tiki 2 waveform has a strong negative DC bias (negative total ≈ 6×
positive) and a non-zero `new == old` diagonal. The GlassineOS engine's
snap/heal optical policy grew the DC record >10 % on this waveform
(`INFERRED` model mismatch, hw-discovery analysis). The host renderer in this
branch therefore implements the plain full-update path (WBF frames applied
verbatim, `--zero-diagonal` optional) and reports per-frame DC sums; optical
recalibration is a hardware-stage task, not a compile-time guess.

## Remaining blockers (runbook order)

1. Read-only hardware facts: MAX17135 DVR/VCOM, TC358762 register dump after
   stock boot (incl. `0x0470`), thermal-zone units (battery/emmc factor `1`),
   which `.wbf` path stock loads.
2. Runtime binding of the factory `nt35695b truly fhd command mode` DSI
   profile to the SEPDC/TC358762 path (declared preferred, not proven active).
3. Wire geometry / byte order (285×1423 assumption, GRB swap, row mirror)
   verified at low voltage with HV off before any frame is driven.
4. Temperature policy: stock default PMIC path returns a constant 25 °C stub;
   the K2 DT path uses SoC thermal zones with mixed factors — units must be
   confirmed read-only before trusting a bin.
5. `sonyx-vsys` sharing: the E-Ink `vddio` switch hangs on the frontlight rail
   (TLMM 40). Enabling the link powers the bridge I/O domain; LM3630A stays
   dark via its own HWEN/cmdline, but this interaction is stage H3 in the runbook.

Nothing here has been verified on the device. See
[eink-bringup-runbook.md](eink-bringup-runbook.md) for the only authorized order
of hardware stages.
