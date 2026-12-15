#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare pinned stock and experimental-dvfs-ro data offline. Never an enable gate."""

import struct
import sys
import tempfile
import zlib
from pathlib import Path

from build_mainline_boot import validate_dtb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "kbuild"))
import dtinspect as dt  # noqa: E402
import inputs  # noqa: E402
import profiles  # noqa: E402
import testenv  # noqa: E402


def cells(node, name):
    group, = dt.cells(node.prop(name))
    return group


def check_rows(rows, corner_hz, requests_khz):
    """Only the five-cell, quad-core format observed on this board."""
    if not 1 < len(rows) <= min(40, len(corner_hz)):
        raise ValueError("empty, short or oversized LUT")
    previous = 0
    for i, (hz, fd, override, spare, corner) in enumerate(rows):
        # Row 0 is AUX, not XO * 15. Only Silver's 633.6 MHz row uses DIV=1.
        if i == 0:
            expected_fd = 0x0004000f
        else:
            lval, remainder = divmod(hz, 19_200_000)
            if remainder or not 1 <= lval <= 255:
                raise ValueError(f"row {i}: invalid XO multiple")
            expected_fd = (0x05040000 if lval == 33 else 0x04040000) | lval
        if (fd != expected_fd or (i == 0 and hz != 300_000_000) or
                hz <= previous or corner != i + 1 or hz != corner_hz[i] or
                not 0 < override < 0xffffffff or spare not in (1, 2, 3)):
            raise ValueError(f"row {i}: invalid encoding or CPRh association")
        previous = hz

    # Stock rounds requests up (saturating at max), then drops repeated rates.
    policy = []
    for khz in requests_khz:
        index = next((i for i, row in enumerate(rows) if row[0] >= khz * 1000), len(rows) - 1)
        if not policy or index > policy[-1]:
            policy.append(index)
    if policy != list(range(1, len(rows))):
        raise ValueError("unexpected stock policy indices")
    return policy


def check_shape(tables, speedbin, enabled, desired, slots):
    """Negative-test oracle for synthetic (INDEX, FREQ, VOLT, OVERRIDE, SPARE) tuples.

    Even an exact structural match cannot validate the per-die mV or ownership.
    """
    rows = tables.get(speedbin)
    if (speedbin not in (0, 1, 3, 4) or not rows or enabled != 1 or len(slots) != 40
            or not isinstance(desired, int)
            or not 0 <= desired < len(rows) <= 40):
        raise ValueError("unknown bin, disabled domain, incomplete LUT or padding index")
    for i, (index, fd, volt, override, spare) in enumerate(slots):
        _, expected_fd, expected_override, expected_spare, corner = rows[min(i, len(rows) - 1)]
        if ((index, fd, override, spare) != (i, expected_fd, expected_override, expected_spare)
                or volt >> 16 != corner - 1 or volt & 0xf000 or (volt & 0xfff) == 0
                or (i >= len(rows) and volt != slots[len(rows) - 1][2])):
            raise ValueError(f"slot {i}: inconsistent payload")


def compare(stock, native):
    osm, = dt.find(stock, "qcom,clk-cpu-660@179c0000")
    cpufreq, = dt.find(stock, "qcom,msm-cpufreq")
    diag, = dt.find(native, "osm-diag@179c0000")
    regulators = dt.phandle_map(stock)
    for domain, cluster in enumerate(("pwrcl", "perfcl")):
        regulator = regulators[cells(osm, f"vdd-{cluster}-supply")[0]]
        counts = cells(regulator, "qcom,cpr-speed-bin-corners")
        frequencies = cells(regulator, "qcom,corner-frequencies")
        requests = cells(cpufreq, f"qcom,cpufreq-table-{4 * domain}")
        expected = [8, 8, 0, 8, 8] if domain == 0 else [7, 7, 0, 7, 7]
        if len(frequencies) != sum(counts) or counts != expected:
            raise ValueError(f"{cluster}: unexpected CPRh layout")
        for speedbin in range(8):
            name = f"qcom,{cluster}-speedbin{speedbin}-v0"
            if speedbin >= len(counts) or not counts[speedbin]:
                if name in osm.props or name in diag.props:
                    raise ValueError(f"{name}: no associated CPRh corners")
                continue
            data = cells(osm, name)
            if len(data) % 5 or data != cells(diag, name):
                raise ValueError(f"{name}: malformed or changed LUT")
            rows = [data[i:i + 5] for i in range(0, len(data), 5)]
            start = sum(counts[:speedbin])
            corners = frequencies[start:start + counts[speedbin]]
            policy = check_rows(rows, corners, requests)
            print(f"{cluster} bin={speedbin}: OSM={len(rows)} CPRh={len(corners)} "
                  f"policy(index:kHz)={' '.join(f'{i}:{rows[i][0] // 1000}' for i in policy)}")
    if not diag.prop("nvmem-cells") or not diag.prop("nvmem-cell-names"):
        print("BLOCKED: diagnostic consumer lacks NVMEM references")
    print("Source comparison only. Firmware state UNKNOWN; active DVFS BLOCKED.")


def main():
    # Private OTA stays optional for the repository's normal offline test gate.
    boot = inputs.Inputs(need=("stock_boot",)).stock_boot.read_bytes()
    size, = struct.unpack_from("<I", boot, 8)
    page, = struct.unpack_from("<I", boot, 36)
    stream = zlib.decompressobj(31)
    image = stream.decompress(boot[page:page + size], 64 << 20)
    if not stream.eof or image[56:60] != b"ARMd":
        raise ValueError("invalid pinned stock Image")
    plan = profiles.get("experimental-dvfs-ro")
    name, source, _ = plan.dts_source()
    dtc = testenv.dtc()
    with tempfile.TemporaryDirectory(dir=testenv.CACHE) as tmp:
        stock = Path(tmp) / "stock.dtb"
        stock.write_bytes(validate_dtb(stream.unused_data))
        dts = Path(tmp) / name
        dts.write_text(source)
        native = testenv.compile_dts(dts, testenv.patched_tree(plan.patch_groups),
                                     [profiles.DTS_DIR], tmp)
        print(f"stock={inputs.sha256(stock)} native={inputs.sha256(native)}")
        compare(dt.parse(dt.decompile(dtc, stock)), dt.parse(dt.decompile(dtc, native)))


if __name__ == "__main__":
    main()
