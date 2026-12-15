# Staged supervised hardware validation runbook (suspend path)

For the designated hardware-QA agent. **This branch authorizes
nothing on hardware** — it prepares the sequence so each stage is a
single reviewed change with a defined abort. Every stage: stock
Android verified via ADB (`Kon_Tiki2`, `sys.boot_completed=1`, build
`13752`) before and after, off-host EDL backup present,
`fastboot boot` only (never flash), explicit timeouts, one diagnostic
change per boot, hang → M2 recovery (Power ~20 s reset → stock →
confirm ADB), image never retried blindly.

Existing stages A–D below restate `docs/milestones/M9-idle-rtc-wakeup.md`
§8 against the current baseline; stages E–F are new and gated.

## Stage 0 — stock baseline capture (no boot of our images)

Stock Android only (STOCK_POWER_MANAGEMENT.md §5):
`dumpsys power` + wakeup_count + debugfs `wakeup_sources` (root),
RPM master/rail stats, `/proc/config.gz`, `dumpsys battery` charge
counter — each before/after a ≥30 min screen-off, cover-closed soak.
Deliverable: the stock numbers every later stage is compared to.
Pins down: does stock actually enter `system-pc` (APSS master sleep
accumulates), and what does it draw doing so?

## Stage A — retention-idle smoke (existing `idle-safe` image)

As M9 §8A: NCM SSH up, `cpuidle/current_driver=psci`, governor
`menu`; `idle-diag.sh 5 12` shows the single retention state
accumulating on all 8 CPUs, no power-collapse/cluster rows,
`wakeup_sources` present, 0 failed units. Also run
`suspend-diag.sh 5 3` and archive the NDJSON — expect
`power.state` to be `null`/absent (fail-closed proof) and note
`suspend_stats` absence. Fail → revert to the M8 battery image,
bisect by removing `idle.config` only.

## Stage B — inputs & RTC, awake (existing `idle-safe` image)

As M9 §8B: `rtc0` = PM660, SPMI IRQ 97 + PON IRQs advancing in
`/proc/interrupts`, Power/Back emit `KEY_POWER`/`KEY_BACK`, cover
emits `SW_LID`. Then the single deliberate write: arm `wakealarm`
≈ +2 min via SSH, idle, confirm alarm IRQ fires and time tracks host;
disarm after. This stage proves the RTC *source* before it is ever
needed as a wake source. Fail (IRQ storm) → disable that node in a
DT variant, re-run stage A only.

## Stage C — energy sanity (existing images)

Per [ENERGY_MEASUREMENT.md](ENERGY_MEASUREMENT.md) steps 1–2:
disconnected awake-idle FG soak ≥30 min + connected busy reference,
labelled charging-biased. Deliverable is data (no pass bound), plus
the stock comparison from stage 0.

## Stage D — deep idle (gated, separate reviewed change)

Only after A–C pass: a new commit integrates the deep variant
(full five-state list per CPU from `idle-bringup`, i.e.
power-collapse `0x40000003` + cluster `0x400000F2/F3/F4`), built and
hashed offline first, then booted supervised. Pass = residency
appears in power-collapse/cluster states, NCM survives, counters
keep advancing, lid/RTC/USB events still processed awake. Fail
(hang, lost NCM, frozen counters) → discard the variant; no
iteration on hardware without a new written hypothesis. Note the
vendor cluster encoding difference (STOCK doc §1): if deep states
misbehave, the prime suspect is the `0x400000F2..F4` vs vendor
shift-4 encoding — a DT-level question, answerable from logs.

## Stage E — suspend capability probe (compile-only gate)

A reviewed change creates the minimal suspend feature described in
SUSPEND_ARCHITECTURE.md §6 (`allow_forbid_config` exception for
`CONFIG_SUSPEND` only, layered on `idle-safe`, still no eMMC/DRM/
wireless/audio). Compile + full offline gate + DTB checks pass
**without booting for suspend**: the only boot authorized at this
stage, if any, proves the image boots awake and stays awake —
`dmesg` shows whether PSCI registered suspend ops (firmware feature
answer), `suspend-diag.sh` shows `power.state` contents and
`suspend_stats` presence, NCM/session untouched because nothing
entered suspend. If firmware answers NOT_SUPPORTED, stop: the
mainline path is `CPU_SUSPEND`-composition territory (stock-like
MSM_PM territory) and needs its own design note before any retry.

## Stage F — first supervised suspend (separate authorization)

Preconditions: stages A–E passed, image hash recorded, recovery
path staffed, device on battery at ≥50%, USB-NCM host ready to log
re-enumeration, RTC alarm armed +2 min *before* entry as the
planned wake (Power key as manual fallback, lid observed not
trusted). Storage-free, display-free `idle-safe` base only.

1. On device over SSH: `suspend-diag.sh` capture (pre-state).
2. Single deliberate write: `mem` to `/sys/power/state`, with a
   host-side timeout watching NCM.
3. Expected on success: NCM drops, device wakes ≤ alarm expiry,
   NCM re-enumerates (or SSH session resumes), `suspend_stats.success`
   =1, `wakeup_count` advanced by our RTC, FG read within 60 s of
   resume, cpufreq reports the boot frequency (OSM resume check,
   SUSPEND_ARCHITECTURE.md §4), 0 failed units.
4. Fail criteria (any): no wake within alarm +60 s, wake but NCM
   dead, `failed_suspend/resume` >0, wrong resume frequency, FG
   stale/frozen → M2 recovery, stage-F image quarantined, no blind
   retry. A hang inside EL3 is the expected worst case and is
   precisely why stages A–E exist.
5. Only on a clean pass: repeat ×5 with lid-close during suspend
   (observe), USB host activity during suspend (observe), then the
   ≥8 h energy protocol. Power-key wake and charger-plug wake are
   separate single-change tests after RTC wake is proven.

## Explicitly not in any stage

- No `CONFIG_PM_AUTOSLEEP`, no lid-triggered suspend, no
  `wakeup-source` additions without a per-source reviewed change.
- No eMMC in a suspend image until the RO-guard vs cache-flush /
  power-off-notify audit (CAPABILITY_MATRIX) is done.
- No E-Ink suspend work until the panel itself is device-verified
  awake (runbook H-stages) — HV ordering is a design deliverable
  first.
- No voltage/frequency/charger-parameter changes at any stage;
  monitor-only drivers stay monitor-only.
