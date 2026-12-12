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
