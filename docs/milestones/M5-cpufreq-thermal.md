# M5 — CPU Frequency Scaling, OPP, RPM-SMD, Regulators & Thermal Analysis

This milestone document records the offline source/DTB/disassembly analysis of **CPU frequency scaling (DVFS), OPP, RPM-SMD, clocks, regulators, and thermal management** on the **ONYX BOOX Kon-Tiki 2 (`SDM636`)**, plus the Stage-1 offline configuration prepared for verification.

## 1. Evidence Labels

- **`VERIFIED_DEVICE`**: Observed directly on the physical Kon-Tiki 2 (either stock Android `13752` or KontikiOS RAM-only Linux 6.12 boots).
- **`VERIFIED_SOURCE`**: Extracted directly from local Linux 6.12 sources (`artifacts/analysis/m3/inputs/linux-6.12`), stock factory DTB (`artifacts/analysis/m4/factory.dts`), stock `4.4.194` kernel image (`hw-discovery/artifacts/analysis/konos-stock-kernel.Image`), and `hw-discovery` docs.
- **`INFERRED`**: Derived by comparing downstream and upstream behavior, pending live hardware verification.
- **`UNKNOWN`**: Hardware register/fuse state not yet probed at RAM boot.

---

## 2. Root Cause of Current M2–M4 Power/OPP Warnings (`VERIFIED_SOURCE` + `VERIFIED_DEVICE`)

All M2–M4 RAM boots logged:

```text
cx: error -95: Failed to add OPP table for index 0
qcom-rpmpd remoteproc:glink-edge:rpm-requests:power-controller: probe with driver qcom-rpmpd failed with error -95
```

1. `tools/boot/mainline-probe.config` enables `CONFIG_PM=y`, `CONFIG_PM_GENERIC_DOMAINS=y`, and `CONFIG_QCOM_RPMPD=y`, while leaving `CONFIG_CPU_FREQ`, `CONFIG_CPUFREQ_DT`, `CONFIG_QCOM_CPR`, `CONFIG_MMC`, and `CONFIG_DRM` disabled.
2. `drivers/pmdomain/qcom/Kconfig` (`QCOM_RPMPD`) selects `PM_GENERIC_DOMAINS` and `PM_GENERIC_DOMAINS_OF`, **not** `PM_OPP`.
3. `drivers/opp/Kconfig` defines `CONFIG_PM_OPP` as a promptless boolean selected only by consumers (`CPUFREQ_DT`, `ARM_QCOM_CPUFREQ_NVMEM`, `QCOM_CPR`, `DRM_MSM`, `QCOM_ICC_BWMON`, etc.).
4. In `drivers/pmdomain/qcom/rpmpd.c`, `sdm660_rpmpds[SDM660_VDDCX]` (`pd.name = "cx"`) sets `set_performance_state = rpmpd_set_performance`. When `rpmpd_probe()` calls `of_genpd_add_provider_onecell()`, `drivers/pmdomain/core.c:2569-2575` calls `dev_pm_opp_of_add_table_indexed(&genpd->dev, 0)`. With `CONFIG_PM_OPP` unset, the stub in `include/linux/pm_opp.h:492-495` returns `-EOPNOTSUPP` (`-95`), aborting `qcom-rpmpd` probe.

Enabling `CONFIG_CPU_FREQ=y` + `CONFIG_CPUFREQ_DT=y` (which selects `CONFIG_PM_OPP=y`) resolves `-95` without touching any board hardware directly, because `drivers/cpufreq/cpufreq-dt-platdev.c` returns `-ENODEV` silently when `CPU0` lacks `operating-points-v2`.

---

## 3. Why Upstream Linux 6.12 Lacks SDM636/SDM660 CPU Frequency Scaling (`VERIFIED_SOURCE`)

### 3.1 Missing Device Tree Wiring & Cluster Numbering Inversion

