# M2 — Hardware RAM-Boot Procedure, Safety Checks & Recovery

> [!CAUTION]
> **Historical safety stops — do NOT re-run previously tested diagnostic images blindly:**
> - **`diag-ng0-defergcc-v4`** (`2026-12-12 20:51:18 UTC`): [deferring GCC alone](M2-evidence.md#defer-gcc-only) still produced `05c6:900e` at +89.88 s. Do not repeat. Verify stock Android after Power recovery.
> - **`diag-ng0-presubsys-v4`** (`2026-12-12 20:25:37 UTC`): [levels 0–3 only](M2-evidence.md#split-before-subsys), `05c6:900e` at +89.88 s, no Android in 120 s. Recover stock Android before any further physical work. Do not repeat.
> - **`diag-ng0-predev-v4`** (`2026-12-12 20:13:11 UTC`): [no Android in 75 s, then `05c6:900e`](M2-evidence.md#stop-before-device-initcalls). Do not repeat. Recover and verify stock Android first. For future initcall probes observe at least 120 s when Android does not return: the old 75 s window misses this transition.
> - `diag-ng0-init-v4` (`2026-12-12 15:53:51 UTC`) did not return Android or bring up USB NCM within `170 s` and enumerated USB `05c6:900e` (`t=89.88 s`); manual Power reset restored stock Android (`15:57:58 UTC`). Do not re-run until the post-`start_kernel` halt is isolated and >100 s host NCM capture is ready.
> - `diag-sctlr-roundtrip-v4` (`2d6a4c74...`), `diag-sctlr-noi-v4`, `diag-sctlr-noc-v4`, and `diag-post-mmu-v4` all stalled within 75 s on physical hardware and must **not** be repeated.
> - Positive marker controls (`diag-sctlr-nom-v4` `26.18 s`, `diag-idmap-ng0-v4` `26.68 s`, `diag-ng0-pre-ret-v4` `25.29 s`, `diag-ng0-post-ret-v4` `26.22 s`, `diag-ng0-post-map-v4` `25.21 s`, `diag-ng0-high-v4` `26.28 s`, `diag-ng0-start-v4` `26.26 s`) already succeeded and need no repetition.

See [completed inline controls](M2-evidence.md#virtual-reset-markers) and the [probe ledger](M2-ram-bringup.md) before selecting a new checkpoint. Do not repeat completed probes. After `cpu_uninstall_idmap()`, use a virtual marker, never the `params` physical `br x27`. Validate each image in QEMU first.

The next physical control is `maskall`: [all 180 initcalls with the
TLMM mask](M2-evidence.md#all-initcalls-with-the-tlmm-mask). Only after
that returns stock Android, consider `maskinit` with a 170 s observer
and host NCM capture ready before boot.

## Host Prerequisites & Pre-Boot Protocol

1. Require `adb`, `fastboot` (`37.0.1-android-tools`), `timeout`, and a reliable data USB cable with only **one** Android/Fastboot device connected and the owner ready to perform manual Power recovery if needed.
2. Verify boot image SHA-256 and baseline stock Android state over ADB (`Kon_Tiki2`, `sys.boot_completed=1`, build `13752`):
   ```bash
   printf '%s  %s\n' "${EXPECTED_SHA256:?Set the reviewed new image digest}" konos-mainline-probe.img | sha256sum -c &&
   timeout -k 1s 5s adb -d get-state &&
   timeout -k 1s 5s adb -d shell 'getprop ro.product.device; getprop sys.boot_completed; getprop ro.build.version.incremental'
   ```
   Stop unless the output is `OK`, `device`, `Kon_Tiki2`, `1`, `13752`. Identical filenames do not identify images.

3. Pin `target` to the physical USB port of the single Kon-Tiki 2 (for example `target=usb:3-3` on the current host). Never copy a port number from another host. Stop if the port changes or is ambiguous. Check the current shell's `id -Gn` for `adbusers` before rebooting; on this host a new group session was needed even though the account already belonged to the group.
4. **USB LPM Host Quirk (`18d1:d00d:k`):** On this Linux host, consecutive `fastboot getvar` operations required temporary USB quirk `18d1:d00d:k` (`quirks=0x400`) configured **before** Fastboot enumerates (disabling LPM after connection failed). Restore default host USB quirks after testing.
5. **Single-Process Fastboot Verification:** Enter Fastboot (`timeout -k 1s 5s adb -d reboot bootloader`) and query both `unlocked` and `product` in **one** `fastboot` invocation (two separate `getvar` invocations in sequence fail on the second command on this ABL; note `fastboot 37.0.1` can exit `0` even on remote command failure, so validate stdout strictly):

   ```bash
   check_fastboot() (
     shopt -u nocasematch
     local reply rc=0
     local expected=$'^unlocked: yes\nproduct: sdm660\nFinished[.] Total time: [0-9]+[.][0-9]+s$'
     reply=$(timeout -k 1s 5s fastboot -s "${target:?Missing Kon-Tiki 2 USB port}" \
       getvar unlocked getvar product 2>&1) || rc=$?
     printf '%s\ngetvar exit: %d\n' "$reply" "$rc"
     if (( rc == 0 )) && [[ $reply =~ $expected ]]; then
       echo 'Pre-boot checks passed'
     else
       echo 'STOP: do not load boot image' >&2
       return "$((rc == 0 ? 1 : rc))"
     fi
   )
   check_fastboot
   ```

## Executing One RAM-Only Probe

Only after `Pre-boot checks passed` in this session, recheck the new image digest and the same Fastboot connection. Never combine partial results across sessions. Run **one** `fastboot boot` command (never use `flash`, `erase`, `oem`, or AVB modifications):

```bash
timeout -k 2s 25s fastboot -s "${target:?Missing Kon-Tiki 2 USB port}" boot ./konos-mainline-probe.img
```

Note that `Sending ... OKAY` and `Booting ... OKAY` confirm only USB/Fastboot protocol transfer, not Linux kernel execution. Leave USB connected and monitor for ADB return or USB NCM (`1d6b:0104`, `192.168.249.2:8080`, 100 s watchdog in `tools/boot/ram-init.sh` — note marker-only probes without full init skip NCM/100 s and return in ~25–27 s).

## Recovery Workflow

- Record UTC, SHA-256, both Fastboot results, exit status, USB transitions and time to **verified ADB** from command completion. Historical observation windows were 75 s for early markers and 170 s for the full kernel. A short marker timeout would miss the 100 s `/init` reboot timer.
- A USB ID alone is not success. For a full probe, require the [HTTP marker](M2-evidence.md#what-would-prove-init) separately from the return to Android. On loss of contact recover Android first; never retry the image to collect a missing observation.
- **If stuck in Fastboot on the same port:** run `timeout -k 1s 5s fastboot -s "$target" reboot`.
- **If USB drops (`05c6:900e` or silent hang):** hold **Power ~20 s** to force hardware reset, release, wait a few seconds, then press **Power ~3 s** to boot back into stock Android, and verify `Kon_Tiki2` / `sys.boot_completed=1` / `13752` via ADB before attempting anything else. Never blindly re-upload a failed image in the same session.
