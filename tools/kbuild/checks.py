# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Post-build verification of one built profile: .config, DTB, vmlinux symbols, boot image.

Every function returns a list of error strings; an empty list means the check passed.
Nothing here can be skipped: build/verify fail on the first non-empty result."""
import re
import struct

import dtinspect as dt
import kconfig

# Rails that must never be always-on / boot-on in any DTB (consumer-switched or unverified).
NEVER_ALWAYS_ON = ('onyx-vsys', 'ts_vcc', 'ts_vdd', 'epd_vddio')


def _regs(root):
    return [n for n in root.walk() if 'regulator-name' in n.props or n.name in ('l3', 'l4', 'l5', 'l6', 'l8', 'l9', 'l11', 'l19', 's5')]


def dtb_generic(plan, root, doc):
    errs = []
    pol = doc['policy']
    tlmm = dt.tlmm_node(root)
    got = tlmm.prop('gpio-reserved-ranges', '')
    got = re.sub(r'\s+', ' ', got.strip())
    want = f'<{plan.tlmm_reserved.strip("<>")}>'
    if got != want:
        errs.append(f'TLMM gpio-reserved-ranges is {got or "absent"}, profile requires {want}')
    # nodes always off, nodes owned by features
    nodes = {n.name: n for n in root.walk()}
    for name in pol['always_disabled_nodes']:
        n = nodes.get(name)
        if n is not None and dt.status(n) == 'okay':
            errs.append(f'{n.path} must stay disabled in every profile')
    node_owners = {}
    for f, spec in doc['features'].items():
        for name in spec.get('owns_nodes', []):
            node_owners.setdefault(name, []).append(f)
    for name, owners in node_owners.items():
        n = nodes.get(name)
        on = n is not None and dt.status(n) == 'okay'
        selected = [f for f in owners if f in plan.features]
        if selected and not on:
            errs.append(f'feature {selected[0]}: node {name} missing or disabled')
        if on and not selected:
            errs.append(f'node {name} is enabled but no owning feature is selected ({", ".join(owners)})')
    for line, uses in sorted(dt.gpio_claims(root).items()):
        if len({u[0] for u in uses}) > 1:
            errs.append(f'TLMM gpio{line} claimed by several consumers: {uses}')
    for pin, states in dt.pin_state_claims(root).items():
        if len(states) > 1 and not pin.startswith(('sdc', 'qdsd')):
            errs.append(f'{pin} configured in several pinctrl states: {states}')
    for bus, devs in dt.i2c_addresses(root).items():
        addrs = [a for a, _ in devs]
        if len(addrs) != len(set(addrs)):
            errs.append(f'I2C address collision on {bus}: {devs}')
    for n in _regs(root):
        name = n.prop('regulator-name', n.name).strip('"')
        if name in NEVER_ALWAYS_ON and ('regulator-always-on' in n.props or 'regulator-boot-on' in n.props):
            errs.append(f'{name} must not be always-on/boot-on')
    for n in root.walk():
        if 'gpio-hog' in n.props:
            errs.append(f'{n.path}: gpio-hog is forbidden (rails/lines are consumer-driven)')
        if 'wakeup-source' in n.props:
            errs.append(f'{n.path}: wakeup-source is not verified and is forbidden')
    return errs


def frontlight_safety(plan, root, doc):
    errs = []
    lm = dt.find(root, 'lm3630a')
    if len(lm) != 1:
        return [f'expected exactly one LM3630A node, found {len(lm)}']
    lm = lm[0]
    leds = [c for c in lm.children if c.name.startswith('led@')]
    if len(leds) != 2:
        errs.append(f'LM3630A must describe both banks, found {len(leds)}')
    for c in leds:
        cur = dt.cells(c.props.get('led-max-microamp', ''))
        if not cur or cur[0][0] > 12500:
            errs.append(f'{c.path}: led-max-microamp must be <=12500 (factory 12.5 mA), got {c.props.get("led-max-microamp")}')
        if dt.cells(c.props.get('default-brightness', ''))[:1] != [[0]]:
            errs.append(f'{c.path}: default-brightness must be 0 so the light is dark at boot')
    sup = dt.cells(lm.props.get('vdd-supply', ''))
    pm = dt.phandle_map(root)
    target = pm.get(sup[0][0]) if sup else None
    if target is None or target.prop('regulator-name', '').strip('"') != 'onyx-vsys':
        errs.append('LM3630A vdd-supply must be onyx-vsys')
    elif 'regulator-always-on' in target.props or 'regulator-boot-on' in target.props:
        errs.append('onyx-vsys must not be always-on/boot-on')
    en = lm.props.get('enable-gpios', '')
    if 'enable-gpios' not in lm.props or dt.cells(en)[0][1] != 76:
        errs.append('LM3630A HWEN must be TLMM 76')
    if any(t.startswith('systemd.restore_state=') and t != 'systemd.restore_state=0' for t in plan.cmdline_extra.split()) \
            or 'systemd.restore_state=0' not in plan.cmdline_extra.split():
        errs.append('frontlight profile must boot with systemd.restore_state=0')
    return errs


def emmc_fail_closed(plan, root, doc):
    errs = []
    mmc = dt.find(root, 'mmc@c0c4000')
    if not mmc or dt.status(mmc[0]) != 'okay':
        return ['sdhc_1 must be enabled in a storage profile']
    n = mmc[0]
    for forbidden in ('supports-cqe', 'mmc-hs400-enhanced-strobe-disabled'):
        if forbidden in n.props:
            errs.append(f'{forbidden} must not be set on the first read-only eMMC bring-up')
    for need in ('mmc-hs400-1_8v', 'mmc-hs400-enhanced-strobe', 'vmmc-supply', 'vqmmc-supply'):
        if need not in n.props:
            errs.append(f'sdhc_1 lacks {need}')
    return errs


def battery_monitor_only(plan, root, doc):
    # The battery feature alone never enables the charger. The sole
    # exception is charging-monitor, which adds its own stricter
    # charging_monitor_only check below.
    errs = []
    if 'charger-monitor' in plan.features:
        return errs
    ch = dt.find(root, 'charger@1000')
    if ch and dt.status(ch[0]) == 'okay':
        errs.append('SMB2 charger node must stay disabled without charging-monitor (upstream probe enables charging)')
    return errs


def charging_monitor_only(plan, root, doc):
    errs = []
    ch = dt.find(root, 'charger@1000')
    if len(ch) != 1:
        return [f'expected exactly one SMB2 charger node, found {len(ch)}']
    n = ch[0]
    if dt.status(n) != 'okay':
        errs.append('charging-monitor: SMB2 charger node must be enabled (monitor-only)')
    if 'qcom,monitor-only' not in n.props:
        errs.append('charging-monitor: qcom,monitor-only is required (read-only probe)')
    if 'qcom,active-charging-experimental' in n.props:
        errs.append('charging-monitor: qcom,active-charging-experimental is forbidden (active charging is out of scope)')
    pm = dt.phandle_map(root)
    target = None
    mb = dt.cells(n.props.get('monitored-battery', ''))
    if mb:
        target = pm.get(mb[0][0])
    if target is None or target.name != 'battery':
        errs.append('charging-monitor: monitored-battery must point to the simple-battery node')
    elif target.prop('device-chemistry', '').strip('"') != 'lithium-ion':
        errs.append('charging-monitor: monitored battery must carry device-chemistry=lithium-ion (M8 review)')
    return errs


def dvfs_readonly(plan, root, doc):
    # dvfs-ro: diagnostic node enabled read-only, never active.  No
    # CPU may gain operating-points-v2 (no cpufreq policy may appear),
    # and the active-scaling DT request must be absent (the driver
    # also refuses it at probe; this check keeps the DTB honest even
    # if the driver is ever replaced).
    errs = []
    nodes = dt.find(root, 'osm-diag@179c0000')
    if len(nodes) != 1:
        return [f'expected exactly one OSM diagnostic node, found {len(nodes)}']
    n = nodes[0]
    if dt.status(n) != 'okay':
        errs.append('dvfs-ro: OSM diagnostic node must be enabled (read-only)')
    if 'qcom,read-only' not in n.props:
        errs.append('dvfs-ro: qcom,read-only is required (driver refuses to probe without it)')
    if 'qcom,active-scaling-experimental' in n.props:
        errs.append('dvfs-ro: qcom,active-scaling-experimental is forbidden (active scaling is BLOCKED)')
    # The driver fetches efuse words by cell name; without the consumer
    # phandles the qfprom cells are declared but unreachable and every
    # speedbin-dependent readout is void.
    names = ('cpu-speedbin-word', 'cpu-speedbin-word1')
    cell_names = n.props.get('nvmem-cell-names', '')
    if [cell_names.find(f'"{x}"') for x in names] != sorted(
            cell_names.find(f'"{x}"') for x in names) or -1 in (
            cell_names.find(f'"{x}"') for x in names):
        errs.append('dvfs-ro: nvmem-cell-names must list cpu-speedbin-word, cpu-speedbin-word1 in driver order')
    pm = dt.phandle_map(root)
    targets = []
    for group in dt.cells(n.props.get('nvmem-cells', '')):
        targets += [pm.get(ph) for ph in group]
    if [t.name if t else None for t in targets] != [f'{x}@4130' if i == 0 else f'{x}@4134'
                                                     for i, x in enumerate(names)]:
        errs.append('dvfs-ro: nvmem-cells must resolve to cpu-speedbin-word@4130 and cpu-speedbin-word1@4134')
    if dt.cells(n.props.get('qcom,corner-counts', ''))[:1] != [[8, 7]]:
        errs.append(f"dvfs-ro: qcom,corner-counts must be <8 7> (factory apc0/apc1), got {n.props.get('qcom,corner-counts')}")
    for cpu in root.walk():
        if cpu.name.startswith('cpu@') and 'operating-points-v2' in cpu.props:
            errs.append(f'{cpu.path}: operating-points-v2 must stay absent in dvfs-ro (no cpufreq policy)')
    return errs


def idle_retention_only(plan, root, doc):
    errs = []
    pm = dt.phandle_map(root)
    cpus = [n for n in root.walk() if 'cpu-idle-states' in n.props]
    if len(cpus) != 8:
        errs.append(f'idle-safe: expected cpu-idle-states on 8 CPUs, found {len(cpus)}')
    for n in cpus:
        states = dt.cells(n.props['cpu-idle-states'])[0] if dt.cells(n.props['cpu-idle-states']) else []
        if len(states) != 1:
            errs.append(f'{n.path}: idle-safe must expose exactly one (retention) idle state, found {len(states)}')
            continue
        st = pm.get(states[0])
        if st is None:
            errs.append(f'{n.path}: cpu-idle-states phandle does not resolve')
            continue
        name = st.prop('idle-state-name', '').strip('"')
        if name not in ('perf-retention', 'pwr-retention'):
            errs.append(f'{n.path}: idle state {name!r} is not a retention state (deep idle stays disabled)')
        param = dt.cells(st.props.get('arm,psci-suspend-param', ''))
        if param[:1] != [[0x40000002]]:
            errs.append(f'{n.path}: idle state {name!r} psci-suspend-param must be 0x40000002 (retention), got {st.props.get("arm,psci-suspend-param")}')
    rtc = dt.find(root, 'rtc@6000')
    if not rtc or dt.status(rtc[0]) != 'okay' or rtc[0].prop('compatible', '').strip('"') != 'qcom,pm8941-rtc':
        errs.append('idle-safe: PM660 RTC (rtc@6000, qcom,pm8941-rtc) must be enabled')
    return errs


def eink_fail_closed(plan, root, doc):
    """The shipped E-Ink profile must be incapable of raising panel HV.

    MAX17135 VCOM is factory-calibrated in the PMIC and unknown offline, so
    the fragment must not carry onyx,expected-vcom-dvr (the driver refuses
    HV without it), no E-Ink rail may be always-on/boot-on, the TC358762 /
    MAX17135 addresses and factory GPIOs must match the factory DTB map,
    and the shared s5/l1 PHY floors must be raised for DSI0 (see POWER_RAILS.md).
    """
    errs = []
    panel = dt.find(root, 'panel@0')
    if len(panel) != 1 or dt.status(panel[0]) != 'okay':
        return ['eink panel@0 must exist and be okay in an eink profile']
    p = panel[0]
    if 'onyx,expected-vcom-dvr' in p.props:
        errs.append('panel must not carry onyx,expected-vcom-dvr: HV would be armable with an unconfirmed VCOM')
    if 'qcom,cmd-rgb-swap-grb' in p.parent.props:
        errs.append('mdss_dsi0 must not set qcom,cmd-rgb-swap-grb until wire byte order is verified (low-voltage stage)')
    want_gpio = {'osc-gpios': 55, 'mode0-gpios': 43, 'reset-gpios': 42,
                 'vddc-gpios': 45, 'pmic-pwrgood-gpios': 52,
                 'pmic-wakeup-gpios': 93, 'pmic-vcom-ctrl-gpios': 106}
    for prop, line in want_gpio.items():
        cells = dt.cells(p.props.get(prop, ''))
        if not cells or cells[0][1] != line:
            errs.append(f'{prop} must be TLMM {line} (factory DTB), got {p.props.get(prop)}')
    for name, addr in (('bridge@b', 0x0b), ('pmic@48', 0x48)):
        n = dt.find(root, name)
        if len(n) != 1 or dt.cells(n[0].props.get('reg', ''))[:1] != [[addr]]:
            errs.append(f'{name} must exist at reg <0x{addr:x}>')
    bus = [n for n in root.walk() if n.name == 'i2c@c1b8000']
    if not bus or dt.cells(bus[0].props.get('clock-frequency', ''))[:1] != [[100000]]:
        errs.append('BLSP I2C8 (TC358762/MAX17135) must run at the stock 100 kHz')
    pm = dt.phandle_map(root)
    sup = dt.cells(p.props.get('v3p3-supply', ''))
    v3p3 = pm.get(sup[0][0]) if sup else None
    if v3p3 is None or dt.cells(v3p3.props.get('regulator-min-microvolt', ''))[:1] != [[3000000]] \
            or dt.cells(v3p3.props.get('regulator-max-microvolt', ''))[:1] != [[3000000]]:
        errs.append('MAX17135 v3p3 must be the fixed 3.0 V pm660l_l8 rail')
    vddio = [n for n in root.walk() if n.prop('regulator-name', '').strip('"') == 'epd_vddio']
    if len(vddio) != 1 or dt.cells(vddio[0].props.get('regulator-min-microvolt', ''))[:1] != [[3300000]]:
        errs.append('epd_vddio must be the fixed 3.3 V TLMM35 switch')
    for n in root.walk():
        if n.prop('regulator-name', '').strip('"') in ('epd_vddio', 'onyx-vsys') \
                and any(k in n.props for k in ('regulator-always-on', 'regulator-boot-on')):
            errs.append(f'{n.path}: E-Ink rails must not be always-on/boot-on')
    s5 = [n for n in root.walk() if n.name == 's5']
    if len(s5) != 1 or dt.cells(s5[0].props.get('regulator-min-microvolt', ''))[:1] != [[1328000]]:
        errs.append('pm660_s5 floor must be 1.328 V with the E-Ink DSI rail group')
    if not any(n.name == 'l6' for n in root.walk()):
        errs.append('pm660_l6 (DSI0 vdda) missing from the E-Ink profile')
    l1 = [n for n in root.walk() if n.name == 'l1']
    if len(l1) != 1 or dt.cells(l1[0].props.get('regulator-min-microvolt', ''))[:1] != [[880000]]:
        errs.append('pm660l_l1 floor must be 0.88 V with the E-Ink DSI PHY rail group')
    return errs


def eink_probe_bus_only(plan, root, doc):
    """Stage-0 diagnostic: I2C8 bus + bridge/PMIC nodes, nothing powered.

    The panel driver must not be able to probe here: no panel node, MDSS
    stays disabled, and no E-Ink rail (epd_vddio / pm660l_l8 / pm660_l11 /
    pm660_s5-l6 group) may be emitted. Only the bus clock and the two
    child addresses are asserted against the factory DTB map.
    """
    errs = []
    for name, addr in (('bridge@b', 0x0b), ('pmic@48', 0x48)):
        n = dt.find(root, name)
        if len(n) != 1 or dt.cells(n[0].props.get('reg', ''))[:1] != [[addr]]:
            errs.append(f'{name} must exist at reg <0x{addr:x}>')
    bus = [n for n in root.walk() if n.name == 'i2c@c1b8000']
    if not bus or dt.status(bus[0]) != 'okay' \
            or dt.cells(bus[0].props.get('clock-frequency', ''))[:1] != [[100000]]:
        errs.append('BLSP I2C8 must be enabled at the stock 100 kHz in eink-probe')
    for name in ('panel@0', 'display-subsystem@c900000', 'mdss_dsi0'):
        for n in dt.find(root, name):
            if dt.status(n) == 'okay':
                errs.append(f'{n.path}: {name} must stay disabled/absent in eink-probe (no panel probe)')
    names = {n.name for n in root.walk()}
    for name in ('regulator-epd-vddio', 'l8', 'l11', 's5', 'l6'):
        if name in names:
            errs.append(f'{name} must not be emitted in eink-probe (no E-Ink rails at stage 0)')
    if any(n.prop('regulator-name', '').strip('"') == 'epd_vddio' for n in root.walk()):
        errs.append('epd_vddio must not exist in eink-probe')
    return errs


NAMED = {'frontlight_safety': frontlight_safety, 'emmc_fail_closed': emmc_fail_closed,
         'battery_monitor_only': battery_monitor_only,
         'charging_monitor_only': charging_monitor_only,
         'idle_retention_only': idle_retention_only,
         'eink_fail_closed': eink_fail_closed,
         'eink_probe_bus_only': eink_probe_bus_only,
         'dvfs_readonly': dvfs_readonly}


def dtb_checks(plan, dtc, dtb, doc):
    root = dt.parse(dt.decompile(dtc, dtb))
    errs = dtb_generic(plan, root, doc)
    for name in plan.checks:
        errs += NAMED[name](plan, root, doc)
    return errs


def config_checks(plan, dotconfig_text, doc, resolved):
    errs = kconfig.verify_final(dotconfig_text, resolved)
    pol = doc['policy']
    have = kconfig.parse_text(dotconfig_text, '.config')
    allowed = set(getattr(plan, 'allow_forbid_config', []))
    for sym, why in pol['forbid_config'].items():
        if sym in allowed:
            continue
        if have.get(sym, 'n') in ('y', 'm'):
            errs.append(f'{sym} is enabled in the final .config but forbidden ({why})')
    # SMB2 driver: built only for charging-monitor, and there only
    # with active control compiled out (globally forbidden above).
    smb2 = have.get('CONFIG_CHARGER_QCOM_SMB2', 'n')
    if smb2 != 'n' and 'charger-monitor' not in plan.features:
        errs.append('CONFIG_CHARGER_QCOM_SMB2 is only allowed in charging-monitor (monitor-only)')
    if 'charger-monitor' in plan.features and smb2 != 'y':
        errs.append('charging-monitor: CONFIG_CHARGER_QCOM_SMB2 must be y (monitor-only reporting)')
    if 'charger-monitor' in plan.features and have.get('CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL', 'n') != 'n':
        errs.append('charging-monitor: CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL must stay unset')
    # OSM diagnostic: built only for dvfs-ro, and only read-only
    # (active scaling is BLOCKED and its symbol is policy-forbidden).
    dvfs_diag = have.get('CONFIG_KONTIKI2_OSM_DIAG', 'n')
    if dvfs_diag != 'n' and 'dvfs-ro' not in plan.features:
        errs.append('CONFIG_KONTIKI2_OSM_DIAG is only allowed in dvfs-ro (read-only diagnostic)')
    if 'dvfs-ro' in plan.features and dvfs_diag != 'y':
        errs.append('dvfs-ro: CONFIG_KONTIKI2_OSM_DIAG must be y (read-only diagnostic)')
    errs += kconfig.check_assertions(dotconfig_text, pol['debian_required_config'])
    if plan.storage:
        errs += kconfig.check_assertions(dotconfig_text, pol['storage_requires_config'])
    else:
        for sym in pol['no_storage_forbids_config']:
            if have.get(sym, 'n') != 'n':
                errs.append(f'{sym} is enabled in a profile without storage')
    for feat in plan.features:
        req = pol.get('feature_required_config', {}).get(feat, [])
        if req:
            errs += kconfig.check_assertions(dotconfig_text, req)
    return errs


def cross_checks(plan, dotconfig_text, root):
    """DT <-> config pairing that must never drift apart."""
    have = kconfig.parse_text(dotconfig_text, '.config')
    mmc = dt.find(root, 'mmc@c0c4000')
    on = bool(mmc) and dt.status(mmc[0]) == 'okay'
    errs = []
    if on and have.get('CONFIG_MMC_RO_GUARD_LOCKED') != 'y':
        errs.append('eMMC enabled in the DTB without CONFIG_MMC_RO_GUARD_LOCKED=y: refusing')
    if not on and have.get('CONFIG_MMC', 'n') != 'n':
        errs.append('CONFIG_MMC is built in but the DTB leaves eMMC disabled (unreviewed storage code)')
    # Charger DT <-> config pairing: the SMB2 node may be enabled only
    # when the (monitor-only patched) driver is built in, and the
    # driver must be built in only when the node is enabled.
    ch = dt.find(root, 'charger@1000')
    ch_on = bool(ch) and dt.status(ch[0]) == 'okay'
    if ch_on and have.get('CONFIG_CHARGER_QCOM_SMB2') != 'y':
        errs.append('SMB2 charger enabled in the DTB without CONFIG_CHARGER_QCOM_SMB2=y: refusing')
    if not ch_on and have.get('CONFIG_CHARGER_QCOM_SMB2', 'n') != 'n':
        errs.append('CONFIG_CHARGER_QCOM_SMB2 is built in but the DTB leaves the charger disabled (driver/node mismatch)')
    if ch_on and 'qcom,active-charging-experimental' in ch[0].props:
        errs.append('charger DT requests active charging: refusing (active control is out of scope)')
    # DVFS diagnostic DT <-> config pairing, same fail-closed shape:
    # the OSM diag node may be enabled only when the read-only driver
    # is built in, the driver only when the node is enabled, and an
    # active-scaling DT request is refused in every profile.
    dv = dt.find(root, 'osm-diag@179c0000')
    dv_on = bool(dv) and dt.status(dv[0]) == 'okay'
    if dv_on and have.get('CONFIG_KONTIKI2_OSM_DIAG') != 'y':
        errs.append('OSM diagnostic enabled in the DTB without CONFIG_KONTIKI2_OSM_DIAG=y: refusing')
    if not dv_on and have.get('CONFIG_KONTIKI2_OSM_DIAG', 'n') != 'n':
        errs.append('CONFIG_KONTIKI2_OSM_DIAG is built in but the DTB leaves the OSM diagnostic disabled (driver/node mismatch)')
    if dv_on and 'qcom,active-scaling-experimental' in dv[0].props:
        errs.append('DVFS DT requests active scaling: refusing (active scaling is BLOCKED)')
    return errs


def vmlinux_symbols(toolchain, vmlinux, plan):
    out = toolchain.run([toolchain.bin('llvm-nm'), vmlinux], capture_output=True, text=True)
    if out.returncode:
        return [f'llvm-nm failed: {out.stderr}']
    have = {l.split()[-1] for l in out.stdout.splitlines() if l.strip()}
    errs = [f'vmlinux lacks required symbol {s}' for s in plan.symbols if s not in have]
    errs += [f'vmlinux contains symbol {s} of a feature this profile does not select'
             for s in plan.forbid_symbols if s in have]
    return errs


def boot_image(img_bytes, plan, base_cmdline, payload=None):
    """Re-parse the finished legacy-v0 Android boot image and verify its payload.

    When `payload` (the built Image.gz + board.dtb concatenation) is given, the
    parsed kernel bytes must equal it byte-for-byte; otherwise the structural
    checks still reject missing/trailing/ramdisk/second payloads.
    """
    if len(img_bytes) < 1632 or img_bytes[:8] != b'ANDROID!':
        return ['not an Android boot image']
    errs = []
    full = img_bytes[64:576].split(b'\0')[0].decode(errors='replace').split()
    want = (base_cmdline + ' ' + plan.cmdline_extra).split()
    if full != want:
        errs.append(f'boot image cmdline {full} != expected {want}')
    if any(img_bytes[608:1632]):
        errs.append('boot image has an unexpected extra cmdline / signature area')
    forbid = []
    try:
        forbid = plan.doc.get('policy', {}).get('forbid_cmdline', [])
    except AttributeError:
        pass
    for t in full:
        if t.startswith('mmc_core.ro_guard'):
            errs.append('cmdline must not touch mmc_core.ro_guard')
        elif any(t == p or t.startswith(p + '=') for p in forbid):
            errs.append(f'cmdline carries forbidden token {t}')
    try:
        ksize, _kaddr, rsize, _raddr, ssize, _saddr, _tags, page, hver = \
            struct.unpack_from('<9I', img_bytes, 8)
    except struct.error:
        return errs + ['boot image header is truncated']
    if page not in (2048, 4096, 8192, 16384):
        errs.append(f'boot image has invalid page size {page}')
        return errs
    if hver != 0:
        errs.append(f'boot image header_version {hver} != legacy v0')
    if rsize or ssize:
        errs.append(f'boot image has unexpected ramdisk ({rsize}) or second ({ssize}) payload')
    if ksize == 0:
        errs.append('boot image has an empty kernel payload')
        return errs
    pad = lambda n: (n + page - 1) // page * page
    expected_len = page + pad(ksize) + pad(rsize) + pad(ssize)
    if len(img_bytes) != expected_len:
        errs.append(f'boot image size {len(img_bytes)} != header+payload layout {expected_len}')
    kernel = img_bytes[page:page + ksize]
    if not kernel.startswith(b'\x1f\x8b'):
        errs.append('boot image kernel payload is not gzip-compressed')
    if payload is not None and kernel != payload:
        errs.append('boot image kernel payload does not match built Image.gz+board.dtb')
    return errs
