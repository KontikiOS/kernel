# KontikiOS — Independent Storage & Recovery Safety Audit: eMMC Read-Only Guard

Audit branch: `kernel-storage-audit`, based on `kernel-integration-eink@68d1d38`.
Audit date: 2026-12-15. **Offline only.** No physical device was used, no
EDL/ADB/fastboot command was run, no real block device was written, and the
read-only guard was never disabled. Private EDL dumps were not opened; the
recovery part uses existing metadata, hashes and reports only (see
`RECOVERY_READINESS.md`).

Sources audited:

- Guard patch `tools/boot/patches/0004-mmc-add-fail-closed-read-only-guard.patch`
  (as amended in this branch, commit `aa97863`) against pristine Linux 6.12.0
  (`drivers/mmc/core/{core,block,mmc,mmc_ops,queue}.c`,
  `drivers/mmc/host/{sdhci,sdhci-msm,cqhci-core}.c`, `include/linux/mmc/*`).
- Build policy: `integration/profiles.json`, `tools/kbuild/{checks,profiles,patchset}.py`,
  `tools/kbuild/test_static.py`, config fragments in `tools/boot/*.config`.
- `storage-bringup@324d238` (origin of the guard), `docs/milestones/M5-emmc-ro.md`.
- Device evidence from earlier runs only: M5 storage-ro boot (2026-12-14) and
  `qa-evidence/integrated/run1-20261214T201007Z/` (integrated profile).
- `kontikios@f4dfe74` storage docs and `konctl` sources; `kontikios-installer`
  branch (`bbcc33d`, `4589273`); `edl-discovery@ebf1528` reports.

Evidence labels used: `VERIFIED_SOURCE` (read in code), `VERIFIED_OFFLINE`
(compiled/tested on host or QEMU), `VERIFIED_DEVICE` (earlier, separately
recorded hardware runs), `INFERRED`, `UNKNOWN`, `BLOCKED`.

## 0. Threat model — what the guard is, and is not

The guard protects against **accidental or misbehaving host software inside the
one kernel that was booted**: userspace tools (`dd`, `mkfs`, `fsck`, partition
tools), filesystem journal replay and writeback, `systemd`/udev automount
helpers, and privileged root shell commands, plus kernel-internal request paths
that funnel through the MMC core. Root over SSH is *inside* this model: every
userspace syscall path enumerated below is gated at or below the block/MMC
request layers, so root alone cannot turn the device writable.

Explicitly **outside** the model:

- A different boot image. The bootloader is unlocked and `fastboot boot` accepts
  a RAM kernel; a kernel built without the guard, stock Android, ABL/XBL, or
  Firehose/EDL can write the eMMC freely. The guard is a property of *this*
  kernel build, enforced at build time by kbuild (§3.14), not by the device.
- Hostile code running in kernel memory (kernel exploit, `/dev/mem`-class
  primitives, direct SDHCI MMIO pokes from a rogue driver). Mitigations in the
  shipped config: `CONFIG_MODULES=n` (policy-forbidden in every profile),
  `CONFIG_DEVMEM` not enabled by any fragment on the `allnoconfig` base.
- Defects or autonomous behaviour of the eMMC device firmware itself (§4).

## 1. Executive answer

**Logical content:** In the shipped `storage-ro`/`integrated` configuration, no
host software path enumerated in §3 issues a write, erase, discard, sanitize,
cache-flush or raw-command mutation to the eMMC's host-visible address space.
`VERIFIED_SOURCE` for every path; `VERIFIED_OFFLINE` (QEMU, adversarial
harness with bit-exact image hash) and `VERIFIED_DEVICE` (M5 + integrated runs:
byte-exact SHA-256 cross-checks of GPTs, boot0/1 and partition prefixes against
the EDL backup after boot) for the subset those runs exercised.

**"The device is absolutely unchanged" is false as stated, and must not be
claimed.** Three distinctions the rest of this audit keeps separate:

1. *Host-visible logical data* (LBAs of user/boot/RPMB areas) — protected as
   above. No eMMC hardware write-protect bit (`EXT_CSD` user/boot WP) is set;
   protection is software-only inside this kernel (§0).
