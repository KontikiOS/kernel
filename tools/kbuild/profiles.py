# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Profile model: integration/profiles.json -> a fully resolved build plan."""
import json
import os
import tempfile
from pathlib import Path

import dtsfrag
import kconfig

REPO = Path(__file__).resolve().parents[2]
BOOT = REPO / 'tools' / 'boot'
DTS_DIR = BOOT / 'dts'
BASE_CONFIG = 'mainline-probe.config'
IMPLICIT = 'debian-ram'


class ProfileError(Exception):
    pass


class Blocked(ProfileError):
    pass


def load(path=None):
    return json.loads((path or REPO / 'integration' / 'profiles.json').read_text())


class Plan:
    """Everything kbuild needs to know about one profile, derived, never hand-edited."""

    def __init__(self, name, spec, doc):
        self.name, self.spec, self.doc = name, spec, doc
        self.features = self._resolve_features()
        self.blocked = [doc['features'][f]['blocked'] for f in self.features
                        if doc['features'][f].get('blocked')]
        self.status = spec['status']

    # -- features ---------------------------------------------------------
    def _resolve_features(self):
        feats = self.doc['features']
        order = []

        def add(f, chain=()):
            if f not in feats:
                raise ProfileError(f'{self.name}: unknown feature {f!r}')
            if f in chain:
                raise ProfileError(f'{self.name}: feature dependency cycle at {f}')
            for r in feats[f].get('requires', []):
                add(r, chain + (f,))
            if f not in order:
                order.append(f)
        add(IMPLICIT)
        for f in self.spec['features']:
            add(f)
        return order

    def feat(self, key, default=None):
        return [x for f in self.features for x in self.doc['features'][f].get(key, [])] or (default or [])

    # -- configuration ----------------------------------------------------
    @property
    def config_names(self):
        names = [BASE_CONFIG]
        names += self.feat('config')
        out = []
        for n in names:
            if n not in out:
                out.append(n)
        return out

    @property
    def overrides(self):
        o = {}
        for f in self.features:
            o.update(self.doc['features'][f].get('config_overrides', {}))
        return o

    def resolve_config(self):
        frags = [(n, kconfig.parse_file(BOOT / n)) for n in self.config_names]
        values, conflicts = kconfig.resolve(frags, self.overrides)
        pol = self.doc['policy']
        allowed = set(self.feat('allow_forbid_config'))
        bad = kconfig.forbidden_set(values, {k: v for k, v in pol['forbid_config'].items()
                                             if k not in allowed})
        if bad:
            raise ProfileError(f'{self.name}: forbidden by policy: ' + ', '.join(f'{s} ({w})' for s, w in bad))
        # SMB2 is feature-scoped, not globally banned: building the
        # driver is allowed only for charging-monitor, whose DT carries
        # qcom,monitor-only and whose config keeps
        # CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL unset (policy-forbidden
        # above). Every other profile must leave SMB2 unset.
        if values.get('CONFIG_CHARGER_QCOM_SMB2', 'n') != 'n' and 'charger-monitor' not in self.features:
            raise ProfileError(f'{self.name}: CONFIG_CHARGER_QCOM_SMB2 is only allowed in charging-monitor (monitor-only)')
        # OSM diagnostic: built only for dvfs-ro (read-only debugfs).
        # Active scaling has no config symbol to enable: the
        # dvfs-active feature is BLOCKED and
        # CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL is policy-forbidden.
        dvfs_diag = values.get('CONFIG_KONTIKI2_OSM_DIAG', 'n')
        if dvfs_diag != 'n' and 'dvfs-ro' not in self.features:
            raise ProfileError(f'{self.name}: CONFIG_KONTIKI2_OSM_DIAG is only allowed in dvfs-ro (read-only diagnostic)')
        if 'dvfs-ro' in self.features and dvfs_diag != 'y':
            raise ProfileError(f'{self.name}: dvfs-ro requires CONFIG_KONTIKI2_OSM_DIAG=y')
        if self.storage:
            miss = [a for a in pol['storage_requires_config']
                    if kconfig.parse_text(a).popitem() not in values.items()]
            if miss:
                raise ProfileError(f'{self.name}: storage profile without {miss}')
        else:
            bad = [s for s in pol['no_storage_forbids_config'] if values.get(s, 'n') != 'n']
            if bad:
                raise ProfileError(f'{self.name}: storage options {bad} enabled but no storage feature selected')
        return values, conflicts

    @property
    def storage(self):
        return any(self.doc['features'][f].get('storage') for f in self.features)

    # -- patches / dts / cmdline -----------------------------------------
    @property
    def patch_groups(self):
        return ['core'] + self.feat('patch_groups')

    @property
    def dt_fragments(self):
        out = []
        for f in self.feat('dt'):
            if f not in out:
                out.append(f)
        return out

    @property
    def cmdline_extra(self):
        out = []
        for t in self.feat('cmdline'):
            if t not in out:
                out.append(t)
        bad = [t for t in out for p in self.doc['policy']['forbid_cmdline'] if t.startswith(p)]
        if bad:
            raise ProfileError(f'{self.name}: forbidden cmdline tokens {bad}')
        return ' '.join(out)

    @property
    def tlmm_reserved(self):
        return self.spec.get('tlmm_reserved', self.doc['policy']['tlmm_reserved'])

    def dts_source(self):
        """-> (filename, text, explicit_path). Generated unless the profile names a DTS."""
        if 'dts' in self.spec:
            return Path(self.spec['dts']).name, None, REPO / self.spec['dts']
        lines = ['// SPDX-License-Identifier: GPL-2.0-only',
                 f'// GENERATED by kbuild for profile `{self.name}`; do not edit.',
                 '/dts-v1/;', '#include "kontiki2-board.dtsi"']
        lines += [f'#include "{f}.dtsi"' for f in self.dt_fragments]
        model = self.spec.get('model', f'ONYX BOOX Kon-Tiki 2 ({self.name})')
        lines += ['#include "kontiki2-regulators.dtsi"', '/ {',
                  f'\tmodel = "{model}";', '};', '']
        return f'kontiki2-{self.name}.dts', '\n'.join(lines), None

    def lint_dts(self, tmpdir):
        name, text, explicit = self.dts_source()
        if explicit:
            if not Path(explicit).is_file():
                return [f'missing explicit DTS {explicit}']
            return dtsfrag.find_collisions(explicit)
        errs = []
        for frag in self.dt_fragments:
            if not (DTS_DIR / f'{frag}.dtsi').is_file():
                errs.append(f'missing fragment {frag}.dtsi')
        if errs:
            return errs
        base = Path(tmpdir)
        base.mkdir(parents=True, exist_ok=True)
        # Private directory with include symlinks: never write into tools/.
        with tempfile.TemporaryDirectory(prefix=f'lint-{self.name}-', dir=base) as td:
            td = Path(td)
            for f in sorted(DTS_DIR.glob('*.dtsi')):
                os.symlink(f.resolve(), td / f.name)
            probe = td / name
            probe.write_text(text)
            return dtsfrag.find_collisions(probe)

    # -- checks -----------------------------------------------------------
    @property
    def allow_forbid_config(self):
        # Policy-forbidden symbols this profile's features explicitly allow
        # (e.g. CONFIG_DRM for eink only). Empty for every other feature.
        return self.feat('allow_forbid_config')

    @property
    def symbols(self):
        return self.feat('symbols')

    @property
    def forbid_symbols(self):
        # drivers of features that are NOT selected must be absent from vmlinux
        sel = set(self.symbols)
        out = []
        for f, spec in self.doc['features'].items():
            if f not in self.features and not spec.get('base'):
                out += [s for s in spec.get('symbols', []) if s not in sel]
        # An explicit forbid (e.g. battery forbids smb2_probe) must not
        # contradict a selected feature that requires the same symbol
        # (charger-monitor requires smb2_probe on top of battery).
        return sorted((set(out) | set(self.feat('forbid_symbols'))) - sel)

    @property
    def checks(self):
        return self.feat('checks')

    def disabled_nodes(self):
        return list(self.doc['policy'].get('always_disabled_nodes', []))

    def summary(self):
        return {'profile': self.name, 'status': self.status, 'features': self.features,
                'config': self.config_names, 'patch_groups': self.patch_groups,
                'dt_fragments': self.dt_fragments, 'cmdline_extra': self.cmdline_extra,
                'storage': self.storage, 'blocked': self.blocked}


def plans(doc=None):
    doc = doc or load()
    return {n: Plan(n, s, doc) for n, s in doc['profiles'].items()}


def get(name, doc=None):
    ps = plans(doc)
    if name not in ps:
        raise ProfileError(f'unknown profile {name!r}; choose from: {", ".join(ps)}')
    return ps[name]
