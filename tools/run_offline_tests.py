#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Run every offline suite and refuse silent skips.

  --tier full    (default) all tests run; any skip, error or zero-test suite is a failure
  --tier static  only tests that need no pinned input; every skipped test is printed
                 as NOT RUN so a green CI run cannot be mistaken for a full gate"""
import argparse
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SUITES = [ROOT / 'tools' / 'boot', ROOT / 'tools' / 'kbuild', ROOT / 'tools' / 'qa']


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--tier', choices=('full', 'static'), default='full')
    p.add_argument('-v', action='store_true')
    a = p.parse_args()
    os.environ['KBUILD_TEST_TIER'] = a.tier
    total = failed = 0
    skipped = []
    for suite in SUITES:
        sys.path.insert(0, str(suite))
        loader = unittest.TestLoader()
        tests = loader.discover(str(suite), top_level_dir=str(suite))
        if tests.countTestCases() == 0:
            print(f'FAIL: suite {suite} contains no tests')
            return 1
        res = unittest.TextTestRunner(verbosity=2 if a.v else 1).run(tests)
        total += res.testsRun
        failed += len(res.failures) + len(res.errors)
        skipped += [(str(t), why) for t, why in res.skipped]
    print(f'\n{total} tests, {failed} failed, {len(skipped)} skipped (tier={a.tier})')
    for t, why in skipped:
        print(f'NOT RUN: {t}: {why}')
    bad_skips = [s for s in skipped if not (a.tier == 'static' and s[1].startswith('tier-static:'))]
    if bad_skips:
        print(f'FAIL: {len(bad_skips)} test(s) skipped outside the explicit static tier; skips are not allowed')
    return 1 if failed or bad_skips else 0


if __name__ == '__main__':
    sys.exit(main())
