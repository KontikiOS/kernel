# Energy measurement methodology

How to get believable idle/suspend energy numbers on Kon-Tiki 2 with
the instruments that actually exist, and what each instrument can and
cannot prove. No numeric target is set in advance — the first
deliverable of any run is a baseline dataset, per
`docs/milestones/M9-idle-rtc-wakeup.md` §8C.

## Instruments

| Instrument | What it gives | Limitations |
|---|---|---|
| PM660 FG via `power_supply` (battery profile) | `capacity`, `voltage_now`, `current_now`, temperature, status | **No `charge_now`/`energy_now`** in the monitor-only FG driver (patch 0006 reads firmware-cached values). `current_now` is a PMIC-register read, accuracy vs a meter **UNKNOWN**. Over USB-NCM the FG sees *charging* current — absolute draw is unmeasurable while USB is attached |
| Stock Android `dumpsys battery` | charge counter in µAh, level, voltage, temp | stock-only baseline; charge counter granularity makes <1 h soaks noisy |
| External USB-C power meter / bench supply | true wall/battery-input power, disconnect-capable | the only way to measure *disconnected* idle draw accurately; needs QA-agent hardware |
| `idle-diag.sh` / `suspend-diag.sh` (RAM profiles) | cpuidle residency deltas, wakeup_sources counts, FG snapshot per sample, `suspend_stats` | correlation data, not power itself; residency ≠ savings until states are proven entered |

FG freshness caveat: factory FG properties declare ESR timers of
60 s/60 s (awake/asleep), but the mainline monitor driver does not
poll on a schedule and firmware-cached values may go stale across low
power states — treat `current_now` during/after idle as a timestamped
sample, and always record the sample time and USB state next to it.

## Protocol

1. **Awake-idle baseline (disconnected)**: device on battery, USB
   physically disconnected (NCM down), frontlight dark, radios off
   (no wireless profile), cover state recorded. Log FG
   `capacity`/`voltage_now`/`current_now` every 60 s for ≥30 min
   (`battery-diag.sh`/`idle-diag.sh`), plus `charge_now` if a future
   FG driver exposes it. Slope of capacity/voltage over the soak is
   the awake-idle estimate; repeat once for spread.
2. **Busy reference**: same setup with a defined load (SSH `yes`/build
   over NCM contradicts (1) — do load measurement *connected* and
   label it charging-biased, or use an on-device timed workload with
   output logged to tmpfs). Purpose: separate idle-vs-busy delta, not
   absolute watts.
3. **Stock comparison**: identical soak on stock Android (screen off,
   cover closed), `dumpsys battery` charge-counter delta + RPM
   master-stats deltas (see STOCK_POWER_MANAGEMENT.md §5). This is
   the only stock number comparable to a future mainline suspend
   number.
4. **Suspend measurement (future stage F)**: ≥8 h suspended on
   battery, FG read immediately before suspend entry and immediately
   after resume (accepting the freshness caveat), wall-clock duration
   from RTC (`since_epoch` deltas), and `suspend_stats` +
   wakeup_sources deltas to prove it slept vs thrashed. External
   meter in series is the preferred primary instrument; FG is the
   cross-check.
5. **Confounders to log every run**: USB attached y/n, charger
   plugged y/n, battery % and tempco band at start/end, cover
   open/closed, frontlight state, profile + image SHA-256, kernel
   cmdline, ambient temperature if known.

## Acceptance thinking

No mW figure is a pass/fail gate today. A future suspend stage is
*interesting* when: (a) `suspend_stats.success` advances with zero
`failed_suspend/resume`, (b) disconnected draw over ≥8 h is at least
an order of magnitude below the awake-idle baseline from step 1, and
(c) the device wakes on the intended source (RTC alarm in stage F).
All three together — a long sleep that merely looks long because the
device never actually entered suspend is a known failure mode this
protocol is designed to catch.
