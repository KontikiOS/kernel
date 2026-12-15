# Suspend / resume research

Offline research branch `kernel-suspend-research` (from
`kernel-integration-eink@4b5d590`). **No hardware was used, no suspend
was activated, and no profile gains suspend capability** — the one
code change is fail-closed: `CONFIG_SUSPEND`/`CONFIG_HIBERNATION` are
now policy-forbidden in every profile (previously only
`CONFIG_PM_AUTOSLEEP` was, and `experimental-wireless` quietly
resolved with `CONFIG_SUSPEND=y`).

| Doc | Contents |
|---|---|
| [STOCK_POWER_MANAGEMENT.md](STOCK_POWER_MANAGEMENT.md) | Stock `msm_idle`/SPM/PSCI/RPM behaviour reconstructed from factory DTB + device observations; stock data still to capture |
| [SUSPEND_ARCHITECTURE.md](SUSPEND_ARCHITECTURE.md) | Mainline 6.12 suspend architecture, RPM-SMD sleep votes, the OSM-resume blocker, and the shape of a future minimal profile |
| [CAPABILITY_MATRIX.md](CAPABILITY_MATRIX.md) | Per-subsystem suspend readiness and blockers |
| [WAKEUP_MATRIX.md](WAKEUP_MATRIX.md) | Per-source wake evidence and the experiment that promotes each |
| [ENERGY_MEASUREMENT.md](ENERGY_MEASUREMENT.md) | Measurement protocol given FG/NCM instrument limits |
| [HW_VALIDATION_RUNBOOK.md](HW_VALIDATION_RUNBOOK.md) | Stages 0–F for the hardware-QA agent, each gated on the previous |

On-device diagnostics: `tools/boot/suspend-diag.sh` (read-only
capability snapshot; never writes `/sys/power`, never arms an alarm)
alongside the existing `idle-diag.sh`. Policy tests:
`tools/boot/test_suspend.py`, `tools/kbuild/test_static.py`
(`test_no_profile_resolves_with_system_suspend`).
