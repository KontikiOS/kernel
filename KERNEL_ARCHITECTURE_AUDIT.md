# KontikiOS — Kernel Architecture Audit

**Repository:** `/home/pestix/code/KontikiOS/kernel`
**Candidate:** `consolidation/final-v2` @ `338cf81` (`338cf81003359de874a48f41924958bc1bd744e1`)
**Worktree / branch:** `/home/pestix/code/KontikiOS/kernel-final-review`, `audit/kernel-final-v2`
**Audit tests commit:** `beebacb`
**Scope:** project-owned kernel patches (`tools/boot/patches/0000..0023`), board/subsystem DTS (`tools/boot/dts`, `sdm636-onyx-kontiki2-*.dts`), config fragments (`tools/boot/*.config`), profiles/policy (`integration/profiles.json`), and their interaction with upstream Linux 6.12.0. Unmodified upstream Linux was not re-audited.
**Production code changed:** none. **Device access:** none.

Evidence labels: `VERIFIED_SOURCE` (code in this tree); `VERIFIED_OFFLINE`
(offline execution/test in this audit); `VERIFIED_DEVICE` (carried from
existing repository records only — none re-run here); `INFERRED` / `UNKNOWN`.

---

## 1. Overall architectural assessment

The architecture is **substantially better than a pile of board hacks**:
board-specific data lives mostly in DTS fragments gated by `#define`
rail macros and profiles; generic drivers use standard Linux subsystems
(regulator, GPIO descriptor, pinctrl, pinctrl-msm, clk, IIO, power_supply,
ASoC, DRM panel/DSI, gpio-keys, leds); storage has an explicit fail-closed
policy with config/DT pairing checks; suspend/active charging/active DVFS are
forbidden by policy and checked on final config; experimental drivers are
isolated in profiles without storage; the build pipeline enforces zero-fuzz
ordered patch hashes and post-build config/DTB/symbol/boot checks.

However, it is **not publication-ready** because:

1. Several **generic mechanisms carry board-specific diagnostics or
   experimental side effects** (`0001` pinctrl diag, `0018` OSM diag,
   `0020/0022` target-specific FT5436 debug hooks, `0021/0023`
   `kontiki,pre-power-gpio-high` in generic `fixed.c`), mostly policy-gated
   out of integrated, but their lifetime/error paths are not uniformly
   upstream-quality (K1–K3, K5, K7).
2. The **safety-critical storage guard** is implemented as an invasive
   cross-cutting patch in MMC core/block with a globally exported guard
   (`mmc_ro_guard`/`mmc_ro_guard_switch_allowed`) rather than a small
   self-contained policy layer; it is credible in source but its behavioral
   adversarial test is not in the offline gate (K4) and has edge-case gaps
   (K5).
3. The **E-Ink driver** has a good fail-closed design for the shipped
   `hv=0` profile, but its HV teardown/rollback state machine still has
   real ordering/short-circuit/error-state defects (K1/K2) that must be
   fixed before any H5 high-voltage run. Documentation/evidence labeling
   around `integrated` vs `experimental-eink` is inconsistent (K9).
4. **Provenance/binding links are weaker than the documentation claims**:
   QA config evidence is not bound to the image/manifest and `=m` bypasses
   policy (Q1/Q2); build gate key does not hash dirty input content and
   shared source cache does not verify tree integrity (B1/B2); boot image
   verification ignores the payload (B4). These are false-PASS/false-cache-
   hit paths, not style issues.

### Overall classification

- Board/generic separation in **DTS/config fragments**: `KEEP` (with minor
  lint/provenance fixes).
- Core policy gating (profiles, final config, DTB/config pairing,
  forbid symbols): `KEEP`; QA parity is broken (`REFACTOR`, Q1/Q2).
- Storage read-only guard: `ACCEPTABLE_TEMPORARY` for the single eMMC
  profile after behavioral testing; `REFACTOR` before SD/CQE/MMC_TEST or
  upstream submission (K4/K5).
- E-Ink link driver shipped `hv=0` path: `ACCEPTABLE_TEMPORARY` only while
  `hv=1` is provably unreachable; HV path `UNSAFE` until K1/K2 fixed.
- Experimental touchscreen/wireless/audio/battery/charger/DVFS/idle
  drivers: `ACCEPTABLE_TEMPORARY` — isolated, no storage, offline only,
  with listed lifecycle/binding/test gaps.
- Build/QA infrastructure: `REFACTOR` (B1–B10, Q1–Q8); architecture of
  CAS/scheduler/gate/QA fails closed in design but has concrete holes.

---

## 2. Kernel subsystem conventions & cross-cutting review

### 2.1 Driver model, resource ownership, probe/remove/shutdown

- **DTS/feature ownership** is expressed in `integration/profiles.json`
  (`owns_nodes`, `symbols`, `forbid_symbols`, `checks`), and enforced after
  compilation by `checks.dtb_generic`, `checks.vmlinux_symbols`,
  `cross_checks`. This is good and tasks exact node/rail ownership.
