# M2 follow-up — Rebuilt RAM control, SSH and Debian

## Physical fallback: `e90a732` / `maskinit`

The [hardware-proven image](M2-evidence.md#physical-init-and-usb-ncm)
remains the control. Its `Image`, `Image.gz`, DTB, exact embedded initramfs,
kernel config **fragment**, final boot image and original logs are
preserved under `artifacts/analysis/m3/maskinit-e90a732/` with `SHA256SUMS`.
The original expanded `.config` was not retained and is not embedded in
that Image. Do not substitute a rebuilt `.config` as historical evidence.

- Boot SHA-256: `932a95ed089985c5da304315019e846e7f686867a6a738df4fb3abef2765505f`.
- Initramfs SHA-256: `7fd2fc0d5602d17966b600bbe3aff1bd0af9ad0a3bbe0d96fcc0637bf2e4421b`;
  recover it from the verified uncompressed Image at offset `0x4279d0`,
  length `1967987` bytes. The recovered bytes are one gzip stream.
- Repacking the retained `Image.gz` and DTB with the pinned stock
  `boot.img` produces a byte-identical legacy image. This is separate
  from building a new kernel from source.

## Source control (QEMU only)

Use the [verified Linux 6.12 source tarball](M2-ram-bringup.md#2-linux-612-mainline-imagegz--review-dts-v2v4)
(`b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb`).
Apply upstream [363cd2b81cfd](https://github.com/torvalds/linux/commit/363cd2b81cfdf706bbfc9ec78db000c9b1ecc552)
to a fresh tree with `patch -p1`; the GitHub `.patch` input used here has
SHA-256 `5bb1530186df451f7b0007d770aaedbe1a45ec4752e17b960da715d5f42aef40`.
Keep third-party sources and all outputs outside Git.

From `kernel/`, with Clang/LLVM/LLD 23.1.5, Make, flex, bison, `bc`,
gzip and Python 3 available:

```bash
MAKEFLAGS=-j8 bash tools/boot/build_ram_kernel.sh \
  "$PATCHED_LINUX" "$STOCK_BOOT" "$PRESERVED/initramfs.cpio.gz" \
  artifacts/analysis/m3/source-control
```

Two independent output directories (`source-control-b`, `source-control-c`)
produced identical expanded `.config`, `Image`, `Image.gz`, DTB and
boot image. Build SHA-256
`d2d8cb8b763a3be097df24b6e77c1054aafe02e220a68314e79f4057a1b618ba`
is **not** the hardware-proven image. The BSS fix places
`arm64_use_ng_mappings` in `.data`; the source-built DTB has the same
sorted decompilation as the verified DTB, including `<0 114>` on TLMM.
Block storage, MMC, modules and display remain disabled.

QEMU `virt` with `skip_initramfs` printed `konos-ram-probe-v1 pid=1 uid=0`
and reset after 100.44 s. An adjusted board-model run with 1152 MiB of
backing RAM recorded 610 EL0 SVCs and no external aborts in 5 s. Neither
test checks the reader's ABL, its USB controller, or a stock Android return.
The source build has **not** been run on the reader.

## SSH probe

The optional `ssh-probe.config` adds devtmpfs, PTYs and Unix sockets.
The existing NCM setup and HTTP marker remain. Dropbear binds only to
`192.168.249.2:22`, accepts the owner's Ed25519 public key only, and
disables SSH forwarding. Stock storage is disabled. `reboot-android`
requests an immediate reboot, and the original **100 s fallback**
still reboots even if SSH or USB is unavailable.

Use the [locked ARM64 Debian packages](../../tools/boot/ssh-trixie-arm64.lock)
from `https://snapshot.debian.org/archive/debian/20261212T000000Z/`.
The hashes were checked against `main/binary-arm64/Packages.xz` and
Trixie's signed `InRelease`. Verify the hashes before extracting each
`.deb` with `dpkg-deb -x` into the same empty `DEBIAN_INPUTS` directory.
Use a private per-reader build directory under `artifacts/`. Do not
share the resulting images: they contain the private SSH **host** key.
The private **client** key must never be copied into an image.

```bash
umask 077
ssh-keygen -t ed25519 -f "$PRIVATE/client"
dropbearkey -t ed25519 -f "$PRIVATE/host"
dropbearkey -y -f "$PRIVATE/host" | awk '$1=="ssh-ed25519" {print $1,$2}' > "$PRIVATE/host.pub"
python3 tools/boot/build_ssh_initramfs.py \
  "$DEBIAN_INPUTS" "$PRIVATE/client.pub" "$PRIVATE/host" "$PRIVATE/ssh.cpio.gz"
MAKEFLAGS=-j8 bash tools/boot/build_ram_kernel.sh \
  "$PATCHED_LINUX" "$STOCK_BOOT" "$PRIVATE/ssh.cpio.gz" \
  "$PRIVATE/ssh-board" tools/boot/ssh-probe.config
```

For the SSH QEMU test, build in another directory with `ssh-probe.config`
and an additional fragment containing `CONFIG_NETDEVICES=y`,
`CONFIG_NET_CORE=y`, `CONFIG_VIRTIO_MENU=y`, `CONFIG_VIRTIO_MMIO=y`
and `CONFIG_VIRTIO_NET=y`. Run:

```bash
bash tools/boot/test_ssh_qemu.sh "$SSH_VIRT/Image" "$PRIVATE/client" \
  "$PRIVATE/host.pub" 22249 "$PRIVATE/ssh-qemu-test"
```

**QEMU only:** The intended key ran commands and opened a real PTY;
a different key was rejected with public-key as the only advertised
authentication. A 64 KiB file made a round trip via SFTP and compared
byte-for-byte. The SSH reboot command terminated QEMU with a kernel
reset. This uses a loopback host port and a virtio NIC, not USB NCM.

The exact board SSH image separately booted `/init` and rebooted after
101.57 s in generic QEMU without a USB controller. Its masked DTB is
byte-identical to the source control. The adjusted board model recorded
690 EL0 SVCs with no external aborts in 5 s; it does not test the gadget.

### First physical attempt: Fastboot transfer interrupted

**`VERIFIED_DEVICE` (transport only):** On 2026-12-12 at 22:23:21 UTC,
the `5,238,784`-byte SSH image (SHA-256
`73de75b47123d3164079ec6e91994b03335730ff2dd488fb53f8f67f78f8ce16`)
failed with `usb_read failed: No such device` during `Sending 'boot.img'`
after the preflight passed. The reader disconnected and re-enumerated
as Fastboot (`18d1:d00d`) on the same port within one second. There was
no `Booting ... OKAY`, no NCM or HTTP marker, and no SSH connection.
The 170 s observer did not see Android return. A separate `fastboot reboot`
returned OKAY at 22:26:25 UTC; ADB verified stock `Kon_Tiki2 / 1 / 13752`
at 22:26:51 UTC without Power recovery. This was not a Linux watchdog
or SSH-commanded return. The image and private logs remain in `artifacts/`.

**Unknown:** The disconnect does not establish a size limit or a kernel
failure. The hardware-proven control was `4,108,288` bytes. Do not retry
the failed transfer unchanged without a new transport hypothesis. Keep the
same masked DTB and watchdog for the next QEMU-checked candidate.

### Smaller SSH image and physical result

`ssh-board-xz` changes the embedded archive encoding but not its unpacked
bytes, DTB, or 100 s watchdog. Recompress the original SSH CPIO with XZ
Utils 5.8.5:

```bash
gzip -dc initramfs.cpio.gz |
  xz -T1 --check=crc32 --arm64 --lzma2=preset=9e,dict=8MiB,pb=2,lp=2,lc=2 -c \
  > initramfs.cpio.xz
```

In a new build directory copy the SSH `.config`, set `RD_XZ=y` and
`INITRAMFS_SOURCE="initramfs.cpio.xz"`, and run `olddefconfig Image`
with the same build metadata and toolchain. Pack the resulting kernel
with the original outer gzip and the unchanged board DTB. The packed
image is `4,153,344` bytes, SHA-256
`47cd24feb0c5520eeff1d1580fa0b4ba3d51c913fb14ce029749ac63276d8736`.
The unpacked archive compared byte-for-byte; generic QEMU reached `/init`
and reset via the watchdog, and the adjusted board model reached EL0
without external aborts.

**`VERIFIED_DEVICE`:** On 2026-12-12 at 22:43:34 UTC both Fastboot
stages returned OKAY. USB NCM appeared at +2.52 s and HTTP confirmed
Linux 6.12 PID 1. SSH with the pinned host key and owner key ran
commands as UID 0 on AArch64, opened `/dev/pts/0`, and transferred
65,536 bytes in each SFTP direction with a byte-identical result.
SSH printed `konos-reboot-requested`; NCM disappeared at +8.54 s,
well before the 100 s watchdog. ADB verified stock
`Kon_Tiki2 / 1 / 13752` at +33.76 s without Power recovery.
The host SSH script returned 1 at its final exit-status assertion;
the raw SSH exit code was not logged. The reset evidence is the request
marker, prompt USB disconnect and verified ADB return, not an SSH exit
code alone. The transfer succeeded for this smaller image; the original
disconnect's cause and any exact Fastboot size limit remain unknown.

### Three-minute SSH attempt and watchdog recovery

`ssh-board-xz-300` changes only the watchdog delay in the unpacked
initramfs from 100 s to 300 s. Its kernel config and DTB are unchanged.
The packed SHA-256 is
`bcace22140bf6284b8308beaffa29173a267d13c6bb233f100d32931e4f0edc6`.
QEMU reached `/init` and reset after 300 s.

**`VERIFIED_DEVICE`:** The reader ran this image at 22:55:40 UTC on
2026-12-12. Host-key-pinned SSH rejected an unauthorized key; commands,
PTY and bidirectional SFTP still passed. The kernel reported eight
online CPUs and `2757296 kB` total RAM. A single SSH connection printed
guest uptime at 4.32 s and 34.33 s, then timed out before the next
sample. The reboot command was not sent. USB NCM remained enumerated
until +302.35 s and the watchdog restored stock ADB at +327.52 s.

**`INFERRED`:** On the host, NetworkManager started DHCP on the same
NCM interface and reported `ip-config-unavailable` after 45 s, between
the last reply and the missing sample. This makes host address loss the
leading hypothesis; address presence was not recorded at that instant.
Do not treat this as a proven Linux or USB stall. Keep the watchdog and
repeat the stability test only after isolating host interface management.

### Sustained SSH after isolating host NetworkManager

**`VERIFIED_DEVICE`:** At 23:05:05 UTC on 2026-12-12, the byte-identical
`ssh-board-xz-300` image booted again with the NCM interface temporarily
unmanaged on the host. NetworkManager reported the explicit transition
to unmanaged and canceled DHCP. Commands, wrong-key rejection, PTY
and byte-identical SFTP passed. One SSH connection delivered all seven
uptime samples over 180.02 s. After `konos-reboot-requested`, USB NCM
disappeared at +188.34 s and stock ADB was verified at +212.60 s,
before the 300 s watchdog. The reboot SSH client timed out (124) after
the link went away; the USB transition and stock ADB confirmed return.
The unchanged image and successful controlled repeat support a host
network-management explanation for the earlier SSH timeout; neither
run measured exactly when the static address was removed in the failure.
No on-device Debian, CPU-frequency or 30-minute test has passed yet.

### Hardware checklist

Use the [hardware safety checklist](M2-handoff.md)
and a fresh observer for 170 s. The host needs privileges to keep
`192.168.249.1/30` on the single `cdc_ncm` interface belonging to the
verified reader port for the SSH session. Before entering Fastboot,
start `sudo bash tools/boot/watch_ncm_ssh.sh READER_USB_PORT` and wait
for `READY`. It checks for overlapping routes, temporarily excludes
only that interface from NetworkManager when running, and holds the
address until disconnect or the observer's 600 s deadline. It clears
its runtime NetworkManager override if the same interface is still
present at exit and reports if the address disappears early. The
historical HTTP watcher exits and cleans up when it receives a response;
it does not hold the link for SSH.

```bash
awk '{print "192.168.249.2",$1,$2}' "$PRIVATE/host.pub" > "$PRIVATE/known_hosts"
ssh -F /dev/null -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes \
  -o UserKnownHostsFile="$PRIVATE/known_hosts" -b 192.168.249.1 \
  -i "$PRIVATE/client" root@192.168.249.2
```

Verify `uname -a`, PID 1, PTY and both SFTP directions using the same
host-key pin. Run `reboot-android` and verify stock Android separately
via ADB. Do not remove the watchdog or try a narrower GPIO mask before
a stable physical session and a verified commanded return.

## Debian 13 ARM64 RAM test

`build_trixie_rootfs.sh` uses `mmdebstrap --variant=minbase` with a
timestamped, signed Debian snapshot and an explicit set of additional
packages. It needs a Debian host capable of executing ARM64 code
(native or an isolated build namespace with QEMU user emulation).
It emits a tar archive, not a disk or partition image.

```bash
bash tools/boot/build_trixie_rootfs.sh "$PRIVATE/trixie-arm64.tar"
printf '' | cpio -o -H newc --quiet | gzip -n > "$PRIVATE/empty.cpio.gz"
MAKEFLAGS=-j8 bash tools/boot/build_ram_kernel.sh \
  "$PATCHED_LINUX" "$STOCK_BOOT" "$PRIVATE/empty.cpio.gz" \
  "$PRIVATE/trixie-virt" tools/boot/trixie-ram.config
bash tools/boot/test_trixie_qemu.sh "$PRIVATE/trixie-virt/Image" \
  "$PRIVATE/trixie-arm64.tar" "$PRIVATE/trixie-qemu-test"
```

The local ARM64 tar (193 MiB, SHA-256
`166136efeab47af15d46ad87ce8a98b557f1f34a33015a2d2264a4459a9380b1`)
was built with `mmdebstrap` 1.5.7 from the pinned Trixie snapshot.
Its package database records glibc `2.41-12+deb13u5`, systemd and udev
`257.13-1~deb13u1`, and iproute2 `6.15.0-1`.

The first QEMU run reached systemd as PID 1; journald and udev failed
because `/proc/sys/kernel/hostname` and `domainname` were unavailable,
and file locking returned `ENOSYS`. The revised kernel profile enables
`CONFIG_PROC_SYSCTL` (which selects the internal `CONFIG_SYSCTL`),
file locking and the UTS namespace. The QEMU serial getty is masked
for this test so it cannot block on an unrelated device unit.

**QEMU only:** The revised profile passed the smoke test: Trixie with
systemd as PID 1 and glibc `2.41`, procfs, sysfs, devtmpfs, cgroup v2 with
the memory controller, active udev after settling, and all four virtual
CPUs online. The log shows `763964 kB` total and `503000 kB` available
memory and a commanded reset. The smoke check found no failed units; an
`autofs4` warning remains (`CONFIG_AUTOFS_FS` is disabled). The original
host check missed the success marker because the console prefixed it
with `sh[PID]:`; the corrected check passed on a new run.

The test uses an external initramfs **only in QEMU**. The stock ABL
passes `skip_initramfs`; this result does not authorize loading an
external Debian rootfs on the reader. A reader-specific handoff and
its load bounds still need verification. No 30-minute stability or
CPU-frequency measurements on hardware have been made.

### QEMU-only tmpfs `switch_root` handoff

The earlier private handoff archives were malformed: an XZ CPIO was
rejected because this kernel has no XZ initramfs decoder, and a gzip CPIO
followed by raw `newc` data failed with `invalid magic`. Keep the whole
initramfs as one gzip stream around one `newc` archive.

`tools/boot/test_trixie_switchroot_qemu.sh` builds that archive from the
pinned Debian tar, the hash-pinned BusyBox extracted from the private SSH
initramfs, and the smoke files. It verifies the rootfs digest, mounts a
384 MiB tmpfs, extracts Debian there, mounts proc/sys/dev in the initramfs,
and uses BusyBox `switch_root` to start Debian systemd as PID 1. Its
positive test checks glibc, procfs/sysfs/devtmpfs, cgroup2 memory, udev,
four CPUs, memory, journals, failed units and reset; a second boot uses a
deliberately wrong digest and verifies rejection and reset before handoff.
Only the pinned BusyBox is copied from the SSH archive; its SSH host key is
not included in this test initramfs.

```bash
bash tools/boot/test_trixie_switchroot_qemu.sh \
  "$PRIVATE/trixie-virt/Image" "$PRIVATE/trixie-arm64.tar" \
  "$PRIVATE/ssh.cpio.gz" "$PRIVATE/trixie-switchroot-qemu"
```

**QEMU only:** With QEMU 11.1.4, Linux 6.12, four virtual CPUs and 768 MiB,
the handoff passed. Debian systemd 257.13 was PID 1, glibc reported `2.41`,
udev was active, and `MemTotal`/`MemAvailable` were `763964`/`499696 kB`.
The wrong-hash run printed `rootfs.tar.gz: FAILED`, emitted the rejection
marker, and reset without starting systemd. Two independent builds produced
the same initramfs SHA-256:
`cb774edd76d65c125dd0ff6a36582361d47f60414847fe73dcc1b4f790b9ef3d`.
For this ad-hoc `trixie-virt` build, the fresh kernel is
`arch/arm64/boot/Image` (`44346c4b...`); the top-level `Image`
(`c0e05dc2...`) is stale and predates the proc-sysctl, file-locking and
UTS-namespace config fixes. The normal `build_ram_kernel.sh` output copies
its freshly built image to the top level.

This proves only the QEMU handoff and integrity guard. Debian has not
booted on the reader; NCM delivery, post-switch SSH, physical memory
headroom, CPU frequencies and 30-minute stability remain unverified.
