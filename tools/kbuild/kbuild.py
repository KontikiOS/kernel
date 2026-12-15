#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""kbuild: the single entry point for reproducible Kon-Tiki 2 RAM images.

  kbuild.py profiles               list profiles and what they contain
  kbuild.py lint [PROFILE...]      static checks (no toolchain needed)
  kbuild.py inputs                 verify every pinned external input
  kbuild.py build PROFILE          lint + patch + configure + build + verify + package
  kbuild.py verify PROFILE         re-verify an existing build directory
  kbuild.py test                   run the full offline test gate
  kbuild.py release PROFILE        test gate + build + manifest (what a hardware run must use)
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
import cache as cachemod  # noqa: E402
import checks  # noqa: E402
import dtinspect as dt  # noqa: E402
import inputs  # noqa: E402
import profiles  # noqa: E402

sys.path.insert(0, str(profiles.BOOT))
import build_mainline_boot as bmb  # noqa: E402


def cmd_profiles(a):
    for n, p in profiles.plans().items():
        s = p.summary()
        flag = 'BLOCKED' if s['blocked'] else s['status']
        print(f'{n:26s} {flag:20s} features={",".join(s["features"])}')
        if a.verbose:
            print(f'    {p.spec["summary"]}\n    cmdline+: {s["cmdline_extra"] or "-"}  patches: {",".join(s["patch_groups"])}')
    return 0


def cmd_lint(a):
    doc = profiles.load()
    bad = 0
    for n in a.profile or list(doc['profiles']):
        try:
            B.lint(profiles.get(n, doc), doc)
            print(f'ok      {n}')
        except profiles.Blocked as e:
            print(f'blocked {n}: {e}')
        except Exception as e:
            bad += 1
            print(f'FAIL    {n}: {e}')
    return 1 if bad else 0


def cmd_inputs(a):
    i = inputs.Inputs()
    print(f'linux      {i.linux}\ntoolchain  {i.toolchain.root} {i.toolchain.versions}\nstock boot {i.stock_boot}')
    for n, p in i.initramfs.items():
        B.verify_initramfs(p, i.pins['initramfs'][n])
        print(f'initramfs  {n}: {p}')
    return 0


def cmd_build(a):
    work = B.build(a.profile, force=a.force, jobs=a.jobs)
    m = json.loads((work / 'manifest.json').read_text())
    print(f'built {a.profile}: {work}/boot/kontiki2-{a.profile}.img')
    print(f'  sha256 {m["outputs"][f"boot/kontiki2-{a.profile}.img"]}')
    print(f'  checks: {", ".join(m["checks_passed"])}')
    return 0


