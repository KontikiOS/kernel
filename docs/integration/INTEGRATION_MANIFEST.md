# Integration manifest

Machine-readable source: [`integration/sources.json`](../../integration/sources.json). The built
image records the same data in `build/<profile>/manifest.json`.

## Components (merge order into `develop`)

Base: `gpio-bringup` `7a98ac5` (contains `main`). Each merge is `--no-ff`.

| # | Branch | Head | Merge commit | Evidence |
|---|---|---|---|---|
| 1 | peripherals-bringup | `2c16bf9` | `14c6532` | `VERIFIED_DEVICE` |
| 2 | battery-bringup | `60b1fce` (was `ef209df`) | `5b7aa20`, then `c1bead0` | `OFFLINE` |
| 3 | touchscreen-bringup | `f9d5fbc` | `a42ef46` | `OFFLINE` |
| 4 | storage-bringup | `1d6785c` | `cf6f81d` | `VERIFIED_DEVICE` |
| 5 | wireless-bringup | `bbbc5bb` | `c2be064` | `OFFLINE` |
| 6 | audio-bringup | `0a705e2` | `eb7bf0d` | `OFFLINE` |
| 7 | eink-bringup | `09d114c` | `1fd2eb4` | `BLOCKED` |
| 8 | charger-bringup | `691d48a` | ported in `kernel-integration-next` (no git merge; patch renumbered `0014`, group `charger-monitor`) | `OFFLINE` |
| 9 | idle-bringup | `abb77c9` | ported in `kernel-integration-next` (no kernel patch; `frag-idle-safe`) | `OFFLINE` |

The battery branch gained the M8 review fixes (`60b1fce`: fuel-gauge status sign, temperature
and SoC math, `device-chemistry`, RRADC/NDJSON diagnostics) after the first merge; they were
merged as a second commit. The patch, `frag-battery.dtsi`, `test_battery.py` and
`battery-diag.sh` carry them; the `series.json` hash was updated.

**Next integration (`kernel-integration-next`, from `develop` `586d616`):** `charger-bringup`
`691d48a` and `idle-bringup` `abb77c9` were ported through
[ADDING_DRIVERS.md](ADDING_DRIVERS.md) instead of merged, because both branches carry standalone
board DTS files that the unified tree deliberately replaced. The charger patch thus lands as
`0014` on top of the battery review fixes (`60b1fce`, already in `develop` as patch `0006` +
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

`python3 tools/kbuild/kbuild.py release integrated --force` on a clean tree (`develop` `48c83b0`,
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
