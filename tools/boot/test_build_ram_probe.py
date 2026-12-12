# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

import gzip
from pathlib import Path
import stat
import struct
import unittest

from build_ram_probe import initramfs, pack


class RamProbeTest(unittest.TestCase):
    def test_archive_has_executable_init_and_console(self):
        init = Path(__file__).with_name('ram-init.sh').read_bytes()
        archive = gzip.decompress(initramfs(init, b'fake-busybox'))
        entries = {}
        pos = 0
        while pos < len(archive):
            self.assertEqual(archive[pos:pos + 6], b'070701')
            fields = [int(archive[pos + i:pos + i + 8], 16) for i in range(6, 110, 8)]
            name_end = pos + 110 + fields[11]
            name = archive[pos + 110:name_end - 1]
            start = (name_end + 3) & ~3
            end = start + fields[6]
            entries[name] = (fields[1], fields[9:11], archive[start:end])
            pos = (end + 3) & ~3
        self.assertEqual(entries[b'init'], (stat.S_IFREG | 0o755, [0, 0], init))
        self.assertEqual(entries[b'dev/console'][:2], (stat.S_IFCHR | 0o600, [5, 1]))
        self.assertEqual(list(entries)[-1], b'TRAILER!!!')

    def test_image_changes_only_ramdisk_and_header_metadata(self):
        kernel = b'\x1f\x8b' + b'K' * 4101
        hdr = bytearray(4096)
        hdr[:8] = b'ANDROID!'
        struct.pack_into('<9I', hdr, 8, len(kernel), 32768, 0, 16777216, 0, 0, 256, 4096, 0)
        img = pack(hdr + kernel + b'stock-signature', b'abc')
        self.assertEqual(img[4096:4096 + len(kernel)], kernel)
        self.assertEqual(img[12288:12291], b'abc')
        self.assertEqual(struct.unpack_from('<I', img, 16), (3,))
        self.assertIn(b'rdinit=/init', img[:512])
        self.assertNotIn(b'stock-signature', img)
        self.assertEqual(len(img), 16384)
        hdr[:8] = b'badboot!'
        with self.assertRaises(ValueError):
            pack(hdr + kernel, b'abc')
