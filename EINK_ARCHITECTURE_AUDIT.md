# Аудит архитектуры E-Ink стека Kon-Tiki 2 (ED078KH4, SDM636, Linux 6.12)

**Worktree:** `kernel-eink-opus-audit`, ветка `audit/eink-architecture`,
база `integration/final-consolidation@faa3685`.
**Дата:** 2026-12-15. **Устройство не использовалось** (ни ADB, ни fastboot,
ни HV). Все выводы — `VERIFIED_SOURCE`/`VERIFIED_OFFLINE`/`INFERRED`/`UNKNOWN`;
ни один не является `VERIFIED_DEVICE`.

Сопутствующие документы:
[`EINK_ELECTRICAL_SAFETY_AUDIT.md`](EINK_ELECTRICAL_SAFETY_AUDIT.md),
[`EINK_DISPLAY_CONTRACT.md`](EINK_DISPLAY_CONTRACT.md),
[`EINK_HARDWARE_VALIDATION_PLAN.md`](EINK_HARDWARE_VALIDATION_PLAN.md).
Предыдущий аудит [`EINK_INDEPENDENT_AUDIT.md`](EINK_INDEPENDENT_AUDIT.md)
остаётся в силе, кроме мест, явно исправленных здесь (геометрия провода,
подтверждение rails-off, MD0, `hv` 0644, решение GRB).

## 1. Резюме

Архитектура в целом **правильная**: «software TCON» (SEPDC в userspace
считает кадры провода по WBF, ядро только передаёт их по DSI command mode
через TC358762 и fail-closed управляет MAX17135) — это ровно то, что делает
фабричное ядро ONYX и что аппаратно доказано GlassineOS на Note Air 1 (NA1).
Слои выбраны верно (DRM panel поверх штатного msm DSI, без форка DPU).

Но реализация несла **одну критическую ошибку конструкции**: геометрия
провода (285×1423) и шаблон управляющих сигналов были скопированы с NA1.
Фабричный код Kon-Tiki 2 выводит из своего `/eink-timings` линию **325**
слов (не 285), `DATA0 = 1655` (не 1469) и другое окно GDCLK. С 285×1423
поток не соответствует заводской раскладке. Неверные импульсы и DC-стресс
при включённом HV — риск, а не наблюдавшийся результат. Исправленная
раскладка проверена исполнением фабричного машинного кода офлайн (раздел 3).

Ещё три дефекта безопасности исправлены в драйвере (MD0 до rails,
«подтверждение» выключения HV снятием V3P3, `hv` записываемый в runtime);
см. `EINK_ELECTRICAL_SAFETY_AUDIT.md`.

## 2. Слои и решения

