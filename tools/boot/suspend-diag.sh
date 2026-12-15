#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only suspend-capability monitor (docs/suspend/). Emits one
# NDJSON line per sample describing what this kernel image *could*
# do at system suspend: /sys/power contents, cumulative suspend_stats,
# devices publishing power/wakeup, wakeup_sources accounting, RTC
# alarm state (reported, never armed), power supplies and the UDC
# gadget state. It never writes sysfs: it does not enter suspend,
# does not touch freeze/timeout knobs and never sets an alarm.
#   suspend-diag.sh [interval_s] [samples]   (default: 5s x 1)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-1}

readf() { cat "$1" 2>/dev/null || echo null; }
ns() { v=$(cat "$1" 2>/dev/null | tr -d '\n'); if [ -n "$v" ]; then printf '%s' "$v"; else echo null; fi; }
jstr() { printf '%s' "$1" | tr '\n\t' '  ' | sed 's/\\/\\\\/g; s/"/\\"/g'; }

sample() {
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "t=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)")
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)"
  # What /sys/power offers in this image. Absent files (no CONFIG_SUSPEND
  # in the profile) read as null, which is the fail-closed expected state.
  printf ',"power":{"state":"%s","mem_sleep":"%s","wakeup_count":%s,"pm_freeze_timeout":%s,"sync_on_suspend":"%s"}' \
    "$(jstr "$(readf /sys/power/state)")" \
    "$(jstr "$(readf /sys/power/mem_sleep)")" \
    "$(ns /sys/power/wakeup_count)" \
    "$(ns /sys/power/pm_freeze_timeout)" \
    "$(jstr "$(readf /sys/power/sync_on_suspend)")"
  # Cumulative suspend attempt accounting (CONFIG_PM_SLEEP only; null otherwise).
  printf ',"suspend_stats":{'
  firstss=1
  for f in success fail failed_freeze failed_prepare failed_suspend failed_resume last_failed_dev last_failed_errno last_failed_step; do
    [ -f "/sys/power/suspend_stats/$f" ] || continue
    [ $firstss = 1 ] && firstss=0 || printf ','
    v=$(ns "/sys/power/suspend_stats/$f")
    case "$v" in *[!0-9-]*) printf '"%s":"%s"' "$f" "$(jstr "$v")" ;; *) printf '"%s":%s' "$f" "$v" ;; esac
  done
  printf '}'
  # cpuidle driver/governor (cpu0 representative) for the idle side.
  printf ',"cpuidle_driver":"%s","cpuidle_governor":"%s"' \
    "$(readf /sys/devices/system/cpu/cpuidle/current_driver)" \
    "$(readf /sys/devices/system/cpu/cpuidle/current_governor_ro)"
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
  # Devices (any bus) currently publishing power/wakeup=enabled.
  printf ',"wakeup_enabled_devices":['
  firstwd=1
  for wk in /sys/bus/*/devices/*/power/wakeup; do
    [ -f "$wk" ] || continue
    [ "$(ns "$wk")" = enabled ] || continue
    [ $firstwd = 1 ] && firstwd=0 || printf ','
    printf '"%s"' "$(jstr "$(dirname "$(dirname "$wk")")")"
  done
  printf ']'
  # Interrupt counts for the wake-relevant lines (first numeric field).
  printf ',"interrupts":{'
  firstirq=1
  if [ -r /proc/interrupts ]; then
    while IFS= read -r line; do
      [ $firstirq = 1 ] && firstirq=0 || printf ','
      irq=$(printf '%s' "$line" | awk '{print $1}')
      cnt=$(printf '%s' "$line" | awk '{print $2}')
      printf '"%s":%s' "$(jstr "${irq%:}")" "${cnt:-0}"
    done <<EOF
$(grep -i -E 'pm8xxx|rtc|pwrkey|resin|pon|dwc3|fts|focaltech|hall|gpio-keys|sdhc|ath10k|hci' /proc/interrupts 2>/dev/null || true)
EOF
  fi
  printf '}'
  # RTC state (read-only; wakealarm/alarm_time reported, never set here).
  printf ',"rtc":{'
  firstrtc=1
  for r in /sys/class/rtc/rtc*; do
    [ -d "$r" ] || continue
    [ $firstrtc = 1 ] && firstrtc=0 || printf ','
    printf '"%s":{"name":"%s","since_epoch":%s,"wakealarm":"%s","alarm_time":"%s"}' \
      "$(basename "$r")" "$(readf "$r/name")" "$(ns "$r/since_epoch")" \
      "$(readf "$r/wakealarm")" "$(readf "$r/alarm_time")"
  done
  printf '}'
  # All power supplies: FG/charger state for sleep-energy correlation.
  printf ',"power_supply":{'
  firstpsy=1
  for d in /sys/class/power_supply/*; do
    [ -d "$d" ] || continue
    [ $firstpsy = 1 ] && firstpsy=0 || printf ','
    printf '"%s":{"type":"%s","status":"%s","capacity":%s,"voltage_now":%s,"current_now":%s,"charge_now":%s,"online":"%s"}' \
      "$(basename "$d")" "$(readf "$d/type")" "$(readf "$d/status")" \
      "$(ns "$d/capacity")" "$(ns "$d/voltage_now")" "$(ns "$d/current_now")" \
      "$(ns "$d/charge_now")" "$(readf "$d/online")"
  done
  printf '}'
  # USB gadget controllers (NCM session state across a suspend attempt).
  printf ',"udc":{'
  firstudc=1
  for u in /sys/class/udc/*; do
    [ -d "$u" ] || continue
    [ $firstudc = 1 ] && firstudc=0 || printf ','
    printf '"%s":{"state":"%s","speed":"%s","maximum_speed":"%s"}' \
      "$(basename "$u")" "$(readf "$u/state")" "$(readf "$u/current_speed")" \
      "$(readf "$u/maximum_speed")"
  done
  printf '}'
  printf ',"cmdline":"%s"}' "$(jstr "$(readf /proc/cmdline)")"
  printf '\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i + 1))
  [ "$i" -lt "$SAMPLES" ] && sleep "$INTERVAL"
done
exit 0
