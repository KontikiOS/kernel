#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
#
# Read-only wireless & Bluetooth diagnostic snapshot for Kon-Tiki 2 (Debian 13).

set -eu

echo "=== KontikiOS Wireless Diagnostic Snapshot ==="
date -u +"%Y-%m-%dT%H:%M:%SZ" || true
uname -a

echo "\n--- Device Tree ---"
for p in /proc/device-tree/model /proc/device-tree/compatible; do
    if [ -r "$p" ]; then
        printf "%s: " "$p"
        tr '\000' ' ' < "$p"
        printf "\n"
    fi
done
for node in \
    "/proc/device-tree/soc@0/remoteproc@4080000/status" \
    "/proc/device-tree/soc@0/wifi@18800000/status" \
    "/proc/device-tree/soc@0/serial@c1af000/status" \
    "/proc/device-tree/soc@0/serial@c1af000/bluetooth/compatible"
do
    if [ -r "$node" ]; then
        printf "%s=" "$node"
        tr '\000' ' ' < "$node"
        printf "\n"
    else
        printf "%s=MISSING\n" "$node"
    fi
done

echo "\n--- Remoteproc & RMTFS ---"
for rp in /sys/class/remoteproc/remoteproc*; do
    [ -e "$rp" ] || continue
    printf "%s: name=%s state=%s\n" \
        "$(basename "$rp")" \
        "$(cat "$rp/name" 2>/dev/null || echo '?')" \
        "$(cat "$rp/state" 2>/dev/null || echo '?')"
done
ls -l /dev/qcom_rmtfs_mem* 2>/dev/null || echo "no /dev/qcom_rmtfs_mem* nodes"

echo "\n--- Qualcomm IPC / QRTR ---"
if [ -r /proc/net/qrtr ]; then
    cat /proc/net/qrtr
fi
if command -v qrtr-lookup >/dev/null 2>&1; then
    qrtr-lookup || true
fi

echo "\n--- Regulators (WCN3990 & Shared Rails) ---"
for r in /sys/class/regulator/regulator.*; do
    [ -e "$r/name" ] || continue
    rname=$(cat "$r/name" 2>/dev/null || true)
    case "$rname" in
        *l5*|*l6*|*l9*|*l13*|*l19*|*s5*|*bob*|*vdd*)
            printf "%s (%s): state=%s uV=%s users=%s\n" \
                "$(basename "$r")" "$rname" \
                "$(cat "$r/state" 2>/dev/null || echo '?')" \
                "$(cat "$r/microvolts" 2>/dev/null || echo '?')" \
                "$(cat "$r/num_users" 2>/dev/null || echo '?')"
            ;;
    esac
done

echo "\n--- RFKILL ---"
if command -v rfkill >/dev/null 2>&1; then
    rfkill list || true
else
    for k in /sys/class/rfkill/rfkill*; do
        [ -e "$k" ] || continue
        printf "%s: type=%s name=%s soft=%s hard=%s\n" \
            "$(basename "$k")" \
            "$(cat "$k/type" 2>/dev/null || echo '?')" \
            "$(cat "$k/name" 2>/dev/null || echo '?')" \
            "$(cat "$k/soft" 2>/dev/null || echo '?')" \
            "$(cat "$k/hard" 2>/dev/null || echo '?')"
    done
fi

echo "\n--- Wi-Fi (netdev / nl80211) ---"
ls -d /sys/class/net/wl* 2>/dev/null || echo "no wlan netdev"
if command -v iw >/dev/null 2>&1; then
    iw dev || true
    iw reg get || true
fi
ip -br addr show 2>/dev/null || true

echo "\n--- Bluetooth (HCI) ---"
ls -d /sys/class/bluetooth/hci* 2>/dev/null || echo "no hci device"
if command -v btmgmt >/dev/null 2>&1; then
    btmgmt info || true
elif command -v hciconfig >/dev/null 2>&1; then
    hciconfig -a || true
fi

echo "\n--- Kernel Logs (filtered) ---"
dmesg 2>/dev/null | grep -iE "remoteproc|q6v5|qrtr|pdm|rmtfs|ath10k|wcn3990|bluetooth|hci|qca|c1af000|smmu" | tail -n 80 || true
