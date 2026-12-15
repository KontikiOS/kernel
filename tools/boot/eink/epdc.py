#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Software EPDC (SEPDC) wire-frame renderer for the Kon-Tiki 2 E-Ink link.

Host-side only: computes the drive frames the panel driver expects on the
wire from a WBF waveform and two grayscale planes. It never opens a device,
never touches /dev/dri, /dev/i2c-* or sysfs. Output is a raw little-endian
uint32 stream (325 words/line x 1423 lines per frame), ready to compare
against a future on-device capture byte-for-byte.

The wire geometry and control template are derived from the factory
/eink-timings exactly as the factory kernel's onyx_epdc_set_timing() and
ebc_set_timing_buf_16bits_v1() do (VERIFIED_SOURCE: that machine code was
executed offline with the K2 DTB values; EINK_ARCHITECTURE_AUDIT.md). For
the Note Air values the result is byte-identical to the public GlassineOS
epd_template() (epd-engine.c, GPL-2.0-or-later). Row orientation and byte
order on the K2 DSI link remain low-voltage-stage checks. The
Kon-Tiki 2 WBF is structurally compatible with this LUT indexing
(VERIFIED_SOURCE: hw-discovery/docs/display/K2_FACTORY_STATIC_ANALYSIS.md).

Kon-Tiki 2 engine adaptation from the same analysis: the K2 waveform has a
strong negative DC bias and its diagonal (new == old) phases are non-zero,
so with snap/heal policies tuned for the Note Air panel the DC record grew
>10 %. This minimal renderer therefore has no snap/heal at all: one full
update = the WBF frames for (mode, temperature), optional diagonal zeroing
behind --zero-diagonal (default off, matching the waveform as shipped).
"""
import argparse
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wbf import Wbf, WbfError, read_input  # noqa: E402

PANEL_W, PANEL_H = 1872, 1404

# /eink-timings as the factory Kon-Tiki 2 DTB sets them (VERIFIED_SOURCE:
# hw-discovery/artifacts/analysis/konos-stock-boot-dtb.dts). gdck_sta, lgonl
# and timing_version are absent there, i.e. 0.
K2_EINK_TIMINGS = dict(xres=1872, yres=1404, hsync_len=15, left_margin=10, right_margin=70,
                       upper_margin=4, lower_margin=14, vsync_len=1, panel_width=16,
                       gdck_sta=0, lgonl=0, timing_version=0)
# The Note Air 1 values GlassineOS's epd-engine.c uses ("the values the device
# tree sets"); kept only as the cross-check against an independent,
# hardware-tested implementation. Not a Kon-Tiki 2 fact.
NA1_EINK_TIMINGS = dict(xres=1872, yres=1404, hsync_len=18, left_margin=17, right_margin=20,
                        upper_margin=4, lower_margin=14, vsync_len=1, panel_width=16,
                        gdck_sta=17, lgonl=192, timing_version=0)


class Timing:
    """Wire timing as the factory onyx_epdc_set_timing() derives it from
    /eink-timings (fb_videomode names: hsync=LSL, left=LBL, right=LEL,
    vsync=FSL, upper=FBL, lower=FEL), plus ebc_get_fdl_pos/ldl_pos.
    Only timing_version 0 (the ebc_set_timing_buf_16bits_v1 path) is known."""

    def __init__(self, xres, yres, hsync_len, left_margin, right_margin, upper_margin,
                 lower_margin, vsync_len, panel_width, gdck_sta=0, lgonl=0, timing_version=0):
        if timing_version != 0 or panel_width != 16:
            raise WbfError("only timing_version 0 with a 16-bit panel bus is derived from the factory code")
        self.w, self.h = xres, yres
        self.lsl, self.lbl, self.fsl, self.fbl = hsync_len, left_margin, vsync_len, upper_margin
        self.lel = right_margin - 4 if right_margin > 4 else right_margin   # factory quirk, version 0
        self.fel = lower_margin or 1
        self.ldl = xres * 2 // panel_width                                    # 8 px (2 bit) per word
        self.gdck_sta, self.lgonl = gdck_sta, lgonl
        self.line = self.lsl + self.lbl + self.lel + self.ldl
        self.lines = yres + self.fsl + self.fbl + self.fel
        self.words = self.line * self.lines
        self.data0 = self.line * (self.fbl + self.fsl) + (self.lbl - (self.lbl >> 1)) + self.lsl + self.lbl


K2 = Timing(**K2_EINK_TIMINGS)
NA1 = Timing(**NA1_EINK_TIMINGS)
LINE_WORDS, LINES, WORDS, DATA0 = K2.line, K2.lines, K2.words, K2.data0   # 325, 1423, 462475, 1655

GDCLK = 0x020000
GDSP = 0x040000
SDSP = 0x080000
SDOE = 0x100000
GDOE = 0x200000
SDLE = 0x400000

assert (LINE_WORDS, LINES, DATA0) == (325, 1423, 1655)
assert (NA1.line, NA1.lines, NA1.data0) == (285, 1423, 1469)


def _orr(buf, pos, count, bit):
    if pos < 0:
        count += pos
        pos = 0
    if pos + count > len(buf):
        count = len(buf) - pos
    for i in range(pos, pos + count):
        buf[i] |= bit


def control_template(t: Timing = K2):
    """The control template of ebc_set_timing_buf_16bits_v1 over a zeroed frame."""
    L, H = t.line, t.h
    buf = [0] * t.words
    if t.gdck_sta or t.lgonl:
        low = t.gdck_sta + t.lbl + t.lbl + t.lsl - (t.lbl >> 1)
        high = t.lgonl
    else:                       # factory default when the DT has neither
        low = L >> 3
        high = L - low
    for r in range(t.fsl + t.fbl + H):
        _orr(buf, r * L + low, high, GDCLK)
    k = (high >> 1) + low
    _orr(buf, 0, k, GDSP)
    p = k
    _orr(buf, p, L * t.fsl, GDSP)
    p += L * t.fsl * 2
    cnt = ((L - low) + ((t.fbl + H - 1 + t.fel) - t.fsl) * L) - (high >> 1) - 1
    _orr(buf, p, cnt, GDSP)
    _orr(buf, L * t.fsl, L * (H + t.fbl), GDOE)
    _orr(buf, L * t.fsl, L * t.fbl, SDOE)
    _orr(buf, L * t.fsl + L * t.fbl, L * H, SDOE)
    h = t.lbl >> 1
    p = (t.lbl - h) + L * (t.fbl + t.fsl)
    for r in range(H):
        _orr(buf, p + r * L, t.lsl, SDLE)
    first = t.lbl - h
    _orr(buf, 0, first, SDSP)
    p = first
    _orr(buf, p, L * (t.fbl + t.fsl), SDSP)
    p += L * (t.fbl + t.fsl)
    a = t.lbl + t.lsl
    for r in range(H):
        _orr(buf, p + r * L, a, SDSP)
        _orr(buf, p + r * L + a + t.ldl, t.lel, SDSP)
    p += H * L
    c = (h - t.lbl) + t.fel * L - 1
    if 0 <= c < 0x80000000:
        _orr(buf, p, c, SDSP)
    return buf


def level5(gray: int) -> int:
    """8-bit grey -> the panel's 16 levels (0..30, even), as GlassineOS."""
    return (gray >> 4) << 1


