# Integration manifest

Machine-readable source: [`integration/sources.json`](../../integration/sources.json). The built
image records the same data in `build/<profile>/manifest.json`.

## Components (merge order into `develop`)

Base: `gpio-bringup` `002b4bb` (contains `main`). Each merge is `--no-ff`.

| # | Branch | Head | Merge commit | Evidence |
|---|---|---|---|---|
| 1 | peripherals-bringup | `59d19a4` | `f101d70` | `VERIFIED_DEVICE` |
| 2 | battery-bringup | `037da13` (was `d2008c9`) | `b6dea8b`, then `19a83e5` | `OFFLINE` |
| 3 | touchscreen-bringup | `b63326e` | `e83584d` | `OFFLINE` |
| 4 | storage-bringup | `324d238` | `e6e6656` | `VERIFIED_DEVICE` |
| 5 | wireless-bringup | `bbbc5bb` | `3ea099a` | `OFFLINE` |
| 6 | audio-bringup | `0a705e2` | `7df40a6` | `OFFLINE` |
| 7 | eink-bringup | `09d114c` (research merge) → `20f2041` (offline stack) | `41d4e2c`; stack ported in `kernel-integration-eink` (patches `0015`/`0016`, group `eink`) | `OFFLINE` |
| 8 | charger-bringup | `691d48a` | ported in `kernel-integration-next` (no git merge; patch renumbered `0014`, group `charger-monitor`) | `OFFLINE` |
| 9 | idle-bringup | `abb77c9` | ported in `kernel-integration-next` (no kernel patch; `frag-idle-safe`) | `OFFLINE` |

The battery branch gained the M8 review fixes (`037da13`: fuel-gauge status sign, temperature
and SoC math, `device-chemistry`, RRADC/NDJSON diagnostics) after the first merge; they were
merged as a second commit. The patch, `frag-battery.dtsi`, `test_battery.py` and
`battery-diag.sh` carry them; the `series.json` hash was updated.

**Next integration (`kernel-integration-next`, from `develop` `9bf64b9`):** `charger-bringup`
`691d48a` and `idle-bringup` `abb77c9` were ported through
[ADDING_DRIVERS.md](ADDING_DRIVERS.md) instead of merged, because both branches carry standalone
board DTS files that the unified tree deliberately replaced. The charger patch thus lands as
`0014` on top of the battery review fixes (`037da13`, already in `develop` as patch `0006` +
`frag-battery` with `device-chemistry`); its Kconfig/binding/driver hunks applied unchanged.
Deliberately **not** carried over: the active-charging DTS/config (active control stays compiled
out in every profile — `CONFIG_CHARGER_QCOM_SMB2_ACTIVE_EXPERIMENTAL` is policy-forbidden and no
DT carries `qcom,active-charging-experimental`) and the deep-idle DTS (power-collapse/cluster
states stay unreachable; no `wakeup-source` anywhere, per policy). New profiles:
`charging-monitor` and `idle-safe`, both extending `peripherals` via `battery`, neither in
`integrated`, neither with storage.

## Conflicts and resolutions

| Conflict | Resolution |
|---|---|
| `README.md` (all branches) | union, duplicates removed |
| Patch numbers `0001`-`0007` reused by different branches | renumbered `0000`-`0013`, order and SHA-256 in `series.json`, zero fuzz |
| Patch numbers `0014`/`0015` reused (charger vs E-Ink, kernel-integration-eink) | charger keeps `0014`; E-Ink renumbered `0015`/`0016`, SHA-256 unchanged, groups disjoint |
| pd-mapper patch written twice (wireless/audio) | one patch, hunks regenerated |
| Patches that only added a board DTS (`emmc-ro`, `wireless`, `audio`) | dropped; the DT lives in `tools/boot/dts/` |
| Six standalone board DTS with private copies of `vph_pwr`, USB, RPM regulators | replaced by `board` + `regulators` + `frag-*`; legacy files removed |
| TLMM reservation `<0 114>`, `<8 4>`, `<0 65>,<66 48>` | `<8 4>` (`VERIFIED_DEVICE`) everywhere except `recovery` |
| BLSP I2C4 at 100 kHz (audio) vs 400 kHz (touch) | one definition at the stock 100 kHz |
| Config: `BLOCK`, `MMC`, `DEBUG_FS` (storage vs others), `SERIAL_MSM` (wireless) | explicit `config_overrides` with reasons |
| `bob` always-on only in wireless | kept, tied to the wireless rail group |
| Missing `trixie-ram.config` in per-branch builds | implicit in every profile |
| arm64 `ng_mappings` early-BSS fix (needed by 6.12 on this SoC) | patch `0000` in `core` |

