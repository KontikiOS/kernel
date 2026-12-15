# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Locate and verify every pinned external input; never trusts a path without its SHA-256."""
import functools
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


_MAKE_ENV_ALLOW = (
    'PATH', 'HOME', 'TMPDIR', 'TMP', 'TEMP', 'LD_LIBRARY_PATH', 'LANG', 'LC_ALL',
    'LC_CTYPE', 'TZ', 'SOURCE_DATE_EPOCH', 'KBUILD_BUILD_TIMESTAMP',
    'KBUILD_BUILD_USER', 'KBUILD_BUILD_HOST', 'KBUILD_BUILD_VERSION',
    'CCACHE_DIR', 'CCACHE_MAXSIZE', 'CCACHE_SLOPPINESS', 'CCACHE_DISABLE',
    'KCFLAGS', 'KBUILD_CFLAGS', 'KBUILD_AFLAGS', 'KBUILD_LDFLAGS', 'LDFLAGS',
    'CFLAGS', 'HOSTCFLAGS', 'HOSTLDFLAGS', 'CROSS_COMPILE', 'LLVM', 'CC', 'LD',
    'AR', 'NM', 'OBJCOPY', 'OBJDUMP', 'STRIP', 'READELF', 'HOSTCC', 'HOSTCXX',
)


def _make_env(env):
    """Sanitized environment for make: no arbitrary inherited variables."""
    return {k: env[k] for k in _MAKE_ENV_ALLOW if k in env}


@functools.lru_cache(maxsize=None)
def _host_tool_version(tool):
    path = shutil.which(tool)
    if not path:
        return None
    try:
        r = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=5)
        lines = (r.stdout or r.stderr).strip().splitlines()
        return lines[0].strip() if lines else f'sha256:{sha256(path)}'
    except (OSError, subprocess.SubprocessError):
        try:
            return f'sha256:{sha256(path)}'
        except OSError:
            return None


def host_tool_versions(pins):
    return {t: _host_tool_version(t) for t in pins.get('host_tools', [])}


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
        # Binary hashes, not just versions: a patched libclang with the same
        # --version must not produce a cache hit for a different compiler.
        self.bin_hashes = {}
        for tool in spec['required_tools']:
            p = self.root / 'bin' / tool
            if p.is_file():
                self.bin_hashes[f'bin/{tool}'] = sha256(p)
        for lib in sorted((self.root / 'lib').glob('libclang-cpp.so*')) + \
                sorted((self.root / 'lib').glob('libLLVM*.so*')):
            if lib.is_file():
                self.bin_hashes[f'lib/{lib.name}'] = sha256(lib)
        clang_res = self.root / 'lib' / 'clang'
        if clang_res.is_dir():
            for p in sorted(clang_res.rglob('*')):
                if p.is_file() and not p.is_symlink():
                    self.bin_hashes[f'lib/clang/{p.relative_to(clang_res)}'] = sha256(p)
        self.host_tool_versions = host_tool_versions(pins)
        self.ccache = _ccache_env(self.env)
        self.make_env = _make_env(self.env)

    def run(self, args, **kw):
        return subprocess.run([str(a) for a in args], env=self.env, **kw)

    def make_cc(self):
        """Kernel CC= value: ccache-fronted clang when available, else plain clang.
        Passed on the make command line (env CC is overridden by the kernel Makefile)."""
        return 'ccache clang' if self.ccache else 'clang'

    def bin(self, name):
        return self.root / 'bin' / name


def _ccache_env(env):
    """Enable persistent ccache in `env` (in place). Returns True if active.

    Safe settings only: no sloppiness is forced on (empty). Size is capped and
    space-aware defaults live in cache.py; KONTIKI_NO_CCACHE=1 disables, and a
    missing binary is a plain clang build, never an error.

    Opt-in (KONTIKI_CCACHE=1): measured on this machine, ccache neighbour hit
    rate is ~0 (autoconf.h content + per-patch-set srctree paths enter ccache's
    key) and cold builds pay miss overhead, while exact repeats are already
    ~5s via the artifact CAS. See BUILD_PERFORMANCE_REPORT.md.
    """
    if os.environ.get('KONTIKI_CCACHE') != '1':
        return False
    if os.environ.get('KONTIKI_NO_CCACHE') == '1' or os.environ.get('KONTIKI_NO_CACHE') == '1':
        return False
    exe = shutil.which('ccache', path=env.get('PATH')) or \
        shutil.which('ccache', path=os.environ.get('KONTIKI_CCACHE_DIR_BIN', ''))
    if not exe:
        cand = Path(os.environ.get('KONTIKI_BUILD_CACHE', '/tmp/opencode/kontikios-build-cache')) / 'ccache-bin' / 'ccache'
        exe = str(cand) if cand.is_file() else None
    if not exe:
        return False
    env['CCACHE_DIR'] = os.environ.get('CCACHE_DIR') or \
        str(Path(os.environ.get('KONTIKI_BUILD_CACHE', '/tmp/opencode/kontikios-build-cache')) / 'ccache')
    env['CCACHE_MAXSIZE'] = os.environ.get('CCACHE_MAXSIZE', '20G')
    env['CCACHE_SLOPPINESS'] = ''
    bindir = str(Path(exe).parent)
    if bindir not in env.get('PATH', ''):
        env['PATH'] = bindir + ':' + env['PATH']
    return True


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
