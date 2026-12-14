#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Build an unsigned legacy v0 mainline Image.gz-dtb boot image from pinned stock geometry."""

import argparse
import hashlib
from pathlib import Path
import struct
import zlib

from build_ram_probe import STOCK, checked, pack_v0


MAINLINE_CMDLINE = b'rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10'


def validate_image_gz(data):
    """Verify gzip-compressed ARM64 Linux Image header and trailing-clean stream."""
    if not data.startswith(b'\x1f\x8b'):
        raise ValueError('Image.gz must start with gzip magic')
    decomp = zlib.decompressobj(31)
    image = decomp.decompress(data, (64 << 20) + 1)
    if not decomp.eof or decomp.unused_data or len(image) > (64 << 20):
        raise ValueError('invalid or oversized Image.gz stream')
    if len(image) < 64 or image[56:60] != b'ARMd':
        raise ValueError('decompressed kernel lacks ARM64 Image magic')
    return data


def validate_dtb(data):
    """Verify single FDT blob header and exact total size."""
    if len(data) < 40 or data[:4] != b'\xd0\x0d\xfe\xed':
        raise ValueError('invalid FDT magic')
    total_size, = struct.unpack_from('>I', data, 4)
    if total_size != len(data):
        raise ValueError('FDT totalsize mismatch')
    return data


def build_image_gz_dtb(image_gz, dtb):
    """Concatenate validated Image.gz and FDT blob in Qualcomm Image.gz-dtb order."""
    return validate_image_gz(image_gz) + validate_dtb(dtb)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stock_boot', type=Path)
    p.add_argument('image_gz', type=Path)
    p.add_argument('dtb', type=Path)
    p.add_argument('output', type=Path, help='new local output directory')
    p.add_argument('--ramdisk', type=Path, help='optional external gzip initramfs')
    p.add_argument('--cmdline-extra', default='', help='optional extra kernel cmdline tokens')
    args = p.parse_args()
    try:
        stock = checked(args.stock_boot, STOCK, 16 << 20)
        image_gz = args.image_gz.read_bytes()
        dtb = args.dtb.read_bytes()
        ramdisk = args.ramdisk.read_bytes() if args.ramdisk else b''
        if ramdisk and not ramdisk.startswith(b'\x1f\x8b'):
            raise ValueError('external ramdisk must be gzip-compressed')
        payload = build_image_gz_dtb(image_gz, dtb)
        cmdline = MAINLINE_CMDLINE
        if args.cmdline_extra.strip():
            cmdline = cmdline + b' ' + args.cmdline_extra.strip().encode('ascii')
        boot_img = pack_v0(stock, ramdisk, kernel=payload, cmdline=cmdline)
        args.output.mkdir(mode=0o700)
        for name, blob in (('Image.gz-dtb', payload), ('konos-mainline-probe.img', boot_img)):
            path = args.output / name
            with path.open('xb') as f:
                f.write(blob)
            print(f'{hashlib.sha256(blob).hexdigest()}  {path}')
    except (OSError, ValueError, zlib.error) as e:
        p.exit(1, f'Build failed: {e}\n')


if __name__ == '__main__':
    main()
