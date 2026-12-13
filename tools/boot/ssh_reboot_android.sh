#!/bin/bash -p
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Trigger a clean Debian RAM-guest reboot back to Android and wait for ADB.
set -euo pipefail
export LC_ALL=C

if [ $# -lt 2 ] || [ $# -gt 5 ]; then
	echo "usage: $0 <ssh_key> <known_hosts> [host] [usb_port] [timeout_s]" >&2
	exit 2
fi

ssh_key=$1
known_hosts=$2
host=${3:-192.168.249.2}
usb_port=${4:-3-3}
timeout_s=${5:-120}
port_dir="/sys/bus/usb/devices/$usb_port"

rc=0
timeout -k 2s 10s ssh \
	-i "$ssh_key" \
	-o UserKnownHostsFile="$known_hosts" \
	-o StrictHostKeyChecking=yes \
	-o ConnectTimeout=5 \
	-o BatchMode=yes \
	"root@$host" \
	'sync && systemctl reboot --no-block' || rc=$?

# Exit 0 (no-block returned) and 255 (SSH dropped during reboot) are expected.
if [ "$rc" -ne 0 ] && [ "$rc" -ne 255 ]; then
	echo "STOP: ssh reboot command failed with exit code $rc" >&2
	exit "$rc"
fi

deadline=$((SECONDS + timeout_s))
saw_disconnect=0
while [ "$SECONDS" -lt "$deadline" ]; do
	usb_id="none"
	if [ -e "$port_dir/idVendor" ] && [ -e "$port_dir/idProduct" ]; then
		usb_id="$(cat "$port_dir/idVendor"):$(cat "$port_dir/idProduct")"
	fi
	if [ "$usb_id" != "1d6b:0104" ]; then
		saw_disconnect=1
	elif [ "$saw_disconnect" -eq 0 ] && [ $((deadline - SECONDS)) -le $((timeout_s - 30)) ]; then
		echo "STOP: device stayed in 1d6b:0104 for 30s after reboot command" >&2
		exit 1
	fi
	if [ "$usb_id" = "05c6:900e" ]; then
		echo "STOP: device entered 05c6:900e during reboot" >&2
		exit 1
	fi
	if timeout -k 1s 3s adb -d get-state 2>/dev/null | grep -qx device; then
		boot=$(timeout -k 1s 3s adb -d shell getprop sys.boot_completed 2>/dev/null | tr -d '\r' || true)
		if [ "$boot" = "1" ]; then
			exit 0
		fi
	fi
	sleep 2
done

echo "STOP: timed out waiting ${timeout_s}s for Android ADB after reboot" >&2
exit 1