def cmd_verify(a):
    doc = profiles.load()
    plan = profiles.get(a.profile, doc)
    work = B.BUILD_ROOT / a.profile
    out = work / 'out'
    errs = []
    if not work.is_dir():
        print(f'FAIL build directory missing: {work}')
        return 1
    try:
        manifest = json.loads((work / 'manifest.json').read_text())
    except (OSError, ValueError) as e:
        manifest = None
        errs.append(f'manifest.json unreadable: {e}')
    if manifest is not None:
        if manifest.get('schema') != 1:
            errs.append(f'manifest schema {manifest.get("schema")!r} != 1')
        prof = manifest.get('profile') or {}
        if prof.get('profile') != a.profile:
            errs.append(f'manifest profile {prof.get("profile")!r} != {a.profile!r}')
        if sorted(prof.get('features') or []) != sorted(plan.features):
            errs.append('manifest profile features differ from current profile plan')
        outputs = manifest.get('outputs') or {}
        for rel, h in outputs.items():
            p = work / rel
            if not p.is_file():
                errs.append(f'manifest output missing: {rel}')
            elif inputs.sha256(p) != h:
                errs.append(f'{rel}: sha256 differs from manifest')
        required = ['out/.config', 'out/fragment', 'out/Image', 'out/Image.gz', 'out/board.dtb',
                    'out/board.preprocessed.dts', 'out/initramfs.cpio.xz', 'boot/Image.gz-dtb',
                    f'boot/kontiki2-{a.profile}.img']
        for rel in required:
            if rel not in outputs:
                errs.append(f'manifest lacks required output {rel}')
    try:
        sums = {}
        for line in (work / 'SHA256SUMS').read_text().splitlines():
            h, p = line.split('  ', 1)
            sums[p] = h
            if not (work / p).is_file():
                errs.append(f'{p}: listed in SHA256SUMS but missing')
            elif inputs.sha256(work / p) != h:
                errs.append(f'{p}: sha256 changed since the build')
        if manifest is not None and sums != (manifest.get('outputs') or {}):
            errs.append('SHA256SUMS disagrees with manifest outputs')
    except (OSError, ValueError) as e:
        errs.append(f'SHA256SUMS unreadable: {e}')
    try:
        inp = inputs.Inputs(need=('toolchain',))
        values, _conflicts = plan.resolve_config()
        wanted = dict(values)
        wanted['CONFIG_RD_XZ'] = 'y'
        dotconfig = (out / '.config').read_text()
        errs += checks.config_checks(plan, dotconfig, doc, wanted)
        dtc = out / 'scripts/dtc/dtc'
        dtb = out / 'board.dtb'
        errs += checks.dtb_checks(plan, dtc, dtb, doc)
        errs += checks.cross_checks(plan, dotconfig, dt.parse(dt.decompile(dtc, dtb)))
        errs += checks.vmlinux_symbols(inp.toolchain, out / 'vmlinux', plan)
        if (out / 'usr/initramfs_inc_data').read_bytes() != (out / 'initramfs.cpio.xz').read_bytes():
            errs.append('embedded initramfs differs from pinned archive')
        image_gz = (out / 'Image.gz').read_bytes()
        dtb_bytes = dtb.read_bytes()
        payload = bmb.build_image_gz_dtb(image_gz, dtb_bytes)
        if (work / 'boot' / 'Image.gz-dtb').read_bytes() != payload:
            errs.append('boot/Image.gz-dtb differs from Image.gz + board.dtb')
        img_path = work / 'boot' / f'kontiki2-{a.profile}.img'
        errs += checks.boot_image(img_path.read_bytes(), plan,
                                  bmb.MAINLINE_CMDLINE.decode(), payload=payload)
    except Exception as e:
        errs.append(f'verify checks failed: {type(e).__name__}: {e}')
    for e in errs:
        print('FAIL', e)
    print('verify ' + ('FAILED' if errs else 'passed'))
    return 1 if errs else 0


def cmd_test(a):
    import subprocess
    return subprocess.call([sys.executable, str(inputs.REPO / 'tools' / 'run_offline_tests.py'), '--tier', 'full'])


def _run_gate():
    """Full offline gate, once per unique gate key (repo+tools+integration inputs).

    A reuse only skips re-running identical tests on identical inputs; any change
    to tools/, integration/, patches, configs or git state busts the key.
    Profile-specific checks always run inside build()."""
    key = cachemod.gate_key(inputs.REPO)
    if cachemod.enabled() and cachemod.gate_passed(key):
        print(f'offline gate reused (key {key[:12]}...): identical inputs already passed')
        return 0
    rc = cmd_test(argparse.Namespace())
    cachemod.gate_record(key, rc == 0)
    return rc


def cmd_release(a):
    if _run_gate():
        print('offline tests failed: no image is produced')
        return 1
    return cmd_build(a)


def _run_profile(cmd, timeout):
    """Run one profile build in its own process group; kill the whole group on timeout."""
    proc = subprocess.Popen(cmd, start_new_session=True)
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
        return 124


