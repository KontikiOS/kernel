# Независимый аудит E-Ink драйвера Kon-Tiki 2

**Worktree:** `kernel-eink-audit`, ветка от `kernel-eink-bringup@20f2041`
**Дата:** 2026-12-14
**Физическое устройство:** не использовалось; HV не активировался; приватные EDL-дампы не использовались.
**Статус стека после исправлений:** `OFFLINE` (сборка и хостовые тесты проходят; на устройстве не проверялось).

## 1. Резюме

Код собирается, но исходная реализация имела несколько дефектов, которые
нарушали заявленный fail-closed контур HV и/или могли дать неверные кадры
SEPDC до первого аппаратного запуска. Главные находки:

* **Critical:** при неудачном `prepare` (TC358762 не поднят) DRM всё равно
  вызывает `enable`; исходный `k2_link_enable` не проверял `bridge_up` и мог
  поднять HV с выключенным/неинициализированным мостом.
* **High:** проверка DSI-линка использовала только `clk_get_rate()` (кэш частоты
  работает и для выключенных часов) и пропускала HV при отсутствии часов в DT.
* **High:** таймаут power-good принимался, если в `FAULT` установлен bit 7;
  это противоречило runbook и допускало HV без подтверждённого POK.
* **High:** `pm660l_l1` (vcca DSI PHY) имел floor 0.80 V вместо фабричных
  0.88 V; 14nm PHY в mainline только голосует по нагрузке и остаётся на 0.80 V.
* **High:** `k2_rails_down` игнорировал ошибки выключения и сбрасывал
  `rails_up/hv_on` даже при не подтверждённом off; backstop был одноразовым.
* **High:** vanilla 6.12 `dsi_mgr_bridge_post_disable` повторно выключал
  DSI PHY/IRQ/regulators после неудачного `pre_enable` (известный инцидент
  GlassineOS/NA1).
* **High:** `epdc.level5()` отображал 8-битный серый в 0..31 (включая нечётные
  уровни и 31) вместо 16 уровней панели 0..30 (чётные), как в GlassineOS.
* **High:** `dc_stats()` имел инвертированный знак фаз, не учитывал реальные
  переходы пикселей и игнорировал `--zero-diagonal`; отчёт DC нельзя было
  использовать для допуска к HV.
* **Medium:** WBF-парсер не проверял header CRC-32; `extract` писал данные при
  неверной табличной контрольной сумме; read-only pre-flight останавливался на
  DVR и не логировал timing/FAULT/TEMP; GPIO 93/106 не были закреплены; были
  дыры cleanup/unprepare/shutdown и небезопасное чтение/запись файлов в CLI.

Все подтверждённые программные дефекты исправлены отдельными коммитами;
добавлены негативные и регрессионные тесты; `experimental-eink` пересобран
через kbuild.

## 2. Что проверено и против чего

| Источник | Что сверялось | Метка |
|---|---|---|
| `hw-discovery/artifacts/analysis/konos-stock-boot-dtb.dts` | Factory DTB: TC358762@0x0b (`timing_index=3`, GPIO 42/43/45/55), MAX17135@0x48 (GPIO 52/93/106, timing bytes, max_wait=24), supplies (`0x187`=pm660_l11, `0x1a7`=epd_vddio, `0x1a8`=pm660l_l8, `0x18b`=onyx-vsys), DSI0 vdda-1p2=`0x1cf`=pm660_l6, vdda-0p9=`0x104`=pm660l_l1, command profile 1872×1404/90 Hz/`rgb_swap_grb`/`tx_eot_append`, `/eink-timings` frame_rate=90 | `VERIFIED_SOURCE` |
| `hw-discovery/docs/display/K2_FACTORY_STATIC_ANALYSIS.md`, `EINK_RESEARCH_REPORT.md`, `GPIO_MAP.md` | Восстановленная таблица `tc358762_reg_2200x1650_f133_90hz` (21 пара, отличия от NA1: `0x0164/0x0168=0x29`, `0x0114=8`, `0x0470=0xfc820000`), WBF 284075 B SHA-256 `4860192f…b0589`, 8 режимов/14 бинов, 120/120 check-byte, семантика DVR/NVM/timing, живые уровни pin states (`35,40,42,43,45,55,93,106` low) | `VERIFIED_SOURCE` (по документам hw-discovery; прямое повторное дизассемблирование factory kernel в этом аудите не перезапускалось) |
| `eink-work/glassine-epd/src/epd-engine.c`, `eink-work/glassine-linux/drivers/gpu/drm/panel/panel-onyx-na1-link.c`, DTS NA1 | Эталон control template, level mapping `(g&0xf0)>>3`, LUT-индекс, DC-знак `phase1=-1/phase2=+1`, проверка `__clk_is_enabled`, l1 floor 0.88 V, `post_disable` fix `fad404cd67a9` | `VERIFIED_SOURCE` |
| Linux 6.12.0 (`build/experimental-eink/linux-6.12`) | `panel.c` игнорирует ошибки `drm_panel_prepare/enable`; `clk_get_rate()` возвращает cached rate независимо от enabledness; `dsi_host` использует только `vdda`, PHY — `vcca`; `dsi_manager` не имеет `link_powered`; `qcom,te-source=timer0` поддержан | `VERIFIED_SOURCE` |
| Host tests / kbuild | `tools/boot/test_eink.py` (18 тестов, включая негативные), `tools/run_offline_tests.py`, `tools/kbuild/kbuild.py build experimental-eink` | `VERIFIED_OFFLINE` |