- **Regulator/GPIO**: `regulator-fixed` rails are consumer-switched (no
  `regulator-always-on`/`boot-on` for `onyx-vsys`, `ts_vcc/ts_vdd`,
  `epd_vddio`, `l4/l8/l11/s5/l6`); LM3630A uses
  `devm_regulator_get_enable_optional` + GPIO descriptor; touchscreen
  uses devm regulators/GPIO; E-Ink uses devm supplies/GPIOs/clocks.
  Shared rails are guarded by single definitions in
  `kontiki2-regulators.dtsi` and `rail-onyx-vsys.dtsi`; `dtinspect` checks
  duplicate GPIO/pin/I2C claims, `dtb_generic` forbids hogs/wakeup-source.
- **Lifecycle gaps**:
  - E-Ink `k2_link_prepare/enable/disable/unprepare/remove/shutdown`:
    ordering/state defects K1/K2; `k2_link_probe` collapses error codes
    (K3). `k2_rails_down` success on V3P3 disable failure leaves state
    stuck.
  - AW88194 has no remove/shutdown mute/power-down (K7).
  - Battery FG probe registers power_supply before obtaining IRQ; devres
    unwinds on failure (safe), but no cleanup issue; binding/design props
    mismatch (K6).
  - SMB2 monitor-only has no suspend/resume/shutdown hooks deliberately;
    monitor mode has no control state, fine; active mode remains compiled
    out/policy forbidden.
  - OSM/DVFS and pinctrl diag debugfs files use `debugfs_create_file`
    (modern full-proxy protects lifetime against removal; unbind waits for
    open files, minor operational hang rather than UAF). `debugfs_create_dir`
    error (`ERR_PTR`) is not checked with `IS_ERR` in OSM driver, but API
    docs say subsequent file creation ignores error dentries and
    `debugfs_remove_recursive` handles ERR_PTR; low risk. Both diagnostics
    are policy-forbidden except dedicated diagnostics (`dvfs-ro` opt-in,
    TLMM diag not in profiles).
- **Deferred probe / error propagation**: mostly standard; E-Ink probe
  collapses GPIO to `-EINVAL` and supplies/clocks to `-EPROBE_DEFER` (K3);
  touchscreen diagnostic optional regulator lookup treats all errors as
  absent (diagnostic only); SMB2/FG/others use `dev_err_probe` mostly.
- **Concurrency/races**:
  - E-Ink `ctx->lock` guards rails/bridge state; delayed work
    `cancel_delayed_work_sync` (which disables work, drains) is used in
    teardown; `k2_hv_timeout` takes lock and rearms on failure. Remaining
    issues are the state/short-circuit/ordering defects (K1/K2), not a
    lock race; `k2_rails_down_retry` under lock is correct.
  - AW88194 `aw->lock` serializes cold start/mute; `loaded` flag not reset
    on failure? On cold_start fail, `loaded` stays false and `err_mute`
    mutes/powers down; retry allowed. No remove hook (K7).
  - Touchscreen `tsdata->client` assigned early in patch 0020 fixes the
    known pre-iovcc NULL deref; diag access is read-only except reset
    toggling in legacy diag (0022) and reset in standard probe.
  - OSM diag `files[]`/debug state written under debugfs seq open; no
    locks across concurrent opens but fields read-only after init except
    nvmem; no shared mutable MMIO writes (read-only driver).
- **MMIO / dangerous access**:
  - OSM diag maps OSM/PLL/CPRh regions and only `readl_relaxed`; no
    writes/clk/regulator/OPP operations; probe performs no MMIO read
    (lazy debugfs). External abort risk on firewalled/powered-off blocks
    is documented and accepted for supervised diagnostic; no ABRT handling.
  - TC358762 writes are limited to I2C bridge table/registers with
    read-back verification; MAX17135 writes are restricted to `ENABLE`
    (0x09) bits 0/1 in `max_enable_bits` (`WARN_ON` on other bits), no
    DVR/PROGRAM/timing writes; shipped profile has no `expected-vcom-dvr`
    and `hv` default false/0444. See K1/K2 for teardown gaps.
  - Storage guard adds MRQ-layer op filtering and allowed EXT_CSD switch
    allowlist; see K4/K5. No raw MMIO.
- **Busy loops/delays/background work**:
  - E-Ink pwr-good poll up to 480 × ~1.1 ms (bounded, timeout fatal),
    `msleep(31)` after sleep release, delays per factory sequence; backstop
    delayed work `system_wq` clamps `hv_max_ms` 100–30000 ms. Good
    boundedness.
  - FT5436 probe 5 × 200 ms retries + reset wait (bounded, ~1 s), diag
    legacy retry timings up to several seconds (diagnostic profile only).
  - Battery FG no polling; IRQ + cached reads. SMB2 status work in monitor
    mode calls `power_supply_changed` only; no loop/retry; active mode
    unchanged but compiled out.
  - OSM diag no background work; debugfs reads only.
  - Build/QA side has async/timeout issues B5–B7/Q4 (not kernel runtime).
