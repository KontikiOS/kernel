# Linux 6.12: выбор интеграции

**Решение (INFERRED):** один владелец policy — CPUFreq. Целевой вариант —
backend SDM636 в `qcom-cpufreq-hw` с отдельной фазой подготовки доменов
до регистрации. Не менять существующие compatibles. Реализация backend
**BLOCKED**: [подготовка](FIRMWARE_POWER_OWNERSHIP.md) и контракт завершения
не установлены. Нет нового DT compatible, драйвера, образа или daemon.

## Почему не достаточно заменить offsets

**VERIFIED_SOURCE:** [6.12 driver](https://github.com/torvalds/linux/blob/v6.12/drivers/cpufreq/qcom-cpufreq-hw.c#L113-L201),
стр. 22–28, 238–297, 400–422, 531–575, 603–615, 651.
`ENABLE/FREQ/VOLT/PERF` v1 = `0/110/114/920`, EPSS = `0/100/200/320`
(stride 4); [SDM636](OSM_REGISTER_MAP.md) = `1004/1154/1158/1f10`.
`SRC[31:30]` даёт ноль для **всех** stock строк → alternate/2, обрыв
на дубле. `dcvs_ctrl` и per-core writes нельзя наследовать: после
DESIRED идут IRQ registers. Также непригодны clamp к 39, `fast_switch`,
безусловный успех после W и отчёт LMH vote как actual MHz.

[Linux v6.19](https://github.com/torvalds/linux/blob/05f7e89ab9731565d8a62e3b5d1ec206485eeb0b/drivers/cpufreq/qcom-cpufreq-hw.c#L400-L425)
и [sdm660-mainline v6.19.10-sdm660](https://github.com/sdm660-mainline/linux/blob/a587e4f18b483d0a17579e6325c861b303988bda/drivers/cpufreq/qcom-cpufreq-hw.c#L400-L425)
имеют идентичный файл (`61665441cdc81e6ad5e021ad6bf19b01109ea59fe7ea0fd806b2b4f7680432e6`),
не готовый backend. [postmarketOS CPU, rev 112295](https://wiki.nura.eco/index.php?title=Qualcomm_Snapdragon_660/630/636_(SDM660/SDM630/SDM636)&oldid=112295#CPU)
отмечает также отсутствие cluster interconnect scaling; это повод
проверить bandwidth, не основание выключать ядра на ONYX.

| Вариант | Что проверяем offline | Что требуется на плате / решение |
|---|---|---|
| Только match data / `cpufreq-dt` + RPM OPP | Ошибочный decode выше; нет APC в rpmpd | Отвергнут: нет владельца подготовки или перехода |
| Backend, firmware полностью подготовила OSM | Общий CPUFreq/OPP lifecycle, своя валидация и `target_index` | Минимальный путь только при подтверждённой полной конфигурации, сохранности, разрешённом запросе и ACK |
| Backend + отдельное provisioning | Независимый поставщик CPRh corners, clock dependencies, подготовка OSM обоих доменов до публикации | Основная гипотеза по stock. Нужны per-die golden comparison, SCM contract, отказоустойчивость после частичной настройки. Не воспроизводить no-TZ путь |
| Отдельный SDM6xx CPUFreq driver | Изолирует иной протокол, дублирует policy / LMH / OPP | Резерв, если безопасную процедуру завершения нельзя отделить от логики v1/EPSS без её переписывания; SDM630/660 требуют своего доказательства |
| Stock-подобный CCF provider + consumer | Возможен при необходимости независимых clock consumers | Два инициатора и побочные эффекты `prepare_enable` опасны; только read-only clock view при доказанной необходимости |

## Контракт реализации после разблокировки

* Отдельный binding на основе [cpufreq-qcom-hw.yaml](https://github.com/torvalds/linux/blob/v6.12/Documentation/devicetree/bindings/cpufreq/cpufreq-qcom-hw.yaml#L19-L99):
  CPU `qcom,freq-domain`, два неперекрывающихся окна, clocks и, при
  необходимости, CPRh provider. До `cpufreq_register_driver` проверить
  все phandles, HW IDs, masks, границы ресурсов, clocks, bin, собственника
  и средства мониторинга. `-EPROBE_DEFER` только до публикации; неизвестная
  ревизия → отказ. Один provider на ресурс, никаких одновременных RO mappings.
* В варианте provisioning поставщик вычисляет калибровку, а не изменяет
  напряжение при каждом запросе. Genpd — если это реальный domain/attach
  contract, не почтовый ящик для APM через фиктивные OPP. QCS404
  `drivers/pmdomain/qcom/cpr.c:1713` не подходит. [Обсуждение v4](https://lkml.iu.edu/2104.2/03283.html)
  показывает проблемы attach/race и частичного setup; [CPR v12](https://lkml.indiana.edu/hypermail/linux/kernel/2306.3/04214.html)
  — пример для SDM630/8998, не данные SDM636.
* Две shared policy по possible CPUs; online subset меняется. Строгое
  соответствие `policy entry → driver_data → physical slot`. Из bin 3
  получаются **6/4**, не 7/5 и не 40. Никаких AUX, padding, crossover,
  turbo или boost. Не зажимать неизвестный индекс. Проверять калибровку
  независимо, до экспорта OPP. Не позволять второму `cpufreq-dt`
  захватить CPU при добавлении `operating-points-v2`
  ([platdev:205](https://github.com/torvalds/linux/blob/v6.12/drivers/cpufreq/cpufreq-dt-platdev.c#L205)).
* Сначала только sleeping `target_index`, одна незавершённая операция
  на весь блок под mutex; IRQ лишь фиксирует событие, не ждёт mutex.
  Проверить online/generation, cap, target, старое состояние, направление
  ICC votes. Впоследствии запрос → bounded wait свежего подтверждения →
  сверка фактического результата и ограничений. На timeout/error
  заблокировать новые запросы обоих доменов, не выдавать старую частоту за
  восстановленную, не делать слепой обратный переход. Неизвестная начальная
  частота исключает регистрацию.
* При ошибке до W освободить refs/OPP в обратном порядке. После частичной
  hardware init нет доказанного rollback: **блокер самой инициализации**.
  При remove/shutdown запретить новые запросы, синхронизировать work/IRQ,
  снять cooling и policies до освобождения данных, соблюдать [PM-контракт](FIRMWARE_POWER_OWNERSHIP.md).
* Только после проверки TSENS↔домены, LMH/BCL и trip points — CPUFreq
  cooling, DT maps и проверка thermal pressure; не выдавать один sensor
  за весь SoC. [6.12 LMH](https://github.com/torvalds/linux/blob/v6.12/drivers/thermal/qcom/lmh.c#L233-L235)
  не заявляет SDM636. Energy Model — после измерений, не из DT ceiling.