2. *Controller configuration state* — changed on every boot by design:
   volatile `CMD6` bus negotiation (`HS_TIMING`, `BUS_WIDTH`, `POWER_CLASS`,
   `POWER_OFF_NOTIFICATION`, `ERASE_GROUP_DEF`, `PART_CONFIG` access bits,
   `CMDQ_MODE_EN` when CQE were enabled), SDHCI clock/DLL programming for
   HS400, regulator voltages. These are JEDEC-volatile registers; their values
   reset with power/CMD0. This is normal enumeration, also performed by stock.
3. *Physical NAND state inside the device* — not host-controllable and not
   observable from the host. The device FTL may run garbage collection /
   background operations (BKOPS housekeeping, wear levelling, cache flush on
   power loss) autonomously while preserving logical contents as the spec
   requires. The guard prevents the *host* from starting BKOPS/sanitize; it
   cannot freeze the device's own housekeeping. Magnitude on the Samsung
   DX68MB: `UNKNOWN`.

## 2. Guard architecture (as amended in this branch)

`CONFIG_MMC_RO_GUARD=y + _DEFAULT=y + _LOCKED=y` (patch 0004):

- `mmc_ro_guard_active()` is compile-time `true` under `LOCKED`
  (`IS_ENABLED(...) || READ_ONCE(mmc_ro_guard)`), so neither cmdline nor sysfs
  can turn it off. `mmc_core.ro_guard` is `0444` +
  `param_ops_bool_enable_only`; the profile policy additionally forbids the
  token `mmc_core.ro_guard` in any generated cmdline (QEMU serial log shows
  the kernel rejecting `mmc_core.ro_guard=0` as an invalid boot parameter).
- Block layer: every MMC gendisk (user, boot0, boot1, partitions) gets
  `md->read_only=1` → `GD_READ_ONLY`; `mmc_bdops.set_read_only` rejects
  clearing RO (`-EPERM`); `force_ro_store` rejects `0` (`-EROFS`); write opens
  fail `-EROFS`. Note the sysfs trap for readers: `/sys/block/mmcblkX/force_ro`
  *reads* `0` because it reports `disk_ro ^ md->read_only` = `1 ^ 1`; the
  authoritative `/sys/block/mmcblkX/ro` reads `1`.
- Queue: discard limits are never set up (`discard_max_bytes=0` on device),
  `BLK_FEAT_WRITE_CACHE|BLK_FEAT_FUA` are stripped.
- Request layer (the backstop): `mmc_blk_mq_issue_rq()` ends any request whose
  `req_op != REQ_OP_READ` with `BLK_STS_IOERR` before partition switching;
  `mmc_mrq_prep()` (called by both `mmc_start_request()` and
  `mmc_cqe_start_req()`) rejects `MMC_DATA_WRITE` (one exception, §3.11),
  write/erase/lock opcodes, `MMC_EXECUTE_WRITE_TASK`, `CMD44`, vendor
  opcodes ≥ 60, and any `CMD6` outside the volatile allowlist.
- `CMD6` gate: `__mmc_switch()` enforces an allowlist of volatile EXT_CSD
  registers; `PART_CONFIG` may change only the access bits (non-access bits
  must equal the cached register). `mmc_erase()` and `mmc_sanitize()` return
  `-EPERM` at entry; `mmc_run_bkops()` returns immediately; `HPI_MGMT` and
  `CACHE_CTRL` enablement at card init are skipped (and both registers are
  also outside the allowlist).
- Ioctls: `mmc_blk_ioctl_cmd()`, `mmc_blk_ioctl_multi_cmd()`, the RPMB
  chardev ioctl and `mmc_route_rpmb_frames()` return `-EPERM` before parsing
  user input — reads via raw ioctl are deliberately over-blocked too
  (EXT_CSD stays readable via sysfs).

## 3. Path-by-path audit

Verdicts are for the shipped physical config (`storage-ro`/`integrated`:
SDHCI-MSM HS400, no CQE — §3.8) unless stated. "Layer" = shallowest gate that
stops the path; most paths have ≥2 independent gates.

### 3.1 Ordinary block writes — **blocked** (`VERIFIED_SOURCE`, QEMU, device)

`open(O_WRONLY/O_RDWR)` → `-EROFS` (GD_READ_ONLY); `write`/`pwrite`/`sendfile`/
`splice`/`copy_file_range`/direct-I/O all need a write fd. Even a bio that
somehow reached the queue is stopped twice: `REQ_OP_WRITE != READ` in
`mmc_blk_mq_issue_rq`, and `MMC_DATA_WRITE` in `mmc_mrq_prep`. QEMU adversary
opens on disk/partition/boot0/boot1 all `-EROFS`; device boots show `ro=1` on
all 48 partitions + boot0/boot1 across a 31-minute soak (33 samples).

