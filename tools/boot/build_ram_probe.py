#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Build the unsigned, RAM-only Kon-Tiki 2 BusyBox probe from pinned inputs."""

import argparse
import gzip
import hashlib
from pathlib import Path
import stat
import struct


STOCK = 'bfb6f6e53c33ca32d488510dde49cc7be3fd5b6cf6bb78e3ededebf21782c1be'
BUSYBOX = '7d93682be37cf6ed46699f6fff546b80bf133cf8ec342c2d04bc23387f78bc34'


def checked(path, expected, limit):
    with path.open('rb') as f:
        data = f.read(limit + 1)
    if len(data) > limit or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'unexpected input: {path.name}')
    return data


def pad(data, alignment):
    return data + bytes(-len(data) % alignment)


def initramfs(init, busybox, extra=()):
    ram = bytearray()

    def item(name, mode, content=b'', major=0, minor=0):
        name = name.encode('ascii') + b'\0'
        values = (len(ram) + 1, mode, 0, 0, 1, 0, len(content),
                  0, 0, major, minor, len(name), 0)
        ram.extend(pad(b'070701' + ''.join(f'{v:08x}' for v in values).encode('ascii') + name, 4))
        ram.extend(pad(content, 4))

    for name in ('bin', 'dev', 'proc', 'sys', 'www'):
        item(name, stat.S_IFDIR | 0o755)
    item('dev/console', stat.S_IFCHR | 0o600, major=5, minor=1)
    item('dev/null', stat.S_IFCHR | 0o666, major=1, minor=3)
    item('bin/busybox', stat.S_IFREG | 0o755, busybox)
    item('init', stat.S_IFREG | 0o755, init)
    item('httpd.conf', stat.S_IFREG | 0o644, b'A:192.168.249.1\nD:*\n')
    for entry in extra:
        item(*entry)
    item('TRAILER!!!', 0)
    return gzip.compress(ram, mtime=0)


def pack_v0(stock, ramdisk, kernel=None, extra_args=b' rdinit=/init konos_probe=1', cmdline=None):
    """Repack a Kon-Tiki 2 legacy v0 boot image with a custom ramdisk and optional kernel payload."""
    ksize, _, rsize, _, second, _, _, page, version = struct.unpack_from('<9I', stock, 8)
    if stock[:8] != b'ANDROID!' or (page, version, rsize, second) != (4096, 0, 0, 0):
        raise ValueError('expected Kon-Tiki 2 legacy v0 stock boot')
    header = bytearray(stock[:page])
    if kernel is None:
        kernel = stock[page:page + ksize]
        if len(kernel) != ksize:
            raise ValueError('missing stock kernel payload')
    if not kernel.startswith(b'\x1f\x8b'):
        raise ValueError('expected gzip-compressed kernel payload')
    args = bytes(header[64:576]).split(b'\0', 1)[0] + extra_args if cmdline is None else cmdline
    if len(args) >= 512 or any(header[608:1632]):
        raise ValueError('unexpected stock command line layout')
    header[64:576] = args.ljust(512, b'\0')
    struct.pack_into('<I', header, 8, len(kernel))
    struct.pack_into('<I', header, 16, len(ramdisk))
    # Legacy mkbootimg ID: hash each payload followed by its LE32 length.
    ident = hashlib.sha1()
    for blob in (kernel, ramdisk, b''):
        ident.update(blob)
        ident.update(struct.pack('<I', len(blob)))
    header[576:608] = ident.digest().ljust(32, b'\0')
    # Deliberately omit the OEM signature for the different payload.
    return header + pad(kernel, page) + pad(ramdisk, page)


def pack(stock, ramdisk):
    """Pack the stock Kon-Tiki 2 kernel with a new ramdisk."""
    return pack_v0(stock, ramdisk)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('stock', type=Path)
    p.add_argument('busybox', type=Path)
    p.add_argument('output', type=Path, help='new local output directory')
    args = p.parse_args()
    try:
        stock = checked(args.stock, STOCK, 16 << 20)
        busybox = checked(args.busybox, BUSYBOX, 4 << 20)
        init = Path(__file__).with_name('ram-init.sh').read_bytes()
        ramdisk = initramfs(init, busybox)
        image = pack(stock, ramdisk)
        args.output.mkdir(mode=0o700)
        for name, data in (('initramfs.cpio.gz', ramdisk), ('konos-ram-probe.img', image)):
            path = args.output / name
            with path.open('xb') as f:
                f.write(data)
            print(f'{hashlib.sha256(data).hexdigest()}  {path}')
    except (OSError, ValueError) as e:
        p.exit(1, f'Build failed: {e}\n')


if __name__ == '__main__':
    main()
