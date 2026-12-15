# KontikiOS — Kernel Safety Audit

**Repository:** `/home/pestix/code/KontikiOS/kernel`
**Candidate:** `consolidation/final-v2` @ `338cf81`
**Worktree / branch:** `/home/pestix/code/KontikiOS/kernel-final-review`, `audit/kernel-final-v2`
**Audit tests commit:** `beebacb`
**Production code changed:** none. **Device access:** none. No ADB, fastboot,
EDL, device SSH, flashing, booting, voltage/current/VCOM/CPU changes.
**FT5436 exclusion:** independent/native worktrees and branches
(`kernel-ft5436-independent`, `kernel-ft5436-native`,
`audit/ft5436-independent`, `fix/ft5436-native`, run7–run17+) were not
modified, integrated, deleted, or executed; only the consolidated final-v2
touchscreen code was audited.

Evidence labels: `VERIFIED_SOURCE`, `VERIFIED_OFFLINE`, `VERIFIED_DEVICE`
(carried from existing records only — none re-verified here), `INFERRED`,
`UNKNOWN`, `BLOCKED`.

---

## 1. Safety boundary overview and verdict

**Verdict: BLOCKED for publication as-is.** The safety model is conceptually
strong — fail-closed read-only eMMC guard, policy-ban on suspend/active
charging/active DVFS, E-Ink HV disarmed by construction, isolated
experimental profiles without storage, explicit QA authorization and
read-only evidence allowlist — but there are confirmed **false-PASS /
false-cache-hit** gaps in the mechanisms relied on to enforce those
boundaries, plus **latent HV teardown defects** in the E-Ink driver:

1. **QA config policy can be satisfied by `=m` and by a config file not
   bound to the authorized image/manifest** (Q1/Q2). The QA `PASS` claim
   about policy compliance is therefore not sound even with an authorized
   image SHA.
2. **Release gate cache key ignores dirty `.sh`/`.txt`/`.c` test input
   content** (B1) and **shared source cache does not verify tree integrity**
   (B2), so `kbuild release` can reuse a stale PASS or build from corrupted
   source.
3. **Boot image post-check ignores kernel/DTB payload** (B4), and build
   cache keys omit environment/packer inputs (B3).
4. **E-Ink `k2_rails_down()` can skip the EN clear after a VCOM_EN error,
   and treats V3P3 disable failure as success/state leak** (K1); teardown
   paths cut bridge supplies / omit MD0-clear ordering on unconfirmed
   rail-off (K2). Shipped `experimental-eink` has `hv=0` and no
   `onyx,expected-vcom-dvr`, so HV is unreachable in published profiles,
   but the HV path is **UNSAFE for the intended H5 run** until fixed.
5. **Storage guard behavioral adversarial test is not in the offline gate**
   (K4) and its hardware regression is pending for the current combined
   image; the safety-critical write-protection boundary is only text-checked
   in the 239-test gate.
6. **QA `BLOCKED` profile (`experimental-dvfs-active`) can be authorized
   with `--supervised-ok`** (Q5); **resume trusts prior serial** (Q3);
   **serial-bearing files are 0644/0755** (Q7).

None of these were exercised on hardware by this audit. `VERIFIED_DEVICE`
claims below are carried from existing repo docs and must not be read as
this audit's validation.

---

## 2. E-Ink HV interlocks (highest electrical risk in tree)

### 2.1 What the code guarantees (VERIFIED_SOURCE)

Shipped profile `experimental-eink` (`frag-eink.dtsi`, patch 0015):
- DT has **no** `onyx,expected-vcom-dvr` and **no** `qcom,cmd-rgb-swap-grb`;
  `checks.eink_fail_closed` enforces absence, factory GPIOs/addresses,
  I2C8 100 kHz, fixed 3.0 V v3p3 (`pm660l_l8`), 3.3 V `epd_vddio`, no
  always-on/boot-on for `epd_vddio`/`onyx-vsys`, s5 floor 1.328 V, l1
  floor 0.88 V, pm660_l6 present.
- `panel-onyx-k2-link.c`: `hv` module_param bool `0444`, default false;
  `expected_dvr = -1` unless DT property valid `<=0xff`.
- Only MAX17135 register ever written in source is `ENABLE` (0x09) bits 0
  (`MAX_EN`) and 1 (`MAX_VCOM_EN`) via `max_enable_bits()` with
  `WARN_ON((set|clear) & ~(MAX_EN|MAX_VCOM_EN))`; no DVR (0x08)/PROGRAM
  (0x0c)/timing (0x10–0x17) writes.
- `k2_link_enable` checks `bridge_up`, with `hv=1` additionally
  `k2_link_check()` (DSI pclk/byte clocks present, enabled, within ±3% of
  mode rate), then `k2_rails_up`; MD0 raised only after `k2_rails_up`
  returns 0. With `hv=0` it does an ENABLE-off precheck, pulses V3P3 3.0 V
  for read-only preflight (`k2_pmic_check`), disables V3P3, never writes
  PMIC, never raises MD0, returns 0 even when preflight fails (expected
  until DVR confirmed).
