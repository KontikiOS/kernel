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

## What registration reads

**`VERIFIED_SOURCE` (offline):** the 4.4.194 factory `msm_gpio_template`
has no `get_direction` callback. Its `gpiochip_add` descriptor loop
tests for `direction_input` (`gpiochip_add+0x18c`), not the direction
of each pin. Thus Android booting without a reserved range is not
evidence that the entire register space is readable.

In Linux 6.12, `gpiochip_add_data_with_key()` initializes the valid
mask, then calls `get_direction` for every valid offset in order
(`drivers/gpio/gpiolib.c:1014–1028`). The Qualcomm callback reads
**CTL**, not the pin level. These are offsets from `_text` in the
uncompressed **r5** Image, not the earlier diagnostic or Hall build:

| Callback | `ldr w9, [x9]` | Register | Meaning |
|---|---:|---|---|
| `msm_gpio_get_direction` | `+0x230e50` | CTL | OE bit 9 |
| `msm_gpio_get` | `+0x2310f0` | CTL + 4 | input bit 0 |

**`VERIFIED_DEVICE` (prior M2 only):** [substituting zero for the
direction load](M2-evidence.md#gpio-direction-reads) and separately
masking all offsets each restored a return to Android. The single-line
mask later permitted SSH. **`INFERRED`:** the registration read or use
of its result is implicated. **`UNKNOWN`:** no fault PC, fault address
or last successful GPIO was captured on the failed boot. Neither USB
`05c6:900e` nor those controls prove a TrustZone denial. Never ship
the fake direction result or retry the unmasked image.

## Offline TLMM map

**`VERIFIED_SOURCE`:** run from `kernel/` with the inputs above. The
tool checks all three input hashes before using factory-specific offsets.
Use the uncompressed factory Image, not the signed boot partition.

```bash
S=../hw-discovery/artifacts/analysis
"$W/r5-control/scripts/dtc/dtc" -q -I dtb -O dts \
  "$S/konos-boot-dtbs/dtb-01.dtb" > "$W/factory.dts"
python3 tools/boot/tlmm_map.py "$S/konos-stock-kernel.Image" "$W/factory.dts" \
  "$PATCHED_LINUX/drivers/pinctrl/qcom/pinctrl-sdm660.c" > "$W/tlmm.tsv"
```

Stock uses a single resource at `0x03000000`. Linux uses named resources:
SOUTH `0x03100000` (69 pins), CENTER `0x03500000` (12), NORTH
`0x03900000` (33). CTL is the tile base plus **global GPIO number**
times `0x1000`. All 114 factory groups agree on CTL, IO, IRQ config,
status and target (`+0,+4,+8,+12,+8`). The ten mux slots differ only
on 13, 40, 41, 43, 44, 52, 58 and 62: factory-only DP, CCI, USB PHY
or MDP functions. Selector zero is GPIO throughout. The scan finds
references for 76 offsets, including sleep states and disabled devices.
Neither a reference nor its absence establishes runtime ownership.

Both compiled v6.12 comparison DTBs, `sdm636-sony-xperia-ganges-mermaid`
(via Kirin and Nile) and `sdm660-xiaomi-lavender`, reserve `<8 4>`.
On BOOX, 8–11 are NORTH (`0x03908000` through `0x0390b000`), with
BLSP SPI3 and, on 10–11, I²C3. Stock disables both bus nodes at
`c177000` but `fingerprint` is `okay` and references GPIO10 as CS.
Treat this as a lead, **not** permission to expose the other 110 pins.
Keep display, frontlight and supply pins 35, 40, 42, 43, 45, 52, 55,
76, 93 and 106 out of this experiment (`hw-discovery` commit `7a301ab`,
`docs/display/GPIO_MAP.md`). No bulk reads, mux sweeps or rail changes.

## Hall evidence before measurement

**`VERIFIED_SOURCE`:** GPIO105 is SOUTH: CTL `0x03169000`, IO
`0x03169004`, IRQ config/target `0x03169008`, status `0x0316900c`.
Both factory pin states select GPIO, pull-up and 2 mA. The Hall supply
`pm660l_bob` also feeds the USB PHY L7 regulator; leave it alone.

The symbolized factory Image shows `onyx_hall_probe` requesting flags
`0x83` (both edges plus shared). `onyx_hall_irq` cancels delayed work
and queues it with `x3 = 0x78` at `onyx_hall_irq+0x88`. The embedded
configuration (`scripts/extract-ikconfig` on the factory Image) has
`CONFIG_HZ=100`, so 120 ticks are nominally **1.2 s**, not 120 ms.
`halldet_work_func` re-reads the raw value: zero selects `KEY_POWER`
(subject to the autosleep check), one selects `KEY_WAKEUP`. This
agrees with the [Android key rather than switch capability](M2-evidence.md#reserve-tlmm-gpios-in-the-probe-dtb).
Do not use the vendor work delay as a measured debounce interval.

## hall-1 — single-line input diagnostic

**`VERIFIED_SOURCE`:** relative to the prior GPIO105 probe only the
GPIO character device v2 is enabled (v1 off). The diagnostic DTS
includes the review DTS and overrides only the reservation. Neither
the default board nor the r5 initramfs changes. No input driver,
assigned pin state, CPU frequency change or new regulator is involved.

```bash
C=$W/hall-cdev
D=$W/hall-1
MAKEFLAGS=-j4 bash tools/boot/build_ram_kernel.sh "$PATCHED_LINUX" \
  "$B/stock-geometry.img" "$R/initramfs.cpio.xz" "$C" \
  tools/boot/{trixie-ram,hall-input}.config
cmp "$R/board.dtb" "$C/board.dtb"
cmp <(grep -v GPIO_CDEV "$R/.config") <(grep -v GPIO_CDEV "$C/.config")
grep -Fx CONFIG_GPIO_CDEV=y "$C/.config"
grep -Fx '# CONFIG_GPIO_CDEV_V1 is not set' "$C/.config"
mkdir "$D"
clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp \
  -I"$PATCHED_LINUX/arch/arm64/boot/dts/qcom" -I"$PATCHED_LINUX/include" \
  tools/boot/sdm636-onyx-kontiki2-hall.dts |
  "$C/scripts/dtc/dtc" -I dts -O dtb -o "$D/board.dtb" -
cmp "$B/trixie-gpio105-r5/board.dtb" "$D/board.dtb"
python3 tools/boot/build_mainline_boot.py "$B/stock-geometry.img" \
  "$C/Image.gz" "$D/board.dtb" "$D/boot"
```

Private build identifiers, not downloads:

| File | SHA-256 |
|---|---|
| Image | `bcda76c1d32808fd8c252f637821ca2190e72ec10fe5b73d0b64645673b6867b` |
| DTB | `08d621623523777893d9ca5f3dd507946106ddff2f011ddbb11c1ca2ee87d720` |
| Boot image (4,698,112 bytes) | `605a6420809ea0ba926d8d8e7bf7d808b7f8dff9bc60121972cdde6c1b4b7ef5` |

**QEMU only:** the exact Image, checked against the packed payload,
booted on `virt` with eight CPUs. Verified the 300 s watchdog process,
pinned SSH, rootfs hash, Debian handoff, udev, SSH and active fallback,
SFTP delivery of the hashed kit, tmpfiles cleanup, no failed units and
reset. Both `level` and `edges` rejected the missing TLMM driver. No
board DTB, USB NCM, actual GPIO or IRQ was exercised by QEMU.

Use the signed Trixie arm64 index for `gpiod` and `libgpiod3`
`2.2.1-2+deb13u1`. Copy only `gpiodetect`, `gpioinfo`, `gpioget`,
`gpiomon`, dereferenced `libgpiod.so.3` and `tools/boot/hall-input.sh`
to a private kit. Verify its SHA-256 manifest again in `/run/hall`
on the tmpfs guest. Do not send `gpioset`. With that directory first
in `PATH` and `LD_LIBRARY_PATH`, use `sh hall-input.sh level` or
`sh hall-input.sh edges`. The helper checks the live reservation and
cached line information first. This is **not** passive MMIO: requesting
the line can select GPIO, and monitoring configures input and IRQs.
No bias change is requested. Abort on wrong mask, owner or direction.

## hall-1 — device observations

**`VERIFIED_DEVICE` (2026-12-13):** stock Android `Kon_Tiki2 / 1 / 13752`
before the single RAM boot. SSH responded at uptime 3.92 s. The 300 s
watchdog, live GPIO105-only mask and `sdm660-pinctrl` binding matched
the probe. Debian reached systemd on tmpfs with CPUs 0–7, udev, NCM,
SSH/SFTP and the fallback active. No failed units at the initial check.
`gpiochip0 [3100000.pinctrl] (114 lines)` reported GPIO105 as an
unclaimed input. Two independent `gpioget --as-is --numeric` requests:

| Cover (operator confirmed) | Uptime (s) | Raw GPIO105 |
|---|---:|---:|
| Open | 42.86 | 1 |
| Closed | 147.75 | 0 |

IRQ 41 showed `msmgpio 105 Edge gpiomon`. The first recording lasted
from 57.59 to 87.83 s; its 30 s idle limit expired with zero edges
and zero IRQs. The second started at 167.31 s with the idle limit
removed in RAM. All five saved IRQ samples already showed one, with
no recorded transition. The **host** runner terminated the NCM watcher
after 200 s, removing its temporary IPv4 address. SSH lost connectivity
and the 320 s SSH wrapper timed out. The USB quirk was cleared.
Stock ADB `Kon_Tiki2 / 1 / 13752` was verified at 15:03:30 UTC
after a manual reset was requested, well before the 2400 s fallback.
This was not a test of automatic recovery.

**`INFERRED`:** closure appears active-low. **`UNKNOWN`:** repeatability,
edge delivery and bounce. Do not assign the initial count of one to a
movement: `msm_gpio_irq_set_type()` also describes and attempts to
clear a possible interrupt when first enabling raw status.

## hall-2 — repeated device measurement

**`VERIFIED_DEVICE` (2026-12-13):** after Android was verified, the
same boot image was loaded once at 15:04:31 UTC with the updated,
separately hashed userspace kit. Debian, NCM, SSH, the GPIO105-only
mask and the recovery services were checked again. With the cover open,
the initial raw level was 1.

The first recording captured five alternating edges, starting with
falling, and IRQ 41 increased from 0 to 5. After stopping the monitor,
three closed-cover level requests returned 0 at uptimes 128–130 s.
The second recording captured five alternating edges starting with
rising, then a confirmed close/open cycle produced falling and rising:
IRQ 41 increased from 5 to 12 in total. The operator noted that the
first part of the second recording may have contained five movements
rather than the seven requested. Three final open-cover level requests
returned 1 at uptimes 298–301 s.

All 12 recorded edges corresponded to IRQ increments; no extra edges
were recorded during the observed pauses. This is not a comprehensive
debounce or missed-edge measurement. Both monitors were deliberately
terminated after their series (exit 143), not by the ten-minute timeout.
The final check showed no failed units; the saved kernel log was
unchanged from before the measurements.

A reboot was requested at 15:09:41 UTC; the SSH command disconnected
with a system-bus error, so its successful execution is not established.
Stock Android `Kon_Tiki2 / 1 / 13752` was independently confirmed by
ADB at 15:10:08 UTC and the temporary USB quirk was absent. The
private logs and images remain in `artifacts/analysis/m4/`; they
include sensitive SSH material and must not be published.

**Next, not yet tested:** a separate `SW_LID` implementation and
device experiment; identification of the unsafe GPIO and a justified
reservation; a 30-minute soak of the GPIO image. CPU frequency and
thermal work remains separate. No new hardware trial without approval.

## Repeat measurement (separate approval required)

**QEMU only:** rechecked the same boot payload with a new, separately
hashed userspace kit. Both commands still rejected the missing TLMM
under line buffering. Debian, SSH/SFTP, cleanup and reset passed.
An offline mock checked the 600 s argument, absence of an idle limit
and refusal of occupied, output, inverted or incorrectly masked lines.
Neither test measured a physical transition.

Wait for the operator to be at the reader before starting. Check stock Android
`Kon_Tiki2 / 1 / 13752` before and after the single RAM boot. Keep
the [USB and SSH checks](M2-ssh-debian.md#ssh-probe) and both recovery
timers. The host watcher must outlive the session: allow **2700 s**
in its outer runner (up to 180 s for discovery plus 2400 s for NCM
and cleanup margin). Stopping it at discovery timeout removes the
host address even when the guest is healthy.

With the cover open record the initial level. Start a 10-minute
recording with no idle cutoff and a 64-event safety cap. Confirm the
IRQ is armed before asking for movements. Use a dedicated SSH command
with a 620 s timeout, not the short status-check timeout. Stream
line-buffered output to the host. Distinguish the guest's 600 s
timeout from an SSH timeout by logging the guest exit status and
uptime. Capture `/proc/interrupts` for GPIO105 before and after several
deliberate close/open transitions, while the IRQ is still requested.
Record monotonic edges without filtering and verify stable levels in
both positions between runs. Check kernel messages and failed units,
then reboot to Android. Require repeatable polarity and bounce evidence
before adding a separate `SW_LID` test; never infer closure from a
missing event.
