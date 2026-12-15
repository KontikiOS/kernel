# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Tiny text-level AArch64 interpreter for llvm-objdump output.

Purpose: execute the factory kernel's ebc_set_timing_buf_16bits_v1() offline
with a chosen epdc_panel_timing struct, to derive the wire control template
from the *stock machine code* rather than from a hand transcription.
Supports only the instruction forms that occur in that function; anything
else raises, so a silent mis-emulation is not possible.
"""
import re
import struct

M64 = (1 << 64) - 1
M32 = (1 << 32) - 1


class Emu:
    def __init__(self, asm_text, stubs):
        self.ins = {}
        self.order = []
        for line in asm_text.splitlines():
            m = re.match(r'\s*([0-9a-f]+):\s+(\S+)\s*(.*)$', line)
            if not m:
                continue
            a = int(m.group(1), 16)
            ops = m.group(3).split('//')[0].strip()
            self.ins[a] = (m.group(2), ops)
            self.order.append(a)
        self.next = {a: b for a, b in zip(self.order, self.order[1:])}
        self.x = [0] * 32
        self.sp = 0x7000_0000
        self.mem = bytearray()
        self.base = 0
        self.regions = []      # (start, bytearray)
        self.n = self.z = self.c = self.v = 0
        self.stubs = stubs

    # ---- memory -------------------------------------------------------
    def map(self, start, size):
        self.regions.append((start, bytearray(size)))

    def _loc(self, addr, n):
        for s, b in self.regions:
            if s <= addr and addr + n <= s + len(b):
                return b, addr - s
        raise MemoryError(hex(addr))

    def rd(self, addr, n):
        b, o = self._loc(addr, n)
        return int.from_bytes(b[o:o + n], 'little')

    def wr(self, addr, n, v):
        b, o = self._loc(addr, n)
        b[o:o + n] = (v & ((1 << (8 * n)) - 1)).to_bytes(n, 'little')

    # ---- registers ----------------------------------------------------
    def get(self, r):
        r = r.strip()
        if r in ('wzr', 'xzr'):
            return 0
        if r == 'sp':
            return self.sp
        if r[0] == 'x':
            return self.x[int(r[1:])]
        if r[0] == 'w':
            return self.x[int(r[1:])] & M32
        raise ValueError(r)

    def set(self, r, v):
        r = r.strip()
        if r in ('wzr', 'xzr'):
            return
        if r == 'sp':
            self.sp = v & M64
        elif r[0] == 'x':
            self.x[int(r[1:])] = v & M64
        elif r[0] == 'w':
            self.x[int(r[1:])] = v & M32
        else:
            raise ValueError(r)

    @staticmethod
    def imm(s):
        s = s.strip().lstrip('#')
        return int(s, 0)

    def operand2(self, parts, width):
        """Second source operand with optional shift/extend."""
        src = parts[0].strip()
        if src.startswith('#'):
            v = self.imm(src)
            if len(parts) > 1 and parts[1].strip().startswith('lsl'):
                v <<= self.imm(parts[1].strip()[3:])
            return v
        v = self.get(src)
        if len(parts) > 1:
            kind, amt = parts[1].strip().split()
            amt = self.imm(amt)
            if kind == 'lsl':
                v <<= amt
            elif kind == 'lsr':
                v >>= amt
            elif kind == 'uxtw':
                v = (v & M32) << amt
            else:
                raise ValueError(kind)
        return v & (M32 if width == 32 else M64)

    def mem_operand(self, s):
        """'[xN, #imm]', '[xN, xM, lsl #2]', '[xN]' ; returns (addr, writeback)."""
        pre = s.endswith('!')
        s = s.rstrip('!').strip()
        inner = s[s.index('[') + 1:s.index(']')]
        parts = [p.strip() for p in inner.split(',')]
        base = self.get(parts[0])
        off = 0
        if len(parts) >= 2:
            if parts[1].startswith('#'):
                off = self.imm(parts[1])
            else:
                off = self.get(parts[1])
                if len(parts) == 3:
                    kind, amt = parts[2].split()
                    if kind == 'lsl':
                        off <<= self.imm(amt)
                    else:
                        raise ValueError(kind)
        return (base + off) & M64, (parts[0] if pre else None)

    # ---- execution ----------------------------------------------------
    def cond(self, c):
        return {'eq': self.z, 'ne': not self.z, 'hs': self.c, 'lo': not self.c,
                'hi': self.c and not self.z, 'ls': (not self.c) or self.z,
                'lt': self.n != self.v, 'ge': self.n == self.v}[c]

    def run(self, pc, ret_addr=0xdead, limit=200_000_000):
        self.x[30] = ret_addr
        steps = 0
        while pc != ret_addr:
            steps += 1
            if steps > limit:
                raise RuntimeError('step limit')
            op, ops = self.ins[pc]
            args = [a.strip() for a in re.split(r',(?![^\[]*\])', ops)] if ops else []
            nxt = self.next.get(pc)
            w = 32 if args and args[0].startswith('w') else 64
            mask = M32 if w == 32 else M64
            if op in ('add', 'sub'):
                a = self.get(args[1])
                b = self.operand2(args[2:], w)
                self.set(args[0], (a + b if op == 'add' else a - b) & mask)
            elif op == 'mov':
                self.set(args[0], self.imm(args[1]) & mask if args[1].startswith('#') else self.get(args[1]))
            elif op == 'adrp':
                self.set(args[0], int(args[1].split()[0], 16))
            elif op in ('lsl', 'lsr'):
                v = self.get(args[1])
                s = self.imm(args[2])
                self.set(args[0], ((v << s) if op == 'lsl' else (v >> s)) & mask)
            elif op == 'mul':
                self.set(args[0], (self.get(args[1]) * self.get(args[2])) & mask)
            elif op == 'udiv':
                d = self.get(args[2])
                self.set(args[0], (self.get(args[1]) // d) if d else 0)
            elif op == 'madd':
                self.set(args[0], (self.get(args[1]) * self.get(args[2]) + self.get(args[3])) & mask)
            elif op == 'orr':
                self.set(args[0], (self.get(args[1]) | self.operand2(args[2:], w)) & mask)
            elif op == 'ubfiz':
                lsb, width = self.imm(args[2]), self.imm(args[3])
                self.set(args[0], ((self.get(args[1]) & ((1 << width) - 1)) << lsb) & mask)
            elif op == 'ubfx':
                lsb, width = self.imm(args[2]), self.imm(args[3])
                self.set(args[0], (self.get(args[1]) >> lsb) & ((1 << width) - 1))
            elif op == 'cmp':
                a = self.get(args[0])
                b = self.operand2(args[1:], w)
                r = (a - b) & mask
                top = 1 << (w - 1)
                self.n = bool(r & top)
                self.z = r == 0
                self.c = a >= b
                self.v = bool(((a ^ b) & (a ^ r)) & top)
            elif op in ('ldr', 'ldrb', 'ldrh', 'str', 'strb', 'strh'):
                size = {'b': 1, 'h': 2}.get(op[-1], 4 if args[0].startswith('w') else 8)
                addr, wb = self.mem_operand(args[1])
                if op.startswith('ldr'):
                    self.set(args[0], self.rd(addr, size))
                else:
                    self.wr(addr, size, self.get(args[0]))
                if wb:
                    self.set(wb, addr)
            elif op in ('stp', 'ldp'):
                size = 4 if args[0].startswith('w') else 8
                addr, wb = self.mem_operand(args[2])
                if len(args) == 4:      # post-index: [sp], #imm
                    post = self.imm(args[3])
                    addr = self.get('sp' if 'sp' in args[2] else args[2].strip('[]'))
                else:
                    post = None
                if op == 'stp':
                    self.wr(addr, size, self.get(args[0]))
                    self.wr(addr + size, size, self.get(args[1]))
                else:
                    self.set(args[0], self.rd(addr, size))
                    self.set(args[1], self.rd(addr + size, size))
                if wb:
                    self.set(wb, addr)
                if post is not None:
                    self.sp = (self.sp + post) & M64
            elif op in ('cbz', 'cbnz'):
                v = self.get(args[0])
                if (v == 0) == (op == 'cbz'):
                    nxt = int(args[1].split()[0], 16)
            elif op == 'b':
                nxt = int(args[0].split()[0], 16)
            elif op.startswith('b.'):
                if self.cond(op[2:]):
                    nxt = int(args[0].split()[0], 16)
            elif op == 'bl':
                name = args[0].split('<')[1].rstrip('>')
                self.stubs[name](self)
            elif op == 'ret':
                nxt = self.x[30]
            else:
                raise NotImplementedError(f'{pc:x}: {op} {ops}')
            pc = nxt
        return steps
