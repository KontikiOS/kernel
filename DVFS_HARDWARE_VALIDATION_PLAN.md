# P0–P8 · план для назначенного hardware QA, не разрешение на запуск

Сейчас пройден только исследовательский P0. **P1–P8 не выполнялись.**
Имена `proposal/*` — точные спецификации будущих изолированных профилей,
не цели сборки. Текущий `experimental-dvfs-ro` не соответствует P2,
`experimental-dvfs-active` остаётся BLOCKED. Ни один этап не даёт разрешения
на следующий автоматически.

## Общий допуск, остановка и восстановление

Для каждого физического сеанса: отдельное разрешение владельца, эксклюзивный
QA, журнал времени, boot provenance, manifest/HEAD/DTB/config/image SHA-256,
сверка stock `Kon_Tiki2 / sys.boot_completed=1 / 13752` до и после
по [M2](docs/milestones/M2-handoff.md). Только RAM, заранее проверенная
внешняя recovery и независимый наблюдатель. Без storage, зарядных изменений,
HV, deep idle и suspend. Фиксировать online mask, thermal, ошибки, heartbeat;
публиковать только обезличенные данные. Режим питания и температура должны
быть в заранее согласованном диапазоне; неизвестные пределы = STOP.

Ниже — **операционные лимиты эксперимента**, не silicon timings. Для RAM:
до 90 s на ready, пропуск heartbeat 5 s, до 120 s на возврат stock.
Любой timeout, stale/missing sensor, reset, abort, неожиданный writer,
изменение topology или неразрешённое отклонение → STOP. **R:** не продолжать
чтения/запросы, сохранить уже полученное; штатный возврат при живой системе,
иначе согласованный Power recovery в stock, проверить Android. При неудаче
остановиться у владельца, без повторной загрузки и без flash. Для host —
отбросить результат и воспроизвести на исходных данных.

| Этап / профиль | Перед началом и допустимая операция | Доказательство для перехода | Лимит / отказ |
|---|---|---|---|
| P0 host `experimental-dvfs-ro` DT only | Проверить pins, выполнить ledger, сравнить DT и тесты | 8 LUT совпали, active blocked; до P2 устранить дефекты RO и получить per-register review | 5 min; любое расхождение → host STOP |
| P1 stock Android 13752 | Только имеющиеся boot logs и существующие sysfs policy/thermal/clock telemetry при естественной нагрузке. Не включать tracing, не менять governor | Две маски и списки, строки `using … speed bin`, CPRh init, ошибки SCM/clock, временной порядок. Если нет раннего лога — отметить пробел, не получать привилегии | 60 s; недоступность обязательных данных → STOP, R |
| P2 `proposal/osm-one-ro` | После проверки mapping, доступа EL1, питания, clock, read semantics **до** probe. Сначала контроль без reads. Затем отдельный boot с одной разрешённой выборкой Silver VERSION, без автоматического обхода | Сравнить контроль и одно значение, отсутствие faults/смены частоты. Даже правдоподобный ответ не разрешает соседнее слово | 10 s после ready на выдачу; нули/ones/неясное значение → R |
| P3 `proposal/osm-one-ro` | Повторный review каждого поля отдельно. При разрешении сравнить **до** kernel init ENABLE и отличительную строку FREQ (Silver i=6, Gold i=4), отдельно DESIRED. Сопоставить cold/warm и stock после init | Для bin 3 ожидаемые fd `04040054/0404005e`. Сравнить также независимое свидетельство CPRh/SCM и сохранности. Отсутствие LUT направляет в исследование provisioning, не в no-TZ | 10 s на одну разрешённую выборку за boot; любое отличие или неопределённость → R |
| P4 `proposal/osm-shadow` | Без hardware target: offline replay снимков и kernel mock policy masks, без регистрации реального CPUFreq и без OPP side effects | 6/4 для доказанного bin 3, noncontiguous masks, физические индексы, ноль writes, отказ при fault injection | 60 s; любой side effect → R либо host STOP |
| P5 `proposal/osm-single` **BLOCKED** | Независимый safety review, отдельное явное согласие, проверенные питание, thermal protection, SCM, тайминги, ACK и безопасный выход. Один контролируемый запрос между соседними проверенными состояниями одного домена, без смены источника, APM/ACC или boost | Согласованные независимые RQ/ACK/F ниже, нет ошибок/отклонений, второй домен стабилен; не считать downclock безопасным по умолчанию | 30 s сеанс; железный deadline T обязателен, сейчас UNKNOWN → не начинать. Timeout → R, без слепого rollback |
| P6 `proposal/osm-single` **BLOCKED** | После разбора P5 и нового разрешения, оба домена по отдельности, затем повторы; не более трёх на направление | Распределение latency < T, воспроизводимые RQ/ACK/F, нет cross-domain effects | 2 min; первое расхождение → R |
| P7 `proposal/osm-thermal` **BLOCKED** | После P6, подтверждённые TSENS, LMH, cooling maps и caps; согласованные короткие CPU/память нагрузки, stock control | Сопоставить F и throttling, latency p50/p95, энергию на одинаковую работу внешним измерителем, температуру и ошибки, одинаковые фон/экран/питание | 60 s на серию, 5 min всего; cap не соблюдён, датчик устарел → R |
| P8 `proposal/osm-lifecycle` **BLOCKED** | Сначала fake hotplug/resume, затем только отдельно разрешённый CPU hotplug, без последнего CPU домена | Проверка drain, masks, votes, generation, неизменности соседнего домена. Collapse/suspend — только отдельный будущий проект | 30 s на случай; потеря контекста → R, никаких restore writes |

## Три независимых канала

* **RQ** — timestamp, policy target, physical index, DESIRED. Даже
  `scaling_cur_freq` stock может отражать только запрос.
* **ACK** — доказанно свежее событие MET для единственного in-flight
  запроса с исключёнными stale/deviation/error, подтверждённое независимым
  domain status и согласованной VC. Пока нет контракта свежести и
  декодирования — **UNKNOWN**. Ни LMH cap, ни PLL lock не заменяют ACK.
* **F** — на закреплённом активном CPU `Δcycles / Δt` относительно
  независимого arch timer, например разрешённый PMU cycles без multiplex,
  с проверкой делителя, wrap, миграции, idle и времени счёта. Серия окон
  до/после плюс контроль второго кластера. OSM counter лишь дополнительная
  сверка после калибровки. Допуск и T вывести из спецификации и stock
  измерений до P5, не из `udelay(5)` на enable.

P4 намеренно не создаёт sysfs policies: [6.12 cpufreq.c:1507–1553](https://github.com/torvalds/linux/blob/v6.12/drivers/cpufreq/cpufreq.c#L1507-L1553)
может вызвать target для незнакомого initial rate и `BUG_ON(ret)`, затем
запускается governor. «Зарегистрировать, но запретить writes в callback»
не является безопасным наблюдением.
