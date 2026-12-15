#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Read-only M5 Stage-2 DVFS probe (experimental-dvfs-ro profile only).
# Reads hardware state exclusively through the kontiki2-osm-diag
# debugfs files; this script writes nothing to the hardware.  Follow
# the staged order in docs/milestones/M5-stage2-dvfs.md (Stage D
# runbook): efuse first (qfprom path, safest), then OSM, PLL, CPRh.
# Stop at the first file that hangs or errors and power-cycle per
# docs/milestones/M2-handoff.md; do not retry blindly.
set -eu
export LC_ALL=C

test "$(findmnt -rn -o FSTYPE /)" = tmpfs
test "$(cat /proc/1/comm)" = systemd
systemctl is-active --quiet konos-ram-fallback.service

if ! mountpoint -q /sys/kernel/debug 2>/dev/null; then
	mount -t debugfs none /sys/kernel/debug || true
fi

DVFS=/sys/kernel/debug/kontiki2-dvfs
test -d "$DVFS" || { echo 'No kontiki2-dvfs debugfs (wrong profile?)' >&2; exit 1; }
test -L /sys/bus/platform/drivers/kontiki2-osm-diag/*/driver 2>/dev/null \
	|| ls /sys/bus/platform/drivers/kontiki2-osm-diag/ >/dev/null

echo "--- DVFS EFUSE (qfprom nvmem; safest, read first) ---"
EFUSE_OUT=$(cat "$DVFS/efuse")
printf '%s\n' "$EFUSE_OUT"
# Fail closed: without a speedbin the OSM/CPRh dumps below cannot be
# interpreted against the right LUT, and the driver reports efuse
# failure inline while still returning success to cat.
case "$EFUSE_OUT" in
*unavailable*)
	echo 'efuse unavailable: refusing OSM/CPRh reads (no speedbin)' >&2
	exit 1 ;;
*"speedbin_candidate(word>>29&7)="*) ;;
*)
	echo 'efuse output lacks speedbin_candidate: refusing OSM/CPRh reads' >&2
	exit 1 ;;
esac

echo "--- DVFS OSM PWRCL (silver, cpu@0..3) ---"
cat "$DVFS/osm-pwrcl"

echo "--- DVFS OSM PERFCL (gold, cpu@100..103) ---"
cat "$DVFS/osm-perfcl"

echo "--- DVFS PLL PWRCL ---"
cat "$DVFS/pll-pwrcl"

echo "--- DVFS PLL PERFCL ---"
cat "$DVFS/pll-perfcl"

echo "--- DVFS CPRH APC0 (pwrcl) ---"
cat "$DVFS/cprh-apc0"

echo "--- DVFS CPRH APC1 (perfcl) ---"
cat "$DVFS/cprh-apc1"

echo "--- CPUFREQ (must stay empty: no active scaling in dvfs-ro) ---"
ls -la /sys/devices/system/cpu/cpufreq/ 2>&1 || true

echo "--- THERMAL ZONES (Stage-1 sensors, no cooling maps yet) ---"
for z in /sys/class/thermal/thermal_zone*; do
	[ -d "$z" ] || continue
	printf '%s type=%s temp=%s\n' "$z" \
		"$(cat "$z/type" 2>/dev/null || echo '?')" \
		"$(cat "$z/temp" 2>/dev/null || echo '?')"
done

echo "--- DVFS DIAG DONE ---"
