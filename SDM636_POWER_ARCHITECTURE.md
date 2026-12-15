# SDM636 rev1 · Kon-Tiki 2 · native DVFS, Linux 6.12

**BLOCKED — активные переходы.** После инициализации stock действительно
запрашивает индекс, а не задаёт частоту PLL и напряжение двумя программными
операциями. Но сам stock Linux заполняет LUT и настраивает CPRh **даже при
отсутствии `qcom,osm-no-tz`**. Доказательств такого же состояния на входе
в native Linux нет. Это два разных контракта: подготовка и исполнение.

## Домены

| Домен | HW ID (`reg`/MPIDR affinity) | stock logical / MIDR part | Linux 6.12: метки DT → наблюдавшиеся logical | capacity-dmips-mhz | OSM / CPRh |
|---|---|---|---|---:|---|
| 0 Silver / PWR | 0…3 | 0…3 / 0x801 | CPU4…7 → 0,5,6,7 | 640 | 179c0000 / apc0 179c8000 |
| 1 Gold / PERF | 100…103 hex | 4…7 / 0x800 | CPU0…3 → 1…4 | 1024 | 179c2000 / apc1 179c4000 |

**VERIFIED_SOURCE:** stock DTS 17–344, 3677–80, 4440–4512, 7599–7727;
[6.12 sdm630.dtsi](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm630.dtsi#L52-L218)
и [sdm660.dtsi](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm660.dtsi#L88-L134).
Два L2, два clock ID (1,2), два общих для четырёх ядер набора частот,
отдельные PLL и APC; общие XO, AUX, APCS common, fuse row, MX и пути к памяти.
PSCI CPU, L2/cluster и CCI sleep levels не равны двум частотным доменам.
**VERIFIED_DEVICE, унаследовано**, не новый тест: `hw-discovery@41417fcc`
`docs/hardware/soc.md:3–11` (implementer 0x51), [M5 §4](docs/milestones/M5-cpufreq-thermal.md)
и `cpu-iomem.txt`: `pkg=0` у всех восьми. Ни package, ни номер CPU, ни
`core_id` по отдельности не выделяют policy. Capacity — относительный
коэффициент производительности, не измеритель MHz; после включения cpufreq
проверить нормализацию с максимумом каждой policy и отдельно thermal pressure.

## Тракт управления

**VERIFIED_SOURCE**, ссылки и адреса в [разборе stock](STOCK_DVFS_REVERSE_ENGINEERING.md):

1. CPRh KBSS превращает fuse + DT в диапазоны, цели RO и калиброванные
   corners; OSM получает соответствие frequency/VC/initial mV, данные
   переключения PLL, APM и MEM-ACC. Linux настраивает также CC, LLM и FSM.
2. `msm_cpufreq` → CCF → индекс DESIRED. LMH, число активных ядер и
   аппаратные FSM могут изменить результат. **INFERRED:** sequencer
   координирует clock mux/PLL и запрос VC к CPRh → SAW → PMIC; точные
   внутренние фазы, аварийное откатывание и фактические rails **UNKNOWN**.
3. RPM-SMD не является CPU voltage API. [rpmpd.c:847](https://github.com/torvalds/linux/blob/v6.12/drivers/pmdomain/qcom/rpmpd.c#L847-L862)
   предоставляет CX/MX/SSC, не APC. `PM_OPP` нужен также genpd
   (`drivers/pmdomain/core.c:2570`). В M5 его включение убрало `-95`,
   появилось 11 thermal zones, но не CPU policies и не cooling devices.
   `tools/boot/dts/kontiki2-regulators.dtsi` не задаёт CPU S1A–S3A.

**VERIFIED_SOURCE — поправка M5:** в 6.12 [gcc-sdm660.c](https://github.com/torvalds/linux/blob/v6.12/drivers/clk/qcom/gcc-sdm660.c#L634-L694)
уже есть `HMSS_GPLL0_CLK_SRC` (300/600 MHz), `HMSS_RBCPR_CLK_SRC` (19.2 MHz)
и `GCC_HMSS_RBCPR_CLK` (стр. 1642, 2346, 2395–97); probe разрешает
аппаратное отключение HMSS AHB во сне (2470). Не хватает связки с OSM,
а не всех родителей. Не переносить номера clock ID из vendor DT.

## Результаты

[Регистры](OSM_REGISTER_MAP.md) · [CPRh](CPRH_ARCHITECTURE.md) ·
[Владение и сон](FIRMWARE_POWER_OWNERSHIP.md) · [Драйвер](DVFS_DRIVER_DESIGN.md) ·
[Риски](DVFS_SAFETY_ANALYSIS.md) · [P0–P8](DVFS_HARDWARE_VALIDATION_PLAN.md) ·
[Гипотезы и воспроизведение](DVFS_RESEARCH_LEDGER.md).
