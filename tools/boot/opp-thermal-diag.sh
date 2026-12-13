#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Read-only M5 Stage-1 probe: RPM-SMD/OPP/genpd, clocks, regulators, thermal, VADC.
set -eu
export LC_ALL=C

test "$(findmnt -rn -o FSTYPE /)" = tmpfs
test "$(cat /proc/1/comm)" = systemd
systemctl is-active --quiet konos-ram-fallback.service

tlmm=/sys/bus/platform/devices/3100000.pinctrl
test -L "$tlmm/driver" || { echo 'No bound TLMM' >&2; exit 1; }
test "$(basename "$(readlink "$tlmm/driver")")" = sdm660-pinctrl

if ! mountpoint -q /sys/kernel/debug 2>/dev/null; then
	mount -t debugfs none /sys/kernel/debug || true
fi

echo "--- RPMPD_DRIVER ---"
ls -la /sys/bus/platform/drivers/qcom-rpmpd 2>&1 || true
if [ -r /sys/kernel/debug/pm_genpd/pm_genpd_summary ]; then
	cat /sys/kernel/debug/pm_genpd/pm_genpd_summary
fi

echo "--- OPP_SUMMARY ---"
if [ -r /sys/kernel/debug/opp/opp_summary ]; then
	cat /sys/kernel/debug/opp/opp_summary
fi

echo "--- REGULATORS ---"
for r in /sys/class/regulator/regulator.*; do
	[ -d "$r" ] || continue
	name=$(cat "$r/name" 2>/dev/null || echo "?")
	min_uv=$(cat "$r/min_microvolts" 2>/dev/null || echo "-")
	max_uv=$(cat "$r/max_microvolts" 2>/dev/null || echo "-")
	uv=$(cat "$r/microvolts" 2>/dev/null || echo "-")
	state=$(cat "$r/state" 2>/dev/null || echo "-")
	printf '%s: name=%s uV=%s range=[%s,%s] state=%s\n' \
		"$(basename "$r")" "$name" "$uv" "$min_uv" "$max_uv" "$state"
done

echo "--- THERMAL_ZONES ---"
for z in /sys/class/thermal/thermal_zone*; do
	[ -d "$z" ] || continue
	t=$(cat "$z/type" 2>/dev/null || echo "?")
	temp=$(cat "$z/temp" 2>/dev/null || echo "err")
	mode=$(cat "$z/mode" 2>/dev/null || echo "?")
	printf '%s: type=%s temp=%s mode=%s\n' "$(basename "$z")" "$t" "$temp" "$mode"
done

echo "--- THERMAL_COOLING ---"
for c in /sys/class/thermal/cooling_device*; do
	[ -d "$c" ] || continue
	printf '%s: type=%s cur=%s max=%s\n' "$(basename "$c")" \
		"$(cat "$c/type" 2>/dev/null || echo '?')" \
		"$(cat "$c/cur_state" 2>/dev/null || echo '?')" \
		"$(cat "$c/max_state" 2>/dev/null || echo '?')"
done

echo "--- IIO_VADC ---"
for d in /sys/bus/iio/devices/iio:device*; do
	[ -d "$d" ] || continue
	printf '%s: name=%s\n' "$(basename "$d")" "$(cat "$d/name" 2>/dev/null || echo '?')"
	for f in "$d"/in_*_input; do
		[ -r "$f" ] || continue
		printf '  %s=%s\n' "$(basename "$f")" "$(cat "$f" 2>/dev/null || echo 'err')"
	done
done

echo "--- CPUFREQ ---"
ls -la /sys/devices/system/cpu/cpufreq/ 2>&1 || true

echo "--- CLK_SUMMARY_HEAD ---"
if [ -r /sys/kernel/debug/clk/clk_summary ]; then
	head -n 60 /sys/kernel/debug/clk/clk_summary
fi
