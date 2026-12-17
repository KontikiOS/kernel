# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Integration tests: compile every profile DTS with the pinned tree/dtc and check the DTB.
Mandatory (fail, never skip) unless the explicit static tier was requested."""
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import checks  # noqa: E402
import dtinspect as dt  # noqa: E402
import patchset  # noqa: E402
import profiles  # noqa: E402
import testenv  # noqa: E402

DOC = profiles.load()
PLANS = profiles.plans(DOC)


def build_dtb(plan, tmp, mutate=None):
    name, text, explicit = plan.dts_source()
    if text:
        if mutate:
            text = mutate(text)
        src = profiles.DTS_DIR / f'.t-{name}'
        src.write_text(text)
    else:
        src = explicit
    try:
        return testenv.compile_dts(src, testenv.patched_tree(plan.patch_groups), [profiles.DTS_DIR], tmp)
    finally:
        if text:
            src.unlink()


@testenv.needs_inputs
class TestProfileDtbs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dtc = testenv.dtc()
        cls.dtbs = {n: build_dtb(p, cls.tmp.name) for n, p in PLANS.items() if not p.blocked}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_profile_dtb_passes_all_checks(self):
        for n, dtb in self.dtbs.items():
            self.assertEqual(checks.dtb_checks(PLANS[n], self.dtc, dtb, DOC), [], n)

    def test_recovery_is_semantically_the_r5_review_dt(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['recovery']))
        self.assertEqual(re.sub(r'\s+', ' ', dt.tlmm_node(root).props['gpio-reserved-ranges']), '<0x00 0x72>')
        self.assertEqual(dt.find(root, 'gpio-keys'), [])
        self.assertEqual(dt.status(dt.find(root, 'mmc@c0c4000')[0]), 'disabled')

    def test_touchscreen_stockseq_properties_only_in_its_profile(self):
        profiles_present = (
            ('diag-touchscreen', False),
            ('diag-touchscreen-stockseq', True),
            ('diag-touchscreen-l11', False),
            ('diag-touchscreen-l11-stockseq', True),
        )
        for n, present in profiles_present:
            root = dt.parse(dt.decompile(self.dtc, self.dtbs[n]))
            ts = dt.find(root, 'touchscreen@08')[0]
            self.assertEqual('kontiki,ft5436-stockseq' in ts.props, present, n)
            for reg in ('regulator-touch-vcc', 'regulator-touch-vdd'):
                node = dt.find(root, reg)[0]
                self.assertEqual('kontiki,pre-power-gpio-high' in node.props, present, f'{n}:{reg}')
            l11 = [x for x in root.walk() if x.name == 'l11'][0]
            self.assertEqual(l11.props['regulator-min-microvolt'], '<0x1b7740>')
            if 'l11' in n:
                self.assertIn('kontiki,ft5436-diag', ts.props)
                self.assertNotIn('dgl3-supply', ts.props)
                self.assertNotIn('dgl11-supply', ts.props)
            else:
                self.assertIn('dgl3-supply', ts.props)

    def test_minimal_l11_profile_preserves_legacy_model(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['diag-touchscreen-l11']))
        self.assertEqual(root.props['model'], '"ONYX BOOX Kon-Tiki 2 (diag-touchscreen)"')
        ts = dt.find(root, 'touchscreen@08')[0]
        self.assertNotIn('dgl3-supply', ts.props)
        self.assertNotIn('kontiki,ft5436-stockseq', ts.props)

    def test_integrated_enables_exactly_the_verified_hardware(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['integrated']))
        on = lambda n: any(dt.status(x) == 'okay' for x in dt.find(root, n))
        for n in ('mmc@c0c4000', 'lm3630a@38', 'gpio-keys', 'pwrkey', 'resin'):
            self.assertTrue(on(n), n)
        for n in ('touchscreen@08', 'wifi@18800000', 'bluetooth', 'audio-codec@34', 'battery@4000',
                  'remoteproc@4080000', 'remoteproc@15700000', 'display-subsystem@c900000', 'charger@1000'):
            self.assertFalse(on(n), n)

    def test_integrated_frontlight_and_emmc_values(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['integrated']))
        lm = dt.find(root, 'lm3630a@38')[0]
        for led in (c for c in lm.children if c.name.startswith('led@')):
            self.assertEqual(led.props['led-max-microamp'], '<0x30d4>')
            self.assertEqual(led.props['default-brightness'], '<0x00>')
        mmc = dt.find(root, 'mmc@c0c4000')[0]
        for p in ('mmc-hs400-1_8v', 'mmc-hs400-enhanced-strobe', 'mmc-hs200-1_8v', 'mmc-ddr-1_8v'):
            self.assertIn(p, mmc.props)
        self.assertNotIn('supports-cqe', mmc.props)
        pm = dt.phandle_map(root)
        vmmc = pm[dt.cells(mmc.props['vmmc-supply'])[0][0]]
        self.assertEqual(vmmc.props['regulator-min-microvolt'], '<0x2cec00>')
        self.assertEqual(vmmc.props['regulator-max-microvolt'], '<0x2d0b40>')

    def test_unverified_rails_absent_from_integrated(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['integrated']))
        names = {n.name for n in root.walk()}
        for n in ('regulator-touch-vcc', 'regulator-touch-vdd', 'l3', 'l11', 'l5', 'l6', 'l9', 'l19', 's5'):
            self.assertNotIn(n, names, n)
        for n in ('l4', 'l8', 'regulator-onyx-vsys'):
            self.assertIn(n, names)

    def test_shared_rails_never_always_on(self):
        for n in ('experimental-touchscreen', 'experimental-wireless', 'integrated', 'experimental-eink', 'eink-probe'):
            root = dt.parse(dt.decompile(self.dtc, self.dtbs[n]))
            for node in root.walk():
                if node.name in ('l3', 'l11', 'l4', 'l8', 'l5', 'l6', 'l9', 'l19', 's5', 'regulator-onyx-vsys',
                                 'regulator-touch-vcc', 'regulator-touch-vdd', 'regulator-epd-vddio'):
                    self.assertNotIn('regulator-always-on', node.props, f'{n}:{node.name}')
                    self.assertNotIn('regulator-boot-on', node.props, f'{n}:{node.name}')

    def test_i2c4_single_clock_when_touch_and_audio_coexist(self):
        plan = profiles.Plan('x', {'status': 'EXPERIMENTAL', 'features': ['touchscreen', 'audio']}, DOC)
        with tempfile.TemporaryDirectory() as t:
            dtb = build_dtb(plan, t)
            root = dt.parse(dt.decompile(self.dtc, dtb))
            bus = [n for n in root.walk() if n.name == 'i2c@c178000'][0]
            self.assertEqual(bus.props['clock-frequency'], '<0x186a0>')
            self.assertEqual(sorted(a for a, _ in dt.i2c_addresses(root)[bus.path]), [0x08, 0x34])
            self.assertEqual(checks.dtb_checks(plan, self.dtc, dtb, DOC), [])

    def test_experimental_eink_dtb_is_fail_closed(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['experimental-eink']))
        on = lambda n: any(dt.status(x) == 'okay' for x in dt.find(root, n))
        for n in ('display-subsystem@c900000', 'dsi@c994000', 'bridge@b', 'pmic@48', 'panel@0'):
            self.assertTrue(on(n), n)
        panel = dt.find(root, 'panel@0')[0]
        self.assertNotIn('onyx,expected-vcom-dvr', panel.props)
        self.assertEqual(panel.props.get('compatible', ''), '"onyx,kontiki2-eink-link"')
        rails = {n.prop('regulator-name', '').strip('"'): n for n in root.walk()}
        for name in ('epd_vddio', 'onyx-vsys'):
            self.assertNotIn('regulator-always-on', rails[name].props, name)
            self.assertNotIn('regulator-boot-on', rails[name].props, name)
        s5 = [n for n in root.walk() if n.name == 's5'][0]
        self.assertEqual(s5.props['regulator-min-microvolt'], '<0x144380>')  # 1.328 V
        l1 = [n for n in root.walk() if n.name == 'l1'][0]
        self.assertEqual(l1.props['regulator-min-microvolt'], '<0xd6d80>')  # 880 mV PHY floor
        panel_cells = {k: dt.cells(panel.props[k])[0][1] for k in (
            'osc-gpios', 'mode0-gpios', 'reset-gpios', 'vddc-gpios',
            'pmic-pwrgood-gpios', 'pmic-wakeup-gpios', 'pmic-vcom-ctrl-gpios')}
        self.assertEqual(panel_cells, {'osc-gpios': 55, 'mode0-gpios': 43,
            'reset-gpios': 42, 'vddc-gpios': 45, 'pmic-pwrgood-gpios': 52,
            'pmic-wakeup-gpios': 93, 'pmic-vcom-ctrl-gpios': 106})

    def test_eink_probe_dtb_is_bus_only(self):
        root = dt.parse(dt.decompile(self.dtc, self.dtbs['eink-probe']))
        on = lambda n: any(dt.status(x) == 'okay' for x in dt.find(root, n))
        for n in ('bridge@b', 'pmic@48'):
            self.assertTrue(on(n), n)
        for n in ('display-subsystem@c900000', 'panel@0'):
            self.assertFalse(on(n), n)
        names = {n.name for n in root.walk()}
        for n in ('regulator-epd-vddio', 'l8', 'l11', 's5', 'l6'):
            self.assertNotIn(n, names, n)

    def test_eink_with_wireless_and_touch_shares_rails_once(self):
        # Combined-profile guard (no shipped profile combines them): the
        # shared TLMM35 / pm660_l11 (touch+E-Ink) and pm660_s5/l6 (wireless+DSI)
        # rails must still be defined exactly once, with the raised floor.
        plan = profiles.Plan('x', {'status': 'EXPERIMENTAL',
                                   'features': ['eink', 'wireless', 'touchscreen-k2']}, DOC)
        with tempfile.TemporaryDirectory() as t:
            dtb = build_dtb(plan, t)
            root = dt.parse(dt.decompile(self.dtc, dtb))
            for name in ('l11', 's5', 'l6', 'l8'):
                self.assertEqual(len([n for n in root.walk() if n.name == name]), 1, name)
            touch, = dt.find(root, 'touchscreen@08')
            panel, = dt.find(root, 'panel@0')
            rail, = dt.find(root, 'regulator-epd-vddio')
            self.assertEqual(touch.props['vddio-supply'], panel.props['vddio-supply'])
            self.assertIs(dt.phandle_map(root)[dt.cells(touch.props['vddio-supply'])[0][0]], rail)
            s5 = [n for n in root.walk() if n.name == 's5'][0]
            self.assertEqual(s5.props['regulator-min-microvolt'], '<0x144380>')  # 1.328 V
            self.assertEqual(checks.dtb_checks(plan, self.dtc, dtb, DOC), [])

    def test_eink_dsi_raises_the_shared_s5_floor(self):
        plan = PLANS['experimental-wireless']
        def mut(t):
            return t.replace('#include "kontiki2-board.dtsi"', '#define KONTIKI2_RAIL_EINK_DSI\n#include "kontiki2-board.dtsi"')
        with tempfile.TemporaryDirectory() as t:
            root = dt.parse(dt.decompile(self.dtc, build_dtb(plan, t, mut)))
            s5 = [n for n in root.walk() if n.name == 's5'][0]
            self.assertEqual(s5.props['regulator-min-microvolt'], '<0x144380>')  # 1.328 V


@testenv.needs_inputs
class TestPortedBringupValues(unittest.TestCase):
    """DTB values the per-branch tests used to assert, now checked on the unified tree."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dtc = testenv.dtc()
        cls.root = {}
        for n in ('peripherals', 'experimental-touchscreen', 'experimental-battery',
                  'experimental-wireless', 'experimental-audio',
                  'charging-monitor', 'idle-safe'):
            cls.root[n] = dt.parse(dt.decompile(cls.dtc, build_dtb(PLANS[n], cls.tmp.name)))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_peripherals(self):
        r = self.root['peripherals']
        vsys = dt.find(r, 'regulator-onyx-vsys')[0]
        self.assertEqual(vsys.props['regulator-min-microvolt'], '<0x1b7740>')
        self.assertEqual(dt.cells(vsys.props['gpio'])[0][1], 40)
        keys = {p.props.get('linux,code') for p in dt.find(r, 'resin')}
        self.assertEqual(keys, {'<0x9e>'})  # KEY_BACK
        lpg = [n for n in r.walk() if n.props.get('qcom,power-source') == '<0x01>']
        self.assertTrue(lpg)
        self.assertEqual(len([c for c in lpg[0].children if c.name.startswith('led@')]), 3)

    def test_touchscreen(self):
        r = self.root['experimental-touchscreen']
        ts = dt.find(r, 'touchscreen@08')[0]
        self.assertEqual(ts.props['compatible'], '"focaltech,ft5436"')
        self.assertEqual(ts.props['touchscreen-size-x'], '<0x750>')
        self.assertEqual(ts.props['touchscreen-size-y'], '<0x57c>')
        pm = dt.phandle_map(r)
        for sup, name, uv in (('vcc-supply', 'ts_vcc', '<0x2dc6c0>'), ('iovcc-supply', 'ts_vdd', '<0x1b7740>')):
            reg = pm[dt.cells(ts.props[sup])[0][0]]
            self.assertEqual(reg.props['regulator-name'], f'"{name}"')
            self.assertEqual(reg.props['regulator-min-microvolt'], uv)
        self.assertEqual(dt.cells(ts.props['reset-gpios'])[0][1], 66)
        vddio = pm[dt.cells(ts.props['vddio-supply'])[0][0]]
        self.assertEqual(vddio.name, 'regulator-epd-vddio')
        self.assertEqual(vddio.props['regulator-min-microvolt'], '<0x325aa0>')
        self.assertEqual(vddio.props['regulator-max-microvolt'], '<0x325aa0>')
        gpio, line, flags = dt.cells(vddio.props['gpio'])[0]
        self.assertIs(pm[gpio], dt.tlmm_node(r))
        self.assertEqual((line, flags), (35, 0))
        self.assertIn('enable-active-high', vddio.props)
        self.assertEqual(pm[dt.cells(vddio.props['vin-supply'])[0][0]].name, 'regulator-onyx-vsys')
        pinctrl = pm[dt.cells(ts.props['pinctrl-0'])[0][0]]
        irq, = dt.find(pinctrl, 'irq-pins')
        self.assertEqual(irq.props['pins'], '"gpio67"')
        self.assertIn('output-disable', irq.props)

    def test_battery(self):
        r = self.root['experimental-battery']
        self.assertEqual(dt.status(dt.find(r, 'battery@4000')[0]), 'okay')
        self.assertEqual(dt.status(dt.find(r, 'charger@1000')[0]), 'disabled')
        self.assertEqual([n for n in r.walk() if n.name == 'battery'][0].props['charge-full-design-microamp-hours'], '<0x3010b0>')

    def test_charging_monitor(self):
        r = self.root['charging-monitor']
        ch = dt.find(r, 'charger@1000')[0]
        self.assertEqual(dt.status(ch), 'okay')
        self.assertIn('qcom,monitor-only', ch.props)
        self.assertNotIn('qcom,active-charging-experimental', ch.props)
        pm = dt.phandle_map(r)
        mb = pm[dt.cells(ch.props['monitored-battery'])[0][0]]
        self.assertEqual(mb.name, 'battery')
        self.assertEqual(mb.props['device-chemistry'], '"lithium-ion"')
        # battery-only profile (experimental-battery) keeps it disabled
        self.assertEqual(dt.status(dt.find(self.root['experimental-battery'], 'charger@1000')[0]), 'disabled')

    def test_idle_safe(self):
        r = self.root['idle-safe']
        pm = dt.phandle_map(r)
        cpus = [n for n in r.walk() if 'cpu-idle-states' in n.props]
        self.assertEqual(len(cpus), 8)
        for n in cpus:
            states = dt.cells(n.props['cpu-idle-states'])[0]
            self.assertEqual(len(states), 1, n.path)
            st = pm[states[0]]
            self.assertIn(st.prop('idle-state-name', '').strip('"'),
                          ('perf-retention', 'pwr-retention'))
            self.assertEqual(dt.cells(st.props['arm,psci-suspend-param']), [[0x40000002]])
        self.assertEqual(dt.status(dt.find(r, 'rtc@6000')[0]), 'okay')

    def test_wireless(self):
        r = self.root['experimental-wireless']
        bt = dt.find(r, 'bluetooth')[0]
        self.assertEqual(bt.props['compatible'], '"qcom,wcn3990-bt"')
        self.assertEqual(dt.status(dt.find(r, 'wifi@18800000')[0]), 'okay')
        self.assertEqual(dt.status(dt.find(r, 'remoteproc@15700000')[0]), 'disabled')

    def test_audio(self):
        r = self.root['experimental-audio']
        amp = dt.find(r, 'audio-codec@34')[0]
        self.assertEqual(amp.props['compatible'], '"awinic,aw88194"')
        self.assertEqual(dt.cells(amp.props['reset-gpios'])[0][1], 65)
        self.assertEqual(dt.status(dt.find(r, 'remoteproc@4080000')[0]), 'disabled')


