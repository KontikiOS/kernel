# NEXT_HARDWARE_SESSION — supervised order of tests

Branch `integration/final-consolidation` (worktree `kernel-final`). These are future supervised steps, not authorization to boot.
The rebuilt candidates are **offline-verified only**. Wait for the designated hardware owner to release the device and for explicit operator approval. One experimental subsystem per boot.

Sources include `ts-audit@a786c59` and `qa/framework-audit@2a3ea0f`.
Build provenance: see `build/<profile>/manifest.json` (`integration_repo.head`) and the table in
[INTEGRATION_MANIFEST.md](docs/integration/INTEGRATION_MANIFEST.md).

## Rules for the whole session (from AGENTS.md / QA brief)
* RAM-only `fastboot boot`. **No** flash, erase, eMMC write, GPT change, VCOM or charging-limit change, firmware calibration.
* **Never** activate: HV (MAX17135), SMB2 active charging, active DVFS, deep idle, suspend, PSCI retention (`idle-safe` needs separate approval), E-Ink HV.
* Before each boot: image sha256 equals the table below; Android reachable (`adb shell getprop ro.build.version.incremental` = `13752`, model `Kon_Tiki2`); strict `fastboot getvar` check passes; watcher `sudo -n /usr/local/bin/kontikios-watch-ncm 3-3 --fastboot-quirk` running in the background.
* After each run: return to Android (`systemctl reboot` from Debian rootfs, `reboot-android` from initramfs), confirm `13752`.
* Save per run: `dmesg`, `/proc/interrupts`, `/sys/kernel/debug/regulator/regulator_summary`, `/sys/kernel/debug/gpio`, thermal zones, the profile's diag output, Android-return info. Device clock is wrong: timestamp with host UTC.
* Do not fix drivers during the session. Record reproducible defects.

## Global abort criteria (stop, power down to Android, report)
hang or no NCM within the M2 window; unexplained reboot; any thermal zone > 70 °C or rising > 5 °C/min at idle; any write to eMMC (`ro_guard` messages, block device appearing in a no-storage profile); PMIC/regulator over-/under-voltage or `fault` messages; lost USB contact; any E-Ink rail enabled in a profile where it is not expected; any sign of HV (`hv_on=1`, VCOM/VPOS/VNEG enabled); backlight lit unexpectedly; battery current/voltage out of range.

## Images
| # | Profile | sha256 | Status |
|---|---|---|---|
| 1 | `diag-touchscreen-l11` | `8b92efb4558ce83a918e34c97a9e77ba1246bc572cdf7465508e21aacaa8dcb5` | Legacy diagnostic; only l11 floor differs from the booted `3e1f5c94…` reference |
| 1b | `diag-touchscreen-l11-stockseq` | `e85de5d195b9178fdd6441bae1ef5077c34169c887e2cd78e9caae0f83b6fda5` | A/B only after Stage 1 and separate approval; changes GPIO/regulator order |
| — | `diag-touchscreen` | `17022eb598575e593ee7ef0a6349690637bcd8fa0ac5045e8355c3d469876d93` | Fixed enhanced diagnostics; outside this runbook pending review (QUP MMIO/runtime PM) |
| — | `diag-touchscreen-stockseq` | `84b9781060ab6765ee1ded7c3c8850afd506950f723f0c2ac308542498b283ed` | Fixed enhanced diagnostics + stockseq; outside this runbook |
| 2 | `experimental-dvfs-ro` | `59c89f1ef482e6d4187bc4e28d5616522bc6d5baf0d95a1f1d540130de8ccbbd` | unchanged |
| 3 | `eink-probe` | `3bbb288927671a7602210a6c94febb1ca3fde75aa55acd89c26cfa412c9f1887` | unchanged (bus only) |
| 4 | `experimental-touchscreen` | `dc61187f930d2cf34b3b4d4975d9e2f578e6f8c3242a032bd1fb9216a8e71b3a` | l11 1.80 V; ENXIO not fixed |
| 5 | `experimental-eink` | `eede80c8dcbd4970800174ef149202fdc1873280bece58e4bc9591c3c2cfbff0` | audit-hardened + l11 1.80 V |
| - | `integrated (STORAGE-HARDENED CANDIDATE)` | `7a4893e488966a9d9bdd4c296c43e799ab82c28d7b06a975d9b26ba9d6edf98d` | **NOT hardware-verified**: patch 0004 changed (CMD44/CMD6). Needs a hardware regression run (see below) |
| - | `integrated (historical baseline)` | `2059c73d01b56ce4e404e7bac4e28ba3d0746ff5e38d545e6cff028f746bf40f` | `VERIFIED_DEVICE` (QA 2026-12-14). Preserved with manifest in `qa-evidence/images/baseline-integrated-2059c73d/`. Use this for control runs |
| - | `storage-ro (candidate)` | `95b846b0563b4ec4663942e9430386010d65b06e159747e287acb721705a9f25` | not hardware-verified (patch 0004 changed); old `3b3600a2…` |
| - | `experimental-battery` | `ddba9260cc46960ae3c6d292f8ff4b792445450329d7d35e112f6d23b6b62b14` | separate approval |
| - | `charging-monitor` | `58e45fcd5a60aa88754fc4801cbe26efadaf832af8b2526162a18117555d147a` | separate approval |
| - | `idle-safe` | `1b1014be4ee80029da44438132eda3a0662e9cb6092581eacfc51488b033a7bc` | separate approval |
| - | `experimental-wireless` | `166e8bd0e523e9e6ec70d3a91a46a64c7774e2c1661aee1135fba48170d5c300` | suspend now OFF; separate approval |
| - | `experimental-audio` | `8b6939e40b90619c22bc584da2ae2d15f6efab8b886a79d1b9e94974132b18d4` | separate approval |
| - | `peripherals` | `670810d33cccc69f4b5bee9a5a6f15925230e827a86983d0bdeccc48315d3ff2` | unchanged |
| - | `base` | `f46ffef80d7df9e6f9da7c81bbadb2c4329fcb8294dae62c96f560cbd6f7e5e4` | unchanged |
| - | `recovery` | `1312ffdd1eaecb06a4eb8e7caf0a7eeb781bb9f0960907f530e23ae4bf093fd5` | control |

