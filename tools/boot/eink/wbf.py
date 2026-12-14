#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Offline reader for Onyx E-Ink waveform (WBF) files.

Adapted from hw-discovery/tools/display/wbf_decode.py (MIT): it reports the
fourth-byte table checksum (low byte of the three pointer bytes summed) that
the public GlassineOS parser does not check, and the header CRC-32 (inkwave
semantics: offset 0 over the file with its own four bytes treated as zero).
On the recovered Kon-Tiki 2 waveform all 120 mode/temperature entries pass
(VERIFIED_SOURCE, see hw-discovery/docs/display/K2_FACTORY_STATIC_ANALYSIS.md).

This tool never opens a device: input must be a regular file given on the
command line. Decoded output is one unpacked 2-bit drive phase per byte,
1024 phases per frame, indexed by new_level * 32 + old_level (5-bit levels).
"""
import argparse
import stat
import struct
import zlib
from pathlib import Path

HEADER_LEN = 0x30
PHASES_PER_FRAME = 1024
MAX_MODES = 16
MAX_TEMPERATURES = 62
MAX_DECODED_PHASES = 64 * 1024 * 1024
MAX_INPUT_BYTES = 256 * 1024 * 1024


class WbfError(ValueError):
    pass


def read_input(path: Path) -> bytes:
    metadata = path.lstat()
    if not stat.S_ISREG(metadata.st_mode):
        raise WbfError(f"{path}: input must be a regular file; symlinks and device nodes are refused")
    if metadata.st_size > MAX_INPUT_BYTES:
        raise WbfError(f"{path}: input exceeds the 256 MiB limit")
    return path.read_bytes()


def u24(data: bytes, offset: int) -> int:
    if offset < 0 or offset + 3 > len(data):
        raise WbfError(f"truncated 24-bit value at 0x{offset:x}")
    return data[offset] | data[offset + 1] << 8 | data[offset + 2] << 16


class Wbf:
    def __init__(self, data: bytes):
        if len(data) < HEADER_LEN:
            raise WbfError("truncated WBF header")
        declared_size = struct.unpack_from("<I", data, 4)[0]
        if declared_size != len(data):
            raise WbfError(f"header length {declared_size} != actual length {len(data)}")
        stored_crc = struct.unpack_from("<I", data, 0)[0]
        crc = zlib.crc32(b"\0\0\0\0")
        crc = zlib.crc32(memoryview(data)[4:], crc) & 0xffffffff
        if stored_crc != crc:
            raise WbfError(f"header CRC-32 0x{stored_crc:08x} != computed 0x{crc:08x}")
        self.data = data
        self.frame_rate = data[0x17]
        self.end_marker = data[0x28]
        self.switch_marker = data[0x29]
        if self.end_marker == self.switch_marker:
            raise WbfError("RLE end and switch markers collide")
        self.modes = data[0x25] + 1
        self.temperatures = data[0x26] + 1
        if self.modes > MAX_MODES or self.temperatures > MAX_TEMPERATURES:
            raise WbfError("mode or temperature-bin count exceeds the supported WBF limit")
        self.mode_table = u24(data, 0x20)
        end = HEADER_LEN + self.temperatures + 1
        if end > len(data):
            raise WbfError("truncated temperature boundary table")
        self.boundaries = tuple(data[HEADER_LEN:end])
        if any(a > b for a, b in zip(self.boundaries, self.boundaries[1:])):
            raise WbfError("temperature boundaries are not sorted")
        self._table(self.mode_table, self.modes)

    def _table(self, offset: int, count: int) -> None:
        if offset < 0 or offset + count * 4 > len(self.data):
            raise WbfError(f"table at 0x{offset:x} is out of bounds")

    def _table_entries(self):
        for mode in range(self.modes):
            entry = self.mode_table + mode * 4
            yield entry
            table = self._pointer(entry)
            self._table(table, self.temperatures)
            for temperature in range(self.temperatures):
                yield table + temperature * 4

    def checksum_errors(self) -> list:
        """(entry, stored, computed) where the check byte is wrong."""
        errors = []
        for entry in self._table_entries():
            value = u24(self.data, entry)
            computed = ((value & 255) + (value >> 8 & 255) + (value >> 16 & 255)) & 255
            stored = self.data[entry + 3]
            if stored != computed:
                errors.append((entry, stored, computed))
        return errors

    def require_valid_checksums(self) -> None:
        errors = self.checksum_errors()
        if errors:
            raise WbfError(f"WBF table checksum mismatch in {len(errors)} entry/entries")

    def _pointer(self, offset: int) -> int:
        pointer = u24(self.data, offset)
        if pointer >= len(self.data):
            raise WbfError(f"pointer 0x{pointer:x} is out of bounds")
        return pointer

    def temperature_index(self, celsius: int) -> int:
        for index in range(self.temperatures):
            if celsius < self.boundaries[index + 1]:
                return index
        return self.temperatures - 1

    def decode(self, mode: int, temperature: int) -> bytes:
        if not 0 <= mode < self.modes or not 0 <= temperature < self.temperatures:
            raise WbfError("mode or temperature index is out of range")
        mode_entry = self.mode_table + mode * 4
        temp_table = self._pointer(mode_entry)
        self._table(temp_table, self.temperatures)
        stream = self._pointer(temp_table + temperature * 4)
        phases = bytearray()
        rle = True
        while stream < len(self.data):
            packed = self.data[stream]
            stream += 1
            if packed == self.end_marker:
                break
            if packed == self.switch_marker:
                rle = not rle
                continue
            if rle:
                if stream >= len(self.data):
                    raise WbfError("truncated RLE count")
                count = self.data[stream] + 1
                stream += 1
            else:
                count = 1
            new_length = len(phases) + count * 4
            if new_length > MAX_DECODED_PHASES:
                raise WbfError("decoded stream exceeds 64 Mi phases")
            phase_byte = bytes((packed & 3, (packed >> 2) & 3, (packed >> 4) & 3, packed >> 6))
            phases.extend(phase_byte * count)
        else:
            raise WbfError("missing RLE end marker")
        if not phases or len(phases) % PHASES_PER_FRAME:
            raise WbfError(f"decoded phase count {len(phases)} is not a whole frame")
        return bytes(phases)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="print WBF metadata, checksum report and frame counts")
    inspect.add_argument("input", type=Path)
    extract = sub.add_parser("extract", help="write one decoded mode/temperature table")
    extract.add_argument("input", type=Path)
    extract.add_argument("mode", type=int)
    extract.add_argument("temperature_index", type=int)
    extract.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        waveform = Wbf(read_input(args.input))
        if args.command == "inspect":
            print(f"file_bytes={len(waveform.data)}")
            print(f"frame_rate={waveform.frame_rate}")
            print(f"modes={waveform.modes}")
            print(f"temperature_bins={waveform.temperatures}")
            print(f"temperature_boundaries={list(waveform.boundaries)}")
            print(f"mode_table_offset=0x{waveform.mode_table:x}")
            print(f"table_checksum_mismatches={len(waveform.checksum_errors())}")
            for mode in range(waveform.modes):
                for temp in range(waveform.temperatures):
                    phases = waveform.decode(mode, temp)
                    print(f"mode={mode} temp={temp} decoded_frames={len(phases) // PHASES_PER_FRAME}")
        else:
            waveform.require_valid_checksums()
            decoded = waveform.decode(args.mode, args.temperature_index)
            with args.output.open("xb") as output:
                output.write(decoded)
            print(f"wrote {len(decoded)} unpacked phase values to {args.output}")
        return 0
    except (OSError, WbfError) as error:
        parser.error(str(error))
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
