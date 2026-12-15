# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""The one supported way to build a Kon-Tiki 2 RAM image."""
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import cache as cachemod
import checks
import dtinspect as dt
import inputs
import kconfig
import patchset
import profiles
import sched

BOOT = profiles.BOOT
sys.path.insert(0, str(BOOT))
import build_mainline_boot as bmb  # noqa: E402  (pinned packager, shared with the legacy tools)
import build_ram_probe as brp  # noqa: E402

BUILD_ROOT = inputs.REPO / 'build'


class BuildError(Exception):
    pass


def sh(cmd, log, **kw):
    log.write('$ ' + ' '.join(str(c) for c in cmd) + '\n')
    log.flush()
    r = subprocess.run([str(c) for c in cmd], stdout=log, stderr=subprocess.STDOUT, **kw)
    if r.returncode:
        raise BuildError(f'command failed ({r.returncode}): {" ".join(str(c) for c in cmd)} (see build.log)')


def git_state():
    def g(*a):
        r = subprocess.run(['git', '-C', str(inputs.REPO), *a], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None
    return {'head': g('rev-parse', 'HEAD'), 'branch': g('rev-parse', '--abbrev-ref', 'HEAD'),
            'dirty': bool(g('status', '--porcelain', '--', '.', ':!build', ':!artifacts'))}


def extract(tarball, dest, pins):
    with tarfile.open(tarball) as t:
        t.extractall(dest, filter='data') if sys.version_info >= (3, 12) else t.extractall(dest)
    src = dest / f'linux-{pins["linux"]["version"]}'
    mk = (src / 'Makefile').read_text()
    for key, want in (('VERSION', '6'), ('PATCHLEVEL', '12'), ('SUBLEVEL', '0')):
        line = next(l for l in mk.splitlines() if l.startswith(key + ' ='))
        if line.split('=')[1].strip() != want:
            raise BuildError(f'extracted tree is not Linux 6.12.0 ({line})')
    return src


def preprocess_dts(tc, src, dts, dtc, out_dtb, dts_dir):
    pre = tc.run([tc.bin('clang'), '-E', '-nostdinc', '-undef', '-D__DTS__', '-x', 'assembler-with-cpp',
                  f'-I{src}/arch/arm64/boot/dts/qcom', f'-I{src}/include', f'-I{dts_dir}', str(dts)],
                 capture_output=True, text=True)
    if pre.returncode:
        raise BuildError(f'DTS preprocessing failed:\n{pre.stderr}')
    r = subprocess.run([str(dtc), '-I', 'dts', '-O', 'dtb', '-o', str(out_dtb), '-'],
                       input=pre.stdout, capture_output=True, text=True)
    if r.returncode:
        raise BuildError(f'dtc failed:\n{r.stderr}')
    return pre.stdout, r.stderr


def lint(plan, doc):
    """Static, toolchain-free checks. Raises on the first problem so nothing builds half-wrong."""
    errs = patchset.validate()
    if plan.blocked:
        raise profiles.Blocked(f'profile {plan.name} is BLOCKED: ' + '; '.join(plan.blocked))
    plan.resolve_config()
    errs += plan.lint_dts(BOOT / 'dts')
    for n in plan.config_names:
        if not (BOOT / n).is_file():
            errs.append(f'missing config fragment {n}')
    if errs:
        raise BuildError(f'{plan.name}: static checks failed:\n  ' + '\n  '.join(errs))


def _dtb_from_pre(text, dtc, dtb):
    r = subprocess.run([str(dtc), '-I', 'dts', '-O', 'dtb', '-o', str(dtb), '-'],
                       input=text, capture_output=True, text=True)
    if r.returncode:
        raise BuildError(f'dtc failed:\n{r.stderr}')
    return r.stderr


def build(name, force=False, jobs=None, inp=None):
    doc = profiles.load()
    plan = profiles.get(name, doc)
    lint(plan, doc)
    inp = inp or inputs.Inputs()
    tc, pins = inp.toolchain, inp.pins
    ramfs = inp.initramfs['trixie-r5-xz']
    verify_initramfs(ramfs, pins['initramfs']['trixie-r5-xz'])
    try:
        cachemod.ensure_free_space()
    except RuntimeError as e:
        raise BuildError(str(e))
    work = BUILD_ROOT / name
    if work.exists():
        if not force:
            raise BuildError(f'{work} exists; use --force to rebuild from scratch')
        shutil.rmtree(work)
    work.mkdir(parents=True)
    out, bootdir = work / 'out', work / 'boot'
    out.mkdir()
    bootdir.mkdir()
    t0 = time.time()
    phases, hits = {}, {}
    with sched.acquire(jobs) as slot:
        jobs_eff = slot.jobs
        with open(work / 'build.log', 'w') as log:
            log.write(f'profile {name} jobs={jobs_eff} slot_wait={slot.wait_seconds}s\n')
            pt = time.time()
            use_shared = cachemod.enabled() and os.environ.get('KONTIKI_NO_SHARED_SRC') != '1'
            if use_shared:
                try:
                    src, applied, src_key = cachemod.shared_src(inp.linux, pins, plan.patch_groups, log)
                except Exception as e:
                    raise BuildError(f'shared src failed: {e}')
                hits['src'] = 'shared'
            else:
                src = extract(inp.linux, work, pins)
                applied = patchset.apply(src, plan.patch_groups, log)
                marker = 'bool arm64_use_ng_mappings __read_mostly = false;'
                if marker not in (src / 'arch/arm64/kernel/cpufeature.c').read_text():
                    raise BuildError('arm64 early BSS fix (363cd2b81cfd) is missing from the patched tree')
                src_key = cachemod.key_for({'tarball_sha256': pins['linux']['sha256'],
                                            'patches': [list(x) for x in applied]})
                hits['src'] = 'extract'
            phases['src'] = round(time.time() - pt, 1)
            pt = time.time()
            # config
            values, conflicts = plan.resolve_config()
            archive = 'initramfs.cpio.xz'
            shutil.copy(ramfs, out / archive)
            frag = kconfig.render(values) + f'\nCONFIG_INITRAMFS_SOURCE="{archive}"\n'
            (out / 'fragment').write_text(frag)
            margs = [f'-C{src}', f'O={out}', 'ARCH=arm64', 'LLVM=1', f'-j{jobs_eff}', f'CC={tc.make_cc()}']
            sh(['make', *margs, f'KCONFIG_ALLCONFIG={out / "fragment"}', 'allnoconfig'], log, env=tc.env)
            # allnoconfig drops the XZ ARM64 BCJ decoder; the r5 initramfs is xz+arm64
            sh([src / 'scripts/config', '--file', out / '.config', '-e', 'RD_XZ'], log, env=tc.env)
            sh(['make', *margs, 'olddefconfig'], log, env=tc.env)
            phases['configure'] = round(time.time() - pt, 1)
            pt = time.time()
            dotconfig = (out / '.config').read_text()
            wanted = dict(values)
            wanted['CONFIG_RD_XZ'] = 'y'
            errs = checks.config_checks(plan, dotconfig, doc, wanted)
            if errs:
                raise BuildError('final .config verification failed:\n  ' + '\n  '.join(errs))
            # compile (or restore a verified CAS hit for identical compile inputs;
            # DT/cmdline differences never reach this key, so DT-only = hit)
            ckey = cachemod.compile_key(src_key, out / '.config', ramfs, tc, pins)
            hits['compile_key'] = ckey
            image = out / 'arch/arm64/boot/Image'
            entry = cachemod.lookup('image', ckey)
            if entry is not None:
                cachemod.restore(entry, {'Image': image, 'vmlinux': out / 'vmlinux',
                                         'usr/initramfs_inc_data': out / 'usr/initramfs_inc_data',
                                         'scripts/dtc/dtc': out / 'scripts/dtc/dtc'})
                hits['image'] = 'hit'
            else:
                sh(['make', *margs, 'Image', 'scripts_dtc'], log, env=tc.env)
                hits['image'] = 'miss'
                cachemod.store('image', ckey, {'Image': image, 'vmlinux': out / 'vmlinux',
                                                'usr/initramfs_inc_data': out / 'usr/initramfs_inc_data',
                                                'scripts/dtc/dtc': out / 'scripts/dtc/dtc'})
            phases['compile'] = round(time.time() - pt, 1)
            pt = time.time()
            if (out / archive).read_bytes() != (out / 'usr/initramfs_inc_data').read_bytes():
                raise BuildError('embedded initramfs differs from the pinned archive')
            errs = checks.vmlinux_symbols(tc, out / 'vmlinux', plan)
            if errs:
                raise BuildError('vmlinux symbol verification failed:\n  ' + '\n  '.join(errs))
            # device tree (preprocess always; dtc step reused only on exact input match)
            dts_name, text, explicit = plan.dts_source()
            dts_path = explicit
            if text:
                dts_path = out / dts_name
                dts_path.write_text(text)
            dtc = out / 'scripts/dtc/dtc'
            dtb = out / 'board.dtb'
            pre = tc.run([tc.bin('clang'), '-E', '-nostdinc', '-undef', '-D__DTS__', '-x', 'assembler-with-cpp',
                          f'-I{src}/arch/arm64/boot/dts/qcom', f'-I{src}/include',
                          f'-I{profiles.DTS_DIR}', str(dts_path)], capture_output=True, text=True)
            if pre.returncode:
                raise BuildError(f'DTS preprocessing failed:\n{pre.stderr}')
            (out / 'board.preprocessed.dts').write_text(pre.stdout)
            dkey = cachemod.dtb_key(out / 'board.preprocessed.dts', dtc)
            hits['dtb_key'] = dkey
            dentry = cachemod.lookup('dtb', dkey)
            if dentry is not None:
                cachemod.restore(dentry, {'board.dtb': dtb})
                hits['dtb'] = 'hit'
            else:
                _dtb_from_pre(pre.stdout, dtc, dtb)
                hits['dtb'] = 'miss'
                cachemod.store('dtb', dkey, {'board.dtb': dtb})
            (out / 'board.decompiled.dts').write_text(dt.decompile(dtc, dtb))
            errs = checks.dtb_checks(plan, dtc, dtb, doc)
            errs += checks.cross_checks(plan, dotconfig, dt.parse(dt.decompile(dtc, dtb)))
            if errs:
                raise BuildError('DTB verification failed:\n  ' + '\n  '.join(errs))
            phases['dtb'] = round(time.time() - pt, 1)
            pt = time.time()
            # package
            shutil.copy(image, out / 'Image')
            (out / 'Image.gz').write_bytes(gzip.compress((out / 'Image').read_bytes(), 9, mtime=0))
            stock = brp.checked(inp.stock_boot, brp.STOCK, 16 << 20)
            payload = bmb.build_image_gz_dtb((out / 'Image.gz').read_bytes(), dtb.read_bytes())
            cmdline = bmb.MAINLINE_CMDLINE + (b' ' + plan.cmdline_extra.encode('ascii') if plan.cmdline_extra else b'')
            bkey = cachemod.boot_key(out / 'Image.gz', dtb, cmdline.decode(), inp.stock_boot)
            hits['boot_key'] = bkey
            bentry = cachemod.lookup('boot', bkey)
            if bentry is not None:
                img = (bentry / 'boot.img').read_bytes()
                hits['boot'] = 'hit'
            else:
                img = brp.pack_v0(stock, b'', kernel=payload, cmdline=cmdline)
                hits['boot'] = 'miss'
                tmpimg = out / '.boot.img.tmp'
                tmpimg.write_bytes(img)
                cachemod.store('boot', bkey, {'boot.img': tmpimg})
                tmpimg.unlink(missing_ok=True)
            errs = checks.boot_image(img, plan, bmb.MAINLINE_CMDLINE.decode())
            if errs:
                raise BuildError('boot image verification failed:\n  ' + '\n  '.join(errs))
            phases['package'] = round(time.time() - pt, 1)
            (bootdir / 'Image.gz-dtb').write_bytes(payload)
            img_path = bootdir / f'kontiki2-{name}.img'
            img_path.write_bytes(img)
    cache_info = {'hits': hits, 'src_key': src_key, 'jobs_effective': jobs_eff,
                  'slot_wait_seconds': slot.wait_seconds, 'ccache': bool(getattr(tc, 'ccache', False)),
                  'toolchain_bin_sha256': getattr(tc, 'bin_hashes', {})}
    write_manifest(work, plan, doc, inp, applied, conflicts, img_path, time.time() - t0,
                   phases=phases, cache_info=cache_info)
    return work


def verify_initramfs(path, spec):
    """The bootstrap must really be the Debian trixie hand-off, not an empty busybox shell."""
    r = subprocess.run(f'xz -dc "{path}" | cpio -t 2>/dev/null', shell=True, capture_output=True, text=True)
    listing = set(r.stdout.split())
    miss = [m for m in spec['must_contain'] if m not in listing]
    init = subprocess.run(f'xz -dc "{path}" | cpio -i --to-stdout init 2>/dev/null', shell=True,
                          capture_output=True, text=True).stdout
    miss += [f'init:{m}' for m in spec['init_must_contain'] if m not in init]
    if miss:
        raise BuildError(f'initramfs {path.name} lacks mandatory Debian hand-off components: {miss}')


def write_manifest(work, plan, doc, inp, applied, conflicts, img_path, seconds, phases=None, cache_info=None):
    sources = json.loads((inputs.REPO / 'integration' / 'sources.json').read_text())
    out = work / 'out'
    files = [out / '.config', out / 'fragment', out / 'Image', out / 'Image.gz', out / 'board.dtb',
             out / 'board.preprocessed.dts', out / 'initramfs.cpio.xz', work / 'boot' / 'Image.gz-dtb', img_path]
    sums = {str(f.relative_to(work)): inputs.sha256(f) for f in files}
    (work / 'SHA256SUMS').write_text(''.join(f'{h}  {p}\n' for p, h in sums.items()))
    manifest = {
        'schema': 1, 'profile': plan.summary(), 'integration_repo': git_state(),
        'sources': sources['components'], 'linux': {'tarball_sha256': inp.pins['linux']['sha256'],
                                                    'version': inp.pins['linux']['kernelversion']},
        'toolchain': inp.toolchain.versions,
        'patches': [{'file': f, 'sha256': h} for f, h in applied],
        'config_fragments': {n: inputs.sha256(BOOT / n) for n in plan.config_names},
        'config_overrides': {k: v['reason'] for k, v in plan.overrides.items()},
        'dt_fragments': {f: inputs.sha256(profiles.DTS_DIR / f'{f}.dtsi') for f in ['kontiki2-board'] + plan.dt_fragments + ['kontiki2-regulators']},
        'initramfs': {'name': 'trixie-r5-xz', 'sha256': inp.pins['initramfs']['trixie-r5-xz']['sha256']},
        'cmdline': (bmb.MAINLINE_CMDLINE.decode() + (' ' + plan.cmdline_extra if plan.cmdline_extra else '')),
        'outputs': sums, 'checks_passed': ['static-lint', 'final-config', 'vmlinux-symbols', 'dtb', 'dt-config-pairing', 'boot-image'],
        'build_seconds': round(seconds), 'phase_seconds': phases or {}, 'cache': cache_info or {},
    }
    (work / 'manifest.json').write_text(json.dumps(manifest, indent=1) + '\n')
    return manifest