- `k2_rails_up`: precheck ENABLE read before V3P3 (refuse if bits 0/1 set
  or read error); enable v3p3; `k2_pmic_check` reads/logs all facts and
  requires product ID `'M'`, rev 0, DVR == DT expected, 8 timing bytes
  `{0,10,20,25,0,3,10,20}`, ENABLE bits 0/1 clear, FAULT=0; then write EN,
  poll PWRGOOD up to 480 × ~1–1.1 ms (timeout fatal), write VCOM_EN,
  read back ENABLE bits set and FAULT=0, arm backstop delayed work with
  `hv_max_ms` clamped 100..30000 ms. On any failure calls
  `k2_rails_down_retry()`.
- `k2_rails_down`: clear VCOM_EN then EN, read ENABLE back (off only if
  bits 0/1 clear), sleep 24 ms, disable V3P3 if on, only marks
  `rails_up=false`/`hv_on=false` when ENABLE readback is clear; if not
  confirmed returns -EIO and caller (`k2_rails_down_retry`) rearms retry in
  100 ms. `k2_hv_timeout` forces MD0=0 then rails-down retry.
- `k2_link_disable` clears MD0 before `k2_rails_down`, rearms retry on
  failure and returns error.
- DSI patch 0017 avoids double power-off in `post_disable` if pre_enable
  didn't set `link_powered`; pre_enable error path clears it.

**Shipped `hv=0` safety conclusion:** by source, HV bits cannot be written
(`hv` 0444 false, no DT expected DVR, `k2_link_enable` takes `else` branch
only read/pulse V3P3; no MD0). kbuild `forbid_cmdline` blocks both
`panel_onyx_k2_link.hv`/`panel-onyx-k2-link.hv` tokens in profile extra
cmdline; `checks.boot_image` rejects extra cmdline/signature area and
compares exact cmdline; `k2_rails_down` no-ops when `rails_up` false.
Residual caveat: `hv` could be set if someone modifies MAINLINE_CMDLINE or
boot image (build checks exact cmdline against plan; policy check only
plan extra; B4/CmdLine defense-in-depth). Also inherited hardware state
before kernel boot (warm reset) is not cleared by `hv=0` path; driver reads
ENABLE in `k2_enable_off_precheck` and refuses to enable V3P3 if bits set,
logs; this is good but cannot turn off inherited state if I2C/PMIC logic
rail is already on (ES-6/ES-9 documented).

### 2.2 Confirmed HV-path defects (K1/K2; future H5)

- **K1:** `if (max_enable_bits(ctx,0,MAX_VCOM_EN) || max_enable_bits(ctx,0,MAX_EN))`
  short-circuits EN clear on VCOM error. After ENABLE readback `bits_off`
  true with `regulator_disable(v3p3)` failure, returns 0 and clears
  `rails_up`, leaving `v3p3_on=true` with no further retry; hv=0 path also
  ignores V3P3 disable failure. See findings K1 lines/patch.
- **K2:** `k2_link_unprepare` calls `k2_rails_down` before bridge down
  (MD0 clear lives in `k2_bridge_down`); `k2_link_remove`/`shutdown` do not
  clear MD0 at all before rails-down and call `k2_bridge_down` even when
  `k2_rails_down` failed, contradicting the driver's own rule; no retry
  backstop on remove/shutdown, freed ctx after remove. Existing
  `EINK_ELECTRICAL_SAFETY_AUDIT.md` ES-1/ES-17/ES-19/ES-20 discuss related
  risks; our source check confirms these exact code paths are unfixed.
- Other documented residual risks from independent E-Ink audit remain:
  ES-8 backstop vs INIT frame budget, ES-9 panic/warm reset state,
  ES-10/11 first frame/commit repetition, ES-12 ignored prepare/enable
  errors by DRM panel bridge, ES-14 16-bit temp read as byte may hold SDA,
  ES-17 stop path, ES-20 re-enable while previous off unconfirmed. These
  are `BLOCKED` for H5, not verified on hardware.
- **Code/source-only evidence** (K1/K2 tests fail; no hardware). **Damage
  potential:** sustained VCOM/HV on a panel or wrong power sequencing can
  physically damage E-Ink panel/PMIC; recovery may not be possible if
  panel damage occurs. Keep `hv=1` strictly impossible until H5 gates and
  K1/K2 fixed.

### 2.3 Test evidence for E-Ink

- Host `test_eink.py`: synthetic WBF parser rejections, CRC/table
  checksum, SEPDC render geometry/control template/lut/dc stats, negative
  unknown timing version; patch-text invariants (only ENABLE write, hv
  default off, expected DVR, rail-down readback etc.). These are
  `VERIFIED_OFFLINE` only, not driver execution under kernel/hardware.
- DTB tests: fail-closed profile/negative controls (expected DVR rejected,
  GRB rejected, l1 floor rejected, eink-probe bus-only).
- **No runtime test of `k2_link_enable`/`disable`/`remove` state machine,
  no fault injection, no hardware LV/HV test in this audit.** K1/K2 RED
  tests are static patch checks.