@testenv.needs_inputs
class TestNegativeControls(unittest.TestCase):
    """The gate must actually trip when someone weakens a safety property."""

    @classmethod
    def setUpClass(cls):
        cls.dtc = testenv.dtc()

    def _check(self, plan_name, mutate, needle):
        plan = PLANS[plan_name]
        with tempfile.TemporaryDirectory() as t:
            frag_dir = profiles.DTS_DIR
            dtb = build_dtb(plan, t, mutate)
            errs = checks.dtb_checks(plan, self.dtc, dtb, DOC)
        self.assertTrue(any(needle in e for e in errs), errs)

    def test_overcurrent_frontlight_is_rejected(self):
        frag = profiles.DTS_DIR / 'frag-frontlight.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text(orig.replace('<12500>', '<25000>'))
            self._check('peripherals', None, 'led-max-microamp')
        finally:
            frag.write_text(orig)

    def test_lit_frontlight_is_rejected(self):
        frag = profiles.DTS_DIR / 'frag-frontlight.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text(orig.replace('default-brightness = <0>', 'default-brightness = <10>'))
            self._check('peripherals', None, 'default-brightness')
        finally:
            frag.write_text(orig)

    def test_always_on_vsys_is_rejected(self):
        frag = profiles.DTS_DIR / 'rail-onyx-vsys.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text(orig.replace('enable-active-high;', 'enable-active-high;\n\t\tregulator-boot-on;'))
            self._check('peripherals', None, 'onyx-vsys')
        finally:
            frag.write_text(orig)

    def test_wrong_tlmm_mask_is_rejected(self):
        self._check('base', lambda t: t + '&tlmm { gpio-reserved-ranges = <0 10>; };\n', 'gpio-reserved-ranges')

    def test_emmc_without_feature_is_rejected(self):
        self._check('peripherals', lambda t: t + '&sdhc_1 { status = "okay"; };\n', 'mmc@c0c4000')

    def test_cqe_on_first_bringup_is_rejected(self):
        self._check('storage-ro', lambda t: t + '&sdhc_1 { supports-cqe; };\n', 'supports-cqe')

    def test_gpio_double_claim_is_rejected(self):
        frag = (  # a second consumer of GPIO 76 (LM3630A HWEN)
            '/ { x: regulator-dup { compatible = "regulator-fixed"; regulator-name = "dup";'
            ' gpio = <&tlmm 76 0>; }; };\n')
        self._check('peripherals', lambda t: t + frag, 'gpio76')

    def test_i2c_address_collision_is_rejected(self):
        self._check('peripherals', lambda t: t + '&blsp_i2c6 { dup@38 { reg = <0x38>; }; };\n', 'I2C address collision')

    def test_charger_enable_is_rejected(self):
        self._check('experimental-battery', lambda t: t + '&pm660_charger { status = "okay"; };\n',
                    'charger')

    def test_active_charging_dt_is_rejected(self):
        self._check('charging-monitor',
                    lambda t: t + '&pm660_charger { qcom,active-charging-experimental; };\n',
                    'active-charging')

    def test_charger_without_monitor_only_is_rejected(self):
        frag = profiles.DTS_DIR / 'frag-charger-monitor.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text(orig.replace('qcom,monitor-only;', ''))
            self._check('charging-monitor', None, 'monitor-only')
        finally:
            frag.write_text(orig)

    def test_active_scaling_dt_is_rejected(self):
        self._check('experimental-dvfs-ro',
                    lambda t: t + '&osm_diag { qcom,active-scaling-experimental; };\n',
                    'active-scaling')

    def test_dvfs_without_read_only_is_rejected(self):
        frag = profiles.DTS_DIR / 'frag-dvfs-ro.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text(orig.replace('qcom,read-only;', ''))
            self._check('experimental-dvfs-ro', None, 'read-only')
        finally:
            frag.write_text(orig)

    def test_dvfs_without_nvmem_consumer_link_is_rejected(self):
        # Declared qfprom cells without the diag node's nvmem-cells
        # phandles leave the driver's by-name lookup unresolvable.
        frag = profiles.DTS_DIR / 'frag-dvfs-ro.dtsi'
        orig = frag.read_text()
        try:
            frag.write_text('\n'.join(
                line for line in orig.splitlines()
                if not line.lstrip().startswith('nvmem-cells')))
            self._check('experimental-dvfs-ro', None, 'nvmem-cells')
        finally:
            frag.write_text(orig)

    def test_deep_idle_state_is_rejected(self):
        self._check('idle-safe', lambda t: t + '&CPU0 { cpu-idle-states = <&PERF_CPU_SLEEP_1>; };\n',
                    'retention')

    def test_eMMC_dtb_without_guard_config_is_rejected(self):
        plan = PLANS['storage-ro']
        with tempfile.TemporaryDirectory() as t:
            root = dt.parse(dt.decompile(self.dtc, build_dtb(plan, t)))
        vals, _ = plan.resolve_config()
        vals = dict(vals, CONFIG_MMC_RO_GUARD_LOCKED='n')
        import kconfig
        self.assertTrue(checks.cross_checks(plan, kconfig.render(vals), root))

    def test_eink_expected_vcom_is_rejected(self):
        self._check('experimental-eink',
                    lambda t: t + '&eink_link { onyx,expected-vcom-dvr = <0x6c>; };\n',
                    'expected-vcom-dvr')

    def test_eink_grb_swap_is_rejected(self):
        self._check('experimental-eink',
                    lambda t: t + '&mdss_dsi0 { qcom,cmd-rgb-swap-grb; };\n',
                    'cmd-rgb-swap-grb')

    def test_eink_l1_floor_is_rejected(self):
        regs = profiles.DTS_DIR / 'kontiki2-regulators.dtsi'
        orig = regs.read_text()
        try:
            mutated = orig.replace(
                'regulator-min-microvolt = <880000>;',
                'regulator-min-microvolt = <800000>;')
            self.assertNotEqual(mutated, orig)
            regs.write_text(mutated)
            self._check('experimental-eink', None, 'pm660l_l1 floor')
        finally:
            regs.write_text(orig)


