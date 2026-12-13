#!/bin/sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
# Minimal ALSA mixer initialization for ONYX BOOX Kon-Tiki 2 internal speaker
# (Linux 6.12 QDSP6 MultiMedia1 -> SEC_MI2S_RX -> AW88194 @ 0x34).

set -eu

CARD="${1:-}"
if [ -z "$CARD" ]; then
    CARD=$(awk '/sdm660|Kon-Tiki/{gsub(/\[|\].*/, "", $1); print $1; exit}' /proc/asound/cards 2>/dev/null || true)
fi

if [ -z "$CARD" ]; then
    echo "No Kon-Tiki 2 / sdm660 ALSA card found in /proc/asound/cards" >&2
    exit 1
fi

amixer -q -c "$CARD" cset "name='SEC_MI2S_RX Audio Mixer MultiMedia1'" 1
echo "Configured ALSA card $CARD: SEC_MI2S_RX Audio Mixer MultiMedia1 = 1"