## 3. Таблица дефектов

Столбец «Где» указывает файл и строку текущего исправленного дерева; для
патча 0014 строка — строка файла патча (`+`-строка исходника).

| ID | Severity | Где | Причина | Доказательства | Последствия | Исправление |
|---|---|---|---|---|---|---|
| C1 | **Critical** | `tools/boot/patches/0014-drm-panel-onyx-k2-eink-link.patch:584-596` (исх. 493-516) | `k2_link_enable()` не проверял `ctx->bridge_up`; `panel_bridge_atomic_pre_enable()` игнорирует ошибку `drm_panel_prepare()`, а `drm_panel_enable()` не требует `prepared=true` | Linux 6.12 `drivers/gpu/drm/bridge/panel.c:111-128`, `drm_panel.c:108-143,212-238`; исходный `k2_bridge_up()` при ошибке вызывает `k2_bridge_down()` и возвращает ошибку | При `hv=1` и заданном DT `expected-vcom-dvr` HV мог подняться после провала TC358762 (неинициализированный/выключенный мост) | `k2_link_enable()` теперь отказывает с `-ENODEV`, если `!ctx->bridge_up`; при ошибке `k2_rails_up/check` сбрасывает `mode0=0` |
| H1 | **High** | `0014...patch:548-582` (исх. 470-491) | `k2_link_check()` проверял только ненулевой `clk_get_rate()` и возвращал 0 при отсутствии часов в DT | `drivers/clk/clk.c:1993-2013` — cached rate можно читать у выключенных часов; NA1 явно использует `__clk_is_enabled()` | После сбоя power-on/сброса часов HV мог подняться при мёртвом DSI-линке; отсутствие clocks в DT вообще снимало проверку (fail-open) | Требуются оба clock-хэндла; проверяется `__clk_is_enabled()` для pclk/byte, pclk ±3 %, byte ±3 % от 1.5×pclk; при отказе `link_refusals++` |
| H2 | **High** | `0014...patch:459-494` (исх. 400-439) | На таймауте POK драйвер продолжал arm при `FAULT & BIT(7)` | Исходный код `if (v < 0 || !(v & BIT(7)))`; runbook H5 требует power-good и FAULT=0 | HV мог быть включён без подтверждённого power-good | Таймаут `MAX_WAIT_MS*20` всегда фатален; читается/логируется FAULT; после `VCOM_EN` проверяются ENABLE bits и FAULT=0; при ошибке `rails_down` |
| H3 | **High** | `tools/boot/dts/kontiki2-regulators.dtsi:41-49`; `tools/kbuild/checks.py:169-171` | `pm660l_l1` floor 0.80 V; mainline 14nm PHY не выставляет напряжение, только load vote | Factory DTB `vdda-0p9-supply=<0x104>` min `0xd6d80`=880 mV; Glassine NA1 `vreg_l1b_0p925` min=880000 и комментарий об инциденте (PLL не lock, over-drive панели); `dsi_phy_14nm.c:1027-1032` только `init_load_uA` | PHY мог работать на 0.80 V → срыв PLL/неверная скорость линка/перегрузка панели | При `KONTIKI2_RAIL_EINK_DSI` floor 0.88 V; kbuild-проверка и тесты требуют 880000 |
| H4 | **High** | `0014...patch:346-391` (исх. 334-351) | `k2_rails_down()` игнорировал ошибки PMIC/regulator и всё равно ставил `rails_up=false`, `hv_on=false`; backstop был одноразовым | Исходный код `if (ret) dev_err...; msleep; regulator_disable(); rails_up=false;` | При сбое I2C/regulator HV мог остаться включён, а timeout больше не срабатывал; драйвер ошибочно показывал off | `k2_rails_down()` возвращает `int`, проверяет read-back ENABLE bits, при неудаче всё равно пытается снять V3P3, считает off подтверждённым только если bits clear или V3P3 off; при не подтверждённом off `rails_up/hv_on` остаются и `k2_rails_down_retry()` перевзводит timeout |
| H5 | **High** | `tools/boot/patches/0016-drm-msm-dsi-post-disable-only-powered.patch:17-57` | Vanilla 6.12 `dsi_mgr_bridge_post_disable()` выключал IRQ/PHY/regulators даже если `pre_enable` упал и уже всё выключил | GlassineOS `fad404cd67a9`; в исходном `dsi_manager.c` нет `link_powered`; `dsi_mgr_bridge_power_on()` при ошибке сам вызывает `dsi_mgr_phy_disable()` | Двойной disable IRQ (never enabled), разбалансировка l1/PM, мёртвый DSI-линк до reboot | Патч 0016 добавляет `link_powered`: выставляется после успешного power_on, сбрасывается на error path; `post_disable` возвращает 0 если линк не поднимался |
| H6 | **High** | `tools/boot/eink/epdc.py:106-108` (исх. 106-107) | `level5(gray)=gray>>3` даёт 0..31, нечётные уровни и 31 | Glassine `epd-engine.c:836` (`(s & 0xF0) >> 3`) и `levels_of` → уровни 0..30 (16 уровней, чётные); K2 WBF 5-bit LUT, но панель/движок использует 0..30 | Неверные LUT-ячейки для большинства grayscale (особенно белый 255→31), неправильные фазы/DC в сгенерированных кадрах | `level5(gray) = (gray >> 4) << 1`; регрессионный тест всех 256 значений |
| H7 | **High** | `tools/boot/eink/epdc.py:152-186,207-213` (исх. 151-159) | `dc_stats` считал phase1=+1/phase2=-1 (инверсно), суммировал все 1024 LUT-ячейки без веса пикселей и игнорировал `--zero-diagonal` | Glassine `net_of()`: `ph==1 ? -1 : ph==2 ? 1 : 0`; K2 WBF имеет сильный отрицательный DC bias (research) | Отчёт DC мог давать неверный знак/масштаб и скрывать реальный дисбаланс конкретного кадра; риск неверной политики компенсации | `_phase_sign` исправлен; при переданных old/new считается количество пикселей на каждый `(new,old)` и взвешенная сумма по кадрам; `zero_diagonal` исключает диагональ; CLI передаёт планы и печатает `dc_total` |
| M1 | **Medium** | `tools/boot/eink/wbf.py:57-61` (исх. 52-55) | Не проверялся header CRC-32; проверялись только table check-byte | hw-discovery `K2_FACTORY_STATIC_ANALYSIS.md`: header CRC-32 `85236ce3` по inkwave (`compare_checksum`: offset 0, первые 4 байта как нули, покрытие всего файла) | Повреждённый заголовок/stream мог быть принят при валидных check-byte таблицы | Добавлена проверка `zlib.crc32(b"\0"*4 + data[4:])`; тест bit-flip и обновление synthetic WBF |
| M2 | **Medium** | `tools/boot/eink/wbf.py:183-188` (исх. 171-176) | `extract` не вызывал проверку `checksum_errors()` | Исходный код: `inspect` печатал mismatches, `extract` сразу писал файл; `epdc.py` проверял, но `wbf.py extract` — нет | Можно было извлечь и использовать повреждённую waveform | `require_valid_checksums()` перед `decode` в `extract`; тест `test_extract_refuses_bad_table_checksum` |
| M3 | **Medium** | `0014...patch:396-451` (исх. 358-398) | `k2_pmic_check()` возвращался на первом mismatch (DVR), поэтому hv=0 не логировал timing/FAULT/TEMP; документация/runbook обещали полный read-only dump; V3P3 включался до чтения ENABLE | Исходный код `if (v != expected) return -EINVAL;` до чтения 8 timing; runbook H3 ожидает timing; нет проверки ENABLE до V3P3 | H2/H3 диагностика неполная; при унаследованном/установленном ENABLE-bit включение VDD могло сразу активировать HV до проверки | `k2_enable_off_precheck()` читает ENABLE до V3P3 и при ошибке/установленных битах не включает V3P3; `k2_pmic_check()` читает и логирует id/rev/DVR/ENABLE/FAULT/temp + все 8 timing, затем возвращает итог; hv=1 при отказе не трогает V3P3 |
| M4 | **Medium** | `tools/boot/dts/frag-eink.dtsi:35-40,85-87`; `0014...patch:737-743` | GPIO MAX17135 wakeup=93 и VCOM_CTRL=106 из factory DTB не были закреплены ни одним драйвером/pinctrl | Factory DTB строки 9498-9500; hw-discovery GPIO_MAP/Exp1: 93/106 live low; NA1 держит их output-low hog; Linux 6.12 проект запрещает gpio-hog в DT | Другой потребитель/состояние загрузчика могло изменить уровни; defense-in-depth отсутствовал | Добавлены `pmic-wakeup-gpios`/`pmic-vcom-ctrl-gpios` (active-high), pinctrl gpio93/106, driver optional `GPIOD_OUT_LOW`; kbuild проверяет линии; тесты обновлены |
| M5 | **Medium** | `0014...patch:629-672,775-799` (исх. 518-536,643-664) | `unprepare` не снимал HV/не отменял timeout; `shutdown` не выключал мост; `remove` вызывал `bridge_down` без lock; при ошибке enable `mode0` оставался 1 | Исходный код `k2_link_unprepare` только `k2_bridge_down`; `k2_link_shutdown` только rails_down | При аварийном modeset/shutdown мост/выходы оставались включены; гонки cleanup; HV не гарантированно снят до bridge_down | `prepare/disable/unprepare/remove/shutdown` берут lock; `unprepare`/`shutdown`/`remove` снимают rails (с retry/логом) и bridge; timeout сбрасывает `mode0`; enable failure сбрасывает `mode0` |
| M6 | **Medium** | `tools/boot/eink/epdc.py:205-211` (исх. 181-186) | CLI читал `--old/--new` через `read_bytes()` (symlink/device/size не проверялись) и писал `--out` через `"wb"` (перезапись/следование symlink) | `wbf.py read_input()` имеет `lstat`/regular/size; `wbf.py extract` использует `"xb"` | Случайное чтение устройства/огромного файла или перезапись файла при запуске от root | `epdc` использует `read_input()` для WBF/old/new и `"xb"` для вывода |
| M7 | **Medium** | `0014...patch:210-211` (исх. 203-204) | DRM mode mm dimensions 210×157 скопированы с NA1, не K2 factory | Factory DTB command profile: `qcom,mdss-pan-physical-width-dimension=<0x9e>`=158, height `<0x77>`=119 | Неверные физические размеры для userspace DPI/scaling | Исправлено на 158×119 |
| M8 | **Medium** | `tools/kbuild/checks.py:137-171`; `tools/kbuild/test_dtb.py:111-134,280-303` | kbuild-проверка E-Ink не требовала l1 floor и линии 93/106; не было негативных тестов на `expected-vcom-dvr`/GRB/l1 | Исходные `checks.eink_fail_closed` проверяли только s5 и 5 GPIO | Регрессия могла пройти сборку с ослабленным E-Ink контрактом | Добавлены проверки l1=0.88 V и GPIO 93/106; негативные DTB-тесты на expected-dvr, GRB, l1; статические тесты |
| L1 | **Low** | `tools/boot/dts/frag-eink.dtsi:63-69` | На `&mdss_dsi0` был мёртвый `vdd-supply`; mainline sdm660 DSI использует только `vdda` (host) и `vcca` (PHY) | `dsi_cfg.c:142-146` (`sdm660_dsi_regulators` только `vdda`), `dsi_phy_14nm.c:1027-1032` (`vcca`) | Лишний/некорректный binding, путаница в описании питания | Удалён `vdd-supply`; `vdda`/`vcca` оставлены |
| L2 | **Low** | `0014...patch:120-122`; `tools/boot/eink/wbf.py:63` | `refresh=90` (factory `/eink-timings`) vs WBF `fpl_rate=0x85` (133 decimal = 85 Hz в inkwave) | Factory DTB `frame_rate=0x5a`=90, `sdclk=40 MHz`; hw-discovery WBF header byte `133` (0x85); NA1 драйвер по умолчанию 85 Hz | Возможное отклонение темпа waveform на ~5.9 % | Не менялось без аппаратного измерения; вынесено в H4/runbook как обязательный вопрос (измерить/согласовать до HV) |
| L3 | **Low** | `tools/boot/dts/frag-eink.dtsi:15,100-103`; `0015` | Factory command profile объявляет `rgb_swap_grb`, а shipped fragment не включает `qcom,cmd-rgb-swap-grb` | Factory DTB строки 11991,12032-12033; `0015` opt-in; тест запрещает включение до wire-stage | Первый low-voltage wire-тест пойдёт в RGB, не в stock GRB | Оставлено намеренно выключенным до H3; runbook требует решения по evidence и отдельного reviewed commit |
| L4 | **Low** | `0014...patch:124-126` | `hv` module param доступен на запись 0644 во время работы | Исходный `module_param(hv, bool, 0644)` | Runtime root может включить `hv=1` (но всё равно нужен DT expected-dvr + все проверки + bridge/clocks) | Оставлено для H5 runtime-процедуры; в shipped DT expected-vcom-dvr отсутствует; отметить в H5 |
| L5 | **Low** | `0014...patch:88-97`; docs | Нет пользовательского DRM/HAL ABI для владения буфером/синхронизации кадра; нет frame completion/fence контракта | Драйвер — обычный DRM panel; `drm_panel_enable`/bridge callbacks не возвращают ошибку в atomic path; DPU timer0 paces command mode | Будущий `kon-hal` DRM backend должен сам управлять atomic commit pace, буферами, pixel state/DC; нельзя считать, что один commit автоматически гарантирует завершение/безопасность | Задокументировано в отчёте/runbook; отдельный HAL не входил в объём |

