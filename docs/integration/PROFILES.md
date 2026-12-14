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

Experimental profiles extend `peripherals`, not `integrated`: they carry no eMMC, so an
unproven driver can never share an image with storage. Experimental drivers are
**not** in `integrated`: neither their config, their kernel patches nor their DT nodes.

## Not integrated

`charger-bringup` appeared while integration was running (SMB2 monitor mode plus an experimental
active-charging path). It belongs to another agent, is not merged, and active charging control
stays out of scope. Integrate it later with [ADDING_DRIVERS.md](ADDING_DRIVERS.md); the
`CHARGER_QCOM_SMB2` policy ban would have to be lifted explicitly and justified there.