---

## 3. Storage write protection (eMMC data/partition safety)

### 3.1 Confirmed controls (VERIFIED_SOURCE)

- Policy: `storage_requires_config` requires `CONFIG_MMC_RO_GUARD=y`,
  `DEFAULT=y`, `LOCKED=y`; `no_storage_forbids_config` forbids
  `CONFIG_BLOCK`, `CONFIG_MMC` outside storage; `emmc-ro` feature has
  `storage: true`, DT `frag-emmc`, patch group `mmc-ro-guard`,
  `cmdline systemd.gpt_auto=0`; policy forbids `MMC_TEST`, `MMC_CRYPTO`,
  `BLK_DEV_LOOP`, `MODULES`, `DRM`, `FB`, suspend/autosleep, active
  charging/DVFS; `checks.cross_checks` refuses DTB sdhc_1 enabled without
  `MMC_RO_GUARD_LOCKED=y`, refuses MMC built with disabled controller;
  `checks.dtb_checks` `emmc_fail_closed` requires HS400/strobe/vmmc/vqmmc
  and forbids `supports-cqe`/`mmc-hs400-enhanced-strobe-disabled`;
  `checks.boot_image` rejects `mmc_core.ro_guard` cmdline tokens;
  `profiles.Plan.cmdline_extra` policy forbids any token starting
  `mmc_core.ro_guard`.
- Driver patch 0004 (source-level):
  - Locked compile-time active: `IS_ENABLED(CONFIG_MMC_RO_GUARD_LOCKED) ||
    READ_ONCE(mmc_ro_guard)`; in locked builds command line `ro_guard=0`
    cannot disable; param `0444` + `param_ops_bool_enable_only`.
  - `md->read_only` forced true; block features WRITE_CACHE/FUA cleared;
    discard/erase limits disabled; `set_disk_ro` called.
  - `force_ro_store` rejects all writes with -EPERM; `boot_wp` equivalent
    `ro_lock_until_next_power_on` blocked at function entry (patch hunk
    line 296 check in `power_ro_lock_store`); `BLKROSET(0)` blocked by
    `mmc_blk_set_read_only` returning -EPERM; RO open path upstream
    `mmc_blk_open` rejects BLK_OPEN_WRITE when md->read_only.
  - MMC ioctl: `mmc_blk_ioctl_cmd`, `mmc_blk_ioctl_multi_cmd`,
    `mmc_rpmb_ioctl`, `mmc_rpmb_route_frames` reject -EPERM; block MQ
    issue rejects any `req_op != REQ_OP_READ`; `mmc_mrq_prep` rejects
    `MMC_DATA_WRITE` (except `MMC_BUS_TEST_W`) and write/erase/program/
    lock/vendor >=60/CQE CMD44 opcodes; `MMC_SWITCH` mrq check; `__mmc_switch`
    allowlist permits only HS_TIMING/BUS_WIDTH/POWER_CLASS/
    POWER_OFF_NOTIFICATION/CMDQ_MODE_EN/ERASE_GROUP_DEF/PART_CONFIG with
    non-ACC bits unchanged, all other EXT_CSD writes blocked.
  - Card init skips HPI and cache enable writes; `mmc_erase`,
    `mmc_sanitize`, `mmc_run_bkops` return -EPERM; `mmc_blk_mq_issue_rq`
    non-READ ends with IOERR.
  - **Edge gaps K5:** CMD6 mrq check only when `host->card &&
    mmc_card_mmc()`; `MMC_BUS_TEST_W` write allowed; redundant guard at
    `mmc_cqe_start_req` `out_err` (normal path guarded via `mmc_mrq_prep`).
    Not exploitable in current eMMC-only/no-CQE/no-MMC_TEST profile, but
    guard is advertised generic.
- Storage profile `integrated` includes peripherals+eMMC; no experimental
  drivers/config/patches/DT nodes; policy/test says experimental profiles
  never have CONFIG_MMC/BLOCK. `storage-ro` base+eMMC no peripherals.

### 3.2 Test evidence and gaps

- Existing full-tier tests (239 pre-existing all pass): static config/
  profile tests, DTB negative controls (`eMMC_dtb_without_guard_config`,
  `cqe_on_first_bringup`, `emmc_without_feature`), patch text needles
  (`test_mmc_guard_patch_keeps_its_fail_closed_primitives`), symbol/config/
  cmdline checks. These do NOT execute the guard code.
- **K4 (RED test): `test_emmc_ro_qemu.sh` + `emmc_ro_adversary.c` are not
  in `tools/run_offline_tests.py`**; `test_static.py` checks strings only.
  `BUILD_PIPELINE.md` explicitly notes QEMU not installed on integration
  host and harness not re-run for integrated image.
- **Device evidence:** carried `VERIFIED_DEVICE` for old combined image
  `2059c73d…`; current `integrated` image `7a4893e4…` (storage-hardened
  patch 0004 update) is `VERIFIED_OFFLINE` only, hardware regression
  pending (`FINAL_CONSOLIDATION_REPORT.md`, `SUBSYSTEM_STATUS.md:24`).
