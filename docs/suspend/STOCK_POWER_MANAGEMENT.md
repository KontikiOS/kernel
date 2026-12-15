# Stock power management (Kon-Tiki 2, SDM636)

How stock Android 4.4.194 (`13752`) puts the SoC to sleep, reconstructed
from the factory DTB, the stock kernel image and device observations.
This is the reference the mainline design in
[SUSPEND_ARCHITECTURE.md](SUSPEND_ARCHITECTURE.md) is measured against —
nothing here is implemented by the mainline profiles yet.

Evidence labels: **`VERIFIED_SOURCE`** (factory DTB decompile
`kernel/artifacts/analysis/m4/factory.dts`, stock image
`konos-stock-kernel.Image`, disassembly notes in
`docs/hardware/GPIO_MAP.md`, pinned Linux 6.12 tree),
**`VERIFIED_DEVICE`** (observed on the physical reader in hw-discovery),
**`INFERRED`**, **`UNKNOWN`**.

## 1. Idle: vendor `msm_idle` over PSCI + SPM

- Stock `cpuidle` driver is `msm_idle`, governor `qcom`; states per CPU
  are `wfi` / `ret` / `pc` — CPU0 latencies 42/63/376 µs, CPU4 39/60/324 µs
  (**VERIFIED_DEVICE**, hw-discovery `power.md`). In the captured snapshot
  only `pc` counters advanced (`ret` was 0) — core idle only, *not* proof
  of XO shutdown or full SoC suspend.
- The factory DT carries **no** `arm,idle-state` nodes. Instead it has a
  vendor `qcom,lpm-levels` node with `qcom,use-psci`
  (**VERIFIED_SOURCE**, factory.dts). Levels are composed by the vendor
  MSM PM driver from three fields of one PSCI power-state word:

  | Field | Shift | Levels (label: psci-mode) |
  |---|---|---|
  | CPU | 0 | wfi `1`, ret `2`, pc `3` (`qcom,is-reset` on pc) |
  | Cluster (per L2) | 4 | wfi `1`, dynret `2`, ret `3`, pc `4` (`is-reset` on pc) |
  | System | 8 | wfi `0`, pc `3` (`is-reset`, **`qcom,notify-rpm`**) |

  SPM device names in the same nodes: `cci` (system), `l2` (both clusters),
  CPU SPM modes `wfi`/`ret`/`pc` — i.e. entry is sequenced by the SPM-v2
  blocks (`compatible = "qcom,spm-v2"`, SAW2 AVS/vctl registers present for
  both clusters) under firmware, driven by PSCI `CPU_SUSPEND` from the
  kernel (**INFERRED** composition; the encoding itself is
  **VERIFIED_SOURCE**).
- Mapping to mainline names: CPU `ret` = upstream `0x40000002`
  retention, CPU `pc` = `0x40000003` power-collapse. Cluster modes do
  *not* reuse the upstream flat `0x400000F2/F3/F4` encoding verbatim —
  the vendor puts the cluster level in bits 4–7 and the system level in
  bits 8–11 of the same word. Any mainline deep-idle DTS must therefore
  be checked against the firmware's expected encoding, not assumed.

## 2. System suspend: wakelock-driven, MSM_PM

- Stock config enables `CONFIG_SUSPEND`, `CONFIG_PM_AUTOSLEEP`,
  `CONFIG_PM_WAKELOCKS`, `CONFIG_CPU_IDLE` and vendor `CONFIG_MSM_PM`
  (**VERIFIED_DEVICE**). `/sys/power/` exposes `state`, `autosleep`,
  `wakeup_count`, `system_sleep/`, `wake_lock`, `wake_unlock`;
  `mem_sleep` is absent (pre-4.4 PM interface). Most attributes are
  denied to UID 2000, and **no suspend/resume cycle was ever triggered
  during discovery** — successful suspend-to-RAM on this unit is
  **`UNKNOWN`** even for stock, only *capability plumbing* is proven.
