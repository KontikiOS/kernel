#!/bin/busybox sh
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# No persistent storage is mounted; a normal reset hands control back to ABL.
exec /bin/busybox reboot -nf
