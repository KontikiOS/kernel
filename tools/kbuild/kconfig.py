# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Kconfig fragment parsing, conflict detection and final-.config verification."""
import re

_SET = re.compile(r'^(CONFIG_\w+)=(.*)$')
_UNSET = re.compile(r'^# (CONFIG_\w+) is not set$')


class ConfigError(Exception):
    pass


def parse_text(text, origin='<text>'):
    """-> {symbol: value}; 'n' stands for 'is not set'. Same symbol twice with
    different values inside one file is an error."""
    out = {}
    for no, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        m = _UNSET.match(line) or _SET.match(line)
        if not m:
            continue
        sym, val = (m.group(1), 'n') if _UNSET.match(line) else (m.group(1), m.group(2))
        if sym in out and out[sym] != val:
            raise ConfigError(f'{origin}:{no}: {sym} set to {out[sym]} and {val} in the same file')
        out[sym] = val
    return out


def parse_file(path):
    return parse_text(path.read_text(), str(path))


def resolve(fragments, overrides=None):
    """fragments: ordered [(name, {sym: val})]; overrides: {sym: {'value','reason'}}.

    Any symbol that fragments set to different values MUST be listed in
    `overrides` (the declared value wins); a stale override is also an error.
    Returns (values, conflicts) where conflicts is {sym: [(fragment, value)]}."""
    overrides = overrides or {}
    seen, conflicts = {}, {}
    for name, vals in fragments:
        for sym, val in vals.items():
            seen.setdefault(sym, []).append((name, val))
    values = {}
    for sym, entries in seen.items():
        distinct = {v for _, v in entries}
        if len(distinct) > 1:
            conflicts[sym] = entries
        values[sym] = entries[-1][1]
    errors = []
    for sym, entries in conflicts.items():
        ov = overrides.get(sym)
        if not ov:
            errors.append(f'conflicting config {sym}: ' + ', '.join(f'{n}={v}' for n, v in entries)
                          + ' (declare it in the feature\'s config_overrides with a reason)')
        else:
            values[sym] = ov['value']
    for sym in overrides:
        if sym not in conflicts:
            errors.append(f'stale config override {sym}: no fragment in this profile conflicts on it')
    if errors:
        raise ConfigError('\n'.join(errors))
    return values, conflicts


def render(values):
    lines = []
    for sym, val in values.items():
        lines.append(f'# {sym} is not set' if val == 'n' else f'{sym}={val}')
    return '\n'.join(lines) + '\n'


def verify_final(dotconfig_text, wanted):
    """Every requested symbol must hold its requested value in the final .config.
    This catches Kconfig silently dropping an option (missing dependency)."""
    have = parse_text(dotconfig_text, '.config')
    errors = []
    for sym, val in wanted.items():
        got = have.get(sym, 'n')
        if got != val:
            errors.append(f'{sym}: requested {val}, final .config has {got}')
    return errors


def check_assertions(dotconfig_text, assertions):
    """assertions: ['CONFIG_X=y', '# CONFIG_Y is not set', ...]."""
    have = parse_text(dotconfig_text, '.config')
    errors = []
    for a in assertions:
        want = parse_text(a if a.startswith('#') else a)
        for sym, val in want.items():
            if have.get(sym, 'n') != val:
                errors.append(f'{sym}: required {val}, final .config has {have.get(sym, "n")}')
    return errors


def forbidden_set(values, forbidden):
    """Symbols resolved to y/m although policy forbids them."""
    return [(s, why) for s, why in forbidden.items() if values.get(s, 'n') in ('y', 'm')]