- **Vendor workarounds replaceable with standard mechanisms**:
  - `fixed.c` custom `kontiki,pre-power-gpio-high` property for stockseq
    experiment (0021/0023) is board-specific in a generic driver;
    experimental profile only (`ACCEPTABLE_TEMPORARY`, remove before
    upstreaming; standard sequencing likely needs regulator/GPIO provider
    ordering or board-specific `regulator-fixed` init).
  - LM3630A `led-max-microamp` per bank and optional `vdd-supply` patches
    are reasonable generic extensions (could be upstreamed; platform-data
    path doesn't initialize new current fields — only DT on arm64 uses
    them, low-risk KEEP/REFACTOR).
  - `edt-ft5x06` FT5436 specific identify path and extra debug printk in
    probe are board/vendor workarounds in a generic driver; isolated to
    `focaltech,ft5436` compatible/chip data, acceptable temporary for
    bring-up but should be cleaned/upstreamed once ENXIO understood.
  - E-Ink panel driver is a large board-specific DRM panel link driver
    (TC358762 + MAX17135) carrying factory tables/gpios/sequencing; expected
    shape for reverse-engineered panel but should be split into board data
    vs sequencing helpers and not enabled in integrated.
  - AW88194 driver has hard-coded firmware prefix default and vendor blob
    register/DSP loading via firmware files; firmware blobs come from
    device modem partition, not committed; acceptable experimental but
    lifecycle/error handling needs hardening.

---

## 3. Per-subsystem status, assumptions, risk

For each subsystem: **code confirmed**, **tests confirmed**, **device
confirmed**, **unverified assumptions**, and **potential damage/recovery
impact**. Per instruction, no device test was executed in this audit.

### 3.1 Boot / initramfs / USB NCM / SSH
- **Code confirmed (`VERIFIED_SOURCE`):** `mainline-probe.config` +
  `trixie-ram.config`; pinned initramfs hand-off check in
  `build.verify_initramfs`; `ram-init.sh` RAM-only BusyBox init mounts
  proc/sys/configfs, creates NCM gadget (`1d6b:0104`), starts Dropbear
  `start-ssh`, httpd; auto-reboot watchdog 100 s; no storage mounts.
  `watch_ncm_ssh.sh` validates USB port/idVendor/idProduct, optional
  fastboot USB quirk with restore, route overlap checks, NCM interface
  selection; `ssh_reboot_android.sh` reboot+ADB poll.
- **Tests confirmed (`VERIFIED_OFFLINE`):** `test_build_ssh_initramfs.py`,
  `test_build_ram_probe.py`, `test_build_mainline_boot.py`, static syntax
  checks; full tier DTB/initramfs config checks in test suite pass
  (pre-existing tests; new audit tests separate). `test_gpio_lid.py`
  compiles/smokes `lid_probe` via pinned LLVM/qemu-user in full tier.
- **Device confirmed:** carried `VERIFIED_DEVICE` records only (r5 Debian RAM
  systemd, NCM/SSH, 30-min soak); not re-run.
- **Assumptions / UNKNOWN:** pinned private initramfs content beyond
  substring checks not audited; real USB/NCM timing/host NetworkManager
  interactions inferred from scripts; `ram-init.sh` 100 s watchdog not
  independently measured; `ssh_reboot_android.sh` uses `adb -d` (legacy
  helper, QA RealTransport pins `-s`); device serial exposure in QA files
  (Q7).
- **Damage/recovery risk:** boot/initramfs errors can strand a RAM boot
  (reboot watchdog/`reboot -nf` returns to Android via ABL, not flashed);
  no storage writes in init. Build/QA issues (B/Q) could cause wrong image
  or evidence, not directly eMMC damage.

### 3.2 GPIO, pinctrl, Hall sensor, buttons, status LED
- **Code confirmed:** board `tlmm` reserve `<8 4>` (recovery `<0 114>`);
  `frag-lid` standard `gpio-keys` EV_SW/SW_LID on GPIO105 active-low with
  2 mA pull-up, no wakeup/autosleep; `frag-buttons-led` PON pwrkey/resin
  (KEY_POWER/KEY_BACK), PM660L LPG channels 1/2/3 with
  `qcom,power-source = <1>` inferred; `dtb_generic` rejects gpio-hog,
  wakeup-source, duplicate claims, disabled nodes; `dt_inspect` checks
  pin state claims; pinctrl diag 0001 is opt-in/forbidden in profiles.
- **Tests confirmed:** `test_gpio_lid.py`, `test_peripherals.py`,
  `test_dtb.py` negative controls (`wrong_tlmm_mask`, `gpio_double_claim`,
  etc.), static config checks; full tier pre-existing all pass.
- **Device confirmed:** carried M4/M6 `VERIFIED_DEVICE` (TLMM all 110 lines
  read, SW_LID, buttons, LED blue/red visual, green sysfs only, pwrkey).
