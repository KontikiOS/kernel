# Suspend capability matrix (mainline 6.12 on Kon-Tiki 2)

Per-subsystem readiness for a future system-suspend stage. Evidence:
**VERIFIED_SOURCE** = read in pinned 6.12 tree / factory DTB,
**VERIFIED_DEVICE** = observed on hardware (stock or earlier RAM boots),
**UNKNOWN** = not probed, **BLOCKED** = known missing piece.
Nothing in this table has been exercised through a real suspend cycle.

| Subsystem | 6.12 suspend/resume hooks | Wake path in 6.12 | Evidence | Blocker / needed experiment |
|---|---|---|---|---|
| PSCI `CPU_SUSPEND` (cpuidle) | `cpuidle-psci` flat driver, in baseline (`idle-safe`) | any wake IRQ | retention state DTB-verified OFFLINE; firmware acceptance **UNKNOWN** | M9 stage A/B boot (retention first, deep gated) |
| PSCI `SYSTEM_SUSPEND` | `psci_suspend_ops` iff firmware feature ≠ NOT_SUPPORTED | GIC/TLMM/SPMI latched IRQs | **UNKNOWN** whether EL3 advertises it | read-only feature probe in a diagnostic boot; no suspend entry needed to learn this |
| RPM-SMD rpmpd + clocks | paired active/sleep votes; no PM ops needed (genpd) | n/a (firmware) | **VERIFIED_DEVICE** active-side (Stage 1); sleep-side **UNKNOWN** | sleep-vote readback after first suspend (runbook F) |
| RPM regulators | none; rails stay as enabled | n/a | **VERIFIED_SOURCE** (no sleep-vote API in 6.12 driver) | none for first attempt; per-rail sleep voltage stays UNKNOWN by design |
| GCC/MMCC clocks | clock framework restores rates; `sleep_clk` always on | n/a | **VERIFIED_SOURCE** | OSM/PLL state across SYSTEM_SUSPEND **UNKNOWN** (§4 of architecture doc) |
| CPUfreq/OSM | dt-cpufreq only; no SDM636 OSM provider | n/a | **BLOCKED** (dvfs-bringup Stage 2) | resume-frequency readback is a stage-F pass criterion |
| USB DWC3 + NCM gadget | `dwc3_dev_pm_ops` system-sleep ops; gadget disconnect on suspend | `device_may_wakeup()` → `dwc->sys_wakeup`; connect-wake unproven | **VERIFIED_SOURCE** plumbing; end-to-end **UNKNOWN** | NCM re-enumeration across one supervised suspend (runbook F) |
| eMMC `sdhci-msm` | runtime force-suspend/resume; MMC core cache-flush + power-off-notify | none (not a wake source) | hooks **VERIFIED_SOURCE**; RO-guard interaction **UNKNOWN** | excluded from first suspend image; guard-vs-flush audit before any storage+suspend pairing |
| PM660 FG (0006, monitor-only) | none (no PM ops in patch) | none; SoC-delta IRQ exists, not a wake IRQ | reading **VERIFIED_DEVICE** (partial); sleep polling **UNKNOWN** | wake-on-SoC-delta is a design question, not assumed |
| PM660 SMB2 (0014, monitor-only) | **none, deliberately** (patch comment) | USB-plug IRQ is a wake IRQ in driver | monitor-only OFFLINE; AP-off charging **UNKNOWN** | plug/unplug observation while AP suspended (runbook F, later stage) |
| PM660 RTC (`rtc-pm8xxx`) | alarm reg restore via core; `device_init_wakeup(1)` at probe | alarm IRQ SPMI 97 | **VERIFIED_SOURCE**; delivery **UNKNOWN** | M9 stage B (awake alarm), then stage F wake |
| PON Power/Back (`pm8941-pwrkey`) | suspend/resume gate on `device_may_wakeup()`; init_wakeup(1) | SPMI PON IRQs | key events **VERIFIED_DEVICE** (stock enumeration + M6); suspend wake **UNKNOWN** | stage F Power-wake test |
| Hall SW_LID (GPIO105, gpio-keys) | gpio-keys wakeirq path exists (needs `wakeup-source`) | TLMM105 → GIC | transitions **VERIFIED_DEVICE** (M4 soak); lid wake **UNKNOWN** | forbids `wakeup-source` until stage F proves it; autosleep stays forbidden regardless |
| Touchscreen FT5436 (edt-ft5x06, patch 0005) | suspend: hibernate/power-off; **early-returns if `device_may_wakeup`** | none wired (no `enable_irq_wake`) | probe **FAIL ENXIO** on device (OFFLINE) | blocked twice over: probe bug first, wake patch later |
| Frontlight LM3630A | regulator/LED core handles; brightness 0 at boot | none | **VERIFIED_DEVICE** | must stay dark across suspend (cmdline `restore_state=0` already) |
| WCN3990 Wi-Fi (ath10k_snoc) | HIF suspend/resume ops exist | WoWLAN possible in driver, unconfigured | OFFLINE; modem rproc has **no** suspend hooks | excluded from first suspend image |
| BT (hci_qca) | `qca_suspend/resume` PM ops exist | IBS wake via UART, unproven in suspend | OFFLINE | excluded, same as Wi-Fi |
| ADSP/audio (q6v5) | remoteproc has **no** suspend hooks in 6.12 | none | OFFLINE | excluded from first suspend image |
| E-Ink panel (0015) | **no PM ops**; DRM unprepare path only | `pmic-wakeup` GPIO93 exists in stock wiring, unused mainline | OFFLINE, never booted; HV disarmed | two stages behind AP suspend; HV-down-before-suspend ordering must be designed + reviewed |
| TLMM pinctrl | sleep-state pinconf via `pinctrl-` states; stock drives 39 GPIOs in suspend (`onyx_power_hs`) | latched wake pins need GIC wake config | stock list **VERIFIED_SOURCE**; mainline sleep states mostly absent in our frags | audit per-pin sleep states when a suspend DTS is proposed (GPIO_MAP §onyx_power_hs is the checklist) |

## Reading the matrix

- **Ready to attempt (supervised, stage F)** once the earlier runbook
  stages pass: PSCI idle (retention), RTC, PON keys, hall (observe
  only), DWC3/NCM, FG/charger monitoring, frontlight, rpmpd/clocks.
- **Excluded from the first suspend image by construction**:
  eMMC/storage, E-Ink/DRM, Wi-Fi/BT, audio — each adds a suspend
  surface with zero device evidence today.
- **Hard blockers that no suspend attempt can skip**: PSCI
  `SYSTEM_SUSPEND` firmware support (probe first), OSM resume
  frequency (pass criterion), and at least one proven wake source
  (RTC alarm is the safest candidate: SPMI IRQ, PMIC-resident,
  testable awake in stage B before any suspend exists).
