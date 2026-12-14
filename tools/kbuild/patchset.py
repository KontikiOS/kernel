# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Deterministic Linux patch series: fixed order, pinned hashes, zero fuzz."""
import json
import subprocess
from pathlib import Path

import inputs

PATCH_DIR = inputs.REPO / 'tools' / 'boot' / 'patches'


class PatchError(Exception):
    pass


def load():
    return json.loads((PATCH_DIR / 'series.json').read_text())


def validate(series=None):
    """Static: files exist, hashes match, order is sorted, no orphan patch files."""
    series = series or load()
    errs, names = [], [p['file'] for p in series['patches']]
    if names != sorted(names):
        errs.append('series.json is not in sorted filename order')
    if len(set(names)) != len(names):
        errs.append('duplicate patch file in series.json')
    on_disk = sorted(p.name for p in PATCH_DIR.glob('*.patch'))
    for n in set(on_disk) - set(names):
        errs.append(f'{n} is in tools/boot/patches but not in series.json (orphan)')
    for p in series['patches']:
        f = PATCH_DIR / p['file']
        if not f.is_file():
            errs.append(f'{p["file"]}: file missing')
        elif inputs.sha256(f) != p['sha256']:
            errs.append(f'{p["file"]}: sha256 differs from series.json (edit both together)')
        if not p['groups']:
            errs.append(f'{p["file"]}: no groups')
    return errs


def select(groups, series=None):
    series = series or load()
    return [p for p in series['patches'] if set(p['groups']) & set(groups)]


def apply(src, groups, log):
    """Apply the selected patches to `src` in series order; returns [(file, sha256)]."""
    errs = validate()
    if errs:
        raise PatchError('patch series invalid:\n  ' + '\n  '.join(errs))
    series = load()
    applied = []
    for p in select(groups, series):
        f = PATCH_DIR / p['file']
        r = subprocess.run(['patch', f'-p{series["strip"]}', f'-F{series["fuzz"]}', '--batch',
                            '--no-backup-if-mismatch', '-d', str(src), '-i', str(f)],
                           capture_output=True, text=True)
        log.write(f'### {p["file"]}\n{r.stdout}{r.stderr}\n')
        if r.returncode:
            raise PatchError(f'{p["file"]} failed to apply cleanly (fuzz=0):\n{r.stdout}{r.stderr}')
        applied.append((p['file'], p['sha256']))
    return applied