- **Assumptions / UNKNOWN:** LPG `qcom,power-source` is `INFERRED` from
  same-PMIC board; PON long-press reset behavior `UNKNOWN`; GPIO 8-11
  reservation trusted from factory/first boot; no runtime PM/wakeup.
- **Damage/recovery risk:** wrong pinctrl could disturb reserved BLSP3
  lines or button/LED rails; DTS checks guard reserved mask/claims; no
  high-power rails controlled except LED; low risk.

### 3.3 Frontlight LM3630A
- **Code confirmed:** patches 0002 optional `vdd-supply`
  (`devm_regulator_get_enable_optional`, before HWEN), 0003 per-bank
  `led-max-microamp` (5–28.25 mA range, 12.5 mA DT = reg 0x0a); default
  brightness 0; `frag-frontlight` on I2C6, `vdd-supply = onyx-vsys`
  (no always-on/boot-on), HWEN TLMM76 active-high; `checks.frontlight_safety`
  enforces both banks <=12500 µA, default brightness 0, vdd onyx-vsys,
  HWEN 76, `systemd.restore_state=0` cmdline; `dtb_generic` forbids
  always-on/boot-on/hog.
- **Tests confirmed:** `test_peripherals.py`, `test_dtb.py` negative
  controls overcurrent/lit/boot-on, static config; full tier passes.
- **Device confirmed:** carried `VERIFIED_DEVICE` (`REG_I_A/B=0x0a`, dark
  at boot).
- **Assumptions / UNKNOWN:** fixed 12.5 mA cap is stock-verified; `vdd`
  enable kept on lifetime (regulator ref); platform-data (non-DT) path
  leaves new current fields zero (not used on arm64 DT target; low);
  userspace must use `systemd.restore_state=0` and write brightness;
  no thermal/current measurement by driver.
- **Damage/recovery risk:** over-current/boot-lit risk to frontlight LED
  string if DT/config regresses; checks catch; if `vdd`/HWEN sequencing
  wrong could leave rail on/off unexpectedly; no data loss.

### 3.4 eMMC and locked read-only guard
- **Code confirmed:** patch 0004 adds Kconfig (GUARD/DEFAULT/LOCKED),
  module param locked/0444 `bool_enable_only`, active macro
  `IS_ENABLED(LOCKED) || READ_ONCE`, `mmc_ro_guard_mrq_allowed` at
  `mmc_mrq_prep` (covers normal+CQE), EXT_CSD allowlist in
  `__mmc_switch`, block layer `md->read_only`/`set_disk_ro`, force_ro/boot
  attrs rejected, `MMC_IOC_CMD`/multi/RPMB ioctl blocked, block requests
  non-READ rejected in `mmc_blk_mq_issue_rq`, discard/erase/sanitize/bkops
  blocked, HPI/cache init skipped, discard limits disabled, FUA/WRITE_CACHE
  features cleared; `frag-emmc` HS400 enhanced strobe, vmmc/vqmmc rails,
  no `supports-cqe`; policy requires GUARD/DEFAULT/LOCKED, forbids
  MMC_TEST/CRYPTO/LOOP, DT/config pairing requires `LOCKED=y` if sdhc_1
  okay and forbids MMC built if node off; `emmc_ro.config` disables loop,
  ext4 etc. **Edge/debt:** K4 (behavioral test not in gate), K5 (CQE
  out_err dead check, non-MMC/NULL CMD6, BUS_TEST_W exception).
- **Tests confirmed:** full tier text/DTB/config/symbol tests pass; QEMU
  adversary (`test_emmc_ro_qemu.sh`, `emmc_ro_adversary.c`) exists but is
  NOT invoked by gate (K4); hardware regression for storage-hardened
  image `7a4893e4…` pending per consolidation report.
- **Device confirmed:** carried `VERIFIED_DEVICE` for old combined image
  `2059c73d…` (HS400, RO guard locked); `7a4893e4…` only `VERIFIED_OFFLINE`
  (per docs). Not re-run.
- **Assumptions / UNKNOWN:** whether QEMU adversary still passes for final
  patch; actual eMMC behavior under all vendor CMDs (only CMD44/CMD6
  string-tested offline); SD path not guarded strictly (no SDHC2 profile);
  `EXT_CSD_PART_CONFIG` ACC changes allowed by design; host firmware/ABL
  effects; hardware regression pending.
- **Damage/recovery risk:** **highest data-loss boundary.** A guard bypass
  or missing test could write/erase eMMC (boot/data/partition table);
  recovery via EDL/loader may not restore user data. Current source design
  is fail-closed and policy tightly paired; test gate gap K4 and edge K5
  must close before release. No writes performed by this audit.