| Слой | Компонент | Решение | Обоснование |
|---|---|---|---|
| DT | `frag-eink.dtsi`: TC358762@0x0b, MAX17135@0x48, GPIO 42/43/45/52/55/93/106, supplies l11/epd_vddio/l8, DSI vdda l6, PHY vcca l1 ≥0.88 V | **KEEP** | Совпадает с фабричным DTB (`konos-stock-boot-dtb.dts` L9467–9520) и уроками NA1 (l1 floor, l6 vdda) |
| DT | `qcom,cmd-rgb-swap-grb` отсутствует, `checks.py` запрещает | **REFACTOR** (на этапе H3) | Фабричное `onyx_epdc_sdm660_mdp_reg_update` пишет `CMD_CFG0 = 0x40008` (RGB888 + `SWAP_GRB`) и SSPP unpack `0x03010002` (XBGR8888) — `VERIFIED_SOURCE` (раздел 3.4). Без GRB управляющие биты 16–23 попадут не в тот байт |
| Ядро | `panel-onyx-k2-link` как `drm_panel` + `mipi_dsi_driver` | **KEEP** | Минимальная поверхность; DPU/DSI штатные |
| Ядро | Геометрия режима провода 285×1423 | **REPLACE → исправлено** | 325×1423 (раздел 3) |
| Ядро | `htotal`/`refresh` (310/90 → 350/85) | **ACCEPTABLE_TEMPORARY** | Плейсхолдеры: реальный pclk стока `UNKNOWN`; 85 соответствует прочтению `fpl_rate=0x85` WBF. Runtime-запись не перенастраивает уже включённый режим и может изменить пороги следующей проверки; не менять в ходе опыта |
| Ядро | TC358762: таблица `tc358762_reg_2200x1650_f133_90hz` + полная read-back верификация | **KEEP** | Фабричная таблица `timing_index=3`; `0x0470 = 0xfc820000` (SYSPLL3) не трогать по полям |
| Ядро | MAX17135: только чтение + запись ENABLE bits 0/1, DT-ожидание DVR | **KEEP** | Никаких NVM/DVR/timing записей; драйвер не устанавливает EN без DVR в DT. Это не гарантия фактического off при унаследованном состоянии |
| Ядро | MD0 при enable (до rails) | **UNSAFE → исправлено** | Сток поднимает `output_enable` после V3P3/EN/VCOM |
| Ядро | rails-off «подтверждается» снятием V3P3 | **UNSAFE → исправлено** | Питание IN/VDD MAX17135 на K2 `UNKNOWN` |
| Ядро | `hv` param 0644 | **UNSAFE → исправлено (0444)** | HV только с командной строки ядра |
| Ядро | backstop `hv_max_ms` 3 с без «kick» | **ACCEPTABLE_TEMPORARY** для LV | 159 кадров при 85 Гц занимают 1,87 с без накладных расходов; до HV требуется измеренный бюджет и независимое отключение. Для серий нужна ограниченная по времени политика, а не бесконечный kick |
| Ядро | `__clk_is_enabled()` из consumer-драйвера | **ACCEPTABLE_TEMPORARY** | Проверяет включённость отдельно от cached rate; так же у NA1. Позже заменить сигналом готовности от владельца линка, не удалять проверку без замены |
| Ядро | Чтение temp `0x00` байтом | **UNKNOWN** | Регистр 16-битный; upstream v2 предупреждает о залипании SDA, NA1 читал без проблем. Только диагностика |
| Ядро | Linux 6.12 `panel_bridge` игнорирует ошибки prepare/enable | **REFACTOR** на границе с userspace | Сохранить проверки драйвера; до HV нужен наблюдаемый сигнал готовности. Atomic success и `hv_on` по отдельности недостаточны |
| Патч 0016 | opt-in GRB в `dsi_host.c` | **KEEP** | Полезен для H3; пока выключен в DT |
| Патч 0017 | `link_powered` в `dsi_mgr_bridge_post_disable` | **KEEP** | Урок NA1 `fad404cd67a9`: исключает повторный teardown после провала включения |
| DT / PM | I²C clients без своих драйверов, PMIC-логика питается через link vote на l11 | **ACCEPTABLE_TEMPORARY** для LV | Владение одним драйвером не моделирует отдельные жизненные циклы и shared supply. Держать raw bus-доступ закрытым; перед рефакторингом установить IN/VDD и поведение power-off |
| Host | `wbf.py` (CRC-32, 120 check-байтов, декодер) | **KEEP** | 112/112 таблиц байт-в-байт с C-декодером GlassineOS |
| Host | `epdc.py` шаблон/рендер | **REPLACE → исправлено** | Теперь выводится из `/eink-timings` как в фабричном коде |
| Host | `epdc.py` row mirror по умолчанию | **UNKNOWN** | Зеркалирование измерено только на NA1; фабричный цикл упаковки его не делает. Для первого INIT (вся панель белая) несущественно |
| Userspace | kon-hal `DrmBackend` (Gray8 1872×1404 прямо в DRM) | **REFACTOR** | Ядро принимает только кадры провода 325×1423 XBGR; нужен SEPDC-демон (DRM master) между HAL и DRM. См. контракт |
| Upstream | MAX17135 regulator+hwmon v2 (Leaf, SDM636) | **REFACTOR (позже)** | Когда серия будет принята — перенести rails в regulator framework; сейчас вторичный источник, не апстрим |