### 3.2 Writeback, flush, journal replay — **blocked** (`VERIFIED_SOURCE`, QEMU, device)

- ext4 on a dirty journal: RO mount without `noload` fails `-EROFS`
  (`ext4_load_journal` sees `really_read_only`); RW mount fails earlier at the
  ro bdev. QEMU uses a deliberately dirtied ext4 and hashes the backing file;
  M5 device mounts used `-o ro,noload` and read stock `system`/`vendor` cleanly.
- RO+noload mounts produce no dirty pages, so there is nothing to write back.
  Writes/creation through such a mount and RW remount are now also in the
  QEMU adversary (commit `dcf819b`).
- `REQ_OP_FLUSH` requests die at the `!= READ` gate (`BLK_STS_IOERR`) instead
  of issuing `FLUSH_CACHE`; cache/FUA queue features are cleared, and
  `EXT_CSD_FLUSH_CACHE` is outside the CMD6 allowlist. User-visible side
  effect: a `sync` that issues an MMC flush reports an error rather than
  silently succeeding (fail-closed tradeoff, defect S-08).
- Only `ext4` is enabled by the storage fragment; other journaling filesystems
  are absent from the fragment set on the `allnoconfig` base. Any future FS
  write bio would still hit the two request-layer gates.

### 3.3 Discard / TRIM — **blocked** (`VERIFIED_SOURCE`, QEMU)

Queue limits are never populated (`mmc_queue_setup_discard` skipped under the
guard; device evidence `discard_max_bytes=0`), `BLKDISCARD` needs a write fd,
`mmc_erase()` returns `-EPERM`, and `REQ_OP_DISCARD` is stopped at the mq
gate. `FITRIM` is likewise refused (QEMU adversary, `dcf819b`). A filesystem
mounted RO cannot generate discard requests at all.

### 3.4 Secure erase / secure trim — **blocked** (`VERIFIED_SOURCE`, QEMU)

Same stack as §3.3 (`BLKSECDISCARD` write-fd check, zero
`max_secure_erase_sectors`, `REQ_OP_SECURE_ERASE` mq gate, `mmc_erase`
`-EPERM` for `MMC_SECURE_*_ARG`, CMD35/36/38 blocked in `mmc_mrq_prep` and at
the ioctl entry).

### 3.5 Write zeroes — **blocked** (`VERIFIED_SOURCE`, QEMU)

`BLKZEROOUT` needs a write fd; MMC translates write-zeroes to trim requests,
which hit §3.3/§3.4 gates. `max_write_zeroes_sectors` stays 0 because discard
setup is skipped.

### 3.6 Sanitize — **blocked** (`VERIFIED_SOURCE`, QEMU)

Three layers: ioctl entry `-EPERM` (including the special `SANITIZE_START`
shortcut in `__mmc_blk_ioctl_cmd`, which is never reached), `mmc_sanitize()`
entry `-EPERM`, and `EXT_CSD_SANITIZE_START` outside the CMD6 allowlist
(also stopped in `mmc_mrq_prep`).

### 3.7 Raw MMC ioctl / RPMB — **blocked** (`VERIFIED_SOURCE`, QEMU)

Single/multi-command ioctl handlers and both RPMB entry points return
`-EPERM` before copying user data, so *every* opcode is refused at this layer
(reads included — deliberate over-block). The mrq layer is a second,
independent gate if a kernel-internal caller ever builds these requests.
RPMB frames additionally carry `MMC_DATA_WRITE`, and `CONFIG_MMC_CRYPTO` is
off so no in-kernel RPMB consumer exists. The QEMU adversary covers CMD24/25/
35/36/38/42/44/47/48/61, CMD6 (incl. data-phase), CMD8 on disk/boot0/boot1/rpmb
(`dcf819b`); on device, all copies are `ro=1` and the rpmb chardev exists but
its ioctl would be refused the same way (`VERIFIED_SOURCE`).

### 3.8 CQE / HSQ (queued write tasks) — **not enabled in shipped config; gated if enabled** (`VERIFIED_SOURCE`)

