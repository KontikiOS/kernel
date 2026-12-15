# Branch status (final consolidation)

Written on `integration/final-consolidation`. No branch or worktree was deleted, rebased or pushed.
Freeze point: local tag `final-consolidation-audit-freeze`; no more changes pending architectural audit and Release Engineer history cleanup.
"Integrated" means the content is in this branch (ported as renumbered patches / final-state files, not as git ancestry; hence `git branch --merged` does not show them).

| Branch (head) | Class | What is in this branch | What is not |
|---|---|---|---|
| `gpio-bringup` (7a98ac5) | integrated | base of `develop`, TLMM, lid, RPM PD, thermal, VADC | |
| `peripherals-bringup` (2c16bf9) | integrated | keys, LED, LM3630A | |
| `storage-bringup` (1d6785c) | integrated | eMMC RO guard (patch 0004), `storage-ro` | |
| `develop` (586d616) | integrated (ancestor) | | |
| `touchscreen-bringup` (f9d5fbc) | integrated | driver, DT, profile `experimental-touchscreen` | ENXIO unfixed |
| `battery-bringup` (60b1fce) | integrated | monitor-only FG + RRADC | current sign unconfirmed |
| `charger-bringup` (691d48a) | partially integrated | SMB2 monitor-only (`charging-monitor`) | active charging, forbidden by policy |
| `idle-bringup` (abb77c9) | partially integrated | retention-only cpuidle + RTC (`idle-safe`) | deep idle, wakeup source |
| `wireless-bringup` (bbbc5bb) | integrated | `experimental-wireless` (now with suspend OFF) | firmware validation |
| `audio-bringup` (0a705e2) | integrated | `experimental-audio` | firmware validation |
| `eink-bringup` (20f2041) | partially integrated | K2 link driver, bridge, `eink-probe`, `experimental-eink` | HV (H5) and VCOM DT property deliberately absent |
| `eink-audit` (6b938d1) | integrated | fail-closed HV, post_disable, PMIC pins, l1 floor, WBF/SEPDC (patches 0015-0017) | |
| `dvfs-bringup` (2ef8fd8) | partially integrated | read-only OSM/CPRh diagnostic (0018, `experimental-dvfs-ro`) | active scaling BLOCKED |
| `qa/ft5436-enxio` (b521173) | integrated | chip-id (0019), diag (0020), i2c4 pinctrl, `diag-touchscreen`, analysis docs | |
| `ts-audit` (a786c59, after b8ee16d) | integrated | l11 floor 1.80 V; enhanced NULL-client fix (0020), matching stockseq (0021), isolated legacy l11 and legacy stockseq experiments (0022/0023), regression tests and audit docs | ENXIO remains unknown; new images are offline-only |
| `kernel-suspend-research` (2889a72) | integrated | `CONFIG_SUSPEND`/`HIBERNATION` forbidden, wireless suspend off, `suspend-diag.sh`, `docs/suspend/` | any suspend implementation (research-only) |
| `kernel-qa-framework` (9a7ca5b) | integrated | `tools/qa`, fixtures, tests and profile overlay | |
| `qa/framework-audit` (2a3ea0f) | integrated | false-pass/bypass fixes, tests and first-use runbook; kept `qa_checks.py` rename, fail-closed profile resolution and policy parsing; real serial supplied locally | no real transport run |
| `kernel-storage-audit` (2b0ff2f) | integrated | `aa97863` guard fix (0004), extended QEMU adversary, audit docs | |
| `kernel-integration-next` (6343e1f), `kernel-integration-eink` (4b5d590), `integration/overnight-all` (91ad338) | superseded | ancestors of this branch | keep for history |
| `main`, `origin/*` | untouched | | |
| `kernel-qa`, `kernel-ts-qa`, `kernel-eink-audit`, other worktrees | historical | kept | |

Open items that no branch resolves: FT5436 ENXIO root cause, SDHCI `Reset 0x1 never completed` (D-1), battery current sign (D-5), E-Ink HV (H5), active DVFS, any suspend/deep-idle implementation.
