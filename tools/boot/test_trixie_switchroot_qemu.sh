#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Test a single gzip-compressed newc initramfs that unpacks Debian in tmpfs
# and hands PID 1 to systemd. This is QEMU-only, not a reader boot image.
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC
SOURCE_DATE_EPOCH=1797033600

if [[ $# != 4 ]]; then
    echo "Usage: $0 VIRT_IMAGE TRIXIE_ROOTFS_TAR SSH_INITRAMFS_CPIO_GZ NEW_OUTPUT_DIR" >&2
    exit 2
fi

image=$(realpath -e "$1")
rootfs=$(realpath -e "$2")
ssh_initramfs=$(realpath -e "$3")
mkdir "$4"
cd "$4"

rootfs_sha256=166136efeab47af15d46ad87ce8a98b557f1f34a33015a2d2264a4459a9380b1
busybox_sha256=7d93682be37cf6ed46699f6fff546b80bf133cf8ec342c2d04bc23387f78bc34
printf '%s  %s\n' "$rootfs_sha256" "$rootfs" | sha256sum --check

mkdir -p bin dev proc sys
gzip -dc "$ssh_initramfs" | cpio --extract --to-stdout --quiet bin/busybox > bin/busybox
printf '%s  %s\n' "$busybox_sha256" bin/busybox | sha256sum --check
chmod 0755 bin/busybox
gzip -n -c "$rootfs" > rootfs.tar.gz
sha256sum rootfs.tar.gz > rootfs.sha256

cat > init <<'EOF'
#!/bin/busybox sh
set -eu
bb=/bin/busybox
trap '"$bb" reboot -nf' EXIT
cd /
"$bb" mount -t devtmpfs devtmpfs /dev
echo konos-stage-devtmpfs-ok > /dev/console
if ! "$bb" sha256sum -c /rootfs.sha256 > /dev/console 2>&1; then
    echo konos-stage-hash-rejected > /dev/console
    exit 1
fi
echo konos-stage-hash-verified > /dev/console
"$bb" mount -t proc -o nosuid,nodev,noexec proc /proc
echo konos-stage-proc-ok > /dev/console
"$bb" mount -t sysfs -o nosuid,nodev,noexec sysfs /sys
echo konos-stage-sysfs-ok > /dev/console
if test -e /proc/sys/kernel/hostname && test -e /proc/sys/kernel/domainname; then
    echo konos-stage-proc-sysctl-ok > /dev/console
else
    echo konos-stage-proc-sysctl-missing > /dev/console
    exit 1
fi
"$bb" mkdir -p /newroot
"$bb" mount -t tmpfs -o size=384m,mode=0755 tmpfs /newroot
"$bb" tar -xzf /rootfs.tar.gz -C /newroot
test -x /newroot/sbin/init
"$bb" grep -Fx VERSION_CODENAME=trixie /newroot/etc/os-release
"$bb" mkdir -p /newroot/etc/systemd/system /newroot/usr/lib
"$bb" cp /smoke.service /newroot/etc/systemd/system/konos-trixie-smoke.service
"$bb" cp /smoke.sh /newroot/usr/lib/konos-trixie-smoke
"$bb" chmod 0755 /newroot/usr/lib/konos-trixie-smoke
echo konos-stage-switching-root > /newroot/dev/console
exec "$bb" switch_root /newroot /sbin/init
EOF
chmod 0755 init

cat > smoke.service <<'EOF'
[Unit]
After=systemd-journald.service systemd-udev-trigger.service

[Service]
Type=oneshot
ExecStart=/bin/sh /usr/lib/konos-trixie-smoke
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=30
EOF
chmod 0644 smoke.service

cat > smoke.sh <<'EOF'
set -eu
trap 'rc=$?; systemctl reboot --no-block; exit "$rc"' EXIT
test "$(cat /proc/1/comm)" = systemd
. /etc/os-release
test "$VERSION_CODENAME" = trixie
getconf GNU_LIBC_VERSION | grep -Fx 'glibc 2.41'
test "$(findmnt -n -o FSTYPE /)" = tmpfs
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
EOF

touch -d "@$SOURCE_DATE_EPOCH" bin dev proc sys bin/busybox init rootfs.tar.gz \
    rootfs.sha256 smoke.service smoke.sh
printf '%s\n' bin dev proc sys bin/busybox init rootfs.tar.gz rootfs.sha256 smoke.service smoke.sh |
    cpio -o -H newc --owner=0:0 --reproducible --quiet | gzip -n > root.cpio.gz
sha256sum "$image" "$rootfs" "$ssh_initramfs" root.cpio.gz > SHA256SUMS

run_qemu() {
    local initrd=$1 prefix=$2 rc=0
    timeout -k 2s 150s "${QEMU:-qemu-system-aarch64}" -machine virt,gic-version=3 \
        -cpu cortex-a53 -smp 4 -m 768M -nodefaults -display none -monitor none -nic none \
        -no-reboot -kernel "$image" -initrd "$initrd" -serial "file:$prefix.log" \
        -append 'console=ttyAMA0 rdinit=/init systemd.unit=multi-user.target systemd.firstboot=0 systemd.mask=serial-getty@ttyAMA0.service systemd.wants=konos-trixie-smoke.service panic=10' \
        > "$prefix.qemu.log" 2>&1 || rc=$?
    if (( rc != 0 )); then
        cat "$prefix.qemu.log" >&2
        tail -50 "$prefix.log" >&2
        return "$rc"
    fi
    tr -d '\r' < "$prefix.log" > "$prefix.txt"
}

run_qemu root.cpio.gz serial
grep -Fx 'konos-stage-switching-root' serial.txt
grep -Fx 'konos-stage-proc-sysctl-ok' serial.txt
grep -Fx 'konos-stage-hash-verified' serial.txt
grep -Ex '(sh\[[0-9]+\]: )?konos-trixie-ram-ok' serial.txt
grep -F 'reboot: Restarting system' serial.txt

mkdir bad-hash
cp -a bin dev proc sys init rootfs.tar.gz smoke.service smoke.sh bad-hash/
printf '%064d  rootfs.tar.gz\n' 0 > bad-hash/rootfs.sha256
touch -d "@$SOURCE_DATE_EPOCH" \
    bad-hash/bin bad-hash/dev bad-hash/proc bad-hash/sys bad-hash/bin/busybox bad-hash/init \
    bad-hash/rootfs.tar.gz bad-hash/rootfs.sha256 bad-hash/smoke.service bad-hash/smoke.sh
(cd bad-hash; printf '%s\n' bin dev proc sys bin/busybox init rootfs.tar.gz rootfs.sha256 smoke.service smoke.sh |
    cpio -o -H newc --owner=0:0 --reproducible --quiet | gzip -n > root.cpio.gz)
run_qemu bad-hash/root.cpio.gz bad-hash/serial
grep -Fx 'konos-stage-hash-rejected' bad-hash/serial.txt
grep -F 'rootfs.tar.gz: FAILED' bad-hash/serial.txt
grep -F 'reboot: Restarting system' bad-hash/serial.txt
! grep -Eq 'konos-stage-switching-root|konos-trixie-ram-ok|systemd\[1\]' bad-hash/serial.txt
echo 'QEMU: switch_root smoke/reset passed; corrupted rootfs hash rejected before handoff'
