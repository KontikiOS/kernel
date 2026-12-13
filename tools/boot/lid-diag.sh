#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Verify EV_SW/SW_LID gpio-keys registration and safety invariants on the M4 RAM guest.
set -eu
export LC_ALL=C

test "$(findmnt -rn -o FSTYPE /)" = tmpfs
test "$(cat /proc/1/comm)" = systemd
systemctl is-active --quiet konos-ram-fallback.service

# Auto-suspend must remain disabled during M4 bring-up.
if [ -e /sys/power/autosleep ] && [ "$(cat /sys/power/autosleep)" != "off" ]; then
	echo "Unexpected autosleep state: $(cat /sys/power/autosleep)" >&2
	exit 1
fi

tlmm=/sys/bus/platform/devices/3100000.pinctrl
test -L "$tlmm/driver" || { echo 'No bound TLMM' >&2; exit 1; }
test "$(basename "$(readlink "$tlmm/driver")")" = sdm660-pinctrl

evdev=
for d in /sys/class/input/event*; do
	[ -e "$d/device/capabilities/sw" ] || continue
	sw_hex=$(cat "$d/device/capabilities/sw")
	case "$sw_hex" in
		*[13579bdfBDF])
			evdev="/dev/input/$(basename "$d")"
			printf 'found evdev=%s name=%s sw=%s\n' \
				"$evdev" "$(cat "$d/device/name")" "$sw_hex"
			break
			;;
	esac
done

[ -n "$evdev" ] || { echo 'No EV_SW/SW_LID input device found' >&2; exit 1; }

case "${1:-state}" in
	state)
		if command -v lid_probe >/dev/null 2>&1; then
			exec lid_probe "$evdev" state
		fi
		;;
	watch)
		command -v lid_probe >/dev/null 2>&1 || {
			echo 'lid_probe binary required for watch mode' >&2
			exit 1
		}
		exec lid_probe "$evdev" watch "${2:-600}" "${3:-64}"
		;;
	*)
		echo "usage: $0 [state | watch <timeout_s> <max_events>]" >&2
		exit 2
		;;
esac
