#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only M8 battery/power monitor. Safe on Android and KontikiOS:
# reads power_supply + IIO RRADC/VADC only, never writes sysfs.
# NDJSON to stdout for Android-vs-KontikiOS comparison:
#   battery-diag.sh [interval_s] [samples]   (default: 5s x 12)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-12}

readf() { cat "$1" 2>/dev/null || echo null; }
ns() { tr -d '\n' < "$1" 2>/dev/null || echo null; }

sample() {
  psy=""
  for d in /sys/class/power_supply/*; do
    [ -f "$d/type" ] || continue
    t=$(readf "$d/type")
    [ "$t" = Battery ] && psy=$d
  done
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "t=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)")
  up=$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$up"
  if [ -n "$psy" ]; then
    for p in capacity voltage_now current_now temp status health \
             charge_now charge_full charge_full_design \
             voltage_min_design voltage_max_design technology present online; do
      [ -f "$psy/$p" ] && printf ',"%s":%s' "$p" "$(ns "$psy/$p")"
    done
    printf ',"psy":"%s"' "$(basename "$psy")"
  else
    printf ',"psy":null'
  fi
  # USB power_supply (online/type) if present
  for d in /sys/class/power_supply/*; do
    [ -f "$d/type" ] || continue
    t=$(readf "$d/type")
    if [ "$t" = USB ] || [ "$t" = USB_C ]; then
      printf ',"usb_psy":{"name":"%s","online":%s,"type":"%s"' \
        "$(basename "$d")" "$(readf "$d/online")" "$t"
      [ -f "$d/voltage_now" ] && printf ',"voltage_now":%s' "$(ns "$d/voltage_now")"
      [ -f "$d/current_now" ] && printf ',"current_now":%s' "$(ns "$d/current_now")"
      printf '}'
    fi
  done
  # RRADC/VADC IIO channels (pm660-rradc, pm660 adc5)
  iio=""
  for d in /sys/bus/iio/devices/iio:device*; do
    [ -d "$d" ] || continue
    name=$(readf "$d/name")
    case "$name" in
      *rradc*|*adc*) iio="$iio\"$name\":{" ;;
      *) continue ;;
    esac
    first=1
    for f in "$d"/in_*_input; do
      [ -r "$f" ] || continue
      ch=$(basename "$f" .dev)
      ch=$(basename "$ch" _input)
      if [ $first = 1 ]; then first=0; else iio="$iio,"; fi
      iio="$iio\"$ch\":$(ns "$f")"
    done
    iio="$iio},"
  done
  [ -n "$iio" ] && printf ',"iio":{%s}' "${iio%,}"
  # thermal zone hints (battery/pm660 only)
  printf ',"thermal":{'
  first=1
  for z in /sys/class/thermal/thermal_zone*; do
    [ -d "$z" ] || continue
    ty=$(readf "$z/type")
    case "$ty" in *battery*|*pm660*|*pm660l*) ;; *) continue ;; esac
    if [ $first = 1 ]; then first=0; else printf ','; fi
    printf '"%s":%s' "$ty" "$(readf "$z/temp")"
  done
  printf '}}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  [ "$i" -lt "$SAMPLES" ] && sleep "$INTERVAL"
done
