# M2 diagnostic evidence: from the identity map to `/init`

**Target:** ONYX BOOX Kon-Tiki 2, `Kon_Tiki2`, stock build `13752`, 2026-12-12 UTC.
The [probe table](M2-ram-bringup.md#3-physical-early-boot--mmu-boundary-isolation-imagev4-instrumentation) identifies each boot image.
The [full Russian lab record](https://github.com/KontikiOS/kernel/blob/a8cadda5a08a4fd46402a476ae63d243c03c6010/docs/milestones/M2-ram-bringup.md)
preserves the original offset checks, QEMU commands and UTC observations. It predates the repository split. Its completed experiments are **not a queue of images to boot**.

## Why the first translation failed in QEMU

`B` denotes the physical base of the uncompressed v4 Image. Offsets below
apply only to the [identified v4 binary](M2-ram-bringup.md), not a rebuild.
The original uncompressed file ends at `B+0x72f808`. The byte used for
`arm64_use_ng_mappings` at `B+0x735238` falls outside the file.

**`VERIFIED_SOURCE` and static analysis:** Linux 6.12 reads the byte while
building the initial identity map (`+0x3e5344`) and again in `map_fdt`
(`+0x3e4eb0`). Both precede the BSS clear in `__pi_early_map_kernel`.
The later read at `+0x3e4f2c` is **after** the clear. Only the two earlier
loads were replaced with zero in the full diagnostic Image. For a rebuild
use [upstream fix 363cd2b81cfd](https://github.com/torvalds/linux/commit/363cd2b81cfdf706bbfc9ec78db000c9b1ecc552).

**QEMU 11.1.4 only:** Traces of table writes were checked over 1,936 pages
in `[B+0x10000, B+0x7a0000)` at three placements: `0x40200000`,
`0x40208000` and `0x40280000`. At the last placement, injecting `0x02`
at `0x409b5238` set bit 12 through the shifted OR. The descriptor changed
from `0x0040000040654783` to `0x0040000040655783`. The CPU fetched zeros
from the next page instead of `isb` at `0x40654558`.

| Control | No injection | Injected `0x02` |
|---|---|---|
| Original MMU roundtrip | PSCI, exit 0 | `udf #0`, timeout, exit 124 |
| `nom` (translation off) | PSCI, exit 0 | PSCI, exit 0 |
| `ng0` (first load forced to zero) | PSCI, exit 0 | PSCI, exit 0 |

This depends on placement. At `B=0x40208000` the marker used a 2 MiB block,
not a 4 KiB page. The BOOX load address, initial byte and actual descriptor
are **`UNKNOWN`**. The emulator demonstrates a mechanism, not a measurement
of the physical failure.

## Why reset did not prove `/chosen` was readable

**QEMU only:** With `B=0x40280000` and the board DTB at `0x45010000`,
keep the first correction and vary only the second load and initial byte.

| `map_fdt` load | Initial byte | `x4` at `map_range` | `fdt_path_offset` for `/chosen` |
|---|---|---|---|
| Original | No injection | `0x0068000000000703` | `0x148` |
| Original | `0x02` | `0x0068000000001703` | `−9` |
| Forced zero | Either | `0x0068000000000703` | `0x148` |

All four runs reset via PSCI, **including the failed lookup**. The physical
`post-map` return therefore does not establish a successful FDT parse.

## Entry marker versus full kernel

The `start` control replaced the first instruction of `start_kernel`
at `+0x3e02b4` with `br x27`. It returned to the identity map at
`B+0x3d45b4` before restoring `SCTLR_EL1` from `x28` (`x9` was clobbered
by the C call). The marker checked EL1 again. It did not execute the
function body. The reset path itself can fail: in QEMU with virtualization
off, the hard-coded SMC raised `Undefined Instruction` **after** entry.
HVC worked in that emulator control only; it is not a change for BOOX.

| Uncompressed payload | SHA-256 |
|---|---|
| `diag-ng0-start-v4` with entry marker | `ae4b6345ddab6373ba31f16caa135b44510bc752bb99deea10af90439a9d1b27` |
| `diag-ng0-init-v4` without marker | `e6d67dcb796916bae4674ee45e159f5bfd8d5f24e7db7c8d6c2afabde325df24` |

**Host check:** The embedded gzip stream at `[+0x4279d0, +0x608143)`
expanded to 4,098,364 bytes, SHA-256
`f0e2381bf2b8868485e23e4e01f7c1a0ad6c69e1264f0369c2d08dec7db7d9e3`.
The two `newc` archives contained exactly one `init`, identical to
[`ram-init.sh`](../../tools/boot/ram-init.sh). `rdinit=/init` does not
select the separate `/debian-smoke` test.

**QEMU `virt` DTB, not BOOX:** The full kernel printed
`konos-ram-probe-v1 pid=1 uid=0` and rebooted after about 100 s in all
four cases: untouched tail, injected `0x02`, tail filled with `0xa5`,
and EL1 with `0x02` and the exact `MAINLINE_CMDLINE`. The clean trace
went from `0x40654420` to `0xffff8000804670f4` (`__primary_switched`)
and `0xffff8000804602b4` (`start_kernel`). This does not test the BOOX UDC.

### Physical observations (`VERIFIED_DEVICE`)

Both sessions started in Android `Kon_Tiki2 / 1 / 13752`. Fastboot reported
`unlocked: yes` and `product: sdm660` in one process per session. Elapsed
times start at Fastboot command completion.

| UTC | Observation |
|---|---|
| 15:48:24.508 | `start`: Sending OKAY 0.104 s, Booting OKAY 0.020 s, exit 0. |
| 15:48:50.984 | ADB confirmed stock Android at 26.26 s without Power. Exact reset source unknown. |
| 15:53:51.000 | `init`: Sending OKAY 0.106 s, Booting OKAY 0.016 s, exit 0 at 15:53:51.224. |
| 15:55:21.107 | USB `05c6:900e` observed at 89.88 s. This is not the `05c6:9008` EDL observation. |
| 15:56:41.471 | No verified Android return within 170 s. No NCM or HTTP marker observed. |
| 15:57:58.389 | After manual Power recovery, `18d1:4ee2` and ADB `device / Kon_Tiki2 / 1 / 13752`. |

## Early parameters in `setup_arch`

`diag-ng0-params-v4` differs from the `start` Image in exactly two words:
restore `sub sp, sp, #0x30` (`0xd100c3ff`) at `+0x3e02b4`, then replace
`mov w9, #0xc0` (`0x52801809`) at `+0x3e30ec` with `br x27` (`0xd61f0360`).
Uncompressed SHA-256: `e0d5a4490ee489ce6b91816497605aa7920e830c0ad01379cea10d2a2137ddda`.
The 4,108,288-byte v0 boot image retained the same command line and board
DTB (both MMC controllers and MDSS disabled), with no external ramdisk.

**`VERIFIED_SOURCE` and disassembly:** In [Linux v6.12 setup.c](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/setup.c),
`setup_machine_fdt()` loops on an invalid FDT. The marker follows its return
and `parse_early_param()`, before the DAIF write (`+0x3e30f4`) and TTBR0
replacement (`+0x3e3110`). **Do not move `br x27` past idmap removal:**
its destination is a physical address, not a kernel virtual address.

**QEMU 11.1.4 only:** All three placements above with the `virt` DTB, plus
`B=0x40280000` with the board DTB at `0x45010000`, each with and without
the `0x02` injection, reached the marker at EL1. All eight traces showed
the return to `B+0x3d45b4`, restored `SCTLR_EL1` and PSCI reset, exit 0.
Leaving `0x45010000` empty with the same board trampoline instead reached
the invalid-FDT loop at `+0x3e32c0`, no marker or PSCI (2 s timeout, exit 124).

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** ADB confirmed `Kon_Tiki2 / 1 / 13752`
before the probe. The first client lacked USB group access and timed out
waiting for Fastboot (124); no image was sent. With `adbusers` access on the
same USB node, one invocation returned `unlocked: yes`, `product: sdm660`.
One RAM boot at `19:55:43.879` returned Sending OKAY (0.106 s), Booting
OKAY (0.020 s), exit 0 at `19:55:44.106`. USB disappeared at +1.00 s,
`18d1:4ee2` returned at +26.11 s and ADB confirmed the same Android triple
at +26.24 s without Power.

**`INFERRED`:** The timing fits the marker after early FDT processing.
The physical reset source is `UNKNOWN`. This does not establish a return
from `setup_arch`, execution of `/init`, or the cause of the earlier `900e`.

## Virtual reset markers

The controls in this table start from the **unmarked** `ng0` Image (`e6d67dcb…`),
not from `params`. Each replaces only ten consecutive words beginning at
the specified offset. No return to the identity map, saved register,
SCTLR write, kernel restart handler or MMIO fallback is needed:

```asm
msr daifset, #0xf
mov w0, #9
movk w0, #0x8400, lsl #16
mov x1, xzr
mov x2, xzr
mov x3, xzr
dsb sy
smc #0
1: wfi
b 1b
```

**QEMU only:** `noid` at `+0x3e3194` follows the TTBR0 write, `tlbi
vmalle1` and barriers. All eight `params` test configurations reached
the high-address SMC at `+0x3e31b0` from EL1 and exited via PSCI (0).
The board DTB still has an empty `/memory/reg` for the bootloader to fill.

For `arch` and later, only the **QEMU** board copy fills `/memory/reg`
at DTB offset `0xa73c` with `<0 0x40000000 0 0x10000000>` (256 MiB of
`virt` RAM; DTB SHA-256 `1707b6ef5e91ca076ab48490187b774884864aa845a5ef00948250969c024daf`).
The physical boot images retain the original board DTB (`30dbd98f…`).
All eight `arch` traces showed the `ret` at `+0x3e3200`, `x30` pointing
to `+0x3e0308` immediately after `bl setup_arch`, then the marker SMC
at `+0x3e0324`. This does not emulate Qualcomm hardware or ABL fixups.

`preirq` reached `+0x3e0418` and reset in the same eight configurations.
This replaces the `bl +0x3e2e7c` **before** `init_IRQ()` in
[start_kernel](https://github.com/torvalds/linux/blob/v6.12/init/main.c),
after `sched_init()` and `early_irq_init()`. The original callee sets up
per-CPU stacks and calls `+0x3f6fa4` with an IRQ match table at `+0x4261c0`
(`arm,gic-400` at `+0x426200`). This probe does not test the GIC.

`unmask` replaces `msr DAIFClr, #3` at `+0x3e0448`, **before** local
IRQ enable, after the `init_IRQ()` and `time_init()` calls. Eight traces
reached the SMC with QEMU `gic-version=3`. For this and later controls
the **emulator-only** board copy also uses `virt` GICD/GICR ranges
`0x08000000+0x10000`, `0x080a0000+0xf60000` and timer PPIs 13, 14, 11,
10 (flags 4), taken from the machine's DTB. Its SHA-256 is
`6a66e17b9e1f4a4ceec94cf32aa64e258ffe2e9df22d4c4d9a07b7188dd8e48c`.
The original BOOX timer and GIC mappings are not tested by QEMU.

`rest` leaves `DAIFClr` intact. All eight traces showed at least one IRQ
after it, followed by the call at `+0x3e0510` and the marker at `+0x344368`
(`rest_init` entry). The marker preempts creation of the init task.

`presmp` reached `kernel_init` (`+0x344420`), returned from the
`kthreadd_done` wait and entered `kernel_init_freeable` (`+0x3e0d84`)
in all eight traces. The marker replaces `bl +0x3ee1f0` at `+0x3e0e28`
after the pre-SMP initcall loop. The original callee references
`smp: Bringing up secondary CPUs ...` at `+0x3c1220`. This is kernel
code in the init task, not execution of the userspace `/init` script.

`basic` leaves the SMP call intact and stops at `+0x3e0e3c`, before
`do_basic_setup()`. Eight single-vCPU traces reached the marker. An
additional four-vCPU `virt` run recorded exceptions on CPUs 0–3 and
the marker SMC on CPU 0 (exit 0; no serial output). A return from
`smp_init()` does not show how many BOOX cores actually came online.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** Each row is one RAM transfer with
fresh `unlocked: yes` and `product: sdm660` in one process. Both operations
returned OKAY, exit 0. Delta times in seconds from Fastboot completion:
port absent → `18d1:4ee2` → ADB verified `Kon_Tiki2 / 1 / 13752` (same
as before boot, no Power). See [boot hashes](M2-ram-bringup.md).

| `diag-ng0-…-v4` | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `noid` | `f0ffe4877af542697474912319d441623bd38556f8b4ff16f2b2de5b25adeac2` | 20:02:10.462 → 20:02:10.599 | 0.107 / 0.020 | 1.01 → 26.12 → 26.25 |
| `arch` | `da776f2c93af8a9bd532e74fad711e002e3b72f6de3edba6d2619b2d4ac99791` | 20:04:19.101 → 20:04:19.233 | 0.103 / 0.020 | 1.00 → 26.61 → 26.67 |
| `preirq` | `a578e311be8692ff47d801431372cef58916390147aa4c8a6f3297759f790f37` | 20:05:48.091 → 20:05:48.230 | 0.109 / 0.020 | 1.01 → 26.12 → 26.69 |
| `unmask` | `fd7b4bb64543e83640b1c9c3fd73ded1cda9b274dc92f32f4e4a4dc39d7d4657` | 20:07:23.566 → 20:07:23.700 | 0.104 / 0.020 | 0.51 → 26.62 → 26.68 |
| `rest` | `79bab7f976873134ef6d4746d0bdf9ce879592e25eca82450ae9f3117eebb22a` | 20:08:41.532 → 20:08:41.666 | 0.104 / 0.020 | 0.50 → 26.11 → 26.21 |
| `presmp` | `009ed36a180836e660969909fb13732626dc0a82d9380932a477baa9054a809d` | 20:10:12.211 → 20:10:12.347 | 0.106 / 0.020 | 1.00 → 26.62 → 26.68 |
| `basic` | `4ed0fc5f3bbe0bb5939bdaa55b79d4589ba0cec3ea9ceaea887e937e8efa77a8` | 20:11:28.629 → 20:11:28.766 | 0.108 / 0.020 | 0.50 → 25.61 → 25.74 |

**`INFERRED`:** The return time fits the inline reset. Neither the reset
source nor the exact PC is observable over USB. No marker proves `/init`.

## Stop before device initcalls

`diag-ng0-predev-v4` starts from unmarked `ng0`. Besides the ten-word
marker at `+0x3e0e40` (return from `do_basic_setup()`, before
`wait_for_initramfs()`), it changes `cmp w20,#8` to `cmp w20,#6` at
`+0x3e0ef8` (`7100229f` → `71001a9f`). This bounds `do_initcalls()` to
levels 0–5, excluding device and late. It does **not** disable earlier
driver registration, asynchronous work or initramfs unpacking.
Uncompressed SHA-256: `a2004d0c4674eda5d7788098e414d4d7a9c721b4cb66132cc541e101ef8fa9ba`.

**QEMU only:** All eight GICv3 configurations showed `x20 = 0,1,2,3,4,5`
at `+0x3e0ef4` after the level call, then the marker SMC at `+0x3e0e5c`
and PSCI exit 0. No BOOX GIC or timer addresses were substituted in
the physical boot image.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** ADB `Kon_Tiki2 / 1 / 13752`,
one fresh `unlocked: yes`, `product: sdm660` check. RAM boot started
20:13:11.388, Sending OKAY (0.109 s), Booting OKAY (0.020 s), exit 0
at 20:13:11.527. Port absent at +1.01 s. The 75 s observer timed out
(exit 2, **not** the Fastboot status). The port was still absent at
20:14:39.754 and showed `05c6:900e` at 20:14:44.772, bounding the
transition to +88.23…93.25 s. The same node was still `05c6:900e` at
20:16:49.671 (+218.14 s). No retry. After manual Power recovery, ADB
confirmed `Kon_Tiki2 / 1 / 13752` at 20:24:40 UTC.

**`INFERRED`:** The same USB symptom as the full boot is possible without
the device/late levels. Investigate `do_basic_setup()` and levels 0–5 first.
The last prompt return was `basic` at its call site. A failed reset, a
delayed or asynchronous fault and a stalled initcall remain distinguishable
only with more evidence. Neither a specific driver nor a watchdog is proven.

## Split before subsys

`diag-ng0-presubsys-v4` differs
from `predev` by one byte in the uncompressed Image: `+0x3e0ef9` goes
from `1a` to `12` (`cmp w20,#4` instead of `#6`). Same reset site,
same packed board DTB. SHA-256:

| Artifact | SHA-256 |
|---|---|
| Image | `453a1a1002004d832fe43fa8837c2b77cb2dcdb819f71a5ab6b8823fc11cbe26` |
| Boot v0 | `2ea83379852bd508d110345d8156ac06aa86c13651861802ea732a5044dbe533` |

`do_initcall_level` loads level names via `+0x419030` and boundaries
via `+0x419070`. The file contains zeros there: use the **addends** of
the 17 consecutive `R_AARCH64_RELATIVE` records at `+0x6459e8`, subtracting
`0xffff800080000000`. Each entry in the resulting ranges is a signed
32-bit displacement relative to the entry itself.

| Level | Start (inclusive) | End (exclusive) | Entries |
|---|---|---|---:|
| 0 pure | `427700` | `427708` | 2 |
| 1 core | `427708` | `427770` | 26 |
| 2 postcore | `427770` | `4277b4` | 17 |
| 3 arch | `4277b4` | `4277e4` | 12 |
| 4 subsys | `4277e4` | `427854` | 28 |
| 5 fs | `427854` | `4278b8` | 25 |
| 6 device | `4278b8` | `42797c` | 49 |
| 7 late | `42797c` | `4279d0` | 21 |

With `-d in_asm,int,cpu,nochain`, all eight GICv3 traces showed exactly
57 calls in table order and PSCI exit 0. Check `x0` at `do_one_initcall`
(`+0x3e0924`) only between `do_basic_setup` entry (`+0x3e0e88`) and the
marker (`+0x3e0e40`); earlier calls are outside the level loop. With
chaining enabled the CPU log missed repeated calls. This checks dispatch,
not the return status of each initcall.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** ADB confirmed `Kon_Tiki2 / 1 / 13752`
at 20:25:23.522. A fresh Fastboot session returned `unlocked: yes` and
`product: sdm660` together. One RAM boot at 20:25:37.606: Sending OKAY
(0.108 s), Booting OKAY (0.020 s), exit 0 at 20:25:37.745. Port absent
at +1.00 s, `05c6:900e` at +89.88 s, no Android return by 20:27:37.765
(120 s observer exit 2). No retry. After manual recovery ADB confirmed
`Kon_Tiki2 / 1 / 13752` at 20:29:44 UTC.

**`INFERRED`:** The symptom persists with the 53 subsys/fs entries
excluded. The identical 89.88 s delay in the full and shortened boots
does not identify the reset source. Check the `do_basic_setup()` prelude
and reset path before subdividing the first 57 entries. Asynchronous work
and a failed marker remain possible. No physical trace proves dispatch.

## Prelude control

`diag-ng0-preloop-v4` keeps the reset site at `+0x3e0e40` so a change
of marker address cannot account for a difference from `presubsys`.
Only two words differ from that Image: restore the stock loop bound
(`7100229f` at `+0x3e0ef8`) and replace `bl +0x3e0ea4` at `+0x3e0e98`
with `nop` (`94000003` → `d503201f`). This skips all of `do_initcalls()`,
including its command-line allocation and parsing, not the earlier
pre-SMP initcalls. It is not a bootable userspace configuration.

**QEMU only:** All eight GICv3 traces showed both calls at `+0x3e0e90`
and `+0x3e0e94`, then the NOP and `ret` at `+0x3e0ea0` to the marker.
No `do_initcalls()` entry or `do_one_initcall()` dispatch between
`do_basic_setup()` and reset. All exited via PSCI with status 0.

| Artifact | SHA-256 |
|---|---|
| Image | `a6ed082a02fe4b7692177b234a75a9ac7ef9c8c7a1dc2400056a16d1d616da2a` |
| Boot v0 | `9d785b4947e8eb15e695ee509947a338d30e3a66e8496a2b1e35322475c3b287` |

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** ADB `Kon_Tiki2 / 1 / 13752`,
fresh `unlocked: yes`, `product: sdm660` together. RAM boot started
20:30:01.911, Sending OKAY (0.107 s), Booting OKAY (0.020 s), exit 0
at 20:30:02.047. Absent at +1.01 s, `18d1:4ee2` at +25.61 s, absent
again at +26.17 s, `18d1:4ee2` at +26.67 s. ADB verified the same triple
at +26.74 s without Power. This supports testing the level loop rather
than the two preceding calls; it does not identify a failing initcall.

## Splitting the first 57 entries

`prepostcore` changes only the bound at `+0x3e0ef8` relative to
`presubsys`: `71000a9f` (`cmp w20,#2`). It restores `do_initcalls()`
relative to `preloop`. Eight GICv3 traces showed levels 0 and 1, all
28 targets (`pure` + `core`) in the order of the v4 table, then the
same PSCI marker at `+0x3e0e40`, exit 0.

`prearch` sets the same bound to 3 (`71000e9f`), adding 17 `postcore`
entries. All eight traces showed the 45 expected targets in order and
PSCI exit 0. The injected board run logged `+0x3e0924` twice for one
target: an IRQ saved that exact ELR and returned to the same PC with
identical registers. Count that interrupted block only once. The clean
`presubsys` board trace had the same effect at the level counter
(`+0x3e0ef4`), not an extra iteration.

The `archN` controls keep `presubsys`'s level bound of 4 and its marker.
Only the relative relocation addend at `+0x645b18` changes: the pointer
at `+0x419090` becomes the image base plus `0x4277b4 + 4*N`, the exclusive
end of the `arch` range. Level 4 never executes, so the omitted entries
are not dispatched at a later level. This also keeps level 3 argument
parsing in the test. Each prefix below passed the eight GICv3 trace
checks (exact targets in order, levels 0–3, PSCI exit 0).

| Prefix | End offset | Dispatches | Last target |
|---|---|---:|---|
| `arch6` | `4277cc` | 51 | `+0x3fa294` |
| `arch9` | `4277d8` | 54 | `+0x1cec9c` |
| `arch11` | `4277e0` | 56 | `+0x400820` |

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** fresh `unlocked: yes` and
`product: sdm660` together per boot, Sending and Booting OKAY, exit 0.
Elapsed seconds from command completion to port absent, `18d1:4ee2`,
and ADB `Kon_Tiki2 / 1 / 13752` matching the pre-boot check, without Power.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `prepostcore` | `9002383b96d47e50e41d915fd382b166f9ee11a225c5928cb55de751756f7a86` | 20:31:41.816 → 20:31:41.955 | 0.110 / 0.020 | 0.50 → 26.62 → 26.67 |
| `prearch` | `b4a68b68efd7521a95f5fdec84297dce30941f8e25cafb310ffa60742422dc0a` | 20:33:43.560 → 20:33:43.693 | 0.104 / 0.020 | 0.51 → 26.62 → 26.69 |
| `arch6` | `9e5647f55a5df96461283ba83d02d8c20b5c18c99016213156494884cbdfb4d0` | 20:35:34.889 → 20:35:35.023 | 0.105 / 0.020 | 1.01 → 25.62 → 25.75 |
| `arch9` | `1ee9ec7bfde6a81dbac4c7a83986ff98f7ca15023b0c6f4701d7161b6676e165` | 20:36:58.667 → 20:36:58.803 | 0.107 / 0.020 | 0.51 → 25.62 → 26.75 |
| `arch11` | `6d3b70f559fb560be7dcc04336e74c95a88b9f13701181948976cd8c999c9a1c` | 20:38:21.130 → 20:38:21.267 | 0.108 / 0.020 | 0.50 → 26.62 → 26.69 |

For `arch9` the port disappeared again at +26.18 s and `18d1:4ee2`
reappeared at +26.68 s before verification.

**`INFERRED`:** `arch11` vs `presubsys` differs by one byte (`e0` vs
`e4` at `+0x645b18`). The additional entry at `+0x4277e0` resolves
to `+0x3fe2b4`, matching
[`of_platform_default_populate_init`](https://github.com/torvalds/linux/blob/v6.12/drivers/of/platform.c)
(`arch_initcall_sync`). It references `/firmware` at `+0x3ca120`,
`simple-framebuffer` at `+0x3ab23d`, then the default match table
(`simple-bus` at `+0x38ffa8`) for the call at `+0x3fe374`. The timing
implicates this initcall or work it triggers, not a particular device.

## Default platform population

`nopop` differs from `presubsys` in exactly one instruction: replace
`bl +0x22630c` at `+0x3fe374` with `nop` (`97f89fe6` → `d503201f`).
The table, 57th entry and reset marker are intact. All eight GICv3
traces showed the 57 targets in order, the `/firmware` and framebuffer
lookups, NOP, `ret` at `+0x3fe384` and PSCI exit 0. Only the final
default population call is omitted; this is a diagnostic, not a fix.

`rootonly` instead keeps the call and replaces `adr x1,+0x38ff68` at
`+0x3fe364` with `mov x1,xzr` (`10c8e021` → `aa1f03e1`), passing a
NULL bus match table. All eight traces showed 57 targets and PSCI exit 0.
During the final call, `of_platform_bus_create` (`+0x226018`) always
had `x1=0` and `x30` pointing to `+0x22637c`, the direct caller, not
recursion. There were 49 distinct node pointers with `virt`, 20 with
the adjusted board DTB (one IRQ resume at entry). `/soc@0` is the only
root child compatible with `simple-bus` in the packaged DTB.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** fresh `unlocked: yes` and
`product: sdm660` together, Sending and Booting OKAY, exit 0. Times
to port absent, `18d1:4ee2` and verified stock ADB `Kon_Tiki2 / 1 / 13752`
(matching pre-boot) are relative to command completion. No Power.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `nopop` | `299973033feb04b77f10c2d76a63ad261994c44765785ce7187cf084369f3ad5` | 20:40:33.133 → 20:40:33.262 | 0.102 / 0.018 | 0.51 → 26.12 → 26.23 |
| `rootonly` | `b1ecc70f8c03fff05974f42db15dd6ab64ab74e526cde14abc65effa60582327` | 20:42:22.679 → 20:42:22.813 | 0.105 / 0.020 | 1.00 → 26.11 → 26.69 |

### Early platform probes during recursion

**QEMU only, not a new hardware boot.** Tracing `presubsys` with the
adjusted board DTB yielded 12 platform driver registrations at
`+0x1e3410`. Resolve the RELA pointers at `x0 + 40` (name) and `x0`
(probe) relative to the image. Tracing all 12 callback entries with
BSS `00` and `02` gave the same order:

| Probe | Image offset | Distinct nodes seen at `+0x226018` so far |
|---|---|---:|
| `reg-dummy` | `+0x1b3d0c` | 0 |
| `qcom-rpm-proc` | `+0x1a5e48` | 10 |
| `gcc-sdm660` | `+0x1a5dd8` | 17 |
| `qcom_hwspinlock` | `+0x22f348` | 29 |
| `sdm660-pinctrl` | `+0x184e9c` | 31 |
| `qcom_apcs_ipc` | `+0x22e314` | 69 |

Both runs returned to `+0x3fe378` after 76 distinct nodes and reached
the PSCI marker. The repeated APCS entry with BSS `02` was an IRQ
resume (same ELR and registers). The last four callbacks are candidates
for isolation below `/soc@0`; entry does not imply a successful probe
or identify the failing operation on Qualcomm hardware.

### Defer GCC only

`defergcc` changes only the first two instructions of
[`gcc_sdm660_probe`](https://github.com/torvalds/linux/blob/v6.12/drivers/clk/qcom/gcc-sdm660.c)
in `presubsys` at `+0x1a5dd8`: `mov w0,#-517; ret` (`-EPROBE_DEFER`).
Image SHA-256 `b1a79b340cf9c03c70a2889f7cc701b5e7945bf14b17f9c4284900cffe01a41f`.
All eight QEMU runs passed the 57-call and PSCI checks. Both adjusted
board runs preserved the sequence above, including the other three SoC
callbacks, and showed `w0=fffffdfb` at `+0x1e36d0` after GCC.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** stock ADB `Kon_Tiki2 / 1 / 13752`,
fresh `unlocked: yes` and `product: sdm660`, RAM boot 20:51:18.352 →
20:51:18.487, Sending / Booting OKAY (0.106 / 0.020 s), exit 0.
Port absent at +0.50 s, `05c6:900e` at +89.88 s, no verified Android
within 120 s. Deferring GCC alone did not restore the fast return. This
does not exclude multiple faults or prove the same failure mechanism.
After manual Power recovery, stock ADB was verified at 20:54:51 UTC.

### Defer pinctrl only

`deferpin` starts again from `presubsys`, **not** `defergcc`. Only
`+0x184e9c` and `+0x184ea0` change to `mov w0,#-517; ret` at the
`sdm660-pinctrl` probe entry. All eight QEMU traces passed the 57-call
and PSCI checks. Both adjusted board runs saw 76 distinct nodes and
the same six callbacks in order. At `+0x1e36d0` only pinctrl returned
`-EPROBE_DEFER`; GCC and the other four returned zero.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** fresh `unlocked: yes` and
`product: sdm660`, Sending and Booting OKAY, exit 0, stock ADB
`Kon_Tiki2 / 1 / 13752` before and after. No Power.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `deferpin` | `4dda9e73e666c4147d03bd93a95da1cdf94af36efe48f7ad0debce8fd77a497f` | 20:55:09.062 → 20:55:09.198 | 0.106 / 0.020 | 1.01 → 26.62 → 26.69 |

**`INFERRED`:** the pinctrl probe or work enabled by its success is
implicated. This does not yet isolate a GPIO, register or IRQ.

### GPIO direction reads

The stock Android DT exposed `qcom,sdm660-pinctrl` at
`/soc/pinctrl@03000000`, `reg = <0x03000000 0xc00000>`, with no
`gpio-reserved-ranges` property. This is not a map of safe GPIOs.
In the `presubsys` board simulation, the
[`gpiolib` registration loop](https://github.com/torvalds/linux/blob/v6.12/drivers/gpio/gpiolib.c#L1014-L1028)
called [`msm_gpio_get_direction`](https://github.com/torvalds/linux/blob/v6.12/drivers/pinctrl/qcom/pinctrl-msm.c#L613-L625)
at `+0x1829ec` from `+0x1857b4` for offsets 0–113 in order.

`nodirread` changes **only** `ldr w9,[x9]` to `mov w9,wzr` at
`+0x182a28` (`b9400129` → `2a1f03e9`) relative to `presubsys`.
All eight QEMU runs passed the 57-call and PSCI checks. Both adjusted
board runs reported input for all 114 offsets, all six callbacks returned
zero and 76 distinct nodes were visited. This diagnostic fakes direction
information; it must not be used as a driver fix.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** same pre/post ADB and Fastboot
checks as `deferpin`, exit 0, no Power. After first reappearance the port
dropped at +26.17 s and returned at +26.67 s.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `nodirread` | `779b6125124faab0cedd67a36af3cb56ba8d95996c15b14edbeac0276ad67fd5` | 20:57:28.450 → 20:57:28.583 | 0.106 / 0.020 | 0.50 → 25.61 → 26.73 |

**`INFERRED`:** the read or use of its result matters. Neither a specific
pin nor the reason for the failure is established.

### Reserve TLMM GPIOs in the probe DTB

`maskgpio` uses the byte-identical `presubsys` Image. Its only physical
DTB change is `gpio-reserved-ranges = <0 114>` on `/soc@0/pinctrl@3100000`,
giving DTB SHA-256 `db403158eba86afbbb08cd4a885216deac5dc589d82de1415223fa16fa0db94f`.
All eight QEMU runs passed the 57-call and PSCI checks. Both adjusted
board runs retained six successful callbacks and 76 distinct nodes
with zero direction reads. The mask is a headless diagnostic, not a
claim that all 114 lines are inaccessible or should stay reserved.

**`VERIFIED_SOURCE` (offline follow-up):** The stock boot DT's enabled
`onyx_hall` node uses TLMM offset 105 (`irq-gpio = <0xa1 0x69 0>`),
and both of its pin states name `gpio105`. The `volume_up` GPIO instead
references a different controller (`0x190`). Linux 6.12 `pinctrl-sdm660.c`
places GPIO105 in the south tile. The related Xperia Nile and Xiaomi
Lavender trees reserve 8–11, but that is not a BOOX access map.

An offline-only DTB comparison against the Trixie r3 control changed only
`gpio-reserved-ranges` to `<0 105>, <106 8>`. Decoding the compiled ranges
left exactly line 105 eligible for the registration-time direction read
in `gpiolib.c`. This does not request the line, set a pull, or enable an
input driver. The [later single-line trial](#gpio105-only-ram-probe)
tested boot with that mask, not the input signal.
Keep the boot default at `<0 114>`; do not combine this experiment with
transport or Debian changes.

**`VERIFIED_DEVICE` (stock Android 13752 after Trixie r4):** The live
`onyx-hall` input device was under `soc:onyx_hall`. `/proc/interrupts`
listed `msmgpio 105 Edge onyx-hall`, with zero counts at the sample.
The input device advertised key events, not switches (`ev=3`, `sw=0`).
No cover movement or event polarity was tested. **`VERIFIED_SOURCE`:**
stock `hall_vdd-supply` points to `pm660l_bob`, also the parent of the
USB PHY's L7 rail in the review DTS. Do not toggle it to test the sensor.
Linux 6.12 `msm_gpio_get_direction()` reads the control register, not
the pin level read by `msm_gpio_get()`. A successful single-line boot
alone would therefore not prove that the cover works.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** same pre/post ADB and Fastboot
checks as `deferpin`, exit 0, no Power.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `maskgpio` | `453a1a1002004d832fe43fa8837c2b77cb2dcdb819f71a5ab6b8823fc11cbe26` | 21:00:59.045 → 21:00:59.183 | 0.108 / 0.020 | 0.51 → 25.62 → 25.74 |
| `maskpredev` | `a2004d0c4674eda5d7788098e414d4d7a9c721b4cb66132cc541e101ef8fa9ba` | 21:02:36.214 → 21:02:36.353 | 0.110 / 0.020 | 0.51 → 25.62 → 25.72 |
| `maskprelate` | `eeaf029f027bb0ef8863f63370c87d64db2213cb9eaebe4ad42bfd153e5c5f22` | 21:04:17.754 → 21:04:17.887 | 0.103 / 0.020 | 0.50 → 25.61 → 26.78 |

`maskpredev` uses the masked DTB with the original `predev` Image.
All eight traces dispatched the exact 110 targets (levels 0–5) and
reached PSCI. The early board probe sequence and absence of direction
reads were unchanged. On the reader, this DTB change alone restored the
fast return relative to the original `predev`.

`maskprelate` extends the level bound from 6 to 7, still excluding
`late`. The eight QEMU traces dispatched 159 targets in order and
reached PSCI. Early board probes still made no direction reads.
On the reader, the port briefly disappeared at +26.21 s and returned
at +26.71 s before verified stock ADB.

### GPIO105-only RAM probe

The [Trixie r5](M2-ssh-debian.md#trixie-r5-keep-tmpfiles-cleanup-on-a-blockless-kernel)
control and probe used identical kernel and embedded initramfs bytes.
The decoded board DTBs differed only at `/soc@0/pinctrl@3100000`:
`gpio-reserved-ranges = <0 105>, <106 8>` instead of `<0 114>`.
Probe DTB SHA-256 `08d621623523777893d9ca5f3dd507946106ddff2f011ddbb11c1ca2ee87d720`;
boot image SHA-256 `7d8b9e8fcaf6d99c69f98f8bd96dfda7e8d98a77573a2650686b43e875fa7152`.
**QEMU only:** the kernel recovered from the probe payload passed the
headless SSH, Debian handoff, cleanup and reset checks on `virt`. This
does not exercise the board DTB or emulate TLMM.

**`VERIFIED_DEVICE`, 2026-12-13 UTC:** After checking stock ADB,
product and unlock state, `fastboot boot` returned OKAY for Sending and
Booting at 14:18:37. SSH over NCM worked at uptime 3.91 s. The live
DT property matched the four expected cells byte-for-byte, the driver
was `sdm660-pinctrl`, CPUs `0-7` were online and the 300-second watchdog
was running. The test stopped in initramfs. After the SSH reboot marker
at 14:18:56, NCM disconnected that second. The client timed out (124),
but ADB verified stock `Kon_Tiki2 / 1 / 13752` at 14:19:22 without Power.

**`INFERRED`:** registration tolerated the GPIO105 direction read on
this boot. The register access was not traced. **`UNKNOWN`:** pin
level, polarity, cover events and safety of other offsets. No GPIO was
requested or driven. Keep the fully masked DTS as the control.

### All initcalls with the TLMM mask

**QEMU only.** `maskall` removes the level bound from `maskprelate`
(`cmp w20,#7` → `cmp w20,#8` at `+0x3e0ef8`). The physical DTB and
PSCI marker are unchanged. The six generic `virt` runs reached PSCI.
With the adjusted board DTB and 256 MiB of backing RAM, the BSS `00`
run instead had a synchronous external abort (`ESR 0x96000010`) at
`+0x1a6cc8`, the SMEM header read in
[`qcom_smem_probe`](https://github.com/torvalds/linux/blob/v6.12/drivers/soc/qcom/smem.c#L1115-L1181).
The DTB's `smem-mem@86000000` reserve is outside QEMU's original
`0x40000000..0x4fffffff` RAM.

With 1152 MiB of QEMU backing RAM, that address is backed by zero-filled
memory. The boot DTB still advertises 256 MiB and retains the original
SMEM reserve; no Qualcomm firmware behavior is synthesized. Both
board runs reached the SMEM read without abort and returned to the
marker. All eight final traces show the same 180 initcall targets in
order across levels 0–7. This checks dispatch and return, not successful
hardware initialization by each driver.

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** same pre/post ADB and Fastboot
checks as `maskprelate`, exit 0, no Power. After first reappearance the
port dropped at +26.25 s and returned at +26.76 s.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `maskall` | `f726cc0b3cfe78b9ef711c230eef267f60ebc9574e9794c7cf2f51c55b657a33` | 21:11:20.107 → 21:11:20.238 | 0.102 / 0.020 | 1.01 → 25.61 → 26.82 |

The fast return with no initcall bound is indirect evidence that
`do_basic_setup()` returned. The marker still runs before the wait for
initramfs and does not prove execution of `/init`.

### Userspace without the reset marker (QEMU)

`maskinit` retains the masked DTB and restores the 40 bytes of
`kernel_init_freeable()` at `+0x3e0e40` from `ng0`. The packaged Image
matches `ng0` exactly. The generic `virt` serial console records
`Run /init as init process` and `konos-ram-probe-v1 pid=1 uid=0`.
A full generic run without a UDC or USB link also logged
`reboot: Restarting system` and QEMU exited zero after 100.456 s wall
time. A physical full-boot observer must allow for this timer plus the
subsequent stock boot, not just the 120 s marker window.
Both adjusted board runs (1152 MiB backing RAM, BSS `00` and `02`)
showed EL0 system calls without any external abort. They had no serial
console for identifying PID 1; EL0 alone is not the userspace marker.
These QEMU runs do not test USB NCM.

## Physical `/init` and USB NCM

**`VERIFIED_DEVICE`, 2026-12-12 UTC:** `maskinit` booted Linux 6.12 from
RAM with the same masked DTB as `maskall`, storage and display disabled.
Fresh Fastboot `unlocked: yes` and `product: sdm660`; stock ADB
`Kon_Tiki2 / 1 / 13752` before and after the probe. Sending and Booting
both returned OKAY; Fastboot exit 0.

| Probe | Uncompressed SHA-256 | Start → finish | Sending / Booting (s) | USB → Android → ADB (s) |
|---|---|---|---|---|
| `maskinit` | `e6d67dcb796916bae4674ee45e159f5bfd8d5f24e7db7c8d6c2afabde325df24` | 21:44:08.979 → 21:44:09.117 | 0.108 / 0.020 | 1.01 → 125.57 → 126.66 |

On the same port, `1d6b:0104` appeared at +2.01 s and disconnected at
+101.46 s. The NCM observer assigned `192.168.249.1/30` to the gadget
interface and received HTTP from `192.168.249.2:8080`:

```text
konos-ram-probe-v1
pid=1 uid=0 kernel=6.12.0
skip_initramfs present
konos_probe=1 present
```

The HTTP response proves execution of the embedded initramfs `/init`
and USB data transfer, independently of the reboot. Android USB
briefly disappeared at +126.09 s, returned at +126.59 s, and ADB was
verified at 21:46:15.776 UTC without Power. The timing matches the
100 s `/init` watchdog. No partition was flashed; no Debian rootfs or
SSH was tested. The all-line TLMM mask remains a headless workaround,
not a validated list of reserved GPIOs.
