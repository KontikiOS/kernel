# M5 — eMMC Read-Only Bring-Up (`CONFIG_MMC_RO_GUARD`)

Linux 6.12 RAM-only eMMC enumeration and integrity verification for the ONYX BOOX
Kon-Tiki 2 (`SDM636`, Samsung `DX68MB`).

## Pre-Boot Safety Review (`VERIFIED_SOURCE`)

- **Fail-closed kernel guard (`0001-mmc-add-fail-closed-read-only-guard.patch`):**
  - `CONFIG_MMC_RO_GUARD=y`, `CONFIG_MMC_RO_GUARD_DEFAULT=y`, and
    `CONFIG_MMC_RO_GUARD_LOCKED=y` lock `mmc_ro_guard_active()` to `true` at
    compile time.
  - `ro_guard` uses `module_param_cb(..., &param_ops_bool_enable_only, ..., 0444)`
    so `mmc_core.ro_guard=0` on the kernel command line is rejected and sysfs
    cannot disable it.
  - `CONFIG_MODULES`, `CONFIG_MMC_CRYPTO`, `CONFIG_MMC_TEST`, `CONFIG_DRM`, and
    `CONFIG_FB` are disabled; `supports-cqe` is omitted in
    [`sdm636-onyx-kontiki2-emmc-ro.dts`](../../tools/boot/sdm636-onyx-kontiki2-emmc-ro.dts).
- **Zero userspace storage touch (`ssh-initramfs.cpio.gz`):**
  - Uses the minimal BusyBox + Dropbear initramfs (`ram-init.sh`, `start-ssh.sh`,
    100 s watchdog) with no `systemd`, no `udev`, no `fsck`, no
    `systemd-gpt-auto-generator`, and no `/etc/fstab`.
- **QEMU adversarial gate (`VERIFIED_SOURCE`):**
  - `tools/boot/test_emmc_ro_qemu.sh` verified bit-exact backing image SHA-256
    preservation across `mmc_core.ro_guard=0`, write opens, `BLKROSET(0)`,
    `force_ro=0`, `BLKDISCARD`/`BLKSECDISCARD`/`BLKZEROOUT`, `MMC_IOC_CMD`,
    RPMB, and dirty `ext4` mount attempts.

## Isolated RAM Boot Image

Built from `artifacts/analysis/emmc-ro-compile/src` (`ARCH=arm64 LLVM=1`,
`mainline-probe.config` + `trixie-ram.config` + `emmc-ro.config` +
`CONFIG_DEBUG_FS=y`, `ssh-initramfs.cpio.gz`, `sdm636-onyx-kontiki2-emmc-ro.dts`):

- `Image` SHA-256: `84869baa816a95a0d711631bd17cde2446d1525aada169b4ac26920b94ada69f`
- `board.dtb` SHA-256: `2e964655759b61ff46e8d15836252f102b6eed99bd60aea4811589c478247bf`
- `konos-mainline-probe.img` SHA-256: `7d9a7f24e65687bbc2cb015c8adce7eb8114ef660733fcafae24952dff8cbef2`

## Hardware Verification (`VERIFIED_DEVICE`, 2026-12-14)

No physical write, erase, or bypass attempts were executed on the device.

- **Guard & controller state:**
  - `ro_guard=Y`, `mmcblk1_ro=1`, `mmcblk1_force_ro=0`, `mmcblk1_discard_max_bytes=0`,
    `boot0_ro=1` (`8192` sectors), `boot1_ro=1` (`8192` sectors).
  - `mmc1` (`c0c4000.mmc`): `mmc HS400 enhanced strobe`, `192000000 Hz` actual
    clock (`200000000 Hz` requested), 8-bit bus, `vmmc = 2944 mV` (`pm660l_l4`),
    `vqmmc = 1800 mV` (`pm660_l8`).
- **Device identity (`mmc1:0001`):**
  - `manfid=0x000015` (Samsung), `oemid=0x0100`, `name=DX68MB`, `hwrev=0x0`,
    `fwrev=0x0900000000000000`, `date=12/2020`, `serial=0x<device-serial-redacted>`.
  - `cid=150100445836384d4209XXXXXXXXc700`
  - `csd=d02701320f5903fff6dbffef8e404000`
  - `EXT_CSD` sysfs fields: `rev=0x8` (eMMC 5.1), `pre_eol_info=0x01`,
    `life_time=0x01 0x01`, `raw_rpmb_size_mult=0x20` (4 MiB), `rel_sectors=0x1`,
    `cmdq_en=0`. (Raw 512-byte debugfs `ext_csd` file was absent/empty.)
  - Total size: `61071360` × 512 B sectors (`31,268,536,320` B).
- **GPT & 48-partition layout:**
  - All 48 partitions (`mmcblk1p1..p48`) enumerated with `ro=1` and exact start
    LBA / sector sizes matching the EDL backup / `rawprogram0.xml` layout.
- **Byte-exact SHA-256 cross-check vs. EDL backup:**
  - `gpt_main0` (`LBA 0..33`): `00a06830aa619458c164d634a89b2746f9a0d00b8a3cb5c2e87026d1c1c65478` (exact match)
  - `gpt_backup` (`LBA 61071327..61071359`): `070991372b3e81311e7296e0cb8c65e5a27b00a3dbee96a5f7946601ecc14e09` (exact match)
  - `mmcblk1boot0` (4 MiB): `bb9f8df61474d25e71fa00722318cd387396ca1736605e1248821cc0de3d3af8` (all zero, exact match)
  - `mmcblk1boot1` (4 MiB): `bb9f8df61474d25e71fa00722318cd387396ca1736605e1248821cc0de3d3af8` (all zero, exact match)
  - `boot` prefix (`mmcblk1p8[:12973352]`): `bfb6f6e53c33ca32d488510dde49cc7be3fd5b6cf6bb78e3ededebf21782c1be` (exact match)
  - `recovery` prefix (`mmcblk1p9[:19252524]`): `151fbe43ba6c95f41c4d276704a692a8c778b91ced547d82840b7178945301bf` (exact match)
  - `vbmeta` (`mmcblk1p46`, 64 KiB): `de2f256064a0af797747c2b97505dc0b9f3df0de4f489eac731c23ae9ca9cc31` (all zero, exact match)
  - `rawdump` (`mmcblk1p45`, 128 MiB): `254bcc3fc4f27172636df4bf32de9f107f620d559b20d760197e452b97453917` (exact match)
- **Read-only `ext4` mount verification:**
  - `mount -t ext4 -o ro,noload /dev/mmcblk1p10 /tmp/mnt_sys` mounted as
    `ro,relatime,norecovery` (`ro.build.display.id=2024-10-30_09-16_3.3.2-mc_a370d79c6`,
    `ro.build.version.incremental=13752`) and unmounted cleanly.
  - `mount -t ext4 -o ro,noload /dev/mmcblk1p11 /tmp/mnt_vnd` mounted and read
    `ro.product.vendor.model=Kon_Tiki2`, unmounted cleanly.
- **Clean recovery to stock Android:**
  - 100 s watchdog rebooted cleanly back to stock Android (`Kon_Tiki2`,
    `sys.boot_completed=1`, `13752`), USB quirks cleared.
