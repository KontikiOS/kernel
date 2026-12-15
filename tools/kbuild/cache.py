# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Content-addressed caches: shared immutable Linux src per patch set, artifact CAS.

A cache hit is an accelerator, never a pass: build.py re-runs every safety gate on
restored artifacts. Keys cover every input that can change the output bits (tarball,
ordered patch hashes, final .config, initramfs, toolchain binary hashes, repro env).
Publication is tmp+rename under a per-key flock; entries are verified by sha256 on
lookup, so a partial/corrupt entry is a miss, not a silent wrong artifact.
Disable everything with KONTIKI_NO_CACHE=1 (independent clean build).
"""
import fcntl
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import tarfile
import time
from pathlib import Path

import inputs
import patchset


def enabled():
    return os.environ.get('KONTIKI_NO_CACHE') != '1'


def root():
    d = Path(os.environ.get('KONTIKI_BUILD_CACHE', '/tmp/opencode/kontikios-build-cache'))
    d.mkdir(parents=True, exist_ok=True)
    return d


def key_for(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def sha(path):
    return inputs.sha256(path)


def disk_free(path=None):
    return shutil.disk_usage(path or root()).free


def ensure_free_space(min_free_gb=None, path=None):
    """Controlled refusal before a heavy build, instead of filling the SSD to 100%."""
    ghb = float(os.environ.get('KONTIKI_MIN_FREE_GB', '15') if min_free_gb is None else min_free_gb)
    free = disk_free(path)
    if free < ghb * 2**30:
        raise RuntimeError(f'only {free / 2**30:.1f} GiB free on {path or root()}, '
                           f'need >= {ghb:.0f} GiB (KONTIKI_MIN_FREE_GB); refusing to build')
    return free


class _FileLock:
    def __init__(self, path, timeout=600):
        self.path, self.timeout = path, timeout

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = open(self.path, 'w')
        t0 = time.time()
        while True:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except BlockingIOError:
                if time.time() - t0 > self.timeout:
                    raise RuntimeError(f'timed out waiting for {self.path}')
                time.sleep(0.5)

    def __exit__(self, *exc):
        fcntl.flock(self.fd, fcntl.LOCK_UN)
        self.fd.close()
        return False


def _check_tree(src, pins):
    mk = (src / 'Makefile').read_text()
    for k, want in (('VERSION', '6'), ('PATCHLEVEL', '12'), ('SUBLEVEL', '0')):
        line = next(l for l in mk.splitlines() if l.startswith(k + ' ='))
        if line.split('=')[1].strip() != want:
            raise RuntimeError(f'shared src is not Linux 6.12.0 ({line})')


def _rmtree_force(p):
    p = Path(p)
    if not p.exists() and not p.is_symlink():
        return
    # Read-only source trees (dirs 0555) cannot be unlinked until the parent
    # directory is writable; chmod top-down before removing.
    try:
        for root, dirs, _files in os.walk(p):
            try:
                os.chmod(root, 0o755)
            except OSError:
                pass
            for d in dirs:
                try:
                    os.chmod(os.path.join(root, d), 0o755)
                except OSError:
                    pass
        os.chmod(p, 0o755)
    except OSError:
        pass
    shutil.rmtree(p, ignore_errors=True)


def _marker_ok(dest, want):
    m = dest / '.kontiki-cache.json'
    if not m.is_file():
        return False
    try:
        marker = json.loads(m.read_text())
        if not isinstance(marker, dict):
            return False
        digest = marker.get('tree_sha256')
        if not isinstance(digest, str) or not digest:
            return False
        if {k: v for k, v in marker.items() if k != 'tree_sha256'} != want:
            return False
        tree = dest / 'linux-6.12'
        if not tree.is_dir() or not (tree / 'Makefile').is_file():
            return False
        return _tree_digest(tree) == digest
    except (ValueError, OSError):
        return False


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _chmod_ro(tree):
    tree = Path(tree)
    try:
        tree.chmod(0o555)
        for p in tree.rglob('*'):
            if p.is_dir() and not p.is_symlink():
                p.chmod(0o555)
            elif p.is_file() and not p.is_symlink():
                # keep exec bits (scripts/*.sh must stay runnable), drop write.
                # Hardlinked files already carry these bits; chmod is idempotent
                # and cannot widen the pristine master's permissions.
                p.chmod(0o555 if p.stat().st_mode & 0o111 else 0o444)
    except OSError as e:
        raise RuntimeError(f'cannot make shared source tree read-only: {e}') from e


def _tree_digest(tree):
    """Deterministic full-tree digest over paths, symlinks, modes and contents."""
    h = hashlib.sha256()

    def walk_dir(path, rel):
        st = os.lstat(path)
        h.update(b'D\0' + rel.encode() + b'\0' + oct(stat.S_IMODE(st.st_mode)).encode() + b'\0')
        with os.scandir(path) as it:
            entries = sorted(it, key=lambda e: e.name)
        for e in entries:
            erel = f'{rel}/{e.name}' if rel else e.name
            try:
                est = e.stat(follow_symlinks=False)
            except OSError:
                h.update(b'E\0' + erel.encode() + b'\0')
                continue
            mode = oct(stat.S_IMODE(est.st_mode)).encode()
            if stat.S_ISLNK(est.st_mode):
                h.update(b'L\0' + erel.encode() + b'\0' + os.readlink(e.path).encode() + b'\0')
            elif stat.S_ISDIR(est.st_mode):
                walk_dir(e.path, erel)
            elif stat.S_ISREG(est.st_mode):
                h.update(b'F\0' + erel.encode() + b'\0' + mode + b'\0')
                with open(e.path, 'rb') as f:
                    h.update(hashlib.file_digest(f, 'sha256').digest())
            else:
                h.update(b'O\0' + erel.encode() + b'\0' + str(est.st_mode).encode() + b'\0')

    walk_dir(tree, '')
    return h.hexdigest()


def _write_marker(tmp, want, tree):
    marker = dict(want)
    marker['tree_sha256'] = _tree_digest(tree)
    (tmp / '.kontiki-cache.json').write_text(json.dumps(marker, indent=1) + '\n')
    return marker


def _master(tarball, pins):
    """Pristine read-only master tree, keyed by tarball sha256 only (src-pristine/)."""
    tsha = pins['linux']['sha256']
    base = root() / 'src-pristine'
    dest = base / tsha
    want = {'v': 3, 'tarball_sha256': tsha}
    tree_rel = f'linux-{pins["linux"]["version"]}'
    if dest.exists() and _marker_ok(dest, want):
        return dest / tree_rel
    with _FileLock(base / f'{tsha}.lock'):
        if dest.exists() and _marker_ok(dest, want):
            return dest / tree_rel
        if dest.exists():
            _rmtree_force(dest)
        tmp = base / f'.tmp-{tsha}-{os.getpid()}'
        _rmtree_force(tmp)
        tmp.mkdir(parents=True)
        try:
            with tarfile.open(tarball) as t:
                t.extractall(tmp, filter='data') if sys.version_info >= (3, 12) else t.extractall(tmp)
            _check_tree(tmp / tree_rel, pins)
            _chmod_ro(tmp / tree_rel)
            _write_marker(tmp, want, tmp / tree_rel)
            os.rename(tmp, dest)
        except Exception:
            _rmtree_force(tmp)
            raise
        return dest / tree_rel


def shared_src(tarball, pins, patch_groups, log=None):
    """-> (src_dir, applied, key). One read-only tree per (tarball, ordered patch set).

    Mutually exclusive patch groups never merge: the key is the exact ordered list.
    Trees are hardlink copies of the pristine master (patched files get fresh
    inodes — GNU patch renames; read-only modes make any accidental in-place
    write fail loudly instead of corrupting the master or sibling trees).
    Publication is atomic; an interrupted creator only leaves .tmp-* dirs,
    which the next caller (or `cache gc`) removes. kbuild always builds with
    O=<per-profile out>, so the published tree is only ever read.
    """
    applied_want = [(p['file'], p['sha256']) for p in patchset.select(patch_groups)]
    payload = {'tarball_sha256': pins['linux']['sha256'],
               'patches': [list(x) for x in applied_want]}
    key = key_for(payload)
    if not applied_want:
        return _master(tarball, pins), applied_want, key
    base = root() / 'src'
    dest = base / key
    want = {'key': key, 'v': 3, **payload}  # v3: per-tree integrity digest
    if dest.exists() and _marker_ok(dest, want):
        _check_tree(dest / 'linux-6.12', pins)
        return dest / 'linux-6.12', applied_want, key
    with _FileLock(base / f'{key}.lock'):
        if dest.exists() and _marker_ok(dest, want):
            _check_tree(dest / 'linux-6.12', pins)
            return dest / 'linux-6.12', applied_want, key
        if dest.exists():  # incomplete/corrupt entry from an interrupted creator
            _rmtree_force(dest)
        tmp = base / f'.tmp-{key}-{os.getpid()}'
        _rmtree_force(tmp)
        tmp.mkdir(parents=True)
        try:
            master = _master(tarball, pins)
            shutil.copytree(master, tmp / 'linux-6.12', symlinks=True, copy_function=_link_or_copy)
            src = tmp / 'linux-6.12'
            for p in [src] + list(src.rglob('*')):  # dirs are fresh inodes; writable for patching
                if p.is_dir() and not p.is_symlink():
                    try:
                        p.chmod(0o755)
                    except OSError:
                        pass
            _check_tree(src, pins)

            class _Log:
                def write(self, s):
                    if log:
                        log.write(s)
            applied = patchset.apply(src, patch_groups, _Log())
            if applied != applied_want:
                raise RuntimeError('shared src patch application diverged from series selection')
            if any(f.startswith('0000-') for f, _h in applied):
                marker = 'bool arm64_use_ng_mappings __read_mostly = false;'
                if marker not in (src / 'arch/arm64/kernel/cpufeature.c').read_text():
                    raise RuntimeError('arm64 early BSS fix missing from shared src')
            _chmod_ro(src)
            _write_marker(tmp, want, src)
            os.rename(tmp, dest)
        except Exception:
            _rmtree_force(tmp)
            raise
        return dest / 'linux-6.12', applied_want, key


def pristine_src(tarball, pins):
    """Unpatched shared tree (testenv): the pristine master, keyed by tarball."""
    return _master(tarball, pins)


# --- artifact CAS ------------------------------------------------------------

def _entry_dir(kind, key):
    return root() / 'artifacts' / kind / key


def _verify_entry(d):
    meta_f = d / 'sha256.json'
    if not meta_f.is_file():
        return False
    try:
        meta = json.loads(meta_f.read_text())
        return all((d / rel).is_file() and sha(d / rel) == h for rel, h in meta.items())
    except (ValueError, OSError):
        return False


def lookup(kind, key):
    """-> entry dir if present AND every blob hashes to its recorded value, else None."""
    if not enabled() or os.environ.get('KONTIKI_NO_CAS') == '1':
        return None
    d = _entry_dir(kind, key)
    if d.is_dir() and _verify_entry(d):
        try:
            (d / '.access').touch(exist_ok=True)
        except OSError:
            pass
        return d
    return None


def store(kind, key, files):
    """files: {relative_name: Path}. Atomic tmp+rename; concurrent stores are safe."""
    if not enabled() or os.environ.get('KONTIKI_NO_CAS') == '1':
        return None
    d = _entry_dir(kind, key)
    if d.is_dir() and _verify_entry(d):
        return d
    with _FileLock(d.parent / f'{key}.lock'):
        if d.is_dir() and _verify_entry(d):
            return d
        tmp = d.parent / f'.tmp-{key}-{os.getpid()}'
        shutil.rmtree(tmp, ignore_errors=True)
        tmp.mkdir(parents=True)
        meta = {}
        for rel, srcp in files.items():
            dst = tmp / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(srcp, dst)
            meta[rel] = sha(dst)
        (tmp / 'sha256.json').write_text(json.dumps(meta, indent=1) + '\n')
        if d.exists():
            shutil.rmtree(d)
        os.rename(tmp, d)
        return d


def restore(entry, files):
    """files: {relative_name: dest_path}. Hashes were verified by lookup()."""
    entry = Path(entry)
    lock_fd = None
    if entry.parent.parent.name == 'artifacts':
        try:
            lock_fd = open(entry.parent / f'{entry.name}.lock', 'a+')
            fcntl.flock(lock_fd, fcntl.LOCK_SH)
        except OSError:
            if lock_fd:
                lock_fd.close()
            lock_fd = None
    try:
        for rel, dst in files.items():
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(entry / rel, dst)
        try:
            (entry / '.access').touch(exist_ok=True)
        except OSError:
            pass
    finally:
        if lock_fd is not None:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                lock_fd.close()


_KEY_ENV_VARS = (
    'KCFLAGS', 'KBUILD_CFLAGS', 'KBUILD_AFLAGS', 'KBUILD_LDFLAGS', 'LDFLAGS',
    'CFLAGS', 'HOSTCFLAGS', 'HOSTLDFLAGS', 'CROSS_COMPILE', 'LLVM', 'CC', 'LD',
    'AR', 'NM', 'OBJCOPY', 'OBJDUMP', 'STRIP', 'READELF', 'HOSTCC', 'HOSTCXX',
    'KBUILD_BUILD_TIMESTAMP', 'KBUILD_BUILD_USER', 'KBUILD_BUILD_HOST',
    'KBUILD_BUILD_VERSION', 'SOURCE_DATE_EPOCH', 'LC_ALL', 'LANG', 'TZ',
)


def _code_hashes(rels):
    out = {}
    for rel in rels:
        p = inputs.REPO / rel
        if p.is_file():
            out[rel] = sha(p)
    return out


_BUILD_CODE = ('tools/kbuild/build.py', 'tools/kbuild/checks.py', 'tools/kbuild/kconfig.py',
               'tools/kbuild/patchset.py', 'tools/kbuild/inputs.py')
_DTB_CODE = ('tools/kbuild/build.py', 'tools/kbuild/checks.py')
_PACKER_CODE = ('tools/boot/build_mainline_boot.py', 'tools/boot/build_ram_probe.py')


def _effective_env(toolchain):
    base = getattr(toolchain, 'make_env', None) or os.environ
    return {k: base[k] for k in _KEY_ENV_VARS if k in base}


def compile_key(src_key, config_path, ramfs_path, toolchain, pins):
    make_cc = toolchain.make_cc() if callable(getattr(toolchain, 'make_cc', None)) else 'unknown'
    return key_for({
        'src_key': src_key,
        'final_config_sha256': sha(config_path),
        'initramfs_sha256': sha(ramfs_path),
        'toolchain_bin_sha256': getattr(toolchain, 'bin_hashes', {}),
        'toolchain_versions': getattr(toolchain, 'versions', {}),
        'host_tool_versions': getattr(toolchain, 'host_tool_versions', {}),
        'repro': pins.get('reproducible_build', {}),
        'env': _effective_env(toolchain),
        'cc': make_cc,
        'build_code_sha256': _code_hashes(_BUILD_CODE),
        'flags': {'ARCH': 'arm64', 'LLVM': '1'},
    })


def dtb_key(preprocessed_path, dtc_path, flags=None):
    return key_for({
        'preprocessed_sha256': sha(preprocessed_path),
        'dtc_sha256': sha(dtc_path),
        'flags': flags or ['-I', 'dts', '-O', 'dtb', '-'],
        'build_code_sha256': _code_hashes(_DTB_CODE),
    })


def boot_key(image_gz_path, dtb_path, cmdline, stock_path):
    return key_for({
        'image_gz_sha256': sha(image_gz_path),
        'dtb_sha256': sha(dtb_path),
        'cmdline': cmdline,
        'stock_sha256': sha(stock_path),
        'packer_code_sha256': _code_hashes(_PACKER_CODE),
    })


_GATE_EXCLUDE_DIRS = {'.git', 'build', 'artifacts', 'qa-evidence', '__pycache__', '.venv'}
_GATE_KEY_VERSION = 3


def _host_tool_version(tool):
    import shutil
    import subprocess
    path = shutil.which(tool)
    if not path:
        return None
    try:
        r = subprocess.run([path, '--version'], capture_output=True, text=True, timeout=5)
        text = (r.stdout or r.stderr).strip().splitlines()
        return text[0].strip() if text else f'sha256:{sha(path)}'
    except (OSError, Exception):
        try:
            return f'sha256:{sha(path)}'
        except OSError:
            return None


def _pinned_inputs_identity(repo):
    """Identity of resolved external pinned inputs (never fails on missing inputs)."""
    import shutil
    import subprocess
    pins_f = repo / 'integration' / 'pins.json'
    if not pins_f.is_file():
        return {}
    try:
        pins = json.loads(pins_f.read_text())
    except (OSError, ValueError):
        return {}
    out = {}

    def resolve(name, spec):
        env_name = 'KONTIKI_INPUT_' + re.sub(r'\W', '_', name).upper()
        env = os.environ.get(env_name)
        candidates = ([Path(env)] if env else []) + [(repo / rel).resolve() for rel in spec.get('search', [])]
        for c in candidates:
            if c.is_file():
                return c
        return None

    for key in ('linux', 'stock_boot', 'qemu_user'):
        spec = pins.get(key)
        if isinstance(spec, dict) and 'search' in spec:
            c = resolve(key, spec)
            out[key] = sha(c) if c else None
    for name, spec in (pins.get('initramfs') or {}).items():
        c = resolve(name, spec)
        out[f'initramfs:{name}'] = sha(c) if c else None
    tc = pins.get('toolchain')
    if isinstance(tc, dict):
        root = None
        env_root = os.environ.get('KONTIKI_TOOLCHAIN')
        cands = ([Path(env_root)] if env_root else []) + [(repo / rel).resolve() for rel in tc.get('search', [])]
        for c in cands:
            if (c / 'bin' / 'clang').is_file():
                root = c
                break
        if root:
            versions = {}
            env = dict(os.environ)
            env['PATH'] = f'{root}/bin:' + env.get('PATH', '')
            env['LD_LIBRARY_PATH'] = f'{root}/lib:' + env.get('LD_LIBRARY_PATH', '')
            for tool in ('clang', 'ld.lld'):
                try:
                    r = subprocess.run([str(root / 'bin' / tool), '--version'],
                                       capture_output=True, text=True, timeout=10, env=env)
                    versions[tool] = (r.stdout or r.stderr).strip().splitlines()[0]
                except Exception:
                    versions[tool] = None
            bin_hashes = {}
            tools = set(tc.get('required_tools', [])) | {'clang', 'ld.lld'}
            for tool in sorted(tools):
                p = root / 'bin' / tool
                if p.is_file():
                    bin_hashes[f'bin/{tool}'] = sha(p)
            out['toolchain'] = {'root': str(root), 'versions': versions, 'bin_sha256': bin_hashes}
        else:
            out['toolchain'] = None
        out['host_tools'] = {t: _host_tool_version(t) for t in pins.get('host_tools', [])}
    return out


def gate_key(repo):
    """Content identity of every repo input plus test environment/pinned inputs."""
    repo = Path(repo)
    h = hashlib.sha256()
    h.update(f'v{_GATE_KEY_VERSION}\0'.encode())
    head = _git(repo, ['rev-parse', 'HEAD'])
    diff = _git(repo, ['diff', '--binary', 'HEAD', '--', '.', ':!build', ':!artifacts', ':!qa-evidence'])
    h.update(b'head\0' + head.encode() + b'\0diff\0' + diff.encode() + b'\0')
    for dirpath, dirs, files in os.walk(repo):
        dirs[:] = sorted(d for d in dirs
                         if d not in _GATE_EXCLUDE_DIRS and not (Path(dirpath) / d).is_symlink())
        for name in sorted(files):
            p = Path(dirpath) / name
            rel = str(p.relative_to(repo))
            if rel == 'integration/pins.json':
                pass  # hashed like every other input below
            try:
                if p.is_symlink():
                    h.update(b'L\0' + rel.encode() + b'\0' + os.readlink(p).encode() + b'\0')
                elif p.is_file():
                    h.update(b'F\0' + rel.encode() + b'\0' + sha(p).encode() + b'\0')
            except OSError:
                h.update(b'E\0' + rel.encode() + b'\0')
    h.update(b'env\0' + json.dumps({
        'python': sys.version,
        'executable': sys.executable,
        'pins': _pinned_inputs_identity(repo),
    }, sort_keys=True).encode())
    return h.hexdigest()


def _git(repo, args):
    import subprocess
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ''


def file_lock(path, timeout=3600):
    return _FileLock(path, timeout=timeout)


def gate_record(key, passed):
    d = root() / 'gates'
    d.mkdir(parents=True, exist_ok=True)
    f = d / f'{key}.json'
    with _FileLock(d / '.lock'):
        if passed:
            tmp = d / f'.{key}.{os.getpid()}.tmp'
            tmp.write_text(json.dumps({'key': key, 'passed': True, 'ts': int(time.time())}) + '\n')
            os.replace(tmp, f)
            return f
        f.unlink(missing_ok=True)
        return None


def gate_passed(key):
    f = root() / 'gates' / f'{key}.json'
    try:
        return json.loads(f.read_text()).get('passed') is True
    except (ValueError, OSError):
        return False


# --- stats / verify / gc (Phase 9) -------------------------------------------

def _dir_bytes(p, seen=None):
    """Allocated bytes; hardlinked inodes counted once when `seen` is shared."""
    s = 0
    for r, _ds, fs in os.walk(p):
        for f in fs:
            try:
                st = os.lstat(os.path.join(r, f))
            except OSError:
                continue
            if seen is not None and st.st_nlink > 1:
                key = (st.st_dev, st.st_ino)
                if key in seen:
                    continue
                seen.add(key)
            s += st.st_blocks * 512
    return s


def stats():
    out = {'root': str(root()), 'free_gib': round(disk_free() / 2**30, 2), 'src': [], 'artifacts': []}
    seen = set()  # hardlink-shared files counted once across all trees
    for kind in ('src-pristine', 'src'):
        b = root() / kind
        if b.is_dir():
            for e in sorted(b.iterdir()):
                if e.is_dir() and not e.name.startswith('.tmp'):
                    out['src'].append({'key': f'{kind}/{e.name[:12]}',
                                       'gib': round(_dir_bytes(e, seen) / 2**30, 2)})
    b = root() / 'artifacts'
    if b.is_dir():
        for e in sorted(b.rglob('sha256.json')):
            out['artifacts'].append({'entry': str(e.parent.relative_to(b)),
                                     'gib': round(_dir_bytes(e.parent) / 2**30, 3),
                                     'mtime': int(e.stat().st_mtime)})
    return out


def verify_all():
    """-> (checked, bad:[paths]). Read-only: reports, never deletes."""
    bad, checked = [], 0
    b = root() / 'artifacts'
    if b.is_dir():
        for meta in sorted(b.rglob('sha256.json')):
            checked += 1
            if not _verify_entry(meta.parent):
                bad.append(str(meta.parent))
    src_markers = []
    for kind in ('src', 'src-pristine'):
        if (root() / kind).is_dir():
            src_markers += list((root() / kind).glob('*/.kontiki-cache.json'))
    for e in src_markers:
        checked += 1
        try:
            marker = json.loads(e.read_text())
            if not isinstance(marker, dict):
                bad.append(str(e.parent))
                continue
            want = {k: v for k, v in marker.items() if k != 'tree_sha256'}
            if not _marker_ok(e.parent, want):
                bad.append(str(e.parent))
        except (ValueError, OSError):
            bad.append(str(e.parent))
    return checked, bad


def _try_lock_file(path):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = open(path, 'a+')
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fd.close()
        return None
    return fd


def _unlock_file(fd):
    try:
        fcntl.flock(fd, fcntl.LOCK_UN)
    finally:
        fd.close()


def _entry_access(p):
    for name in ('.access', 'sha256.json'):
        f = p / name
        if f.is_file():
            try:
                return f.stat().st_mtime
            except OSError:
                pass
    return 0.0


def gc(dry_run=False, max_gib=None):
    """Opt-in cleanup of OUR cache only: tmp leftovers, then LRU artifacts over budget.

    Never touches anything outside root() (no build trees, no evidence, no git).
    Tmp dirs are skipped when locked by an active creator or younger than the
    grace period; artifact entries are lock-aware and use access-time LRU.
    """
    budget = float(os.environ.get('KONTIKI_CACHE_MAX_GB', '30') if max_gib is None else max_gib)
    grace = float(os.environ.get('KONTIKI_CACHE_TMP_GRACE_SEC', '300'))
    now = time.time()
    removed, freed = [], 0
    tmp_parents = sorted({tmp.parent for tmp in root().rglob('.tmp-*') if tmp.is_dir()})
    for parent in tmp_parents:
        for tmp in sorted(p for p in parent.glob('.tmp-*') if p.is_dir()):
            try:
                age = now - tmp.stat().st_mtime
            except OSError:
                continue
            if age < grace:
                continue
            m = re.match(r'^\.tmp-(.+)-\d+$', tmp.name)
            lock_path = parent / (f'{m.group(1)}.lock' if m else '.gc.lock')
            fd = _try_lock_file(lock_path)
            if fd is None:
                continue
            try:
                try:
                    if now - tmp.stat().st_mtime < grace:
                        continue
                except OSError:
                    continue
                freed += _dir_bytes(tmp)
                removed.append(str(tmp))
                if not dry_run:
                    trash = parent / f'.trash-{tmp.name}-{os.getpid()}'
                    try:
                        os.replace(tmp, trash)
                        shutil.rmtree(trash, ignore_errors=True)
                    except OSError:
                        pass
            finally:
                _unlock_file(fd)
    entries = []
    b = root() / 'artifacts'
    if b.is_dir():
        for meta in b.rglob('sha256.json'):
            entries.append((_entry_access(meta.parent), meta.parent, _dir_bytes(meta.parent)))
    total = sum(s for _t, _p, s in entries)
    for _t, p, s in sorted(entries):  # least recently used first
        if total <= budget * 2**30:
            break
        fd = _try_lock_file(p.parent / f'{p.name}.lock')
        if fd is None:
            continue
        try:
            if not p.is_dir():
                continue
            size = _dir_bytes(p)
            freed += size
            total -= size
            removed.append(str(p))
            if not dry_run:
                trash = p.parent / f'.trash-{p.name}-{os.getpid()}'
                try:
                    os.replace(p, trash)
                    shutil.rmtree(trash, ignore_errors=True)
                except OSError:
                    pass
        finally:
            _unlock_file(fd)
    return {'dry_run': dry_run, 'removed': removed, 'freed_gib': round(freed / 2**30, 3),
            'remaining_gib': round(total / 2**30, 3)}