## 4. Электрическая безопасность и fail-closed HV

### 4.1 Аудит путей (после исправлений)

| Путь | Что происходит | HV возможен? | Доказательство/условие |
|---|---|---|---|
| `probe` | `devm_gpiod_get`: osc/mode0/vddc low, reset logical high (active-low → физически low/asserted), wakeup/vcom_ctrl low, pwrgood input; regulator_get без enable; нет I2C обмена | Нет | `0014:693-771`; pinctrl/GPIO; live boot GPIO map |
| `prepare` (`k2_bridge_up`) | vdd1v8 on, osc1, mode0=0, reset asserted, vddc1, vddio on (→ onyx-vsys), reset released; `0x047c=0`, sleep31, ID `0x04a0==0x6200`, 21 записей таблицы + read-back; V3P3/MAX17135 VDD **не включается** | Нет (V3P3 off) | `0014:219-344`; factory DT; таблица K2 |
| `enable` `hv=0` | Проверка `bridge_up`; mode0=1; read ENABLE до V3P3; при ENABLE=0 включает V3P3, читает ID/DVR/timings/ENABLE/FAULT/TEMP, выключает V3P3; **только чтения**, без записи в PMIC; `ret=0` | Нет | `0014:584-627`; `max_read` только; precheck `0014:396-409` |
| `enable` `hv=1` | Требует: `bridge_up`, `hv=1`, `expected_dvr` в DT == DVR, ID/rev, все 8 timing, ENABLE до V3P3=0, FAULT=0, POK within timeout, ENABLE bits after VCOM_EN, FAULT after=0, оба clock enabled и pclk/byte rate ±3 %, DVR match; только затем пишет `ENABLE` bit0/bit1 | Только при всех gates; в shipped DT `expected_dvr=-1` → никогда | `0014:459-513,548-627`; `k2_link_check`; `k2_pmic_check`; `k2_enable_off_precheck` |
| `enable` error paths | `k2_rails_up` fail → `k2_rails_down_retry` (читает ENABLE, чистит bits, проверяет, снимает V3P3; при не подтверждении оставляет `rails_up/hv_on` и перевзводит backstop); `mode0=0`; возвращает ошибку | Нет/контролируемо | `0014:346-391,491,584-627` |
| `timeout` (`hv_max_ms`) | Под lock: `mode0=0`, `k2_rails_down_retry`; при неудаче перевзводит timeout через 100 ms | Принудительно off; при ошибке повтор | `0014:515-526` |
| `disable` | cancel work, lock, rails_down (verify+retry), mode0=0 | Нет | `0014:629-644` |
| `unprepare` | cancel work, lock, rails_down (если не подтверждено — оставляет bridge powered для retry и возвращает ошибку), затем bridge_down | Нет | `0014:646-661` |
| `shutdown` | cancel work, lock, rails_down (лог при ошибке), bridge_down (mode0/reset/vddio/vddc/vdd1v8/osc off) | Нет | `0014:789-802` |
| `remove` | cancel work, lock, rails_down, bridge_down, detach, panel_remove | Нет | `0014:775-787` |
| `k2_enable_off_precheck` | До подачи V3P3 читает `ENABLE`; ошибка чтения или bits 0/1 ≠0 → **V3P3 не включается** | Нет | `0014:396-409`; H3 runbook |

