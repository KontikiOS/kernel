# Profiles

Defined in [`integration/profiles.json`](../../integration/profiles.json); inspect with
`python3 tools/kbuild/kbuild.py profiles -v`. A profile is a list of **features**; features
carry their config fragments, patch groups, DT fragments, kernel command-line tokens,
dependencies and checks. Dependencies are resolved automatically (`requires`), and
`debian-ram` (`trixie-ram.config`) is implicit in every profile, which is what makes a build
without the Debian prerequisites impossible.

Profile status vocabulary (`integration/profiles.json`):

- `VERIFIED_DEVICE` — that profile's recorded image was booted on the reader and passed its
  hardware checks. It is tied to the recorded image SHA-256 and does **not** transfer to a
  later rebuild.
- `COMPONENTS_VERIFIED` — every component has separate hardware evidence, but the current
  combined image has not passed the combined hardware regression; the current rebuild is
  `VERIFIED_OFFLINE` only (see the runbook and `KERNEL_REMEDIATION_REPORT.md`).
- `EXPERIMENTAL` — offline-only, isolated from storage; hardware validation pending.
- `BLOCKED` — profile refuses to build until the named blocker is resolved.

| Profile | Contains | Status | Notes |
|---|---|---|---|
| `recovery` | Linux 6.12, Debian RAM root, USB NCM/SSH, TLMM `<0 114>` | `VERIFIED_DEVICE` | the control; no opp-thermal, no lid |
| `base` | recovery + `<8 4>`, SW_LID, RPM power domains, thermal, VADC | `VERIFIED_DEVICE` | M4 + M5 |
| `peripherals` | base + LM3630A (12.5 mA, dark at boot), Power/Back keys, PM660L LPG LED | `VERIFIED_DEVICE` | M6; first build with SW_LID in the same image |
| `storage-ro` | base + eMMC HS400, `MMC_RO_GUARD_LOCKED` | `VERIFIED_DEVICE` (historical M5 baseline) | current guard-hardened rebuild is `VERIFIED_OFFLINE` only — hardware regression pending |
| `integrated` | peripherals + eMMC | `COMPONENTS_VERIFIED` | every component is separately hardware-verified; historical combined image `2059c73d…` was `VERIFIED_DEVICE` (QA 2026-12-14, 31-min soak). Current guard-hardened rebuild is `VERIFIED_OFFLINE` only — **hardware regression pending** (integration runbook items 1–15). Old-run caveat: SDHCI `Reset 0x1 never completed` at 0.378 s |
| `experimental-touchscreen` | peripherals + FT5436 | `EXPERIMENTAL` | device probe FAIL (ENXIO); chip-id/pinctrl changes are offline and do not fix it |
| `experimental-battery` | peripherals + monitor-only fuel gauge + RRADC | `EXPERIMENTAL` | no charger driver |
| `experimental-wireless` | peripherals + WCN3990 Wi-Fi/BT | `EXPERIMENTAL` | needs modem firmware |
| `experimental-audio` | peripherals + ADSP + AW88194 | `EXPERIMENTAL` | needs ADSP firmware |
| `experimental-eink` | peripherals + E-Ink link (MSM DSI cmd mode, TC358762, MAX17135 pre-flight) | `EXPERIMENTAL` | HV disarmed by construction (no `onyx,expected-vcom-dvr` in DT); staged runbook in `docs/research/eink-bringup-runbook.md` |
| `eink-probe` | peripherals + stage-0 E-Ink bus diagnostic (I2C8 + bridge/PMIC nodes only) | `EXPERIMENTAL` | no panel, no rails, no GPIO driven; runbook stage H0e before `experimental-eink` |
| `charging-monitor` | peripherals + battery + monitor-only SMB2 | `EXPERIMENTAL` | the only profile that may build `CHARGER_QCOM_SMB2`; active control compiled out everywhere |
| `idle-safe` | peripherals + battery + retention-only cpuidle + RTC | `EXPERIMENTAL` | no suspend, no deep idle states, no wakeup-source |
| `diag-touchscreen` | experimental-touchscreen + read-only power/reset/QUP diagnostic (patch 0020) | `EXPERIMENTAL` | no storage; first profile for the next supervised session |
| `experimental-dvfs-ro` | peripherals + read-only OSM/CPRh/PLL diagnostic | `EXPERIMENTAL` | lazy debugfs reads only; no cpufreq policies, no writes, no storage |
| `experimental-dvfs-active` | - | `BLOCKED` | refuses to build: OSM ownership/CPRh/clocks unproven (M5 Stage 2) |