## Result

`integrated` = `debian-ram`, `opp-thermal`, `lid`, `peripherals` (frontlight 12.5 mA / keys / LED),
`emmc-ro` (HS400, `MMC_RO_GUARD_LOCKED`). Experimental drivers are in separate profiles without eMMC.

## Release build

`python3 tools/kbuild/kbuild.py release integrated --force` on a clean tree (`develop` `9ee3cb1`,
`dirty: false`; full offline gate 94 tests, 0 skipped) produced
`build/integrated/boot/kontiki2-integrated.img`, sha256
`2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f`.
An earlier build of the same inputs from a dirty tree (before the docs and the battery merge,
which do not enter `integrated`) gave the identical digest, so two independent builds on this
toolchain were bit-identical. The image has not been run on the device.

## kernel-integration-next builds (offline only, no device)

`kbuild.py build --force` passed for `experimental-battery`, `experimental-touchscreen`,
`experimental-audio`, `experimental-wireless`, `charging-monitor` and `idle-safe` (all gates:
static-lint, final-config, vmlinux-symbols, dtb, dt-config-pairing, boot-image). This exposed and
fixed the two known experimental-profile failures at their root, without weakening any check:

- `experimental-audio`: `CONFIG_SND_TIMER=y` is a promptless symbol in 6.12 and was silently
  dropped. The fragment now requests `CONFIG_SND_PCM_TIMER=y`, which selects it; the final
  `.config` verifiably has `CONFIG_SND_TIMER=y`.
- `experimental-wireless`: `CONFIG_ATH_CARDS` does not exist in 6.12 and `CONFIG_CRYPTO_ARC4=y`
  needs the obsolete userspace crypto API. Removed both phantom lines; the real gates
  (`WLAN_VENDOR_ATH`, `MAC80211` selecting `CRYPTO_LIB_ARC4`) are asserted in the tests and in
  the final `.config`.

Rebuilding `integrated` on this branch reproduced sha256
`2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` exactly, i.e. no regression to
the verified combined image. None of the new images has been run on hardware.

## kernel-integration-eink builds (offline only, no device)

`eink-bringup@20f2041` was ported onto `kernel-integration-next@e312eaa` through
[ADDING_DRIVERS.md](ADDING_DRIVERS.md) (no git merge of the bring-up branch; the source
branch is untouched for the parallel audit). Resolutions specific to this port:

- **Patch-number conflict `0014`/`0015`**: charger keeps `0014`
  (`0014-power-supply-qcom-smb2-monitor.patch`, group `charger-monitor`); the E-Ink link
  driver becomes `0015-drm-panel-onyx-k2-eink-link.patch` and the DSI GRB opt-in
  `0016-drm-msm-dsi-cmd-rgb-swap-grb.patch` (group `eink`). Renumbering changes no patch
  bytes: both SHA-256 values carry over verbatim (`61192581…`, `bb8dcf60…`).
- **DTS**: `frag-eink.dtsi` is taken over with its BLSP I2C8 block extracted into the
  shared, guarded `bus-blsp-i2c8.dtsi` (bus + `bridge@b`/`pmic@48`, defined once), which
  the new stage-0 fragment `frag-eink-probe.dtsi` also includes. No hardware node is
  defined twice; `kontiki2-board.dtsi` keeps the charger disabled and MDSS disabled by
  default (the E-Ink fragment re-enables exactly MDSS/DSI0/PHY/SMMU).
- **Regulators** (`kontiki2-regulators.dtsi`, order of existing nodes preserved):
  `pm660l_l8` 3.0 V added under `KONTIKI2_RAIL_EINK`; `pm660_s5`/`pm660_l6` guards widened
  to `WIRELESS || EINK_DSI` (s5 floor 1.328 V with `EINK_DSI`, unchanged 1.224 V for
  wireless-only); `pm660_l11` guard widened to `TOUCH || EINK` (single shared definition,
  never always-on). E-Ink claims TLMM 35/42/43/45/52/55 and the MDSS `pclk`/`byte` clocks,
  used by no other fragment; the panel polls power-good, so no interrupt is claimed.
