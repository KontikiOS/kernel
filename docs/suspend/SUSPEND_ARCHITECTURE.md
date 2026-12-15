# Mainline suspend architecture (Linux 6.12, SDM636)

How system suspend *would* work on Kon-Tiki 2 under mainline 6.12, what
is already true in the tree, what is missing, and the policy that keeps
it off until proven. Companion docs:
[STOCK_POWER_MANAGEMENT.md](STOCK_POWER_MANAGEMENT.md),
[CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md),
[WAKEUP_MATRIX.md](WAKEUP_MATRIX.md),
[HW_VALIDATION_RUNBOOK.md](HW_VALIDATION_RUNBOOK.md).

Policy (enforced, `VERIFIED_OFFLINE`): **`CONFIG_SUSPEND`,
`CONFIG_HIBERNATION` and `CONFIG_PM_AUTOSLEEP` are forbidden in every
profile** (`integration/profiles.json` `forbid_config`, checked on the
final `.config` by `tools/kbuild/checks.py`). A future suspend feature
may re-allow `CONFIG_SUSPEND` only via `allow_forbid_config` (the same
mechanism the eink feature uses for `CONFIG_DRM`) and only after the
runbook gates pass. `wakeup-source` DT properties are likewise
forbidden in every compiled DTB (`checks.dtb_generic`).

## 1. Two different PSCI doors

| | `CPU_SUSPEND` (cpuidle) | `SYSTEM_SUSPEND` (suspend-to-RAM) |
|---|---|---|
| 6.12 driver | `drivers/cpuidle/cpuidle-psci.c` (flat) — **already in baseline** as retention-only (`idle-safe`) | `drivers/firmware/psci/psci.c`: `psci_init_system_suspend()` registers `psci_suspend_ops` **iff** `CONFIG_SUSPEND=y` and `PSCI_FEATURES(SYSTEM_SUSPEND) != NOT_SUPPORTED` |
| DT | `idle-states` in `sdm630.dtsi`: 2 CPU + 3 cluster states/CPU | none needed; `suspend_valid_only_mem`, enters via `cpu_suspend(0, psci_system_suspend)` |
| On Kon-Tiki 2 | retention `0x40000002` compiled and DTB-checked, **never booted** (OFFLINE). Deep params `0x40000003`, `0x400000F2/F3/F4` unreachable by DTS construction | firmware support **UNKNOWN** — probe is one read-only `PSCI_FEATURES` call at boot (`dmesg`: `PSCIv1.0 detected` / suspend ops registration), safe to collect in a future diagnostic boot, never yet done |

Key consequence: simply flipping `CONFIG_SUSPEND=y` in a fragment is
*not* proof of anything — if the firmware answers NOT_SUPPORTED the
kernel registers no suspend ops and `/sys/power/state` stays empty;
if it answers supported, we still don't know whether EL3 handles the
RPM-side collapse that stock achieves with `qcom,notify-rpm`
([STOCK_POWER_MANAGEMENT.md](STOCK_POWER_MANAGEMENT.md) §2). That
unknown is why no suspend profile exists yet.

SPM note: 6.12 has no SDM660 SPM cpuidle driver —
`drivers/cpuidle/cpuidle-qcom-spm.c` matches only the legacy
`qcom,idle-state-spc` (Krait/MSM8960-era). On SDM636 all low-power
state entry is PSCI; the SPM-v2 sequences live in firmware.

## 2. Suspend-to-RAM call graph (mainline, when enabled)

```
[sync] -> freezer (userspace frozen, kernel threads thawed at noirq)
  -> suspend_prepare: pm_notifier_prepare, prepare drivers (D)
  -> suspend_devices_and_enter:
       suspend_noirq (IRQs off contexts: clk/regulator/genpd vote
                      sleep states, DWC3, sdhci-msm force-suspend)
       -> syscore_ops (incl. cpuidle-psci: genpd suspend for OSI)
       -> arch: cpu_suspend -> PSCI SYSTEM_SUSPEND (EL3: SPM + RPM)
       <- wakeup IRQ pending (GIC/TLMM latch, SPMI PON/RTC)
       -> resume_noirq, core resume timings restored
  -> resume_complete: thaw userspace, pm_notifier_post
```

Failures at any prepare/noirq step abort back to full runtime
(`suspend_stats.failed_*` counters — exactly what
`tools/boot/suspend-diag.sh` samples). A hang inside EL3 `SYSTEM_SUSPEND`
is the unrecoverable case: recovery is the M2 path (Power ~20 s hard
reset into stock), which is why the first attempt is a supervised,
storage-free, display-free image with NCM already up (see runbook).

## 3. RPM-SMD: clocks, regulators, power domains

SDM660 uses RPM-SMD (not RPMh/RSC). Mainline pieces, all already in the
baseline via `opp-thermal` (**VERIFIED_DEVICE** Stage 1):

