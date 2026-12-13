#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Test SSH rootfs delivery, Debian switch_root, post-handoff SSH and reset in QEMU.
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC

watchdog_seconds=${WATCHDOG_SECONDS:-300}
fallback_seconds=${FALLBACK_SECONDS:-45}
build_only=${BUILD_ONLY:-0}
[[ $watchdog_seconds =~ ^[1-9][0-9]{0,3}$ && $fallback_seconds =~ ^[1-9][0-9]{0,3}$ ]]
[[ $build_only == 0 || $build_only == 1 ]]

if [[ $# != 7 ]]; then
    echo "Usage: $0 VIRT_IMAGE TRIXIE_ROOTFS_TAR SSH_INITRAMFS_CPIO_GZ CLIENT_KEY HOST_PUBLIC_KEY HOST_PORT NEW_OUTPUT_DIR" >&2
    exit 2
fi

image=$(realpath -e "$1")
rootfs=$(realpath -e "$2")
ssh_initramfs=$(realpath -e "$3")
client=$(realpath -e "$4")
host_pub=$(realpath -e "$5")
port=$6
[[ $port =~ ^[0-9]{4,5}$ ]] && (( 10#$port >= 1024 && 10#$port <= 65535 ))
mkdir "$7"
cd "$7"

rootfs_sha256=166136efeab47af15d46ad87ce8a98b557f1f34a33015a2d2264a4459a9380b1
busybox_sha256=7d93682be37cf6ed46699f6fff546b80bf133cf8ec342c2d04bc23387f78bc34
printf '%s  %s\n' "$rootfs_sha256" "$rootfs" | sha256sum --check
gzip -t "$ssh_initramfs"

read -r host_type host_key _ < "$host_pub"
[[ $host_type == ssh-ed25519 && -n $host_key ]]
printf '[127.0.0.1]:%s %s %s\n' "$port" "$host_type" "$host_key" > known_hosts
ssh-keygen -y -f "$client" | awk '{print $1, $2}' > client.pub

mkdir ssh-root
gzip -dc "$ssh_initramfs" | (cd ssh-root && cpio -idm --quiet -f dev/console dev/null)
printf '%s  %s\n' "$busybox_sha256" ssh-root/bin/busybox | sha256sum --check
awk '{print $2, $3}' ssh-root/root/.ssh/authorized_keys > authorized.pub
cmp client.pub authorized.pub
gzip -n -c "$rootfs" > rootfs.tar.gz
sha256sum rootfs.tar.gz > rootfs.sha256

cat > ssh-root/init <<'EOF'
#!/bin/busybox sh
set -eu
bb=/bin/busybox
trap '"$bb" reboot -nf' EXIT
# The test CPIO omits device nodes; ash needs /dev/null for background jobs.
[ -e /dev/null ] || "$bb" mknod -m 0666 /dev/null c 1 3
( "$bb" sleep 180; "$bb" reboot -nf ) &
watchdog=$!
cd /
"$bb" mount -t proc -o nosuid,nodev,noexec proc /proc
"$bb" mount -t sysfs -o nosuid,nodev,noexec sysfs /sys
if ! "$bb" ifconfig eth0 192.168.249.2 netmask 255.255.255.252 up; then
    "$bb" mount -t configfs -o nosuid,nodev,noexec configfs /sys/kernel/config
    g=/sys/kernel/config/usb_gadget/konos
    "$bb" mkdir "$g"
    cd "$g"
    "$bb" mkdir strings/0x409 configs/c.1 functions/ncm.usb0
    echo 0x1d6b > idVendor
    echo 0x0104 > idProduct
    echo KonOS > strings/0x409/manufacturer
    echo KonOS-RAM-Probe > strings/0x409/product
    echo 02:4b:4f:4e:00:02 > functions/ncm.usb0/dev_addr
    echo 02:4b:4f:4e:00:01 > functions/ncm.usb0/host_addr
    "$bb" ln -s functions/ncm.usb0 configs/c.1/
    for _ in 1 2 3 4 5 6 7 8 9 10; do
        set -- /sys/class/udc/*
        [ "$#" = 1 ] && [ -e "$1" ] && break
        "$bb" sleep 1
    done
    [ "$#" = 1 ] && [ -e "$1" ]
    echo "${1##*/}" > UDC
    iface=$("$bb" cat functions/ncm.usb0/ifname)
    "$bb" ifconfig "$iface" 192.168.249.2 netmask 255.255.255.252 up
fi
/bin/start-ssh
# The reader has no console driver. Never let a progress message trigger EXIT.
stage() { echo "konos-stage-$1" > /dev/kmsg || :; }
stage network-ok
stage ssh-ready
[ -r "/proc/$watchdog/stat" ]
while [ ! -f /run/rootfs.ready ]; do "$bb" sleep 1; done
"$bb" sleep 2
# switch_root leaves the initramfs Dropbear listener alive.
"$bb" killall dropbear
[ -r "/proc/$watchdog/stat" ]
"$bb" sleep 1
cd /tmp
if ! "$bb" sha256sum -c rootfs.sha256 > /dev/null 2>&1; then
    stage hash-rejected
    exit 1
fi
stage hash-verified
"$bb" mkdir -p /newroot
"$bb" mount -t tmpfs -o size=384m,mode=0755 tmpfs /newroot
"$bb" tar -xzf /tmp/rootfs.tar.gz -C /newroot
test -x /newroot/sbin/init
"$bb" grep -Fx VERSION_CODENAME=trixie /newroot/etc/os-release
"$bb" mkdir -p /newroot/usr/local/sbin /newroot/usr/local/lib/konos-dropbear
"$bb" mkdir -p /newroot/usr/lib /newroot/usr/lib/aarch64-linux-gnu
"$bb" mkdir -p /newroot/etc/dropbear /newroot/root/.ssh
"$bb" cp -a /usr/sbin/dropbear /newroot/usr/local/sbin/konos-dropbear
"$bb" cp -a /usr/lib/sftp-server /newroot/usr/lib/sftp-server
"$bb" cp -a /usr/lib/aarch64-linux-gnu/*.so* /newroot/usr/local/lib/konos-dropbear/
"$bb" cp -a /etc/dropbear/host_key /newroot/etc/dropbear/host_key
"$bb" cp -a /root/.ssh/authorized_keys /newroot/root/.ssh/authorized_keys
"$bb" chmod 0700 /newroot/etc/dropbear /newroot/root/.ssh
"$bb" chmod 0600 /newroot/etc/dropbear/host_key /newroot/root/.ssh/authorized_keys
"$bb" mkdir -p /newroot/etc/systemd/system/multi-user.target.wants /newroot/usr/lib
# CONFIG_BLOCK=n omits ioprio_set. Keep the cleanup timer, not its idle I/O class.
cleanup_dir=/newroot/etc/systemd/system/systemd-tmpfiles-clean.service.d
"$bb" mkdir -p "$cleanup_dir"
printf '[Service]\nIOSchedulingClass=\n' > "$cleanup_dir/ram.conf"
"$bb" cp /dropbear.service /newroot/etc/systemd/system/konos-ram-ssh.service
"$bb" cp /fallback.service /newroot/etc/systemd/system/konos-ram-fallback.service
"$bb" cp /smoke.service /newroot/etc/systemd/system/konos-trixie-smoke.service
"$bb" cp /smoke.sh /newroot/usr/lib/konos-trixie-smoke
"$bb" chmod 0755 /newroot/usr/lib/konos-trixie-smoke
"$bb" ln -s ../konos-ram-ssh.service /newroot/etc/systemd/system/multi-user.target.wants/konos-ram-ssh.service
"$bb" ln -s ../konos-ram-fallback.service /newroot/etc/systemd/system/multi-user.target.wants/konos-ram-fallback.service
"$bb" ln -s ../konos-trixie-smoke.service /newroot/etc/systemd/system/multi-user.target.wants/konos-trixie-smoke.service
# The systemd fallback is installed before retiring the initramfs watchdog.
kill "$watchdog"
wait "$watchdog" || :
stage switching-root
exec "$bb" switch_root /newroot /sbin/init
EOF
chmod 0755 ssh-root/init

cat > ssh-root/dropbear.service <<'EOF'
[Unit]
After=network.target

[Service]
Type=simple
Environment=LD_LIBRARY_PATH=/usr/local/lib/konos-dropbear
ExecStart=/usr/local/sbin/konos-dropbear -F -E -s -j -k -m -p 192.168.249.2:22 -r /etc/dropbear/host_key
Restart=on-failure

[Install]
WantedBy=multi-user.target
EOF

cat > ssh-root/fallback.service <<'EOF'
[Unit]
After=systemd-udev-trigger.service

[Service]
Type=simple
ExecStart=/bin/sh -c "sleep 45; echo konos-ram-fallback-trigger > /dev/console; /usr/bin/systemctl reboot --no-block"

[Install]
WantedBy=multi-user.target
EOF

cat > ssh-root/smoke.service <<'EOF'
[Unit]
After=systemd-journald.service systemd-udev-trigger.service

[Service]
Type=oneshot
ExecStart=/bin/sh /usr/lib/konos-trixie-smoke
StandardOutput=journal+console
StandardError=journal+console
TimeoutStartSec=30

[Install]
WantedBy=multi-user.target
EOF

cat > ssh-root/smoke.sh <<'EOF'
set -eu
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
systemctl is-active konos-ram-ssh.service
systemctl is-active konos-ram-fallback.service
ip -brief addr
ip route
ss -ltnp
journalctl -b -u konos-ram-ssh.service --no-pager
test "$(cat /sys/devices/system/cpu/online)" = "$(cat /sys/devices/system/cpu/present)"
grep -E '^(MemTotal|MemAvailable):' /proc/meminfo
journalctl --no-pager -b -k -n 5
test -z "$(systemctl --failed --no-legend --plain)"
echo konos-trixie-ram-ok > /run/konos-trixie-ram-ok
echo konos-trixie-ram-ok
EOF

chmod 0644 ssh-root/dropbear.service ssh-root/fallback.service ssh-root/smoke.service
sed -i "s/sleep 45;/sleep $fallback_seconds;/" ssh-root/fallback.service
sed -i "s/sleep 180;/sleep $watchdog_seconds;/" ssh-root/init
SOURCE_DATE_EPOCH=1797033600
find ssh-root -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
(
    cd ssh-root
    find . -mindepth 1 -print0 | sort -z |
        cpio --null -o -H newc --owner=0:0 --reproducible --quiet
) | gzip -n > ssh-root.cpio.gz
gzip -t ssh-root.cpio.gz
if [[ $build_only == 1 ]]; then
    sha256sum "$rootfs" "$ssh_initramfs" rootfs.tar.gz ssh-root.cpio.gz > SHA256SUMS
else
    sha256sum "$image" "$rootfs" "$ssh_initramfs" rootfs.tar.gz ssh-root.cpio.gz > SHA256SUMS
fi
rm -rf ssh-root
if [[ $build_only == 1 ]]; then
    echo "Built initramfs: $PWD/ssh-root.cpio.gz"
    exit 0
fi

opts=(-F /dev/null -o "Port=$port" -o BatchMode=yes -o IdentitiesOnly=yes
      -o IdentityAgent=none -o UserKnownHostsFile="$PWD/known_hosts"
      -o GlobalKnownHostsFile=/dev/null -o StrictHostKeyChecking=yes -o ConnectTimeout=5)
remote=root@127.0.0.1
vm=
cleanup() {
    if [[ -n $vm ]]; then
        kill "$vm" 2>/dev/null || :
        wait "$vm" 2>/dev/null || :
    fi
}
trap cleanup EXIT

start_vm() {
    local name=$1 console=ttyAMA0 cpus=4
    if [[ $name == managed ]]; then
        console=
        cpus=8
    fi
    timeout -k 2s 240s "${QEMU:-qemu-system-aarch64}" -machine virt,gic-version=3 \
        -cpu cortex-a53 -smp "$cpus" -m 768M -nodefaults -display none -monitor none -no-reboot \
        -serial "file:$name.serial.log" -kernel "$image" -initrd ssh-root.cpio.gz \
        -append "console=$console rdinit=/init systemd.unit=multi-user.target systemd.firstboot=0 systemd.mask=serial-getty@ttyAMA0.service panic=10" \
        -netdev "user,id=n,net=192.168.249.0/24,host=192.168.249.1,hostfwd=tcp:127.0.0.1:$port-192.168.249.2:22" \
        -device virtio-net-device,netdev=n > "$name.qemu.log" 2>&1 &
    vm=$!
}

wait_ssh() {
    local name=$1 deadline=$((SECONDS + 60))
    until timeout 8s ssh "${opts[@]}" -i "$client" "$remote" 'id -u; uname -m' \
        > "$name.initial-ssh.log" 2> "$name.ssh.log"; do
        if (( SECONDS >= deadline )) || ! kill -0 "$vm" 2>/dev/null; then
            cat "$name.qemu.log" "$name.ssh.log" >&2
            tail -30 "$name.serial.log" >&2
            return 1
        fi
        sleep 1
    done
    [[ $(cat "$name.initial-ssh.log") == $'0\naarch64' ]]
}

deliver_rootfs() {
    timeout 120s scp "${opts[@]}" -i "$client" rootfs.tar.gz rootfs.sha256 "$remote:/tmp/"
    local rc=0
    timeout 10s ssh "${opts[@]}" -i "$client" "$remote" 'touch /run/rootfs.ready' || rc=$?
    [[ $rc == 0 || $rc == 255 ]]
}

wait_post_switch_ssh() {
    local name=$1 deadline=$((SECONDS + 90))
    local probe='set -eu; test "$(cat /proc/1/comm)" = systemd; test -f /run/konos-trixie-ram-ok; cat /sys/devices/system/cpu/online; cat /run/konos-trixie-ram-ok; systemctl is-active systemd-udevd.service; systemctl is-active konos-ram-ssh.service; systemctl is-active konos-ram-fallback.service'
    until timeout 8s ssh "${opts[@]}" -i "$client" "$remote" "$probe" \
        > "$name.post-switch-ssh.log" 2> "$name.ssh.log"; do
        if (( SECONDS >= deadline )) || ! kill -0 "$vm" 2>/dev/null; then
            cat "$name.qemu.log" "$name.ssh.log" >&2
            tail -40 "$name.serial.log" >&2
            return 1
        fi
        sleep 1
    done
    grep -Fx konos-trixie-ram-ok "$name.post-switch-ssh.log"
    [[ $(grep -c '^active$' "$name.post-switch-ssh.log") == 3 ]]
    if [[ $name == managed ]]; then
        grep -Fx 0-7 "$name.post-switch-ssh.log"
        timeout 8s ssh "${opts[@]}" -i "$client" "$remote" \
            'if true 2>/dev/null > /dev/console; then exit 1; fi; dmesg --notime' > managed.kernel.log
    else
        grep -Fx 0-3 "$name.post-switch-ssh.log"
    fi
}

wait_for_reset() {
    local name=$1 seconds=$2 rc=0
    timeout -k 2s "$seconds"s tail --pid="$vm" -f /dev/null || rc=$?
    if (( rc != 0 )); then
        cat "$name.qemu.log" >&2
        tail -40 "$name.serial.log" >&2
        return "$rc"
    fi
    wait "$vm" || rc=$?
    vm=
    (( rc == 0 )) || return "$rc"
    tr -d '\r' < "$name.serial.log" > "$name.serial.txt"
    local log=$name.serial.txt
    if [[ $name == managed ]]; then log=managed.kernel.log; fi
    grep -Fx konos-stage-network-ok "$log"
    grep -Fx konos-stage-ssh-ready "$log"
    grep -Fx konos-stage-hash-verified "$log"
    grep -Fx konos-stage-switching-root "$log"
    if [[ $name == managed ]]; then return 0; fi
    grep -Ex '(sh\[[0-9]+\]: )?konos-trixie-ram-ok' "$name.serial.txt"
    grep -F 'reboot: Restarting system' "$name.serial.txt"
}

start_vm managed
wait_ssh managed
deliver_rootfs
wait_post_switch_ssh managed
# Exercise the 15-minute timer's payload before the short QEMU reboot.
timeout 15s ssh "${opts[@]}" -i "$client" "$remote" 'systemctl start systemd-tmpfiles-clean.service'
head -c 65536 /dev/urandom > post-switch-upload
timeout 15s scp "${opts[@]}" -i "$client" post-switch-upload "$remote:/tmp/konos-post-switch"
timeout 15s scp "${opts[@]}" -i "$client" "$remote:/tmp/konos-post-switch" post-switch-download
cmp post-switch-upload post-switch-download
rc=0
timeout 10s ssh "${opts[@]}" -i "$client" "$remote" 'systemctl reboot --no-block' > managed-reboot.log 2>&1 || rc=$?
[[ $rc == 0 || $rc == 255 ]]
wait_for_reset managed 30

start_vm fallback
wait_ssh fallback
deliver_rootfs
wait_post_switch_ssh fallback
wait_for_reset fallback 120
grep -Fx konos-ram-fallback-trigger fallback.serial.txt
echo 'QEMU: SSH rootfs delivery, Debian switch_root, key-only SSH/SFTP, managed reboot and fallback reset passed'
