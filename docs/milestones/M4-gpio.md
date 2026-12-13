# M4 — Kon-Tiki 2 TLMM

## Reproduce or recover r5

The [30-minute device control](M2-ssh-debian.md#trixie-r5-keep-tmpfiles-cleanup-on-a-blockless-kernel)
is `73aae16`. `gpio-bringup` starts from `3da17d0`, which adds only the
host watcher/helper and its instructions. Keep the fully masked review
DTS as the recovery control. The [single-line boot](M2-evidence.md#gpio105-only-ram-probe)
is **not** the recovery image.

On the build host `artifacts/analysis/m4/r5` is a private, read-only
copy independent of the M3 build directories. **Never publish it**:
it includes SSH keys. For rollback, no compilation or persistent restore
is needed. Return to Android, verify stock ADB, then use the original
`trixie-device-ram-r5-xz/boot/konos-mainline-probe.img` only under the
usual RAM-boot approval and USB checks. Pair it with `rootfs.tar.gz`
and `rootfs.sha256` from `trixie-device-initramfs-r5` and the matching
SSH identities. Do not mix a fresh key pair with a preserved image.

```bash
set -euo pipefail
umask 077
B=$PWD/artifacts/analysis/m4/r5
R=$B/trixie-device-ram-r5-xz
I=$B/trixie-device-initramfs-r5
(cd "$B"; sha256sum -c SHA256SUMS)
(cd "$R"; sha256sum -c SHA256SUMS)
(cd "$I"; sha256sum -c rootfs.sha256)
echo "98d9deb51e6a505decfb03986a13f57f1d339f2b64bc2c6de7c98deb6e1e6507  $R/boot/konos-mainline-probe.img" | sha256sum -c -
```

For a clean local rebuild use the [patched Linux and toolchain](M2-ssh-debian.md#source-control-qemu-only),
[SSH inputs](M2-ssh-debian.md#ssh-probe) and [Trixie handoff](M2-ssh-debian.md#qemu-only-ssh-delivery-and-post-switch-access).
Use fresh private output directories. `BUILD_ONLY=1` needs an existing
Image path but does not embed it. The geometry input is the builder's
pinned OTA `boot.img`, not the separate factory backup used for analysis.

```bash
W=$PWD/artifacts/analysis/m4
PATCHED_LINUX=$PWD/artifacts/analysis/m3/inputs/linux-6.12
LLVM=$PWD/artifacts/analysis/m3/inputs/llvm/usr
export PATH="$LLVM/bin:$PATH" LD_LIBRARY_PATH="$LLVM/lib"
BUILD_ONLY=1 FALLBACK_SECONDS=2400 WATCHDOG_SECONDS=300 \
  bash tools/boot/test_trixie_ssh_qemu.sh "$R/Image" "$B/trixie-arm64.tar" \
  "$B/ssh-initramfs.cpio.gz" "$B/ssh-keys/client" "$B/ssh-keys/host.pub" \
  2250 "$W/r5-stage"
cmp "$I/rootfs.tar.gz" "$W/r5-stage/rootfs.tar.gz"
cmp "$I/ssh-root.cpio.gz" "$W/r5-stage/ssh-root.cpio.gz"
gzip -dc "$W/r5-stage/ssh-root.cpio.gz" |
  xz -T1 --check=crc32 --arm64 --lzma2=preset=9e,dict=8MiB,pb=2,lp=2,lc=2 -c \
  > "$W/r5-stage/initramfs.cpio.xz"
cmp "$R/initramfs.cpio.xz" "$W/r5-stage/initramfs.cpio.xz"
MAKEFLAGS=-j8 bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" \
  "$B/stock-geometry.img" "$W/r5-stage/initramfs.cpio.xz" \
  "$W/r5-control" tools/boot/trixie-ram.config
cmp "$R/SHA256SUMS" "$W/r5-control/SHA256SUMS"
```

**`VERIFIED_SOURCE` (offline rebuild):** the Debian payload and both
initramfs archives matched byte for byte. All six r5 manifest entries
matched, including the 4,689,920-byte boot image. This was not another
device boot. XZ must be enabled **after** `allnoconfig`: enabling
only `RD_XZ` in that fragment left the ARM64 BCJ decoder disabled.
The builder checks that the actual included bytes match the input.