Experimental profiles extend `peripherals`, not `integrated`: they carry no eMMC, so an
unproven driver can never share an image with storage. Experimental drivers are
**not** in `integrated`: neither their config, their kernel patches nor their DT nodes.

## Charger / idle profiles

`charging-monitor` is the sole exception to the SMB2 ban, and it is
feature-scoped rather than profile-name-scoped: `profiles.py` and
`checks.config_checks` allow `CONFIG_CHARGER_QCOM_SMB2=y` only when the
`charger-monitor` feature is selected, require it there, forbid
`CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL` in every profile, and pair
the DT node with the config (`cross_checks`). The DT carries
`qcom,monitor-only` and never `qcom,active-charging-experimental`
(`checks.charging_monitor_only`, with negative controls). `idle-safe`
similarly encodes its invariant in the compiled DTB: exactly one
retention idle state (PSCI `0x40000002`) per CPU
(`checks.idle_retention_only`).

System suspend is forbidden in **every** profile:
`CONFIG_SUSPEND` and `CONFIG_HIBERNATION` are policy-banned alongside
`CONFIG_PM_AUTOSLEEP` (`profiles.json` `forbid_config`, enforced on the
final `.config`), because PSCI `SYSTEM_SUSPEND` firmware support on
Kon-Tiki 2 is `UNKNOWN` and no wakeup source is verified. This closed
a real hole: `wireless.config` formerly resolved
`experimental-wireless` with `CONFIG_SUSPEND=y`. A future suspend
feature may re-allow `CONFIG_SUSPEND` only via `allow_forbid_config`
and only after the staged gates in `docs/suspend/` pass; see
`docs/suspend/SUSPEND_ARCHITECTURE.md`.

## E-Ink diagnostic profiles

E-Ink bring-up is staged by profile as far as the single panel driver
allows (no driver change was made for staging):

| Stage | Profile | What runs | Power state |
|---|---|---|---|
| H0e | `eink-probe` | bus/DT only: I2C8 + bridge/PMIC nodes, MDSS off, no `CONFIG_DRM` | nothing powered, no GPIO driven |
| H1/H3 | `experimental-eink` | panel probes (GPIOs to safe states, DSI attach); boot-only = H1, one `hv=0` modeset = H3 bridge programming + read-only PMIC pre-flight | bridge rails only during prepare/modeset; HV rails never |
| H5 | — (deliberately not a profile) | first HV frame needs a reviewed DT change adding `onyx,expected-vcom-dvr` (from the H2 hardware read) plus explicit `hv=1` for one supervised boot | MAX17135 HV under `hv_max_ms` backstop |

`CONFIG_DRM` is policy-forbidden in every profile except through the
`eink` feature's `allow_forbid_config` (`profiles.py` +
`checks.config_checks`); `CONFIG_FB` stays forbidden even there.
Neither E-Ink profile is in `integrated` or carries storage.

## DVFS profiles

`experimental-dvfs-ro` is the sole profile allowed to build
`CONFIG_KONTIKI2_OSM_DIAG` (patch 0018, feature `dvfs-ro`), paired with
`frag-dvfs-ro.dtsi` carrying `qcom,read-only`. The driver performs no
register writes and reads hardware only lazily from debugfs; kbuild
enforces the pairing in `profiles.py`/`checks.py` (`dvfs_readonly`
check, plus config scoping mirroring the SMB2 rules) and rejects any
`qcom,active-scaling-experimental` DT property or CPU
`operating-points-v2`. Active scaling is not implemented: the
`dvfs-active` feature/profile is `BLOCKED` and
`CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL` is policy-forbidden in every
profile. See [M5 Stage 2](../milestones/M5-stage2-dvfs.md).
