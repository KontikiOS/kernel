# Kon-Tiki 2 E-Ink Driver Readiness

## Decision

**`UNKNOWN`: No Kon-Tiki 2-specific panel/bridge driver patch is staged in this branch.** A runnable driver would need to select a DSI wire mode, bridge register table, GPIO mapping, and MAX17135 pre-flight expectations. The Kon-Tiki 2-specific values are unavailable in the local workspace. Copying Note Air or Leaf settings into a K2-compatible node would turn sibling evidence into an unsupported hardware claim.

The separate `eink-bringup` worktree is intentionally left without a DTS display node, panel driver, PMIC driver, or changes to the GPIO reserved-range mask. It is not a hardware-ready branch.

## Source findings

- **`VERIFIED_DEVICE`:** Existing hw-discovery records identify ED078KH4, 1872×1404, TC358762 at I²C `8-000b`, MAX17135 at `8-0048`, and the stock ONYX software EPDC. They do not establish the panel's mainline DSI stream or K2 GPIOs.
- **`VERIFIED_SOURCE`:** Linux 6.12's `drivers/gpu/drm/bridge/tc358762.c` sets up video-mode DSI and DPI output; it does not implement the e-paper command-mode wire transport.
- **`VERIFIED_SOURCE`:** GlassineOS's public Note Air driver is a close software-TCON reference, but uses a Note Air transport mode/table and panel-specific MAX17135 checks. Its `devm_drm_panel_alloc()` call is also absent from Linux 6.12 and would need an API adaptation before even compiling against that baseline.
- **`VERIFIED_SOURCE`:** The public MAX17135 v2 proposal is a Leaf-targeted regulator/hwmon series. It allows runtime DVR and timing-register writes and does not provide Kon-Tiki 2 calibration values.
- **`UNKNOWN`:** Whether the Note Air 285×1423 command stream and its TC358762 table match Kon-Tiki 2. Equal panel resolution is not sufficient proof of identical wire timing.

## Offline build check

The checked Linux 6.12.0 source was configured with its ARM64 `defconfig` in `/tmp/opencode/linux-build`. The existing upstream objects compiled:

```text
drivers/gpu/drm/bridge/tc358762.o
drivers/video/backlight/lm3630a_bl.o
```

The host build used the repository's local Clang 23.1.5 package and an extracted `bc` binary under `/tmp/opencode`; all build outputs stayed outside both git worktrees. This verifies those upstream objects compile in this environment only. It does not validate the K2 display graph or enable a panel.

## Gate before preparing a K2 driver patch

1. Recover a K2-specific stock DTB through an already-authorized local artifact; do not probe a physical device for this offline task.
2. Derive and independently review K2 GPIO ownership/polarity and regulator dependencies.
3. Establish the K2 TC358762 register table and DSI mode from K2-specific source evidence.
4. Establish a no-HV link bring-up path and explicit PMIC pre-flight policy; keep high voltage disabled by default.
5. Validate kernel API compatibility and compile the opt-in driver against exactly Linux 6.12.
6. Only after these steps, add a K2-compatible node. Do not edit `gpio-reserved-ranges = <0 114>` as a shortcut.

Related research and full verification limits are in [`hw-discovery/docs/display/`](https://github.com/KontikiOS/hw-discovery/tree/eink-research/docs/display).
