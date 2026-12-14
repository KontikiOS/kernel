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
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build as B  # noqa: E402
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


def cmd_release(a):
    if cmd_test(a):
        print('offline tests failed: no image is produced')
        return 1
    return cmd_build(a)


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
    a = p.parse_args(argv)
    try:
        return a.f(a)
    except (inputs.InputError, B.BuildError, profiles.ProfileError) as e:
        print(f'kbuild: {e}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