- **Damage potential:** highest data-loss score: any guard bypass/false
  config check/regression could write/erase eMMC (user data, GPT, boot
  partitions) with limited recoverability (EDL/loader may recover
  firmware, not data). Current source design is fail-closed; must add
  behavioral gate test and complete hardware regression before claiming
  storage safety.

---

## 4. Regulator sharing and rail safety

### 4.1 Shared rails and controls (VERIFIED_SOURCE)

- `kontiki2-regulators.dtsi`: always-present verified rails `s2b`, `l1b`,
  `l7b`, `bob`, `s4a`, `l10a`, `l13a` (l13 boot-on/always-on for LPDDR4/BT
  IO documented; s4/l10 around USB PHY/SoC; `regulator-always-on` on
  these base rails is in central file, while fragments' check forbids
  always-on/boot-on for `onyx-vsys`, `epd_vddio`, `ts_vcc/ts_vdd`, `l3/l11/
  l4/l8/l5/l6/l9/l19/s5`; `dtb_generic` NEVER_ALWAYS_ON checks
  `onyx-vsys`, `ts_vcc`, `ts_vdd`, `epd_vddio`).
- `onyx-vsys`: TLMM40 shared 1.8 V rail, no always-on; consumers frontlight
  LM3630A `vdd-supply` and E-Ink `epd_vddio` `vin-supply`. `epd_vddio` is
  3.3 V switch TLMM35 fed from onyx-vsys; regulator core parent refcount
  enables/disables onyx-vsys. Frontlight driver holds VDD for device
  lifetime via devm enable; E-Ink `k2_link_prepare` enables vddio
  (`epd_vddio`) and disables in `k2_bridge_down`; if both consumers exist
  in same profile? `integrated` has peripherals+frontlight (onyx-vsys) but
  no E-Ink; experimental-eink has peripherals+frontlight **and** E-Ink
  (because eink requires peripherals!) — so both LM3630A and E-Ink
  `epd_vddio` can consume onyx-vsys in `experimental-eink`. Regulator
  refcount shared is intended; but E-Ink `regulator_enable(vddio)` enables
  onyx-vsys parent; frontlight already holds it from boot; `k2_bridge_up`
  if `regulator_enable(vddio)` fails cleans its own vddc/osc/vdd1v8 but not
  parent (core balances). No double-definition (single rail-onyx-vsys
  file). Potential failure: if frontlight probe fails after enabling
  onyx-vsys, devm disables; E-Ink holds own ref later; okay.
- `pm660_l11` 1.8 V shared TOUCH (ts_vdd) and EINK (bridge/MAX17135
  vddi2c), no always-on; `frag-eink` and `frag-touchscreen` each `#define
  KONTIKI2_RAIL_TOUCH`/`EINK`; both fragments in same profile? no shipped
  profile combines touchscreen+eink (except test synthetic combined
  feature test only DTB; policy doesn't enforce mutual exclusion of
  experimental features if someone creates a profile with both). If both,
  same rail single definition, each consumer refcounts; fine.
- `pm660_s5`/`l6` shared WIRELESS and E-Ink DSI; `s5` floor rises to
  1.328 V when `KONTIKI2_RAIL_EINK_DSI` defined, regardless of wireless;
  policy/checks enforce for experimental-eink; combined test verifies
  single definition/raised floor. E-Ink DSI `mdss_dsi0` vdda = l6; wireless
  wifi/bt vddrf/vdd-1.3 = l6; both profiles separate shipped; synthetic
  combined test ensures one l6/s5.
- `pm660l_l8` 3.0 V dedicated E-Ink MAX17135 v3p3 (no wireless use); gated
  `KONTIKI2_RAIL_EINK`; not in eink-probe; `checks.eink_probe_bus_only`
  verifies absent. E-Ink `k2_rails_down` V3P3 disable failure state leak K1.
- `pm660l_l4` eMMC VCC 2.944–2.952 V / l8a eMMC VCCQ 1.75–1.8 V, dedicated
  to storage feature (`KONTIKI2_RAIL_EMMC`); `emmc_fail_closed` checks
  properties; `vmmc/vqmmc` supply pairing; `l4` vdd_l4_l6 parent bob only
  when EMMC macro (vdd_l4_l6-supply defined under EMMC; l6 itself shared
  wireless/eink has vdd_l1_l6 via s5). For storage profile, bob is not
  always-on (only wireless sets bob always-on), but l4 parent vdd_l4_l6 =
  bob; regulator core enables bob when l4 enabled; okay.
- **Policy checks** `dtb_generic` reject any `regulator-always-on`/
  `boot-on` on rails named in NEVER_ALWAYS_ON only; `frontlight_safety`
  checks onyx-vsys; `eink_fail_closed` checks epd_vddio/onyx-vsys;
  `eink_probe_bus_only` checks absent E-Ink rails; DTB tests cover shared
  rails never always-on for listed profiles (including experimental
  wireless/touch/eink/integrated/eink-probe). It does not check all rails
  globally (base rails intentionally always-on). Good.

