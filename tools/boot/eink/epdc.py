#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Software EPDC (SEPDC) wire-frame renderer for the Kon-Tiki 2 E-Ink link.

Host-side only: computes the drive frames the panel driver expects on the
wire from a WBF waveform and two grayscale planes. It never opens a device,
never touches /dev/dri, /dev/i2c-* or sysfs. Output is a raw little-endian
uint32 stream (285 words/line x 1423 lines per frame), ready to compare
against a future on-device capture byte-for-byte.

Wire geometry and control template follow the public GlassineOS Note Air
engine (epd_template/epd_render_rows: epd-engine.c, GPL-2.0-or-later; the
geometry itself is Note Air source evidence). For Kon-Tiki 2 it is UNKNOWN
whether the active stream is the same 285x1423 RGB888 packing; that is a
low-voltage link-stage check in the bring-up runbook, before any HV. The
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
LINE_WORDS = 285            # 234 data words (1872 px / 8) + 51 control words
LINES = 1423
WORDS = LINE_WORDS * LINES
LSL, LBL, LEL = 18, 17, 16  # leading/trailing line segments (engine template)
LDL = PANEL_W * 2 // 16     # 234 data words per line
FSL, FBL, FEL = 1, 4, 14
GDCK_STA, LGONL = 17, 192
FDL_POS = LINE_WORDS * (FBL + FSL) + (LBL - (LBL >> 1))
LDL_POS = LSL + LBL
DATA0 = FDL_POS + LDL_POS   # word of panel column 0, wire row 0 (= 1469)

GDCLK = 0x020000
GDSP = 0x040000
SDSP = 0x080000
SDOE = 0x100000
GDOE = 0x200000
SDLE = 0x400000

assert LSL + LBL + LEL + LDL == LINE_WORDS
assert DATA0 == 1469
assert PANEL_H + FSL + FEL + FBL == LINES


def _orr(buf, pos, count, bit):
    if pos < 0:
        count += pos
        pos = 0
    if pos + count > WORDS:
        count = WORDS - pos
    for i in range(pos, pos + count):
        buf[i] |= bit


def control_template():
    """The 16-bit control timing template over a zeroed wire frame."""
    buf = [0] * WORDS
    low = GDCK_STA + LBL + LBL + LSL - (LBL >> 1)
    high = LGONL
    for r in range(FSL + FBL + PANEL_H):
        _orr(buf, r * LINE_WORDS + low, high, GDCLK)
    k = (high >> 1) + low
    _orr(buf, 0, k, GDSP)
    p = k
    _orr(buf, p, LINE_WORDS * FSL, GDSP)
    p += LINE_WORDS * FSL * 2
    cnt = ((LINE_WORDS - low) + ((FBL + PANEL_H - 1 + FEL) - FSL) * LINE_WORDS) - (high >> 1) - 1
    _orr(buf, p, cnt, GDSP)
    _orr(buf, LINE_WORDS * FSL, LINE_WORDS * (PANEL_H + FBL), GDOE)
    _orr(buf, LINE_WORDS * FSL, LINE_WORDS * FBL, SDOE)
    _orr(buf, LINE_WORDS * FSL + LINE_WORDS * FBL, LINE_WORDS * PANEL_H, SDOE)
    h = LBL >> 1
    p = (LBL - h) + LINE_WORDS * (FBL + FSL)
    for r in range(PANEL_H):
        _orr(buf, p + r * LINE_WORDS, LSL, SDLE)
    first = LBL - h
    _orr(buf, 0, first, SDSP)
    p = first
    _orr(buf, p, LINE_WORDS * (FBL + FSL), SDSP)
    p += LINE_WORDS * (FBL + FSL)
    a = LBL + LSL
    for r in range(PANEL_H):
        _orr(buf, p + r * LINE_WORDS, a, SDSP)
        _orr(buf, p + r * LINE_WORDS + a + LDL, LEL, SDSP)
    p += PANEL_H * LINE_WORDS
    c = (h - LBL) + FEL * LINE_WORDS - 1
    if 0 <= c < 0x80000000:
        _orr(buf, p, c, SDSP)
    return buf


def level5(gray: int) -> int:
    """8-bit grey -> the panel's 16 levels (0..30, even), as GlassineOS."""
    return (gray >> 4) << 1


def render_frames(lut: bytes, old_gray: bytes, new_gray: bytes, zero_diagonal: bool = False):
    """Yield one wire frame (list of uint32) per LUT frame.

    lut: unpacked phases, 1024 per frame, index new_level*32 + old_level.
    old_gray/new_gray: PANEL_W x PANEL_H bytes. Rows are mirrored onto the
    wire (wire row = PANEL_H - 1 - y), 8 pixels per word, MSB first.
    """
    if len(old_gray) != PANEL_W * PANEL_H or len(new_gray) != PANEL_W * PANEL_H:
        raise WbfError(f"gray planes must be {PANEL_W}x{PANEL_H} bytes")
    if not lut or len(lut) % 1024:
        raise WbfError("LUT is not a whole number of 1024-phase frames")
    template = control_template()
    for frame in range(len(lut) // 1024):
        lf = lut[frame * 1024:(frame + 1) * 1024]
        words = list(template)
        # Identical (old, new) row pairs render identically; pages are
        # mostly repeated/blank rows, so cache the 234 data words per pair.
        row_cache = {}
        for y in range(PANEL_H):
            base = DATA0 + (PANEL_H - 1 - y) * LINE_WORDS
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
