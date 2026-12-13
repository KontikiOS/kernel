#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Read-only TLMM diagnostic helper for the M4 RAM guest.
# Requires CONFIG_PINCTRL_MSM_TLMM_DIAG=y and debugfs mounted at /sys/kernel/debug.
set -eu
export LC_ALL=C

test "$(findmnt -rn -o FSTYPE /)" = tmpfs
test "$(cat /proc/1/comm)" = systemd
systemctl is-active --quiet konos-ram-fallback.service

tlmm=/sys/bus/platform/devices/3100000.pinctrl
test -L "$tlmm/driver" || { echo 'No bound TLMM' >&2; exit 1; }
test "$(basename "$(readlink "$tlmm/driver")")" = sdm660-pinctrl

diag=/sys/kernel/debug/pinctrl-msm-diag-3100000.pinctrl
if [ ! -d "$diag" ]; then
	if ! mountpoint -q /sys/kernel/debug 2>/dev/null; then
		mount -t debugfs none /sys/kernel/debug
	fi
fi
test -d "$diag" || { echo "Missing $diag" >&2; exit 1; }

usage() {
	echo "usage: $0 mask | probe <pin> | scan <start> <end>" >&2
	exit 2
}

probe_one() {
	pin=$1
	printf 'probing pin=%s\n' "$pin"
	printf '%s\n' "$pin" > "$diag/probe_pin"
	cat "$diag/probe_pin"
}

case "${1:-}" in
	mask)
		cat "$diag/valid_mask"
		;;
	probe)
		[ $# -eq 2 ] || usage
		probe_one "$2"
		;;
	scan)
		[ $# -eq 3 ] || usage
		cur=$2
		end=$3
		while [ "$cur" -le "$end" ]; do
			probe_one "$cur"
			cur=$((cur + 1))
		done
		;;
	*)
		usage
		;;
esac