### 4.2 Safety concerns

- K1 V3P3 disable failure state leak can leave 3.0 V MAX17135 supply on
  indefinitely (not HV itself, but power sequencing/state lie).
- K2 teardown removes bridge supplies (`l11`, `vddio`, `vddc`, osc) while
  HV state unconfirmed on failure; shared `l11` affects touchscreen if
  combined synthetic profiles; shipped separate.
- No hardware evidence for E-Ink/wireless/touchscreen rails; only
  DTB/config/offline. Frontlight/eMMC/GPIO rails carried device evidence.
- `frag-touchscreen` enables `ts_vcc` (TLMM61 from pm660_l3 3.0 V) and
  `ts_vdd` (TLMM62 from pm660_l11 1.8 V) on probe; driver devm action
  disables regulators on unbind/error. No always-on. Touchscreen probe
  failure leaves rails disabled via devres; good.
- Stockseq experiment (0021/0023) drives TLMM61/62 high *before* parent
  PMIC rails enabled via custom `fixed.c` property; could back-feed
  unpowered rail/load switch inputs if pins driven high while parents off
  (hardware behavior UNKNOWN); isolated experimental profiles only, no
  storage. Classify `ACCEPTABLE_TEMPORARY` experiment with hardware
  supervision; document electrical assumption.

---

## 5. Charging, DVFS, suspend prohibitions

### 5.1 Charging (monitor-only)
- **Policy/config:** `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`
  forbidden in every profile; `CONFIG_CHARGER_QCOM_SMB2=y` only allowed in
  `charging-monitor` via `profiles.py`/`checks.config_checks`; `battery`
  feature forbids `smb2_probe` symbol; `charging-monitor` feature requires
  battery, config override SMB2=y with reason, `frag-charger-monitor`
  DT `qcom,monitor-only`, no active property; `cross_checks` refuses
  active DT property and node/config mismatch; `checks.charging_monitor_only`
  enforces DT monitor-only/monitored-battery chemistry.
- **Driver source (0014):** monitor-only default when no active DT
  property; conflict active+monitor or active without compiled symbol
  fails -EINVAL; skips `smb2_init_hw`, float voltage write, status work
  APSD/ICL writes, watchdog petting; sets desc set_property/
  property_is_writeable NULL. All remaining IRQ/work paths read registers
  or call power_supply_changed in monitor mode. `dev_pm_set_wake_irq` for
  usb-plugin remains (wake capability, suspend forbidden).
- **Residual risks:** monitor-only leaves PMIC/charger in hardware default
  state programmed by stock/ABL; driver does not disable charging itself;
  "no writes" runtime proof impossible from QA psy text (QA heuristic only;
  hard gate is config/DT/driver source); active path not tested and
  blocked; if future build enables active symbol/DT, gating depends on
  policy checks (Q1 `=m` gap applies to QA; kbuild checks final y/m).
  `charging-monitor` is `SUPERVISED_EXPERIMENTAL`, not in integrated.
- **Damage/recovery:** wrong charger control could overcharge/heat/
  battery damage; current shipped code path in all profiles has no active
  control writes; monitor-only reads only. `battery`/`charging-monitor`
  QA PASS does not prove runtime register writes (test limitation
  documented).

### 5.2 DVFS read-only / active blocked
- **Policy:** `CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL` forbidden all
  profiles; `experimental-dvfs-active` profile/feature `BLOCKED` and
  `build.lint` refuses blocked; `CONFIG_KONTIKI2_OSM_DIAG` allowed only
  in `dvfs-ro` (profile/checks enforce pairing), active DT property
  refused in driver and DTB checks, CPU `operating-points-v2` rejected
  for dvfs-ro; `dvfs_readonly` check enforces `qcom,read-only`, corner
  counts, no active/cpu OPP.
- **Driver source (0018):** no register writes, no clock/regulator/OPP/
  cpufreq calls (test text + source review), probe refuses without
  read-only, active experimental property refused; all MMIO reads lazy
  debugfs 0444; no writes at probe; qfprom nvmem reads for efuse.
- **Residual risks:** read-only MMIO debugfs reads can trigger external
  abort/system crash if TrustZone/XPU firewalled/powered off (hardware
  behavior unknown; documented); driver maps regions at probe but does
  not read; no hardware readback; active scaling absent/BLOCKED;
  `experimental-dvfs-active` still accepted by QA (Q5) — if an image of
  another build were presented under that profile, QA could authorize
  supervised run; kbuild build refuses.
- **Damage:** no frequency/voltage writes; read MMIO abort could reset/lose
  RAM session, not storage (profile no storage); no thermal/power stress.

### 5.3 Suspend / idle / RTC
- **Policy:** `CONFIG_SUSPEND`, `CONFIG_HIBERNATION`, `CONFIG_PM_AUTOSLEEP`
  forbidden in `profiles.json` policy, checked on final `.config` by
  kbuild and by test `test_no_profile_resolves_with_system_suspend`;
  `wireless.config` explicitly unsets `PM_SLEEP`/`SUSPEND`; all profiles
  resolve PM_SLEEP off (test); no `wakeup-source` allowed by
  `dtb_generic`; `idle-safe` only retention state `0x40000002` per CPU +
  RTC pm8941; no deep/cluster idle; no suspend implementation; active
  charging/DVFS forbidden.