`frag-emmc.dtsi` deliberately omits `supports-cqe` (and
`checks.emmc_fail_closed` refuses the property). Therefore
`sdhci_msm_cqe_add_host()` is not taken, `host->cqe_ops` stays NULL, CQE/HSQ
never enable, and `cmdq_en=0` (device evidence). This is the primary defence.

Defense in depth if CQE were ever enabled: block-layer writes are stopped at
`mmc_blk_mq_issue_rq` before queue dispatch; queued task descriptors are
built by `cqhci_prep_task_desc()` from `mrq->data->flags`, and any
`MMC_DATA_WRITE` mrq is rejected in `mmc_mrq_prep()` before
`cqe_request()`; `MMC_EXECUTE_WRITE_TASK` is blocked by opcode;
`MMC_CMDQ_TASK_MGMT` (CMD48) remains allowed because it only cancels queued
tasks (needed by CQE recovery) and cannot itself mutate media.

**Defect fixed here (S-01):** the CMD44 branch in `mmc_ro_guard_mrq_allowed()`
decided "CQE write" from `arg & BIT(30)`. In 6.12 no software caller builds a
CMD44 mrq — CQHCI hardware generates CMD44/45/47 below the mrq layer — so the
branch was dead/misleading code. Commit `aa97863` blocks `MMC_QUE_TASK_PARAMS`
unconditionally at the mrq layer. Not exploitable in the shipped config
(ioctl entry, `REQ_OP` and `DATA_WRITE` gates all sit in front of it), hence
severity *medium as defense-in-depth*, not a live hole.

### 3.9 BLKROSET / force_ro / boot_wp sysfs — **blocked** (`VERIFIED_SOURCE`, QEMU, device)

`BLKROSET(0)` → `-EPERM` via `mmc_bdops.set_read_only` (disk and partitions,
QEMU-verified incl. boot0/boot1 after `dcf819b`); `BLKROSET(1)` is allowed and
harmless. `force_ro=0` → `-EROFS`; `boot_wp`/`ro_lock_until_next_power_on`
stores → `-EPERM`; the underlying `MMC_DRV_OP_BOOT_WP` would die at the
`!= READ` gate and `EXT_CSD_BOOT_WP` is not allowlisted. Device: `force_ro=0`
reads back 0 (the XOR reporting quirk above) with `ro=1`.

### 3.10 Boot partitions & partition switching — **reads allowed, writes blocked** (`VERIFIED_SOURCE`, QEMU, device)

`md->read_only` is forced for every gendisk in `mmc_blk_alloc_req` (user,
boot0, boot1 and their partitions; the RPMB chardev has no gendisk of its
own and is protected at the ioctl/mrq layers, §3.7). Switching the active
partition is a `CMD6` to
`EXT_CSD_PART_CONFIG` changing only access bits (bits 2:0) against the cached
register; the persistent partition-configuration bits cannot be altered
through the allowlist (cached-value trust: the cache is refreshed from the
device at enumeration and updated by the only in-kernel switcher,
`mmc_blk_part_switch` — sound, `VERIFIED_SOURCE`). Partition switching is
required for legitimate boot0/boot1/RPMB reads and changes only volatile
state.

### 3.11 CMD6 in general; the bus-test exception — **allowlist** (`VERIFIED_SOURCE`)

Allowed volatile registers: `HS_TIMING`, `BUS_WIDTH`, `POWER_CLASS`,
`POWER_OFF_NOTIFICATION`, `ERASE_GROUP_DEF`, `CMDQ_MODE_EN`, and
`PART_CONFIG` access bits. Blocked (non-exhaustive): `CACHE_CTRL`,
`FLUSH_CACHE`, `BKOPS_EN/START`, `SANITIZE_START`, `BOOT_WP`, `HPI_MGMT`,
enhanced-area/WP registers, vendor areas. **Defect fixed here (S-02):** the
mrq-layer CMD6 check was skipped when `mrq->data` was attached; `aa97863`
removes the exemption so the allowlist applies to every CMD6 mrq (the
`__mmc_switch()` entry check remains the primary gate for in-kernel callers).

One deliberate exception remains: `MMC_DATA_WRITE` is permitted for opcode
`MMC_BUS_TEST_W` (CMD19), needed by `mmc_bus_test()` during width selection.
Per JEDEC the bus-test pattern is a bus-integrity pattern that the device
must not store to the media array; the kernel relies on that device behaviour
(S-05, residual trust). Userspace cannot reach this exception — the ioctl
layer refuses everything first.

