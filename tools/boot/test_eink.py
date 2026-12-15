# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline tests for the Kon-Tiki 2 E-Ink stack (no device, no private files).

Covers the host SEPDC tools (WBF parser + wire renderer, tools/boot/eink/)
with a synthetic waveform, and the fail-closed invariants of the kernel
link driver patch (0015): only ENABLE (0x09) may be written to the
MAX17135, HV defaults off and can never arm without a DT VCOM expectation.
"""
import hashlib
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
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
    crc = zlib.crc32(b'\0\0\0\0')
    crc = zlib.crc32(memoryview(buf)[4:], crc) & 0xFFFFFFFF
    struct.pack_into('<I', buf, 0, crc)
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

    def test_header_crc_and_rejections(self):
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(b'\x00' * 16)
        bad = bytearray(synthetic_wbf())
        struct.pack_into('<I', bad, 4, 9999)  # declared size lies
        crc = zlib.crc32(b'\0\0\0\0')
        crc = zlib.crc32(memoryview(bad)[4:], crc) & 0xFFFFFFFF
        struct.pack_into('<I', bad, 0, crc)
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(bytes(bad))
        bitflip = bytearray(synthetic_wbf())
        bitflip[100] ^= 1
        with self.assertRaises(wbf.WbfError) as ctx:
            wbf.Wbf(bytes(bitflip))
        self.assertIn('CRC-32', str(ctx.exception))
        with self.assertRaises(wbf.WbfError):
            wbf.Wbf(synthetic_wbf()).decode(7, 0)

    def test_extract_refuses_bad_table_checksum(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / 'bad.wbf'
            out = Path(d) / 'out.bin'
            src.write_bytes(synthetic_wbf(corrupt_checksum=True))
            r = subprocess.run([sys.executable, str(HERE / 'eink' / 'wbf.py'),
                                'extract', str(src), '0', '0', str(out)],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 2, r.stderr)
            self.assertFalse(out.exists())


class TestEpdcRender(unittest.TestCase):
    def _lut(self):
        # phase 1 when darkening (new < old), else 0; one frame.
        return bytes(1 if (i // 32) < (i % 32) else 0 for i in range(1024))

    def test_geometry_constants(self):
        # K2 factory /eink-timings through the factory onyx_epdc_set_timing()
        self.assertEqual((epdc.K2.lsl, epdc.K2.lbl, epdc.K2.lel, epdc.K2.ldl), (15, 10, 66, 234))
        self.assertEqual((epdc.K2.fsl, epdc.K2.fbl, epdc.K2.fel), (1, 4, 14))
        self.assertEqual(epdc.DATA0, 1655)
        self.assertEqual(epdc.LINE_WORDS, 325)
        self.assertEqual(epdc.WORDS, 325 * 1423)

    def test_template_matches_factory_code_and_glassine(self):
        # Oracles, computed offline (EINK_ARCHITECTURE_AUDIT.md, section 3.3):
        # K2: the factory kernel's onyx_epdc_set_timing() +
        #     ebc_set_timing_buf_16bits_v1() machine code, executed with the
        #     K2 DTB /eink-timings values;
        # NA1: GlassineOS epd_template() (C, hardware-tested on the Note Air)
        #     and the same factory machine code with the Note Air values.
        want = {
            'k2': 'd7b6cde13b298820f3c199062490d4a9382c1fa23278e35ec61a56e496737e68',
            'na1': '534a978825ccac136d22f6a69b09a6aac2476035a6c638fcc692066bf46475e3',
        }
        for name, t in (('k2', epdc.K2), ('na1', epdc.NA1)):
            words = epdc.control_template(t)
            got = hashlib.sha256(struct.pack(f'<{t.words}I', *words)).hexdigest()
            self.assertEqual(got, want[name], name)

    def test_k2_gate_clock_default_window(self):
        # no gdck_sta/lgonl in the K2 DTB: the factory falls back to
        # GDCLK on words [line/8, line) of every scanned line
        words = epdc.control_template(epdc.K2)
        line = [w & epdc.GDCLK for w in words[2 * 325:3 * 325]]
        self.assertEqual(line.index(epdc.GDCLK), 325 >> 3)
        self.assertEqual(sum(1 for w in line if w), 325 - (325 >> 3))

    def test_timing_refuses_unknown_versions(self):
        with self.assertRaises(wbf.WbfError):
            epdc.Timing(**dict(epdc.K2_EINK_TIMINGS, timing_version=1))

    def test_level_mapping_is_panel_16_levels(self):
        self.assertEqual(epdc.level5(0), 0)
        self.assertEqual(epdc.level5(127), 14)
        self.assertEqual(epdc.level5(128), 16)
        self.assertEqual(epdc.level5(255), 30)
        self.assertTrue(all(epdc.level5(g) <= 30 and epdc.level5(g) % 2 == 0
                            for g in range(256)))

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

    def test_dc_stats_sign_and_weighting(self):
        self.assertEqual(epdc.dc_stats(bytes((1, 2, 0, 0) * 256)), [0])
        self.assertEqual(epdc.dc_stats(bytes((1,) * 1024)), [-1024])
        self.assertEqual(epdc.dc_stats(bytes((2,) * 1024)), [1024])
        n = epdc.PANEL_W * epdc.PANEL_H
        white = bytes((255,)) * n
        black = bytes((0,)) * n
        lut = bytearray(1024)
        lut[epdc.level5(255) * 32 + epdc.level5(0)] = 1  # white <- black
        self.assertEqual(epdc.dc_stats(bytes(lut), black, white), [-n])
        self.assertEqual(epdc.dc_stats(bytes(lut), black, white, zero_diagonal=True), [-n])
        diag = bytearray(1024)
        diag[epdc.level5(255) * 32 + epdc.level5(255)] = 1
        self.assertEqual(epdc.dc_stats(bytes(diag), white, white), [-n])
        self.assertEqual(epdc.dc_stats(bytes(diag), white, white, zero_diagonal=True), [0])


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

    def test_enable_requires_bridge_and_enabled_link_clocks(self):
        self.assertIn('if (!ctx->bridge_up) {', self.src)
        self.assertIn('__clk_is_enabled(ctx->pclk)', self.src)
        self.assertIn('__clk_is_enabled(ctx->byte)', self.src)
        self.assertIn('DSI link clocks missing from DT: rails stay off', self.src)
        self.assertIn('DSI byte clock %lu Hz', self.src)

    def test_power_good_timeout_is_always_fatal(self):
        self.assertIn('no power good within', self.src)
        self.assertIn('MAX17135 no power good within %u ms (FAULT 0x%x): refusing HV', self.src)
        self.assertNotIn('!(v & BIT(7))', self.src)

    def test_preflight_reads_all_before_refusing_and_no_new_writes(self):
        self.assertIn('MAX17135 id=0x%02x rev=0x%02x DVR=0x%02x ENABLE=0x%02x FAULT=0x%02x temp=%d', self.src)
        self.assertIn('MAX17135 timing%d = %d (stock %d)', self.src)
        # rails-off must verify the state and retry the backstop on failure
        self.assertIn('static int k2_rails_down(', self.src)
        self.assertIn('k2_rails_down_retry', self.src)
        self.assertIn('MAX17135 rails off NOT confirmed', self.src)
        self.assertIn('MAX17135 ENABLE read before V3P3 failed', self.src)
        self.assertIn('MAX17135 ENABLE=0x%x before V3P3', self.src)
        # cleanup paths turn HV and bridge off, and wakeup/VCOM_CTRL are held low
        self.assertIn('k2_bridge_down(ctx);', self.src.split('static void k2_link_shutdown')[1])
        self.assertIn('devm_gpiod_get_optional(dev, "pmic-wakeup", GPIOD_OUT_LOW)', self.src)
        self.assertIn('devm_gpiod_get_optional(dev, "pmic-vcom-ctrl", GPIOD_OUT_LOW)', self.src)

    def test_k2_wire_mode_and_hv_param(self):
        self.assertIn('#define K2_LINE_WORDS\t325', self.src)
        self.assertIn('.hdisplay = K2_LINE_WORDS,', self.src)
        self.assertNotIn('.hdisplay = 285', self.src)
        self.assertIn('module_param(hv, bool, 0444);', self.src)

    def test_outputs_only_after_rails_and_off_needs_readback(self):
        enable = self.src.split('static int k2_link_enable(')[1].split('static int k2_link_disable(')[0]
        # MD0 is raised exactly once, in the hv branch, after k2_rails_up() succeeded
        self.assertEqual(enable.count('gpiod_set_value_cansleep(ctx->mode0, 1)'), 1)
        self.assertLess(enable.index('k2_rails_up(ctx)'), enable.index('gpiod_set_value_cansleep(ctx->mode0, 1)'))
        disable = self.src.split('static int k2_link_disable(')[1].split('static int k2_link_unprepare(')[0]
        self.assertLess(disable.index('gpiod_set_value_cansleep(ctx->mode0, 0)'), disable.index('k2_rails_down(ctx)'))
        down = self.src.split('static int k2_rails_down(')[1].split('static void k2_rails_down_retry(')[0]
        self.assertNotIn('rails off by V3P3 removal', down)
        self.assertIn('if (!bits_off) {', down)
        self.assertIn('if (ctx->v3p3_on) {', down)

    def test_rails_down_attempts_both_clears_and_keeps_state_on_errors(self):
        down = self.src.split('static int k2_rails_down(')[1].split('static void k2_rails_down_retry(')[0]
        self.assertIn('if (max_enable_bits(ctx, 0, MAX_VCOM_EN))', down)
        self.assertIn('if (max_enable_bits(ctx, 0, MAX_EN))', down)
        self.assertIn('if (ret || disable_ret || ctx->v3p3_on)', down)
        self.assertIn('ctx->v3p3_on = false;', down)
        self.assertNotIn('if (ret || disable_ret)\n\t\tdev_warn', down)
        hv0 = self.src.split('hv=0: rails stay off; MAX17135 pre-flight')[0]
        self.assertIn('ctx->v3p3_on = true;', hv0)
        self.assertIn('hv=0: V3P3 off failed: retrying', self.src)

    def test_teardown_clears_md0_and_rearms_on_unconfirmed_rails(self):
        for start, end in (
            ('static int k2_link_unprepare(', 'static const struct drm_panel_funcs'),
            ('static void k2_link_remove(', 'static void k2_link_shutdown'),
            ('static void k2_link_shutdown(', 'static const struct of_device_id'),
        ):
            body = self.src.split(start, 1)[1].split(end, 1)[0]
            clear = body.find('gpiod_set_value_cansleep(ctx->mode0, 0)')
            down = body.find('k2_rails_down(ctx)')
            self.assertNotEqual(clear, -1, start)
            self.assertLess(clear, down, start)
            self.assertIn('mod_delayed_work', body, start)
        for start, end in (('static void k2_link_remove(', 'static void k2_link_shutdown'),
                           ('static void k2_link_shutdown(', 'static const struct of_device_id')):
            body = self.src.split(start, 1)[1].split(end, 1)[0]
            self.assertRegex(body, r'if \(k2_rails_down\(ctx\)\) \{[^}]*return;[^}]*\}')

    def test_probe_propagates_real_errors(self):
        probe = self.src.split('static int k2_link_probe(')[1].split('static void k2_link_remove(')[0]
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->osc), "osc gpio', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->mode0), "mode0 gpio', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->reset), "reset gpio', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->vdd1v8)', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->vddio)', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->v3p3)', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->pclk)', probe)
        self.assertIn('dev_err_probe(dev, PTR_ERR(ctx->byte)', probe)
        self.assertIn('devm_regulator_get_optional', probe)
        self.assertNotIn('dev_err_probe(dev, -EINVAL, "gpios', probe)
        self.assertNotIn('dev_err_probe(dev, -EPROBE_DEFER, "supplies', probe)
        self.assertNotIn('dev_err_probe(dev, -EPROBE_DEFER, "link clocks', probe)

    def test_dsi_post_disable_patch_is_series(self):
        patch = (PATCH_DIR / '0017-drm-msm-dsi-post-disable-only-powered.patch').read_text()
        self.assertIn('bool link_powered;', patch)
        self.assertIn('if (!msm_dsi->link_powered)', patch)
        self.assertIn('link_powered = false;', patch)


if __name__ == '__main__':
    unittest.main()
