#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Cross-check wbf.py against an independent WBF decoder, and report DC balance.

Builds GlassineOS's own decoder (epd_wbf_load/decode/epd_wbf_frames, copied
at run time from a local glassine-epd checkout, GPL-2.0-or-later, never
vendored here) with the host C compiler, decodes every mode/temperature table
of a private WBF with both implementations and requires byte equality. Then
prints, per mode, the round-trip DC balance of the 16 panel levels.
Host only, read-only; the WBF and the C build stay in a temporary directory.

    wbf_crosscheck.py --wbf eink_waveform.wbf --glassine-src glassine-epd/src
"""
import argparse
import re
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import wbf  # noqa: E402

HARNESS = r'''
int main(int c, char **v) {
    FILE *f = fopen(v[1], "rb"); static uint8_t d[1 << 22]; size_t n = fread(d, 1, sizeof d, f); fclose(f);
    epd_wbf w; if (epd_wbf_load(&w, d, n)) return 1;
    FILE *o = fopen(v[2], "wb");
    for (int m = 0; m < w.modes; m++) for (int t = 0; t < w.temps; t++) {
        uint8_t *p; int nf = epd_wbf_frames(&w, m, t, &p);
        if (nf < 0) return 2;
        fwrite(&nf, 4, 1, o); fwrite(p, 1, (size_t)nf * 1024, o); free(p);
    }
    fclose(o); return 0;
}
'''


def extract(src, signature):
    m = re.search(r'^' + re.escape(signature) + r'.*?^\}', src, re.S | re.M)
    if not m:
        raise SystemExit(f'{signature!r} not found in epd-engine.c')
    return m.group(0)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--wbf', type=Path, required=True)
    ap.add_argument('--glassine-src', type=Path, required=True)
    a = ap.parse_args()
    eng = (a.glassine_src / 'epd-engine.c').read_text()
    c = '\n'.join(['#include <stdint.h>', '#include <stdio.h>', '#include <stdlib.h>', '#include <string.h>',
                   'typedef struct { const uint8_t *d; size_t n; int modes, temps, frame_rate;'
                   ' uint8_t ranges[64]; uint32_t mode_table; } epd_wbf;'] +
                  [extract(eng, s) for s in ('static uint32_t u24(', 'int epd_wbf_load(',
                                             'static int decode(', 'int epd_wbf_frames(')] + [HARNESS])
    w = wbf.Wbf(wbf.read_input(a.wbf))
    w.require_valid_checksums()
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / 'h.c').write_text(c)
        subprocess.run(['cc', '-O2', '-o', f'{d}/h', f'{d}/h.c'], check=True)
        subprocess.run([f'{d}/h', str(a.wbf), f'{d}/t.bin'], check=True)
        g = (Path(d) / 't.bin').read_bytes()
    off, bad = 0, 0
    tables = {}
    for m in range(w.modes):
        for t in range(w.temperatures):
            nf, = struct.unpack_from('<i', g, off)
            off += 4
            ours = w.decode(m, t)
            bad += g[off:off + nf * 1024] != ours
            off += nf * 1024
            tables[m, t] = ours
    print(f'tables={w.modes * w.temperatures} mismatches={bad} header_crc=ok check_bytes=ok')
    sign = (0, -1, 1, 0)
    ev = range(0, 32, 2)
    for m in range(w.modes):
        pair = diag = 0
        for t in range(w.temperatures):
            p = tables[m, t]
            nf = len(p) // 1024
            net = {(n, o): sum(sign[p[f * 1024 + n * 32 + o]] for f in range(nf)) for n in ev for o in ev}
            pair = max([pair] + [abs(net[x, y] + net[y, x]) for x in ev for y in ev if x < y])
            diag = max([diag] + [abs(net[x, x]) for x in ev])
        frames = [len(tables[m, t]) // 1024 for t in range(w.temperatures)]
        print(f'mode {m}: frames/bin {frames} max|net(a->b)+net(b->a)|={pair} max|net(a->a)|={diag}')
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