### 3.5 Battery fuel gauge (PM660 FG + RRADC)
- **Code confirmed:** patch 0006 monitor-only backport: probe performs no
  register writes, only reads `fg-batt-soc` 0x4000+0x009 and
  `fg-batt-info` 0x4100+offsets via regmap; no `set_property`; no
  charging control; exposes STATUS/TECH/CAPACITY/CURRENT/VOLTAGE/PRESENT/
  TEMP/JEITA thresholds; IRQ soc-delta calls `power_supply_changed`;
  DTS frag battery simple-battery 3150 mAh / 3.3–4.35 V / Li-ion, enables
  `pm660_rradc` and `pm660_fg`; charger disabled; policy `battery` feature
  has `forbid_symbols: [smb2_probe]`, config `BATTERY_QCOM_PM660_FG=y`,
  `QCOM_SPMI_RRADC=y`, `CHARGER_QCOM_SMB2` unset; kbuild has
  `battery_monitor_only` check.
  **Gaps:** K6 (ignores monitored-battery/design props despite binding &
  commit claim); probe reg before IRQ (devres safe); no remove issues.
- **Tests confirmed:** `test_battery.py` text/config/diag syntax + sample
  JSON; DTB tests verify node/charger disabled/battery values; full tier
  passes.
- **Device confirmed:** carried OFFLINE with partial device reading
  evidence (FG reading verified on device; current sign unconfirmed,
  current ~+3.4 mA static, RRADC usbin scale unverified per subsystem
  status). Not re-run.
- **Assumptions / UNKNOWN:** current sign convention/scale, RRADC scale,
  JEITA temperature conversion/registers, capacity mapping; driver treats
  `PRESENT=1` always; `STATUS` derived from current sign could report
  CHARGING/DISCHARGING when charger monitor-only/disabled and current noise
  ±; no thermal shutdown action (read-only).
- **Damage/recovery risk:** read-only monitor cannot damage battery/charger
  if I2C reads only; wrong telemetry could mislead userspace; no writes.
  If future charger active code added, different boundary (currently
  policy-forbidden).

### 3.6 Charging monitor (SMB2 monitor-only)
- **Code confirmed:** patch 0014 makes monitor-only the default unless DT
  `qcom,active-charging-experimental` + build symbol enabled; rejects
  conflicting/uncompiled requests `-EINVAL`; skips `smb2_init_hw`, float
  voltage write, APSD/current-limit status work, watchdog petting; clears
  power_supply `set_property`/`property_is_writeable` in monitor mode;
  health bitmask fix; DTS `frag-charger-monitor` enables
  `pm660_charger` with `qcom,monitor-only` + `monitored-battery`, no
  active property; policy forbids `ACTIVE_EXPERIMENTAL` in every profile,
  allows `CHARGER_QCOM_SMB2` only in `charging-monitor`; checks enforce DT
  monitor-only and pairing; `battery.config` keeps SMB2 unset.
- **Tests confirmed:** `test_charger.py` text/config/DT; `test_dtb.py`
  negative controls charger enable/active/missing monitor-only; full tier
  passes. Runtime "no writes" not testable offline.
- **Device confirmed:** `OFFLINE` only (no hardware run).
- **Assumptions / UNKNOWN:** I2C/SPMI reads of SMB2 status/ICL/APSD
  property (`usb_type`) and RRADC IIO channels; hardware default charging
  state programmed by stock/ABL remains in effect (driver doesn't disable
  charging; monitor-only just observes); active path unverified/blocked;
  QA `no_active_charging` is heuristic only.
- **Damage/recovery risk:** driver source makes no charging control writes
  in monitor path; residual risk if hardware state/PSY read triggers
  side effects or future code regresses gate; active mode policy-forbidden.
  No device run in this audit.

### 3.7 E-Ink: TC358762, MAX17135, DSI, software TCON, waveform
- **Code confirmed:** patches 0015 panel-onyx-k2-link (DSI cmd mode 2 lanes,
  RGB888, software-TCON wire 325×1423 from K2 factory timings, TC358762
  factory table + readback verify, MAX17135 fail-closed sequencing: only
  ENABLE bits 0/1 writes, DVR/timing/product ID/POK/FAULT/ENABLE checks,
  hv bool 0444 default false, DT expected-vcom-dvr required for HV, MD0
  only after rails-up, rails-off confirmed by ENABLE readback, delayed
  backstop clamp 100–30000 ms, 0016 opt-in GRB swap, 0017 DSI post_disable
  only if pre_enable powered link); `frag-eink` single panel/bridge/pmic
  nodes, shared rail macro gating; `frag-eink-probe` bus-only; checks
  `eink_fail_closed`/`eink_probe_bus_only` enforce no expected-vcom, no
  GRB, factory GPIOs/addresses, no always-on, DSI rail floors (`s5` 1.328 V,
  `l1` 0.88 V), pm660_l6 present, no panel/MDSS in probe; policy forbids
  DRM outside `eink`; profiles no storage.
  **Defects:** K1 (short-circuit/V3P3 disable success), K2 (teardown
  ordering/remove/shutdown), K3 (probe error mapping); existing
  `EINK_ELECTRICAL_SAFETY_AUDIT.md` already lists many HV risks
  (ES-8..20); shipped `hv=0` avoids HV writes/MD0.
