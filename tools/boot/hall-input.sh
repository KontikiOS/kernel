#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Run only on the dedicated M4 RAM guest with the pinned libgpiod tools.
set -eu
export LC_ALL=C
test "$(findmnt -rn -o FSTYPE /)" = tmpfs
test "$(cat /proc/1/comm)" = systemd
systemctl is-active --quiet konos-ram-fallback.service
tlmm=/sys/bus/platform/devices/3100000.pinctrl
test -L "$tlmm/driver" || { echo 'No bound TLMM' >&2; exit 1; }
test "$(basename "$(readlink "$tlmm/driver")")" = sdm660-pinctrl
ranges=$(od -An -v -tx1 "$tlmm/of_node/gpio-reserved-ranges")
test "$(printf %s "$ranges" | tr -d ' \n')" = 00000000000000690000006a00000008
chips=$(gpiodetect)
chip=$(printf '%s\n' "$chips" | awk '$2=="[3100000.pinctrl]" && $3=="(114" {print $1}')
test -c "/dev/$chip"
info=$(gpioinfo -c "$chip" 105)
printf '%s\n' "$info"
printf '%s\n' "$info" | grep -Eq '(^|[[:space:]])input([[:space:]]|$)'
case "$info" in *consumer=*|*output*|*active-low*) exit 1 ;; esac

case "${1:-}" in
    level) exec gpioget --as-is --numeric -c "$chip" 105 ;;
    edges) exec timeout 90 gpiomon --banner --edges=both --event-clock=monotonic \
               --num-events=64 --idle-timeout=30s -c "$chip" 105 ;;
    *) echo "usage: $0 level|edges" >&2; exit 2 ;;
esac