### 4.2 MAX17135 register allowlist

* Единственная запись: `i2c_smbus_write_byte_data(ctx->pmic, MAX_ENABLE, ...)`,
  регистр `0x09`, изменяются только биты `MAX_EN` (0) и `MAX_VCOM_EN` (1);
  `max_enable_bits()` проверяет `WARN_ON((set|clear) & ~(MAX_EN|MAX_VCOM_EN))`.
* Нет записи в `0x08` (DVR/VCOM), `0x0c` (NVM PROGRAM), `0x10-0x17`
  (timing 1..8). Это проверяется статически `test_eink.py::test_only_enable_register_is_written`.
* Совпадение DVR с DT **не считается** достаточным: дополнительно нужны
  `hv=1`, отсутствие `expected_dvr` в shipped DT, `bridge_up`, оба clock enabled
  + rate, ID/rev, 8 timing bytes, ENABLE=0 до V3P3, FAULT=0 до/после, POK,
  ENABLE read-back, backstop/cleanup.
* DVR/NVM/timing фактическое значение на K2 остаётся `UNKNOWN` до H2 (read-only).

### 4.3 GPIO/полярности/shared rails

* Factory DTB: GPIO 55 osc, 43 mode0, 42 reset (raw cell 1, active-low),
  45 vddc-en (raw 0 active-high), 52 PWRGOOD (raw 0 active-high), 93 wakeup,
  106 VCOM_CTRL; live boot Exp1: 35,40,42,43,45,55,93,106 физически low;
  52 вход. Driver: `reset-gpios = GPIO_ACTIVE_LOW` + `GPIOD_OUT_HIGH` (logical
  high → physical low/assert), затем `gpiod_set_value(reset,0)` (physical high;
  release). Это совпадает с NA1 и фабричной raw cell.