- **Policy**: `CONFIG_DRM` stays forbidden everywhere except through the `eink` feature's
  `allow_forbid_config` (enforced in `profiles.py` + `checks.config_checks`, with a
  sneaking-DRM negative test); `CONFIG_FB` stays forbidden even for eink. HV remains
  fail-closed (`checks.eink_fail_closed`: no `onyx,expected-vcom-dvr`, no
  `qcom,cmd-rgb-swap-grb`, no always-on E-Ink rail, factory GPIOs/addresses, s5 floor).
- **Staged profiles**: `eink-probe` (stage H0e: bus only, nothing powered, no DRM —
  `checks.eink_probe_bus_only`) was added; `experimental-eink` covers runbook H1/H3
  (`hv=0` by construction). HV (H5) is deliberately not a profile. Neither E-Ink profile
  is in `integrated`; both extend `peripherals` without storage.

`kbuild.py build --force` passed for every affected profile (all gates: static-lint,
final-config, vmlinux-symbols, dtb, dt-config-pairing, boot-image), and the full offline
suite (`tools/run_offline_tests.py --tier full`) passed with 129 tests, 0 skipped.
SHA-256 of the produced images:

| Profile | Image SHA-256 |
|---|---|
| `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` |
| `experimental-eink` | `b1589a5d32bbd4122b22e3505b5be82839ba730d457f0a0f637ed3077741393a` |
| `experimental-wireless` | `51c9d8ba377cd17e82074ac55455ebbfd99a8e51491114107f8e84ec86e0aac0` |
| `experimental-touchscreen` | `e1ba07f3bf7990b94cc7f61d5436644f85482098ad3d7b047e674e053bf86d7e` |
| `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` |
| `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` |

(The last four DTBs are bit-identical to their `kernel-integration-next` builds, so the
regulator-guard widening changed no existing profile.)

The `experimental-eink` digest is bit-identical to the `eink-bringup@20f2041` build, i.e.
the port changed no compiled byte (renumbering and the bus-file extraction are invisible
in the image). Rebuilding `integrated` here again reproduced
`2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` exactly (DTB
`e25043d848738210260965b43dddf4a4634f5486318bba79d4eca3732ede5615` likewise unchanged), so
the hardware-verified combined image did not regress. No image was run on hardware.

## kernel-overnight (integration/overnight-all) builds (offline only, no device)
Base `kernel-integration-eink@68d1d38` + eink-audit `53d8c56 58769df fffc40a 2b9fa59 6b938d1` + dvfs `2ef8fd8` + ts-qa `b521173` (final-state files). Patch renumbering: audit 0014/0015/0016 -> **0015/0016/0017**; dvfs 0015 -> **0018**; ts-qa 0015/0016 -> **0019/0020**. Series 0000-0020, sha256 verified.
All profiles built with `kbuild build --force -j2` under a 2-slot build lock; all gates passed (static-lint, final-config, vmlinux-symbols, dtb, dt-config-pairing, boot-image). Full offline gate: 158 tests, 0 failed, 0 skipped. `experimental-dvfs-active` refuses to build (BLOCKED, by design).
`integrated` = `2059c73d…bf40f` (bit-identical to the hardware-verified image).
| Profile | sha256 |
|---|---|
| `diag-touchscreen` (**superseded / unsafe to boot**, no verified device boot) | `eac0214036ea620f8679e8364366501c02d1101760f550a831cb48c6c297ef67` |
| `experimental-dvfs-ro` | `59c89f1ef482e6d4187bc4e28d5616522bc6d5baf0d95a1f1d540130de8ccbbd` |
| `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` |
| `experimental-touchscreen` | `f8750b58958f591a1515cf2ac0fd6a466ac667152f7304ba6a8f6e86a1aa9a59` |
| `experimental-eink` | `68f0150b49420a5d431d22d85691615265a79c705887e3ce0b3265efa9b645e0` |
| `integrated` | `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` |
| `experimental-battery` | `ddba9260cc46960ae3c6d292f8ff4b792445450329d7d35e112f6d23b6b62b14` |
| `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` |
| `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` |
| `experimental-wireless` | `51c9d8ba377cd17e82074ac55455ebbfd99a8e51491114107f8e84ec86e0aac0` |
| `experimental-audio` | `8b6939e40b90619c22bc584da2ae2d15f6efab8b886a79d1b9e94974132b18d4` |
| `peripherals` | `670810d33cccc69f4b5bee9a5a6f15925230e827a86983d0bdeccc48315d3ff2` |
| `storage-ro` | `3b3600a2c000a5259cdc7e3a9182722a9c02c6c89b833840ff2af0a9cb9821e9` |
| `base` | `f46ffef80d7df9e6f9da7c81bbadb2c4329fcb8294dae62c96f560cbd6f7e5e4` |
| `recovery` | `1312ffdd1eaecb06a4eb8e7caf0a7eeb781bb9f0960907f530e23ae4bf093fd5` |
Independent review: no Critical/High findings; follow-ups applied (hv= cmdline forbidden, stale patch numbers, diag summary). The FT5436 ENXIO is NOT fixed by anything on this branch.