- **Tests confirmed:** `test_eink.py` host SEPDC/WBF parser/renderer
  cross-checks (synthetic + factory constants), patch text invariant tests;
  `test_dtb.py` DTB fail-closed + negative controls; `test_build_cache`
  tree scoping; full tier passes. No compile/run of panel driver with
  HV/DVR on hardware.
- **Device confirmed:** none for this stack (`OFFLINE` only; never run on
  device per docs). Not run here.
- **Assumptions / UNKNOWN:** actual VCOM DVR value (H2 hardware read
  required), TC358762 wire byte order (GRB vs RGB low-voltage check),
  DSI pixel clock/htotal/refresh placeholder, MAX17135 temperature register
  width/side effects (audit ES-14), high-voltage rail physical source
  (IN/VDD unknown, ES-9), timing/thermal/DC policies in userspace SEPDC,
  panel waveform correctness on hardware, H5 needs dedicated authorization.
- **Damage/recovery risk:** **potentially severe to panel/MAX17135**
  (over-voltage, DC imbalance, ghosting/panel damage) if HV armed wrongly
  or teardown leaves HV on; shipped profile disarmed and driver checks
  strict, but K1/K2 mean future H5 is **UNSAFE** until fixed. No device
  test by design. Display absent from integrated.

### 3.8 Touchscreen (FT5436), consolidated final-v2 only
- **Code confirmed:** patch 0005 adds `focaltech,ft5436` chip data and
  stock identify path; 0019 corrects chip-id regs to 0xA3/0x9F, table
  {0x56,0x82,0x87}/{0x58,0x22,0x01}/{0x54,0x22,0x02}, firmware ver 0xA6,
  removes 0x55AA boot-id write from normal identify; 0020 enhanced diag
  (`kontiki,ft5436-diag`): timestamped TLMM 61/62/66/67 raw snapshots,
  regulator framework/software state, QUP I2C status/clock reads after NACK
  with pm_runtime resume+put; 0021/0023 stockseq experiment (fixed regs
  pre-power gpio high + reset released before rails) isolated to
  stockseq profiles; 0022 legacy reset-timing diagnostic; profiles
  `experimental-touchscreen`/`diag-*` require `touchscreen`/legacy groups,
  no storage; policy forbids all experimental in integrated; `touchscreen`
  config enables I2C/QUP/input/edt-ft5x06, no BLOCK/MMC/DRM/etc; DTS
  `frag-touchscreen`: I2C4 100 kHz, 12 mA pull-up (stock), SW GPIO61/62
  rails from pm660l_l3 3.0V/pm660_l11 1.8V, reset 66 active-low, IRQ67
  edge falling, no always-on/hog/wakeup, no ft5426 alias; `diag` adds
  parent regulator handles read-only.
- **Tests confirmed:** `test_touchscreen.py` patch text/config/DTS/profile
  isolation; `test_dtb.py` DTB/profile/negative controls; `test_build_cache`
  tree scoping (0005+0019 vs legacy chains; tree contents checked for
  edt_ft5436_dg vs diag); full tier passes pre-existing. **Gap:** K8
  (`test_touchscreen.py` asserts pre-0019 patch 0005 strings like 0x55AA,
  not effective selected code).
- **Device confirmed:** carried `VERIFIED_DEVICE` legacy `3e1f5c94…` booted
  with SSH/NCM and probe `-ENXIO` (-6) every transfer in 4 runs; attempt
  `90f0f832…` lost USB/NCM; NULL deref fixed source-level; root cause
  unresolved; excluded independent/native FT worktrees untouched by
  instruction. Enhanced diag and stockseq profiles offline only.
- **Assumptions / UNKNOWN:** FT5436 stock probe sequence/table/regs not
  validated on device (ENXIO root cause unresolved); axis orientation
  unknown; I2C4 pin timing/rails/power sequencing assumptions; QUP
  diagnostic reads/clock access safety not hardware-verified; stockseq
  generic `fixed.c` property experimental.
- **Damage/recovery risk:** touchscreen driver toggles reset and enables
  `ts_vcc`/`ts_vdd` (3.0 V/1.8 V load switches from shared PMIC rails
  `l3`/`l11`) and drives I2C4; `l11` shared with E-Ink bridge (not in same
  profile), no storage in touchscreen profiles. Fault could cause I2C
  NACK/rail imbalance/lost USB (observed with old image) or electrical
  stress if sequencing wrong (stockseq experiment); no writes to storage.
  Not in integrated.

