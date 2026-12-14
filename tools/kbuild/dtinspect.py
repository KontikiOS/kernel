# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Parse `dtc -I dtb -O dts` output into a small tree and run board-level checks."""
import re
import subprocess

PHANDLE_PROPS = re.compile(
    r'^(.*-supply|.*-parent|pinctrl-\d+|monitored-battery|phys|vin-supply|'
    r'.*-gpios|.*-gpio|gpios|gpio|enable-gpios|phandle)$')
GPIO_PROPS = re.compile(r'^(.*-gpios|.*-gpio|gpios|gpio)$')


class Node:
    def __init__(self, name, parent=None):
        self.name, self.parent, self.props, self.children = name, parent, {}, []

    @property
    def path(self):
        if self.parent is None:
            return '/'
        return (self.parent.path.rstrip('/') + '/' + self.name)

    def walk(self):
        yield self
        for c in self.children:
            yield from c.walk()

    def prop(self, name, default=None):
        return self.props.get(name, default)


def decompile(dtc, dtb):
    r = subprocess.run([str(dtc), '-q', '-I', 'dtb', '-O', 'dts', str(dtb)],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f'dtc failed: {r.stderr}')
    return r.stdout


def parse(text):
    root = Node('')
    cur, pending = root, ''
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(('/dts-v1/', '//', '/memreserve/')):
            continue
        if pending:
            pending += ' ' + line
            if line.endswith(';'):
                _prop(cur, pending)
                pending = ''
            continue
        if line.endswith('{'):
            name = line[:-1].strip()
            if name == '/':
                continue
            n = Node(name, cur)
            cur.children.append(n)
            cur = n
        elif line == '};':
            cur = cur.parent or root
        elif line.endswith(';'):
            _prop(cur, line)
        else:
            pending = line
    return root


def _prop(node, line):
    line = line.rstrip(';').strip()
    k, _, v = line.partition('=')
    node.props[k.strip()] = v.strip() if _ else True


def cells(value):
    """All <...> cell groups of a property as lists of ints."""
    out = []
    for grp in re.findall(r'<([^>]*)>', value if isinstance(value, str) else ''):
        out.append([int(t, 16) for t in grp.split()])
    return out


def phandle_map(root):
    m = {}
    for n in root.walk():
        if 'phandle' in n.props:
            m[cells(n.props['phandle'])[0][0]] = n
    return m


def find(root, name):
    return [n for n in root.walk() if n.name == name or n.name.split('@')[0] == name]


def status(node):
    s = node.prop('status', '"okay"')
    return s.strip('"')


def tlmm_node(root):
    for n in root.walk():
        if n.prop('compatible', '').startswith('"qcom,sdm660-pinctrl"') or \
                n.name.startswith('pinctrl@3100000'):
            return n
    raise LookupError('TLMM node not found')


def gpio_claims(root):
    """Return {tlmm_line: [(node_path, prop)]} for every consumer property
    referencing TLMM as a GPIO controller (2-cell specifiers)."""
    tlmm = tlmm_node(root)
    ph = cells(tlmm.props['phandle'])[0][0]
    claims = {}
    for n in root.walk():
        if n is tlmm or status(n) in ('disabled', 'reserved'):
            continue
        if any(p.name == '' for p in [n]):
            continue
        for k, v in n.props.items():
            if not GPIO_PROPS.match(k) or not isinstance(v, str):
                continue
            for grp in cells(v):
                for i in range(0, len(grp) - 2, 3):
                    if grp[i] == ph:
                        claims.setdefault(grp[i + 1], []).append((n.path, k))
    return claims


def _enabled(n):
    while n is not None:
        if status(n) in ('disabled', 'reserved'):
            return False
        n = n.parent
    return True


def pin_state_claims(root):
    """{pin: [state base names]} for TLMM pinctrl states referenced by ENABLED consumers.
    default/sleep variants of one state share a base name and are not a conflict."""
    tlmm = tlmm_node(root)
    pm = phandle_map(root)
    used = set()
    for n in root.walk():
        if n is tlmm or not _enabled(n):
            continue
        for k, v in n.props.items():
            if re.match(r'^pinctrl-\d+$', k) and isinstance(v, str):
                for grp in cells(v):
                    used.update(pm[h].path for h in grp if h in pm and pm[h].parent is tlmm)
    claims = {}
    for st in tlmm.children:
        if st.path not in used:
            continue
        # a state node may carry its pins in sub-nodes (pinmux/pinconf groups) or directly
        for node in [st] + st.children:
            for pin in re.findall(r'"([^"]+)"', node.props.get('pins', '') if isinstance(node.props.get('pins'), str) else ''):
                base = re.sub(r'-(default|sleep|active)(-state)?$', '', st.name)
                claims.setdefault(pin, set()).add(base)
    return {p: sorted(b) for p, b in claims.items()}


def i2c_addresses(root):
    """{bus_path: [(addr, node_path)]} for enabled I2C controllers."""
    out = {}
    for n in root.walk():
        if re.match(r'^i2c@', n.name) and status(n) == 'okay':
            for c in n.children:
                if 'reg' in c.props and status(c) != 'disabled':
                    out.setdefault(n.path, []).append((cells(c.props['reg'])[0][0], c.path))
    return out


def normalize(node, pmap):
    """Phandle-independent text of one node (own properties + children), for A/B comparison."""
    lines = []
    for k in sorted(node.props):
        v = node.props[k]
        if k == 'phandle':
            continue
        if isinstance(v, str) and PHANDLE_PROPS.match(k):
            def sub(m):
                toks = m.group(1).split()
                res = []
                for t in toks:
                    val = int(t, 16)
                    res.append(f'&{pmap[val].path}' if val in pmap and t.startswith('0x') and
                               not GPIO_PROPS.match(k) else t)
                return '<' + ' '.join(res) + '>'
            if GPIO_PROPS.match(k):
                v = re.sub(r'<([^>]*)>', lambda m: '<' + ' '.join(
                    (f'&{pmap[int(t, 16)].path}' if i % 3 == 0 and int(t, 16) in pmap else t)
                    for i, t in enumerate(m.group(1).split())) + '>', v)
            else:
                v = re.sub(r'<([^>]*)>', sub, v)
        lines.append(f'{k} = {v}')
    for c in sorted(node.children, key=lambda c: c.name):
        lines.append(f'{c.name} {{')
        lines.extend('  ' + l for l in normalize(c, pmap).splitlines())
        lines.append('}')
    return '\n'.join(lines)
