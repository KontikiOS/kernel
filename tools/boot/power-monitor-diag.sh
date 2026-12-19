#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Unified read-only Battery/Charging/Thermal/hwmon/RTC/PMIC-IRQ monitor.
# Emits valid NDJSON; never writes to /sys or /dev or arms RTC wakealarm.
#   power-monitor-diag.sh [interval_s] [samples]   (default: 5s x 1)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-1}
PSY_ROOT=${KONTIKI_PSY_ROOT:-/sys/class/power_supply}
HWMON_ROOT=${KONTIKI_HWMON_ROOT:-/sys/class/hwmon}
THERMAL_ROOT=${KONTIKI_THERMAL_ROOT:-/sys/class/thermal}
IIO_ROOT=${KONTIKI_IIO_ROOT:-/sys/bus/iio/devices}
RTC_ROOT=${KONTIKI_RTC_ROOT:-/sys/class/rtc}
DEBUG_ROOT=${KONTIKI_DEBUG_ROOT:-/sys/kernel/debug}
PROC_IRQ=${KONTIKI_PROC_INTERRUPTS:-/proc/interrupts}

jstr() { printf '%s' "$1" | sed 's/\\/\\\\/g; s/"/\\"/g'; }
jval() {
  [ -r "$1" ] || { printf 'null'; return; }
  raw=$(tr -d '\n' < "$1" 2>/dev/null || true)
  [ -n "$raw" ] || { printf 'null'; return; }
  case "$raw" in
    -*)
      rest=${raw#-}
      case "$rest" in ""|*[!0-9]*) printf '"%s"' "$(jstr "$raw")" ;; *) printf '%s' "$raw" ;; esac ;;
    [0-9]*)
      case "$raw" in *[!0-9]*) printf '"%s"' "$(jstr "$raw")" ;; *) printf '%s' "$raw" ;; esac ;;
    *) printf '"%s"' "$(jstr "$raw")" ;;
  esac
}

emit_props() {
  d=$1; shift
  for p in "$@"; do
    if [ -f "$d/$p" ]; then
      printf ',"%s":%s' "$p" "$(jval "$d/$p")"
    fi
  done
}

