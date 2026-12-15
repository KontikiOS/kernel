# M5 Stage 2 — Snapdragon 636 CPUFreq / OSM / CPRh

> **Historical only — Stage D and its unblock criteria are superseded.**
> Do not run `dvfs-diag.sh` for hardware admission. The diagnostic lacks
> NVMEM consumer references, and a matching LUT does not establish ownership.
> See the [safety analysis](../../DVFS_SAFETY_ANALYSIS.md) and
> [replacement validation plan](../../DVFS_HARDWARE_VALIDATION_PLAN.md).

Research and read-only diagnostic preparation for CPU frequency scaling on the
**ONYX BOOX Kon-Tiki 2 (SDM636)** under Linux 6.12. This stage performed **no
physical-device work**: no device was booted, no voltage or frequency was
changed, and active DVFS was not activated (or implemented — see Stage C).
Evidence is `VERIFIED_SOURCE` (factory DTS, stock-kernel disassembly, pinned
Linux 6.12 tree, downstream CAF sources), `VERIFIED_DEVICE` only where it is
inherited from Stage 1 / stock Android, `INFERRED` for cross-driver
reasoning, and `UNKNOWN` where the hardware state under a mainline boot has
not been observed yet.

|profile|status|what it is|
|---|---|---|
|`experimental-dvfs-ro`|`OFFLINE`|read-only OSM/CPRh/PLL diagnostic (patch 0018); builds, all static checks pass; **not run on hardware**|
|`experimental-dvfs-active`|`BLOCKED`|refuses to build; active scaling is blocked on named missing evidence (Stage C)|
|`integrated`|unchanged|rebuilt as regression check: no DVFS code, no diag symbol, no behaviour change|

## 1. Stage A — Research

### 1.1 Hardware architecture (factory DTS, `VERIFIED_SOURCE`)

The stock `factory.dts` (`qcom,clk-cpu-660@179c0000`, compatible
`qcom,clk-cpu-osm`) describes one OSM block driving both clusters:

|region|address|role|
|---|---|---|
|`osm`|0x179c0000+0x4000|OSM sequencer + HW LUTs; two cluster windows of 0x2000|
|`pwrcl_pll`|0x17916000+0x1000|silver cluster PLL|
|`perfcl_pll`|0x17816000+0x1000|gold cluster PLL|
|`apcs_common`|0x179d1000+0x1000|APCS (OSM clock source RCGR, ITM)|
|`pwrcl_efuse` / `perfcl_efuse`|0x00784130+8|speed-bin fuse words (same cell twice)|

Both clusters are clocked from `xo_a`/`aux_clk`; DT carries `qcom,osm-clk-rate =
200000000` (0x0bebc200), `qcom,xo-clk-rate = 19200000` (0x124f800), absolute
APCS/PLL register addresses (`qcom,l-val-base`, `qcom,apcs-itm-present`,
`qcom,apcs-pll-user-ctl`, `qcom,apcs-cfg-rcgr`, `qcom,apcs-cmd-rcgr`,
`qcom,apm-mode-ctl`, `qcom,apm-ctrl-status`), FSM enables (boost/safe/ps/
droop/wfx/pc), up/down timers, LLM freq/volt vote enables, and the two
`qcom,limits-dcvs@0/@1` hardware-limit blocks (IRQs 37/38). The companion
`qcom,msm-cpufreq` node binds `cpu0_clk`/`cpu4_clk` to OSM clocks 1/2 with
governor-per-policy tables (all bins merged; filtered by the OSM LUT at probe).

Two CPRh (closed-loop, hardware) controllers manage the cluster supplies:

|controller|address|thread/regulator|corners (factory)|
|---|---|---|---|
|`apc0`|0x179c8000+0x4000, fuse base 0x784000|`apc0_pwrcl_corner`, vdd-pwrcl-supply|8 (`588–1068 mV` ceiling/floor arrays)|
|`apc1`|0x179c4000+0x4000, fuse base 0x784000|`apc1_perfcl_corner`, vdd-perfcl-supply|7|