## Addendum (independent branch): suspend research (`kernel-suspend-research` from `68d1d38`)

Offline-only (no hardware used, no suspend activated). `CONFIG_SUSPEND`
and `CONFIG_HIBERNATION` joined `CONFIG_PM_AUTOSLEEP` in the global
`forbid_config` policy, and `wireless.config` lost its
`CONFIG_PM_SLEEP=y`/`CONFIG_SUSPEND=y`, which had made
`experimental-wireless` the only profile resolving with suspend-to-RAM
compiled in. New read-only diagnostics and docs live in
`tools/boot/suspend-diag.sh` and `docs/suspend/`; policy is pinned by
negative tests (`test_static.test_no_profile_resolves_with_system_suspend`,
`test_suspend.py`). Full offline suite: 135 tests, 0 failed, 0 skipped.

Rebuilds (`kbuild.py build --force`, all gates pass):

- `experimental-wireless`: `166e8bd0e523e9e6ec70d3a91a46a64c7774e2c1661aee1135fba48170d5c300` (changed: suspend off, supersedes the row above)
- `integrated`: `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` (bit-identical to the historical digest above)
- `idle-safe`: `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` (bit-identical to the historical digest above)

No image was run on hardware.

## Stage A checkpoint (integration/final-consolidation, tag `stage-a-checkpoint`)
Base `integration/overnight-all@3989de7` + ts-audit `b8ee16d` (logical group: l11 floor, diag v2, stockseq 0021, investigation doc; earlier ts-qa group was already in) + suspend-research `fdc8573 055592f 2889a72` + qa-framework `0cb902b 059aa7f 9a7ca5b`. Offline only, no device.
Renumbering: ts-audit 0017 -> **0021** (0016 -> 0020 was already done; 0020 content replaced by the ts-audit version). Series 0000-0021, sha256 verified.
Conflict resolutions: `FT5436_STOCK_VS_MAINLINE.md`, `POWER_RAILS.md`, `INTEGRATION_MANIFEST.md`, `SUBSYSTEM_STATUS.md`; `profiles.json` features/profiles added by hand.
Integration fixes found while merging (not in the source branches):
* `tools/qa/checks.py` renamed `qa_checks.py`: it shadowed `tools/kbuild/checks.py` in the combined offline runner (ImportError in `kbuild test`).
* `qa.profile_info`: `Plan.cmdline_extra` is a property, the call raised and was swallowed by `except Exception`, silently dropping all profile info (fallback). Now only ImportError falls back; the policy `CONFIG_X=y` strings are parsed correctly.
* `qa_profiles.json` lacked `diag-touchscreen`, `diag-touchscreen-stockseq`, `experimental-dvfs-ro`; added as SUPERVISED_EXPERIMENTAL. New tests pin the overlay to the real kbuild profile list and forbid risky features in SAFE_READONLY.
Invariants checked: l11 floor 1.80 V applies only where `KONTIKI2_RAIL_TOUCH`/`EINK` is defined (touchscreen, diag-touchscreen*, experimental-eink); `integrated`, `peripherals`, `idle-safe`, `eink-probe`, `base` are bit-identical to before. `touchscreen-stockseq` only in `diag-touchscreen-stockseq` (DTB test). No profile resolves CONFIG_SUSPEND/HIBERNATION/PM_SLEEP (test). Full offline gate: 191 tests, 0 failed, 0 skipped.
| Profile | sha256 | vs 3989de7 |
|---|---|---|
| `integrated` | `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` | identical (hardware-verified) |
| `diag-touchscreen` | `90f0f8328a3ac86e77bb2edeebb78e602ee157248b05bdb72d6bff3128778b37` | **superseded / unsafe to boot** |
| `diag-touchscreen-stockseq` | `4b55f613dcc283c837f78473b01b7ba2ec8785f8cea004843b7c2ec22c7706d1` | **superseded / unsafe to boot** |
| `experimental-touchscreen` | `dc61187f930d2cf34b3b4d4975d9e2f578e6f8c3242a032bd1fb9216a8e71b3a` | changed (l11 1.80 V) |
| `experimental-eink` | `eede80c8dcbd4970800174ef149202fdc1873280bece58e4bc9591c3c2cfbff0` | changed (l11 1.80 V shared rail) |
| `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` | identical |
| `experimental-wireless` | `166e8bd0e523e9e6ec70d3a91a46a64c7774e2c1661aee1135fba48170d5c300` | changed (suspend off; = suspend-research build) |
| `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` | identical |
| `experimental-dvfs-ro` | `59c89f1ef482e6d4187bc4e28d5616522bc6d5baf0d95a1f1d540130de8ccbbd` | identical |
| `experimental-battery` | `ddba9260cc46960ae3c6d292f8ff4b792445450329d7d35e112f6d23b6b62b14` | identical |
| `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` | identical |
| `experimental-audio` | `8b6939e40b90619c22bc584da2ae2d15f6efab8b886a79d1b9e94974132b18d4` | identical |
| `peripherals` | `670810d33cccc69f4b5bee9a5a6f15925230e827a86983d0bdeccc48315d3ff2` | identical |
| `base` | `f46ffef80d7df9e6f9da7c81bbadb2c4329fcb8294dae62c96f560cbd6f7e5e4` | identical |
| `recovery` | `1312ffdd1eaecb06a4eb8e7caf0a7eeb781bb9f0960907f530e23ae4bf093fd5` | identical |
`storage-ro` was not rebuilt in Stage A (rebuilt in Stage B). Nothing here fixes the FT5436 ENXIO; `touchscreen-stockseq` is an unverified experiment.