## 3. Геометрия провода: доказательство

### 3.1 Что делает фабричный код (`VERIFIED_SOURCE`)

Фабричное ядро K2 (`vmlinux.elf`, SHA-256 `80edaf96…a342`, приватный,
не коммитится):

* `onyx_epdc_set_screen_info()` раскладывает поля `fb_videomode` из
  `/eink-timings`: `hsync_len→LSL`, `left_margin→LBL`, `right_margin→LEL`,
  `vsync_len→FSL`, `upper_margin→FBL`, `lower_margin→FEL`, плюс `gdck_sta`,
  `lgonl`, `timing_version`, `panel_width`.
* `onyx_epdc_set_timing()`: при `timing_version = 0` `LEL = right − 4`
  (если >4), `FEL = lower ?: 1`, `LDL = xres·2/panel_width`;
  `line = LSL+LBL+LEL+LDL`, `lines = yres+FSL+FBL+FEL`.
* `ebc_set_timing_buf_16bits()` выбирает `_v1` при `timing_version = 0`;
  `_v1` при отсутствии `gdck_sta`/`lgonl` ставит окно GDCLK
  `[line>>3, line)`.

K2 DTB: hsync 15, left 10, right 70, upper 4, lower 14, vsync 1,
panel_width 16, `gdck_sta`/`lgonl`/`timing_version` отсутствуют →
**LSL 15, LBL 10, LEL 66, LDL 234 → 325 слов; FSL 1, FBL 4, FEL 14 → 1423
строки; DATA0 = 1655; GDCLK на словах [40, 325)**.

NA1 (GlassineOS): 18/17/20−4, `gdck_sta 17`, `lgonl 192` → 285×1423,
DATA0 1469. Именно эти числа были в bring-up ветке. `hw-discovery`
`DRIVER_REUSE_MATRIX` прямо предупреждал «Do not copy the wire encoder».

### 3.2 Метод

`tools/boot/eink/crosscheck/a64emu.py` — текстовый интерпретатор AArch64
для вывода `llvm-objdump`; `factory_template.py` исполняет **фабричные**
`onyx_epdc_set_timing()` + `ebc_set_timing_buf_16bits_v1()` с параметрами
K2 или NA1 и сравнивает буфер с `epdc.control_template()`.

### 3.3 Результат (`VERIFIED_OFFLINE`)

| Панель | Источник | Размер | SHA-256 шаблона (LE uint32) |
|---|---|---|---|
| K2 | фабричный машинный код | 325×1423 | `d7b6cde13b298820f3c199062490d4a9382c1fa23278e35ec61a56e496737e68` |
| K2 | `epdc.py` | 325×1423 | то же |
| NA1 | фабричный машинный код | 285×1423 | `534a978825ccac136d22f6a69b09a6aac2476035a6c638fcc692066bf46475e3` |
| NA1 | `epdc.py` | 285×1423 | то же |
| NA1 | GlassineOS `epd_template()` (C, аппаратно проверен на NA1) | 285×1423 | то же |

Трёхсторонняя сверка на NA1 подтверждает, что эмулятор и `epdc.py` верны;
на K2 тот же код даёт 325×1423. Хэши закреплены в
`tools/boot/test_eink.py::test_template_matches_factory_code_and_glassine`.

### 3.4 Порядок байтов DSI (`VERIFIED_SOURCE`)

