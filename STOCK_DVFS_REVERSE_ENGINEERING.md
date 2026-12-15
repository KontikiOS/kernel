# Stock 13752: от boot.img до DESIRED

## Идентичность (VERIFIED_OFFLINE)

`integration/pins.json:44–50` → `stock-geometry.img` (официальный boot,
12 973 352 B). SHA-256:

```
bfb6f6e53c33ca32d488510dde49cc7be3fd5b6cf6bb78e3ededebf21782c1be  OTA
c7ca649bd58b234359d5d9fd68ce95eeb155a749f7f20c6ff51a1635e9010fc4  OTA + нули до 64 MiB
13980d0b2c3922fd9cc726cb189173616e3c39f3305852d7212af331cb49a412  Image
f41ce09a488883e0ec7df9433340e401c29bb9b4562c26edbe38330a796d4f12  DTB
499be4a6a7fb27c1f87d8fc33fe1aa06addae2cdffb13bc6bb8ce2bf61164066  DTS
80edaf96c733b2000c62c36cd2723dcff4ec6dd308c98a4312443eb97781a342  ELF с восстановленными символами
```

Это объясняет разницу двух boot hashes без предположения о другом ядре.
См. `edl-discovery@ebf15286:EDL_RECOVERY_REPORT.md:63`. Payload с +4096,
12 965 103 B, последние 300 808 B — единственный FDT. `gzip -dc` предшествующей
части и `cmp` обеих частей с `../hw-discovery/artifacts/analysis/`
(`konos-stock-kernel.Image`, `konos-boot-dtbs/dtb-01.dtb`) совпали.
`dtc -q -I dtb -O dts` совпал с `konos-stock-boot-dtb.dts` и `m4/factory.dts`.
Строка Image +0xee0068: `4.4.194-perf-g59cec5a-dirty #240`; это не
доказательство тождества какому-либо публичному дереву.

## Трасса (VERIFIED_SOURCE)

`nm -n` и `llvm-objdump -d --no-show-raw-insn` для
`/home/pestix/tmp/opencode/vmlinux.elf`. Ниже и в связанных документах
**S:xxxxxx** — VA `0xffffff8008xxxxxx`, смещение Image = `xxxxxx - 0x80000`.
`cmp` секций ELF `.kernel` (offset 0x240, size 0x1783d38) и `.kernel2`
(0x1783f78, 0x369160) с Image от 0 и 0x1e3d6a8 соответственно.
Имена — ориентиры, вывод проверен по адресам, литералам и вызовам.

| S | Участок успешного пути / наблюдение |
|---|---|
| 596228, 596314, 5969f0…596c54, 5971b8…597e54, 5988d4 | `cprh_kbss_regulator_probe`: fuse, interpolation, limits, quotients → `cpr3_regulator_register`; детали в [CPRh](CPRH_ARCHITECTURE.md) |
| bebd88, bebe0c/44, bec53c…60, bec694…bc, becabc/b08 | `clk_cpu_osm_driver_probe`: clocks, `osm-no-tz` (Image +15f0d4c), stride `<<13`, два regulator handles |
| becc1c…68, becc94…e0 | Два `ldr w` с начала одноимённых ресурсов DT, `lsr #29` в обоих случаях, `v0`; `clk_osm_get_lut` be9fd4, вычитание единицы из VC bea164 |
| becd0c…54, becd7c/a8, bece1c…54 | `regulator_list_corner_voltage(vc+1)/1000`, crossover, cycle counters, **оба** вызова `clk_osm_setup_hw_table`; не внутри no-TZ ветки |
| bece88…bed434, bed440…46c | CC/LLM, `setup_fsms`, условный `do_additional_setup`, затем независимо `program_mem_acc_regs` и `apm_vc_setup` |
| bed480…4f4, bed554…59c | debug IRQ; отдельная проверка `osm-pll-setup` (Image +15f14d5); CCF provider |
| bed5bc…674, bed6e0…6f4, beb9c4…bb90, bed708…770 | AUX request 300 MHz, OSM 200 MHz, оба init requests 300 MHz; enable через online CPU clocks, запрос boot rates. Для обычного compatible значения в Image +20665d0 (два LE64) 1401600000 / 1747200000 Hz, не SDM630 override. Это **не** замер начальной частоты firmware |
| bed80c/854, bed898/a0 | `add_opp`, дочерние платформенные устройства, callback счётчика |
| c313cc…c31540, a22fc4, a22ecc/dc | `cpufreq_parse_dt`: round + пропуск повторов; `msm_cpufreq_target` → `set_cpu_freq` → `clk_round_rate`/`clk_set_rate` |
| be9e64…9fac, be974c…76c | Выбор строки по rate и core count, опциональный LLM override, `str` индекса, `ldr` из base+0 для завершения доступа. `recalc_rate` индексирует software table по DESIRED **без проверки границ**. Нет ожидания MET |

## Дифференциальная проверка

**VERIFIED_OFFLINE:** [проверка](tools/boot/check_sdm636_power.py) сопоставила
все 8 таблиц с новым DTB профиля. Stock DTS:4448–55 и 4505–12.
Числа ниже — частоты разрешённых политикой состояний, не замер MHz.

| bin | Silver: строк / max MHz | Gold: строк / max MHz |
|---|---|---|
|0|8 / 1843.2|7 / 2457.6|
|1|8 / 1843.2|7 / 2208|
|3|7 / 1612.8|5 / 1804.8|
|4|8 / 1843.2|5 / 1958.4|

Только bin 3 даёт обе [наблюдавшиеся политики](docs/milestones/M2-ssh-debian.md)
(M2 строки 475–487, **VERIFIED_DEVICE**, унаследовано). Silver HW 1…6:
633.6, 902.4, 1113.6, 1401.6, 1536, 1612.8; Gold HW 1…4: 1113.6,
1401.6, 1747.2, 1804.8. HW 0 отсутствует в списках запросов.
**INFERRED:** bin экземпляра 3; sysfs не является чтением fuse.
В [Xiaomi SDM636](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/arch/arm64/boot/dts/vendor/qcom/sdm636.dtsi#L13-L19)
ID 345 наследует [SDM660:1295,1332](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/arch/arm64/boot/dts/vendor/qcom/sdm660.dtsi#L1295-L1338)
с теми же bin 3 tuples. [SDM630:1147](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/arch/arm64/boot/dts/vendor/qcom/sdm630.dtsi#L1147-L1218)
имеет другой compatible и набор bins. В [Wahoo 4.4](https://android.googlesource.com/kernel/msm/+/ff8bddbea588adfeb3e9cbe8a268b40df4d52838/drivers/clk/qcom/clk-cpu-osm.c#227)
PWR mask даже равен нулю. Выбран вариант по двум stock `lsr`, не по имени файла.
