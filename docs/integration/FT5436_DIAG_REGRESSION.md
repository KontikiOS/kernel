# FT5436 diagnostic-image regression: USB/NCM loss on 90f0f832

Status: offline investigation (`VERIFIED_SOURCE` / `VERIFIED_OFFLINE`); no new
hardware boot was made for this investigation. The cause of the boot stall is a
verified source defect in the diagnostic patch; hardware causality is not
proved without a serial/panic trace.

On `integration/final-consolidation`, the source audit's 0016–0019 are
0020–0023. See the [freeze manifest](INTEGRATION_MANIFEST.md#audit-freeze)
for rebuilt digests and historical images marked **superseded / unsafe to boot**.

## 1. What images are being compared

Hashes, manifests and boot-image contents were extracted from the files on
disk (`qa-evidence/images`, `kernel-ts-qa/build`, `kernel-touchscreen-audit/build`,
`unpack_bootimg`, `dtc`). Sources were reconstructed from the recorded commits
and patch hashes.

| Image | Source / manifest | Patches (touchscreen) | `.config` | `initramfs.cpio.xz` | `board.dtb` | `out/Image` | Logged hardware |
|---|---|---|---|---|---|---|---|
| `3e1f5c94…bfa` (`kontiki2-diag-touchscreen.img`) | `ab98bf1` clean (`qa/ft5436-enxio`), manifest in `qa-evidence/images/manifest.json` | `0005` + legacy `0015-touchscreen-ft5436-diag.patch` sha `60b5331f…` | `64f0c7fd…` | `50cd92a2…` | `1c3a7b6d…` | `e9e63341…` | **run3, 2026-12-14 21:37Z: booted, SSH/NCM OK, probe `-ENXIO`** |
| `eac02140…ef67` (`kontiki2-diag-touchscreen-v2.img`) | `b521173` clean (`qa/ft5436-enxio`) | `0005` + `0015` chip-id `174dd714…` + `0016` old `430f69e6…` | `64f0c7fd…` | `50cd92a2…` | `496928be…` | `7fb8a045…` | **no run logs; recorded as "не загружалось" in `HARDWARE_QA_REPORT.md`** |
| `90f0f832…78b37` (`kernel-touchscreen-audit/build/diag-touchscreen`) | `b521173` + `ts-audit@b8ee16d` dirty build (l11 + 0016 edit) | `0005` + `0015` chip-id + `0016` new `930332e7…` | `64f0c7fd…` | `50cd92a2…` | `4a7f695e…` | `00e8b8bd…` | **run4, 2026-12-15 06:10Z: fastboot OKAY, then no USB/NCM/ADB >5 min** |

Exact differences between the three images:

* `.config`: byte-identical in all three (`64f0c7fd…`).
* embedded initramfs: byte-identical in all three (`50cd92a2…`); external
  ramdisk is empty in all three boot images; cmdline is identical
  (`rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10
  systemd.restore_state=0`).
* `90f0f832` vs `eac02140` DTB: **exactly one property change**:
  `l11/regulator-min-microvolt` `0x1b2920` (1,780,000 uV) → `0x1b7740`
  (1,800,000 uV). All other nodes/properties/phandles are identical.
* `90f0f832` vs `eac02140` kernel source: only `drivers/input/touchscreen/edt-ft5x06.c`
  differs, and only in patch 0016: the new diagnostic adds `#include <linux/clk.h>`,
  `QUP_HW_VERSION` (0x030), `QUP_I2C_MASTER_GEN` (0x408), `clk_get/clk_get_rate/clk_put`
  for `"core"`/`"iface"`, a second `dev_info` line with `core_hz/iface_hz`, and
  changes the register dump format. No other patch, config fragment or DT
  fragment differs. Patch 0017/stockseq is **not** selected by `diag-touchscreen`.
* `3e1f5c94` is the last image with physical boot/SSH logs in
  `qa-evidence/touchscreen/run3-20261214T213737Z/`. It uses the earlier
  reset-timing diagnostic (no QUP MMIO, no chip-id patch); its source is
  `ab98bf1`. `eac02140` was built later from `b521173` and recorded as not
  loaded. The source of `eac02140` already contains the pre-iovcc defect below,
  so it is not a valid "known-good" boot baseline. If an external record says
  `eac02140` was booted, that needs a separate log; the raw logs available here
  only cover `3e1f5c94` and `90f0f832`.

## 2. Changes that can execute before USB/NCM and cause the stall

Only two changes distinguish `90f0f832` from `eac02140`; the common defect
with `eac02140` is the third row.

| # | Change | Runs before `/init` / USB? | Assessment |
|---|---|---|---|
| A | **`0016` diagnostic calls `edt_ft5436_dg(tsdata, ...)` before `tsdata->client` is assigned** | **Yes:** touchscreen `i2c_client` probe is built-in and runs during boot before `/init` starts the NCM gadget | **Verified source defect.** In `eac02140` source line 1453 (`edt_ft5436_dg(tsdata, "pre-iovcc")`) and in `90f0f832` line 1473 are before `tsdata->client = client;` at lines 1545/1565. `edt_ft5436_dg()` does `dev_info(&t->client->dev, ...)`; `t->client` is `NULL` (kzalloc). This builds an invalid low `struct device *`; `dev_info` → `__dev_printk` → `dev_driver_string(dev)` dereferences `dev->driver` (`drivers/base/core.c:2415`). A fault in probe can kill/deadlock the probing context before PID 1/USB gadget; `panic=10` may not recover if the fault is in a kworker/deferred-probe context. **Only executes when the DT has `kontiki,ft5436-diag`; both `eac02140` and `90f0f832` DTBs have it.** No serial console log exists to prove the fault on hardware. |
| B | **New QUP MMIO diagnostic in `0016`** (`clk_get`, `readl(0x030/0x408)`, second print) | It is called only from `edt_ft5436_identify()` after a failed register read; it is **after** row A's first diagnostic call | **Not reached if A triggers.** Line-by-line audit in §3 finds no write side effect, valid offsets and balanced runtime-PM/clock operations. It remains untested on hardware; fixing A is required before it can ever execute. |
| C | `l11` DT minimum 1,780,000 → 1,800,000 uV | `regulator_enable(iovcc)` is after row A's `pre-iovcc` call | Cannot explain the observed stop if A fires first. Offline, 1.80 V is the stock FT5436 request and an exact step of the PM660 LDO grid; `qcom_smd-regulator` `get_voltage`/`is_enabled` are cached and `enable` sends SWEN+UV. Still untested on hardware; this is the only change in the minimal image prepared for the next test. |

`3e1f5c94` did not have `0016` (it had the legacy `0015-touchscreen-ft5436-diag`
that only runs after identify failure, with `tsdata->client` already set), which
is consistent with it booting normally.

## 3. Line-by-line audit of the extended QUP diagnostic

Code: patch `0016-touchscreen-ft5436-diag.patch` in
`tools/boot/patches/`, applied in `edt_ft5x06_ts_probe()` /
`edt_ft5436_identify()`.

### Call context and locking

* `edt_ft5436_dg_qup(tsdata, "after-nack")` is called from
  `edt_ft5436_identify()` at `tries == 0` and `tries == 4` after
  `regmap_read(regmap, 0xA3, ...)` returns an error (`-ENXIO`).
* At that point `regmap_read()` has returned: regmap's `map->lock` and the I2C
  adapter bus lock (`i2c_transfer`) are released. The I2C QUP transfer already
  balanced its own `pm_runtime_get_sync()`/`pm_runtime_put_autosuspend()`
  (`drivers/i2c/busses/i2c-qup.c:1067,1111-1112` / `1546,1596-1597`).
* This is process context in probe (sleeping allowed); it is not IRQ/atomic
  context. `dev_info()` may sleep only in the printk sense; that is allowed.
* `t->client` is non-NULL here in the fixed 0016 because identify runs after
  line 1565 `tsdata->client = client;`. In the unfixed 0016 the earlier
  `edt_ft5436_dg()` at `pre-iovcc` crashes before this function is reached.
* No locks are held across the MMIO reads; `platform_get_resource()` and
  `dev_is_platform()` are read-only lookups.

### Runtime PM, clocks and mapping

* `p = t->client->adapter->dev.parent` is the QUP platform device
  (`i2c@c178000`, `qcom,i2c-qup-v2.2.1`; DT `reg = <0xc178000 0x600>`).
  `if (!p || !dev_is_platform(p)) return;` handles non-platform adapters.
* `pm_runtime_resume_and_get(p)` is called before any `readl`, because the QUP
  driver disables `core`/`iface` clocks in its runtime-suspend callback
  (`qup_i2c_pm_suspend_runtime` → `qup_i2c_disable_clocks`, i2c-qup.c:1928-1944).
  The QUP probe enables runtime PM with an autosuspend delay
  (`pm_runtime_set_active`, `pm_runtime_enable`, i2c-qup.c:1888-1891). On success
  the function takes one usage reference and enables clocks; on failure
  (`< 0`) it returns without taking a reference and before `ioremap`.
* At the end it calls `pm_runtime_mark_last_busy(p)` and
  `pm_runtime_put_autosuspend(p)`, balancing the successful get. It does not
  call `pm_runtime_disable` or change autosuspend settings.
* `clk_get(p, "core")` / `clk_get(p, "iface")` use the exact DT
  `clock-names = "core", "iface"` of `i2c@c178000`. `clk_get` returns an
  `ERR_PTR` on failure and each path checks `IS_ERR`; successful lookups are
  released with `clk_put`. `clk_get_rate()` is a read-only rate query and the
  clocks are already runtime-resumed at this point (the same clocks are fetched
  with `devm_clk_get` in `qup_i2c_probe`, i2c-qup.c:1778-1792).
* `ioremap(res->start, 0x600)` maps the entire DT resource (size `0x600`);
  `FT5436_DG_QUP_SIZE` is `0x600`; every offset below is inside the mapping.
  `iounmap()` is executed whenever `ioremap()` returns non-NULL. There is no
  `writel` and no `regmap_write`/`i2c_transfer` in this diagnostic.

### Register accessibility and side effects

All offsets are defined in `drivers/i2c/busses/i2c-qup.c:26-43`; the same
registers are read by the normal driver/interrupt handler:

| Offset | Register | Access in diagnostic | Driver usage / side effect |
|---|---|---|---|
| `0x000` | `QUP_CONFIG` | `readl` | RW config; written in xfer (`1080`, `1560`) and clock disable (`1643-1645`). Read has no side effect. |
| `0x004` | `QUP_STATE` | `readl` | State field; polled/read in normal operation (`387`, `406`); reset by writes. Read has no side effect. |
| `0x008` | `QUP_IO_MODE` | `readl` | RW mode; read already done in probe (`1815`); written during config. Read has no side effect. |
| `0x018` | `QUP_OPERATIONAL` | `readl` | Status; IRQ reads it (`290`) and clears service flags by writing (`331`, `343`). Read does not clear; NACK flag is bit 3. |
| `0x01c` | `QUP_ERROR_FLAGS` | `readl` | Error flags; IRQ reads (`289`) and writes bits to clear (`303`). Read has no side effect; note the IRQ already clears NACK bits before this dump. |
| `0x020` | `QUP_ERROR_FLAGS_EN` | `readl` | Interrupt enable mask; read-only in diagnostic; no side effect. |
| `0x030` | `QUP_HW_VERSION` | `readl` | RO version; driver reads it in probe (`1812`); no side effect. |
| `0x400` | `QUP_I2C_CLK_CTL` | `readl` | RW divider; written in xfer/probe (`861`, `1005`, `1379`); read no side effect. |
| `0x404` | `QUP_I2C_STATUS` | `readl` | Bus status; IRQ reads (`288`) and clears by write (`307`); read no side effect. |
| `0x408` | `QUP_I2C_MASTER_GEN` | `readl` | RW v2 tag-enable register; driver writes `QUP_V2_TAGS_EN` before transfers (`1561`). Read no side effect. |

Conclusion of the QUP audit: the extended dump is read-only, accesses valid
registers inside the mapped QUP block, uses the adapter's runtime-PM clock
guard, and balances its runtime-PM/clock references. Residual risks to verify
only if the path is later exercised: whether `pm_runtime_resume_and_get()` on
the adapter in a client probe can interact with any board-specific PM domain,
and whether every read returns meaningful post-NACK data (the IRQ already
cleared error bits). No offline evidence attributes the USB/NCM loss to this
block; the earlier NULL-client diagnostic call is the blocking defect.

## 4. Fix and prepared images

Fix committed separately in `0016-touchscreen-ft5436-diag.patch`: assign
`tsdata->client = client;` immediately after the `devm_kzalloc()` check and
remove the later duplicate assignment. This does not change the minimal
profile because that profile does not include 0016.

### 4.1 Minimal image `diag-touchscreen-l11` (`diag-touchscreen-l11-stockseq` prepared separately)

Base: the last image with a recorded successful boot, `3e1f5c94` (`ab98bf1`
profile `diag-touchscreen`), restored verbatim:

* `tools/boot/patches/0018-touchscreen-ft5436-diag-legacy.patch` =
  `ab98bf1` old reset-timing diagnostic patch, exact bytes/sha `60b5331f…`;
  `0005` patch sha `66a9dfd6…` unchanged; no 0015 chip-id patch, no 0016,
  no 0017/0019, no QUP MMIO diagnostic.
* `tools/boot/dts/frag-touchscreen-diag-legacy.dtsi` has only
  `kontiki,ft5436-diag;` (no `dgl3/dgl11` supplies).
* The only intended change is the already-committed DT floor
  `pm660_l11` 1,780,000 → 1,800,000 uV (`kontiki2-regulators.dtsi`).
* New feature `touchscreen-legacy` / `touchscreen-diag-legacy` and
  profile `diag-touchscreen-l11`; old features/profiles keep their existing
  patch sets.

### 4.2 Controlled stockseq experiment `diag-touchscreen-l11-stockseq` (NOT booted)

Separate profile based on exactly the same legacy baseline plus one feature,
`touchscreen-stockseq-legacy` (patch `0019-touchscreen-ft5436-stockseq-legacy.patch`):
same `regulator-fixed.c` pre-power high property and active-low reset pre-release
logic as 0017, adapted to the legacy 0005+0018 tree. No enhanced diagnostics,
no chip-id patch, no other experimental variable. Not loaded on the device.

### 4.3 Verification (`VERIFIED_OFFLINE`)

Commands actually executed in worktree `kernel-touchscreen-audit`, branch
`ts-audit` (`b8ee16d` + this uncommitted change set; no device access):

- `python3 tools/kbuild/kbuild.py lint`: all non-eink profiles ok;
  `experimental-eink` remains `BLOCKED`.
- `python3 tools/run_offline_tests.py --tier full`: **121 tests, 0 failed,
  0 skipped** (48 boot + 73 kbuild). Includes zero-fuzz patch application for
  every profile, DTB compilation for every profile, the new legacy l11 profile
  isolation checks and the 0016 early-client fix check.
- `python3 tools/kbuild/kbuild.py build diag-touchscreen-l11 --force -j2`:
  all six checks passed (`static-lint, final-config, vmlinux-symbols, dtb,
  dt-config-pairing, boot-image`).
  - boot image `build/diag-touchscreen-l11/boot/kontiki2-diag-touchscreen-l11.img`
    sha256 `8b92efb4558ce83a918e34c97a9e77ba1246bc572cdf7465508e21aacaa8dcb5`
  - `out/Image` sha256 `e9e633419deb595005aa5f0c5aef3d7d3e681ac1f4305e821ffd38a596bc7251`
    — **byte-identical** to the old booted `3e1f5c94` Image
  - `out/Image.gz` sha256 `fec500b407e9f45ed6a7379314beb576a6363aa9d12cf283637815334d35454b`
    — identical to the old manifest
  - `out/board.dtb` sha256 `d02669bdc9b0965085744d51ff5fdc3f7450c65ce83110dc84967328cb85d879`
  - `out/.config` sha256 `64f0c7fd06f08c2a63cec658dee344851517ad4420811bf74a88475a1d956b74`
    (identical to `3e1f5c94`; `CONFIG_MMC`/`CONFIG_BLOCK` unset, `storage: false`)
  - `out/initramfs.cpio.xz` sha256 `50cd92a285c2ab304d12a61faa8059a7fd7dde2d064a381368562fd506781e80`
    (identical to `3e1f5c94`)
  - manifest patches: `0000` `5bb15301…`, `0001` `0719e9df…`, `0002` `59cd08bb…`,
    `0003` `91e5f3de…`, `0005` `66a9dfd6…`, `0018` `60b5331f…` (0018 equals the
    old booted profile's legacy diagnostic patch sha).
  - DTB diff vs uncompressed `3e1f5c94` DTB (`dtc -I dtb -O dts`): **exactly one
    changed line**, `l11/regulator-min-microvolt` `0x1b2920` (1,780,000 uV) →
    `0x1b7740` (1,800,000 uV). `model` is preserved as
    `"ONYX BOOX Kon-Tiki 2 (diag-touchscreen)"`; `touchscreen@08` has
    `kontiki,ft5436-diag` and no `dgl3/dgl11` supplies or stockseq properties.
  - `manifest.json` records `integration_repo.head = b8ee16d`, branch
    `ts-audit`, `dirty: true` because the build was made from the working tree
    before this investigation commit; the recorded patch/fragment hashes match
    the committed files.

- `python3 tools/kbuild/kbuild.py build diag-touchscreen-l11-stockseq -j2`:
  all six checks passed.
  - boot image `build/diag-touchscreen-l11-stockseq/boot/kontiki2-diag-touchscreen-l11-stockseq.img`
    sha256 `e85de5d195b9178fdd6441bae1ef5077c34169c887e2cd78e9caae0f83b6fda5`
  - `out/Image` sha256 `2c0c9c94da0c4f646defd07b2a61eeb0715639877e4d9ee620d406503817be93`
  - `out/Image.gz` sha256 `cfeee79710567cd517b7e2046d8768312a2fe968fbadd7e2dc7f5474923f201d`
  - `out/board.dtb` sha256 `f2cdd4c15014d13126dcd0d1c24c498767380a233e6e10284ebfe5dff9418828`
  - `.config` `64f0c7fd…` and initramfs `50cd92a2…` identical to the minimal
    profile; patches = `0000,0001,0002,0003,0005,0018,0019` (`0019`
    `84f84443…`), features include `touchscreen-stockseq-legacy`.
  - DTB diff vs `diag-touchscreen-l11`: only the profile `model` identifier
    plus `kontiki,ft5436-stockseq` on `touchscreen@08` and
    `kontiki,pre-power-gpio-high` on `regulator-touch-vcc`/`regulator-touch-vdd`;
    `l11` remains `0x1b7740`, no `dgl3/dgl11` supplies, no enhanced diag.
  - manifest `integration_repo` = `b8ee16d`, branch `ts-audit`, `dirty: true`
    (same pre-commit build caveat as above).
  - This image is prepared as the single-variable stockseq experiment; it was
    **not** booted.

- Not run: any new device boot, QEMU run or hardware measurement. The minimal
  image and the stockseq variant are both `EXPERIMENTAL`/`OFFLINE` until an
  explicitly permitted supervised run.

Expected properties of the minimal build (verified below from the actual
manifest/DTB):

* profile features: `debian-ram, opp-thermal, lid, peripherals,
  touchscreen-legacy, touchscreen-diag-legacy`; no `touchscreen` (0015 chip-id),
  no `touchscreen-diag` (0016), no `touchscreen-stockseq*`.
* patch set: `0000`, `0001`, `0002`, `0003`, `0005`, `0018` only; `0018` sha
  equals the old loaded profile's `0015-touchscreen-ft5436-diag.patch`
  (`60b5331f…`); `0005` sha `66a9dfd6…`.
* DTB: old `3e1f5c94` DTB except `l11/regulator-min-microvolt = <0x1b7740>`;
  `kontiki,ft5436-diag` present, no `dgl3-supply`/`dgl11-supply`, no stockseq
  properties.
* `.config` sha `64f0c7fd…`; embedded initramfs sha `50cd92a2…`; cmdline same
  as `3e1f5c94`.

The stockseq experiment differs from the minimal build only by the added
`touchscreen-stockseq-legacy` feature/patch 0019 and `frag-touchscreen-stockseq`
properties; it is prepared but must not be booted without explicit permission.
