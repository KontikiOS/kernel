#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Compare the pinned Kon-Tiki 2 factory tables with Linux 6.12, offline."""

import hashlib
import re
import struct
import sys
from pathlib import Path


def checked(path, digest):
    data = Path(path).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"unexpected input: {path}")
    return data


def references(dts):
    # Only the pinned dtc decompilation. Include disabled nodes and sleep states.
    refs = [set() for _ in range(114)]
    path = []
    irq_parent = None
    for line in dts.splitlines():
        line = line.strip()
        if line.endswith(" {"):
            path.append(line[:-2])
        elif line == "};":
            if irq_parent == path:
                irq_parent = None
            path.pop()
        elif line == 'interrupt-parent = <0xa1>;':
            irq_parent = path.copy()
        elif irq_parent == path and line.startswith('interrupts = <'):
            refs[int(line.split()[2][1:], 16)].add(f"{path[-1]}:interrupts")
        elif line.startswith('pins = ') and 'pinctrl@03000000' in path:
            for pin in re.findall(r'"gpio(\d+)"', line):
                refs[int(pin)].add('/'.join(path[3:-1] or path[3:]))
        elif ' = <0xa1 ' in line or line.startswith("interrupt-map = "):
            for pin in re.findall(r'\b0xa1 (0x\w+) 0x\w+', line):
                refs[int(pin, 16)].add(f"{path[-1]}:{line.split()[0]}")
    return refs


def compare(image, source, refs):
    # File offsets in 4.4.194-perf-g59cec5a-dirty, not live addresses.
    def pointer(offset):
        return struct.unpack_from("<Q", image, offset)[0] - 0xffffff8008080000

    def name(offset):
        start = pointer(offset)
        return image[start:image.index(0, start)].decode("ascii")

    groups = pointer(0xf2fdf0 + 32)
    function_table = pointer(0xf2fdf0 + 16)
    mux = [name(function_table + i * 24) for i in range(224)] + ["_"]
    tiles = {"SOUTH": 0x3100000, "CENTER": 0x3500000, "NORTH": 0x3900000}
    rows = re.findall(r'PINGROUP\((\d+), (\w+), (.+)\),', source)
    if [int(row[0]) for row in rows] != list(range(114)):
        raise ValueError("incomplete Linux group table")
    for pin, (_, tile, functions) in enumerate(rows):
        group = groups + 72 * pin
        ctl = tiles[tile] + pin * 4096
        regs = struct.unpack_from("<5I", image, group + 36)
        if name(group) != f"gpio{pin}" or regs != tuple(
                ctl - 0x3000000 + off for off in (0, 4, 8, 12, 8)):
            raise ValueError(f"register mismatch: GPIO{pin}")
        stock = [mux[i] for i in struct.unpack_from("<10I", image, pointer(group + 24))]
        linux = ["gpio", *functions.split(", ")]
        delta = [f"{i}:{a}->{b}" for i, (a, b) in enumerate(zip(stock, linux, strict=True))
                 if a != b]
        yield (str(pin), tile, f"{ctl:#010x}", ",".join(linux),
               ",".join(delta), ";".join(sorted(refs[pin])))


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit("usage: tlmm_map.py STOCK.Image STOCK.dts pinctrl-sdm660.c")
    image = checked(sys.argv[1], "13980d0b2c3922fd9cc726cb189173616e3c39f3305852d7212af331cb49a412")
    dts = checked(sys.argv[2], "499be4a6a7fb27c1f87d8fc33fe1aa06addae2cdffb13bc6bb8ce2bf61164066")
    source = checked(sys.argv[3], "eaeefcac8bd8c8ea80c9075ad4f53a63029317cc6772b5860e1c0c39c1f5ba3d")
    rows = list(compare(image, source.decode(), references(dts.decode())))
    assert sum(bool(r[5]) for r in rows) == 76 and "fingerprint:interrupts" in rows[72][5]
    assert rows[105][2] == "0x03169000" and "onyx_hall:irq-gpio" in rows[105][5]
    assert [int(r[0]) for r in rows if r[4]] == [13, 40, 41, 43, 44, 52, 58, 62]
    print("pin\ttile\tctl\tlinux_mux_0_to_9\tstock_to_linux\tstock_dt_references")
    for row in rows:
        print(*row, sep="\t")
