# Mainline: что действительно можно перенести

**VERIFIED_SOURCE**: Linux v6.12 уже содержит [`sdm636.dtsi`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm636.dtsi),
[`sdm660.dtsi`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm660.dtsi),
Sony Xperia 10 Plus (`sdm636-sony-xperia-ganges-mermaid`) и Xiaomi lavender
(`sdm660-xiaomi-lavender`). Это наличие исходников для SoC, не сертификация
всей платы. В дефолтном upstream дереве опорной версии Kon‑Tiki 2 не обнаружена.
GlassineOS [ветка SDM660](https://github.com/GlassineOS/linux/tree/9737e10c1c8511b147fc5183e4f3d90ac1494c86)
и [DTS Note Air 1](https://github.com/GlassineOS/linux/blob/9737e10c1c8511b147fc5183e4f3d90ac1494c86/arch/arm64/boot/dts/qcom/sdm636-onyx-noteair.dts)
дают значительно более близкую базу. Сначала diff против тега upstream,
отдельно SoC, board DTS и нестандартный display. Слово «mainline» для ветки
Glassine означает новое ядро с патчами, не всё уже upstream.

| Узел | Сравнение с Note Air 1 | Решение |
|---|---|---|
| CPU/PMIC/eMMC | **VERIFIED_DEVICE** у Kon‑Tiki 2 SDM636/PM660+PM660L, тот же секторный размер; **VERIFIED_SOURCE** код для Note Air 1 и SDM636 есть | **INFERRED**: reuse host drivers, clocks, SPMI/RPM/PSCI, проверить regulator/phandles, reserved memory/boot chain/ICE. Не копировать OPP или DDR параметры. |
| E-Ink | **VERIFIED_DEVICE** `ED078KH4`; совпадают 1872×1404, TC358762 @0b и MAX17135 @48, не матрица/film/timings. Note Air 10.3″, ES103TC2/ES103TD1C1 и 85 Hz заявлены им (**COMMUNITY_REPORTED**). | **INFERRED**: reuse DRM MDSS/DSI link concepts, mode-safe power sequence и `epd` CPU scheduler; нужны собственные link parameters, firmware и panel driver configuration. Обычный upstream `tc358762` не drop-in для custom command mode. |
| Touch/Hall | **VERIFIED_DEVICE** FocalTech @08, Wacom не bound; **VERIFIED_SOURCE** Note Air DTS `cypress,tt21000` и pen. | **INFERRED**: проверить `edt-ft5x06`/совместимый FocalTech protocol, IRQ/reset, transform; GPIO/Hall перенести только после сверки polarity и входов. |
| Свет и PM | **VERIFIED_DEVICE** LM3630A @38, две строки; **COMMUNITY_REPORTED** у Note Air deep SoC idle и Hall wake. | **INFERRED**: reuse Linux [`lm3630a_bl`](https://github.com/torvalds/linux/blob/v6.12/drivers/video/backlight/lm3630a_bl.c); проверить routing/драйв и suspend без предположения о калибровке. |
| Радио/DSP | **VERIFIED_DEVICE** icnss и WCN3990 BT node; **COMMUNITY_REPORTED** Note Air с OEM radio blobs и QRTR helpers. | **INFERRED**: нужный board config/firmware и remoteproc/RPM sequencing, сверить transport, `rmtfs`/TFTP/pd-mapper/diag sink, не брать чужой NVM. |

**INFERRED**, порядок: (1) DT audit и безопасный RAM-only debug boot после
проверки выхода; (2) UART только при документировании, иначе USB gadget,
ramoops и SSH; (3) eMMC read-first, input/backlight; (4) validate idle/suspend
без питания панели, затем документированная panel bring-up с правильным WBF;
(5) radio/ALSA/GPU. Проверять отдельно SoC PM и panel PM, без tests на
неустановленных VCOM/HV параметрах. Не использовать `/dev/mem`, register
scans, generic MAX17135 write или модификацию ABL как первый инструмент.
**UNKNOWN**: возможность чистого upstream без локальных DRM/DSI/PM патчей.
