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
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
import cache as cachemod  # noqa: E402
import checks  # noqa: E402
import dtinspect as dt  # noqa: E402
import inputs  # noqa: E402
import profiles  # noqa: E402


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
    inp = inputs.Inputs(need=('toolchain',))
    out = work / 'out'
    errs = checks.config_checks(plan, (out / '.config').read_text(), doc, plan.resolve_config()[0])
    errs += checks.dtb_checks(plan, out / 'scripts/dtc/dtc', out / 'board.dtb', doc)
    errs += checks.vmlinux_symbols(inp.toolchain, out / 'vmlinux', plan)
    for line in (work / 'SHA256SUMS').read_text().splitlines():
        h, p = line.split('  ', 1)
        if inputs.sha256(work / p) != h:
            errs.append(f'{p}: sha256 changed since the build')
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


def cmd_campaign(a):
    """One gate for the whole campaign, then each profile as its own slot-holding task."""
    import datetime
    if _run_gate():
        print('offline tests failed: no profile is built')
        return 1
    timeout = int(os.environ.get('KONTIKI_PROFILE_TIMEOUT_SEC', '1800'))
    results, t_all = [], time.time()
    for i, name in enumerate(a.profiles, 1):
        print(f'[{i}/{len(a.profiles)}] {name} ...', flush=True)
        t0 = time.time()
        cmd = [sys.executable, str(Path(__file__).resolve()), 'build', name, '--force']
        if a.jobs:
            cmd += ['-j', str(a.jobs)]
        try:
            r = subprocess.run(cmd, timeout=timeout)
            rc = r.returncode
        except subprocess.TimeoutExpired:
            rc = 124
            print(f'  TIMEOUT after {timeout}s')
        entry = {'profile': name, 'rc': rc, 'seconds': round(time.time() - t0, 1)}
        man = B.BUILD_ROOT / name / 'manifest.json'
        if rc == 0 and man.is_file():
            m = json.loads(man.read_text())
            entry['sha256'] = m['outputs'].get(f'boot/kontiki2-{name}.img')
            entry['cache'] = m.get('cache', {})
        results.append(entry)
        print(f'  rc={rc} {entry["seconds"]}s', flush=True)
    stamp = datetime.datetime.now().strftime('%Y%m%dT%H%M%S')
    out = B.BUILD_ROOT / f'campaign-{stamp}.json'
    out.write_text(json.dumps({'started': stamp, 'total_seconds': round(time.time() - t_all, 1),
                               'results': results}, indent=1) + '\n')
    print(f'campaign manifest: {out}')
    return 0 if all(r['rc'] == 0 for r in results) else 1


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
