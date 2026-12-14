# Profiles

Defined in [`integration/profiles.json`](../../integration/profiles.json); inspect with
`python3 tools/kbuild/kbuild.py profiles -v`. A profile is a list of **features**; features
carry their config fragments, patch groups, DT fragments, kernel command-line tokens,
dependencies and checks. Dependencies are resolved automatically (`requires`), and
`debian-ram` (`trixie-ram.config`) is implicit in every profile, which is what makes a build
without the Debian prerequisites impossible.

| Profile | Contains | Status | Notes |
|---|---|---|---|
| `recovery` | Linux 6.12, Debian RAM root, USB NCM/SSH, TLMM `<0 114>` | `VERIFIED_DEVICE` | the control; no opp-thermal, no lid |
| `base` | recovery + `<8 4>`, SW_LID, RPM power domains, thermal, VADC | `VERIFIED_DEVICE` | M4 + M5 |
| `peripherals` | base + LM3630A (12.5 mA, dark at boot), Power/Back keys, PM660L LPG LED | `VERIFIED_DEVICE` | M6; first build with SW_LID in the same image |
| `storage-ro` | base + eMMC HS400, `MMC_RO_GUARD_LOCKED` | `VERIFIED_DEVICE` | M5 storage |
| `integrated` | peripherals + eMMC | `COMPONENTS_VERIFIED` | **first combined image**; run the runbook before calling it verified |
| `experimental-touchscreen` | peripherals + FT5436 | `EXPERIMENTAL` | probe fix is offline only |
| `experimental-battery` | peripherals + monitor-only fuel gauge + RRADC | `EXPERIMENTAL` | no charger driver |
| `experimental-wireless` | peripherals + WCN3990 Wi-Fi/BT | `EXPERIMENTAL` | needs modem firmware |
| `experimental-audio` | peripherals + ADSP + AW88194 | `EXPERIMENTAL` | needs ADSP firmware |
| `experimental-eink` | - | `BLOCKED` | refuses to build: no K2 panel/bridge driver or timing exists |
| `charging-monitor` | peripherals + battery + monitor-only SMB2 | `EXPERIMENTAL` | the only profile that may build `CHARGER_QCOM_SMB2`; active control compiled out everywhere |
| `idle-safe` | peripherals + battery + retention-only cpuidle + RTC | `EXPERIMENTAL` | no suspend, no deep idle states, no wakeup-source |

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