def cmd_campaign(a):
    """One gate for the whole campaign, then each profile as its own slot-holding task."""
    import datetime
    if _run_gate():
        print('offline tests failed: no profile is built')
        return 1
    timeout = int(os.environ.get('KONTIKI_PROFILE_TIMEOUT_SEC', '1800'))
    results, t_all = [], time.time()
    timed_out = False
    for i, name in enumerate(a.profiles, 1):
        print(f'[{i}/{len(a.profiles)}] {name} ...', flush=True)
        t0 = time.time()
        cmd = [sys.executable, str(Path(__file__).resolve()), 'build', name, '--force']
        if a.jobs:
            cmd += ['-j', str(a.jobs)]
        rc = _run_profile(cmd, timeout)
        if rc == 124:
            timed_out = True
            print(f'  TIMEOUT after {timeout}s (process group terminated)')
        entry = {'profile': name, 'rc': rc, 'seconds': round(time.time() - t0, 1)}
        man = B.BUILD_ROOT / name / 'manifest.json'
        if rc == 0 and man.is_file():
            m = json.loads(man.read_text())
            entry['sha256'] = m['outputs'].get(f'boot/kontiki2-{name}.img')
            entry['cache'] = m.get('cache', {})
        results.append(entry)
        print(f'  rc={rc} {entry["seconds"]}s', flush=True)
        if timed_out:
            break  # stopped after reaping the timed-out process group
    stamp = datetime.datetime.now().strftime('%Y%m%dT%H%M%S') + '-' + uuid.uuid4().hex[:6]
    out = B.BUILD_ROOT / f'campaign-{stamp}.json'
    B.BUILD_ROOT.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + '.tmp')
    tmp.write_text(json.dumps({'started': stamp, 'total_seconds': round(time.time() - t_all, 1),
                               'results': results}, indent=1) + '\n')
    os.replace(tmp, out)
    print(f'campaign manifest: {out}')
    return 0 if all(r['rc'] == 0 for r in results) and not timed_out else 1


def cmd_cache(a):
    if a.cache_cmd == 'stats':
        print(json.dumps(cachemod.stats(), indent=1))
        exe = '/tmp/opencode/kontikios-build-cache/ccache-bin/ccache'
        import shutil
        cexe = shutil.which('ccache') or (exe if Path(exe).is_file() else None)
        if cexe:
            env = dict(os.environ)
            env['CCACHE_DIR'] = str(cachemod.root() / 'ccache')
            env['CCACHE_MAXSIZE'] = os.environ.get('CCACHE_MAXSIZE', '20G')
            print(subprocess.run([cexe, '-s', '-v'], capture_output=True, text=True, env=env).stdout)
        return 0
    if a.cache_cmd == 'verify':
        checked, bad = cachemod.verify_all()
        print(f'checked {checked} entries, corrupt: {len(bad)}')
        for b in bad:
            print('BAD', b)
        return 1 if bad else 0
    if a.cache_cmd == 'gc':
        print(json.dumps(cachemod.gc(dry_run=a.dry_run), indent=1))
        return 0
    return 2


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('profiles'); s.add_argument('-v', '--verbose', action='store_true'); s.set_defaults(f=cmd_profiles)
    s = sub.add_parser('lint'); s.add_argument('profile', nargs='*'); s.set_defaults(f=cmd_lint)
    sub.add_parser('inputs').set_defaults(f=cmd_inputs)
    for n, f in (('build', cmd_build), ('release', cmd_release)):
        s = sub.add_parser(n); s.add_argument('profile'); s.add_argument('--force', action='store_true')
        s.add_argument('-j', '--jobs', type=int); s.set_defaults(f=f)
    s = sub.add_parser('verify'); s.add_argument('profile'); s.set_defaults(f=cmd_verify)
    sub.add_parser('test').set_defaults(f=cmd_test)
    s = sub.add_parser('campaign'); s.add_argument('profiles', nargs='+')
    s.add_argument('-j', '--jobs', type=int); s.set_defaults(f=cmd_campaign)
    s = sub.add_parser('cache'); cs = s.add_subparsers(dest='cache_cmd', required=True)
    cs.add_parser('stats'); cs.add_parser('verify')
    g = cs.add_parser('gc'); g.add_argument('--dry-run', action='store_true')
    s.set_defaults(f=cmd_cache)
    a = p.parse_args(argv)
    try:
        return a.f(a)
    except (inputs.InputError, B.BuildError, profiles.ProfileError) as e:
        print(f'kbuild: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