@testenv.needs_inputs
class TestPatchApplication(unittest.TestCase):
    def test_mutually_exclusive_touchscreen_groups_fail_when_unioned(self):
        enhanced = set(PLANS['diag-touchscreen-stockseq'].patch_groups)
        legacy = set(PLANS['diag-touchscreen-l11-stockseq'].patch_groups)
        self.assertNotEqual(enhanced, legacy)
        with tempfile.TemporaryDirectory() as t:
            mini = Path(t)
            files = set()
            for p in patchset.select(enhanced | legacy):
                files |= set(re.findall(r'^\+\+\+ b/(\S+)', (patchset.PATCH_DIR / p['file']).read_text(), re.M))
            for f in files:
                if (testenv.pristine() / f).is_file():
                    (mini / f).parent.mkdir(parents=True, exist_ok=True)
                    (mini / f).write_bytes((testenv.pristine() / f).read_bytes())
            import io
            with self.assertRaises(patchset.PatchError):
                patchset.apply(mini, enhanced | legacy, io.StringIO())

    def test_every_profile_patch_set_applies_with_zero_fuzz_and_is_deterministic(self):
        pristine = testenv.pristine()
        sets = {tuple(p.patch_groups) for p in PLANS.values()}
        for groups in sets:
            sel = patchset.select(groups)
            files = set()
            for p in sel:
                files |= set(re.findall(r'^\+\+\+ b/(\S+)', (patchset.PATCH_DIR / p['file']).read_text(), re.M))
            results = []
            for _ in range(2):
                with tempfile.TemporaryDirectory() as t:
                    mini = Path(t)
                    for f in files:
                        if (pristine / f).is_file():
                            (mini / f).parent.mkdir(parents=True, exist_ok=True)
                            (mini / f).write_bytes((pristine / f).read_bytes())
                    import io
                    patchset.apply(mini, groups, io.StringIO())
                    import hashlib
                    results.append({f: hashlib.sha256((mini / f).read_bytes()).hexdigest()
                                    for f in sorted(files) if (mini / f).is_file()})
            self.assertEqual(results[0], results[1], groups)

    def test_profile_patch_trees_are_scoped_and_reused(self):
        plans = profiles.plans()
        enhanced = testenv.patched_tree(plans['diag-touchscreen-stockseq'].patch_groups)
        legacy = testenv.patched_tree(plans['diag-touchscreen-l11-stockseq'].patch_groups)
        self.assertNotEqual(enhanced, legacy)
        enh_src = (enhanced / 'drivers/input/touchscreen/edt-ft5x06.c').read_text()
        leg_src = (legacy / 'drivers/input/touchscreen/edt-ft5x06.c').read_text()
        self.assertIn('edt_ft5436_dg', enh_src)
        self.assertNotIn('edt_ft5436_diag', enh_src)
        self.assertIn('edt_ft5436_diag', leg_src)
        self.assertNotIn('edt_ft5436_dg', leg_src)
        self.assertEqual(testenv.patched_tree(plans['experimental-battery'].patch_groups),
                         testenv.patched_tree(plans['idle-safe'].patch_groups))

    def test_ng_mappings_fix_lands(self):
        with tempfile.TemporaryDirectory() as t:
            f = 'arch/arm64/kernel/cpufeature.c'
            (Path(t) / f).parent.mkdir(parents=True)
            (Path(t) / f).write_bytes((testenv.pristine() / f).read_bytes())
            import subprocess
            r = subprocess.run(['patch', '-p1', '-F0', '-d', t, '-i',
                                str(patchset.PATCH_DIR / '0000-arm64-cpufeature-ng-mappings-to-data.patch')],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn('bool arm64_use_ng_mappings __read_mostly = false;', (Path(t) / f).read_text())

    def test_ft5436_clean_power_and_complete_frames(self):
        tree = testenv.patched_tree(PLANS['experimental-touchscreen'].patch_groups)
        src = (tree / 'drivers/input/touchscreen/edt-ft5x06.c').read_text()
        self.assertRegex(src, r'error = edt_ft5436_reset\(tsdata\);\s+if \(error\)\s+return error;')
        start = src.index('static void edt_ft5x06_disable_regulators')
        actions = src[start:src.index('static int edt_ft5x06_ts_probe', start)]
        start = src.index('tsdata->iovcc = devm_regulator_get')
        probe = src[start:src.index('tsdata->wake_gpio =', start)]
        start = src.index('static irqreturn_t edt_ft5x06_ts_isr')
        isr = src[start:src.index('\n}', start) + 2]
        tc = testenv.inp().toolchain
        with tempfile.TemporaryDirectory() as t:
            for name, substitutions in [('power', {'ACTIONS': actions, 'PROBE': probe}),
                                        ('frame', {'ISR': isr})]:
                mock = Path(__file__).with_name(f'ft5436-{name}-test.c').read_text()
                for marker, snippet in substitutions.items():
                    mock = mock.replace(f'/* {marker} */', snippet)
                exe = Path(t) / name
                tc.run(['clang', '-x', 'c', '-', '-o', exe], input=mock, text=True, check=True)
                tc.run([exe], check=True)


if __name__ == '__main__':
    unittest.main()
