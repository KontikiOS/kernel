# CPRh KBSS: три разных пространства индексов

**VERIFIED_SOURCE:** [stock S](STOCK_DVFS_REVERSE_ENGINEERING.md), DTS
7599–7727. apc0/PWR `179c8000`, apc1/PERF `179c4000`, размер 0x4000
каждый, thread 0, `core_clk`, fuse_base `784000`. Supply phandles d5/d6
дают **номера corners**, не физические 1–8 µV. Обозначения:
[K: KBSS](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/regulator/cprh-kbss-regulator.c#L194),
[C: CPR3](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/regulator/cpr3-regulator.c#L1092),
[U: util](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/regulator/cpr3-util.c#L195),
[binding](https://android.googlesource.com/kernel/msm/+/ff8bddbea588adfeb3e9cbe8a268b40df4d52838/Documentation/devicetree/bindings/regulator/cprh-kbss-regulator.txt#55).

## Реконструкция, не параметры для записи

1. **VERIFIED_SOURCE:** S:5969dc…6a60, Image +f63f48 (LE32 triples):
   row 38 bits 29…31 → `784130[31:29]` обоим, row 71 bits 28…30 →
   CPR fusing revision. `combo = rev + 8*bin`, S:596c48–54 допускает
   0…39; DT обнуляет 16…23. Это не OSM `v0`. Wahoo
   [лимит 16](https://android.googlesource.com/kernel/msm/+/ff8bddbea588adfeb3e9cbe8a268b40df4d52838/drivers/regulator/cprh-kbss-regulator.c#83)
   исключил бы bin 3 и отвергнут.
2. **VERIFIED_OFFLINE:** совпали байт в байт все 40 описателей K
   `sdm660_kbss_*_param` для двух контроллеров × пяти fuse corners.
   Метод: для каждого `{{...}}` в порядке PWR→PERF упаковать сегменты
   `(row,start,end)` как три LE32, добить нулями до ширины; сравнить
   десять записей с Image. Это **карта**, не содержимое eFuse.

   | K | Image offset | segments/record | вызов S |
   |---|---|---:|---|
   | init_voltage:245 | f63f98 | 2 | 596b00 |
   | target_quot:295 | f64088 | 3 | 596b3c |
   | ro_sel:195 | f641f0 | 3 | 596b70 |
   | quot_offset:345 | f64358 | 3 | 596bc0 |

3. **VERIFIED_SOURCE:** U:195,244 складывает сегменты младшими вперёд,
   signed magnitude, reference ± steps × 10 mV (6 bits, S:59742c–54).
   Затем corrections, неубывание, interpolation по frequency/fmax,
   clamp/round, APM, MEM-ACC, scaled ceiling, floor range (S:5974d4–77a8).
   Шаг rail 4 mV, base 400 mV, **не** шаг fuse. Пять опорных точек
   → 8/7 функциональных corners, fmax map 2/3/4/5/8 против 2/3/4/6/7.
   Исходные DT окна в mV: PWR floors 588/588/596/652/712/744/784/844,
   ceilings 724/724/724/788/868/1068/1068/1068; PERF floors
   588/596/652/712/744/784/844, ceilings 724/724/788/868/988/988/1068.
   Нельзя выдавать их за OPP.
4. **VERIFIED_SOURCE:** RO selection, quotient offset, scaling и closed-loop
   corrections независимы от одной таблицы mV (S:597a54…7e54). В PERF bin 3
   верхний fuse corner для quotient — TURBO, не TURBO_L2 (K:1607,
   S:5977f8…781c→7868 вместо 7880). `continue` в K:1066 само по себе
   пропускает логирование **после** преобразования, не удаляет corner.
5. **VERIFIED_SOURCE:** `list_corner_voltage` возвращает **ceiling**
   (C:4301, S:58844c–70, stride 0xc8, field +4). Именно DT-флаг
   `cpr-scaled-open-loop-voltage-as-ceiling` заставляет скопировать +8 в +4
   (U:1301, S:591a74–78), затем stock делит на 1000. Это не telemetry.
   Проверять отрицательные ошибки до деления, не копировать слепо X.

## Что исполняет hardware

**VERIFIED_SOURCE:** C:224–257,1092–1178,1283–1396, S:58e5c8…6b8,
58ea3c…68. `+3a00+4*i` = init/floor `[7:0]/[15:8]` в шагах от base,
`[24:16]` ceil((target−base quotient)/4), `[28:25]` RO, bit29 open-loop
override. `+3aa0` bit0 — интерфейс OSM, также base, delay и multiplier.
`+04` bit0 loop, `+08` bit0 busy и `+7f8` bit4 HW closed-loop разрешение
не взаимозаменяемы. S:5884cc…58857c (`cprh_regulator_get_voltage`)
берёт mutex, при необходимости включает clock, читает
`+3aa4[5:0]`, возвращает corner+1, не измеренное напряжение.

**VERIFIED_OFFLINE:** bin 3 использует лишь первые 7/8 и 5/7 functional
corners. K:1453 добавляет отдельный APM crossover (`proc_freq=0`,
open-loop; S:598594…5bc). При stock APM 872 mV, hysteresis 20 mV, без
дополнительного MEM-ACC corner, ожидаемый HW ID crossover **8/7**, а не
длина LUT **7/5** (вывод из K и `regulator_count_voltages`, не readback).
Порог смены MX/APC ищется по калиброванным значениям, не по номеру строки.

**INFERRED:** SAW обслуживает PMIC-запросы (C:1350–1396, DT
`cpr-saw-use-unit-mV`, panic L2 SAW4 PMIC_STS `17912c18/17812c18`).
[Lavender](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm660-xiaomi-lavender.dts#L225-L230)
называет S1A/FTAPC0, S2A/FTAPC1 и S3A/HFAPC1; разводка ONYX **UNKNOWN**.
DT запрашивает HW closed loop, но нет доказательства текущего режима,
aging или включённых temperature bands (C:1208–1266, binding:172,277).
Не отождествлять зависимость RO от температуры с thermal throttling LMH.
Per-die bin/revision, RO, quotients, trims, aging и вычисленные пределы
непереносимы. Ошибка fuse, clock, quotient, APM или диапазона → **BLOCKED**,
не программный fallback на «типичное» напряжение.
