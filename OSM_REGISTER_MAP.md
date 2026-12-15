# OSM первого поколения: карта использования, не разрешение доступа

**VERIFIED_SOURCE:** [S: обозначения](STOCK_DVFS_REVERSE_ENGINEERING.md),
[X: clk-cpu-osm-660.c](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/clk/qcom/clk-cpu-osm-660.c#L72-L225).
Stock DT:4440–4488, S:bec6a4. Адреса hex, относительно
`B = 0x179c0000 + domain * 0x2000`. В патчах с base `B+1000`
запрос `+f10` соответствует `B+1f10`, но **sequencer** остаётся от B.
`R/W` ниже означает действие драйвера, не спецификацию прав EL1.

| Смещение | Назначение / свидетельство |
|---|---|
| 0000 | VERSION, R flush (S:be9dcc, be9fa8, bebb80); не ACK и не документированный ID silicon |
| 0170, 0300+4n, 0500 | branch memory, sequencer parameters, instructions (X `clk_osm_setup_sequencer`, S:bebba0); не читать |
| 1004 | ENABLE, W единицы S:bebb74–80, задержка до/после. Безопасность R и трактовка остальных битов UNKNOWN |
| 100c,101c,1020,1024,1028 | zero-core behaviour, hysteresis, CC DCVS disable, retention mapping, SPM_CC_CTRL. Только последнее в `do_additional_setup` S:bebc0c–3c (`0xf0000`); не current state |
| 102c,1030,1034,1038,1048 | LLM freq/volt hysteresis, interface disable, software override, APM threshold mirror. S:be9f48…a0, beb5f0. DT включает votes, **не** `qcom,llm-sw-overr` |
| 1070…10c0 | boost/PS/DCVS, droop, sync, PLL override (X `clk_osm_setup_fsms`, S:be9770) |
| 1150+20i | INDEX; +4 FREQ, +8 VOLT, +c OVERRIDE, +14 SPARE. S:be9cec…dd8, W; пропуски не интерпретировать |
| 1b04 | LMH mitigation request, **не** измеренная частота: S:9e945c…94a8, [msm_lmh_dcvs.c:65–72,124–149](https://android.googlesource.com/kernel/msm/+/ff8bddbea588adfeb3e9cbe8a268b40df4d52838/drivers/thermal/msm_lmh_dcvs.c#65) использует `[9:0] × 19200 kHz`, затем OPP floor/ceil |
| 1c00,1c74 | WDOG_DOMAIN_PSTATE_STATUS, WDOG_PROGRAM_COUNTER (X panic callback, S:be9c6c); формат/свежесть UNKNOWN |
| 1f00,1f04 | counter control/status. X:2105, S:bece1c, beb860, bea5e4. XO edge, целочисленный ratio, накопление delta; не доказано что настроен до boot |
| 1f10 | DESIRED, W S:be9f7c, R S:be9758; запрос, не CURRENT |
| 1f14/18/1c, 1f20/24/28, 1f2c/30/34 | deviation / corrected / met, в каждой тройке status, enable, clear. S:bea4e4…5bc тестирует bit0 и пишет 1 в отдельный clear. Не доказаны read-to-clear, порядок относительно VC/PLL и идентификатор запроса |

Stock SPI 35/36 edge для OSM debug, 37/38 level для `msm-hw-limits`
(DT:4446,4490–4501). LMH clear **вне** OSM: 179ce808 / 179cc808
(S:9e945c…94cc). Не путать IRQ и не подтверждать их из диагностики.
**UNKNOWN:** универсальный error word, busy/done протокол, текущий индекс,
таймаут. MET может быть старым; аварийный snapshot не заменяет контракт.

## LUT и входы

**VERIFIED_OFFLINE:** 40 физических строк, last SPARE `1644`, повторяется
последний payload, но INDEX продолжает расти. DT `[Hz, fd, override, spare, VC1]`.
`VOLT = (VC1-1)<<16 | mV` (6 и 12 бит). `fd[18:16]=4`; `[27:26]=0`
только AUX 300 MHz (L=15 **не** 288), иначе в этих данных 1 и
`Hz = XO × fd[7:0]`. `[25:24]=1` только 633.6 MHz; вторично делить
частоту нельзя. **INFERRED:** внутренний PLL post-divider; точное кодирование
override и иных источников UNKNOWN. Проверять весь tuple, не только Hz.

**VERIFIED_SOURCE:** PWR/PERF PLL `17916000/17816000` (MODE +0, L +4,
USER +c, STATUS +2c bit16 в X setup; lock не доказывает выбор mux);
APCS mux CMD/CFG `17911050/54`, `17811050/54`. Общий `179d1000+12c`
OSM clock RCGR: X:782–824, parent HMSS GPLL0, 200 MHz; XO 19.2 MHz.
Stock DT APM MODE/STATUS `179d0004/0c`, `179d0010/18`. Отдельное
программирование PLL условно, не обязательная часть каждого probe.
