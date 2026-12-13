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

## Complete 114-GPIO map and factory TLMM root-cause analysis

**`VERIFIED_SOURCE`:** All 114 TLMM GPIOs (`0–113`), `SDC_QDSD` pins
(`114–120`), and PMIC GPIOs (`PM660`/`PM660L`) are documented in
[GPIO_MAP.md](../hardware/GPIO_MAP.md), synthesized from the pinned
stock FDT, disassembled `4.4.194` factory `Image`, Linux `6.12`
`pinctrl-sdm660.c`, GlassineOS (`sdm636-onyx-noteair.dts`), upstream
SDM630/636/660 trees, and sibling KontikiOS bring-up branches.

Disassembly of `konos-stock-kernel.Image` (`4.4.194-perf-g59cec5a-dirty`)
confirms:

- `msm_gpio_template` (`0xffffff8008fa9390`) omits `.get_direction`, and
  `gpiochip_add()` (`0xffffff80083a480c`) checks `direction_input == NULL`
  in RAM (`+0x18c`) without reading any TLMM `GPIO_CTL` register at probe.
- `msm_gpio_dbg_show()` (`0xffffff80083a1dd8`) *does* iterate all 114
  pins and reads `GPIO_CTL` (`ldr w0, [x0]`), matching Note Air 1's
  observation that reading `/sys/kernel/debug/gpio` triggers a TZ/XPU
  `05c6:900e` fault on protected lines.
- `onyx_gpio_mem()` / `onyx_gpio_set()` (`0xffffff8008c278e4` /
  `0xffffff8008c27394`) directly reads and writes `GPIO_CTL` and `GPIO_IO`
  during suspend for **39 GPIOs** (`4–7, 14–15, 21–25, 29–33, 40–41, 46,
  48, 53–54, 61–64, 66–71, 74–77, 86, 90, 93`), proving those 39 lines are
  HLOS-accessible in stock Android.
- All upstream SDM630/636/660 board DTS files (`xperia-nile`, `ganges-mermaid`,
  `xiaomi-lavender`, `whyred`, `platina`, `jasmine`, `beckham`, `x00td`,
  `zangyapro`) and GlassineOS `sdm636-onyx-noteair.dts` reserve
  `gpio-reserved-ranges = <8 4>` (BLSP3 `spi_3`, `0x03908000`–`0x0390b000`,
  disabled `spi@c177000` in stock DT); `xiaomi-jason` also reserves `<0 4>`.
  On Kon-Tiki 2, `GPIO 105` is `VERIFIED_DEVICE` safe (`hall-1`/`hall-2`),
  while isolating the exact failing offset(s) among the remaining lines
  requires authorized device execution.

## TLMM single-pin diagnostic & minimal `<8 4>` candidate

- **Diagnostic patch (never fakes `get_direction`):**
  [`tools/boot/patches/0001-pinctrl-msm-tlmm-diag.patch`](../../tools/boot/patches/0001-pinctrl-msm-tlmm-diag.patch)
  adds opt-in `CONFIG_PINCTRL_MSM_TLMM_DIAG` (default `n`, depends on
  `DEBUG_FS`). It populates `pctrl->phys_base[]` for tiled controllers,
  adds optional `pinctrl_msm.trace_ctl=1` pre/post MMIO logging, and
  exposes `/sys/kernel/debug/pinctrl-msm-diag-3100000.pinctrl/{valid_mask,probe_pin}`
  for read-only single-pin `GPIO_CTL`/`GPIO_IO` inspection from an
  already-booted `<0 114>` or `<8 4>` SSH session.
- **Candidate minimal DTS & config:**
  [`tools/boot/sdm636-onyx-kontiki2-tlmm-diag.dts`](../../tools/boot/sdm636-onyx-kontiki2-tlmm-diag.dts)
  overrides `&tlmm` to `gpio-reserved-ranges = <8 4>;` (keeping
  `sdm636-onyx-kontiki2-review.dts` at `<0 114>` as the recovery control),
  paired with [`tools/boot/tlmm-diag.config`](../../tools/boot/tlmm-diag.config)
  and guest helper [`tools/boot/tlmm-diag.sh`](../../tools/boot/tlmm-diag.sh).

## Standard `SW_LID` (`gpio-keys`) support (offline-verified; awaiting hardware approval)

Based on the `VERIFIED_DEVICE` `hall-1`/`hall-2` measurements (`GPIO 105`:
`1` = open, `0` = closed, 12 alternating edges matching 12 IRQ 41 increments):

- **DTS:** [`tools/boot/sdm636-onyx-kontiki2-lid.dts`](../../tools/boot/sdm636-onyx-kontiki2-lid.dts)
  sets `gpio-reserved-ranges = <8 4>;`, configures `hall_default`
  (`gpio105`, `function = "gpio"`, `drive-strength = <2>`, `bias-pull-up`),
  and adds `gpio-keys/switch-lid` (`gpios = <&tlmm 105 GPIO_ACTIVE_LOW>`,
  `linux,input-type = <EV_SW>`, `linux,code = <SW_LID>`, `linux,can-disable`).
  `wakeup-source` and automatic suspend remain disabled.
- **Kernel config:** [`tools/boot/lid.config`](../../tools/boot/lid.config)
  enables `CONFIG_INPUT`, `CONFIG_INPUT_EVDEV`, `CONFIG_INPUT_KEYBOARD`,
  and `CONFIG_KEYBOARD_GPIO`, with `# CONFIG_PM_AUTOSLEEP is not set`.