### 3.12 Background operations (BKOPS) — **host-triggered blocked; autonomous device ops out of host control** (`VERIFIED_SOURCE` / `UNKNOWN`)

`mmc_run_bkops()` returns immediately under the guard, `BKOPS_START` is not
allowlisted, and the urgent-BKOPS hook after completions therefore no-ops
(device evidence: no `ro_guard blocked` surprises, reads unaffected). What the
host cannot do is stop the device from doing its own internal housekeeping
(GC, wear levelling, possible autonomous BKOPS when idle) — JEDEC requires
logical contents to be preserved, but physical NAND pages may move. Hosts
cannot audit this from Linux. This is the main reason absolute-immutability
claims are unsound (§1).

### 3.13 Indirect block stacks (loop/DM/MD/NBD/USB gadget/partition tools) — **not present; gated anyway** (`VERIFIED_SOURCE`)

`CONFIG_BLK_DEV_LOOP` is policy-forbidden and asserted off in the final
config; DM/MD/NBD/USB mass-storage gadget options are not enabled by any
config fragment on the `allnoconfig` base. Partition-modifying ioctls
(`BLKPG`) need a write fd and are now QEMU-tested negative; `BLKRRPART`
(rescan) is read-only. Even if a stacking driver existed, its bios would meet
the `REQ_OP` + `DATA_WRITE` gates — the backstop does not depend on the stack
being absent.

### 3.14 Module / config / cmdline / DT bypasses — **build-time enforced; hand-built images out of scope** (`VERIFIED_SOURCE`, `VERIFIED_OFFLINE`)

- Modules: `CONFIG_MODULES=n` is policy-forbidden; no loadable code can be
  introduced at runtime. (The guard variable is an exported GPL symbol, but
  with modules off there is no loader to exploit it.)
- Config: kbuild `config_checks` requires the three guard symbols in every
  storage profile and forbids block/MMC in non-storage profiles;
  `cross_checks` refuses an enabled `sdhc_1` DT node without
  `CONFIG_MMC_RO_GUARD_LOCKED=y` in the final `.config`, and refuses
  `CONFIG_MMC=y` with the node disabled. Patch integrity is pinned by
  SHA-256 in `tools/boot/patches/series.json` (updated in `aa97863`).
- Cmdline: `forbid_cmdline` rejects any `mmc_core.ro_guard` token in profile
  cmdlines; even if injected by bootloader-chosen args (ABL merges stock args
  into `/chosen/bootargs`), `LOCKED` + `param_ops_bool_enable_only` keep the
  guard on (QEMU log: "`0' invalid for parameter `mmc_core.ro_guard'").
- Residual: none of this stops a *hand-built* boot image assembled outside
  kbuild. The operational gate is procedural — verify the boot-image SHA-256
  manifest before any `fastboot boot` (see `RECOVERY_READINESS.md` §5).
  Severity *high for the permanent-install decision*, not a defect of the RO
  kernel itself (S-04).

### 3.15 debugfs and other privileged state surfaces — **state only, no media path** (`VERIFIED_SOURCE`)

Storage profiles build `CONFIG_DEBUG_FS=y` (required for rpmpd/OPP
inspection; documented override). The only MMC debugfs write handler resets
host RAM error counters. Generic clk/regulator debugfs *can* perturb clocks
and voltages as root — controller-state tampering (possible instability), but
no path from there to media writes exists without kernel-memory control.
Noted as S-07 for future hardening (e.g. debugfs mounted RO in the
persistent-install userspace, mode 0700).

### 3.16 Privileged userspace summary

With the shipped userspace (BusyBox/Debian RAM rootfs, `systemd.gpt_auto=0`,
no eMMC entries in any fstab, no udisks/usbmount, tmpfs root), root shells,
`systemd` units, `fstrim.timer` (no target mount), `e2fsck`, and
`sgdisk`/`parted` all meet read-only opens or the request-layer gates. The
integrated device run already exercised systemd+SSH for ~31 minutes with
`ro=1` invariant and no `ro_guard blocked` anomalies in `dmesg` (i.e. nothing
even *tried* to write). io_uring block-passthrough, if ever enabled, funnels
through the same `blkdev_ioctl` handlers; it is not enabled by the fragments
(`allnoconfig` base) and is not covered by the QEMU harness (X-02).

## 4. Data vs. controller state — the precise boundary