`onyx_epdc_sdm660_mdp_reg_update` (фабричное ядро K2, один вызов) пишет в
DSI ctrl: `+0x04 = 0x105|lanes` (CTRL: enable, cmd mode, clk), `+0x40 =
0x00040008` = `CMD_CFG0` (6G, `io_offset` 4: `DST_FORMAT=RGB888(8)`,
`RGB_SWAP=SWAP_GRB(4)`), `+0x44 = 0x00013c2c` (`CMD_CFG1`: DCS 0x2c/0x3c);
в SSPP: `+0x30 = 0x000236ff` (SRC_FORMAT), `+0x34 = 0x03010002` (unpack
XBGR). Это побайтно та же конфигурация, что GlassineOS использует на NA1
(`qcom,cmd-rgb-swap-grb` + XBGR8888 → «слово стокового кадра идёт по
проводу байт-в-байт»). Вывод для K2: `INFERRED` (та же разводка TC358762) с
сильным источником; подтверждение — H3.

Пиксель DSI = одно слово провода (биты 0–15 данные, 8 пикселей по 2 бита
MSB-first; биты 17–22 GDCLK GDSP SDSP SDOE GDOE SDLE; бит 23 не используется).

## 4. Дефекты (эта ревизия)

Подробности электрических — в `EINK_ELECTRICAL_SAFETY_AUDIT.md` (тот же ID).

| ID | Sev | Где | Доказательство | Последствие | Исправление | Валидация |
|---|---|---|---|---|---|---|
| EA-1 | **Critical** | `0015` `K2_LINE_WORDS`, `epdc.py` | раздел 3 | Кадры HV в чужих колонках/неверный GDCLK → мусорный drive, DC-стресс; проверка pclk сравнивала с неверной частотой | 325×1423, vtotal 1426; `epdc.Timing` из `/eink-timings` | `test_eink` (хэши), `factory_template.py` k2/na1 EXIT 0 |
| EA-2 | **High** | `0015` `k2_link_enable/disable` | фабричный `epdc_task`: V3P3→EN/POK→VCOM→output enable | MD0 при выключенном питании панели → выходы моста питают логику панели через входы (back-power) | MD0 только после успешного `k2_rails_up`, никогда при hv=0, сбрасывается до rails-down | `test_outputs_only_after_rails_and_off_needs_readback` |
| EA-3 | **High** | `0015` `k2_rails_down` | фабричный DTB: `vddi2c=l11`, `vdd=l8`, `vddio=epd_vddio`; IN/VDD пины `UNKNOWN` | Драйвер мог объявить HV выключенным, когда EN/VCOM_EN ещё стоят | Off подтверждается только read-back ENABLE; флаг `v3p3_on` держит баланс регулятора | тот же тест |
| EA-4 | Medium | `0015` `module_param(hv…)` | был 0644 | root мог взвести HV в runtime | 0444 | `test_k2_wire_mode_and_hv_param` |
| EA-5 | Medium | `0015` `htotal 310`, `refresh 90` | 310 < 325 (недопустимый htotal), WBF `fpl_rate 0x85` | Невалидный режим / темп не по waveform | 350 (clamp ≥327), 85 Гц; оба `UNKNOWN`, проверка в H3 | build + H3 |
| EA-6 | Medium | `frag-eink.dtsi`, `checks.py` | раздел 3.4 | Без GRB — неверная раскладка байтов | **Не изменено** (gate H3, отдельный коммит) | H3 |
| EA-7 | Medium | kon-hal `DrmBackend` | `kon-hal-linux/src/display.rs` | HAL коммитит Gray8 1872×1404 — несовместимо с ядром | Контракт: SEPDC-демон | — |
| EA-8 | Low | `0015` `MIPI_DSI_MODE_LPM` и комментарий «continuous HS clock» | Linux: LPM = команды в LP; непрерывность — отсутствие `CLOCK_NON_CONTINUOUS` | Вводит в заблуждение | Только документация | — |
| EA-9 | Low | `epdc.py` row mirror | фабричный цикл без зеркала; NA1 измерено зеркало | Перевёрнутое изображение (не электрическая проблема) | Параметр `row_mirror`, `UNKNOWN` | H6 (картинка) |

