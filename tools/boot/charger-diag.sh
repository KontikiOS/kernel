#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only M8 Stage 2 SMB2 charger monitor. Reads power_supply only
# (charger USB psy + battery FG psy), never writes sysfs. NDJSON:
#   charger-diag.sh [interval_s] [samples]   (default: 5s x 12)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-12}

readf() { cat "$1" 2>/dev/null || echo null; }
ns() { tr -d '\n' < "$1" 2>/dev/null || echo null; }

props() {
  # $1=psy dir, $2..=property names (read-only)
  d=$1; shift
  for p in "$@"; do
    [ -f "$d/$p" ] && printf ',"%s":%s' "$p" "$(ns "$d/$p")"
  done
}

sample() {
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "t=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)")
  up=$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$up"
  for d in /sys/class/power_supply/*; do
    [ -f "$d/type" ] || continue
    t=$(readf "$d/type")
    case "$t" in
      USB|USB_C)
        printf ',"charger_psy":{"name":"%s"' "$(basename "$d")"
        props "$d" online status health usb_type current_max \
              current_now voltage_now manufacturer model_name
        printf '}' ;;
      Battery)
        printf ',"battery_psy":{"name":"%s"' "$(basename "$d")"
        props "$d" capacity voltage_now current_now temp status \
              health present online
        printf '}' ;;
    esac
  done
  printf '}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  [ "$i" -lt "$SAMPLES" ] && sleep "$INTERVAL"
done