| Change each boot / event | Class | Persistent? | Media data? |
|---|---|---|---|
| HS_TIMING / BUS_WIDTH / POWER_CLASS CMD6 | controller config | no (volatile EXT_CSD) | no |
| ERASE_GROUP_DEF=1 | controller config | no | no (erase itself blocked) |
| POWER_OFF_NOTIFICATION on/off | controller config | no | no |
| PART_CONFIG access bits (partition switch) | controller config | no | no |
| CMDQ_MODE_EN | controller config | no | no (CQE disabled anyway) |
| SDHCI clock/DLL/DDR programming (HS400) | host controller | no | no |
| vmmc/vqmmc regulator setpoints | electrical | no | no |
| Device-internal GC / wear levelling / cache flush at power loss | device FTL | **physical NAND may change** | logical contents preserved (spec) |
| Bootloader-era state before kernel probe (see §6) | pre-kernel | until reset/enumeration | not created by this kernel |

## 5. Adversarial validation (QEMU)

Harness: `tools/boot/test_emmc_ro_qemu.sh` + `tools/boot/emmc_ro_adversary.c`
(QEMU 11.1.4, `virt` + `sdhci-pci` + virtual eMMC, 44 MiB backing file made
**read-write** so any leaked write changes its SHA-256; cmdline includes the
hostile `mmc_core.ro_guard=0`).

**Re-run in this audit (2026-12-15, `VERIFIED_OFFLINE`):** PASS on the
amended guard (`aa97863`) with the extended adversary (`dcf819b`), all six
steps (`step1…step6`, `konos-emmc-ro-guard-verified`,
`konos-qemu-emmc-test-complete`):

- Kernel `Image` SHA-256 `1d71bb5ba8a0773ea2ade244f9d44cff37b16790da056a7372460010396edb33`
  (QEMU-virt fragment on the storage-bringup guard source + `aa97863`;
  `CONFIG_MMC_RO_GUARD{,_DEFAULT,_LOCKED}=y`, `CONFIG_MODULES` unset,
  `CONFIG_MMC_SDHCI_PCI=y`), built `-j2` with pinned clang 23.1.5.
- Adversary SHA-256 `7d9ab4e052d63a9307081bb6df535c1e9badf9bf7d63503d2309a155a6e033d9`;
  ssh-initramfs SHA-256 `d02b1cd00412f28cc597b9ab79a66a2c39d594a9f94359ad7f66a0f4c08667cf`
  (reused input from storage-bringup artifacts, copied — shared tree untouched).
- Backing `emmc.img` SHA-256 **identical pre/post**:
  `690da58981fcb2cce7b1b966fc056665b4362141237d4d0fb6b7e5eaec00d3af`
  (44 MiB read-write backing; the hash differs from the 2026-12-13 run's
  `7fe8326b…` because `mkfs.ext4` output is not bit-reproducible across
  runs — the invariant that matters is pre==post within the run).
- Serial log confirms `mmc_core.ro_guard=0` was rejected
  ("`0` invalid for parameter") yet the guard stayed on, and the virtual
  card enumerated read-only (`mmcblk0 … (ro)`).
- Notably, the serial log contains **zero** `ro_guard blocked` mrq-layer
  warnings: every write attempt was refused by the block/ioctl layers
  first. This is direct evidence for S-09 — the mrq backstop remains
  source-audited, not harness-exercised.

Coverage limits, stated plainly:

- The virtual card ("QEMU!!") is not a Samsung DX68MB: vendor commands, BKOPS,
  cache semantics and CQE behaviour of real firmware are *not* modelled.
  QEMU proves the kernel software gates; device firmware behaviour remains
  `VERIFIED_SOURCE`/spec reasoning.
- The mrq-layer gate cannot be exercised independently from userspace: the
  ioctl entry refuses first, so QEMU validates the ioctl layer for raw
  commands, while the mrq layer rests on source audit (S-09). A QEMU-only
  kernel-internal test (e.g. `CONFIG_MMC_TEST` in a disposable build) is the
  way to close this; it must never ship in a device profile (policy already
  forbids `CONFIG_MMC_TEST`).
- Not covered by the harness: io_uring passthrough, `mmap(MAP_SHARED)` of a
  block fd (needs a write fd first — refused), `BLKSECDISCARDZEROES` variants
  (same discard stack), direct kernel-bio injection (needs a test driver).

