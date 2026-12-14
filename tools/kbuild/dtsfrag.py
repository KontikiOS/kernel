# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Source-level lint of DTS fragments: no two overlay fragments may define the
same node label or assign the same property of the same node.

The overlay files follow the repository DTS style (one statement per line, no
property values containing ';' '{' '}'), which keeps this scanner small."""
import re
from pathlib import Path

_PP = re.compile(r'^\s*#\s*(include|define|ifdef|ifndef|if|else|elif|endif|undef)\b')
_INC = re.compile(r'^\s*#\s*include\s+"([^"]+)"')
OVERLAY = re.compile(r'(^|/)(frag|rail|bus)-[\w-]+\.dtsi$')


def is_overlay(path):
    return bool(OVERLAY.search(str(path)))


def expand_includes(path, seen=None):
    """Ordered list of overlay files reached from `path` (guarded includes count once)."""
    seen = [] if seen is None else seen
    path = Path(path).resolve()
    if path in seen:
        return seen
    if is_overlay(path):
        seen.append(path)
    for line in path.read_text().splitlines():
        m = _INC.match(line)
        if m and (path.parent / m.group(1)).is_file():
            expand_includes(path.parent / m.group(1), seen)
    return seen


def statements(path):
    """Yield (kind, context_tuple, name) for every node open / property in a fragment."""
    text = Path(path).read_text()
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    text = re.sub(r'//[^\n]*', '', text)
    text = '\n'.join(l for l in text.splitlines() if not _PP.match(l))
    stack, buf = [], ''
    for ch in text:
        if ch in '{};':
            stmt = ' '.join(buf.split())
            buf = ''
            if ch == '{':
                stack.append(re.sub(r'^[\w-]+:\s*', '', stmt))
                label = re.match(r'^([\w-]+):', stmt)
                yield 'node', tuple(stack[:-1]), stack[-1], label.group(1) if label else None
            elif ch == '}':
                if stack:
                    stack.pop()
            elif stmt and not stmt.startswith('/delete'):
                yield 'prop', tuple(stack), stmt.split('=')[0].strip(), None
        else:
            buf += ch


def find_collisions(top_level_dts):
    """-> list of human readable collision messages for one profile DTS."""
    owner, errors = {}, []
    for f in expand_includes(top_level_dts):
        local = set()
        for kind, ctx, name, label in statements(f):
            key = (kind, ctx, name)
            if label:
                lk = ('label', (), label)
                if lk in owner and owner[lk] != f:
                    errors.append(f'label {label}: defined in {owner[lk].name} and {f.name}')
                owner[lk] = f
            if kind == 'node':
                if name == '&rpm_requests' or name.startswith('regulators-'):
                    errors.append(f'{f.name}: RPM regulators belong in kontiki2-regulators.dtsi')
                continue  # re-opening &label { } blocks in many files is the point
            if key in local:
                errors.append(f'{f.name}: property {"/".join(ctx)}:{name} assigned twice')
            local.add(key)
            if key in owner and owner[key] != f:
                errors.append(f'{"/".join(ctx)}:{name} assigned in both {owner[key].name} and {f.name}')
            owner.setdefault(key, f)
    return errors