- `arch/arm64/boot/dts/qcom/sdm630.dtsi` defines `CPU0..CPU3` (`cpu@100..103`, `capacity-dmips-mhz = <1126>`) and `CPU4..CPU7` (`cpu@0..3`, `capacity-dmips-mhz = <1024>`).
- `sdm660.dtsi` changes compatibles to `"qcom,kryo260"`, sets `capacity-dmips-mhz = <1024>` on `CPU0..3` (`cpu@100..103`) and `<640>` on `CPU4..7` (`cpu@0..3`), and **explicitly executes `/delete-property/ operating-points-v2;` on all eight CPUs**.
- `sdm636.dtsi` comments: *"636 is basically a 660 except for different CPU frequencies, Adreno 509 instead of 512 and lack of turing IP. These differences will be addressed when the aforementioned peripherals will be enabled upstream."*
- **Critical numbering inversion vs. stock DTB (`VERIFIED_SOURCE`):**
  - Stock `factory.dts`: `cpu@0..3` is **silver/power** (`cluster0`, `efficiency = 1024`), and `cpu@100..103` is **gold/perf** (`cluster1`, `efficiency = 1638`).
  - Mainline `sdm630.dtsi` / `sdm660.dtsi`: `CPU0..CPU3` maps to `cpu@100..103`, and `CPU4..CPU7` maps to `cpu@0..3`. Any future OPP assignment must match `reg = <0x0 0x0..0x3>` (silver) vs `<0x0 0x100..0x103>` (gold), not logical 0/4 indices blindly.

### 3.2 Hardware DVFS Architecture (OSM + CPRh vs. Upstream Drivers)

| Subsystem | Upstream Linux 6.12 Status (`VERIFIED_SOURCE`) | Kon-Tiki 2 Stock Hardware (`VERIFIED_SOURCE` in `factory.dts` & `4.4.194` `Image`) |
|---|---|---|
| CPU clock / DVFS engine | **Absent.** `qcom-apcs-ipc-mailbox.c` sets `.clk_name = NULL` for `"qcom,sdm660-apcs-hmss-global"`; no `clk-cpu-osm` driver exists; `hfpll.c` has no `sdm636`/`sdm660`; `qcom-cpufreq-hw.c` only targets `qcom,cpufreq-hw` / `qcom,cpufreq-epss` (`reg_freq_lut=0x110`, `reg_volt_lut=0x114`, `reg_perf_state=0x920`) and requires firmware pre-enable (`reg_enable & 0x1`). `qcom-cpufreq-nvmem.c` excludes `sdm630/636/660`. | `qcom,clk-cpu-660@179c0000` (`compatible = "qcom,clk-cpu-osm"`), using OSM (`0x179c0000`, size `0x4000`), `pwrcl_pll` (`0x17916000`), `perfcl_pll` (`0x17816000`), `apcs_common` (`0x179d1000`), efuse (`0x00784130`), and `qcom,msm-cpufreq`. Stock `4.4.194` (`0xb6b000..0xb6e000`) logs `"Performing additional OSM setup due to lack of TZ for cluster=%d"` and writes OSM policy/LUT offsets (`0x004..0x08c`, `0x300..0x43c`, cluster stride `0x1000`), differing from `qcom-cpufreq-hw` v1. |
| CPU voltage / CPRh | **Absent.** `drivers/pmdomain/qcom/cpr.c` only supports `"qcom,qcs404-cpr"`. Upstream `lavender`/`nile` DTS document PM660 `S1A/S2A/S3A` as managed by CPRh + OSM HW. | `cprh-ctrl@179c8000` (`apc0`, 8 corners `588–1068 mV`) & `cprh-ctrl@179c4000` (`apc1`, 7 corners `588–1068 mV`), `compatible = "qcom,cprh-sdm660-kbss-regulator"`, closed-loop enabled, fuse base `0x784000`. |
| Speedbin & OPPs | **Absent.** `qfprom@780000` only defines `qusb2_hstx_trim` (`0x243`) and `gpu_speed_bin` (`0x41a2`). | Efuse at `0x784130`; **Kon-Tiki 2 silicon (`VERIFIED_DEVICE` in stock Android):** `speedbin3` (`633.6, 902.4, 1113.6, 1401.6, 1536.0, 1612.8 MHz` on `cpu0..3`; `1113.6, 1401.6, 1747.2, 1804.8 MHz` on `cpu4..7`; `300 MHz` index 0 filtered). |
| RPM-SMD / Clocks / Interconnect | **Present upstream:** `qcom,rpm-sdm660`, `rpmcc-sdm660`, `gcc-sdm660`, `mmcc-sdm660`, `gpucc-sdm660`, `qcom,sdm660-rpmpd`, `qcom,sdm660-{a2noc,bimc,cnoc,gnoc,mnoc,snoc}`. | Same hardware addresses & RPM transport (`qcom,glink-smd-rpm`, `rpm_requests`). |
| RPM Regulators | **Present upstream:** `qcom,rpm-pm660-regulators`, `qcom,rpm-pm660l-regulators`. | Stock defines `pm660_s4/s5/s6`, `pm660_l1..l3,l5..l15,l17,l19`, `pm660l_s1/s2/s3(cx)/s5(mx)`, `pm660l_l1..l10`, `pm660l_bob`. (`pm660_s1..s3` are absent from RPM.) |
| Thermal (`tsens-v2` & PMIC) | **Present upstream:** `tsens@10ae000` (`TM`/`SROT` `0x10ae000`/`0x10ad000`, `#qcom,sensors = <14>`), `thermal-zones` (`aoss`, `cpuss0/1`, `cpu0..3`, `pwr-cluster`, `gpu`), `pm660_temp` + `pm660_adc` (`ADC5_DIE_TEMP` & thermistors), `pm660l_temp`. (`cpu*-thermal` lacks `cooling-maps` because CPUs lack DVFS; `qcom/lmh.c` has no `sdm660` compatible.) | Stock uses `tsens@10ad000` (14 sensors), `qcom,msm-thermal` (115 C reset / 70 C limit), `qcom,lmh_v1` (IRQ 134) + `limits-dcvs@0/1` (IRQ 37/38), `pm660_temp`/`pm660l_temp`, and `pm660_adc` thermistors (`xo_therm`, `msm_therm`, `emmc_therm`, `pa_therm0/1`, `quiet_therm`). |

