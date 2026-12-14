#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only M9 idle/RTC/wakeup monitor. Emits one NDJSON line per
# sample with cumulative cpuidle residency counters (compute deltas
# host-side), kernel wakeup_sources, RTC state and input wakeup
# flags. Never writes sysfs (in particular never arms an RTC alarm).
#   idle-diag.sh [interval_s] [samples]   (default: 5s x 12)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-12}

readf() { cat "$1" 2>/dev/null || echo null; }
ns() { tr -d '\n' < "$1" 2>/dev/null || echo null; }

sample() {
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "t=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)")
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)"
  # cpuidle driver/governor (cpu0 is representative)
  printf ',"cpuidle_driver":"%s","cpuidle_governor":"%s"' \
    "$(readf /sys/devices/system/cpu/cpuidle/current_driver)" \
    "$(readf /sys/devices/system/cpu/cpuidle/current_governor_ro)"
  # Per-CPU idle-state cumulative counters: name -> [time_us, usage]
  printf ',"cpu_idle":{'
  firstcpu=1
  for c in /sys/devices/system/cpu/cpu[0-9]*; do
    [ -d "$c/cpuidle" ] || continue
    [ $firstcpu = 1 ] && firstcpu=0 || printf ','
    printf '"%s":{' "$(basename "$c")"
    firstst=1
    for s in "$c"/cpuidle/state*; do
      [ -d "$s" ] || continue
      [ $firstst = 1 ] && firstst=0 || printf ','
      printf '"%s":[%s,%s]' "$(readf "$s/name")" \
        "$(ns "$s/time")" "$(ns "$s/usage")"
    done
    printf '}'
  done
  printf '}'
  # Wakeup accounting (CONFIG_PM_DEBUG); may be root-only.
  printf ',"wakeup_sources":{'
  firstws=1
  if [ -r /sys/kernel/debug/wakeup_sources ]; then
    while read -r name activecnt lastchg totaltime maxdur mayberelax; do
      [ -n "${name:-}" ] || continue
      case "$name" in name) continue ;; esac
      [ $firstws = 1 ] && firstws=0 || printf ','
      printf '"%s":{"active_count":%s,"total_time_ms":%s}' \
        "$name" "${activecnt:-0}" "${totaltime:-0}"
    done < /sys/kernel/debug/wakeup_sources
  fi
  printf '}'
  # RTC state (read-only; wakealarm/alarm_time reported, never set)
  printf ',"rtc":{'
  firstrtc=1
  for r in /sys/class/rtc/rtc*; do
    [ -d "$r" ] || continue
    [ $firstrtc = 1 ] && firstrtc=0 || printf ','
    printf '"%s":{"name":"%s","time":"%s","date":"%s","since_epoch":%s,"wakealarm":"%s","alarm_time":"%s"}' \
      "$(basename "$r")" "$(readf "$r/name")" "$(readf "$r/time")" \
      "$(readf "$r/date")" "$(ns "$r/since_epoch")" \
      "$(readf "$r/wakealarm")" "$(readf "$r/alarm_time")"
  done
  printf '}'
  # Input devices with wakeup capability published in sysfs
  printf ',"input_wakeup":{'
  firstin=1
  for d in /sys/class/input/input*; do
    [ -d "$d/device/power" ] || continue
    wk=$(readf "$d/device/power/wakeup")
    [ "$wk" = enabled ] || continue
    [ $firstin = 1 ] && firstin=0 || printf ','
    printf '"%s":{"name":"%s","wakeup":"%s"}' "$(basename "$d")" \
      "$(readf "$d/device/name")" "$wk"
  done
  printf '}'
  # Battery summary for energy correlation (FG psy if present)
  for d in /sys/class/power_supply/*; do
    [ -f "$d/type" ] || continue
    [ "$(readf "$d/type")" = Battery ] || continue
    printf ',"battery":{"capacity":%s,"voltage_now":%s,"current_now":%s,"charge_now":%s,"status":"%s"}' \
      "$(ns "$d/capacity")" "$(ns "$d/voltage_now")" \
      "$(ns "$d/current_now")" "$(ns "$d/charge_now")" "$(readf "$d/status")"
  done
  printf '}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  [ "$i" -lt "$SAMPLES" ] && sleep "$INTERVAL"
done