Both are `qcom,cprh-sdm660-kbss-regulator`, `qcom,cpr-enable` +
`qcom,cpr-hw-closed-loop`, i.e. in stock the CPRh hardware adjusts the PM660
regulators (S1A/S2A) itself once the OSM requests a virtual corner; software
only supplies corner/quotient configuration at probe. Factory panic-register
lists name `PWR_CPRH_STATUS` (0x179cbaa4) and `PERF_CPRH_STATUS` (0x179c7aa4)
— the same +0x3aa4 offset in both controllers.

### 1.2 What Linux 6.12 lacks (`VERIFIED_SOURCE`, pinned tree)

- `drivers/cpufreq/qcom-cpufreq-hw.c` only matches `qcom,cpufreq-hw` /
  `qcom,cpufreq-epss` with sm8150-class offsets (`reg_freq_lut=0x110`,
  `reg_volt_lut=0x114`, `reg_perf_state=0x920`, `reg_enable=0x0`,
  `lut_row_size=32` for v1). Those offsets are **not** SDM660 OSM offsets
  (see 1.4); reusing them here would program the wrong registers.
- `qcom-cpufreq-nvmem.c` has no SDM630/636/660 speed-bin format.
- `drivers/pmdomain/qcom/cpr.c` only supports `qcom,qcs404-cpr`.
- No `clk-cpu-osm`/`hfpll` SDM636/SDM660 provider; the SDM660 APCS mailbox
  driver sets `clk_name = NULL`.
- `sdm660.dtsi` **deletes** `operating-points-v2` from every CPU (no DVFS is
  possible from DT alone), and its CPU labelling is inverted vs stock:
  `CPU0..3 = cpu@100..103` (gold, capacity 1024), `CPU4..7 = cpu@0..3`
  (silver, capacity 640). The Kon-Tiki 2 board inherits this; Stage 1
  verified at runtime that the bootloader-started core makes logical
  `cpu0` silver (640), `cpu1–4` gold (1024), `cpu5–7` silver (640). Any
  future OPP work must key off `reg` (`cpu@0` silver / `cpu@100` gold), not
  off the `CPU0..` labels.
- Upstream work after 6.12 exists but is **not** in the pinned tree:
  the CPR3/CPRh regulator series (AngeloGioacchino Del Regno / Konrad Dybcio,
  v15, 2024) and an earlier "cpufreq-qcom-hw: full OSM programming" series
  for SDM6xx/MSM8998. Neither was ported here: both need hardware validation
  first, and the task forbids copying register maps across SoCs without
  proof (which is exactly what the Stage-2 readback must supply).

### 1.3 Downstream drivers and the stock binary (`VERIFIED_SOURCE`)

Kon-Tiki 2 stock is Linux 4.4.194 with CAF `drivers/clk/qcom/clk-cpu-osm-660.c`
(5-field DT LUTs) — **not** the generic `clk-cpu-osm.c` used on sm8150-class
SoCs (HW-LUT readback, offsets 0x110/0x114/0x920, `CORE_DCVS_CTRL=0xbc`).
The two generations share names but not register maps; the SDM660 map below
was cross-checked against the stock disassembly (method: raw `Image` →
ELF wrapper → `llvm-objdump`; OSM code region ≈ file offsets
0xb69c00–0xb6e000):

- `clk_osm_setup_hw_table`: `x6 = 0x1150`, loop `i < 0x28`, stride `0x20`:
  INDEX `0x1150+i*32`, FREQ `0x1154`, VOLT `0x1158` =
  `((vc & 0x3f) << 16) | (olv & 0xfff)`, OVERRIDE `0x115c`, SPARE `0x1164`.