## Stage B: storage hardening (integration/final-consolidation)
Ported from `kernel-storage-audit`: `aa97863` (patch 0004: CMD44 blocked unconditionally at the mrq layer; CMD6 faces the EXT_CSD allowlist also with a data phase), `dcf819b` (QEMU adversary +CMD35/36/42/44/47/48/61, FITRIM, BLKPG, RPMB O_RDWR, RO-mount write/remount), `2b0ff2f` (docs/storage-audit). series.json sha256 of 0004 updated; test_static pins both properties.
**The integrated binary changed, as expected.**
| Image | sha256 | State |
|---|---|---|
| `integrated` historical baseline | `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` | `VERIFIED_DEVICE`; preserved with its manifest in `qa-evidence/images/baseline-integrated-2059c73d/` (the Stage A build on this branch was still bit-identical) |
| `integrated` candidate | `7a4893e488966a9d9bdd4c296c43e799ab82c28d7b06a975d9b26ba9d6edf98d` | `VERIFIED_OFFLINE` only; **needs hardware regression** |
| `storage-ro` candidate | `95b846b0563b4ec4663942e9430386010d65b06e159747e287acb721705a9f25` | `VERIFIED_OFFLINE` only (was `3b3600a2…`) |
QEMU eMMC adversarial validation (this branch, `VERIFIED_OFFLINE`): kernel `Image` `3eb4f6757d010fa9424382c75850c53b98894b0391253661b2cc428a79203df5` (patched integrated source tree + QEMU virt/SDHCI-PCI config from storage-bringup, `CONFIG_MMC_RO_GUARD{,_LOCKED}=y`, clang 23.1.5, `-j2`), adversary `7d9ab4e052d63a9307081bb6df535c1e9badf9bf7d63503d2309a155a6e033d9` (identical to the audit's build), backing `emmc.img` pre == post `81d865bb684f173c03511fef0cae022b5e60d8533516e85e4545d617788e406a`, serial shows `konos-emmc-ro-guard-verified` and `konos-qemu-emmc-test-complete`. Limits: virtual card, the mrq-layer gate is not reachable from userspace (source-audited only), not the Samsung eMMC firmware.
Full offline gate after Stage B: 191 tests, 0 failed, 0 skipped.
The Stage A images in the table above that include `emmc-ro` are only `integrated` and `storage-ro`; every other profile hash is unaffected by Stage B (patch 0004 is in the `mmc-ro-guard` group only).

## Audit freeze

Worktree `kernel-final`, branch `integration/final-consolidation`, frozen at
local tag `final-consolidation-audit-freeze`. Source baseline `56f2175`; audit
ports in `af4c89a`, identifier cleanup in `19db178`. Per-profile build manifests
and `SHA256SUMS` are in `build/<profile>/`; the builds record clean source
`19db178a2dda044d58f6fc9f5f6d41a1bf6b3fe7`.

- `ts-audit@a786c59`: source patches 0016–0019 mapped to 0020–0023; all four
  patch payloads retained. The enhanced probe assigns `tsdata->client` once,
  before `pre-iovcc`; checked by the regression test and in both patched build
  trees. The two legacy builds do not include the enhanced diagnostic; their
  hashes match the audit's minimal l11 and l11+stockseq experiments.
- `qa/framework-audit@2a3ea0f` (`5fa85fc`, `2a3ea0f` after `9a7ca5b`):
  checks, evidence and runner matched against the source audit; transport
  enforcement preserved with only a synthetic mock serial substituted.
  Kept the QA module rename, fail-closed profile resolution, config policy
  parsing and the complete profile overlay. Real transport not exercised.
- MMC guard: resolved patch groups through every profile's transitive feature
  dependencies. Only `integrated` and `storage-ro` select patch 0004; their
  rebuilt digests match Stage B. Reused the Stage B QEMU PASS after checking
  the retained QEMU artifacts and that the guard, QEMU fragment and harness
  had not changed. No new QEMU execution; no physical-device claim.
- Full offline gate: 217 tests, 0 failed, 0 skipped. All 18 buildable profiles
  built under the two-slot lock at `-j2` and passed `kbuild verify` and image
  hash checks. `experimental-dvfs-active` remains `BLOCKED` by policy.

| Profile | Boot image SHA-256 (`VERIFIED_OFFLINE`) |
|---|---|
| `recovery` | `1312ffdd1eaecb06a4eb8e7caf0a7eeb781bb9f0960907f530e23ae4bf093fd5` |
| `base` | `f46ffef80d7df9e6f9da7c81bbadb2c4329fcb8294dae62c96f560cbd6f7e5e4` |
| `peripherals` | `670810d33cccc69f4b5bee9a5a6f15925230e827a86983d0bdeccc48315d3ff2` |
| `storage-ro` | `95b846b0563b4ec4663942e9430386010d65b06e159747e287acb721705a9f25` |
| `integrated` | `7a4893e488966a9d9bdd4c296c43e799ab82c28d7b06a975d9b26ba9d6edf98d` |
| `experimental-touchscreen` | `dc61187f930d2cf34b3b4d4975d9e2f578e6f8c3242a032bd1fb9216a8e71b3a` |
| `diag-touchscreen` | `17022eb598575e593ee7ef0a6349690637bcd8fa0ac5045e8355c3d469876d93` |
| `diag-touchscreen-l11` | `8b92efb4558ce83a918e34c97a9e77ba1246bc572cdf7465508e21aacaa8dcb5` |
| `diag-touchscreen-stockseq` | `84b9781060ab6765ee1ded7c3c8850afd506950f723f0c2ac308542498b283ed` |
| `diag-touchscreen-l11-stockseq` | `e85de5d195b9178fdd6441bae1ef5077c34169c887e2cd78e9caae0f83b6fda5` |
| `experimental-battery` | `ddba9260cc46960ae3c6d292f8ff4b792445450329d7d35e112f6d23b6b62b14` |
| `experimental-wireless` | `166e8bd0e523e9e6ec70d3a91a46a64c7774e2c1661aee1135fba48170d5c300` |
| `experimental-audio` | `8b6939e40b90619c22bc584da2ae2d15f6efab8b886a79d1b9e94974132b18d4` |
| `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` |
| `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` |
| `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` |
| `experimental-eink` | `eede80c8dcbd4970800174ef149202fdc1873280bece58e4bc9591c3c2cfbff0` |
| `experimental-dvfs-ro` | `59c89f1ef482e6d4187bc4e28d5616522bc6d5baf0d95a1f1d540130de8ccbbd` |

**Superseded / unsafe to boot:** any image containing the enhanced diagnostic
before the `tsdata->client` fix, including the following known digests:

| Old image | SHA-256 | Evidence |
|---|---|---|
| `diag-touchscreen` v2 | `eac0214036ea620f8679e8364366501c02d1101760f550a831cb48c6c297ef67` | No verified device boot |
| `diag-touchscreen` Stage A | `90f0f8328a3ac86e77bb2edeebb78e602ee157248b05bdb72d6bff3128778b37` | Device attempt lost USB/NCM; no panic trace proving causality |
| `diag-touchscreen-stockseq` Stage A | `4b55f613dcc283c837f78473b01b7ba2ec8785f8cea004843b7c2ec22c7706d1` | Same defective enhanced probe |

The historical `integrated` baseline `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f`
was rehashed at its evidence path and retains `VERIFIED_DEVICE`. Device
identifiers were removed from the current tracked content; old commits
remain intact for the Release Engineer.