- **QA:** `no_suspend_run` SKIPPED by design; kernel config policy checks
  `CONFIG_SUSPEND` only `== "y"` (Q1 `=m` bypass); `dmesg` no suspend;
  `System suspend` not in plans (step type forbidden by validate_plan).
- **Residual risks:** PSCI SYSTEM_SUSPEND firmware support UNKNOWN; RTC
  driver calls `device_init_wakeup` at probe even without `wakeup-source`
  (capability flag, no active suspend); retention idle hardware behavior
  unverified; `PM_SLEEP` hidden dependency currently off via SUSPEND/
  HIBERNATION off, but policy does not directly list `CONFIG_PM_SLEEP`
  (only test checks resolved fragments; add to forbid list for defense in
  depth maybe low).
- **Damage:** retention-only should not power-collapse CPU/cluster; deep
  states excluded; suspend off prevents stuck-suspend/wake loss; no
  storage in idle-safe; low risk compared to HV/storage.

---

## 6. QA fail-closed semantics, identity, evidence, recovery

### 6.1 What holds (VERIFIED_SOURCE / pre-existing tests)
- Plan schema validation: steps typed allowlist; hardware-energizing/
  storage mutation steps (`flash`, `erase`, `write_storage`, `setrw`,
  `run_command`, `shell`, `hv_frame`, `hv`, `active_charging`, `charging`,
  `dvfs_write`, `set_frequency`, `suspend`, `deep_idle`, `idle_enter`,
  `oem`, `relock`, `set_variable`) rejected; unknown keys/commands refused;
  timeouts/samples/interval bounded; step order canonical; boot requires
  android_baseline before and reboot_android after; singleton steps;
  wait_user IDs allowlisted.
- Real transport: explicit `--authorize-profile` + `--authorize-sha256`
  matching plan, `--supervised-ok` for SUPERVISED_EXPERIMENTAL,
  `expected_serial` required, `FORBIDDEN_AUTO`/unknown classes refused;
  RealTransport only exposes adb identity/getprop allowlist, `fastboot
  boot` (no flash/erase methods), ssh_ready/ssh_run with exact fixed
  command allowlist, reboot Android, host USB id; serial pinned via
  `adb -s`/`fastboot -s`; argv validated for option-like/control chars;
  `ssh_run` checks exact `(key, command)` strings.
- Image binding: expected SHA-256 required for boot; session snapshots
  source image to session dir, hashes copy, boots only snapshot matching
  authorized digest (closes source path TOCTOU); preflight refuses SHA
  mismatch/missing expected/missing serial/identity mismatch/multiple adb
  devices; baseline model exact `Kon_Tiki2`, `sys.boot_completed=1`;
  failed baseline refuses boot; post-reboot recovery verifies expected
  serial, model, boot_completed; mock/real mode mismatch refused; real
  transport requires `_qa_authorized` attestation set only by
  `_make_transport` after `authorize_real`.
- Evidence: fixed read-only commands in `evidence.py` (no writes to sysfs/
  procfs; shell commands only read/print); missing/failed item yields
  None→BLOCKED for checks; empty cmdline/dmesg/systemd_failed/regulators
  blocked; systemd rc marker required; dmesg fatal patterns (Oops/BUG:/
  panic/ro_guard blocked/NULL deref); exact cmdline token/prefix check;
  storage ro_guard=Y and all ro=1; thermal zone count/range; emmc HS400
  successful line; peripherals rails/gpio/input; touchscreen ENXIO FAIL
  and dependents BLOCKED; battery plausibility/RRADC/no active charging
  heuristic; idle retention names/count; wireless wlan0/firmware markers;
  audio remoteproc; eink no HV regulator line; recovery required.
- Resume safety: terminal PASS/FAIL refused; plan fields profile/image/
  expected_sha/expected_serial/steps compared; mock↔real refused; evidence
  files only loaded if recorded SHA256 matches; SSH liveness checked on
  resumed boot; mid-transition states (booting/waiting_ssh/recovering)
  become interrupted and return BLOCKED pending operator; baseline
  re-proven before re-boot.
- Locking: global flock (`$XDG_RUNTIME_DIR` or `/tmp`) + per-out-root
  `.device.lock` acquired non-blocking for whole run; process death
  releases OS locks.
- Overall rollup: FAIL > BLOCKED > WAITING > PASS; empty checks BLOCKED;
  `return_to_android` check requires booted→reboot or fails; abort recovery
  best-effort attempt.