## 5. Что было проверено и как

| Проверка | Результат | Метка |
|---|---|---|
| Фабричный код `set_timing`/`timing_buf_v1` исполнен офлайн (K2, NA1) | совпадает с `epdc.py`, NA1 = GlassineOS | `VERIFIED_OFFLINE` |
| WBF K2 (`4860192f…b0589`) против C-декодера GlassineOS | 112 таблиц, 0 расхождений, CRC заголовка и 120 check-байтов ок | `VERIFIED_OFFLINE` |
| DC-баланс WBF по режимам | INIT, GC16-семейство, A2: пары a→b→a сбалансированы во всех 14 бинах, GC16 диагональ \|net\| ≤ 2; **DU/DU4 дисбаланс до 71**; фаза 3 не используется | `VERIFIED_OFFLINE` |
| `onyx_epdc_sdm660_mdp_reg_update` | GRB + XBGR | `VERIFIED_SOURCE` |
| Linux 6.12 DSI/panel-bridge порядок | prepare до DSI host power-on, ошибки игнорируются | `VERIFIED_SOURCE` |
| Фактический pclk/byte clock стока, ориентация строк, питание IN/VDD MAX17135 | — | `UNKNOWN` |

## 6. Upstream и чужие реализации

* **MAX17135 regulator+hwmon v2** (Leaf, SDM636): подтверждает порядок
  T1–T8 (GVEE,NEG,POS,GVDD / обратный), POK ~400 мс, latched fault
  снимается только циклом VDD, NVM переживает лишь несколько записей.
  Вторичный источник (даташит Analog не скачивался: таймауты).
* **Linux `tc358762` bridge**: video mode, DSI generic writes — не drop-in
  (K2 конфигурируется по I2C, command mode).
* **GlassineOS NA1**: эталон шаблона/декодера/DC-знака, GRB, l1 floor,
  `link_powered`. Не перенесены: MX-голос, hv_kick (оценить при серийных
  обновлениях).

## 7. Тесты и артефакты этой ревизии

Проверки `test_eink`: 23/23; сверка `factory_template.py` прошла для K2
и NA1, `wbf_crosscheck.py` — для всех 112 LUT. Полная offline-проверка
заблокирована базовой ошибкой `0022`; см. H0 в плане валидации.

Исходники для сверки (read-only):

| Источник | Ревизия или SHA-256 |
|---|---|
| Интеграция | `faa3685` (база); `99a057a` (драйвер); `2142ceb` (SEPDC и сверка) |
| `hw-discovery` / заводской декомпилированный DTB | `41417fcc114e62237ce233f2192557692677213e` / `499be4a6a7fb27c1f87d8fc33fe1aa06addae2cdffb13bc6bb8ce2bf61164066` |
| Заводское ядро с символами | `80edaf96c733b2000c62c36cd2723dcff4ec6dd308c98a4312443eb97781a342` |
| GlassineOS: `glassine-epd`, `glassine-linux` | `5b298351ac4a566d69c66759532ab3d1e7b3dff6`, `9737e10c1c8511b147fc5183e4f3d90ac1494c86` |
| `kontikios-linux-hal`, `kontikios-sdk` | `534f884f94d0a1a481bfcb4928f08c3349faf077`, `de571781243e7653f7d2084bcbfea33df0b3b9c3` |
| MAX17135 v2, письмо с драйвером | `b679a92bb6a1fa21ae667a962037f559bdb10efe8b7ef78d0a8fc5690645d3cd` |
| Mainline 6.12, toolchain, initramfs | `integration/pins.json` и итоговый манифест сборки |

Шаблоны и WBF сверялись на хосте, не в QEMU и не на Kon-Tiki 2:
скрипты `tools/boot/eink/crosscheck/{factory_template,wbf_crosscheck}.py`
запускаются с локальными входами, не требуют копировать их в репозиторий.