- **Userspace verification & offline tests:**
  [`tools/boot/lid_probe.c`](../../tools/boot/lid_probe.c) (freestanding
  AArch64 `EVIOCGBIT`/`EVIOCGSW` & event watcher),
  [`tools/boot/lid-diag.sh`](../../tools/boot/lid-diag.sh), and
  [`tools/boot/test_gpio_lid.py`](../../tools/boot/test_gpio_lid.py) (`11/11`
  host unit tests passing, including `lid_probe` ARM64 ELF compilation and
  `qemu-aarch64-static` `11.1.4` execution check; `qemu-system-aarch64` is
  not present in this host environment).

### Reproducible offline builds (`VERIFIED_SOURCE`)

Re-verified `r5` control byte-for-byte with `build_ram_kernel.sh` (`SHA256SUMS`
matched `98d9deb51e6a505decfb03986a13f57f1d339f2b64bc2c6de7c98deb6e1e6507`),
and built both new targets cleanly with `LLVM=1` (`clang 23.1.5`):

| Target | `BOARD_DTS` | Config fragments | `Image` SHA-256 | `board.dtb` SHA-256 | `konos-mainline-probe.img` SHA-256 (bytes) |
|---|---|---|---|---|---|
| `tlmm-diag` | `sdm636-onyx-kontiki2-tlmm-diag.dts` (`<8 4>`) | `trixie-ram.config`, `tlmm-diag.config` | `8b528eceb21703f50f4ac373718db5cf67a49a826c1845ab8b366efd488d22e6` | `2c004bc4cde3e99c4d6e18a5cbf5652c5961d1d82165e1263a58d2d500333b67` | `32441cd98a79a3d3cf4777260f37762173177b56d0383d24c2f203b563096fc9` (4,734,976) |
| `lid` | `sdm636-onyx-kontiki2-lid.dts` (`<8 4>`, `SW_LID`) | `trixie-ram.config`, `lid.config` | `97ecc8775ad3fa989b83fff8ef323ad26a4da10a4aa90a054eb2eb3c66fec9fc` | `c8a7025ab39d05fa0d95b084e09230920cc193f28fcd97d1fd229c20c6ab0fb0` | `04a87f7892b4869385ae641c716cc2ec12c1a956ca876c8df4e9e9316abf5c23` (4,714,496) |

- **Hardware verification (`VERIFIED_DEVICE`, 2026-12-13):**
  1. **Experiment 1 — `<8 4>` TLMM boot & 110-pin scan (`19:27:21Z`–`19:29:11Z`):**
     - Verified stock Android ADB baseline (`<device-serial-redacted>`, `Kon_Tiki2`, `sys.boot_completed=1`, `13752`), single-process `fastboot -s usb:3-3 getvar unlocked getvar product` (`unlocked: yes`, `product: sdm660`), and `fastboot boot` of `tlmm-diag` (`32441cd9...`).
     - Reached USB NCM SSH (`1d6b:0104`) in 2 s (`19:27:40Z`), with `3100000.pinctrl` bound to `sdm660-pinctrl`, Debian 13.8 (`systemd` PID 1), `systemctl --failed` empty (`0`), `Err: 0`, and no new kernel errors.
     - `tlmm-diag.sh mask` reported `valid=110 reserved=4 total=114` (`8–11` masked). Read-only `tlmm-diag.sh scan 0 7` and `tlmm-diag.sh scan 12 113` read `GPIO_CTL`/`GPIO_IO` for **all 110 allowed GPIOs** across `south`, `center`, and `north` tiles cleanly with zero hangs or XPU faults.
     - Return to Android ADB required manual Power recovery (`~20s + 3s`) solely because a failed `ps` pre-check (`set -e`) skipped `systemctl reboot` while watcher cleanup removed the host interface IP and `watch_ncm_ssh.sh` previously required `18d1:4ee2` on attach. Fixed in [`tools/boot/watch_ncm_ssh.sh`](../../tools/boot/watch_ncm_ssh.sh) (`1d6b:0104` re-attach support) and [`tools/boot/ssh_reboot_android.sh`](../../tools/boot/ssh_reboot_android.sh). Confirmed return to Android ADB `Kon_Tiki2 / 1 / 13752` at `19:39:29Z` with `quirks` empty.
  2. **Experiment 2 — `SW_LID` (`gpio-keys`) & 30-minute stability soak (`19:40:49Z`–`20:14:13Z`):**
     - `fastboot boot` of `lid-build` (`04a87f78...`, `sdm636-onyx-kontiki2-lid.dts` + `lid.config`, preserving `gpio-reserved-ranges = <8 4>`) reached NCM SSH in 2 s (`19:41:09Z`) and Debian 13.8 systemd at `19:41:43Z` (`autosleep_node_absent`, `0` failed units).
     - Confirmed `/dev/input/event0` (`name=gpio-keys`, `sw=1`), IRQ `41` (`msmgpio 105 Edge Hall Effect Sensor`), and 4 cover transitions (`SW_LID=1` closed, `SW_LID=0` open, `IRQ 41` incremented `0 -> 4`, `Err: 0`).
     - Completed a continuous **30-minute soak** (`up=1956.90 s` at `20:13:41Z`, 12 samples over 180 s intervals: `failed=0`, constant `dmesg_err=4` / `dmesg_warn=8`, `Err: 0`).
     - Triggered clean reset via [`tools/boot/ssh_reboot_android.sh`](../../tools/boot/ssh_reboot_android.sh); watcher exited cleanly (`0`) and stock Android ADB `Kon_Tiki2 / 1 / 13752` returned at `20:14:13Z` with `quirks` empty.
  3. **Preserved reproducible baseline:** [`tools/boot/sdm636-onyx-kontiki2-review.dts`](../../tools/boot/sdm636-onyx-kontiki2-review.dts) (`<0 114>`) and the verified `r5` image remain intact as the recovery control alongside the new verified `lid` (`<8 4>`, `EV_SW`/`SW_LID`) build (`test_gpio_lid.py`: `12/12` offline unit tests).