---

## 4. Phased M5 Bring-Up Plan (Strict Subsystem Isolation)

### Stage 1 — RPM-SMD / `PM_OPP` / Verified Regulators / Thermal (`opp-thermal`)

- **Files:** [`tools/boot/opp-thermal.config`](../../tools/boot/opp-thermal.config), [`tools/boot/sdm636-onyx-kontiki2-opp-thermal.dts`](../../tools/boot/sdm636-onyx-kontiki2-opp-thermal.dts), [`tools/boot/opp-thermal-diag.sh`](../../tools/boot/opp-thermal-diag.sh), [`tools/boot/test_opp_thermal.py`](../../tools/boot/test_opp_thermal.py).
- **Reproducible offline build (`VERIFIED_SOURCE`, `LLVM=1`, `clang 23.1.5`):**
  - `Image` SHA-256: `7c96faa31bfcce9d2831f8cfe1b8cbacfab612cc891defae7dd9eb434cc0d22b`
  - `board.dtb` SHA-256: `2c004bc4cde3e99c4d6e18a5cbf5652c5961d1d82165e1263a58d2d500333b67`
  - `boot/konos-mainline-probe.img`: `4,808,704` bytes, SHA-256 `32050ead7631bdd3bb20cd3ebf849224389da74d42b7bad30b1c555832a89844`
  - Verified `vmlinux` symbols via `llvm-nm`: `rpmpd_probe`, `tsens_probe`, `qpnp_tm_probe`, `adc5_probe`, `cpufreq_dt_platdev_init`.
