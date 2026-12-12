#!/usr/bin/env bash
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

# Build only; this script never contacts the reader.
set -euo pipefail
umask 077
export LC_ALL=C TZ=UTC

if [[ $# < 4 ]]; then
    echo "Usage: $0 PATCHED_LINUX_6_12 STOCK_BOOT INITRAMFS.cpio.gz NEW_OUTPUT_DIR [CONFIG_FRAGMENT ...]" >&2
    exit 2
fi

tools=$(dirname "$(realpath "$0")")
linux=$(realpath -e "$1")
stock=$(realpath -e "$2")
ramfs=$(realpath -e "$3")
grep -Fxq 'bool arm64_use_ng_mappings __read_mostly = false;' "$linux/arch/arm64/kernel/cpufeature.c" ||
    { echo 'Missing arm64 early BSS fix (363cd2b81cfd)' >&2; exit 1; }
gzip -t "$ramfs"
mkdir "$4"
out=$(realpath -e "$4")
cp "$ramfs" "$out/initramfs.cpio.gz"

export KBUILD_BUILD_TIMESTAMP='Sun Nov 17 00:00:00 UTC 2024'
export KBUILD_BUILD_USER=kontikios KBUILD_BUILD_HOST=ram-build KBUILD_BUILD_VERSION=1
make_args=(-C "$linux" O="$out" ARCH=arm64 LLVM=1)
[[ $(make -s "${make_args[@]}" kernelversion) == 6.12.0 ]]
{ cat -- "$tools/mainline-probe.config" "${@:5}"; printf '\n%s\n' 'CONFIG_INITRAMFS_SOURCE="initramfs.cpio.gz"'; } > "$out/fragment"
make "${make_args[@]}" KCONFIG_ALLCONFIG="$out/fragment" allnoconfig
for option in BLOCK MMC MODULES DRM FB; do
    ! grep -Eq "^CONFIG_$option=[ym]$" "$out/.config" || exit 1
done
grep -Fxq 'CONFIG_INITRAMFS_SOURCE="initramfs.cpio.gz"' "$out/.config"
make "${make_args[@]}" Image scripts_dtc
cp "$out/arch/arm64/boot/Image" "$out/Image"
gzip -n -9 -c "$out/Image" > "$out/Image.gz"
clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
    -I"$linux/arch/arm64/boot/dts/qcom" -I"$linux/include" \
    "$tools/sdm636-onyx-kontiki2-review.dts" |
    "$out/scripts/dtc/dtc" -I dts -O dtb -o "$out/board.dtb" -
python3 "$tools/build_mainline_boot.py" "$stock" "$out/Image.gz" "$out/board.dtb" "$out/boot"
(cd "$out"; sha256sum .config initramfs.cpio.gz Image Image.gz board.dtb boot/konos-mainline-probe.img > SHA256SUMS)
