# Что блокирует даже старую RO-процедуру

**BLOCKED:** не запускать `tools/boot/dvfs-diag.sh` и Stage D из
`docs/milestones/M5-stage2-dvfs.md`. Ни readback, ни отсутствие ошибок
сборки не разрешают следующий уровень доступа.

**VERIFIED_SOURCE:** `dvfs-bringup@2ef8fd87c2471c2a442ada4e0593c476aa42c51d`
→ `6daa5a9`, `255cc57` → `338cf81`. Патчи 0015 и
[0018](tools/boot/patches/0018-soc-qcom-add-sdm636-osm-readonly-diag.patch)
имеют один git blob `9ccaa2e69a14704032fae018dd4a2180b17d73dd`;
в [fragment](tools/boot/dts/frag-dvfs-ro.dtsi) изменён номер в комментарии.
Probe не вызывает MMIO, требует `qcom,read-only`, отвергает active flag.
В `integration/profiles.json:321–331`, `tools/kbuild/{profiles.py:95,checks.py:152,326,364}`,
`tools/qa/qa.py:53` сохранены ограничения. `EXPERIMENTAL` не означает
допуск. `integrated` без diagnostic. В историческом RO `.config`
CPU_FREQ, CPUFREQ_DT, PM_OPP, QFPROM, RPMPD есть; ARM_QCOM_CPUFREQ_HW,
CPU_IDLE, SUSPEND выключены.

| Доказательство | Почему прежнего вывода недостаточно | Требование |
|---|---|---|
| **VERIFIED_OFFLINE:** DTB `1491fbbd…` содержит provider cells, но `osm-diag` без `nvmem-cells` и `nvmem-cell-names` | [core.c:1440,1523](https://github.com/torvalds/linux/blob/v6.12/drivers/nvmem/core.c#L1438-L1451) не разрешит имя через DT; альтернативный lookup не установлен. `show_efuse` печатает unavailable и возвращает 0; `set -e` не останавливает script | Отдельный review одного bin field; не подключать вслепую оба слова. `+4134` не нужен. Не публиковать raw fuse (0018:224–250,538). [qfprom.c:320](https://github.com/torvalds/linux/blob/v6.12/drivers/nvmem/qfprom.c#L320-L335) использует byte reads, stock OSM — word; подтвердить доступ |
| **VERIFIED_SOURCE:** 0018:285–337,386–404 | `single_open` не делает snapshot: `seq_read`/seek/повторная генерация могут перечитать блок. До проверки bin уже 40×4 + выбранная строка + 3 доступа, затем повтор prefix. Disabled/invalid не останавливает | Один отдельно разрешённый адрес, одна выборка в буфер, никаких retry, автоматических следующих файлов, side-effect/IRQ, PLL или CPRh reads |
| **VERIFIED_SOURCE:** 0018:253–275,313–337 | Любой ненулевой SRC считается PLL, нулевая строка выглядит как 300 MHz, `desired <40` включает padding. Сравнение игнорирует INDEX, mV и хвост | Полная модель [LUT](OSM_REGISTER_MAP.md) только offline; даже точное совпадение не доказывает авторство или исправность CPRh |
| **VERIFIED_SOURCE:** 0018:357–383 | Версионная эвристика `3500/3a00` не доказана для ONYX; stock использует `3a00` и gated `3aa4`. Loop bit не доказывает closed loop. Нули неоднозначны | Не читать без clock/power/ownership evidence; не включать clock ради проверки |
| **VERIFIED_SOURCE:** 0018:425–445,476–507 | Деление длины на 4 до проверки допускает лишние байты, нет проверки размера каждого mapping перед offset | Требовать кратность 20, размеры, адреса и границы, запрет неизвестных режимов |

**VERIFIED_OFFLINE + INFERRED:** особый риск MEM-ACC. В обеих bin 3 LUT
только один переход SPARE 1→2. В S:bea2c4…320 второй элемент карты
инициализирован нулём, при отсутствии dynamic threshold в DT получается
вторая пара 0/1; S:bea478…4ac тогда выбирает L строки VC=1 даже без
уровня 3. Это результат анализа ветки, **не** доказательство эффекта SCM.
В [v4 `qcom_cpufreq_hw_write_lut`](https://lkml.iu.edu/2104.2/03283.html)
требуются две пары (`acc_idx`), причём проверка идёт **после** записей LUT.
Прямой порт несовместим. Не дополнять таблицу, не отключать проверку;
сначала установить смысл второго порога и APM по данным производителя.

**UNKNOWN:** внешний abort, зависание fabric и secure reset не устраняются
пользовательским timeout. Droop, ошибки APM при понижении и неверный
clock mux опасны в обоих направлениях. Не исправляли wiring для доступа
к fuse: это расширило бы реальные чтения без safety review.