- `clk_osm_do_additional_setup` (the "Performing additional OSM setup due to
  lack of TZ for cluster=%d" site): writes `0xf0000` to `base+0x1028`
  (`SPM_CC_CTRL = BVAL(23,16,0xF)`), then sequencer registers
  `SEQ_REG(n) = 0x300 + 4n` (n=0 l_val_base, 2/3 APM fields, 16/17/18/19/21/29
  PLL/RCGR programming, 33/34 RCGR cmd+update, 37/38/39 ITM handoff,
  53–57/72/73/76/81–85 APM/mem-acc thresholds, 82/83 early/main PLL sel,
  84/85 update+success), then uploads the sequencer instruction stream to
  both clusters.
- Speed-bin: `lsr #29` of the efuse word at the "using pwrcl speed bin %u
  and pvs_ver %d" site (`pvs_ver` = 0 here; only `-v0` LUTs exist).

**TrustZone role.** The no-TZ setup above runs only when the DT carries
`qcom,osm-no-tz` (downstream variable `secure_init`). The Kon-Tiki 2 factory
DT does **not** carry it, so stock took the TZ path: EL3/TZ firmware had
already programmed the sequencer (and, in TZ mode, the kernel reaches a few
sequencer registers through `scm_io_write`, while ordinary OSM register
access stays direct). Consequences for mainline:

- Under a RAM-only mainline boot the same XBL/TZ firmware still runs before
  the kernel, so the OSM *may* already be programmed exactly as under stock.
- It is **not proven**: nobody has read the OSM block from mainline yet
  (`UNKNOWN`). If TZ firewalls any of these registers for EL1, direct
  reads/writes may fault or return garbage; the diag driver is designed
  around that uncertainty (Stage B).
- Replaying the downstream no-TZ write sequence from EL1 would be a second,
  untested ownership model colliding with a possibly TZ-programmed
  sequencer. That is the core reason active scaling stays BLOCKED.

### 1.4 LUT format and the speed-bin 3 tables (`VERIFIED_SOURCE` + offline decode)

Factory LUT properties (`qcom,<cluster>-speedbin<N>-v0`, bins 0/1/3/4, v0
only) are five u32 per row: `frequency Hz`, `freq_data`, `PLL overrides`,
`spare` (ACC/memory-access level 1–3), `virtual_corner` (1-based in DT,
0-based in HW `VOLT_REG`). Decoded `freq_data` (this is where the sm8150
layout must **not** be copied from):

|field|bits|meaning (`VERIFIED_SOURCE`)|
|---|---|---|
|PLL src|[27:26]|0 = 300 MHz hmss_gpll0 init source (row 0); nonzero = cluster PLL, `freq = 19.2 MHz × lval`|
|PLL div-ish|[25:24]|printed as PLL div downstream; value 1 only on pwrcl row 1 of bins 0/1/3/4 — semantics `UNKNOWN`, carried verbatim|
|core count|[18:16]|4 on every factory row (single-core rows exist only in the generic driver)|
|lval|[7:0]|PLL L value; row 0 has 15 but src=0 selects 300 MHz instead|
|reserved-ish|[31:28]|zero on all factory rows — the generic driver's `[31:30]` src field does **not** exist here|

Offline decode of every factory row satisfies `freq == (src==0 ? 300 MHz :
19.2 MHz × lval)`, `core_count == 4`, corners sequential from 1 — this is
encoded as a unit test (`tools/boot/test_dvfs.py`), including the exact
stock-Android speed-bin 3 frequencies:

- silver/pwrcl bin 3: 300.0 (index 0), **633.6, 902.4, 1113.6, 1401.6,
  1536.0, 1612.8 MHz** (corners 1–7)
- gold/perfcl bin 3: 300.0 (index 0), **1113.6, 1401.6, 1747.2, 1804.8 MHz**
  (corners 1–5)

`override_data` (per-row PLL override words) is `UNKNOWN` beyond "must be
programmed verbatim into `OVERRIDE_REG`"; no field of it is interpreted by
the diagnostic. Open-loop voltages in HW `VOLT_REG` are **not** in the DT:
downstream resolves them at probe from the CPRh corner voltages — another
reason voltages must not be hardcoded from the LUT tables alone.

### 1.5 Register map used by the diagnostic (`VERIFIED_SOURCE`)

|block|offset|name (downstream)|why it is in the whitelist|
|---|---|---|---|
|OSM/cluster|+0x0000|VERSION_REG|read-back barrier in downstream `clk_osm_mb()`|
|OSM/cluster|+0x1004|ENABLE_REG|enable bit the generic driver reads to detect firmware pre-enable|
|OSM/cluster|+0x1154+i·32 (i<40)|FREQ_REG|HW LUT slot (see 1.3)|
|OSM/cluster|+0x1158+i·32|VOLT_REG|HW LUT slot: vc [21:16], open-loop mV [11:0]|
|OSM/cluster|+0x115c+i·32|OVERRIDE_REG|HW LUT slot|
|OSM/cluster|+0x1164+i·32|SPARE_REG|HW LUT slot (ACC level)|
|OSM/cluster|+0x1f10|DCVS_PERF_STATE_DESIRED|current index; read by downstream `recalc_rate`|
|PLL/cluster|0x00 / 0x04 / 0x0c / 0x2c|MODE / L_VAL / USER_CTRL / STATUS|cluster PLL programming state; STATUS bit 16 = lock|
|CPRh|0x00|CPR_VERSION|selects corner layout (≥0x40050000 → 0x3500 base, else 0x3a00)|
|CPRh|0x04|CPR_CTL|bit 0 = closed-loop enable|
|CPRh|0x08|CPR_STATUS|bit 0 = busy (polled downstream)|
|CPRh|corner_base+4·n|corner[n]|init voltage [7:0], floor [15:8], quotient delta [24:16], RO select [28:25]|
|efuse|0x784130 (qfprom +0x4130)|speed-bin word|`(word >> 29) & 7`; read via qfprom nvmem only|

Explicitly **not** read: sequencer instruction memory (`SEQ_REG` upload
area), `SPM_CC_*` policy registers, cycle-counter registers, interrupt
status/clear registers (several are read-to-clear or write-to-clear in
downstream IRQ paths), APM/mem-acc threshold registers, and any CPRh
register beyond the table above. Cluster windows are `base + cluster ×
0x2000` (downstream `OSM_CORE_TABLE_SIZE = 8192`; the 0x4000 factory region
is exactly two windows).

### 1.6 Voltage corners (`VERIFIED_SOURCE` factory arrays)

|controller|corner voltages ceiling (µV)|floor (µV)|max freq per corner source|
|---|---|---|---|
|apc0 (8)|724k, 724k, 724k, 788k, 868k, 1068k, 1068k, 1068k|588k, 588k, 596k, 652k, 712k, 744k, 784k, 844k|`corner-frequencies` per bin (4×8); `fmax-map` caps at row 8|
|apc1 (7)|724k, 724k, 788k, 868k, 988k, 988k, 1068k|588k, 596k, 652k, 712k, 744k, 784k, 844k|`corner-frequencies` per bin (4×7)|

These are CPRh *configuration inputs* (with per-bin fuse adjustments,
quotient interpolation and RO scaling factors in the same nodes), not a
voltage table to hand to cpufreq. The diagnostic reports the live CPRh
corner registers; it does not decode the fuse adjustments (`UNKNOWN`
against this specific stock binary — the CPRh side was not cross-checked
in the disassembly the way the OSM side was).

### 1.7 Clock sources (`VERIFIED_SOURCE`)

XO 19.2 MHz (`xo_a`) feeds the cluster PLLs (`freq = XO × lval`); index 0 is
sourced from hmss_gpll0 at 300 MHz. Downstream also programs the OSM clock
source (APCS `cmd_rcgr 0x179d1000+0x12c`, 200 MHz) during probe. Mainline
6.12 has no equivalent provider for these, which is part of the Stage C
blocker list — the diagnostic only *reads* MODE/L_VAL/STATUS of each
cluster PLL.

## 2. Stage B — Read-only diagnostics (implemented, offline)

Patch `0018` (`drivers/soc/qcom/kontiki2-osm-diag.c`,
`CONFIG_KONTIKI2_OSM_DIAG`, default n) plus `frag-dvfs-ro.dtsi` and the
`experimental-dvfs-ro` profile. Design rules and why:

- **probe reads nothing.** It maps the five regions and parses DT data
  (LUT arrays, corner counts) only. Hardware reads happen lazily when a
  debugfs file in `/sys/kernel/debug/kontiki2-dvfs/` is opened, so the
  boot path itself can never hang on a TZ-firewalled register. Files:
  `efuse`, `osm-pwrcl`, `osm-perfcl`, `pll-pwrcl`, `pll-perfcl`,
  `cprh-apc0`, `cprh-apc1` (mode 0444).
- **Fail-closed probe**: refuses to bind without `qcom,read-only`, and
  refuses any `qcom,active-scaling-experimental` request. The patch
  contains no `writel*`, `clk_set_rate`, `regulator_set_voltage`,
  `dev_pm_opp_add`, `cpufreq_register_driver` or `scm_io_write` (unit
  tested).
- **Efuse via qfprom nvmem** (`cpu-speedbin-word@4130` /
  `cpu-speedbin-word1@4134` cells added to the existing `&qfprom` node),
  never direct MMIO.
- The `osm*` files decode the HW LUT (using the [27:26] src field), print
  version/enable/current index, and diff the HW LUT against the DT row
  for the efuse speed-bin — the single most informative Stage-2 readout
  (it decides the TZ-ownership question).
- `tools/boot/dvfs-diag.sh` drives the staged read order (efuse → OSM →
  PLL → CPRh) and confirms `/sys/devices/system/cpu/cpufreq/` stays empty.

Residual hardware risk, stated plainly: even whitelisted plain reads can
in principle fault if a region is TZ-firewalled, and CPRh corner reads
return garbage if the CPRh clock is off (the driver never enables clocks).
That is why the runbook (Stage D) reads one file at a time and stops at
the first anomaly instead of bulk-dumping.

## 3. Stage C — Active scaling: BLOCKED (no implementation)

No active driver was written. A compile-only "active" profile with real
write paths but no hardware proof would be theatre; instead
`experimental-dvfs-active` is a `BLOCKED` profile that refuses to build
(mirroring `experimental-eink`), and
`CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL` is policy-forbidden in every
profile (mirroring the SMB2 active-charging ban). The DT check
`dvfs_readonly` additionally rejects any `operating-points-v2` on CPUs and
any active-scaling DT property in the `dvfs-ro` DTB, and `cross_checks`
pins the diagnostic node ⇔ config pairing.

Concrete missing evidence, in dependency order:

1. **OSM ownership under mainline boot (`UNKNOWN`).** Needs the Stage B
   readback: HW LUT == DT LUT for the efuse bin? ENABLE bit set?
   DESIRED index sane? VERSION non-zero? If TZ programmed everything,
   active support is a thin cpufreq-hw-style driver (write index to
   0x1f10) — but with SDM660 offsets, not the sm8150 ones. If not, the
   kernel must replay the full no-TZ sequence (sequencer upload, APM/
   mem-acc programming, PLL setup, ACD) — a large, hardware-dangerous
   port that cannot be validated offline.
2. **CPRh regulator driver absent in 6.12.** Open-loop voltages per
   corner come from CPRh; without the regulator (or a proven read-only
   corner decode plus fuse adjustments) there is no safe voltage to pair
   with any frequency. Hardcoding the factory ceiling/floor arrays as
   OPP voltages would be exactly the invented-voltage trap.
3. **Clock ownership.** No mainline providers for hmss_gpll0, the OSM
   clock source RCGR, or the cluster PLL programming sequence the
   downstream probe performs before enabling OSM.
4. **Perfcl efuse semantics.** Both factory efuse cells are the same
   address; stock behaviour (bin 3 both clusters) is consistent with
   one shared word, but the second word's role is `UNKNOWN` until read.
5. **Suspend/resume & idle interplay.** PSCI retention (idle-safe) vs
   OSM/CPRh state across cluster power collapse is unstudied; the
   downstream driver has no 6.12 suspend path to copy.
6. **Thermal cooling maps.** `cpu*-thermal` zones exist (Stage 1) but
   have no cooling devices until a cpufreq driver exists; wiring maps
   before the driver would be dead DT.

Unblock condition: a successful `dvfs-diag.sh` hardware run answering
(1) and (4), followed by a supervised single-step experiment (write one
perf-state index, observe, revert) under a reviewed follow-up — not in
this stage.

## 4. Stage D — Validation (offline; no device used)

Pipeline: canonical `tools/kbuild` (same as charger/idle stages).

|check|result|
|---|---|
|`kbuild.py lint`|all profiles `ok`; `experimental-eink` + `experimental-dvfs-active` blocked as designed|
|`release experimental-dvfs-ro`|`boot/kontiki2-experimental-dvfs-ro.img` sha256 **`59c89f1e…bdcbbd`** (full: `build/experimental-dvfs-ro/SHA256SUMS`); checks: static-lint, final-config, vmlinux-symbols (`osm_diag_driver` present, absent where unselected), dtb (`dvfs_readonly`), dt-config pairing, boot image|
|`release integrated` (regression)|sha256 **`2059c73d…bf40f`**; 128 offline tests pass; no dvfs feature/patch/symbol in `integrated`|
|offline tests|**128 tests, 0 failed, 0 skipped** (full tier), incl. 14 new in `tools/boot/test_dvfs.py`: LUT decode of all factory bins, speed-bin 3 stock frequencies, HW register-offset calculation, speed-bin extraction, cluster/efuse mapping, no-write patch audit, fail-closed profile/config tests|
|reproducible manifest|`build/experimental-dvfs-ro/manifest.json` records profile plan, patch groups, repo head `6343e1f…`, toolchain/input pins (dirty tree at build time — this commit supersedes it)|

### Staged hardware runbook (future, supervised, RAM-only)

Follow `docs/milestones/M2-handoff.md` for the boot/recovery protocol.
Then, one step at a time, stopping at the first hang/garbage and
power-cycling back to stock Android before any retry:

1. Boot `experimental-dvfs-ro`; confirm SSH/NCM, then `dvfs-diag.sh`
   sections **in order**. Alternatively mount debugfs and read files
   manually in this order: `efuse` → `osm-pwrcl` → `osm-perfcl` →
   `pll-*` → `cprh-*`.
2. `efuse`: expect a plausible raw word (not 0x00000000/0xffffffff) and
   `speedbin_candidate = 3` if stock behaviour transfers. Any other
   value: record it, do not proceed to OSM reads expecting bin 3.
3. `osm-*`: VERSION must be non-zero and stable across two reads;
   `dt_compare … mismatched=0` (or small, explained) is the green light
   that TZ programmed the LUT. `desired_index` should be < 40.
4. `pll-*`: STATUS lock bit set; L_VAL consistent with the desired
   row's lval (or 300 MHz init row 0).
5. `cprh-*`: VERSION sane; `loop_en=1` expected under stock firmware
   handover; corner raw values stable across two reads. All-zero
   corners ⇒ CPR clock off — stop, record, do not retry with clocks.
6. Confirm `/sys/devices/system/cpu/cpufreq/` still empty and 11
   thermal zones still live; reboot to Android via
   `ssh_reboot_android.sh` and confirm `Kon_Tiki2 / 13752` on ADB.

Abort criteria: any hang, external-abort panic, repeated all-ones/
all-zeros register reads, or a missing/stale debugfs entry. Never repeat
an unresponsive boot image without isolating the single new read that
caused it (M2-handoff rule).

### What each readout would decide

|observation|conclusion|
|---|---|
|`dt_compare mismatched=0`, ENABLE=1, VERSION sane|TZ/XBL programmed the OSM; active path = thin index-write driver (Stage C item 1 collapses)|
|`dt_compare` all-zero / VERSION=0|OSM unprogrammed or firewalled under mainline; kernel-owned init would be required — major new work, re-review before any writes|
|CPRh `loop_en=1`, corners stable|CPRh HW closed loop alive without a Linux regulator driver; voltage ownership stays hardware-side|
|CPRh all-zero|CPRh clock off under mainline; corner decode needs clock bring-up first (do not touch clocks in the diag profile)|

## Appendix — evidence index

- Factory data: `qcom,clk-cpu-osm@179c0000` node (LUT arrays, timers, FSM
  enables, PLL/APCS absolute addresses), `cprh-ctrl@179c8000/@179c4000`
  nodes (corner/ceiling/floor/fuse-adjust arrays), `qcom,msm-cpufreq` node,
  in the stock factory DTS (`artifacts/analysis/m4/factory.dts` on the
  host, git-ignored; arrays copied into `tools/boot/dts/frag-dvfs-ro.dtsi`).
- Stock binary: `konos-stock-kernel.Image` (4.4.194), `llvm-objdump`
  disassembly; key proven sites: HW-table loop at file offset 0xb69cec
  (`0x1150` base, 0x28 rows, stride 0x20), no-TZ setup writes at 0xb6bc00–
  0xb6bd84 (`base+0x1028 = 0xf0000`, `SEQ_REG` writes), efuse `lsr #29` at
  0xb6cc24. The generic sm8150 OSM driver and the older `clock-osm.c`
  variant were ruled out by the 5-field DT LUT format.
- Downstream sources: CAF `clk-cpu-osm-660.c` (5-field LUT parse,
  `clk_osm_setup_hw_table`, `clk_osm_do_additional_setup`,
  `clk_osm_recalc_rate`), CAF `cpr3-regulator.c` / `cprh-kbss-regulator.c`
  (corner layout by CPRh version, fuse parameter tables — used for the
  VERSION/CTL/STATUS/corner offsets only), sdm660-mainline CPR3h tracker
  (post-6.12 upstreaming status).
- Pinned mainline: Linux 6.12 `qcom-cpufreq-hw.c` (v1/EPSS offsets),
  `qcom-cpufreq-nvmem.c` (no SDM660 format), `cpr.c` (qcs404 only),
  `sdm660.dtsi`/`sdm636.dtsi`/`sdm630.dtsi` (OPPs deleted, labels inverted),
  `qfprom@780000` cell layout (base config already enables the driver).
- Runtime inheritance: Stage 1 (`M5-cpufreq-thermal.md`) `VERIFIED_DEVICE`
  facts — `qcom-rpmpd` healthy with `CONFIG_PM_OPP`, 11 live thermal
  zones, PM660 VADC live, no cpufreq policies, `0x179c0000` unclaimed.
- New code: patch `0018-soc-qcom-add-sdm636-osm-readonly-diag.patch`
  (group `dvfs-ro`), `tools/boot/dvfs-ro.config`,
  `tools/boot/dts/frag-dvfs-ro.dtsi`, `tools/boot/dvfs-diag.sh`,
  `tools/boot/test_dvfs.py`; kbuild wiring in `integration/profiles.json`,
  `tools/kbuild/profiles.py`, `tools/kbuild/checks.py`
  (`dvfs_readonly` check, config scoping, DT⇔config pairing).

**Honesty note:** the successful `experimental-dvfs-ro` build proves the
driver compiles under the pinned 6.12 + checks pass — it proves nothing
about hardware compatibility. Every hardware statement above that depends
on a mainline-boot register read is labelled `UNKNOWN` until the Stage D
runbook is executed under supervision.