If QEMU is unavailable on a future host, the reproducible offline fallback is
the same harness inputs (pinned clang adversary build + `test_emmc_ro_qemu.sh
<Image> <ssh-initramfs.cpio.gz> <adversary> <outdir>` with `QEMU=`/
`QEMU_LD_LIBRARY_PATH=` pointing at a local QEMU 11.1.4) — no host-global
changes required beyond the existing pinned toolchain inputs.

## 6. SDHCI: `mmc1: Reset 0x1 never completed` (integrated run 1)

Single observation: `qa-evidence/integrated/run1-20261214T201007Z` (integrated
image, 2026-12-14). Timeline from `06-snapshot-initial.log`: SDHCI driver
registers at 0.220 s; register dump at **0.378765 s**; "SDHCI controller on
c0c4000.mmc using ADMA 64-bit" at 0.417 s; "new HS400 Enhanced strobe MMC
card" at 0.501 s; `mmcblk1 ... (ro)` at 0.502 s. The M5 `storage-ro` device
run does not record the message — whether it was absent or simply not
captured is `UNKNOWN`. **No timing, voltage or HS400 setting was changed on
the basis of this single sample.**

Code path (`VERIFIED_SOURCE`, 6.12): `sdhci_msm_probe()` →
`sdhci_add_host()` → `__sdhci_add_host()` → `sdhci_init(host, 0)` →
`sdhci_reset_for_all()` → `sdhci_and_cqhci_reset()` → `sdhci_reset(ALL)`:
write `SDHCI_RESET_ALL` (0x1) to SOFTWARE_RESET, poll for self-clear for
100 ms, on timeout print the message + register dump and **return void**.
Probe therefore continues by design; `sdhci_do_reset()` reports success
regardless.

Register dump decode:

| Field | Value | Reading |
|---|---|---|
| SOFTWARE_RESET | bit 0x1 still set | reset never self-cleared within 100 ms |
| Present / Power | `0x01f800f0` / `0x0` | card present; bus power off in host regs |
| Clock | `0x3` | SD clock-enable bit left set pre-probe (pre-kernel state) |
| DDR cfg | `0x80040873` | **equals `DDR_CONFIG_POR_VAL`** in `sdhci-msm.c` — the earlier QA note calling this "bootloader state" is corrected: the value is the POR-named default |
| DLL cfg | `0x6000642c` | `DLL_RST`+`DLL_PDN` set, `DLL_EN/CDR_EN/CK_OUT_EN/CDR_EXT` clear, `CDR_SELEXT=0` → DLL held in reset/power-down, **not** a locked HS400 DLL (`DLL_STS=0`) |
| Caps/Caps_1 | `0x762dc8b2` / `0x808f` | normal for this controller |

MSM-specific context (`VERIFIED_SOURCE`): SDM630's node matches
`qcom,sdhci-msm-v5` (`mci_removed=true`), so the probe's `HC_MODE_EN` /
`FF_CLK_SW_RST_DIS` programming block is skipped. The upstream `sdhc_1` node
has **no `resets` property**, so `sdhci_msm_gcc_reset()` is a no-op — the
mainline driver never BCR-resets the SDCC block, and whatever clock/power
state the bootloader left is what the first RESET_ALL meets. Clocks
(bus/iface/core bulk) are enabled and PM runtime is active before
`sdhci_add_host()`, and the MSM write-wrapper does not wait for a power IRQ
here (`host->pwr==0` pre-power-up), so the RESET_ALL write itself is not
delayed by the 5 s power-IRQ wait.

Hypotheses for the stuck bit, ranked (`UNKNOWN` root cause):

1. `FF_CLK_SW_RST_DIS` left set in the vendor `HC_MODE` register by pre-kernel
   SW (stock/ABL), which mainline never clears on the v5 path — directly
   testable next boot by dumping `HC_MODE` before/after reset. *Candidate.*
2. RESET_ALL issued while the IO bus is still powered down (bus power-up
   happens later, via the pwr_irq machinery in `mmc_power_up`), so the reset
   sequencer does not run to completion on this SDCC revision. *Candidate.*
3. 100 ms poll insufficient at probe-time clocks. *Cannot exclude, unlikely
   to need 100 ms for a soft reset.*