sample() {
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "unknown")
  up=$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$up"

  # 1. power_supply devices (Battery + USB/USB_C)
  printf ',"power_supply":{'
  first=1
  for d in "$PSY_ROOT"/*; do
    [ -f "$d/type" ] || continue
    [ "$first" = 1 ] && first=0 || printf ','
    name=$(basename "$d")
    ptype=$(tr -d '\n' < "$d/type" 2>/dev/null || echo "")
    printf '"%s":{"type":"%s"' "$(jstr "$name")" "$(jstr "$ptype")"
    case "$ptype" in
      Battery)
        emit_props "$d" status health present technology capacity voltage_now current_now \
          charge_now charge_full charge_full_design voltage_min_design voltage_max_design \
          temp temp_min temp_max temp_alert_min temp_alert_max cycle_count ;;
      USB|USB_C|Mains)
        emit_props "$d" online status health usb_type current_max current_now \
          voltage_now manufacturer model_name ;;
      *)
        emit_props "$d" online status health ;;
    esac
    printf '}'
  done
  printf '}'

  # 2. Read-only SMB2 Type-C / APSD status (if exposed by debugfs)
  for f in "$DEBUG_ROOT"/*/typec_status; do
    [ -r "$f" ] || continue
    printf ',"typec_status":{'
    first=1
    while IFS='=' read -r k v; do
      [ -n "$k" ] || continue
      [ "$first" = 1 ] && first=0 || printf ','
      case "$v" in
        [0-9]*)
          case "$v" in *[!0-9]*) printf '"%s":"%s"' "$(jstr "$k")" "$(jstr "$v")" ;; *) printf '"%s":%s' "$(jstr "$k")" "$v" ;; esac ;;
        *) printf '"%s":"%s"' "$(jstr "$k")" "$(jstr "$v")" ;;
      esac
    done < "$f"
    printf '}'
    break
  done

  # 3. hwmon sensors
  printf ',"hwmon":{'
  first=1
  for h in "$HWMON_ROOT"/hwmon*; do
    [ -d "$h" ] || continue
    [ "$first" = 1 ] && first=0 || printf ','
    hname=$(tr -d '\n' < "$h/name" 2>/dev/null || basename "$h")
    printf '"%s":{"name":"%s"' "$(jstr "$(basename "$h")")" "$(jstr "$hname")"
    for f in "$h"/temp*_input "$h"/temp*_label "$h"/in*_input "$h"/in*_label "$h"/curr*_input "$h"/curr*_label; do
      if [ -f "$f" ]; then
        printf ',"%s":%s' "$(jstr "$(basename "$f")")" "$(jval "$f")"
      fi
    done
    printf '}'
  done
  printf '}'

  # 4. thermal zones (flag -40000 mC sentinel as unpopulated/fault)
  printf ',"thermal":{'
  first=1
  for tz in "$THERMAL_ROOT"/thermal_zone*; do
    [ -f "$tz/type" ] || continue
    [ "$first" = 1 ] && first=0 || printf ','
    ttype=$(tr -d '\n' < "$tz/type" 2>/dev/null || basename "$tz")
    tval=$(tr -d '\n' < "$tz/temp" 2>/dev/null || echo "")
    if [ "$tval" = "-40000" ] || [ -z "$tval" ]; then
      printf '"%s":{"temp_mc":%s,"valid":false}' "$(jstr "$ttype")" "${tval:-null}"
    else
      printf '"%s":{"temp_mc":%s,"valid":true}' "$(jstr "$ttype")" "$tval"
    fi
  done
  printf '}'

  # 5. IIO raw/input channels (VADC + RRADC)
  printf ',"iio":{'
  first=1
  for dev in "$IIO_ROOT"/iio:device*; do
    [ -d "$dev" ] || continue
    [ "$first" = 1 ] && first=0 || printf ','
    iname=$(tr -d '\n' < "$dev/name" 2>/dev/null || basename "$dev")
    printf '"%s":{' "$(jstr "$iname")"
    fch=1
    for f in "$dev"/in_*_input "$dev"/in_*_raw "$dev"/in_*_scale "$dev"/in_*_offset "$dev"/in_*_label; do
      if [ -f "$f" ]; then
        [ "$fch" = 1 ] && fch=0 || printf ','
        printf '"%s":%s' "$(jstr "$(basename "$f")")" "$(jval "$f")"
      fi
    done
    printf '}'
  done
  printf '}'

  # 6. RTC state (strictly read-only; wakealarm never written)
  printf ',"rtc":{'
  first=1
  for r in "$RTC_ROOT"/rtc*; do
    [ -d "$r" ] || continue
    [ "$first" = 1 ] && first=0 || printf ','
    printf '"%s":{"name":%s,"time":%s,"date":%s,"since_epoch":%s,"wakealarm":%s,"alarm_time":%s}' \
      "$(jstr "$(basename "$r")")" \
      "$(jval "$r/name")" "$(jval "$r/time")" "$(jval "$r/date")" \
      "$(jval "$r/since_epoch")" "$(jval "$r/wakealarm")" "$(jval "$r/alarm_time")"
  done
  printf '}'

  # 7. PMIC/thermal interrupts snapshot
  printf ',"pmic_irqs":['
  if [ -r "$PROC_IRQ" ]; then
    first=1
    grep -iE 'soc-delta|usb-plugin|bat-ov|wdog-bark|usbin-icl-change|pm8xxx_rtc_alarm|qpnp_tm|tsens' "$PROC_IRQ" 2>/dev/null | \
    while IFS= read -r line; do
      [ "$first" = 1 ] && first=0 || printf ','
      printf '"%s"' "$(jstr "$(printf '%s' "$line" | sed 's/  */ /g; s/^ //')")"
    done
  fi
  printf ']}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  if [ "$i" -lt "$SAMPLES" ]; then
    sleep "$INTERVAL"
  fi
done
