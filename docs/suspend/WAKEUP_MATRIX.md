# Wakeup source matrix

Every candidate wake source for a future suspend stage: the physical
path, what mainline 6.12 actually does with it, stock evidence, and
the exact experiment that promotes it from UNKNOWN. Status today:
**no source is verified to wake the AP from system suspend** — with
`CONFIG_SUSPEND` off everywhere (policy), none can be.

| # | Source | Path / IRQ | 6.12 driver behaviour | Stock evidence | Status | Promoting experiment |
|---|---|---|---|---|---|---|
| 1 | Power key | PM660 PON `kpdpwr`, SPMI `<0 8 0>`, code `0x74` | `pm8941-pwrkey`: `device_init_wakeup(1)`, suspend/resume handlers gate on `device_may_wakeup()` | factory `qcom,pon_1`; `qpnp_pon` enumerated (VERIFIED_DEVICE, stock) | **UNKNOWN** (wake) | stage F: suspend with all other sources masked → Power press wakes |
| 2 | Back key | PM660 PON `resin`, SPMI `<0 8 1>`, code `0x9e` | same driver as #1 | factory `qcom,pon_2`; M6 key events (VERIFIED_DEVICE) | **UNKNOWN** (wake) | stage F, same as #1 (usually leaves as non-wake) |
| 3 | Hall cover (SW_LID) | TLMM GPIO105 active-low, GIC IRQ 41 | `gpio-keys` wakeirq path exists **only with `wakeup-source`** — forbidden in DTB today | 30-min transition soak (VERIFIED_DEVICE, M4); stock `onyx-hall` `power/wakeup=enabled` | **UNKNOWN** (wake) | stage F observe-only first (does lid IRQ latch during suspend?), then a reviewed `wakeup-source` change |
| 4 | RTC alarm | PM660 RTC alarm, SPMI IRQ 97 (`rtc@6000`/`alarm@6100`) | `rtc-pm8xxx`: `device_init_wakeup(1)` at probe, `set_alarm` writes alarm regs | factory `qcom,qpnp-rtc`, alarm-pwrup off (VERIFIED_SOURCE) | **UNKNOWN** (end-to-end) | stage B awake: arm +2 min, confirm IRQ + time; stage F: alarm wakes suspended AP — safest first wake source |
| 5 | Touchscreen | FT5436 IRQ TLMM67, I2C4 `0x08` | `edt-ft5x06` suspend early-returns when `device_may_wakeup`; **no `enable_irq_wake`** in 6.12 | stock `fts_ts` enumerated (VERIFIED_DEVICE) | **BLOCKED** (probe FAIL ENXIO precedes everything) | fix probe on device first; wake patch (`enable_irq_wake` under `wakeup-source`) is a separate reviewed change |
| 6 | USB attach / session resume | DWC3 (`usb@c2f8800` class), QUSB2 HS PHY | DWC3 core: `sys_wakeup = device_may_wakeup(sysdev)`; system-sleep ops power the PHY down | NCM/SSH verified awake (VERIFIED_DEVICE, all profiles) | **UNKNOWN** | stage F: host holds NCM session → suspend → host ping/attach wakes or at least re-enumerates cleanly on resume |
| 7 | Charger plug | PM660 SMB2 USB-plug IRQ (SPMI) | SMB2 driver marks plug IRQ wake-capable; **monitor-only patch adds no PM ops** | stock `dumpsys battery` USB-powered (VERIFIED_DEVICE); factory `onyx,hold-wakeup-in-charging` property exists, semantics **UNKNOWN** | **UNKNOWN** | stage F+: plug/unplug while suspended; do not design charging-while-suspended policy until observed |
| 8 | Wi-Fi wake (WoWLAN) | WCN3990 via modem remoteproc | ath10k_snoc HIF suspend exists; WoWLAN needs firmware + config | stock Wi-Fi exists; nothing observed about its sleep wake | **UNKNOWN**, excluded initially | only after wireless profile is device-verified awake |
| 9 | BT wake | WCN3990 HCI over BLSP2 UART1 | `hci_qca` has suspend/wake-ACK suppression logic | — | **UNKNOWN**, excluded initially | same as #8 |
| 10 | Volume-up | PM660L GPIO7 (`KEY_VOLUMEUP` in factory DT) | gpio-keys path exists | physical button **not confirmed** on Kon-Tiki 2 | **UNKNOWN** (existence) | QA agent confirms/disconfirms the button on stock; not in any DT today |

## Notes

- Sources 1, 2, 4 already call `device_init_wakeup()` from their
  drivers, so they publish wakeup capability in sysfs *without* any
  `wakeup-source` DT property — the current no-`wakeup-source` DTB
  policy does not hide them from `suspend-diag.sh` output.
- Source 3 is the trap: stock Android wakes on cover events, and the
  natural mainline implementation (`wakeup-source` on the lid node +
  `CONFIG_PM_AUTOSLEEP`) is **policy-forbidden** — the lid must never
  be able to put the device to sleep automatically
  (`CONFIG_PM_AUTOSLEEP` ban exists precisely for this). Lid-as-wake
  is a stage-F decision with a reviewed DT change, not a default.
- Source 6 interplay: with `CONFIG_SUSPEND` off, DWC3 runtime suspend
  already gates on `sys_wakeup` — NCM drops/reconnects observed
  during awake idle stages are runtime-PM behaviour, not system
  suspend, and must be logged as such in stage A results.