- Reconstructed call graph (**INFERRED** steps marked):

  ```
  Android PowerManager releases wakelocks / autosleep timeout
    -> kernel opportunistic suspend (PM_WAKELOCKS + PM_AUTOSLEEP)
    -> freezer, then suspend_devices_and_enter()
       -> driver .suspend_late/.suspend_noirq, incl. onyx_power_hs
          pinctrl sleep states: onyx_gpio_set() touches GPIO_CTL/IO
          for 39 GPIOs during suspend (VERIFIED_SOURCE, disassembly)
       -> MSM_PM arch path: hotplug-off secondary CPUs, compose
          PSCI power_state from lpm-levels (cpu+cluster+system-pc)
       -> PSCI CPU_SUSPEND on the last CPU (TZ/EL3 applies SPM
          sequences; system-pc has notify-rpm -> RPM firmware takes
          the SoC/XO/clock power-domain votes)
    <- wake IRQ (PMIC PON/RTC, latched TLMM/GIC) -> PSCI resume
    <- resume_noirq / resume_early, thaw
  ```

- Whether stock uses PSCI `SYSTEM_SUSPEND` (1.0) at all is
  **`UNKNOWN`**; the `lpm-levels` encoding above is a `CPU_SUSPEND`
  power-state composition, which is the documented CAF MSM_PM pattern
  for SDM660-class parts (**INFERRED**). Do not assume the EL3 firmware
  on Kon-Tiki 2 advertises `SYSTEM_SUSPEND` — that is the first thing
  the staged runbook probes (without entering suspend).

## 3. RPM firmware and sleep votes

- SDM636 uses the RPM (not RPMh) coprocessor over SMD. Factory nodes:
  `qcom,rpm-master-stats@778150` (masters APSS/MPSS/ADSP/CDSP/TZ),
  `qcom,rpm-stats`, `qcom,rpm-rail-stats`, `qcom,rpm-log`
  (**VERIFIED_SOURCE**). These are exactly the counters a future
  validation run can read on stock to *prove* which masters voted for
  sleep and for how long — capture them before/after a stock screen-off
  period (**UNKNOWN** today: never sampled).
- Vendor RPM regulators/clocks take separate active/sleep votes
  (factory regulator nodes carry vendor mode properties; mainline
  `qcom_rpm-regulator` exposes no sleep-voltage API — see the
  mainline doc). Which rails the RPM itself keeps in `system-pc`
  (beyond the always-on set in `docs/integration/POWER_RAILS.md`:
  `vph_pwr`, `pm660_s4`, `pm660_l10`, `pm660_l13`) is **`UNKNOWN`**
  offline.

## 4. What stays awake in stock sleep

Known from DT always-on flags and device enumeration (**VERIFIED_SOURCE**):
the PMICs themselves (PM660 RTC+PON, FG, SMB2 charger hardware),
`onyx-hall` (`power/wakeup=enabled` in sysfs, **VERIFIED_DEVICE**),
the RPM coprocessor, and the always-on rails above. The 32 kHz
`sleep_clk` domain feeds the RTC. Everything else (APSS, MDSS DSI
clocks, USB PHY, eMMC clocks, ADSP/modem loads) is expected to be
gated in `system-pc` — **`INFERRED`**, measurable only via the RPM
master/rail stats capture below.

## 5. Stock data still needed (for the hardware-QA agent)

Nothing here requires new hardware access beyond stock Android itself:

1. `dumpsys power` + `/sys/power/wakeup_count` and per-source
   `debugfs/wakeup_sources` (root shell) before/after a timed
   screen-off soak, with cover closed.
2. RPM stats: `rpm-master-stats` and `rpm-rail-stats` debugfs/sysfs
   nodes (names per the 4.4 vendor driver) sampled at the same two
   points — proves XO/power-domain collapse actually happens in stock.
3. `/proc/config.gz` (or the exact `CONFIG_MSM_PM*` family) to settle
   the `CPU_SUSPEND` vs `SYSTEM_SUSPEND` question in §2.
4. `dumpsys battery` charge counter delta over the same soak
   (stock FG exposes `charge counter` in µAh — hw-discovery already
   recorded 2,161,643 µAh at 72%) as the stock energy baseline.
5. Which input device wakes the panel from a covered, screen-off
   device (hall vs power key vs RTC alarm) — one deliberate test each.
