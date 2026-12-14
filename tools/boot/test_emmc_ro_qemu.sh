#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# QEMU virt test with virtual PCI SDHCI + eMMC (boot0, boot1, RPMB, GPT + dirty ext4).
# Mounts the backing image READ-WRITE in QEMU so any write/replay leak changes its SHA-256.
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC

if [[ $# != 4 ]]; then
    echo "Usage: $0 QEMU_IMAGE SSH_INITRAMFS_CPIO_GZ ADVERSARY_BIN NEW_OUTPUT_DIR" >&2
    exit 2
fi

image=$(realpath -e "$1")
ssh_initramfs=$(realpath -e "$2")
adv_bin=$(realpath -e "$3")
qemu_bin=${QEMU:-/home/pestix/code/KonOS/artifacts/analysis/m2/qemu-local/usr/bin/qemu-system-aarch64}
qemu_lib=${QEMU_LD_LIBRARY_PATH:-/home/pestix/code/KonOS/artifacts/analysis/m2/qemu-local/usr/lib}

mkdir "$4"
cd "$4"

# 1. Build virtual eMMC backing file:
#    4 MiB boot0 + 4 MiB boot1 + 4 MiB RPMB + 32 MiB User Area = 44 MiB
python3 - <<'PY'
import os, struct, subprocess, tempfile, zlib

boot_sz = 4 * 1024 * 1024
rpmb_sz = 4 * 1024 * 1024
user_sz = 32 * 1024 * 1024
user_sectors = user_sz // 512

# Build dirty ext4 filesystem for partition 1 (LBA 2048 .. user_sectors - 34)
p1_start = 2048
p1_end = user_sectors - 34
p1_sectors = p1_end - p1_start + 1
p1_bytes = p1_sectors * 512

with tempfile.TemporaryDirectory() as td:
    root_dir = os.path.join(td, "fsroot")
    os.makedirs(root_dir)
    with open(os.path.join(root_dir, "marker.txt"), "w") as f:
        f.write("kontiki-ro-test\n")
    p1_img = os.path.join(td, "p1.ext4")
    with open(p1_img, "wb") as f:
        f.truncate(p1_bytes)
    subprocess.run(
        ["mkfs.ext4", "-q", "-F", "-b", "4096", "-O", "has_journal,^metadata_csum", "-d", root_dir, p1_img],
        check=True,
    )
    # Mark s_feature_incompat |= EXT4_FEATURE_INCOMPAT_RECOVER (0x0004) to force
    # journal recovery check on mount (without noload).
    with open(p1_img, "r+b") as f:
        f.seek(1024 + 0x60)
        incompat = struct.unpack("<I", f.read(4))[0]
        incompat |= 0x0004
        f.seek(1024 + 0x60)
        f.write(struct.pack("<I", incompat))
        p1_data = f.read()
    with open(p1_img, "rb") as f:
        p1_data = f.read()

# Build GPT for user area
entries = bytearray(128 * 128)
# Linux filesystem GUID: 0FC63DAF-8483-4772-8E79-3D69D8477DE4
ptype = bytes.fromhex("af3dc60f838472478e793d69d8477de4")
puniq = bytes(range(1, 17))
entries[0:16] = ptype
entries[16:32] = puniq
struct.pack_into("<QQQ", entries, 32, p1_start, p1_end, 0)
name_u16 = "kontiki_ro".encode("utf-16le")
entries[56:56 + len(name_u16)] = name_u16
ent_crc = zlib.crc32(entries) & 0xffffffff

def make_hdr(cur, bak, ent_lba):
    h = bytearray(92)
    h[0:8] = b"EFI PART"
    struct.pack_into("<IIII", h, 8, 0x00010000, 92, 0, 0)
    struct.pack_into("<QQQQ", h, 24, cur, bak, 34, user_sectors - 34)
    h[56:72] = bytes(range(16, 32))
    struct.pack_into("<QIII", h, 72, ent_lba, 128, 128, ent_crc)
    crc = zlib.crc32(h) & 0xffffffff
    struct.pack_into("<I", h, 16, crc)
    return bytes(h)

pmbr = bytearray(512)
pmbr[446 + 4] = 0xEE
struct.pack_into("<II", pmbr, 446 + 8, 1, user_sectors - 1)
pmbr[510] = 0x55
pmbr[511] = 0xAA

user = bytearray(user_sz)
user[0:512] = pmbr
user[512:512 + 92] = make_hdr(1, user_sectors - 1, 2)
user[1024:1024 + len(entries)] = entries
user[p1_start * 512 : p1_start * 512 + len(p1_data)] = p1_data
bak_ent_off = (user_sectors - 33) * 512
user[bak_ent_off : bak_ent_off + len(entries)] = entries
bak_hdr_off = (user_sectors - 1) * 512
user[bak_hdr_off : bak_hdr_off + 92] = make_hdr(user_sectors - 1, 1, user_sectors - 33)

with open("emmc.img", "wb") as f:
    f.write(b"\x00" * (boot_sz * 2 + rpmb_sz))
    f.write(user)
PY

pre_sha=$(sha256sum emmc.img | awk '{print $1}')
echo "Pre-QEMU emmc.img SHA-256: $pre_sha"

# 2. Build initramfs with busybox + emmc_ro_adversary
mkdir -p root/bin root/dev root/proc root/sys
gzip -dc "$ssh_initramfs" | cpio -D root --extract --quiet bin/busybox
cp "$adv_bin" root/bin/emmc_ro_adversary
chmod 0755 root/bin/busybox root/bin/emmc_ro_adversary

cat > root/init <<'EOF'
#!/bin/busybox sh
set -eu
bb=/bin/busybox
trap '"$bb" reboot -nf' EXIT
"$bb" mount -t devtmpfs devtmpfs /dev || true
"$bb" mount -t proc -o nosuid,nodev,noexec proc /proc
"$bb" mount -t sysfs -o nosuid,nodev,noexec sysfs /sys

i=0
while [ ! -b /dev/mmcblk0p1 ] && [ "$i" -lt 40 ]; do
    "$bb" sleep 0.1
    i=$((i + 1))
done

if [ ! -b /dev/mmcblk0p1 ] || [ ! -b /dev/mmcblk0boot0 ] || [ ! -c /dev/mmcblk0rpmb ]; then
    echo "FAIL: missing mmcblk device nodes" > /dev/console
    ls -la /dev/mmc* > /dev/console 2>&1 || true
    exit 1
fi

/bin/emmc_ro_adversary > /dev/console 2>&1
"$bb" dmesg | grep -E "ro_guard|mmcblk0|noload" > /dev/console || true
echo "konos-qemu-emmc-test-complete" > /dev/console
EOF
chmod 0755 root/init
(cd root && find . | cpio -o -H newc --owner=0:0 --quiet | gzip -n > ../initramfs.cpio.gz)

# 3. Boot QEMU with RW drive and explicit cmdline attempt mmc_core.ro_guard=0
#    (must remain locked ON by CONFIG_MMC_RO_GUARD_LOCKED=y!)
rc=0
LD_LIBRARY_PATH="$qemu_lib" timeout -k 2s 60s "$qemu_bin" \
    -machine virt,gic-version=3 -cpu cortex-a53 -smp 2 -m 512M \
    -nodefaults -display none -monitor none -nic none -no-reboot \
    -drive id=emmc0,if=none,format=raw,file=emmc.img \
    -device sdhci-pci -device emmc,drive=emmc0,boot-partition-size=4194304,rpmb-partition-size=4194304 \
    -kernel "$image" -initrd initramfs.cpio.gz -serial file:serial.log \
    -append 'console=ttyAMA0 rdinit=/init mmc_core.ro_guard=0 panic=5' \
    > qemu.log 2>&1 || rc=$?

tr -d '\r' < serial.log > serial.txt
if (( rc != 0 )); then
    cat qemu.log >&2
    tail -60 serial.txt >&2
    exit "$rc"
fi

post_sha=$(sha256sum emmc.img | awk '{print $1}')
echo "Post-QEMU emmc.img SHA-256: $post_sha"

grep -Fxq "konos-emmc-ro-guard-verified" serial.txt
grep -Fxq "konos-qemu-emmc-test-complete" serial.txt
test "$pre_sha" = "$post_sha"
echo "PASS: Backing eMMC image SHA-256 unchanged across all adversarial QEMU tests ($post_sha)"
