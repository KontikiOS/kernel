#!/bin/busybox sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

set -eu
bb=/bin/busybox
"$bb" mount -t devtmpfs -o nosuid,noexec devtmpfs /dev
"$bb" mkdir -p /dev/pts
"$bb" mount -t devpts -o nosuid,noexec,mode=0600,ptmxmode=0666 devpts /dev/pts
"$bb" --install -s /bin
exec /usr/sbin/dropbear -E -s -j -k -m -p 192.168.249.2:22 -r /etc/dropbear/host_key