### 6.2 Confirmed gaps (Q1–Q8)
- **Q1 HIGH:** config policy rejects forbidden/no-storage/SMB2 only when
  `== "y"`, allowing `=m` for `CONFIG_MODULES`, `CONFIG_SUSPEND`,
  `CONFIG_HIBERNATION`, `CONFIG_PM_AUTOSLEEP`, `CONFIG_DRM`, `CONFIG_MMC`,
  `CONFIG_BLOCK`, `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL`,
  `CONFIG_CHARGER_QCOM_SMB2`. Reproduced with direct `qa_checks` PASS.
  Fix shared policy predicate matching kbuild `y/m`.
- **Q2 HIGH:** config evidence file read at check time by path; not
  hashed/snapshotted/bound to manifest `outputs['out/.config']` or image;
  feature required driver symbols not checked (existing battery fixture
  omits `CONFIG_BATTERY_QCOM_PM660_FG` and passes; eink config without
  `CONFIG_DRM` passes `eink_config_policy`); reproduced full PASS with
  deliberately mismatched manifest config hash. Fix snapshot+hash config,
  compare manifest config hash/features, require resolved feature symbols.
- **Q3 MEDIUM:** resume reuses prior observed serial without adb identity
  query; SSH host key shared image key not device-unique; resume plan
  comparison omits kernel_config/build_manifest; evidence after resume not
  bound to fresh identity. Fix fresh identity/attestation, include config/
  manifest in plan identity, don't claim identity PASS from stale data.
- **Q4 LOW/MED:** unanswered wait_user (None/EOF) still runs check/reboot,
  report WAITING but device in Android; real resume fails SSH/blocked.
  Decide pause vs terminal contract; tests use mock booted shim hiding it.
- **Q5 MEDIUM:** blocked profile `experimental-dvfs-active` accepted by
  `validate_plan` and `authorize_real` with supervised_ok (not in overlay,
  safety defaults SUPERVISED_EXPERIMENTAL, status not checked). Reproduced
  offline. Refuse blocked/overlay-missing profiles.
- **Q6 LOW:** `ssh_run('unknown', None)` passes allowlist because `allowed`
  omits None commands and `None == None`; reaches `_run` argv with None.
  Require key membership and non-empty string command.
- **Q7 LOW/MED:** plan/session/report/manifest files 0644 and dirs 0755
  contain device serial; privacy rule violated. Use 0700 dirs/0600 files,
  minimize serial exposure in reports.
- **Q8 LOW:** manifest output key matched by `endswith`; manifest optional/
  no profile/schema validation; secondary provenance claim gap.
- **Other residual limitations documented in QA audit:** runtime "SMB2
  monitor-only performed no writes" not provable from psy text; visual
  prompts manual; heuristic parsers; `battery_current_sign` and
  `no_suspend_run` are by-design `SKIPPED` yet overall can be PASS (PASS
  does not mean every SKIPPED item was proven); `RealTransport` never run
  on real hardware; abort recovery uses direct `ssh_reboot_android`
  without post-reboot serial/model recheck and only 30s; interrupt during
  fastboot boot may orphan fastboot child (UNKNOWN); snapshot micro-window
  after hash before fastboot open remains same-user TOCTOU (documented);
  campaign releases global lock between runs and can continue on fail/
  blocked flags (each boot still baseline-gated).

---

## 7. Per-subsystem safety matrix