* `vddio` = fixed 3.3 V TLMM35, `vin = onyx-vsys` (TLMM40), `vdd1v8 =
  pm660_l11` (factory 0x187), `v3p3 = pm660l_l8` fixed 3.0 V (factory 0x1a8),
  DSI host `vdda = pm660_l6` (factory 0x1cf), PHY `vcca = pm660l_l1`
  (factory 0x104). Shared rails: l11/l6/s5/onyx-vsys/l1b проверены в
  `POWER_RAILS.md`; `KONTIKI2_RAIL_EINK_DSI` поднимает floor s5 до 1.328 V и
  l1b до 0.88 V. `vdd-supply` на DSI host удалён (mainline его не использует).
* GPIO 93/106: fixed в fragment + driver optional output-low; pinctrl включает
  gpio93/gpio106. Это не активирует HV, а удерживает линии в известном low.
* Взаимодействие onyx-vsys с LM3630A: `epd_vddio`/onyx-vsys не always-on;
  frontlight HWEN default low и brightness 0; H3 проверяет, что свет не зажёгся.
  Включение vddio в prepare поднимает onyx-vsys (питание LM3630A), это
  задокументировано как обязательная проверка H3; драйвер не управляет HWEN.

## 5. TC358762, DSI, SYSPLL3, wire format, RGB/GRB

* Таблица K2 в 0014 имеет 21 пару; отличие от NA1 ровно в четырёх словах
  (`0x0164/0x0168=0x29`, `0x0114=8`, `0x0470=0xfc820000`), совпадает с
  `K2_FACTORY_STATIC_ANALYSIS.md`. Порядок записи и read-back: все пары, кроме
  self-clear `0x0104/0x0204`; ID `0x04a0==0x6200`; sleep 0x047c=0 + 31 ms.
* `0x0470` (SYSPLL3): значение из factory table пишется при bridge-up, но его
  битовые поля и требование ULPS/stop-state переходов остаются `UNKNOWN`;
  драйвер пишет его до запуска PPI/DSI (prepare), не в LPM-режиме. H2/H3
  обязаны сравнить с stock dump/DSI clock до HV, runbook это фиксирует.
* DSI: 2 lanes `data-lanes=<0 1>`, RGB888, command mode (без `MIPI_DSI_MODE_VIDEO`),
  `MIPI_DSI_MODE_LPM`, `qcom,te-source="timer0"` поддержан Linux 6.12
  (`dpu_kms.c:508-540`). Factory command profile имеет 1872×1404/90 Hz/24 bpp,
  `rgb_swap_grb`, `tx_eot_append`, 2 lanes; связь именно этого профиля с
  TC358762/SEPDC не доказана. Драйвер представляет wire mode 285×1423
  (Note Air geometry) — для K2 это `UNKNOWN` до H3.