def render_frames(lut: bytes, old_gray: bytes, new_gray: bytes, zero_diagonal: bool = False,
                  timing: Timing = K2, row_mirror: bool = True):
    """Yield one wire frame (list of uint32) per LUT frame.

    lut: unpacked phases, 1024 per frame, index new_level*32 + old_level.
    old_gray/new_gray: PANEL_W x PANEL_H bytes, 8 pixels per word, MSB first
    (the factory onyx_get_waveform_one_frame_by_pixel_16bit packing). With
    row_mirror (measured on the Note Air) panel row y goes to wire row
    PANEL_H - 1 - y; the Kon-Tiki 2 orientation is UNKNOWN.
    """
    if len(old_gray) != PANEL_W * PANEL_H or len(new_gray) != PANEL_W * PANEL_H:
        raise WbfError(f"gray planes must be {PANEL_W}x{PANEL_H} bytes")
    if not lut or len(lut) % 1024:
        raise WbfError("LUT is not a whole number of 1024-phase frames")
    template = control_template(timing)
    for frame in range(len(lut) // 1024):
        lf = lut[frame * 1024:(frame + 1) * 1024]
        words = list(template)
        # Identical (old, new) row pairs render identically; pages are
        # mostly repeated/blank rows, so cache the 234 data words per pair.
        row_cache = {}
        for y in range(PANEL_H):
            base = timing.data0 + ((PANEL_H - 1 - y) if row_mirror else y) * timing.line
            row_old = old_gray[y * PANEL_W:(y + 1) * PANEL_W]
            row_new = new_gray[y * PANEL_W:(y + 1) * PANEL_W]
            key = (row_old, row_new)
            data_words = row_cache.get(key)
            if data_words is None:
                data_words = []
                for x0 in range(0, PANEL_W, 8):
                    v = 0
                    for x in range(x0, x0 + 8):
                        nl, ol = level5(row_new[x]), level5(row_old[x])
                        if zero_diagonal and nl == ol:
                            continue
                        v |= (lf[nl * 32 + ol] & 3) << (2 * (7 - (x & 7)))
                    data_words.append(v)
                row_cache[key] = data_words
            for i, v in enumerate(data_words):
                if v:
                    words[base + i] |= v
        yield words


def _phase_sign(phase: int) -> int:
    """Signed net drive: phase 2 white-ward (+1), phase 1 black-ward (-1)."""
    return 1 if phase == 2 else -1 if phase == 1 else 0


def dc_stats(lut: bytes, old_gray: bytes = None, new_gray: bytes = None,
             zero_diagonal: bool = False):
    """Per-frame signed phase sums.

    With old/new planes the sum is weighted by the actual pixel transitions
    (each pixel contributes its LUT cell's signed phase); without planes it is
    the unweighted sum over all 1024 LUT cells and is diagnostic only.
    """
    if not lut or len(lut) % 1024:
        raise WbfError("LUT is not a whole number of 1024-phase frames")
    counts = None
    if (old_gray is None) != (new_gray is None):
        raise WbfError("both old and new gray planes are required")
    if old_gray is not None:
        if len(old_gray) != PANEL_W * PANEL_H or len(new_gray) != PANEL_W * PANEL_H:
            raise WbfError(f"gray planes must be {PANEL_W}x{PANEL_H} bytes")
        counts = [0] * 1024
        for old_px, new_px in zip(old_gray, new_gray):
            counts[level5(new_px) * 32 + level5(old_px)] += 1
        if zero_diagonal:
            for level in range(32):
                counts[level * 32 + level] = 0
    stats = []
    for frame in range(len(lut) // 1024):
        lf = lut[frame * 1024:(frame + 1) * 1024]
        if counts is None:
            stats.append(sum(_phase_sign(p) for p in lf))
        else:
            stats.append(sum(counts[i] * _phase_sign(lf[i]) for i in range(1024)))
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wbf", type=Path, required=True)
    parser.add_argument("--mode", type=int, required=True)
    parser.add_argument("--temp-c", type=int, required=True, help="panel temperature in deg C (bin selected from the WBF boundaries)")
    parser.add_argument("--old", type=Path, required=True, help="old gray plane, raw 1872x1404 bytes")
    parser.add_argument("--new", type=Path, required=True, help="new gray plane, raw 1872x1404 bytes")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--zero-diagonal", action="store_true",
                        help="zero new==old phases (engine policy; default keeps the WBF diagonal)")
    args = parser.parse_args()
    try:
        waveform = Wbf(read_input(args.wbf))
        waveform.require_valid_checksums()
        temp = waveform.temperature_index(args.temp_c)
        lut = waveform.decode(args.mode, temp)
        old_gray = read_input(args.old)
        new_gray = read_input(args.new)
        frames = list(render_frames(lut, old_gray, new_gray, args.zero_diagonal))
        dc_sums = dc_stats(lut, old_gray, new_gray, args.zero_diagonal)
        with args.out.open("xb") as out:
            for words in frames:
                out.write(struct.pack(f"<{len(words)}I", *words))
        print(f"mode={args.mode} temp_index={temp} frames={len(frames)} "
              f"dc_sums={dc_sums} dc_total={sum(dc_sums)} wrote {args.out}")
        return 0
    except (OSError, WbfError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