Why probe then succeeds: after the void-returning reset timeout,
`mmc_power_up()` performs the full power sequence (regulators, pinconf,
clock 400 kHz) via the MSM power-IRQ path, sends CMD0, reads EXT_CSD, and
programs timing/DLL from scratch (`msm_dll_config` clears `DLL_RST`/`DLL_PDN`,
writes DDR cfg, polls `DLL_LOCK`) — HS400 ES then works, as the log shows
(+40 ms to controller registration, +123 ms to the card). Severity **INFO**
(S-03): no read-only-safety impact (the guard is compile-time, before any
host activity), but reproducibility is unproven — the next authorized
hardware run of `integrated` should count occurrences and capture `HC_MODE`
plus PWRCTL status before/after, per the runbook in
`docs/integration/HARDWARE_VALIDATION_RUNBOOK.md`. Do not "fix" timeouts,
voltages or HS400 settings from this evidence alone.

## 7. Defect table

| ID | Sev | Finding | Status |
|---|---|---|---|
| S-01 | Medium (defense-in-depth) | CMD44 mrq gate keyed on `arg BIT(30)` — dead/misleading (no software CMD44 in 6.12; hardware CQE below mrq layer). Not reachable in shipped config (ioctl + REQ_OP + DATA_WRITE gates in front). | **Fixed** `aa97863` (unconditional block); static test guards both directions |
| S-02 | Low | CMD6 allowlist at mrq layer skipped when a data phase was attached (`&& !mrq->data`). Primary `__mmc_switch` gate unaffected; no in-tree caller exploited it. | **Fixed** `aa97863` |
| S-03 | Info | `mmc1: Reset 0x1 never completed`, integrated run 1 only, root cause unknown (§6). No RO impact; probe recovers. | Open — needs 1 authorized HW rerun with HC_MODE/PWRCTL capture; no code change justified yet |
| S-04 | High (install gate) | Guard scope ends at this kernel: any other boot image / fastboot flash / EDL write bypasses it, and the bootloader is unlocked. Hand-built images outside kbuild are only procedurally excluded. | Open — procedural gates in `RECOVERY_READINESS.md` §5 |
| S-05 | Low | `MMC_BUS_TEST_W` DATA_WRITE exception trusts JEDEC + device firmware semantics (pattern not stored). | Accepted residual; needed for width selection |
| S-06 | Low | Autonomous device FTL/BKOPS/cache may change physical NAND (logical data preserved). Not host-preventable or auditable. | Accepted residual — forbids absolute-immutability claims |
| S-07 | Low | `CONFIG_DEBUG_FS=y`: root clk/regulator debugfs can perturb controller state (not media). | Accepted for bring-up; revisit for persistent-install userspace |
| S-08 | Info | Flush requests return `BLK_STS_IOERR` under the guard (fail-closed); `sync` on an RO-mounted eMMC filesystem surfaces an error instead of a silent no-op. | Accepted tradeoff |
| S-09 | Medium (evidence) | mrq-layer gate is `VERIFIED_SOURCE` only — userspace QEMU harness cannot reach it (ioctl layer refuses first). | Open — recommend QEMU-only internal test before relying on it beyond shipped config |
| S-10 | Info | `PART_CONFIG` allowlist trusts the kernel-cached register (refreshed at enumeration, updated only by `mmc_blk_part_switch`). Sound today; a future caller that changes the device register behind the cache's back would be refused, not obeyed (fail-closed direction). | No action |

## 8. What must be true before a first permanent installation

Full gate list with evidence requirements: `RECOVERY_READINESS.md` §5.
In short: a scoped-write kernel profile must *replace* this guard (the locked
guard by design makes permanent installation impossible on the same image —
that is correct for bring-up), the installer block backend and hardware
power-loss/restore rehearsals do not exist yet, and full-device restore from
the verified backup remains untested on hardware. Nothing in this audit
authorizes flashing anything.

## 9. Remaining unknowns

- DX68MB firmware response to bus-test writes, autonomous BKOPS policy, and
  cache state inherited from the bootloader (cache_ctrl readback at probe is
  not in the M5 evidence set) — `UNKNOWN`, logical-data impact argued nil.
- Whether the SDHCI reset timeout reproduces, and its root cause (§6).
- Final `.config` default-y symbols beyond the fragment set (audit used
  resolved fragments + `allnoconfig` base; kbuild asserts the enforced
  subset on the real `.config` at build time).
- io_uring passthrough and `mmap` block-device paths under a future config
  that enables them (not in shipped fragments).