* RGB/GRB: patch 0015 opt-in делает `DSI_CMD_CFG0_RGB_SWAP(SWAP_GRB)` при
  свойстве `qcom,cmd-rgb-swap-grb` на DSI host node; default RGB не изменён.
  Factory K2 DTB подтверждает `rgb_swap_grb` в command profile, но fragment
  намеренно не включает свойство до low-voltage wire-проверки; H3 должен
  решить это отдельным reviewed commit. В текущем shipped образе байтовый
  порядок не считается проверенным.
* Mode clock: `ht * 1426 * hz / 1000`; default ht=310/hz=90 → 39.785 MHz
  (factory sdclk 40 MHz, `/eink-timings` frame_rate=90); WBF header byte
  `0x85` (133, 85 Hz у inkwave) — расхождение зафиксировано в L2 и H4.
* PHY: `vcca-supply = vreg_l1b_0p925` (0.88 V floor after fix), DSI host
  `vdda = vreg_l6a_1p3`; s5 floor 1.328 V.

## 6. DRM/KMS lifecycle и пригодность для kon-hal

**Реализованный display pipeline:** `CONFIG_DRM_MSM=y` + `CONFIG_DRM_PANEL_ONYX_K2_LINK=y`;
MDSS/DSI0 + PHY + mmss_smmu; `panel@0` как `mipi_dsi_device` + `drm_panel`;
panel-bridge connector через `devm_drm_of_get_bridge()` (DSI port1); TC358762
I2C program/verify; MAX17135 read-only preflight и HV paths; regulators/GPIO/pinctrl.
Прошивка/kbuild и линковка подтверждены (см. раздел 9).

**Offline-прототипы (не подключены к kernel/HAL):** `tools/boot/eink/wbf.py`,
`epdc.py` — хостовые парсер/рендерер; нет пользовательского DRM-клиента, нет
интеграции WBF/temperature/SEPDC в kernel, нет `fbdev` (`CONFIG_DRM_FBDEV_EMULATION`
выключен), нет HAL. Успешный offline-render не доказывает физическую панель.

Замечания по lifecycle/атомарности:

* `panel_bridge_atomic_pre_enable/enable` в Linux 6.12 игнорируют ошибки
  `drm_panel_prepare/enable`; поэтому драйвер обязан сам гарантировать, что
  `enable` не поднимает HV без успешного `prepare` — исправлено (C1).
* `drm_panel_disable/unprepare` возвращают ошибки, но bridge callbacks тоже
  void; драйвер сохраняет безопасное состояние (`rails_up/hv_on` только при
  подтверждённом off, retry work) и логирует отказы.
* `disable`/`unprepare`/`remove`/`shutdown` cleanup исправлены (M5); delayed
  work отменяется до lock; timeout перевзводится при не подтверждённом off.
* `drm_panel_init/add/remove`, `mipi_dsi_attach/detach`, devm-клиенты I2C и
  GPIO ссылочно сбалансированы; `k2_put_clients` вызывается devres.
* Буферы: DRM GEM/dumb-buffer owner — DRM; панель только принимает scanout
  кадры. Нет явного ABI завершения кадра/fence для "one commit = one wire frame";
  темп задаётся DPU command mode timer0. Будущий `kon-hal` DRM backend должен
  владеть:
  * выделением/импортом dumb/PRIME буферов и форматом XRGB8888/упаковкой слов;
  * очередью atomic commit и ожиданием завершения DSI DMA/frame (проверить на
    hardware; в offline нет теста);
  * pixel-state/history и DC-балансом SEPDC (в kernel их нет);
  * temperature source/units и выбором WBF bin (H4);
  * политикой neutral/INIT первого кадра и gate по `hv_on`.
* В текущем виде интерфейс пригоден как низкоуровневый KMS display connector
  для будущего HAL, но **не** является готовым EPDC: без userspace SEPDC/HAL
  он не управляет waveform/DC/температурой и не гарантирует безопасный первый
  кадр. Это отражено в runbook H3–H5.

## 7. SEPDC и WBF

**Проверено:** bounds-check путей/таблиц/температурных границ, ограничения
`MAX_MODES=16`, `MAX_TEMPERATURES=62`, `MAX_DECODED_PHASES`/`MAX_INPUT_BYTES`,
RLE/literal переключение и unpack 2-bit фаз, целые кадры 1024 фазы, check-byte
таблиц (120/120 на K2 документально), сортировка границ, temperature_index
(совпадает с `epd_wbf_temp_index` и stock scan), control template совпадает с
Glassine `epd_template` (LSL18/LBL17/LEL16/LDL234/FSL1/FBL4/FEL14/GDCK_STA17/
LGONL192/DATA0=1469/LINES1423), row mirror и MSB-first 8 пикселей/слово.

**Исправлено:**

* header CRC-32 (M1) и отказ `extract` при table checksum mismatch (M2);
* `level5` 16 уровней (H6);
* `dc_stats` знак/взвешивание/zero_diagonal (H7); CLI печатает реальные
  transition-weighted суммы по кадрам, а не LUT-wide;
* безопасное чтение/эксклюзивная запись CLI (M6);
* тесты на negative header CRC, corrupt table extract, 256 levels, DC sign/planes.

**Остаётся `UNKNOWN` / не доказано offline:**

* Геометрия K2 wire 285×1423 против физических 1872×1404, row mirror,
  control-bit map и `DATA0=1469` взяты из Note Air; для K2 не подтверждено.
* RGB/GRB порядок и соответствие байтов DSI ↔ параллельных выходов TC358762
  (factory declares GRB, shipped opt-in off).