- **rpmpd** (`drivers/pmdomain/qcom/rpmpd.c`, `qcom,sdm660-rpmpd`):
  sends *paired* active+sleep corner votes to the RPM
  (`to_active_sleep()`: sleep corner = active corner unless the domain
  is active-only, then 0). CX/MX/SSC domains for CPU, modem, ADSP.
- **clk-smd-rpm**: same pattern per clock — sleep rate = active rate,
  or 0 for active-only clocks. `sleep_clk` (32.764 kHz fixed-clock in
  `sdm630.dtsi`) is the always-on timing source the RTC keeps.
- **qcom_rpm-regulator**: no suspend/resume ops and **no distinct
  sleep-voltage vote** in 6.12 — during system suspend enabled rails
  simply stay enabled at their active voltage; the RPM firmware
  decides retention. Combined with POWER_RAILS.md always-on rails
  (`vph_pwr`, `pm660_s4`, `pm660_l10`, `pm660_l13`), the guaranteed-
  awake set in sleep is small and known; per-rail sleep voltages are
  **UNKNOWN** and must not be guessed (no voltage changes are in
  scope for this work).
- **genpd/cpuidle domains**: `CONFIG_ARM_PSCI_CPUIDLE_DOMAIN` is off;
  `sdm630.dtsi` uses the flat layout, so cluster states are per-CPU
  cpuidle states whose entry is coordinated by firmware on the last
  CPU in. Enabling the domain driver without re-validating the flat
  DT would double-describe the same states — not done.

## 4. The DVFS blocker specific to resume

Mainline 6.12 has **no SDM636 CPU clock provider**: `sdm660.dtsi`
deletes `operating-points-v2`, cpufreq-hw/eppss offsets don't match the
SDM660 OSM block, and there is no `clk-cpu-osm-660` (dvfs-bringup
Stage 2, `docs/milestones/M5-stage2-dvfs.md` in that branch: read-only
OSM/CPRh diagnostic, active scaling `BLOCKED`). Under stock, TZ
programs the OSM sequencer before the kernel starts. If EL3 resets
OSM/PLL state across `SYSTEM_SUSPEND`, mainline resume would come back
at an uncontrolled frequency with no driver to restore it — a hang or
silent mis-clock risk that **cannot be retired offline**. First-suspend
validation must therefore include a readback of whether the resume
path returns at the boot frequency (runbook stage F), and a future
suspend profile is blocked on that evidence regardless of PSCI.

## 5. Subsystems that must suspend/resume cleanly

Only subsystems already in a profile matter; details and evidence per
row are in [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md). Headlines:

- **USB DWC3/NCM**: full system-sleep ops exist upstream
  (`dwc3_dev_pm_ops`, `SET_SYSTEM_SLEEP_PM_OPS`); `dwc->sys_wakeup`
  follows `device_may_wakeup()`. NCM session across suspend is
  **UNKNOWN** — gadget disconnect/reconnect on resume is expected
  behaviour to be characterized, not assumed away.
- **eMMC (sdhci-msm)**: upstream system sleep = runtime force-suspend
  (clocks off, OPP vote dropped, ICE suspend; DLL config restored on
  resume) and the MMC core flushes the cache, sends
  `POWER_OFF_SHORT`/sleep/deselect, then powers the card off;
  resume is a full `POWER_OFF_LONG` re-init + HS400 retrain. That is
  incompatible with *assuming* the read-only guard is untouched: the
  guard (patch 0004) blocks block-layer writes, but EXT_CSD cache
  flush and power-off-notify are device-control commands issued by
  the core, not writes the guard intercepts. First suspend attempts
  are therefore storage-free profiles, full stop.
- **E-Ink**: the K2 panel driver (patch 0015) has **no PM ops**;
  power-off ordering today is DRM `prepare/unprepare` + `enable/
  disable`, HV backstopped by `hv_max_ms`. A suspend path must prove
  HV rails are down *before* the panel is unprepared and that a
  resume does not re-arm HV without `hv=1` + DVR. The E-Ink image
  itself is still OFFLINE (never booted), so display suspend is two
  gated stages behind AP suspend, not part of the first attempt.
- **FG/charger**: monitor-only drivers have no suspend hooks at all
  (patch 0014 says so explicitly). Whether the PMIC hardware keeps
  charging usefully with the AP asleep is **UNKNOWN**; monitor-only
  reporting resumes whenever the AP does.

## 6. What a future minimal suspend profile would look like

Described now so the review surface is known; **not created** by this
branch because the evidence gates (§1 firmware probe, §4 OSM resume,
wakeup sources) are unmet:

- feature `suspend-diag` layered on `idle-safe` (peripherals+battery,
  no eMMC, no DRM/eink, no wireless/audio remoteprocs),
- `config_overrides`/`allow_forbid_config` exception for
  `CONFIG_SUSPEND=y` **only**, with `CONFIG_PM_AUTOSLEEP` and
  `CONFIG_HIBERNATION` still forbidden, `checks.py` extended with a
  suspend-specific DT/config pairing check in the same change,
- no `wakeup-source` DT additions beyond sources already proven in
  the awake runbook stages,
- built and hashed offline, booted only under runbook stage F.
