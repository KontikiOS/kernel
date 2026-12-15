#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Derive the E-Ink wire control template from the FACTORY kernel machine code.

Runs the factory onyx_epdc_set_timing() and ebc_set_timing_buf_16bits_v1()
(disassembled with llvm-objdump, interpreted by a64emu.py) for the K2 or Note
Air /eink-timings values and compares the result with epdc.control_template().
Host only, read-only: needs a private, symbolized factory vmlinux.elf that is
never committed (KontikiOS keeps it outside git). The expected SHA-256 values
are pinned in tools/boot/test_eink.py.

    factory_template.py --vmlinux /path/to/vmlinux.elf k2
"""
import argparse
import hashlib
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
from a64emu import Emu  # noqa: E402
import epdc  # noqa: E402

T = 'epdc_panel_timing'
# input-struct offsets, from the stores in the factory onyx_epdc_set_screen_info()
IN_OFF = dict(xres=0x0, yres=0x4, hsync_len=0x8, left_margin=0xc, vsync_len=0x10,
              lower_margin=0x14, right_margin=0x38, upper_margin=0x3c,
              gdck_sta=0x40, lgonl=0x44, panel_width=0x48, timing_version=0x78)


def symbols(objdump_dir, vmlinux):
    out = subprocess.run([objdump_dir + 'llvm-nm', '-n', vmlinux], capture_output=True,
                         text=True, check=True).stdout.split('\n')
    addr = {}
    order = []
    for line in out:
        f = line.split()
        if len(f) == 3:
            addr.setdefault(f[2], int(f[0], 16))
            order.append(int(f[0], 16))
    return addr, sorted(set(order))


def disasm(tools, vmlinux, start, order):
    stop = next(a for a in order if a > start)
    return subprocess.run([tools + 'llvm-objdump', '-d', '--no-show-raw-insn',
                           f'--start-address={start:#x}', f'--stop-address={stop:#x}', vmlinux],
                          capture_output=True, text=True, check=True).stdout


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--vmlinux', required=True)
    ap.add_argument('--tools', default='', help='prefix for llvm-nm/llvm-objdump')
    ap.add_argument('panel', choices=('k2', 'na1'))
    a = ap.parse_args()
    params = epdc.K2_EINK_TIMINGS if a.panel == 'k2' else epdc.NA1_EINK_TIMINGS
    addr, order = symbols(a.tools, a.vmlinux)
    st, v1, tbl = addr['onyx_epdc_set_timing'], addr['ebc_set_timing_buf_16bits_v1'], addr[T]
    text = disasm(a.tools, a.vmlinux, st, order) + disasm(a.tools, a.vmlinux, v1, order)

    def memcpy(e):
        for i in range(0, e.x[2], 4):
            e.wr(e.x[0] + i, 4, e.rd(e.x[1] + i, 4))
    e = Emu(text, {'printk': lambda e: None, 'memcpy': memcpy})
    e.map(tbl & ~0xfff, 0x2000)
    e.map(0x6000_0000, 0x1000)
    e.map(0x7000_0000 - 0x10000, 0x10000)
    for k, off in IN_OFF.items():
        e.wr(0x6000_0000 + off, 4, params[k])
    e.x[0] = 0x6000_0000
    e.run(st)
    line, lines = e.rd(tbl + 0x44, 4), e.rd(tbl + 0x48, 4)
    words = line * lines
    e.map(0x1_0000_0000, words * 4)
    e.map(0x2_0000_0000, words * 4)
    e.x[0], e.x[1] = 0x1_0000_0000, 0x2_0000_0000
    e.run(v1)
    factory = bytes(e._loc(0x2_0000_0000, words * 4)[0])
    t = epdc.K2 if a.panel == 'k2' else epdc.NA1
    ours = struct.pack(f'<{t.words}I', *epdc.control_template(t))
    fh, oh = hashlib.sha256(factory).hexdigest(), hashlib.sha256(ours).hexdigest()
    print(f'{a.panel}: factory {line}x{lines} sha256={fh}')
    print(f'{a.panel}: epdc.py {t.line}x{t.lines} sha256={oh}')
    return 0 if factory == ours else 1


if __name__ == '__main__':
    raise SystemExit(main())
