# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

import gzip
import struct
import unittest

from build_mainline_boot import MAINLINE_CMDLINE, build_image_gz_dtb, validate_dtb, validate_image_gz
from build_ram_probe import pack_v0


def fake_arm64_image_gz():
    raw = bytearray(128)
    raw[56:60] = b'ARMd'
    return gzip.compress(bytes(raw), mtime=0)


def fake_dtb():
    blob = bytearray(48)
    blob[:4] = b'\xd0\x0d\xfe\xed'
    struct.pack_into('>I', blob, 4, len(blob))
    return bytes(blob)


class MainlineBootTest(unittest.TestCase):
    def test_validates_image_gz_and_dtb(self):
        img_gz = fake_arm64_image_gz()
        dtb = fake_dtb()
        payload = build_image_gz_dtb(img_gz, dtb)
        self.assertEqual(payload, img_gz + dtb)
        self.assertEqual(validate_image_gz(img_gz), img_gz)
        self.assertEqual(validate_dtb(dtb), dtb)

        with self.assertRaises(ValueError):
            validate_image_gz(gzip.compress(b'not-arm64', mtime=0))
        with self.assertRaises(ValueError):
            validate_dtb(dtb + b'\0')

    def test_packs_mainline_legacy_v0_with_embedded_initramfs(self):
        stock_kernel = b'\x1f\x8b' + b'S' * 4100
        hdr = bytearray(4096)
        hdr[:8] = b'ANDROID!'
        struct.pack_into('<9I', hdr, 8, len(stock_kernel), 32768, 0, 16777216, 0, 0, 256, 4096, 0)
        stock = bytes(hdr) + stock_kernel + b'\0' * (4096 - (len(stock_kernel) % 4096))

        payload = build_image_gz_dtb(fake_arm64_image_gz(), fake_dtb())
        out = pack_v0(stock, b'', kernel=payload, cmdline=MAINLINE_CMDLINE)
        ksize, kaddr, rsize, _, _, _, _, page, ver = struct.unpack_from('<9I', out, 8)
        self.assertEqual((ksize, kaddr, rsize, page, ver), (len(payload), 32768, 0, 4096, 0))
        self.assertEqual(out[4096:4096 + len(payload)], payload)
        self.assertEqual(out[64:576].split(b'\0', 1)[0], MAINLINE_CMDLINE)
        self.assertNotIn(b'earlycon=msm_serial_dm', out[:576])
