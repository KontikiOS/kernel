#!/bin/busybox sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

export PATH=/bin
bb=/bin/busybox
# Record entry independently of the USB transport, including in QEMU.
printf 'konos-ram-probe-v1 pid=%s uid=%s\n' "$$" "$("$bb" id -u)" > /dev/console
# Reboot even if the USB link never comes up; nothing on eMMC is mounted.
( "$bb" sleep 100; "$bb" reboot -nf ) &
watchdog=$!
# PID 1 must not exit if setup fails or httpd stops.
trap 'wait "$watchdog"; while :; do "$bb" sleep 60; done' EXIT
set -e
"$bb" mount -t proc -o nosuid,nodev,noexec proc /proc
"$bb" mount -t sysfs -o nosuid,nodev,noexec sysfs /sys
"$bb" mount -t configfs -o nosuid,nodev,noexec configfs /sys/kernel/config

g=/sys/kernel/config/usb_gadget/konos
"$bb" mkdir "$g"
cd "$g"
# Development-only IDs on the local USB cable, not for shipping hardware.
echo 0x1d6b > idVendor
echo 0x0104 > idProduct
"$bb" mkdir strings/0x409 configs/c.1 functions/ncm.usb0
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
[ "$#" = 1 ] && [ -e "$1" ] || exit 1
echo "${1##*/}" > UDC
iface=$("$bb" cat functions/ncm.usb0/ifname)
"$bb" ifconfig "$iface" 192.168.249.2 netmask 255.255.255.252 up
if [ -x /bin/start-ssh ]; then
    /bin/start-ssh || echo 'konos: SSH setup failed' > /dev/console
fi

{
    echo konos-ram-probe-v1
    printf 'pid=%s uid=%s kernel=%s\n' "$$" "$("$bb" id -u)" "$("$bb" uname -r)"
    for arg in skip_initramfs konos_probe=1; do
        if "$bb" grep -Eq "(^| )$arg( |$)" /proc/cmdline; then
            printf '%s present\n' "$arg"
        fi
    done
} > /www/index.html
"$bb" httpd -f -p 192.168.249.2:8080 -h /www -c /httpd.conf