### 3.9 Wireless / WCN3990 and Bluetooth
- **Code confirmed:** patch 0007 qcom_pd_mapper sdm630/sdm636 domains;
  0008 sdm630.dtsi disabled wifi@18800000 node (WCN3990 SNOC, 12 CE IRQs,
  anoc2 SMMU SIDs 0x1a00/0x1a01, wlan_msa_mem, RPM RF_CLK1_PIN, quirk/no-
  msa-ready); `frag-wireless` enables remoteproc_mss, wifi supplies
  l5a 0.848V/l9a/l6a 1.3V/l19a 3.3V + firmware path `onyx_kontiki2`, BT on
  blsp2_uart1 with vddio l13a, vddxo l9a, vddrf l6a, vddch0 l19a; shared
  `s5`/`l6` with E-Ink DSI gated via macros; wireless.config enables
  IOMMU/remoteproc/GLINK/QRTR/pd-mapper/RMTFS/ath10k_snoc/hci_qca/serdev/
  crypto; explicitly disables SUSPEND/HIBERNATION/PM_SLEEP; no
  SERIAL_MSM_CONSOLE; no storage.
- **Tests confirmed:** `test_wireless_build.py` config/DTS/patch/shell
  syntax; `test_dtb.py` DTB/negative/shared rail tests; full tier passes.
- **Device confirmed:** `OFFLINE` only (no device).
- **Assumptions / UNKNOWN:** firmware files from modem partition must be
  extracted/provided; actual WCN3990/BT bring-up, regulator sequencing
  (pm660_l6 shared with DSI in combined hypothetical), RMTFS, NCM/SSH
  unaffected; no hardware. `qcom,q6v5_mss` etc mainline drivers unverified
  on this board.
- **Damage/recovery risk:** RF/PMIC rail votes (l11? l6/l5/l9/l19/s5) if
  wrong could affect shared rails/power; experimental no storage; firmware
  load failures should fail probe without charging/storage writes. No
  high-voltage/charging control. Device risk unknown.

### 3.10 Audio / ADSP / AW88194
- **Code confirmed:** patches 0009 gcc-sdm660 LPASS/CDSP vote clocks/GDSCs,
  0010 lpass_smmu clock/PD + q6 protection-domain, 0011 q6afe LPASS clock
  set retry with off-on-cleanup (max ~41 attempts/250 ms) + q6asm prepare
  format failure cleanup, 0012 sm8250 `qcom,sdm660-sndcard`,
  SECONDARY_MI2S_RX BCLK 1.536 MHz/S16_LE fixup/shutdown disable, 0013
  AW88194 codec driver (reg/fw/cfg firmware load, PLL/WDT check, mute/power
  down on failure, hw_params rates/formats, set_fmt requires I2S BC_FC,
  16-bit regmap val endian big? reg_format little); `frag-audio` enables
  lpass_smmu/adsp_pil, q6afedai SECONDARY_MI2S_RX sd-lines <1>, q6asmdai
  MM1, I2C4 codec@34 reset GPIO65 active-low, sound card routes, MI2S pins
  GPIO24/25/27 8mA; audio.config enables IOMMU/remoteproc/GLINK/QRTR/
  pd-mapper/APR/FW_LOADER/I2C4/sound/ASoC/qdsp6/sm8250/aw88194, no
  storage/DRM/console.
  **Gap:** K7 (no remove/shutdown mute).
- **Tests confirmed:** `test_audio_build.py` config/DTS/patch/ALSA UCM
  files/shell syntax; `test_dtb.py` DTB/negative tests; full tier passes.
- **Device confirmed:** `OFFLINE` only; no hardware.
- **Assumptions / UNKNOWN:** vendor firmware files `awinic/aw88194_spk_*`
  from modem/device partition; register tables/DSP memory addresses/
  endianness from GlassineOS/vendor; ADSP firmware `adsp.mdt`; MI2S clock/
  divider/format; Q6AFE retry sleeps in DAPM/startup process context
  assumed safe; speaker protection parameters entirely in vendor blobs;
  no mute/remove hook.
- **Damage/recovery risk:** speaker/amp protection relies on vendor
  firmware register/AGC/boost values loaded into hardware; if firmware
  missing, cold start fails muted/powered down; if wrong blobs loaded,
  amplifier speaker protection could be wrong; experimental no storage.
  Retry loop bounded; no regression in integrated (audio feature absent).

### 3.11 DVFS read-only (OSM/CPRh/PLL)
- **Code confirmed:** patch 0018 `CONFIG_KONTIKI2_OSM_DIAG` (DEPENDS
  DEBUG_FS/OF) platform driver maps OSM 0x179c0000/0x4000, pwrcl/perfcl
  PLLs, CPRh apc0/apc1; probe refuses without `qcom,read-only`, refuses
  `qcom,active-scaling-experimental`, parses corner counts (8/7) and DT
  speedbin LUTs; no MMIO read at probe, no writes/clocks/regulators/OPP/
  cpufreq; debugfs read-only files (0444) lazy read whitelisted regs and
  qfprom efuse; `frag-dvfs-ro` includes factory LUTs, qfprom cells, node
  under soc, no CPU operating-points-v2; config `KONTIKI2_OSM_DIAG=y`;
  policy forbids active symbol in every profile and config symbol outside
  dvfs-ro; checks `dvfs_readonly` enforce node/read-only/no active/corner
  counts/no CPU operating-points; active profile BLOCKED refuses build.
