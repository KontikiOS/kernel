# Владение OSM, CPRh и переходами сна

**VERIFIED_SOURCE:** [адреса S](STOCK_DVFS_REVERSE_ENGINEERING.md);
[X, условие](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/clk/qcom/clk-cpu-osm-660.c#L1217-L1223),
[X, sequencer и APM](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/clk/qcom/clk-cpu-osm-660.c#L2261-L2348).
`secure_init` назван обманчиво: true при **наличии** `qcom,osm-no-tz`.
Это договор DT, не определение прав пробным доступом или результат SMC.

| Сторона | Доказано в источнике | Не установлено |
|---|---|---|
| XBL, ABL, TZ/HYP | `hw-discovery@41417fcc:docs/reverse-engineering/boot-chain.md` описывает ABL handoff и правки FDT. В извлечённом DT нет `osm-no-tz`, `osm-pll-setup`, ACD resources | Кто загрузил microcode, какие firewall/PLL настройки оставлены, меняет ли ABL свойства именно при RAM boot |
| Stock normal world | S:bec53c–560, bebc0c–10: пропускает дополнительную загрузку sequencer, ITM handoff и `SPM_CC_CTRL`; S:bed4dc–f4 обходит отдельный PLL setup. CPRh corners, LUT, CC/LLM, FSM, OSM clocks и ENABLE на успешном пути остаются | Возможность тех же доступов до настройки питания и в другом boot context |
| SCM | `SEQ(n)=B+0x300+4n`. В обычной ветке MEM-ACC 55–58 и L 32, условно 88; APM 72,15,31,76 через `scm_io_write` (S:bea3e0…4ac, beb604…63c), threshold mirror +1048 напрямую при ненулевом пороге | Успех вызовов не проверяется последовательно; допустимые адреса, ABI, сохранение, readback и rollback для native неизвестны |
| RPM / PSCI | Stock DTS:8491–8709 описывает SPM CPU, L2, CCI, флаг `notify-rpm` у глубокого уровня CCI. RPM CX/MX votes не заменяют APC | Нет доказательства RPM-вызова для каждого OSM index или автоматического восстановления всех блоков |

**INFERRED:** наиболее согласованная модель — частичная подготовка secure
world плюс обязательная настройка stock kernel, затем autonomous runtime.
[v5 cover letter](https://lists.openwall.net/linux-kernel/2021/01/21/1494)
говорит об отсутствии полного bootloader setup и перечисляет тесты на
SDM630/MSM8998, не ONYX. Это не опровергает частичное участие TZ.
Неудачный read не лицензирует загрузку sequencer; удачный не доказывает
права W. Отдельно различать cold boot, warm reboot и путь RAM boot:
запуск того же загрузчика не означает наследование состояния Android.

## Утрата контекста

**VERIFIED_SOURCE:** [6.12 flat idle states](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/boot/dts/qcom/sdm630.dtsi#L221-L324)
и stock hierarchical PSCI IDs — разные описания, не переносить числа.
Stock S:a22ac0…b88 меняет clock references при hotplug.
[CPR suspend/resume](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/365e6cbdef02a80f31b5b0f9629b07a3701e98dc/drivers/regulator/cpr3-regulator.c#L6105-L6157)
и S:58d110…158, 58d19c…208: CPRh отличается от обычного CPR3,
останавливает/условно возобновляет loop, не загружает заново все corners
в этом callback. Это предположение stock о сохранности, не гарантия.

| Граница | Контракт будущего драйвера; аппаратная сохранность UNKNOWN |
|---|---|
| WFI / CPU retention | Не менять policy mask; учитывать CC/`set-ret-inactive`, WFx droop. Не считать остановку счётчика изменением MHz |
| CPU off/on | Остановить новые запросы при последнем offline, дождаться in-flight; на online проверить generation, clock refs и active siblings |
| Cluster collapse | Инвалидировать readiness; проверить mux/PLL lock, AUX, OSM enable/LUT, CPRh interface/loop, APM и LMH до разморозки |
| System suspend / RPM sleep | До потери clocks заморозить обе policy, дренировать IRQ/work, согласовать votes с владельцем PM. После — сначала доступность питания/clock и firmware contract, затем проверка состояния обеих сторон. Нельзя восстанавливать только DESIRED |
| Reboot, shutdown, unbind | Не оставлять pending transitions, не выключать shared CPU clocks и не воспроизводить снимок; новый boot требует новой аттестации |

**BLOCKED:** если контекст потерян, нужен документированный путь восстановления
владельцем или возврат в stock. До этого нет deep idle, suspend, hotplug-тестов
или переноса выводов из `idle-safe` на DVFS.
