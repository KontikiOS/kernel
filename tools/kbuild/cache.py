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
import shutil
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
    def onerr(fn, path, exc):
        try:
            os.chmod(path, 0o755)
            fn(path)
        except OSError:
            raise exc[1]
    shutil.rmtree(p, ignore_errors=True, onerror=onerr)


def _marker_ok(dest, want):
    m = dest / '.kontiki-cache.json'
    if not m.is_file():
        return False
    try:
        return json.loads(m.read_text()) == want and (dest / 'linux-6.12' / 'Makefile').is_file()
    except (ValueError, OSError):
        return False


def _link_or_copy(src, dst):
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def _chmod_ro(tree):
    for p in tree.rglob('*'):
        try:
            if p.is_dir() and not p.is_symlink():
                p.chmod(0o555)
            elif p.is_file() and not p.is_symlink():
                # keep exec bits (scripts/*.sh must stay runnable), drop write.
                # Hardlinked files already carry these bits; chmod is idempotent
                # and cannot widen the pristine master's permissions.
                p.chmod(0o555 if p.stat().st_mode & 0o111 else 0o444)
        except OSError:
            pass


def _master(tarball, pins):
    """Pristine read-only master tree, keyed by tarball sha256 only (src-pristine/)."""
    tsha = pins['linux']['sha256']
    base = root() / 'src-pristine'
    dest = base / tsha
    want = {'v': 2, 'tarball_sha256': tsha}
    if dest.exists() and _marker_ok(dest, want):
        return dest / f'linux-{pins["linux"]["version"]}'
    with _FileLock(base / f'{tsha}.lock'):
        if dest.exists() and _marker_ok(dest, want):
            return dest / f'linux-{pins["linux"]["version"]}'
        if dest.exists():
            _rmtree_force(dest)
        tmp = base / f'.tmp-{tsha}-{os.getpid()}'
        _rmtree_force(tmp)
        tmp.mkdir(parents=True)
        with tarfile.open(tarball) as t:
            t.extractall(tmp, filter='data') if sys.version_info >= (3, 12) else t.extractall(tmp)
        _check_tree(tmp / f'linux-{pins["linux"]["version"]}', pins)
        (tmp / '.kontiki-cache.json').write_text(json.dumps(want, indent=1) + '\n')
        _chmod_ro(tmp)
        os.rename(tmp, dest)
        return dest / f'linux-{pins["linux"]["version"]}'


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
    want = {'key': key, 'v': 2, **payload}  # v2: exec bits preserved (v1 broke scripts/*.sh)
    if dest.exists() and _marker_ok(dest, want):
        _check_tree(dest / 'linux-6.12', pins)
        return dest / 'linux-6.12', applied_want, key
    with _FileLock(base / f'{key}.lock'):
        if dest.exists() and _marker_ok(dest, want):
            return dest / 'linux-6.12', applied_want, key
        if dest.exists():  # incomplete/corrupt entry from an interrupted creator
            _rmtree_force(dest)
        tmp = base / f'.tmp-{key}-{os.getpid()}'
        _rmtree_force(tmp)
        tmp.mkdir(parents=True)
        master = _master(tarball, pins)
        shutil.copytree(master, tmp / 'linux-6.12', symlinks=True, copy_function=_link_or_copy)
        src = tmp / 'linux-6.12'
        for p in src.rglob('*'):  # dirs are fresh inodes; writable for patching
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
        (tmp / '.kontiki-cache.json').write_text(json.dumps(want, indent=1) + '\n')
        _chmod_ro(tmp)
        os.rename(tmp, dest)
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
    return d if d.is_dir() and _verify_entry(d) else None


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
    for rel, dst in files.items():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(entry / rel, dst)


def compile_key(src_key, config_path, ramfs_path, toolchain, pins):
    return key_for({
        'src_key': src_key,
        'final_config_sha256': sha(config_path),
        'initramfs_sha256': sha(ramfs_path),
        'toolchain_bin_sha256': toolchain.bin_hashes,
        'toolchain_versions': toolchain.versions,
        'repro': pins['reproducible_build'],
        'flags': {'ARCH': 'arm64', 'LLVM': '1'},
    })


def dtb_key(preprocessed_path, dtc_path):
    return key_for({'preprocessed_sha256': sha(preprocessed_path), 'dtc_sha256': sha(dtc_path)})


def boot_key(image_gz_path, dtb_path, cmdline, stock_path):
    return key_for({'image_gz_sha256': sha(image_gz_path), 'dtb_sha256': sha(dtb_path),
                    'cmdline': cmdline, 'stock_sha256': sha(stock_path)})


def gate_key(repo):
    """Inputs that can change offline-test outcomes; changes anywhere bust the cache."""
    h = hashlib.sha256()
    st = _git(repo, ['status', '--porcelain', '--', '.', ':!build', ':!artifacts'])
    h.update((_git(repo, ['rev-parse', 'HEAD']) + '\0' + st).encode())
    for sub in ('tools', 'integration'):
        for p in sorted((repo / sub).rglob('*')):
            if p.is_file() and p.suffix in ('.py', '.json', '.patch', '.config', '.dtsi', '.dts'):
                h.update(str(p.relative_to(repo)).encode() + b'\0' + sha(p).encode() + b'\0')
    return h.hexdigest()


def _git(repo, args):
    import subprocess
    r = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ''


def gate_record(key, passed):
    d = root() / 'gates'
    d.mkdir(parents=True, exist_ok=True)
    f = d / f'{key}.json'
    if passed:
        f.write_text(json.dumps({'key': key, 'passed': True, 'ts': int(time.time())}) + '\n')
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
            want = json.loads(e.read_text())
            if not _marker_ok(e.parent, want):
                bad.append(str(e.parent))
        except ValueError:
            bad.append(str(e.parent))
    return checked, bad


def gc(dry_run=False, max_gib=None):
    """Opt-in cleanup of OUR cache only: tmp leftovers, then LRU artifacts over budget.

    Never touches anything outside root() (no build trees, no evidence, no git).
    """
    budget = float(os.environ.get('KONTIKI_CACHE_MAX_GB', '30') if max_gib is None else max_gib)
    removed, freed = [], 0
    for tmp in root().rglob('.tmp-*'):
        if tmp.is_dir():
            freed += _dir_bytes(tmp)
            removed.append(str(tmp))
            if not dry_run:
                shutil.rmtree(tmp, ignore_errors=True)
    entries = []
    b = root() / 'artifacts'
    if b.is_dir():
        for meta in b.rglob('sha256.json'):
            entries.append((meta.stat().st_mtime, meta.parent, _dir_bytes(meta.parent)))
    total = sum(s for _t, _p, s in entries)
    for _t, p, s in sorted(entries):  # oldest first
        if total <= budget * 2**30:
            break
        freed += s
        total -= s
        removed.append(str(p))
        if not dry_run:
            shutil.rmtree(p, ignore_errors=True)
    # ccache's own eviction honours its max_size; just report tmp frees here
    return {'dry_run': dry_run, 'removed': removed, 'freed_gib': round(freed / 2**30, 3),
            'remaining_gib': round(total / 2**30, 3)}