- **Tests confirmed:** `test_dvfs.py` checks LUT decoding, speedbin
  extraction, regions, no-write string checks, fail-closed config/profile;
  `test_dtb.py` DTB/negative; full tier passes.
- **Device confirmed:** `OFFLINE` only; hardware readback not run.
- **Assumptions / UNKNOWN:** register offsets/bitfields from downstream
  disassembly, corner/efuse semantics, OSM/PLL clock state before debugfs
  reads (reads may return garbage or external abort if firewalled),
  speedbin efuse value for this unit, ownership of OSM/CPRh/PLL under
  mainline boot. Probe maps regions with devm_ioremap_resource but does not
  read them at probe.
- **Damage/recovery risk:** read-only debugfs reads could cause external
  abort/oops on unauthorized/firewalled MMIO, potentially losing the RAM
  boot/session but not storage (no storage profile); no writes/DVFS
  changes so no frequency/voltage stress. Not in integrated. Supervised
  runbook required.

### 3.12 CPU retention, RTC, suspend restrictions
- **Code confirmed:** `frag-idle-safe` restricts each CPU to exactly one
  retention state (`PERF_CPU_SLEEP_0`/`PWR_CPU_SLEEP_0`,
  `arm,psci-suspend-param=0x40000002`), enables pm660 RTC@6000
  (`qcom,pm8941-rtc`), no wakeup-source/pinctrl/wakeup; `idle.config`
  enables `CPU_IDLE`, `CPU_IDLE_GOV_MENU`, `ARM_PSCI_CPUIDLE`,
  `NO_HZ_IDLE`, `PM_DEBUG`, `RTC_CLASS`, `RTC_DRV_PM8XXX`, disables
  `ARM_PSCI_CPUIDLE_DOMAIN`/SUSPEND/PM_AUTOSLEEP; policy forbids
  `CONFIG_SUSPEND`, `HIBERNATION`, `PM_AUTOSLEEP` in every profile;
  `wireless.config` explicitly unsets PM_SLEEP/SUSPEND; `dtb_generic`
  forbids `wakeup-source`; `checks.idle_retention_only` validates 8 CPUs,
  one state each, name perf/pwr-retention, param 0x40000002, RTC node.
- **Tests confirmed:** `test_idle.py`, `test_suspend.py`, `test_static`
  no profile resolves suspend/hibernation/PM_SLEEP/autosleep; DTB tests;
  full tier passes.
- **Device confirmed:** `OFFLINE` only; retention cpuidle/RTC not hardware
  verified (docs say no suspend implementation).
- **Assumptions / UNKNOWN:** PSCI retention behavior per CPU on
  SDM636/Kon-Tiki 2, RTC driver read/wakeup capability, retention states
  not trapping into firmware; no deep/cluster idle; RTC `device_init_wakeup`
  in driver does not create an active suspend wakeup path because suspend
  is off; system suspend firmware support UNKNOWN.
- **Damage/recovery risk:** low for retention-only (no power collapse);
  wrong idle-state param could cause CPU hang/reset; policy/DTS checks
  restrict to known retention; no storage profile; suspend forbidden so no
  stuck-suspend/wake-loss path. RTC read-only/clock.

---

## 4. Summary of architecture dispositions

| Area | Disposition | Key condition |
|---|---|---|
| DTS board/fragment layering, rail macros, profile policy | `KEEP` | Fix B8 lint mutation; fix doc/test drift |
| kbuild config/DTB/symbol post-build checks | `KEEP` | Complete boot payload + verify (B4), cache/gate (B1–B3) |
| Shared source CAS/scheduler/gate design | `REFACTOR` | Content integrity B2, keys B3/B10, concurrency B5–B7 |
| Storage RO guard implementation | `ACCEPTABLE_TEMPORARY` | Add behavioral gate test (K4), fix edge cases (K5), hardware regression |
| E-Ink shipped hv=0 link | `ACCEPTABLE_TEMPORARY` | Keep hv=1 unreachable; fix K1–K3 before H5 |
| E-Ink HV path (H5) | `UNSAFE` | Do not arm until K1/K2/K3 and ES gates fixed |
| Touchscreen FT5436 experimental | `ACCEPTABLE_TEMPORARY` | Fix K8 test gap; ENXIO unresolved |
| Battery FG monitor-only | `KEEP` read primitive / `REFACTOR` binding props (K6) | no writes preserved |
| SMB2 monitor-only | `KEEP`/`ACCEPTABLE_TEMPORARY` | Active control remains forbidden; QA config checks fixed (Q1/Q2) |
| Wireless/audio/AW88194 experimental | `ACCEPTABLE_TEMPORARY` | Isolated from storage; fix K7; firmware/hardware unverified |
| DVFS read-only diag | `KEEP` read-only design / `ACCEPTABLE_TEMPORARY` | Supervised only; hardware readback unverified |
| Idle retention/RTC/suspend ban | `KEEP` | No suspend; retention-only; hardware unverified |
| QA framework | `REFACTOR` | Q1–Q8 fixes before any real-device reliance |
