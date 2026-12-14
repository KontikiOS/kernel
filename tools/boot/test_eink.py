# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline tests for the Kon-Tiki 2 E-Ink stack (no device, no private files).

Covers the host SEPDC tools (WBF parser + wire renderer, tools/boot/eink/)
with a synthetic waveform, and the fail-closed invariants of the kernel
link driver patch (0015): only ENABLE (0x09) may be written to the
MAX17135, HV defaults off and can never arm without a DT VCOM expectation.
"""
import struct
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / 'eink'))
import epdc  # noqa: E402
import wbf  # noqa: E402

PATCH_DIR = HERE / 'patches'


def _put24(buf, off, val):
    buf[off] = val & 0xFF
    buf[off + 1] = (val >> 8) & 0xFF
    buf[off + 2] = (val >> 16) & 0xFF
    buf[off + 3] = (val & 0xFF) + ((val >> 8) & 0xFF) + ((val >> 16) & 0xFF) & 0xFF


def synthetic_wbf(corrupt_checksum=False):
    """1 mode x 2 temperature bins; literal frame for bin0, RLE frame for bin1."""
    buf = bytearray(512)
    buf[0x17] = 85            # frame-rate byte
    buf[0x25] = 0             # modes - 1
    buf[0x26] = 1             # temperatures - 1
    buf[0x28] = 0xFF          # RLE end marker
    buf[0x29] = 0xFE          # RLE switch marker
    _put24(buf, 0x20, 64)     # mode table at 64
    buf[0x30:0x33] = bytes((0, 10, 20))
    literal = bytes((0xFE,)) + bytes((0x55,)) * 256 + bytes((0xFF,))
    rle = bytes((0x55, 255, 0xFF))
    temp_table = 64 + 4
    stream0 = temp_table + 8
    stream1 = stream0 + len(literal)
    _put24(buf, 64, temp_table)
    _put24(buf, temp_table, stream0)
    _put24(buf, temp_table + 4, stream1)
    buf[stream0:stream0 + len(literal)] = literal
    buf[stream1:stream1 + len(rle)] = rle
    total = stream1 + len(rle)
    del buf[total:]
    struct.pack_into('<I', buf, 4, total)
    if corrupt_checksum:
        buf[64 + 3] ^= 0xFF
    return bytes(buf)


class TestWbfParser(unittest.TestCase):
    def test_header_and_boundaries(self):
        w = wbf.Wbf(synthetic_wbf())
        self.assertEqual((w.modes, w.temperatures, w.frame_rate), (1, 2, 85))
        self.assertEqual(w.boundaries, (0, 10, 20))
        self.assertEqual(w.temperature_index(-5), 0)
        self.assertEqual(w.temperature_index(9), 0)
        self.assertEqual(w.temperature_index(10), 1)
        self.assertEqual(w.temperature_index(99), 1)

    def test_table_checksums(self):
        self.assertEqual(wbf.Wbf(synthetic_wbf()).checksum_errors(), [])
        errors = wbf.Wbf(synthetic_wbf(corrupt_checksum=True)).checksum_errors()
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0][0], 64)

    def test_decode_literal_and_rle(self):
        w = wbf.Wbf(synthetic_wbf())
        lit = w.decode(0, 0)
        rle = w.decode(0, 1)
        self.assertEqual(len(lit), 1024)
        self.assertEqual(set(lit), {1})       # 0x55 -> phases 1,1,1,1
        self.assertEqual(len(rle), 1024)      # 256 repeats of one packed byte
        self.assertEqual(set(rle), {1})

    def test_rejects_bad_inputs(self):
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(b'\x00' * 16)
        bad = bytearray(synthetic_wbf())
        struct.pack_into('<I', bad, 4, 9999)  # declared size lies
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(bytes(bad))
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(synthetic_wbf()).decode(7, 0)


class TestEpdcRender(unittest.TestCase):
    def _lut(self):
        # phase 1 when darkening (new < old), else 0; one frame.
        return bytes(1 if (i // 32) < (i % 32) else 0 for i in range(1024))

    def test_geometry_constants(self):
        self.assertEqual(epdc.DATA0, 1469)
        self.assertEqual(epdc.LINE_WORDS, 285)
        self.assertEqual(epdc.WORDS, 285 * 1423)

    def test_uniform_darkening_fills_data_words(self):
        old = bytes((255,)) * (epdc.PANEL_W * epdc.PANEL_H)
        new = bytes((0,)) * (epdc.PANEL_W * epdc.PANEL_H)
        frame = next(epdc.render_frames(self._lut(), old, new))
        self.assertEqual(len(frame), epdc.WORDS)
        # last panel row lands on the first wire data row (row mirror)
        self.assertEqual(frame[epdc.DATA0] & 0xFFFF, 0x5555)
        self.assertEqual(frame[epdc.DATA0 + 233] & 0xFFFF, 0x5555)
        # control template present above the data bits somewhere in the frame
        self.assertTrue(any(w & epdc.GDCLK for w in frame))
        self.assertTrue(any(w & epdc.GDSP for w in frame))

    def test_row_mirror_single_pixel(self):
        old = bytearray(b'\xff' * (epdc.PANEL_W * epdc.PANEL_H))
        new = bytearray(old)
        new[0] = 0  # panel (x=0, y=0) only
        frame = next(epdc.render_frames(self._lut(), bytes(old), bytes(new)))
        word = frame[epdc.DATA0 + (epdc.PANEL_H - 1) * epdc.LINE_WORDS]
        self.assertEqual(word & 0xFFFF, 0x4000)  # first pixel, MSB position

    def test_zero_diagonal_policy(self):
        lut = bytes((3,) * 1024)
        gray = bytes((128,)) * (epdc.PANEL_W * epdc.PANEL_H)
        kept = next(epdc.render_frames(lut, gray, gray))
        zeroed = next(epdc.render_frames(lut, gray, gray, zero_diagonal=True))
        self.assertEqual(kept[epdc.DATA0] & 0xFFFF, 0xFFFF)
        self.assertEqual(zeroed[epdc.DATA0] & 0xFFFF, 0x0000)

    def test_dc_stats(self):
        self.assertEqual(epdc.dc_stats(bytes((1, 2, 0, 0) * 256)), [0])
        self.assertEqual(epdc.dc_stats(bytes((1,) * 1024)), [1024])


class TestDriverPatchInvariants(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.patch = (PATCH_DIR / '0015-drm-panel-onyx-k2-eink-link.patch').read_text()
        cls.src = '\n'.join(l[1:] for l in cls.patch.splitlines() if l.startswith('+') and not l.startswith('+++'))

    def test_only_enable_register_is_written(self):
        self.assertIn('i2c_smbus_write_byte_data(ctx->pmic, MAX_ENABLE', self.src)
        self.assertNotIn('i2c_smbus_write_byte_data(ctx->pmic, MAX_DVR', self.src)
        self.assertNotIn('MAX_PROGRAM', self.src)
        self.assertNotRegex(self.src, r'i2c_smbus_write[^)]*0x0[cC]\b')
        self.assertNotRegex(self.src, r'i2c_smbus_write[^)]*MAX_TIMING')

    def test_hv_defaults_off_and_needs_dt_expectation(self):
        self.assertIn('static bool hv;', self.src)
        self.assertIn('ctx->expected_dvr = -1;', self.src)
        self.assertIn('"onyx,expected-vcom-dvr"', self.src)
        self.assertIn('refusing HV', self.src)

    def test_k2_bridge_table_values(self):
        self.assertIn('{ 0x0164, 0x29 }', self.src)
        self.assertIn('{ 0x0168, 0x29 }', self.src)
        self.assertIn('{ 0x0114, 0x8 }', self.src)
        self.assertIn('{ 0x0470, 0xfc820000 }', self.src)
        self.assertNotIn('0x6c420000', self.src)  # that is the Note Air word


if __name__ == '__main__':
    unittest.main()
