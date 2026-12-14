#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only M8 battery/power monitor. Safe on Android and KontikiOS:
# reads power_supply + IIO RRADC/VADC + thermal sysfs only, never writes sysfs.
# NDJSON to stdout for Android-vs-KontikiOS comparison:
#   battery-diag.sh [interval_s] [samples]   (default: 5s x 12)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-12}

readf() { cat "$1" 2>/dev/null || echo null; }
ns() { tr -d '\n' < "$1" 2>/dev/null || echo null; }
jstr() {
  v=$(tr -d '\n' < "$1" 2>/dev/null) || { echo null; return; }
  printf '"%s"' "$(printf '%s' "$v" | sed 's/\\/\\\\/g; s/"/\\"/g')"
}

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
    for p in capacity voltage_now current_now temp \
             charge_now charge_full charge_full_design \
             voltage_min_design voltage_max_design present online; do
      [ -f "$psy/$p" ] && printf ',"%s":%s' "$p" "$(ns "$psy/$p")"
    done
    for p in status health technology; do
      [ -f "$psy/$p" ] && printf ',"%s":%s' "$p" "$(jstr "$psy/$p")"
    done
    printf ',"psy":"%s"' "$(basename "$psy")"
  else
    printf ',"psy":null'
  fi
  # USB power_supply (online/type) if present
  usb_arr=""
  for d in /sys/class/power_supply/*; do
    [ -f "$d/type" ] || continue
    t=$(readf "$d/type")
    if [ "$t" = USB ] || [ "$t" = USB_C ]; then
      item=$(printf '{"name":"%s","online":%s,"type":"%s"' \
        "$(basename "$d")" "$(ns "$d/online")" "$t")
      [ -f "$d/voltage_now" ] && item="$item,$(printf '"voltage_now":%s' "$(ns "$d/voltage_now")")"
      [ -f "$d/current_now" ] && item="$item,$(printf '"current_now":%s' "$(ns "$d/current_now")")"
      item="$item}"
      usb_arr="${usb_arr:+$usb_arr,}$item"
    fi
  done
  [ -n "$usb_arr" ] && printf ',"usb_psys":[%s]' "$usb_arr"
  # RRADC/VADC IIO channels (pm660-rradc uses in_*_raw + _scale/_offset/_label; adc5 uses in_*_input)
  iio=""
  for d in /sys/bus/iio/devices/iio:device*; do
    [ -d "$d" ] || continue
    name=$(ns "$d/name")
    case "$name" in
      *rradc*|*adc*) iio="$iio\"$name\":{" ;;
      *) continue ;;
    esac
    first=1
    for f in "$d"/in_*_input "$d"/in_*_raw "$d"/in_*_scale "$d"/in_*_offset; do
      [ -r "$f" ] || continue
      ch=$(basename "$f")
      if [ $first = 1 ]; then first=0; else iio="$iio,"; fi
      iio="$iio\"$ch\":$(ns "$f")"
    done
    for f in "$d"/in_*_label; do
      [ -r "$f" ] || continue
      ch=$(basename "$f")
      if [ $first = 1 ]; then first=0; else iio="$iio,"; fi
      iio="$iio\"$ch\":$(jstr "$f")"
    done
    iio="$iio},"
  done
  [ -n "$iio" ] && printf ',"iio":{%s}' "${iio%,}"
  # thermal zone hints (battery/pm660 only)
  printf ',"thermal":{'
  first=1
  for z in /sys/class/thermal/thermal_zone*; do
    [ -d "$z" ] || continue
    ty=$(ns "$z/type")
    case "$ty" in *battery*|*pm660*|*pm660l*) ;; *) continue ;; esac
    if [ $first = 1 ]; then first=0; else printf ','; fi
    printf '"%s":%s' "$ty" "$(ns "$z/temp")"
  done
  printf '}}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  if [ "$i" -lt "$SAMPLES" ]; then sleep "$INTERVAL"; fi
done
