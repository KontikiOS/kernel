#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Test systemd as PID 1, plus udev, from an external QEMU-only initramfs.
set -euo pipefail
umask 077
export LC_ALL=C
if [[ $# != 3 ]]; then
    echo "Usage: $0 VIRT_IMAGE TRIXIE_ROOTFS_TAR NEW_OUTPUT_DIR" >&2
    exit 2
fi

image=$(realpath -e "$1")
rootfs=$(realpath -e "$2")
mkdir "$3"
cd "$3"
bsdtar --format=newc -cf root.cpio "@$rootfs"
mkdir -p etc/systemd/system
cat > etc/systemd/system/konos-trixie-smoke.service <<'EOF'
[Unit]
After=systemd-journald.service systemd-udev-trigger.service

[Service]
Type=oneshot
ExecStart=/bin/sh /konos-trixie-smoke
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=30
EOF
chmod 644 etc/systemd/system/konos-trixie-smoke.service
cat > konos-trixie-smoke <<'EOF'
set -eu
test "$(cat /proc/1/comm)" = systemd
. /etc/os-release
test "$VERSION_CODENAME" = trixie
getconf GNU_LIBC_VERSION | grep '^glibc '
test "$(findmnt -n -o FSTYPE /proc)" = proc
test "$(findmnt -n -o FSTYPE /sys)" = sysfs
test "$(findmnt -n -o FSTYPE /dev)" = devtmpfs
test "$(findmnt -n -o FSTYPE /sys/fs/cgroup)" = cgroup2
grep -w memory /sys/fs/cgroup/cgroup.controllers
udevadm settle --timeout=10
systemctl is-active systemd-udevd.service
test "$(cat /sys/devices/system/cpu/online)" = 0-3
grep -E '^(MemTotal|MemAvailable):' /proc/meminfo
journalctl --no-pager -b -k -n 5
test -z "$(systemctl --failed --no-legend --plain)"
echo konos-trixie-ram-ok
systemctl reboot --no-block
EOF
printf '%s\n' etc/systemd/system/konos-trixie-smoke.service konos-trixie-smoke |
    cpio -o -H newc --owner=0:0 --quiet >> root.cpio

rc=0
timeout -k 2s 90s "${QEMU:-qemu-system-aarch64}" -machine virt,gic-version=3 \
    -cpu cortex-a53 -smp 4 -m 768M -nodefaults -display none -monitor none -nic none \
    -no-reboot -kernel "$image" -initrd root.cpio -serial file:serial.log \
    -append 'console=ttyAMA0 rdinit=/sbin/init systemd.unit=multi-user.target systemd.firstboot=0 systemd.mask=serial-getty@ttyAMA0.service systemd.wants=konos-trixie-smoke.service panic=10' \
    > qemu.log 2>&1 || rc=$?
if (( rc != 0 )); then
    cat qemu.log >&2
    tail -40 serial.log >&2
    exit "$rc"
fi
tr -d '\r' < serial.log > serial.txt
grep -Ex '(sh\[[0-9]+\]: )?konos-trixie-ram-ok' serial.txt
grep -F 'reboot: Restarting system' serial.txt