* Температурные зоны K2 (`battery` factor 1000, `emmc_therm` factor 1) и
  реальные единицы; MAX17135 temp stub/thermistor поведение.
* Реальный K2 WBF в репозитории отсутствует (только метаданные/hash); парсер
  проверен на синтетике и по документированным K2 свойствам.
* DC/optical policy K2: сильный отрицательный bias, диагональ new==old
  ненулевая; `--zero-diagonal` — политика, не свойство WBF; никакой offline
  рендер не заменяет аппаратную проверку.

## 8. Hardware bring-up: минимально рискованная последовательность

Полный обновлённый runbook: [`docs/research/eink-bringup-runbook.md`](docs/research/eink-bringup-runbook.md).
Сжатая последовательность:

1. **H0 host:** `kbuild release experimental-eink`, проверить manifest
   (features `debian-ram,opp-thermal,lid,peripherals,eink`; patches
   `0014/0015/0016`; cmdline без `hv=1`/`mmc_core.ro_guard`; storage absent;
   DTB без `expected-vcom-dvr`/cmd-rgb-swap-grb; s5=1.328 V, l1=0.88 V),
   stock Android baseline `Kon_Tiki2/13752`.
2. **H1 probe без HV (no modeset):** boot image; ожидать probe log с
   `hv=0, expected_dvr=-1`; все E-Ink rails off; GPIO 35/40/42/43/45/55/93/106
   low, 52 input; connector есть в `/sys/class/drm`; **никакого modeset** и
   никаких `MAX17135`/`TC358762` I2C обменов.
3. **H2 stock read-only (отдельная авторизация):** DVR `0x08` + decode;
   TC358762 dump including `0x0470`/`0x0114`/`0x0164`/`0x0168`/`0x047c`/`0x04a0`;
   thermal zones raw temp/units + MAX17135 temp; WBF path/hash; stock pin/rail
   state. Только чтение; ничего не писать.
4. **H3 low-voltage link (`hv=0`, no drive frames):** один modeset без
   framebuffer commit; проверить `TC358762 up: id 0x6200, K2 factory table
   verified`; полный read-only PMIC dump (DVR=H2, timings
   `{0,10,20,25,0,3,10,20}`, ENABLE=0, FAULT=0, temp) и что I2C только читал,
   ENABLE не писался; если `pre-flight SKIPPED` — стоп (V3P3 не поднимать
   вручную); DSI clk_summary: pclk/byte enabled, pclk ±3 %, byte ±3 % от 1.5×pclk,
   ошибок DSI/PHY нет; l1b 0.88–0.925 V, l6/s5 floors; проверить frontlight off
   и off state после disable/unprepare.
5. **H3 wire-format (только после прохождения link check, low voltage):**
   нейтральный pattern / zero-phase или согласованный первый белый кадр;
   байтовое сравнение DSI/TC358762 output с `epdc.py` (285×1423, row mirror,
   control template, packing, GRB) и решение по GRB отдельным reviewed commit;
   проверить, что K2 реально использует 285×1423 (а не 1872×1404 profile).
6. **H4 host policy:** temperature source/bin boundaries, WBF hash/mode numbering,
   `refresh` 90 vs WBF `0x85` (85 Hz) измерить/согласовать, SEPDC level/DC,
   neutral first-frame bytes, abort thresholds. Без устройства.
7. **H5 independent HV admission gates (все обязательны):**
   * G1: H2 DVR → reviewed `onyx,expected-vcom-dvr`; никаких других PMIC writes;
   * G2: bridge ID/21 reg read-back, `0x0470` stock/DSI clock evidence;
   * G3: DSI clocks enabled/rates, no errors, l1b 0.88 V, s5 1.328 V, l6 1.2–1.37 V;
   * G4: PMIC preflight all checks, ENABLE=0 до V3P3, POK within timeout,
     FAULT=0 до/после; таймаут всегда отказ;
   * G5: wire byte-for-byte check + GRB commit + SEPDC/WBF/temperature sign-off;
   * G6: отдельный reviewed commit для expected DVR, supervised RAM-only boot с
     явным `hv=1` module parameter (не в profile cmdline), оператор, контроль
     тока/температуры; first frame — один INIT (mode 0) white из confirmed WBF.
   Any fail → stop, rails down via driver, recover stock, no retry with edits.

## 9. Проверка сборки и тестов

* `python3 tools/run_offline_tests.py --tier full`: **119 tests, 0 failed,
  0 skipped** (включает DTB/patchset tests, требующие pinned inputs).
* `python3 -m unittest tools/boot/test_eink.py -v`: **18 tests OK**, включая
  header CRC/negative corruption, extract checksum refusal, level mapping,
  transition-weighted DC sign/zero-diagonal, source invariants fail-closed HV.
* `python3 tools/kbuild/kbuild.py build experimental-eink --force -j 8`:
  **EXIT 0**, 799 s. Профиль: features
  `debian-ram,opp-thermal,lid,peripherals,eink`, patch groups
  `core,frontlight,eink`, cmdline_extra `systemd.restore_state=0` (без
  `hv=1`/`mmc_core.ro_guard`); применены 7 патчей, включая 0014
  (`f3c6ae1649d2…`), 0015 и новый 0016 (`25f739b1906b…`);
  `dt_fragments`: `frag-eink=9c2f89c3c37c…`,
  `kontiki2-regulators=fc08f4bfc1cd…`; checks:
  `static-lint, final-config, vmlinux-symbols, dtb, dt-config-pairing, boot-image`.
  Артефакты (`build/experimental-eink/SHA256SUMS`):
  * `manifest.json` sha256 `709d14d704b30a6117b9947739c17a635558be6c65ef89c6b5e6875d17f40066`;
  * `boot/kontiki2-experimental-eink.img` sha256
    `68f0150b49420a5d431d22d85691615265a79c705887e3ce0b3265efa9b645e0`
    (5 292 032 bytes);
  * `out/board.dtb` sha256 `3749db4c5ee1d85d562ab162ca5b44554dd0f27b61aa52cd7f38116d263d9389`.
  Манифест записан при `head=2b9fa59778a0bd6b452154388807b1da8b10979d`
  (последний кодовый коммит; `dirty=true`, так как этот отчёт и docs ещё не
  были закоммичены — входы сборки в манифесте совпадают с закоммиченными).
