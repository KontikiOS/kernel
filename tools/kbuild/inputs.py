# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Locate and verify every pinned external input; never trusts a path without its SHA-256."""
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class InputError(Exception):
    """A pinned input is missing or does not match its pin. Never downgraded to a skip."""


def load_pins():
    return json.loads((REPO / 'integration' / 'pins.json').read_text())


def sha256(path, bufsize=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(bufsize):
            h.update(chunk)
    return h.hexdigest()


def _candidates(name, search):
    env = os.environ.get('KONTIKI_INPUT_' + re.sub(r'\W', '_', name).upper())
    if env:
        yield Path(env)
    for rel in search:
        yield (REPO / rel).resolve()


def find(name, spec):
    """Return the first candidate whose SHA-256 equals the pin."""
    tried = []
    for c in _candidates(name, spec['search']):
        if not c.is_file():
            tried.append(f'{c} (missing)')
            continue
        got = sha256(c)
        if got == spec['sha256']:
            return c
        tried.append(f'{c} (sha256 {got[:16]}... != pin {spec["sha256"][:16]}...)')
    raise InputError(f'pinned input {name!r} not found:\n  ' + '\n  '.join(tried))


class Toolchain:
    """Pinned LLVM bundle (clang/lld/bc) with the environment needed to run it."""

    def __init__(self, pins):
        spec = pins['toolchain']
        self.root = None
        for rel in [os.environ.get('KONTIKI_TOOLCHAIN')] + spec['search']:
            if not rel:
                continue
            c = (REPO / rel).resolve()
            if (c / 'bin' / 'clang').is_file():
                self.root = c
                break
        if self.root is None:
            raise InputError('pinned LLVM toolchain not found (KONTIKI_TOOLCHAIN or ' + ', '.join(spec['search']) + ')')
        self.env = dict(os.environ)
        self.env['PATH'] = f'{self.root}/bin:' + self.env['PATH']
        self.env['LD_LIBRARY_PATH'] = f'{self.root}/lib:' + self.env.get('LD_LIBRARY_PATH', '')
        for var, val in pins['reproducible_build'].items():
            self.env[var] = val
        missing = [t for t in spec['required_tools'] if not (self.root / 'bin' / t).exists()]
        if missing:
            raise InputError(f'toolchain {self.root} lacks {missing}')
        self.versions = {}
        for tool, key in (('clang', 'clang_version'), ('ld.lld', 'lld_version')):
            out = subprocess.run([str(self.root / 'bin' / tool), '--version'], capture_output=True,
                                 text=True, env=self.env).stdout
            m = re.search(r'(?:version|LLD) (\d+\.\d+\.\d+)', out)
            self.versions[tool] = m.group(1) if m else out.splitlines()[0]
            if self.versions[tool] != spec[key]:
                raise InputError(f'{tool} is {self.versions[tool]}, pin requires {spec[key]}')

    def run(self, args, **kw):
        return subprocess.run([str(a) for a in args], env=self.env, **kw)

    def bin(self, name):
        return self.root / 'bin' / name


def check_host_tools(pins):
    missing = [t for t in pins['host_tools'] if shutil.which(t) is None]
    if missing:
        raise InputError(f'missing host tools: {missing}')


class Inputs:
    def __init__(self, need=('linux', 'toolchain', 'stock_boot', 'initramfs')):
        self.pins = load_pins()
        p = self.pins
        check_host_tools(p)
        self.linux = find('linux', p['linux']) if 'linux' in need else None
        self.toolchain = Toolchain(p) if 'toolchain' in need else None
        self.stock_boot = find('stock_boot', p['stock_boot']) if 'stock_boot' in need else None
        self.initramfs = {}
        if 'initramfs' in need:
            for n, spec in p['initramfs'].items():
                self.initramfs[n] = find(n, spec)
