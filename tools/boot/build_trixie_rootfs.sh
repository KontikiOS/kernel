#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Requires a Debian build environment able to execute ARM64 binaries.
# Creates a tar archive, not a disk image.
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC SOURCE_DATE_EPOCH=1797033600
if [[ $# != 1 || -e $1 ]]; then
    echo "Usage: $0 NEW_ROOTFS_TAR" >&2
    exit 2
fi

mmdebstrap --architectures=arm64 --variant=minbase --format=tar \
    --include=systemd-sysv,udev,libnss-systemd,iproute2 \
    --aptopt='APT::Install-Recommends "false"' \
    --aptopt='Acquire::Retries "2"' \
    --customize-hook='for u in apt-daily.timer apt-daily-upgrade.timer getty@tty1.service systemd-timesyncd.service; do ln -sf /dev/null "$1/etc/systemd/system/$u"; done' \
    trixie "$1" \
    'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261212T000000Z/ trixie main'
