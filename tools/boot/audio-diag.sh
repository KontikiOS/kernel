#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Read-only audio subsystem diagnostic snapshot for Kon-Tiki 2 (SDM636).

set -u

echo "=== Kon-Tiki 2 Audio Bring-Up Snapshot ==="
date -u 2>/dev/null || true
uname -a

echo "--- Kernel DT model / compatible ---"
tr '\0' ' ' < /proc/device-tree/model 2>/dev/null || true
echo
tr '\0' ' ' < /proc/device-tree/compatible 2>/dev/null || true
echo

echo "--- Remoteproc (ADSP) ---"
for r in /sys/class/remoteproc/remoteproc*; do
    [ -e "$r" ] || continue
    echo "$r: name=$(cat "$r/name" 2>/dev/null) state=$(cat "$r/state" 2>/dev/null) fw=$(cat "$r/firmware" 2>/dev/null)"
done

echo "--- LPASS SMMU / GLINK / APR / PD Mapper ---"
ls -la /sys/bus/platform/devices/5100000.iommu /sys/bus/rpmsg/devices /sys/bus/apr/devices 2>/dev/null || true
ls -la /sys/bus/auxiliary/devices/*pd* 2>/dev/null || true

echo "--- I2C4 & AW88194 (0x34) ---"
ls -la /sys/bus/i2c/devices/*0034* /sys/bus/i2c/drivers/aw88194 2>/dev/null || true
cat /sys/bus/i2c/devices/*0034*/modalias 2>/dev/null || true

echo "--- TLMM GPIO 65 (reset) & pinctrl ---"
grep -E "gpio-?65|aw88194|sec_mi2s" /sys/kernel/debug/gpio /sys/kernel/debug/pinctrl/*/pinmux-pins 2>/dev/null || true

echo "--- ALSA Cards & PCMs ---"
cat /proc/asound/cards 2>/dev/null || echo "no /proc/asound/cards"
cat /proc/asound/pcm 2>/dev/null || true
for card in /proc/asound/card*; do
    [ -d "$card" ] || continue
    echo "$card:"
    cat "$card/id" 2>/dev/null || true
done

echo "--- Shared Regulator Snapshot (pm660_s5 / pm660_l6 / pm660_s4) ---"
for reg in /sys/class/regulator/regulator.*; do
    [ -e "$reg/name" ] || continue
    name=$(cat "$reg/name" 2>/dev/null)
    case "$name" in
        *s4*|*s5*|*l6*|*bob*|*vph*)
            echo "$reg ($name): state=$(cat "$reg/state" 2>/dev/null) uV=$(cat "$reg/microvolts" 2>/dev/null) users=$(cat "$reg/num_users" 2>/dev/null)"
            ;;
    esac
done

echo "--- Recent Audio / ADSP / AW88194 dmesg ---"
dmesg | grep -iE "adsp|remoteproc|glink|apr|pd_mapper|q6afe|q6asm|q6adm|sm8250|sdm660|aw88194|asoc|snd|lpass|5100000" | tail -n 80 || true
