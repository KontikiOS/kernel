# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Post-build verification of one built profile: .config, DTB, vmlinux symbols, boot image.

Every function returns a list of error strings; an empty list means the check passed.
Nothing here can be skipped: build/verify fail on the first non-empty result."""
import re

import dtinspect as dt
import kconfig

# Rails that must never be always-on / boot-on in any DTB (consumer-switched or unverified).
NEVER_ALWAYS_ON = ('onyx-vsys', 'ts_vcc', 'ts_vdd')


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
    for f, spec in doc['features'].items():
        for name in spec.get('owns_nodes', []):
            n = nodes.get(name)
            on = n is not None and dt.status(n) == 'okay'
            if f in plan.features and not on:
                errs.append(f'feature {f}: node {name} missing or disabled')
            if f not in plan.features and on:
                errs.append(f'node {name} is enabled but feature {f} is not selected')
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


NAMED = {'frontlight_safety': frontlight_safety, 'emmc_fail_closed': emmc_fail_closed,
         'battery_monitor_only': battery_monitor_only,
         'charging_monitor_only': charging_monitor_only,
         'idle_retention_only': idle_retention_only}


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
    for sym, why in pol['forbid_config'].items():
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
    errs += kconfig.check_assertions(dotconfig_text, pol['debian_required_config'])
    if plan.storage:
        errs += kconfig.check_assertions(dotconfig_text, pol['storage_requires_config'])
    else:
        for sym in pol['no_storage_forbids_config']:
            if have.get(sym, 'n') != 'n':
                errs.append(f'{sym} is enabled in a profile without storage')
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


def boot_image(img_bytes, plan, base_cmdline):
    """Re-parse the finished legacy-v0 Android boot image and re-check what ABL will see."""
    if img_bytes[:8] != b'ANDROID!':
        return ['not an Android boot image']
    errs = []
    full = img_bytes[64:576].split(b'\0')[0].decode().split()
    want = (base_cmdline + ' ' + plan.cmdline_extra).split()
    if full != want:
        errs.append(f'boot image cmdline {full} != expected {want}')
    if any(img_bytes[608:1632]):
        errs.append('boot image has an unexpected extra cmdline / signature area')
    for t in full:
        if t.startswith('mmc_core.ro_guard'):
            errs.append('cmdline must not touch mmc_core.ro_guard')
    return errs