* `python3 tools/kbuild/kbuild.py verify experimental-eink`: **verify passed**.
* Полный `kbuild` gate `release experimental-eink` запускается отдельно от
  этого отчёта; в работе не использовались физические устройства.

## 10. VERIFIED_SOURCE / VERIFIED_OFFLINE / UNKNOWN / BLOCKED

### VERIFIED_SOURCE

* Factory DTB (`konos-stock-boot-dtb.dts`): TC358762 `8-000b` `timing_index=3`;
  MAX17135 `8-0048` GPIO 52/93/106, timing `{0,10,20,25,0,3,10,20}`,
  `max_wait=24`; supplies: `0x187`=pm660_l11, `0x1a7`=epd_vddio,
  `0x1a8`=pm660l_l8, `0x18b`=onyx-vsys; DSI `vdda-1p2=pm660_l6`,
  `vdda-0p9=pm660l_l1` (min 880 mV); command profile 1872×1404/90 Hz/24 bpp/
  2 lanes/`rgb_swap_grb`/`tx_eot_append`; `/eink-timings` frame_rate=90,
  sdclk=40 MHz; live/locked pin states 35/40/42/43/45/55/93/106 low.
* Восстановленная hw-discovery таблица `tc358762_reg_2200x1650_f133_90hz`
  (21 пара; 4 отличия от NA1); WBF metadata 284075 B / SHA-256
  `4860192f…b0589` / 8 modes / 14 bins / 120 checks; DVR/NVM/timing behavior.
* GlassineOS source: control template, `level5` 16 even levels, DC sign
  `phase1=-1/phase2=+1`, `__clk_is_enabled` check, NA1 l1 floor 0.88 V,
  `dsi_manager` `fad404cd67a9` post_disable fix.
* Linux 6.12.0 source: `panel_bridge` ignores prepare/enable errors;
  `clk_get_rate` returns cached rate regardless enabledness; sdm660 DSI
  regulators only `vdda`, PHY `vcca`; `te-source=timer0` parsing; dsi manager
  original post_disable behavior.

### VERIFIED_OFFLINE

* `kbuild build experimental-eink` (компиляция, DTB checks, config checks,
  symbol checks, packaging) и результаты manifest/SHA256 — после финальной
  пересборки.
* Host tests: `test_eink.py` 18 OK; `run_offline_tests.py --tier static` 118 OK
  (32 skipped static-tier); `patchset.validate()` (0014/0015/0016 hashes);
  DTB negative tests (expected-vcom-dvr, GRB, l1 floor) добавлены.
* `epdc.py`/`wbf.py` offline render/parser на синтетическом WBF и проверенных
  K2 свойствах; контрольные суммы/CRC/negative tests.

### UNKNOWN

* Реальный Kon-Tiki 2 wire geometry: 285×1423 vs 1872×1404, row mirror,
  control template bits, `DATA0=1469` — унаследовано от NA1, на K2 не проверено.
* RGB/GRB wire byte order; `qcom,cmd-rgb-swap-grb` решение (factory profile
  указывает GRB, но H3 не выполнена).
* Реальный MAX17135 DVR/VCOM byte, фактическое состояние ENABLE/FAULT/POK на K2,
  `0x0470`/SYSPLL3 behavior, ULPS/stop-state требование.
* `refresh=90` vs WBF `fpl_rate=0x85` (85 Hz) и фактический frame pacing K2.
* Температурные зоны K2, raw units/factors, выбор бина, MAX17135 thermistor.
* Какой WBF реально загружает stock userspace (`/onyxconfig/...` override) и
  его hash; в репозитории самого WBF нет.
* Поведение MAX17135 ENABLE при снятии/подаче VDD (мы fail-closed читаем ENABLE
  до V3P3, но физический retention не измерялся).
* Реальный pinctrl ownership/полярность reset 42 на K2 (raw cell 1 + NA1
  active-low согласуются, но vendor driver не дизассемблирован в этом аудите).
* Buffer/flip/fence completion и реальная работа DPU command mode с 285×1423.

### BLOCKED

* Любой HV/first-pixel этап (H5+) — до H2 (DVR/VCOM read-only), H3 (bridge/DSI/
  wire low-voltage) и H4 (temperature/WBF/DC policy); в shipped profile HV
  дополнительно заблокирован отсутствием `onyx,expected-vcom-dvr`.
* Полная проверка реального K2 WBF/панельного waveform в этом окружении —
  приватный WBF не используется/отсутствует; физическое устройство не
  использовалось по условиям задачи.
* Проверка `/onyxconfig/waveform/` override, stock thermal runtime units,
  stock runtime DSI profile binding — требуют отдельной авторизованной
  read-only сессии на stock Android (H2).