- **Hardware verification (`VERIFIED_DEVICE`, 2026-12-13T20:15:00Z–20:16:30Z):**
  - `fastboot -s usb:3-3 boot` of `opp-thermal-build/boot/konos-mainline-probe.img` (`32050ead...`) reached USB NCM SSH (`1d6b:0104`) in 2 s (`20:15:20Z`), Debian 13.8 systemd at `20:15:54Z`, with `0` failed systemd units and `3100000.pinctrl` bound to `sdm660-pinctrl` (`<8 4>` preserved).
  - **`qcom-rpmpd` `-95` error eliminated:** Both `cx: error -95: Failed to add OPP table for index 0` and `qcom-rpmpd ... failed with error -95` disappeared from `dmesg`; `qcom-rpmpd` bound to `remoteproc:glink-edge:rpm-requests:power-controller`, exposing `cx`, `cx_ao`, `cx_vfl`, `mx`, `mx_ao`, `mx_vfl`, `ssc_cx*`, `ssc_mx*`, `usb_30_gdsc` (`on`, `a8f8800.usb`), `ufs_gdsc`, and `pcie_0_gdsc` in `/sys/kernel/debug/pm_genpd/pm_genpd_summary`.
  - **All 11 thermal zones active with live calibrated readings:** `aoss-thermal` (`32100`), `cpuss0-thermal` (`31100`), `cpuss1-thermal` (`31100`), `cpu0..3-thermal` (`30500`, `31800`, `32100`, `32700`), `pwr-cluster-thermal` (`32400`), `gpu-thermal` (`33100`), `pm660l-thermal` (`37000`), and `pm660-thermal` (`26971` mC).
  - **PM660 VADC (`800f000.spmi:pmic@0:adc@3100`) active:** `die_temp` (`26971`), `emmc_therm` (`26238`), `msm_therm` (`28165`), `quiet_therm` (`26513`), `xo_therm` (`26192`), `vph_pwr` (`4431264` uV), `vref_1p25` (`1250152` uV), `vcoin` (`6522` uV), `ref_gnd` (`0` uV); `pa_therm0/1` read `-40000` (unpopulated on Wi-Fi-only e-reader).
  - **Regulators, clocks & NVMEM verified:** `s2` (`1.050 V`), `s4` (`1.805 V`), `l1` (`0.800 V`), `l7` (`2.700 V`), `bob` (`3.300 V`), `l10` (`1.780 V`), `l13` (`1.780 V`) all `enabled`; `gcc`/`rpmcc` clocks (`xo_board` 19.2 MHz, `pcnoc_a_clk`, `gcc_usb_*`) active; `qfprom0` exposed at `780000.qfprom`.
  - **Runtime CPU topology confirmed:** Because bootloader enters on MPIDR `0x0`, Linux enumerates logical `cpu0` as Silver (`core_id=0`, `cpu_capacity=640`), `cpu1..4` as Gold (`core_id=0..3`, `cpu_capacity=1024`), and `cpu5..7` as Silver (`core_id=1..3`, `cpu_capacity=640`). `/sys/devices/system/cpu/cpufreq/` and `cooling_device*` are empty as expected until Stage-2 OSM/CPRh support is added (`0x179c0000` unclaimed in `/proc/iomem`).
  - Clean reset via [`tools/boot/ssh_reboot_android.sh`](../../tools/boot/ssh_reboot_android.sh) (`20:16:04Z`) returned stock Android ADB `Kon_Tiki2 / 1 / 13752` at `20:16:30Z` with `quirks` empty and watcher exit `0`.

### Stage 2 — SDM636 CPU Frequency Scaling Driver Work (Next Step Beyond Mainline Config)

Because upstream Linux 6.12 has no SDM636/SDM660 OSM/APCS CPU clock or CPRh driver, achieving working `/sys/devices/system/cpu/cpufreq/policy*` requires:
1. Read-only inspection of efuse `0x784130` (`speedbin`) and `0x179c0000` OSM `REG_ENABLE` / PLL state at RAM boot to confirm what XBL/ABL leaves initialized (`UNKNOWN`).
2. Implementing or porting an SDM636/SDM660 OSM (or APCS HFPLL + CPRh corner) clock/cpufreq provider bound to `0x179c0000`, `speedbin3` OPPs (`cpu@0..3` up to `1612.8 MHz`, `cpu@100..103` up to `1804.8 MHz` — observing `sdm630.dtsi`'s swapped `CPU0..3`/`CPU4..7` numbering), and attaching `cooling-maps` on `cpu*-thermal` and `pwr-cluster-thermal`.
