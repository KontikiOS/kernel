# SDM636 · журнал проверки гипотез

База `consolidation/final-v2@338cf81003359de874a48f41924958bc1bd744e1`,
worktree `/home/pestix/code/KontikiOS/kernel-power-architecture`,
`research/sdm636-power-architecture`. Исходный `kernel` был на другой
ветке `gpio-bringup@7a98ac5`, не использован как HEAD. Реконструкция
`83ccf14`, offline checks `febc5e7`. Никаких новых VERIFIED_DEVICE.
Ссылки X/K/C/U/S и hashes приведены в [stock](STOCK_DVFS_REVERSE_ENGINEERING.md),
[OSM](OSM_REGISTER_MAP.md) и [CPRh](CPRH_ARCHITECTURE.md).

| Гипотеза | За | Против / ограничение | Проверка → вывод; что осталось |
|---|---|---|---|
| «Firmware всё подготовила» | нет `osm-no-tz`, комментарий X о TZ | S:58ea68, bece34/54, bed454…46c и bebb7c показывают работу OS | VERIFIED_SOURCE: путь stock не consumer-only. P3: состояние на входе UNKNOWN |
| «Нужен no-TZ replay» | старое семейство, v5 | S:bec560, bebc10 пропускают эту ветку; SCM остаётся | BLOCKED: ни отсутствие LUT, ни уровень привилегий не разрешают replay |
| «На каждый переход нужны программные mV» | есть regulator supplies | C:4529, S:be9e64…9fac: нет set_voltage, запрос индекса | INFERRED: после init переход аппаратный. Нужен контракт завершения |
| «Оба кластера bin 3» | только пара 3 совпадает с M2 | нет прямого измерения fuse | VERIFIED_OFFLINE: DT → round → dedup; INFERRED: actual bin. P1 boot logs |
| «Нужен второй fuse word» | ресурс длиной 8 | оба `ldr w` берут первый, K row38[31:29] | VERIFIED_SOURCE: для bin не нужен. Другие биты не исследовать |
| «Числа OPP, LUT, CPR совпадут» | префиксы частот совпадают | bin 3: 6/4, 7/5, 8/7, отдельно crossover, 40 slots | VERIFIED_OFFLINE: проверены все bins. Нужен per-die APM/ACC contract |
| «v4 можно перенести без изменений» | похожие offsets при +1000 | одна SPARE граница; две требуются; crossover не равен числу строк | BLOCKED, [разбор](DVFS_SAFETY_ANALYSIS.md); проверить vendor semantics |
| «RO сравнение = готовность» | флаг, lazy reads, ограниченные offsets | нет consumer phandles, калибровки, provenance, clock proof | VERIFIED_OFFLINE: воспроизведено на DTB; P2 требует другой диагностики |
| «DESIRED = текущая частота» | stock recalc | LMH, deviation, MET, software table | VERIFIED_SOURCE: запрос. ACK и реальная частота UNKNOWN, нужны три канала |
| «Suspend сохраняет всё» | нет полного replay в CPRh resume | stock меняет loop и учитывает reset/RPM | UNKNOWN: отдельные контексты [PM](FIRMWARE_POWER_OWNERSHIP.md) |

## Повторить только offline

Из корня worktree, с неизменёнными `integration/pins.json` и локальными
проверенными входами (приватная OTA не входит в Git):

```sh
python3 -B tools/kbuild/kbuild.py inputs
python3 -B tools/kbuild/kbuild.py lint experimental-dvfs-ro experimental-dvfs-active integrated
python3 -B -m unittest tools.boot.test_dvfs
python3 -B tools/boot/test_opp_thermal.py
python3 -B tools/boot/check_sdm636_power.py
```

**VERIFIED_OFFLINE:** inputs OK (LLVM 23.1.5, 6.12 tar
`b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb`).
Lint RO/integrated OK, active blocked как требуется. 16 + 3 теста прошли,
пропусков нет. Первый прогон новых тестов выявил `UL` в константе и
отсутствующий import `copy`; исправлено и повторено. Проверены пустая,
короткая, oversized, duplicate и испорченная LUT, bin без таблицы,
отключённое/неизвестное состояние, индексы за границей и в хвосте,
поля слотов и padding. Синтетические теги mV не моделируют напряжения.

`check_sdm636_power.py` — отдельная проверка с OTA, не зависимость
публичных unit tests. Декомпрессия в памяти, временные DTB удаляются.
`testenv.dtc()` под scheduler, shared patched source hit
`2684279693c6fc4b87ce775cae925f94680d980de417a30fe63ebcf976a229dd`;
новый native DTB совпал с историческим
`1491fbbdc4700612288fdb4ae9fd53a2f50b59982e0729b05fe5456eaa690fe2`.
Отдельно `checks.dtb_checks()` прошёл на этом историческом DTB; снятие
`qcom,read-only` и добавление active flag в **модели в памяти** отвергнуты.
Отсутствие NVMEM references подтверждено и явно выводится как BLOCKED.
Нулевой exit означает совпадение исходных таблиц, не разрешение загрузки.

**Не выполнялись:** полный gate, сборка ядра/boot image, публикация CAS
артефактов, P1–P8. Нет активного backend: отсутствующие clock/regulator,
ошибка SCM, partial probe, потеря completion, timeout, конкурентные запросы,
hotplug и resume пока описаны как условия отказа, не протестированы.
Следующий полезный факт — ранний stock log, затем, при разрешении,
преддрайверное состояние Silver, а не новый порт «по аналогии».