**Hardware regression required (storage).** The hardware-verified `integrated` image is `2059c73d…bf40f`. Branch `integration/final-consolidation` builds a different `integrated` (`7a4893e4…`) because patch 0004 now blocks CMD44 unconditionally and applies the CMD6 allowlist also to data-phase CMD6. It passed the QEMU adversary and the offline gate, but until it boots on the reader (RO guard `LOCKED`, `mmcblk1 (ro)`, HS400 ES, no `ro_guard blocked` for normal reads, 30-min soak, eMMC bytes unchanged) it must **not** be called hardware-verified. Run it as its own stage after the touchscreen stages; fall back to `2059c73d…` on any difference.

**Unsafe to boot / superseded:** `eac02140…`, `90f0f832…`, `4b55f613…` and any other image built with the pre-fix enhanced diagnostic. `eac02140…` has no verified boot evidence. See [the image inventory](docs/integration/INTEGRATION_MANIFEST.md#audit-freeze).

Notes for this consolidation: pm660_l11 floor is 1.80 V in every TOUCH/EINK profile (the `experimental-touchscreen`/`experimental-eink` images therefore differ from earlier builds). `CONFIG_SUSPEND` is off everywhere. The touchscreen hardware is currently assigned to a separate QA agent; do not start Stage 1 without coordinating.

## Order
Approve each stage separately after reviewing the previous result. A RAM-only experimental image can still affect hardware.

### Stage 0 — host and device preflight (no boot)
1. Clean `kernel-final` worktree; `python3 tools/kbuild/kbuild.py verify <profile>` for each image to be booted; `sha256sum` against the table.
2. ADB: `Kon_Tiki2`, `1`, `13752`; battery > 40 %; device on stable USB.
3. Strict fastboot check as in the QA procedure; `fastboot getvar` only, never `flash`/`erase`/`oem`.

### Stage 1 — `diag-touchscreen-l11` (FT5436 ENXIO)
* Compare boot, NCM and probe outcome with `3e1f5c94…`. Collect FT5436/EDT/I2C logs, IRQ counts and regulator summary; the legacy diagnostic logs reset timings and retries 0xA3 on identify failure. It does not read QUP MMIO or emit the enhanced `pre-iovcc` snapshots.
* Record ACK/NACK, reset and rail framework state; a regulator setpoint is not a voltage measurement. If USB/NCM stalls, abort; do not retry blindly.
* Return to Android. Only if Stage 1 is stable and NACK persists, review the result and request separate approval for `diag-touchscreen-l11-stockseq` as the one sequencing variable (Stage 1b).

### Stage 2 — `experimental-dvfs-ro` (read-only OSM/CPRh/PLL)
* Boot; run `tools/boot/dvfs-diag.sh` on device (or read `/sys/kernel/debug/kontiki2-dvfs/` in order efuse → osm-pwrcl → osm-perfcl → pll-* → cprh-*).
* Expected: efuse speed-bin candidate 3, OSM `dt_compare mismatched=0`, PLL lock bits set, CPRh `loop_en=1` with stable corners, `/sys/devices/system/cpu/cpufreq` still empty.
* Abort at the first hang, garbage or external abort; power-cycle to stock Android; do not retry blindly. **No active scaling, ever, in this session.**

### Stage 3 — `eink-probe` (stage H0e, bus only, nothing powered)
* Boot; expect `8-000b` and `8-0048` under `/sys/bus/i2c/devices/` (no driver bound).
* `regulator_summary`: no `epd_vddio`, no pm660l_l8 / pm660_l11 / pm660_s5 users. Frontlight 0/0.
* Abort: any E-Ink rail enabled, any GPIO of the E-Ink set driven.

### Stage 4 — `experimental-touchscreen` v-next (only if Stage 1 identified a cause and a fix was built offline)
Do **not** boot the current `experimental-touchscreen` expecting a fix: it contains 0019 + pinctrl only; the ENXIO is not addressed.

### Stage 5 — `experimental-eink` H1 (boot-only, `hv=0`, needs explicit approval + `docs/research/eink-bringup-runbook.md` H0..H1)
* Expected: K2 link probe (`285x1423 RGB888, DSI cmd mode, 2 lanes; bridge 8-000b, pmic 8-0048; hv=0, expected_dvr=-1`) or clean `-EPROBE_DEFER`; GPIO 93/106 held low; `epd_vddio`, V3P3 off.
* Abort: any HV rail, `hv_on`, VCOM, panel flashing, over-temperature. H3 (one `hv=0` modeset) and H5 (HV) are **separate** approvals and not part of this session.

### Not in this session without separate approval
`idle-safe` (PSCI retention, RTC), `charging-monitor`, `experimental-wireless`, `experimental-audio`, battery discharge run (current sign), E-Ink H3/H5, `integrated` soak repeat with SDHCI logging (defect D-1).

## Prerequisite / defect list carried over
* D-1 `mmc1: Reset 0x1 never completed` (integrated, 0.378 s, probe OK afterwards) — root cause open.
* D-4 FT5436 NACK — Stage 1.
* D-5 battery `current_now` nearly static (+3.4 mA); RRADC `usbin_i` scale unverified.
* Rails are known only as framework state, never measured.
