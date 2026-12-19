#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only M8 Stage 2 SMB2 charger monitor. Reads power_supply and optional
# read-only debugfs typec_status, never writes sysfs. Valid NDJSON:
#   charger-diag.sh [interval_s] [samples]   (default: 5s x 12)
set -eu
export LC_ALL=C
INTERVAL=${1:-5}
SAMPLES=${2:-12}
PSY_ROOT=${KONTIKI_PSY_ROOT:-/sys/class/power_supply}
DEBUG_ROOT=${KONTIKI_DEBUG_ROOT:-/sys/kernel/debug}

readf() { cat "$1" 2>/dev/null || echo ""; }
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

props() {
  d=$1; shift
  for p in "$@"; do
    if [ -f "$d/$p" ]; then
      printf ',"%s":%s' "$p" "$(jval "$d/$p")"
    fi
  done
}

typec_json() {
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
    return
  done
}

sample() {
  ts=$(date -u +%FT%TZ 2>/dev/null || echo "t=$(cut -d' ' -f1 /proc/uptime 2>/dev/null)")
  up=$(cut -d' ' -f1 /proc/uptime 2>/dev/null || echo null)
  printf '{"ts":"%s","uptime_s":%s' "$ts" "$up"
  for d in "$PSY_ROOT"/*; do
    [ -f "$d/type" ] || continue
    t=$(readf "$d/type")
    case "$t" in
      USB|USB_C)
        printf ',"charger_psy":{"name":"%s"' "$(jstr "$(basename "$d")")"
        props "$d" online status health usb_type current_max \
              current_now voltage_now manufacturer model_name
        printf '}' ;;
      Battery)
        printf ',"battery_psy":{"name":"%s"' "$(jstr "$(basename "$d")")"
        props "$d" capacity voltage_now current_now temp status \
              health present online charge_now charge_full charge_full_design
        printf '}' ;;
    esac
  done
  typec_json
  printf '}\n'
}

i=0
while [ "$i" -lt "$SAMPLES" ]; do
  sample
  i=$((i+1))
  if [ "$i" -lt "$SAMPLES" ]; then
    sleep "$INTERVAL"
  fi
done