| Subsystem | Code-confirmed safety | Tests-confirmed | Device-confirmed (carried) | Unverified assumptions | Damage/recovery potential |
|---|---|---|---|---|---|
| Boot/initramfs/USB NCM/SSH | RAM-only BusyBox init, no storage mounts, NCM/SSH, 100s reboot watchdog, pinned initramfs checks | build/shell/static + full tests pre-existing | r5 Debian RAM/NCM/SSH 30 min | private initramfs bytes, host USB timing | low; strand RAM boot recoverable by reboot/ABL |
| GPIO/pinctrl/Hall/buttons/LED | board TLMM mask, gpio-keys SW_LID, PON keys, LPG, no wakeup/hog, DTS checks | DTS/profile/negative tests | M4/M5/M6 carried | LPG power-source inferred, PON long reset unknown | low; reserved pins/buttons |
| Frontlight LM3630A | 12.5 mA cap both banks, dark boot, vdd onyx-vsys not always-on, HWEN76, restore_state=0 | source/DTS/config/negative | M6 carried | platform-data fields zero (DT only), LED thermal | LED string overcurrent risk if checks regress; no data loss |
| eMMC RO guard | locked param/macro, block/ioctl/mrq/switch/erase guards, RAILS, config/DT pairing | text/config/DTB only; QEMU not in gate K4 | old image 2059c73d only; new 7a4893e4 pending | guard behavior across all paths untested offline/hardware | **high data loss** if bypass; recovery limited |
| Battery FG | read-only regmap reads, no set_property/writes, IRQ notify, monitor-only | text/config/DTB + diag sample | FG reading device per docs; sign/RRADC scale unverified | current sign, RRADC scale, JEITA mapping | read-only; misleading telemetry; no battery control writes |
| Charger monitor | monitor-only default, skips init/float/APSD/wdog/setters; active compiled out/forbidden; DT/config checks | text/DTS/config/negative | none (OFFLINE) | hardware default charging state; runtime no-write proof | potential active charging if code/policy regressed (currently forbidden) |
| E-Ink HV/TC358762 | only ENABLE bits 0/1 writes, prechecks/DVR/timing/POK/readback, hv 0444 default off, no DT expectation shipped, MD0 after rails-up, backstop | host SEPDC/WBF, patch text, DTB negative | none (OFFLINE) | DVR, GRB order, pclk/htotal, temp read, HV power source, waveform/DC | **panel/PMIC damage** if HV mis-sequenced; K1/K2 latent unsafe for H5; shipped hv=0 disarmed |
| Touchscreen FT5436 | standard edt-ft5x06 probe/pinctrl/regulators, isolated profiles, stockseq opt-in, diag read-only bus; ENXIO unresolved | patch text/config/DTS/tree scoping; K8 stale test | legacy `3e1f5c94` boot ENXIO -6; enhanced/stockseq offline | stock sequence/table/regs, axis, QUP diag safety | rail/I2C stress; no storage; not integrated |
| Wireless/BT | PD mapper, wifi/BT DT nodes, supplies macro-gated, suspend off, no storage | config/DTS/patch tests | none (OFFLINE) | firmware, RMTFS, shared rails, actual RF | rail/power interactions; no charging/storage; unknown |
| Audio/AW88194 | Q6 DSP/ADSP patches, I2C4/sound/codec config, mute/powerdown on cold-start failure, no storage | config/DTS/patch/ALSA/UCM tests | none (OFFLINE) | vendor firmware blobs, register/DSP tables, clocks, K7 no remove mute | speaker/amp protection relies on vendor blobs; isolated |
| DVFS RO | no writes/clocks/regulators/OPP/cpufreq, probe refuses no read-only/active, lazy debugfs, active blocked/forbidden | patch text/LUT/config/DTB | none (OFFLINE) | register offsets, OSM ownership, firewalled read abort | read MMIO abort/reset; no voltage/freq writes; no storage |
| Idle/RTC/suspend | retention only 0x40000002, RTC read, no wakeup-source, suspend/hibernation/autosleep forbidden all profiles | config/DTS/policy tests | none (OFFLINE) | PSCI retention, RTC behavior, firmware suspend unsupported | low; retention hang possible; no storage/suspend |
| QA framework | typed plans, read-only evidence allowlist, authorization/serial pinning, snapshot/image hash, lock, required baseline/reboot, missing→BLOCKED | 47 pre-existing QA tests + audit Q RED tests | never real hardware | RealTransport argv/ssh/ADB, config provenance, identity on resume, serial privacy | false PASS can lead to unsafe image/hardware run; no direct device writes beyond RAM boot/reboot |

---

## 8. Safety recommendations / go-no-go

**No-go for main publication until:**
1. Q1/Q2 config policy + config↔image/manifest binding fixed and tested;
   QA PASS must not claim config policy from unverified file.
2. B1/B2 gate/cache integrity fixed; full gate must re-run after any
   input content change and shared tree corruption must never be reused.
3. B4 boot payload verification + `kbuild verify` completeness fixed.
4. K4 storage adversarial test integrated into offline gate (or explicit
   QEMU/compiled unit) and hardware regression for `integrated@7a4893e4…`
   recorded (hardware QA exclusive; this audit cannot run it).
5. K1/K2 fixed **or** explicit, enforced policy that `hv=1` and
   `onyx,expected-vcom-dvr` are impossible outside a separately reviewed
   H5 build/session (not merely absent in current DT). Since HV code is
   present in the same driver, strongly prefer fixing K1/K2 before main.
6. Q5 blocked-profile refusal; Q7 serial file permissions; Q3 resume
   identity/config binding before using QA on hardware.
7. K9 evidence labels corrected so no doc claims current combined image
   VERIFIED_DEVICE without image-hash/QA evidence.

**Acceptable after main publication (with documented limitations):**
- K3 error-code/deferred-probe cleanup, K6 battery design properties,
  K7 AW88194 remove/shutdown, K8 touchscreen test cleanup, K5 storage
  guard edge hardenings (provided current eMMC-only/no-CQE/MMC_TEST-off
  configuration remains unchanged and K4 behavioral test passes), B9/B10
  provenance/doc cleanup, QA Q4/Q6/Q8 low-severity state/provenance
  cleanups, new RED tests replaced by GREEN tests as fixes land.
- Experimental wireless/audio/eink/touchscreen/battery/charger/DVFS/idle
  remain excluded from integrated/storage and require supervised
  validation runbooks; their `OFFLINE` status is honest only if never
  promoted without separate hardware evidence.

**Residual risks that cannot be closed offline:** physical HV/VCOM/waveform
behavior, panel/PMIC electrical limits, eMMC guard hardware behavior after
patch 0004, FT5436 ENXIO root cause, battery current/RRADC calibration,
WCN3990/ADSP/AW88194 firmware/clock behavior, PSCI suspend/OSM ownership,
QA real transport interactions, and all `VERIFIED_DEVICE` claims carried
from previous repository records.
