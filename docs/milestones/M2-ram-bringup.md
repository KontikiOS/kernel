# M2 — временный Linux на Kon‑Tiki 2

**2026-12-11.** Владелец согласовал автономный `fastboot boot` из RAM
на уже разблокированном экземпляре; запись flash не согласована. Magisk и
EDL — отдельные ветки. Стоковая 3.3.2-mc, build 13752.

[Перенос готовой RAM-пробы на другой ноутбук и промпт для агента](M2-handoff.md#промпт-для-агента-на-новом-ноутбуке).

## Контроль и построение

- **VERIFIED_DEVICE**: повторный контроль, 18:50:58 UTC: оригинальный
  `boot.img` из подписанного OTA проверен по SHA-256, ABL показал
  `product=sdm660`, `unlocked=yes`. `fastboot boot` → оба `OKAY`, затем
  Android (`sys.boot_completed=1`, прежняя сборка, uptime 19.70 s).
  Приватный журнал `artifacts/analysis/m2/stock-control.*.log`.
- **VERIFIED_SOURCE**: `tools/root/inspect_image.py` для обоих образов
  подтвердил legacy v0, страницу 4096 B, kernel payload 12 965 103 B,
  `second=0`; stock boot без ramdisk, stock recovery — gzip 6 277 699 B.
  `tools/discovery/inspect_boot.py` извлёк Image (35 285 000 B) и один
  DTB (300 808 B, SHA-256
  `f41ce09a488883e0ec7df9433340e401c29bb9b4562c26edbe38330a796d4f12`).
  В тестовый boot переносится оригинальный сжатый payload с этим DTB
  без переупаковки ядра и без изменения аппаратных параметров DTB.
  Payload boot и recovery совпадает побайтно (SHA‑256
  `bc7a1e37daa492e6612fd1f15106054cc4f2f60adecb452cbf27470bbe3c86f2`);
  распакованный Image: `13980d0b2c3922fd9cc726cb189173616e3c39f3305852d7212af331cb49a412`.
- Статический BusyBox Debian 13 ARM64 `1:1.37.0-6+b9` получен из Debian
  Archive. Для `InRelease` потребованы две валидные подписи (ключи stable
  и trixie archive сверены с опубликованными fingerprint); отдельная
  подпись неизвестного ключа не использовалась. Проверены SHA-256
  `Packages.xz` из `Release` и `.deb` из списка пакетов, через `readelf`
  проверены AArch64 и отсутствие `PT_INTERP`. Пакет:
  `c833be48abfa16bc19c4966ec93e289ff1ce5d2f1476cad3a57bd105378cd15c`.
- `python3 tools/boot/build_ram_probe.py STOCK_BOOT BUSYBOX NEW_OUTPUT_DIR`
  проверяет хэши обоих входов и строит deterministic gzip/newc со
  статическими `/dev/console`, `/dev/null`, `/init` и BusyBox. В заголовке
  сохранены штатные адреса и cmdline, добавлены `rdinit=/init konos_probe=1`,
  обновлены размер ramdisk и legacy ID. Образ unsigned; OEM подпись
  другого payload не переносится. Контроль v1: SHA-256
  `5ec1395e9f95b997bd17f2ad2e54cf42ae8142a24a6a38dc0c8de0e98670cbc1`.

## Проверка `/init` и возврат

- **VERIFIED_DEVICE**: в штатном ядре встроены gzip initrd, script binfmt,
  DWC3/UDC (`a800000.dwc3`), configfs и USB NCM; `DEVTMPFS` выключен.
- Подтверждение — USB-продукт `KonOS-RAM-Probe` и `konos-ram-probe-v1`,
  `pid=1 uid=0` по HTTP `192.168.249.2:8080` на отдельной USB NCM-сети,
  хост `.1/30`, без DNS, gateway и default route. Только статическая
  диагностика, без root shell или доступа к дискам. `/init` запускает
  автоматический reboot через 100 s; таймер не действует, если `/init`
  не запустился. При зависании сначала штатный возврат, не повторять пробу.
- `rdinit=/init` имеет эффект только если ABL передал initrd и ядро его
  распаковало. В штатном Android ABL/DT передаёт `skip_initramfs`;
  в [сопоставимом downstream 4.4](https://github.com/LineageOS/android_kernel_xiaomi_sdm660/blob/lineage-20/init/initramfs.c)
  этот флаг пропускает внешнее initramfs. Это гипотеза для RAM-ветки,
  а не вывод из самого `Booting OKAY`. Не менять AVB, ABL или подписи.

### Результат первой RAM-пробы

- **VERIFIED_DEVICE**, 18:53:59–18:54:34 UTC: один `fastboot boot` образа
  v1, `Sending` и `Booting` → `OKAY`, exit 0. KonOS NCM не появился;
  ADB подтвердил Android 3.3.2-mc (`sys.boot_completed=1`, uptime 19.82 s).
  Это быстрее 100-секундного таймера `/init`. Приватный журнал:
  `artifacts/analysis/m2/probe-v1-run.*.log`.
- **VERIFIED_DEVICE**: после этой загрузки DT `chosen/bootargs` содержал
  `konos_probe=1`, `rdinit=/init` и `skip_initramfs`. Разность
  `linux,initrd-end` − `linux,initrd-start` равна **1 016 900 B**, точно
  размеру ramdisk v1. Сохранены только разрешённые признаки и длина, не
  полная cmdline и не физические адреса. ABL передал ядру параметры и
  диапазон требуемой длины; содержимое RAM побайтно не считывалось.
- **INFERRED**: основной блокер — политика `skip_initramfs`, а не отказ
  загрузчика принять unsigned legacy v0. Не доказаны `/init`, NCM на
  устройстве или root shell. Тот же image повторно не загружать. Дальше:
  искать документированный RAM-режим с initrd или подготовить собственное
  совместимое ядро/DT и проверить офлайн; механизмы проверки не обходить,
  recovery BCB и разделы не писать.

### Mainline: встроенный initramfs и привязка платы

- **VERIFIED_SOURCE**: скачан `linux-6.12.tar.xz` с kernel.org, проверена
  detached-подпись несжатого tar ключом из kernel.org WKD (Greg
  Kroah-Hartman, `647F28654894E3BD457199BE38DBBDC86092693E`). Прямой
  keyserver не дал пригодного keyring; архив до проверки не распаковывался.
  SHA‑256 архива: `b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb`.
  Точное соответствующее дерево ONYX 4.4.194 не найдено. Отдельный штатный
  `fastboot boot` в recovery-режиме с внешним образом не подтверждён.
- **Host smoke — full system**: `ARCH=arm64 LLVM=1`, `allnoconfig` с
  `tools/boot/mainline-probe.config` и `CONFIG_INITRAMFS_SOURCE` на
  несжатый `probe.cpio`; `make Image.gz`. Для первого образа потребовались
  `EXPERT` для отключения `BLOCK` и явный `SHMEM` для `TMPFS`; итоговый
  конфиг отключает block layer, MMC, модули, DRM и framebuffer. На QEMU
  11.1.4 (`virt`, Cortex-A53, без дисков и сетевых устройств) встроенный
  `/init` выдал `konos-ram-probe-v1 pid=1 uid=0` в serial console с
  `-append 'console=ttyAMA0 rdinit=/init skip_initramfs konos_probe=1'`.
  Mainline сообщил, что `skip_initramfs` — неизвестный параметр; OEM
  bootloader, его настройки и штатное ядро не менялись. SHA‑256
  `Image.gz`: `f14bd8c18cdd697b6cbd8846b963a24a9281cf4c8d256090f06ec1a161f7b884`;
  лог `artifacts/analysis/m2/mainline-build.*/virt.log`. В QEMU не
  проверялись Qualcomm UDC и NCM.
- **VERIFIED_SOURCE / UNKNOWN hardware**: mainline `sdm636.dtsi`
  наследует `sdm660.dtsi` и `sdm630.dtsi`. Sony Xperia 10 Plus имеет тот
  же SoC ID, а физические узлы DWC3 `a800000` и QUSB2 `c012000` совпадают
  по адресам со stock ONYX. Но ONYX определяет свои границы питания PHY
  (PM660L L1/L7 и PM660 L10), legacy USB role через PM660 PD PHY и свои
  резервы RAM, включая splash/pstore. В частности, фиксированная область
  Venus из mainline совпадает по началу со stock pstore, но не по размеру
  и назначению. Sony DTB собран лишь для сравнения, на BOOX не отправлялся.
  Перед новым `fastboot boot` нужен минимальный **Kon‑Tiki 2 DTS**:
  сверить память, родительские цепи USB-регуляторов и VBUS, оставить
  только USB peripheral и отключить панель, eMMC и вторичные устройства.
- **VERIFIED_DEVICE**: штатный Android на этом экземпляре показывает два
  банка RAM суммарно 3 197 894 656 B. Все десять фиксированных записей
  `reserved-memory/*/reg` укладываются в банки RAM и не перекрываются.
  Девять совпадают с OTA DTB; длина `splash_region` в live DT —
  `0x2300000` вместо `0x23ff000` в OTA, при том же начале. Это измеренное
  различие, не доказательство, что хвост региона свободен для нового ядра.
  Сохранены только allowlist свойств памяти в `stock-memory-v1.json`.
- **VERIFIED_SOURCE / UNKNOWN hardware**: в stock DT питание USB2 PHY
  задано как PM660L L1 (800 000–925 000 µV), PM660 L10
  (1 780 000–1 950 000 µV) и PM660L L7 (2 700 000–3 125 000 µV).
  Для L7 downstream указывает `parent-supply` на PM660 L10; mainline
  описывает общий вход группы L3/L5/L7/L8, а Sony привязывает его к BOB.
  Не переносить связь Sony и не считать stock phandle схемой питания.
  С текущим кабелем штатный UDC работает на `high-speed`, поэтому для
  первой пробы не требуется включать SuperSpeed.
- **Offline review и разбор первой mainline-пробы**:
  `tools/boot/sdm636-onyx-kontiki2-review.dts` собран препроцессором Clang
  и DTC 1.7.0 на базе `sdm636.dtsi`, `pm660.dtsi` и `pm660l.dtsi` v6.12.
  Удалён наследуемый `zap_shader_region` (`gpu@fed00000`, за пределами
  видимой RAM `0xfe9c0000`); оставшиеся 15 `no-map` узлов образуют четыре
  непересекающихся интервала внутри двух банков RAM и полностью покрывают
  все 10 фиксированных диапазонов `stock-memory-v1.json`. Подключены
  регуляторы `&rpm_requests` (`pm660l` `s2`/`l1`/`l7`/`bob`, `pm660`
  `s4`/`l10`/`l13` с диапазонами из `stock.dts`; `l13` — `always-on`/
  `boot-on` для LPDDR4), `&qusb2phy0` (`l1`/`l10`/`l7`) и `&usb3` /
  `&usb3_dwc3` (`high-speed`, `dr_mode = "peripheral"`,
  `qcom,select-utmi-as-pipe-clk`, без `extcon`, что в `dwc3-qcom.c`
  включает `sw_vbus` override). Девять узлов (`usb3_qmpphy`, `usb2`,
  `sdhc_1`, `sdhc_2`, `mdss`, `adreno_gpu`, `venus`, `remoteproc_mss`,
  `adsp_pil`) оставлены `disabled`. DTC предупреждает о `/memory` без
  unit address (сохранённая форма OTA/stock с нулевым `reg`) и о лишних
  `#address-cells`/`#size-cells` в upstream `pm660.dtsi`.
- **VERIFIED_DEVICE** (проба `mainline-boot-v2`, 19:52:20–19:55:19 UTC):
  `fastboot boot` образа `konos-mainline-probe.img` (`8b9dfd42e6d4b4b375e420ea2ec0c78a69caaa0246a7be8004b35e273a92cdad`,
  4 096 000 B) прошёл `Sending` и `Booting` → `OKAY`, exit 0. В отличие от
  стоковой пробы v1, Android не загрузился; спустя >140 s на USB не
  появились ни `1d6b:0104` NCM, ни `18d1:4ee2` Android, ни `05c6:9008` EDL.
  Повторная отправка не выполнялась; после штатного аппаратного сброса
  (~20 s Power) устройство вернулось в Android 3.3.2-mc (`13752`,
  `sys.boot_completed=1`, uptime `33.27 s`; в `/sys/fs/pstore/` виден
  `console-ramoops-0`, закрытый от UID 2000).
- **VERIFIED_SOURCE** (отличия `v2`, не установленная причина остановки):
  `splash@9d400000` не совпадает с путём `/reserved-memory/splash_region`,
  который ищет ABL. Повторный разбор показал, что эта ветка может вывести
  `ERROR: Could not get splash memory region node`, но затем продолжает к
  `/chosen`, а не возвращает ошибку вызывающему коду.
  `allnoconfig` также выбрал `ARM64_VA_BITS_52` и `ARM64_LPA2`, без
  `RELOCATABLE`. В Linux 6.12 цикл `wfe/wfi` при проверке VA52 относится к
  вторичным CPU; первичное отображение в `pi/map_kernel.c` умеет выбрать
  VA48 без LPA2. См. [передачу управления ABL](../reverse-engineering/boot-chain.md#передача-управления-arm64-из-ota-abl).
- **VERIFIED_DEVICE** (проба `mainline-boot-v3`, 21:12:00–21:14:49 UTC):
  `fastboot boot` образа `05bd1dc7f3655e57865e59d8c356ba9ddbd5498ac5608559e95ecc7a26db1784`
  (4 112 384 B, DTB `30dbd98f5af046c7026b04ac6832086620f0811602518b697865118f85b48258`
  с `splash_region@9d400000`, `VA_BITS_48`, `RELOCATABLE`) прошёл `Sending` и
  `Booting` → `OKAY`, exit 0, но спустя ~140 s на USB не появились ни
  `1d6b:0104`, ни Android. После ручного сброса (~20 s Power) устройство
  вернулось в Android `13752` (`sys.boot_completed=1`, uptime `236.55 s`,
  `/sys/fs/pstore` пуст).
- **VERIFIED_SOURCE** (возможная причина зависания `v3` в `drivers/tty/serial/msm_serial.c`
  и `build_mainline_boot.py`): в заголовок образа `v3` переносилась стоковая
  cmdline с `earlycon=msm_serial_dm,0xc170000` (сама ABL её не добавляет),
  а при `CONFIG_SERIAL_MSM_CONSOLE=y` `__msm_console_write` на раннем
  `parse_early_param()` бесконечно ждёт `while (!(msm_read(port, MSM_UART_SR) & MSM_UART_SR_TX_READY)) cpu_relax()`,
  если контроллер UART2 не тактирован; к тому же `CONFIG_PANIC_TIMEOUT=0`
  не давал перезагрузки при панике.
- **Изменения `v4`**: в `tools/boot/mainline-probe.config`
  отключён `CONFIG_SERIAL_MSM` и задан `CONFIG_PANIC_TIMEOUT=10`;
  `tools/boot/build_mainline_boot.py` теперь ставит чистую cmdline
  `rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10`
  без `earlycon=msm_serial_dm`. На плате это не устранило отсутствие USB и
  автоматического возврата; состояние UART во время `v3` не измерялось.

### Аппаратная диагностика после `v4`

Все пробы — один `fastboot boot` каждого образа, без записи разделов.
Во всех случаях `Sending` и `Booting` вернули `OKAY`. Это результат
протокола Fastboot, а не наблюдение исполнения Linux.

| Образ | Изменение | **VERIFIED_DEVICE** |
|---|---|---|
| `mainline-boot-v4` | Убраны UART earlycon и драйвер MSM serial, `panic=10` | За ~140 s ни NCM, ни Android. |
| `psci-stub-boot` | Короткий ARM64 Image с `PSCI SYSTEM_RESET` через SMC и резервной веткой сброса | Android USB появился на 25-й секунде. |
| `diag-kinit-boot` | `emergency_restart()` сразу после ожидания `kthreadd_done` | Ни NCM, ни Android за окно наблюдения. |
| `diag-startk-boot` | `emergency_restart()` сразу после `setup_arch()` | Ни NCM, ни Android за ~60 s. |

Приватные журналы: `mainline-probe-v4-run.log`, `psci-stub-run.log`,
`diag-kinit-run.log`, `diag-startk-run.log` в `artifacts/analysis/m2/`.
SHA-256 диагностических boot-образов:

```text
6aff5c4ed241467c13bd0f81fed4bf7d19bc5c3c9d3afc8cbc95945637f0969f  psci-stub-boot
e6a36b177b610244cb37bb758cf43ced9008cdcede4bb0342f4d94ba1c7f1c06  diag-kinit-boot
6866245fdaabc7d211ee649d6d0375579ce1bf2a9f3cff9ec84b313b05ab0463  diag-startk-boot
```

**INFERRED:** короткий stub совместим с передачей управления в этом формате
и даёт наблюдаемый возврат. USB-результат не различает SMC и резервную
ветку stub и не подтверждает загрузку полноразмерного ядра. Неудачный
`emergency_restart()` также не доказывает, что CPU не дошёл до точки вызова:
он зависит от зарегистрированного способа сброса, а не напрямую эквивалентен
коду stub. Интервал `Image` → `setup_arch()` — рабочая гипотеза, не строгая
верхняя граница зависания. Перед следующей пробой ADB снова подтвердил штатный
`Kon_Tiki2`, `sys.boot_completed=1` и `4.4.194-perf-g59cec5a-dirty`.

**`diag-startkernel-smc` (22:04 UTC).** На базе `.config` `mainline-v4`
собран отдельный `Image.gz` в локальной копии Linux 6.12. В начало
`start_kernel()` добавлен прямой `smc #0` с `w0=0x84000009`, `x1–x3=0`;
если вызов возвращается, CPU остаётся в цикле `wfe`. В дизассемблере это
первые инструкции функции, без пролога. В отличие от `emergency_restart()`,
проба не зависит от того, успел ли Linux зарегистрировать reset handler,
и не использует резервную ветку stub. В QEMU `virt,virtualization=on`,
`-cpu cortex-a53 -no-reboot` трасса `-d int` показала SMC, обработанный как
PSCI; QEMU завершился с кодом 0. Исходное дерево Linux не менялось.

- Упаковка: `tools/boot/build_mainline_boot.py` с проверенным stock boot,
  диагностическим `Image.gz` и тем же DTB `30dbd98f…`; v0, страница 4096 B,
  `ramdisk=0`, 4 104 192 B. SHA-256 boot-образа:
  `c9994f13c9d9085e917ca7dfb422b9a26936f325892f645cbf2fb50683e241a5`.
- **VERIFIED_DEVICE:** ADB перед входом в Fastboot подтвердил Android 13752;
  `product=sdm660`, `unlocked=yes`. Один `fastboot boot` вернул оба `OKAY`.
  За 65 s штатный Android не появился по ADB; после таймаута не обнаружено
  известных USB VID:PID читалки. Запрошен штатный ручной возврат кнопкой
  Power, повторной загрузки не было. Лог: `diag-startkernel-smc/device-run.log`.
- **UNKNOWN:** отрицательный результат не различает остановку до
  `start_kernel()` и неработающий SMC при состоянии CPU после раннего
  старта ядра. Этот образ не повторялся. Перед контролем ниже владелец
  вручную вернул штатный Android; ADB подтвердил `Kon_Tiki2`,
  `sys.boot_completed=1`, build `13752`.

### Контроль входа и границы MMU на полноразмерном v4

**VERIFIED_SOURCE:** основа этих проб — несжатый `Image` от `v4`,
7 534 600 B, SHA-256
`366b29878900f4dfc44de3e1b753423debde5d12bacacfb1e999921156ea933c`.
`llvm-nm -n vmlinux` и `llvm-objdump -d vmlinux` дают смещения от `_text`.
Менялись только указанные диапазоны в отдельных копиях Image; оригинальный
64-байтный заголовок, встроенный initramfs и местоположение символов сохранены.
Сжатие `gzip -n -9 -c Image > Image.gz`, затем `build_mainline_boot.py`
с тем же stock boot и DTB `30dbd98f…`: каждый образ 4 108 288 B, legacy
v0, `ramdisk=0`, та же cmdline. Распаковкой проверены Image и appended DTB.

| Образ | Изменение в Image | Результат на BOOX |
|---|---|---|
| `diag-primary-entry-v4` | В `primary_entry` (`+0x3d4038`) 52 B кода из короткого stub (`[0x40,0x74)`), исходный переход из заголовка сохранён | **VERIFIED_DEVICE**, 22:20:52 UTC: оба `OKAY`, Android `18d1:4ee2` и завершённая загрузка 13752 по ADB через 26 s, без Power. |
| `diag-pre-mmu-v4` | Тот же блок после `bti` в `__primary_switch` (`+0x3d43fc`), перед вызовом `__enable_mmu`; `primary_entry` штатный | **VERIFIED_DEVICE**, 22:28:10 UTC: оба `OKAY`, Android USB и завершённая загрузка 13752 по ADB через 27 s, без Power. |
| `diag-post-mmu-v4` | Возврат из `__enable_mmu` (`+0x3d4408`) перенаправлен на проверку `CurrentEL=EL1` и `SCTLR_EL1.M=1` в заполнении той же страницы (`+0x3d4540`, 108 B), ещё до `__pi_early_map_kernel` | **VERIFIED_DEVICE**, 22:52:41 UTC: оба `OKAY`, exit 0. Fastboot исчез при `t=1 s`; до конца 75 s окна на том же порту не наблюдалось ни Android, ни NCM, ни повторного Fastboot, ни EDL. Потребовался ручной возврат. |
| `diag-pre-sctlr-v4` | После проверки гранулы, записи `TTBR0/TTBR1` и `isb` инструкция `msr SCTLR_EL1, x0` (`+0x3d43b8`) заменена переходом на исходный 52-байтный блок сброса (`+0x3d4540`) | **VERIFIED_DEVICE**, 23:07:20 UTC: оба `OKAY`, exit 0. Fastboot исчез при `t=1 s`, Android `18d1:4ee2` и завершённая загрузка 13752 по ADB через 27 s, без Power. |
| `diag-sctlr-roundtrip-v4` | Тот же переход `+0x3d43b8` → `+0x3d4540`; перед неизменным блоком сброса добавлена 64-байтная проверка `SCTLR_EL1.M: 0 → 1 → 0` с восстановлением исходного `SCTLR_EL1` | **VERIFIED_DEVICE**, 2026-12-12 14:00:57 UTC: оба `OKAY`, exit 0. За 75 с не вернулся, потребовался Power. Не повторять. |
| `diag-sctlr-noi-v4` | Как `roundtrip`, но запрошено `I=0`, `M=C=1` | **VERIFIED_DEVICE**, 2026-12-12 14:18:37 UTC: оба `OKAY`, exit 0. За 75 с не вернулся, потребовался Power. Не повторять. |
| `diag-sctlr-nom-v4` | Как `noi`, но запрос и проверка `M=0` | **VERIFIED_DEVICE**, 2026-12-12 14:36:15 UTC: оба `OKAY`, exit 0. Android по ADB за 26.18 с без Power. |
| `diag-sctlr-noc-v4` | Как `noi`, но `C=0`, то есть `M=1, C=I=0` | **VERIFIED_DEVICE**, 2026-12-12 14:45:18 UTC: оба `OKAY`, exit 0. За 75 с не вернулся, потребовался Power. Не повторять. |
| `diag-idmap-ng0-v4` | `roundtrip` с нулём вместо чтения BSS в `create_init_idmap`, запрос `M=C=I=1` | **VERIFIED_DEVICE**, 2026-12-12 14:55:25 UTC: оба `OKAY`, exit 0. Android по ADB за 26.68 с без Power. |
| `diag-ng0-pre-ret-v4` | `ng0` со штатным участком от записи TTBR0 до последнего `isb` вместо раннего ухода на маркер | **VERIFIED_DEVICE**, 2026-12-12 15:06:25 UTC: оба `OKAY`, exit 0. Android по ADB за 25.29 с без Power. |
| `diag-ng0-post-ret-v4` | Штатный `ret` из `__enable_mmu`, маркер на адресе возврата `+0x3d4408` | **VERIFIED_DEVICE**, 2026-12-12 15:16:57 UTC: оба `OKAY`, exit 0. Android по ADB за 26.22 с без Power. |
| `diag-ng0-post-map-v4` | Маркер на адресе возврата из `__pi_early_map_kernel` (`+0x3d4420`) | **VERIFIED_DEVICE**, 2026-12-12 15:27:52 UTC: оба `OKAY`, exit 0. Android по ADB за 25.21 с без Power. |
| `diag-ng0-high-v4` | С высокого адреса `__primary_switched` после `bti c` переход в idmap через `x16` | **VERIFIED_DEVICE**, 2026-12-12 15:36:07 UTC: оба `OKAY`, exit 0. Android по ADB за 26.28 с без Power. |
| `diag-ng0-start-v4` | Штатный `__primary_switched`, маркер вместо первой инструкции `start_kernel` | **VERIFIED_DEVICE**, 2026-12-12 15:48:24 UTC: оба `OKAY`, exit 0. Android по ADB за 26.26 с без Power. |

На каждой аппаратной пробе проверены `Kon_Tiki2`/`13752`, `product=sdm660`,
`unlocked=yes`; USB наблюдался на том же порту до 75 s. Время отсчитывалось
от завершения `fastboot boot`, не от сброса. Для `post-mmu` и `pre-sctlr`
Fastboot был привязан к физическому USB-порту; по одному `fastboot boot`
в отдельных сеансах, без прошивки. После таймаута `post-mmu` владелец
выполнил ручной возврат кнопкой Power; ADB подтвердил `Kon_Tiki2`,
`sys.boot_completed=1`, build `13752`. Записи — только в
`artifacts/analysis/m2/diag-{primary-entry,pre-mmu,post-mmu,pre-sctlr}-v4/device-run.log`.

```text
c68c1c72d4f499f572a2366a851da6a1c6b9a756a88f031c18d5c9fba03049e2  diag-primary-entry-v4/boot/konos-mainline-probe.img
c554989d2946b658ea57f24b31bed6a22e7fe1bf9c2c2a39a4c946eed6c79bc3  diag-pre-mmu-v4/boot/konos-mainline-probe.img
c0477fdfc1445c63a8a86af938c2b557d0ed7c830252c0648601ddf8e3ffa5a9  diag-post-mmu-v4/boot/konos-mainline-probe.img
07c8453d3854dcc105931ed17ecc2922d0f1d6cee537ff9f9ab3e1e161a764af  diag-pre-sctlr-v4/boot/konos-mainline-probe.img
2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21  diag-sctlr-roundtrip-v4/boot/konos-mainline-probe.img
4f1ff6b840303ab9959a8381f3418bfc4c8e1d55502ba005f7ffaa0eaac33b19  diag-sctlr-noi-v4/boot/konos-mainline-probe.img
cbef75557063c3aa888811b623d53557552f16e6a3e2066857e71a86ad08236e  diag-sctlr-nom-v4/boot/konos-mainline-probe.img
24d69a5d3b2b366e8431876cfb005c97ad6306cdd4dd5d073b9f9eb2077f906b  diag-sctlr-noc-v4/boot/konos-mainline-probe.img
ffff0f7deb47a3765dc50c38bf825618932fc8440bb2e1e245932e71c57fd92c  diag-idmap-ng0-v4/boot/konos-mainline-probe.img
f9b0f8aa475c1403a55c8deee70e2520f1a9991f80846f381a03a18571473473  diag-ng0-pre-ret-v4/boot/konos-mainline-probe.img
71bef18ce73698ff3d03f08f518d3be8ce87f65f2fe2f6a4095051994e48b1c0  diag-ng0-post-ret-v4/boot/konos-mainline-probe.img
91f6647c4066b3160209d0d44100beb39e6a23f1daba6bc2ee9670f49660e9cf  diag-ng0-post-map-v4/boot/konos-mainline-probe.img
1de5ad053eaf3da96c84766a1118de73ec3fe999cf07a5cb125a7f397b054548  diag-ng0-high-v4/boot/konos-mainline-probe.img
72edfb3ec4c6c17b7a1fa7ce888ca48a9bcbc9438c43734d79791fb3b92b278d  diag-ng0-start-v4/boot/konos-mainline-probe.img
```

**Host smoke:** маркеры завершили QEMU 11.1.4 с кодом 0 при
`-machine virt,virtualization=on -cpu cortex-a53 -m 256M -nodefaults
-display none -serial none -monitor none -nic none -no-reboot -d in_asm,int
-D TRACE -kernel Image.gz`. Для второго размещения — `-kernel tramp.Image
-device loader,file=Image,addr=0x40280000,force-raw=on`; трамплин сохраняет
аргументы `x0–x3` и прыгает по этому адресу. Трасса показывает SMC,
обработанный как PSCI, из EL2 для `primary-entry` и из EL1 для остальных;
резервный путь на BOOX по USB неотличим от SMC.
`diag-post-mmu-v4/checkpoint.S` собран через `clang --target=aarch64-linux-gnu -c`
и `llvm-objcopy -O binary --only-section=.text`; релокаций нет. Маркер
без стека выполняется по тождественному отображению, после проверки
`SCTLR_EL1.M` очищает биты `M/C/I` с барьерами и проверяет, что `M=0`,
прежде чем вызвать сброс (SMC и резервный `PS_HOLD`). Трасса подтверждает
проход через `__enable_mmu`, маркер и успешный PSCI в QEMU, не
доступность `PS_HOLD` в QEMU. Для `pre-sctlr` при размещениях
`0x40200000` и `0x40280000` трасса показывает обе записи `TTBR` и `isb`,
переход вместо записи `SCTLR_EL1`, затем SMC. Это контроль кода маркера,
не эмуляция BOOX ABL или прошивки SDM636.

`diag-sctlr-roundtrip-v4` меняет только `Image[0x3d4540:0x3d45b4]`
относительно проверенного `pre-sctlr`. Код из
[`tools/boot/sctlr-roundtrip.S`](../../tools/boot/sctlr-roundtrip.S)
проверяет EL1 и `M=0`, пишет оригинальное для `v4` значение из `x0`,
выполняет `isb`, проверяет `M=1`, восстанавливает сохранённый `SCTLR_EL1`
и допускает сброс только после `isb` и проверки `M=0`. Всё в той же
4 KiB странице idmap, без стека, штатного `ic iallu` и `ret` из
`__enable_mmu`. В QEMU при `0x40200000` и `0x40280000` видны обе записи
`SCTLR_EL1` и SMC, обработанный как PSCI; оба запуска завершились с кодом 0.

**Граница доказанного:** на BOOX `ng0` впервые вернул Android с маркером,
допускающим сброс только после проверки `SCTLR_EL1.M: 0 → 1 → 0`.
Затем `pre-ret` вернул Android с тем же условием после штатных `ic iallu`
и барьеров, `post-ret` — с маркером на адресе возврата из `__enable_mmu`.
`post-map` вернул Android с маркером после `__pi_early_map_kernel`.
`high` вернул Android с маркером на входе в `__primary_switched`.
Это свидетельство перехода на виртуальный адрес ядра и обратно в idmap,
а `start` — на адресе входа в `start_kernel`, после `finalise_el2`.
Это не подтверждает успешный поиск `/chosen` или тело `start_kernel`.
Отрицательный `post-mmu` не доказывает, что MMU не включилась: мог не
сработать маркер или путь сброса. То же ограничение относится к
отрицательным `roundtrip`, `noi` и `noc`. Эти образы не повторять.
`/init`, NCM и 100 s watchdog на BOOX по-прежнему не подтверждены.

### 2026-12-12 UTC — остановка до RAM-пробы `diag-sctlr-roundtrip-v4`

**Хост:** SHA-256 извлечённого `konos-mainline-probe.img` совпал с
`2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21`
из [M2-handoff](M2-handoff.md). Первый `getvar product` завершился
по таймауту (124): у процесса не было доступа к USB-узлу. Пользователь
уже состоял в `adbusers`; `newgrp adbusers` дал доступ без установки ПО.

**VERIFIED_DEVICE:** до перехода в загрузчик ADB показал `device`,
`Kon_Tiki2`, `sys.boot_completed=1`, `13752`. На том же порту Fastboot
`18d1:d00d` ответил `product: sdm660`, но на `fastboot getvar unlocked`
вернул `FAILED (remote: 'unknown command')`. **UNKNOWN:** статус
разблокировки в этом сеансе. Это не ответ `no`; прежнее `yes` не заменяет
текущую проверку. Проверять текст ответа, а не только код выхода клиента.

`fastboot boot` не выполнялся: оба `OKAY`, exit code загрузки и окно
75 s неприменимы. В 13:15:06 UTC выполнен `fastboot reboot` (`OKAY`),
в 13:15:32 UTC ADB подтвердил `device`, `Kon_Tiki2`, `1`, `13752`.
Эти 26 s — возврат по команде, не результат маркера MMU.

**VERIFIED_DEVICE, повторная проверка без загрузки образа.** До перехода
в 13:20:33 UTC ADB подтвердил ту же тройку, `ro.boot.flash.locked=0` и
`ro.boot.verifiedbootstate=orange`. На единственном BOOX с привязкой
`fastboot -s usb:3-4` (порт этого сеанса) раздельные запросы с паузой
дали `product: sdm660`, затем в 13:20:51 UTC тот же `FAIL` для `unlocked`
при exit 0. `fastboot reboot` в 13:20:58 UTC → `OKAY`; в 13:21:24 UTC
ADB снова показал `device`, `Kon_Tiki2`, `1`, `13752`. **Ни одной**
команды `fastboot boot` в этих двух сеансах. Свойства Android не заменяют
подтверждение от Fastboot.

**Хост, не BOOX.** Версия `37.0.1-android-tools` совпала с указанной в
[M1](M1-report.md#журнал-устройства-utc). С локальным ответчиком по
[Fastboot TCP](https://android.googlesource.com/platform/system/core/+/refs/heads/main/fastboot/README.md)
после `FB01` клиент отправил `getvar:unlocked`. В отдельных запусках
ответы `FAILunknown command` и `OKAYyes` дали разные сообщения, но оба
exit 0. Это проверка клиента, не захват USB-трафика.

**VERIFIED_SOURCE, только OTA.** Повторно извлечены `boot.img` и `abl.elf`
из публичного UPX, оба SHA-256 совпали с M1. Для статической проверки
распаковать LZMA с `abl.elf+0x3078`, взять PE с `+0xb8` распакованных
данных. В RVA этого PE путь `0x26a64–0x26a78` передаёт `unlocked` и
`yes`/`no` в список переменных (`0x29cf4`). При исчерпании списка команд
(`0x25c04–0x25c68`) формируется `unknown command`, а при отсутствии
переменной (`0x29aa0–0x29acc`) — `GetVar Variable Not found`. **UNKNOWN:**
совпадение установленного ABL с OTA и причина отказа на USB.

**VERIFIED_DEVICE, обратный порядок.** После повторной сверки SHA-256 и
ADB `Kon_Tiki2 / 1 / 13752` переход в 13:33:33 UTC. На том же порту
первый `getvar unlocked` в 13:33:47 UTC дал `unlocked: yes`, второй
`getvar product` в 13:33:53 UTC — `FAILED (remote: 'unknown command')`.
`fastboot reboot` в 13:34:00 UTC → `OKAY`, ADB в 13:34:27 UTC подтвердил
`device`, `Kon_Tiki2 / 1 / 13752`. Образ не отправлялся.

**INFERRED:** отказ следует за позицией второго запроса, а не за именем
переменной. Влияние повторного открытия USB пока не установлено.

**Хост, не BOOX — один клиент, два запроса.** Для воспроизведения запустить
локальный Fastboot TCP-ответчик на `127.0.0.1:PORT`, задать
`target=tcp:127.0.0.1:PORT` и выполнить только блок `check_fastboot` из
[handoff](M2-handoff.md). После обмена `FB01` каждый пакет — длина
(8 байт big-endian) и данные. В одном соединении клиент `37.0.1-android-tools`
отправил `getvar:unlocked`, затем `getvar:product`, даже при `FAIL` на первом.

| Ответы по порядку (каждый вариант — новый запуск) | Exit клиента под `timeout` | Exit блока |
|---|---:|---:|
| `OKAYyes`, `OKAYsdm660` | 0 | 0 |
| Один ответ заменён на `FAILunknown command`, пустой `OKAY` или неверное значение (`OKAYno`, `OKAYYes`, `OKAYsdm660x`) | 0 | 1 |
| Закрытие соединения вместо второго ответа | 0 | 1 |
| Молчание вместо первого или второго ответа до таймаута 5 с | 124 | 124 |

Все 11 TCP-сценариев прошли. Отдельно на подставном выводе Bash блок
отклонил пропуск каждой строки, дубликат, перестановку и верный текст при
exit 7. Это проверка клиента и блока Bash, не USB.
Нельзя складывать ответы из разных входов в Fastboot или запрашивать `getvar all`.

**VERIFIED_DEVICE, один процесс, 2026-12-12 UTC.** В каждом отдельном
сеансе сверены SHA-256 handoff и `Kon_Tiki2 / 1 / 13752`. На единственном
BOOX `18d1:d00d` выполнялся блок `check_fastboot` с указанием физического
порта. Во всех трёх случаях: `unlocked: yes`, затем `getvar:product FAILED
(remote: 'unknown command')`, клиент 0, блок 1. Везде `fastboot reboot`
на том же порту дал `OKAY`, ADB подтвердил `device`, `Kon_Tiki2 / 1 / 13752`.

| Порт и условие на хосте | getvar | reboot | Android по ADB |
|---|---|---|---|
| `3-4`, один процесс вместо двух | 13:46:42 | 13:46:49 | 13:47:15 (+26 с) |
| `3-3`, другой разъём того же контроллера, LPM `enabled` | 13:50:33 | 13:50:41 | 13:51:07 (+26 с) |
| `3-3`, LPM `disabled` до первого запроса | 13:52:37 | 13:52:46 | 13:53:11 (+25 с) |

В последнем сеансе владелец временно записал `0` в
`power/usb2_hardware_lpm` только для проверенного USB-узла Fastboot на
ноутбуке. Подтверждено `enabled` → `disabled`; при возврате в Android
появился новый узел `18d1:4ee2`. Это не проверка с отключённым LPM
с момента подключения. `fastboot boot` не вызывался; оба `OKAY` загрузки
и 75 с на автовозврат неприменимы.

**INFERRED:** для отказа не требуется повторное открытие USB другим
процессом. Смена разъёма и отключение LPM после перечисления USB не
устранили отказ. **UNKNOWN:** причина и результат через отдельный USB-хаб.

**Статическая сверка handoff, не новая сборка Linux и не запуск QEMU.**
Из проверенного v0 выделены gzip-поток и остаток payload (DTB `30dbd98f…`).
SHA-256 распакованного `Image` —
`d30b5b07a17232d7652fe99e45932ccb1d6955378b714260cf8feb3386a9376f`.
Для восстановления `pre-sctlr` заменить `[0x3d4540,0x3d45b4)` последними
52 байтами этого диапазона и 64 нулями; для `v4` обнулить и эти 52 байта
и вернуть слово `0xd5181000` little-endian по `0x3d43b8`. Оба SHA-256
`Image` совпали с эталонами ниже. Обратная сборка по процедуре M2
с `llvm-mc -triple=aarch64-linux-gnu -filetype=obj` вместо `clang -c`
дала тот же 64-байтный маркер без релокаций. Упаковка с проверенным OTA
`boot.img` воспроизвела оба хэша boot-образов; `cmp` для roundtrip
подтвердил побайтное совпадение с handoff.

### 2026-12-12 UTC — одна RAM-проба roundtrip

**Хост:** в отличие от предыдущей попытки, до перехода в Fastboot владелец
на 90 с задал `18d1:d00d:k` в изначально пустом
`/sys/module/usbcore/parameters/quirks`. [Linux: `k` — `USB_QUIRK_NO_LPM`](https://github.com/torvalds/linux/blob/v7.0/drivers/usb/core/quirks.c).
У нового узла на `3-3` прочитано `quirks=0x400`, атрибут
`power/usb2_hardware_lpm` отсутствовал. В 14:02:17 список правил снова
пуст. **INFERRED:** отключение LPM до обнаружения устройства могло помочь;
один успех не устанавливает причину. Изменять глобальные параметры
ноутбука без согласия не следует; это не замена проверкам Fastboot.

**VERIFIED_DEVICE**, тот же Kon‑Tiki 2:

| UTC | Наблюдение |
|---|---|
| 14:00:22–23 | SHA-256 `2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21` совпал с handoff. ADB `device`, `Kon_Tiki2 / 1 / 13752`, переход в загрузчик. |
| 14:00:38 | `fastboot -s usb:3-3 getvar unlocked getvar product` → `unlocked: yes`, `product: sdm660`, exit 0. |
| 14:00:57.785 | После повторной сверки SHA-256 и того же USB-узла один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.103 с, `Booting OKAY` 0.020 с. |
| 14:00:58.009 | Exit 0, клиент показал 0.127 с. От завершения команды: на `t=1.01 с` порт исчез; до конца 75 с без Power не наблюдалось возврата USB или полного Android. Проверка возврата завершилась с кодом 2. |
| 14:06:00 | После ручного возврата владельцем кнопкой Power по ADB подтверждены `device`, `Kon_Tiki2`, `sys.boot_completed=1`, `13752`, USB `18d1:4ee2`. Это время проверки, не длительность загрузки. Второй отправки не было. |

### Разбор roundtrip и один контроль: `diag-sctlr-noi-v4`

**VERIFIED_SOURCE / статический анализ.** Оригинального `vmlinux` v4 в
handoff нет. Смещения сверены по восстановленному `Image` v4 (`366b2987…`)
и [Linux 6.12 arm64](https://github.com/torvalds/linux/tree/v6.12/arch/arm64),
не по новому ядру. Для дизассемблирования на хосте:

```bash
llvm-objcopy -I binary -O elf64-littleaarch64 \
  --rename-section=.data=.text,alloc,load,readonly,code,contents Image.v4 offline.o
llvm-objdump -d --start-address=0x3d4038 --stop-address=0x3d4534 offline.o
llvm-objdump -d --start-address=0x3e5334 --stop-address=0x3e53e8 offline.o
```

- Пусть `B` — фактический физический адрес начала `Image`. Заголовок ARM64:
  `text_offset=0`, `image_size=0x7a0000`, `flags=0xa`. Поле `kernel_addr`
  legacy v0 (`0x8000`) не измеряет `B` после распаковки ABL. **UNKNOWN:**
  `B`, выравнивание, состояние кэшей и содержимое таблиц на BOOX.
- `kernel/head.S`: `primary_entry` вызывает `__pi_create_init_idmap`
  (`+0x3e5334`) с корнем `B+0x410000`, `clrmask=0`. `kernel/pi/map_range.c`
  строит тождественные отображения `[B+0x10000,B+0x410000)` ROX и
  `[B+0x410000,B+0x7a0000)` RW/NX. При грануле 4 КиБ полный выровненный
  блок может быть 2 МиБ, иначе идёт спуск к страницам. Для `B` кратного
  2 МиБ маркер попадает в полный блок, при смещении `+0x80000` — в
  неполный блок со страницами. В обоих случаях он внутри ROX. При `x19=0`
  после `dmb sy` инвалидируются таблицы; иначе чистится код до `+0x3d4534`,
  не весь маркер в заполнении с `+0x3d4540`. Ветка на BOOX неизвестна.
- `mm/proc.S`, `__cpu_setup` (`+0x3d446c`): `MAIR_EL1=0x40044ffff`
  (Attr0 Normal WB), `TCR_EL1=0x30b5503510 | (IPS << 32)`, `IPS` из
  `PARange` с ограничением 5; `T0SZ=T1SZ=16`, обе гранулы 4 КиБ.
  `__primary_switch` подаёт `B+0x410000` в TTBR0 и `B+0x3d6000` в TTBR1.
- В маркере после проверок EL1 и `M=0` запись `SCTLR_EL1` из `x0`
  (`+0x3d4554`) и `isb` предшествуют чтению `M` (`+0x3d455c`). Нужны
  исполнение по idmap, `M=1`, `dsb sy`, восстановление `x9`, `isb` и
  `M=0`. При отказе проверки — `wfi` в цикле, не сброс. Штатные `ic iallu`,
  `dsb nsh`, `isb`, `ret` из `__enable_mmu` не исполняются. Только после
  проверок идёт `SMC PSCI SYSTEM_RESET` (`+0x3d4598`), при возврате —
  резервный `PS_HOLD`. Отсутствие USB не локализует сбой между этими этапами.

**INFERRED, одна гипотеза:** зависит ли исход от включения кэширования
инструкций при переходе? В `diag-sctlr-noi-v4` меняется только бит `I`
запрашиваемого `SCTLR_EL1` (12), `M=C=1` сохранены. Автовозврат поддержал
бы зависимость от `I`, но не доказал бы неисправность кэша или штатный
`ret`. Повторный отрицательный результат не отличит срыв трансляции от
отказа проверки или сброса. Аппаратный результат `noi` приведён ниже.

Из проверенного несжатого `Image` roundtrip в новой приватной директории
с проверенными OTA `boot.img` и `board.dtb` v4:

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.roundtrip').read_bytes())
assert hashlib.sha256(img).hexdigest() == 'd30b5b07a17232d7652fe99e45932ccb1d6955378b714260cf8feb3386a9376f'
assert struct.unpack_from('<I', img, 0x3d452c) == (0xf29b23a0,)
img[0x3d452e] ^= 2  # movk x0, #0xd91d → #0xc91d
assert hashlib.sha256(img).hexdigest() == '1c91af08826d1d13e4e8104e014ff9e8eefd83124e097b7e33309991cfc9d544'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 4f1ff6b840303ab9959a8381f3418bfc4c8e1d55502ba005f7ffaa0eaac33b19 \
  boot/konos-mainline-probe.img | sha256sum -c
```

`REPO` — абсолютный путь к KonOS. Распаковкой проверены v0, отсутствие
внешнего ramdisk, прежние cmdline и DTB, один изменённый бит в `Image`.
**QEMU 11.1.4, не BOOX:** оба образа при `B=0x40200000` и `0x40280000`
прошли host smoke выше с `-d in_asm,int,cpu` (4 из 4, exit 0). Для второго
адреса `tramp.Image` — первые 64 Б `Image` с `b +0x7fffc` по смещению 4.
В трассах `TCR=0x32b5503510`, на `+0x3d4564` прочитано `M=C=1`, `I=1`
для roundtrip и `I=0` для контроля; на `+0x3d4580` восстановлено
`0x30500800`, затем SMC из EL1 обработан как PSCI. Это не проверка
физического кэша, `PS_HOLD` или ABL.

### 2026-12-12 UTC — одна RAM-проба `diag-sctlr-noi-v4`

**VERIFIED_DEVICE**, тот же BOOX Kon‑Tiki 2, единственный Android/Fastboot
на `3-3`. SHA-256 `4f1ff6b840303ab9959a8381f3418bfc4c8e1d55502ba005f7ffaa0eaac33b19`
сверен перед переходом в загрузчик и повторно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 14:18:16 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом владелец временно задал на хосте `18d1:d00d:k`. |
| 14:18:31.983 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 14:18:37.463 | Одна команда `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.103 с, `Booting OKAY` 0.020 с. |
| 14:18:37.687 | Fastboot exit 0. Порт исчез на `t=1.01 с` от завершения команды. |
| 14:19:53.011 | За 75 с без Power не наблюдалось ни возврата USB, ни полного Android. Проверка возврата: exit 2. В 14:19:57 подтверждено снятие правила хоста. |
| 14:28:12 | После ручного возврата владельцем через Power ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`, USB `18d1:4ee2`. Это время проверки, не длительность загрузки. Повтора не было. |

**INFERRED:** одного изменения `I` оказалось недостаточно для автовозврата.
**UNKNOWN:** дошёл ли процессор до записи, что прочитано обратно, сработал
ли путь сброса. Успех Fastboot не даёт этих данных.

### Контроль без трансляции: `diag-sctlr-nom-v4`

**VERIFIED_SOURCE**, тот же восстановленный `Image.v4`, не оригинальный
ELF. Успешный `pre-sctlr` сразу исполнял сброс в `+0x3d4540`; он не
проверял 64 Б маркера и сброс в `+0x3d4580`. При `x19 != 0` вызов из
`+0x3d408c` чистит код до `__idmap_text_end` (`+0x3d4534`): цикл
`+0x1d814…+0x1d848` округляет начало вниз и выполняет `dc cvac`, пока
адрес строки меньше конца. При выровненном `B` и строке 64 Б последняя
строка начинается в `+0x3d4500`, маркер за её пределами. При `x19=0`
это не тот путь: инвалидируются таблицы. В обоих случаях маркер и сброс
внутри расчётного ROX idmap; это не доказывает видимость кода на BOOX.

**Гипотеза:** сможет ли тот же маркер вернуть Android, если не включать
трансляцию? Относительно `noi` оставляем `I=0, C=1`, обе записи, барьеры,
смещения и сброс. Меняем только запрашиваемый `M` и соответствующий
ожидаемый ответ (`0 → 0 → 0` вместо `0 → 1 → 0`). Это два изменённых
бита в `Image`, не две независимые пробы. Автовозврат поддержал бы
зависимость от перехода `M=1`, но не доказывал бы ошибку таблиц или
включение MMU. Без возврата сначала проверять общий путь маркера и сброса,
а не считать трансляцию причиной. Результат на BOOX — ниже.

Для воспроизведения в новой приватной папке: `Image.noi` — несжатый
`Image` из раздела `noi` выше, `boot.img`, `board.dtb` и `REPO` те же.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.noi').read_bytes())
assert hashlib.sha256(img).hexdigest() == '1c91af08826d1d13e4e8104e014ff9e8eefd83124e097b7e33309991cfc9d544'
assert struct.unpack_from('<I', img, 0x3d452c) == (0xf29923a0,)
assert struct.unpack_from('<I', img, 0x3d4560) == (0x360000ca,)
img[0x3d452c] ^= 0x20  # movk x0, #0xc91d → #0xc91c
img[0x3d4563] ^= 1     # tbz → tbnz w10, #0, .Lstop
assert hashlib.sha256(img).hexdigest() == '437eb8962bd10aad19cd3cdecd9159052d929c2997396bc2a3cf328f2a72f40a'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' cbef75557063c3aa888811b623d53557552f16e6a3e2066857e71a86ad08236e \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б, распаковкой проверены v0, отсутствие внешнего
ramdisk, cmdline, DTB и исходные 52 Б сброса. **QEMU 11.1.4**, те же
параметры и два размещения, что у `noi`: 2/2 exit 0. В обеих трассах
`x19=0`, на `+0x3d4564` прочитано `M=0, C=1, I=0`, на `+0x3d4580`
восстановлено `0x30500800`, затем SMC обработан как PSCI. Это проверка
маркера без трансляции, не проверка таблиц, BOOX ABL или `PS_HOLD`.

### 2026-12-12 UTC — одна RAM-проба `diag-sctlr-nom-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`cbef75557063c3aa888811b623d53557552f16e6a3e2066857e71a86ad08236e`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 14:35:56 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом владелец временно задал на хосте `18d1:d00d:k`. |
| 14:36:11.646 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 14:36:15.634 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.110 с, `Booting OKAY` 0.020 с. |
| 14:36:15.865 | Fastboot exit 0. Порт исчез на `t=1.00 с`, вернулся как `18d1:4ee2` на `t=26.11 с` от завершения команды. |
| 14:36:42.051 | На `t=26.18 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. В 14:37:16 проверено снятие правила хоста. |

**INFERRED:** общий код маркера и сброса способен вернуть Android при
`M=0`. Разница с `noi` согласуется с зависимостью от перехода `M=1`.
Это не прямое чтение регистра на BOOX; точка отказа `noi` и фактический
путь сброса `nom` (SMC или резервная ветка) **UNKNOWN**.

### Контроль кэширования данных: `diag-sctlr-noc-v4`

**Гипотеза:** зависит ли автовозврат при `M=1, I=0` от `SCTLR_EL1.C`?
База сравнения — **`noi`, не `nom`**. Меняется только `C` с 1 на 0.
Проверка `M: 0 → 1 → 0`, восстановление регистра, код таблиц, TCR/MAIR
и сброс неизменны. Между включением и восстановлением в маркере нет
явных обращений к данным; для исполнения всё равно нужна трансляция
инструкций. Успех поддержал бы зависимость от `C`, но не доказал бы
дефект кэша. Отказ не докажет ошибку таблиц. Результат на BOOX — ниже.

В новой приватной папке с теми же входами, что для `nom`:

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.noi').read_bytes())
assert hashlib.sha256(img).hexdigest() == '1c91af08826d1d13e4e8104e014ff9e8eefd83124e097b7e33309991cfc9d544'
assert struct.unpack_from('<I', img, 0x3d452c) == (0xf29923a0,)
img[0x3d452c] ^= 0x80  # movk x0, #0xc91d → #0xc919
assert hashlib.sha256(img).hexdigest() == '6dc5c39e32b3a4e8d56a246755beb17601ddbcf691c5afceb3089f21eb186d9c'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 24d69a5d3b2b366e8431876cfb005c97ad6306cdd4dd5d073b9f9eb2077f906b \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Распаковкой сверены v0, отсутствие внешнего
ramdisk, cmdline, DTB и блок сброса. **QEMU 11.1.4**: `noi` и `noc`
при трёх размещениях ниже, 6/6 exit 0. Для смещения `+0x8000` в
трамплине по смещению 4 — `b +0x7ffc`. В трассах `x19=0`, при чтении
`M=1, I=0`, `C=1` у `noi` и `C=0` у `noc`, затем восстановление
`0x30500800` и SMC, обработанный как PSCI.

**Проверка idmap только в QEMU.** Отдельно у `noc` вместо обычной
трассировки использованы `-accel tcg,one-insn-per-tb=on -d cpu,nochain`
и `-dfilter` для двух диапазонов по 4 Б с адресов `B+0x3e527c` и
`B+0x3e52b4` (`str x8, [x22]` в `map_range`). По парам `x22 → x8`
перед записями восстановлены дескрипторы. От корня `B+0x410000` для
каждой из 1936 страниц `[B+0x10000,B+0x7a0000)` проверены тождественная
трансляция и атрибуты ROX до корня, RW/NX с корня. Занято 6 страниц
таблиц. Эти адреса — примеры, не измерение размещения BOOX.

| `B` | Записей дескрипторов | Отображение маркера | Дескриптор |
|---|---:|---|---|
| `0x40200000` | 1430 | блок 2 МиБ | `0x0040000040400781` |
| `0x40208000` | 1430 | блок 2 МиБ | `0x0040000040400781` |
| `0x40280000` | 919 | страница 4 КиБ | `0x0040000040654783` |

### 2026-12-12 UTC — одна RAM-проба `diag-sctlr-noc-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`24d69a5d3b2b366e8431876cfb005c97ad6306cdd4dd5d073b9f9eb2077f906b`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 14:44:56 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом владелец временно задал на хосте `18d1:d00d:k`. |
| 14:45:12.504 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 14:45:18.139 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.110 с, `Booting OKAY` 0.020 с. |
| 14:45:18.370 | Fastboot exit 0. Порт исчез на `t=1.01 с` от завершения команды. |
| 14:46:33.692 | За 75 с без Power не наблюдалось возврата USB или полного Android. Проверка возврата: exit 2. В 14:46:40 подтверждено снятие правила хоста. |
| 14:48:44 | После ручного возврата через Power ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`, USB `18d1:4ee2`. Это время проверки, не длительность загрузки. Повтора не было. |

**INFERRED:** при запросе `M=1` отключения `C` и `I` для автовозврата
оказалось недостаточно. Это не локализует сбой на конкретной инструкции.

### Раннее чтение BSS: `diag-idmap-ng0-v4`

**VERIFIED_SOURCE:** в [Linux v6.12](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/cpufeature.c#L114)
`arm64_use_ng_mappings` изначально `false`, но хранится в `.bss`.
`PTE_MAYBE_NG` участвует в `PAGE_KERNEL_ROX` и `PAGE_KERNEL` при создании
начального idmap до очистки BSS. [Исправление upstream 363cd2b81cfd](https://github.com/torvalds/linux/commit/363cd2b81cfdf706bbfc9ec78db000c9b1ecc552)
переносит переменную в `.data` через `__read_mostly`. Это исправление для
сборки из исходников, не описание аппаратного результата на BOOX.

**Статический анализ именно v4:** `__pi_create_init_idmap` загружает
байт `B+0x735238` (`adrp` в `+0x3e5338`, `ldrb w8,[x8,#0x238]` в
`+0x3e5344`). `orr x22,x9,x8,lsl #11` в `+0x3e5360` использует весь
байт, а не только младший бит. `Image` заканчивается на `+0x72f808`;
очистка `[B+0x72f808,B+0x795000)` в `__pi_early_map_kernel` (`+0x3e4e34`
… `+0x3e4e4c`) выполняется только **после** штатного возврата из
`__enable_mmu`. В диагностике до неё не доходим. Значение `0x02` вместо
`0` добавляет `0x1000` через OR, что может изменить физическую страницу.

**QEMU 11.1.4, воспроизведение на хосте.** При `B=0x40280000` в запуске
с трамплином дополнительно задать **только в эмуляторе**:

```bash
printf '\002' > bss-02.bin
# К параметрам QEMU вместо обычного -d добавить:
# -device loader,file=bss-02.bin,addr=0x409b5238,force-raw=on \
# -d in_asm,cpu -dfilter 0x40665334+0xc0,0x40654540+0x80 -D before-02.trace
```

| Несжатый `Image` | Без подстановки | С байтом `0x02` |
|---|---|---|
| `roundtrip` | PSCI, exit 0 | Сразу после `msr` по PC `0x40654558` вместо `isb` прочитано `00000000` (`udf #0`), таймаут 2 с, exit 124. |
| `nom` | PSCI, exit 0 | PSCI, exit 0: с `M=0` эти таблицы не нужны. |
| `ng0` | PSCI, exit 0 | По тому же PC `d5033fdf` (`isb`), затем PSCI, exit 0. |

По трассам `str x8,[x22]` как выше при подстановке `0x02` код построения
таблиц в `nom` (тот же, что у `roundtrip`) даёт в слоте `0x406942a0`
дескриптор `0x0040000040655783` вместо `0x0040000040654783` у `ng0`.
Адрес `0x40654558` попадает на `0x40655558`, где в `Image` нули.
При `B=0x40208000` у маркера блок 2 МиБ, а не страница 4 КиБ:
бит 12 там не выбирает следующую страницу. **UNKNOWN:** реальный `B`,
тип дескриптора, начальный байт и причина отказа на BOOX. QEMU показывает
возможный механизм, не измеряет состояние читалки.

**Один контроль относительно `roundtrip`**, не `noc`: заменить только
эту загрузку на `mov w8,wzr`. Начальное значение для построения idmap —
ноль; саму память не меняем. Запрос `M=C=I=1`, проверка `M: 0 → 1 → 0`
и сброс прежние. Это диагностический эквивалент начального значения,
не замена исправлению upstream для полноценного ядра. Для воспроизведения
в новой приватной папке с проверенными `Image.roundtrip`,
`boot.img`, `board.dtb` и `REPO` из раздела `noi`:

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.roundtrip').read_bytes())
assert hashlib.sha256(img).hexdigest() == 'd30b5b07a17232d7652fe99e45932ccb1d6955378b714260cf8feb3386a9376f'
assert struct.unpack_from('<I', img, 0x3e5344) == (0x3948e108,)
struct.pack_into('<I', img, 0x3e5344, 0x2a1f03e8)
assert hashlib.sha256(img).hexdigest() == '6b7ed250c4f10894937b0358513cfe965629fdbec73005c4cbeb869fa31bc998'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' ffff0f7deb47a3765dc50c38bf825618932fc8440bb2e1e245932e71c57fd92c \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Распаковкой сверены v0, отсутствие внешнего
ramdisk, cmdline, DTB и единственная замена инструкции. В QEMU `ng0`
при `B=0x40200000`, `0x40208000` и `0x40280000` с обычной памятью и с
`0x02` по `B+0x735238` прошёл 6/6 запусков: прочитано `M=C=I=1`,
восстановлено `0x30500800`, затем SMC обработан как PSCI, exit 0.

### 2026-12-12 UTC — одна RAM-проба `diag-idmap-ng0-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`ffff0f7deb47a3765dc50c38bf825618932fc8440bb2e1e245932e71c57fd92c`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 14:55:05 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом владелец временно задал на хосте `18d1:d00d:k`. |
| 14:55:20.887 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 14:55:25.615 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.101 с, `Booting OKAY` 0.020 с. |
| 14:55:25.838 | Fastboot exit 0. Порт исчез на `t=1.01 с`, вернулся как `18d1:4ee2` на `t=26.62 с` от завершения команды. |
| 14:55:52.519 | На `t=26.68 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. В 14:56:27 проверено снятие правила хоста. |

**INFERRED:** разница с `roundtrip` в одной инструкции и воспроизведение
в QEMU поддерживают гипотезу раннего чтения BSS. USB не даёт прямой
трассы исполнения. **UNKNOWN:** реальный `B`, исходный байт на BOOX,
конкретный дескриптор и механизм сброса. `0x02` подставлялся только в QEMU.

### До возврата из `__enable_mmu`: `diag-ng0-pre-ret-v4`

Контроль: пройдёт ли с `ng0` штатная последовательность от
записи TTBR0 до последнего `isb` перед `ret`? Проверка EL1 и сохранение
`SCTLR_EL1` перенесены перед TTBR0: вместо `mov x2,x2` переход к прежнему
маркеру. Оттуда `+0x3d4554` возвращает управление на `+0x3d43a8`.
Диапазон `[+0x3d43a8,+0x3d43cc)` побайтно совпадает с `Image.v4`, включая
`msr SCTLR_EL1,x0; isb; ic iallu; dsb nsh; isb`. Вместо `ret` — переход
на прежнюю проверку `M=1`, восстановление и сброс. Это не проверка самого
`ret`. Результат на BOOX — ниже.

Для воспроизведения в новой приватной папке `Image.ng0` — несжатый
`Image` из раздела `ng0`, `boot.img`, `board.dtb` и `REPO` те же.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.ng0').read_bytes())
assert hashlib.sha256(img).hexdigest() == '6b7ed250c4f10894937b0358513cfe965629fdbec73005c4cbeb869fa31bc998'
for pc, old, new in [
    (0x3d43a4, 0xaa0203e2, 0x14000067),  # b +0x3d4540 (смещения от B)
    (0x3d4554, 0xd5181000, 0x17ffff95),  # b +0x3d43a8
    (0x3d43b8, 0x14000062, 0xd5181000),  # msr SCTLR_EL1, x0
    (0x3d43cc, 0xd65f03c0, 0x14000064),  # b +0x3d455c
]:
    assert struct.unpack_from('<I', img, pc) == (old,)
    struct.pack_into('<I', img, pc, new)
assert hashlib.sha256(img).hexdigest() == '2b1ca801491f34e8d450cf40fccedb2d08f955deb40a78acfc6c294ebf59596f'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' f9b0f8aa475c1403a55c8deee70e2520f1a9991f80846f381a03a18571473473 \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Проверены v0, отсутствие внешнего ramdisk,
cmdline, DTB и четыре изменённые инструкции. **QEMU 11.1.4:** те же три
размещения и два состояния памяти, что у `ng0`, 6/6 exit 0. В трассах
проверен порядок переходов через `+0x3d43cc` к `+0x3d455c` без выхода на
`+0x3d4408`, чтение `M=C=I=1`, восстановление `0x30500800` и SMC → PSCI.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-pre-ret-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`f9b0f8aa475c1403a55c8deee70e2520f1a9991f80846f381a03a18571473473`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 15:06:06 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом на хосте проверено временное `18d1:d00d:k`. |
| 15:06:20.492 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:06:25.242 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.110 с, `Booting OKAY` 0.019 с. |
| 15:06:25.472 | Fastboot exit 0. Порт исчез на `t=1.01 с`, вернулся как `18d1:4ee2` на `t=25.12 с` от завершения команды. |
| 15:06:50.755 | На `t=25.29 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. |

**INFERRED:** результат согласуется с исполнением штатной последовательности
вплоть до `isb` на `+0x3d43c8`. USB не даёт прямой трассы CPU. Вместо
`ret` исполнялся переход к маркеру. Образ не повторять.

### После возврата из `__enable_mmu`: `diag-ng0-post-ret-v4`

Относительно `pre-ret` восстанавливаем штатный `ret` и переносим переход
к тому же маркеру на адрес возврата из `bl __enable_mmu`. В `Image.v4`
на `+0x3d4408` стоит `adrp x1,...` для подготовки стека. Эту инструкцию
заменяем переходом: стек и `__pi_early_map_kernel` ещё не проверяем.
Исправление `ng0` сохраняется. Результат на BOOX — ниже.

Для воспроизведения в новой приватной папке `Image.pre-ret` — несжатый
`Image` из раздела `pre-ret`, `boot.img`, `board.dtb` и `REPO` те же.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.pre-ret').read_bytes())
assert hashlib.sha256(img).hexdigest() == '2b1ca801491f34e8d450cf40fccedb2d08f955deb40a78acfc6c294ebf59596f'
for pc, old, new in [
    (0x3d43cc, 0x14000064, 0xd65f03c0),  # ret
    (0x3d4408, 0xd0001e01, 0x14000055),  # b +0x3d455c (смещение от B)
]:
    assert struct.unpack_from('<I', img, pc) == (old,)
    struct.pack_into('<I', img, pc, new)
assert hashlib.sha256(img).hexdigest() == 'bde0683140be086fda3eaeb90eb8019a64ed1ee831d9e2661c3fb013107ff924'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 71bef18ce73698ff3d03f08f518d3be8ce87f65f2fe2f6a4095051994e48b1c0 \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Проверены v0, отсутствие внешнего ramdisk, cmdline,
DTB, две замены и совпадение `[+0x3d43a8,+0x3d4408)` с `Image.v4`.
**QEMU 11.1.4:** те же три размещения и два состояния памяти, 6/6 exit 0.
Перед `ret` проверен `x30=B+0x3d4408`, в трассах последовательность
`+0x3d43cc → +0x3d4408 → +0x3d455c` без вызова `+0x3e4e18`,
чтение `M=C=I=1`, восстановление `0x30500800` и SMC → PSCI.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-post-ret-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`71bef18ce73698ff3d03f08f518d3be8ce87f65f2fe2f6a4095051994e48b1c0`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 15:16:36.965 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом проверено временное `18d1:d00d:k`. |
| 15:16:52.378 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:16:57.781 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.106 с, `Booting OKAY` 0.020 с. |
| 15:16:58.008 | Fastboot exit 0. Порт исчез на `t=1.01 с`, вернулся как `18d1:4ee2` на `t=26.12 с` от завершения команды. |
| 15:17:24.229 | На `t=26.22 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. |
| 15:25:52 | На хосте после 20-минутного окна для `pre-ret` и `post-ret` подтверждён пустой список USB quirks. |

**INFERRED:** результат согласуется с прохождением штатного `ret` из
`__enable_mmu` на `+0x3d4408`. Показаний регистров с BOOX нет. Не повторять.

### Возврат из `__pi_early_map_kernel`: `diag-ng0-post-map-v4`

**VERIFIED_SOURCE:** в [Linux v6.12, `early_map_kernel`](https://github.com/torvalds/linux/blob/v6.12/arch/arm64/kernel/pi/map_kernel.c)
сначала вызывается `map_fdt()`, затем очищается BSS и выполняется поиск
`/chosen`. В `Image.v4` есть **второе** чтение `B+0x735238` до очистки:
`+0x3e4eb0: ldrb w9,[x9,#0x238]`, затем `+0x3e4ecc: orr x4,x12,x9,lsl #11`.
Оно влияет на атрибуты отображения FDT. В диагностике здесь тоже берём
ноль; чтение `+0x3e4f2c` после очистки не меняем. Для сборки из исходников
нужно одно исправление `363cd2b81cfd`, а не правки отдельных инструкций.

Восстанавливаем подготовку стека и вызов C-функции. Сохранённое значение
`SCTLR_EL1` переносим из `x9` в `x28`: `x9` перезаписывается в вызываемом
коде, `x28` сохраняется и восстанавливается в `+0x3e4f80` и `+0x3e518c`.
Маркер заменяет загрузку адреса `__primary_switched` на `+0x3d4420`.
Переход к виртуальному адресу ядра не проверяется. Результат на BOOX — ниже.

В новой приватной папке `Image.post-ret` — несжатый `Image` из раздела
`post-ret`, `boot.img`, `board.dtb` и `REPO` те же.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.post-ret').read_bytes())
assert hashlib.sha256(img).hexdigest() == 'bde0683140be086fda3eaeb90eb8019a64ed1ee831d9e2661c3fb013107ff924'
for pc, old, new in [
    (0x3d4408, 0x14000055, 0xd0001e01),  # adrp x1, early_init_stack
    (0x3d4420, 0x580000c8, 0x1400004f),  # b +0x3d455c (смещение от B)
    (0x3d454c, 0xd5381009, 0xd538101c),  # mrs x28, SCTLR_EL1
    (0x3d4550, 0x37000149, 0x3700015c),  # tbnz w28, #0, stop
    (0x3d4568, 0xd5181009, 0xd518101c),  # msr SCTLR_EL1, x28
    (0x3e4eb0, 0x3948e129, 0x2a1f03e9),  # mov w9, wzr
]:
    assert struct.unpack_from('<I', img, pc) == (old,)
    struct.pack_into('<I', img, pc, new)
assert hashlib.sha256(img).hexdigest() == '00dd12290c00fe26dcf9113f7076d76543d5146a19fb7fc2e6fbcf7acf22d3cc'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 91f6647c4066b3160209d0d44100beb39e6a23f1daba6bc2ee9670f49660e9cf \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Проверены v0, отсутствие внешнего ramdisk, cmdline,
DTB, шесть замен относительно `post-ret` и совпадение `[+0x3d43a8,+0x3d4420)`
с `Image.v4`. **QEMU 11.1.4:** те же три размещения и два состояния памяти,
6/6 exit 0. В трассах `SP=B+0x796000` на входе и после возврата, два вызова
`idmap_cpu_replace_ttbr1`, возврат на `+0x3d4420`, `M=C=I=1`,
восстановление `0x30500800` из `x28`, SMC → PSCI.

**Контроль FDT только в QEMU:** при `B=0x40280000` в трамплине `+0x80000`
заменить первый `nop` на `0xd2a8a020` (`mov x0,#0x45010000`), добавить
`-device loader,file=board.dtb,addr=0x45010000,force-raw=on`. Это размещение
не кратно 2 МиБ. Сравнить `Image` с копией без последней замены `+0x3e4eb0`,
не упаковывая и не загружая контроль на BOOX. В обоих вариантах первая
замена `ng0` сохранена.

| Чтение в `map_fdt` | Байт BSS в QEMU | `x4` при входе в `map_range` для FDT | `w0` после `fdt_path_offset` на `+0x3e4e60` |
|---|---|---|---|
| Исходное | Без подстановки | `0x0068000000000703` | `0x148` |
| Исходное | `0x02` | `0x0068000000001703` | `0xfffffff7` (−9) |
| Ноль | Без подстановки или `0x02` | `0x0068000000000703` | `0x148` |

Все четыре запуска дошли до PSCI. Значит, автовозврат **не доказывает**
успешный разбор FDT. **UNKNOWN:** реальное положение FDT и значение байта
на BOOX, изменения DTB загрузчиком и результат поиска `/chosen` на устройстве.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-post-map-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`91f6647c4066b3160209d0d44100beb39e6a23f1daba6bc2ee9670f49660e9cf`
сверен до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 15:27:32.533 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом проверено временное `18d1:d00d:k`. |
| 15:27:48.277 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:27:52.409 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.106 с, `Booting OKAY` 0.020 с. |
| 15:27:52.636 | Fastboot exit 0. Порт исчез на `t=1.00 с`, вернулся как `18d1:4ee2` на `t=25.11 с` от завершения команды. |
| 15:28:17.848 | На `t=25.21 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. |

**INFERRED:** результат согласуется с возвратом из `__pi_early_map_kernel`
на `+0x3d4420`. Это не трасса исполнения и не подтверждение правильности
всех отображений. Загрузка адреса `__primary_switched` заменена переходом
к маркеру. Образ не повторять.

### Только QEMU: переход на виртуальный адрес и путь до `/init`

Для проверки без диагностического сброса использован точный `Image.v4`
(`366b2987…`), изменены только две загрузки байта: `+0x3e5344` →
`0x2a1f03e8` и `+0x3e4eb0` → `0x2a1f03e9`. SHA-256 несжатого результата
`e6d67dcb796916bae4674ee45e159f5bfd8d5f24e7db7c8d6c2afabde325df24`.
В отличие от него `post-map` содержит ещё два перехода (`+0x3d43a4`,
`+0x3d4420`) и 116 Б диагностики в заполнении с `+0x3d4540`. Это две
разные проверки. Образ без маркера не упакован для BOOX.

В QEMU 11.1.4 с трамплином `+0x80000`, `B=0x40280000`, **DTB виртуальной
машины**, `-serial stdio` вместо `-serial none`, без дисков и сети:

```bash
timeout -k 2s 125s qemu-system-aarch64 -machine virt,virtualization=on \
  -cpu cortex-a53 -m 256M -nodefaults -display none -serial stdio \
  -monitor none -nic none -no-reboot -kernel tramp-80000.Image \
  -device loader,file=Image,addr=0x40280000,force-raw=on \
  -append 'console=ttyAMA0 rdinit=/init konos_probe=1 clk_ignore_unused pd_ignore_unused panic=10'
```

В трёх отдельных запусках (без подстановки, с `0x02` по `0x409b5238`,
с заполнением `[B+0x72f808,B+0x7a0000)` байтом `0xa5` через
`-device loader,file=tail-a5.bin,addr=0x409af808,force-raw=on`) получены
`konos-ram-probe-v1 pid=1 uid=0`, затем `reboot: Restarting system`
и exit 0 через 100 с. Без подстановки трасса `-d in_asm,cpu` с фильтром
`0x40654420+0x10,0xffff8000804670f4+0x84,0xffff8000804602b4+0x40`
показала переход с `0x40654420` на `__primary_switched` по
`0xffff8000804670f4` при `x0=B` и далее вход в `start_kernel` по
`0xffff8000804602b4`. Это не проверка ABL, UDC или NCM читалки.

В четвёртом запуске с `virtualization=off`, байтом `0x02` и точной строкой
`MAINLINE_CMDLINE` из `build_mainline_boot.py` (без `console=ttyAMA0`)
ядро сообщило `CPU: All CPU(s) started at EL1`, затем тот же маркер
`pid=1 uid=0` и `reboot: Restarting system`. Exit 0 через 100.40 с.
Здесь ядро использовало DTB QEMU, не DTB BOOX и не жёстко заданный SMC.

**Офлайн-проверка содержимого:** gzip в `Image` без маркера занимает
`[+0x4279d0,+0x608143)`. SHA-256 распакованных 4 098 364 Б:
`f0e2381bf2b8868485e23e4e01f7c1a0ad6c69e1264f0369c2d08dec7db7d9e3`.
В двух архивах `newc` ровно один `init` (режим `0100755`, 1 773 Б),
побайтно совпадает с `tools/boot/ram-init.sh`. Второй архив добавляет
`debian-smoke`, но `rdinit=/init` его не выбирает. Таймер 100 с запускается
до настройки USB. Даже возврат примерно через 125 с без ответа HTTP сам
по себе не подтверждает PID и UID. Для полной пробы нужно отдельное
окно наблюдения, а не 75 с, отведённые на ранние маркеры.

### Вход в `__primary_switched`: `diag-ng0-high-v4`

В копии `post-map` восстановлена загрузка `+0x3d4420` → `0x580000c8`.
Сразу после `bti c` в `__primary_switched` на `+0x3e70f8` три инструкции
`914f5010 91157210 d61f0200` вычисляют `x16=x0+0x3d455c` и выполняют
`br x16`. SHA-256 несжатого варианта:
`c5b412a0c147d4a4ade2485ab0ba88d8dd6aace00e3f07db85874e9b45962ee3`.
В QEMU при `B=0x40200000`, `0x40208000` и `0x40280000` с обычной памятью
и с `0x02` (6/6) проверены переход на высокий адрес, возврат в idmap **до**
отключения MMU, сохранность `x28`, восстановление `SCTLR_EL1` и PSCI.
Дополнительно с `board.dtb` по `0x45010000` при `B=0x40280000` без
подстановки и с `0x02` проверены `/chosen` (`0x148`) и тот же путь сброса.
Всего 8/8 exit 0. Проверка не доходит до настройки `init_task`.
Результат на BOOX — ниже.

В новой приватной папке `Image.post-map` — несжатый `Image` из раздела
`post-map`, `boot.img`, `board.dtb` и `REPO` те же.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.post-map').read_bytes())
assert hashlib.sha256(img).hexdigest() == '00dd12290c00fe26dcf9113f7076d76543d5146a19fb7fc2e6fbcf7acf22d3cc'
for pc, old, new in [
    (0x3d4420, 0x1400004f, 0x580000c8),  # ldr x8, =__primary_switched
    (0x3e70f8, 0xb00014a4, 0x914f5010),  # add x16, x0, #0x3d4, lsl #12
    (0x3e70fc, 0x912c0084, 0x91157210),  # add x16, x16, #0x55c
    (0x3e7100, 0xd5184104, 0xd61f0200),  # br x16
]:
    assert struct.unpack_from('<I', img, pc) == (old,)
    struct.pack_into('<I', img, pc, new)
assert hashlib.sha256(img).hexdigest() == 'c5b412a0c147d4a4ade2485ab0ba88d8dd6aace00e3f07db85874e9b45962ee3'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 1de5ad053eaf3da96c84766a1118de73ec3fe999cf07a5cb125a7f397b054548 \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Проверены v0, отсутствие внешнего ramdisk,
cmdline, DTB, четыре замены и совпадение `[+0x3d43a8,+0x3d442c)` с
`Image.v4`. В трассах `x0=B` при входе на высокий адрес, `x16=B+0x3d455c`
при возврате, `M=C=I=1` перед восстановлением `0x30500800` из `x28`.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-high-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`1de5ad053eaf3da96c84766a1118de73ec3fe999cf07a5cb125a7f397b054548`
сверен по handoff до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 15:35:49.519 | ADB `device / Kon_Tiki2 / 1 / 13752`. Перед переходом проверено временное `18d1:d00d:k`. |
| 15:36:04.030 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:36:07.639 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.105 с, `Booting OKAY` 0.020 с. |
| 15:36:07.865 | Fastboot exit 0. От завершения команды: порт отсутствовал на `t=1.00 с`, `18d1:4ee2` на `25.11 с`, отсутствовал на `25.71 с`, снова `18d1:4ee2` на `26.22 с`. |
| 15:36:34.151 | На `t=26.28 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. |

**INFERRED:** результат согласуется с переходом через `x8` на высокий
адрес `__primary_switched` и возвратом через `x16` в idmap до отключения
MMU. Это не трасса CPU; источник сброса и причина краткого исчезновения
USB неизвестны. В этом варианте нет настройки `init_task`. Не повторять.

### Вход в `start_kernel`: `diag-ng0-start-v4`

Основа — `post-map`, не `high`: `__primary_switched` оставлен штатным.
Восстановлен `ldr x8` на `+0x3d4420`. До включения MMU на `+0x3d4554`
сохраняем в `x27` адрес `B+0x3d45b4`, переносим переход к TTBR0 на
`+0x3d4558`. Первую инструкцию `start_kernel` на `+0x3e02b4` заменяем
`br x27`: в idmap снова проверяем EL1 перед переходом к прежнему маркеру.
Это проверка входа, не тела `start_kernel`. SHA-256 несжатого варианта с SMC:
`ae4b6345ddab6373ba31f16caa135b44510bc752bb99deea10af90439a9d1b27`.

В новой приватной папке `Image.post-map`, `boot.img`, `board.dtb` и
`REPO` те же, что для `high`.

```bash
set -eu
umask 077
python3 - <<'PY'
import hashlib, struct
from pathlib import Path
img = bytearray(Path('Image.post-map').read_bytes())
assert hashlib.sha256(img).hexdigest() == '00dd12290c00fe26dcf9113f7076d76543d5146a19fb7fc2e6fbcf7acf22d3cc'
for pc, old, new in [
    (0x3d4420, 0x1400004f, 0x580000c8),  # ldr x8, =__primary_switched
    (0x3d4554, 0x17ffff95, 0x1000031b),  # adr x27, +0x3d45b4
    (0x3d4558, 0xd5033fdf, 0x17ffff94),  # b +0x3d43a8
    (0x3e02b4, 0xd100c3ff, 0xd61f0360),  # br x27
    (0x3d45b4, 0, 0xd538424a),           # mrs x10, CurrentEL
    (0x3d45b8, 0, 0xf100115f),           # cmp x10, #4
    (0x3d45bc, 0, 0x54fffde1),           # b.ne +0x3d4578 (wfi)
    (0x3d45c0, 0, 0x17ffffe7),           # b +0x3d455c
]:
    assert struct.unpack_from('<I', img, pc) == (old,)
    struct.pack_into('<I', img, pc, new)
assert struct.unpack_from('<I', img, 0x3d4598) == (0xd4000003,)  # smc #0
assert hashlib.sha256(img).hexdigest() == 'ae4b6345ddab6373ba31f16caa135b44510bc752bb99deea10af90439a9d1b27'
with Path('Image').open('xb') as f:
    f.write(img)
PY
gzip -n -9 -c Image > Image.gz
python3 "$REPO/tools/boot/build_mainline_boot.py" boot.img Image.gz board.dtb boot
printf '%s  %s\n' 72edfb3ec4c6c17b7a1fa7ce888ca48a9bcbc9438c43734d79791fb3b92b278d \
  boot/konos-mainline-probe.img | sha256sum -c
```

**Хост:** 4 108 288 Б. Проверены v0, отсутствие внешнего ramdisk,
cmdline, DTB и восемь замен относительно `post-map`. Байты
`[+0x3e70f4,+0x3e7178)` совпадают с `Image.v4`, в том числе вызовы
`finalise_el2` и `start_kernel`. Результат на BOOX — ниже.
В приложенном `board.dtb` у `/psci` указан `method = "smc"`, у
`usb@a800000` — `peripheral` и `high-speed`; оба MMC-контроллера и
`display-subsystem@c900000` выключены. Это свойства файла до ABL,
а не подтверждение состояния оборудования.

**QEMU 11.1.4** (`virt,virtualization=on`, Cortex-A53): те же 8 вариантов,
что для `high`, включая обе пробы с DTB платы. В 8/8 трассах после
`finalise_el2` — EL1, `x27=B+0x3d45b4`, `x28=0x30500800`. При входе
в `start_kernel` адрес возврата в `x30` соответствует `+0x3e7174`.
После `br x27` в idmap прочитано `CurrentEL=4`, проверены `M=C=I=1`,
восстановление SCTLR и SMC → PSCI, exit 0.

#### Только QEMU: как сброс может не сработать уже после входа

В QEMU 11.1.4 `virt`, Cortex-A53, `B=0x40280000`, байт `0x02`:

| Виртуализация | Инструкция сброса | Результат после входа в `start_kernel`, возврата в idmap и восстановления SCTLR |
|---|---|---|
| `on` | SMC | PSCI, exit 0 |
| `off` | SMC | `Undefined Instruction`, ELR `0x40654598`, затем `Prefetch Abort` по `0xffff800080090a00`, таймаут 5 с, exit 124 |
| `off` | HVC вместо SMC **только в QEMU** | PSCI, exit 0 |

Сбой после SMC в эмуляторе произошёл уже при выключенной MMU, когда
адрес вектора исключения оставался высоким. Это иллюстрация ограничения
диагностики по USB, не объяснение прежнего отказа BOOX и не основание
менять механизм сброса на устройстве.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-start-v4`

**VERIFIED_DEVICE** — тот же BOOX на `3-3`, SHA-256
`72edfb3ec4c6c17b7a1fa7ce888ca48a9bcbc9438c43734d79791fb3b92b278d`
сверен по handoff до перезагрузки и непосредственно перед отправкой.

| UTC | Наблюдение |
|---|---|
| 15:48:02.307 | ADB `device / Kon_Tiki2 / 1 / 13752`, временное `18d1:d00d:k` активно. |
| 15:48:16.839 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:48:24.508 | Один `timeout -k 2s 25s fastboot -s usb:3-3 boot ./konos-mainline-probe.img` (4012 KiB). `Sending OKAY` 0.104 с, `Booting OKAY` 0.020 с. |
| 15:48:24.733 | Fastboot exit 0. От завершения команды: порт отсутствовал на `t=1.01 с`, `18d1:4ee2` на `25.12 с`, отсутствовал на `25.63 с`, снова `18d1:4ee2` на `26.13 с`. |
| 15:48:50.984 | На `t=26.26 с` **без Power** ADB подтвердил `device / Kon_Tiki2 / 1 / 13752`. |

**INFERRED:** результат согласуется с достижением адреса `start_kernel`,
возвратом через `x27` в idmap и проверкой EL1. Это не трасса CPU и не
доказательство выполнения тела функции. Причина краткого исчезновения USB
и источник сброса неизвестны. Образ не повторять.

### Подготовка полного RAM-ядра `diag-ng0-init-v4`

Взято точное `Image.v4`, только
две ранние загрузки BSS заменены на ноль (`+0x3e5344`, `+0x3e4eb0`);
диагностических маркеров и принудительного сброса нет. Несжатый Image
побайтно совпадает с четырежды проверенным в QEMU вариантом из раздела
«Только QEMU: переход на виртуальный адрес и путь до `/init`».
При полноценной пересборке использовать исправление upstream, а не
бинарные замены.

Файл `artifacts/analysis/m2/diag-ng0-init-v4/boot/konos-mainline-probe.img`,
4 108 288 Б, SHA-256:
`b52c332964d20669f7abd8850253f741388b530876b59c85fcafabb372cd0974`.
Проверены заголовок v0, cmdline, отсутствие внешнего ramdisk, DTB и
единственный встроенный `init` (точно `tools/boot/ram-init.sh`).
Все четыре QEMU-журнала содержат `/init pid=1 uid=0` и перезагрузку,
но это не проверка UDC платы и не гарантия сброса на BOOX.

**На BOOX запускалось один раз, результат ниже; не повторять.** Для
наблюдения потребовалось окно более 100 с. Для подтверждения PID/UID
необходима также возможность прочесть HTTP через ожидаемый NCM.
У текущего пользователя `NetworkManager.network-control = auth`;
настройка IP на новом интерфейсе требует отдельного безопасного способа
с привилегиями. Ни адрес, ни интерфейс на хосте пока не менялись.
Возврат Android сам по себе не подтверждает PID/UID: нужен ответ HTTP.

### 2026-12-12 UTC — одна RAM-проба `diag-ng0-init-v4`

**VERIFIED_DEVICE**, тот же BOOX на `3-3`, SHA-256
`b52c332964d20669f7abd8850253f741388b530876b59c85fcafabb372cd0974`.

| UTC | Наблюдение |
|---|---|
| 15:53:31.676 | ADB `device / Kon_Tiki2 / 1 / 13752`, временное `18d1:d00d:k` активно. |
| 15:53:47.402 | Fastboot `18d1:d00d`, `quirks=0x400`, атрибут LPM отсутствует. Один процесс: `unlocked: yes`, `product: sdm660`, exit 0. |
| 15:53:51.000 | Один `fastboot boot` (4012 KiB): `Sending OKAY` 0.106 с, `Booting OKAY` 0.016 с. |
| 15:53:51.224 | Fastboot exit 0. Порт отсутствовал на `t=1.00 с`. |
| 15:55:21.107 | На `t=89.88 с` наблюдался USB `05c6:900e`, не NCM и не Android. |
| 15:56:41.471 | Через 170 с ADB не подтвердил возврат. Запрошен ручной возврат Power. |
| 15:57:58.389 | После ручного Power порт `18d1:4ee2`, ADB `device / Kon_Tiki2 / 1 / 13752`. Штатный Android восстановлен. |

**UNKNOWN:** причина появления `05c6:900e`, место остановки ядра,
исполнение `/init` и состояние USB gadget. Принятие Fastboot не доказывает
исполнение ядра, а отсутствие NCM не локализует сбой. Адрес на сетевом
интерфейсе хоста не настраивался, HTTP не подтверждён.

## Следующая ступень — Debian 13 ARM64

- **VERIFIED_SOURCE / host smoke**: из того же проверенного trixie index
  извлечены `dash` 0.5.12-12 и `libc6` 2.41-12+deb13u5 ARM64; хэши `.deb`
  проверены, для usrmerge создан `lib -> usr/lib`. В `qemu-aarch64-static`
  11.1.4 из подписанного Artix-пакета `-L rootfs rootfs/usr/bin/dash -c …`
  запустил динамический ELF и выполнил shell-проверку. Тем же QEMU
  проверены все 12 нужных апплетов BusyBox, синтаксис `/init` и
  freestanding AArch64 тест `tools/boot/syscall_smoke.c` (`getrandom(2)`
  и `futex(2)` → `konos-syscall-smoke-ok`).
  Это не полноценный rootfs и не проверка syscalls на ядре 4.4.
- **Host smoke — full system**: `dash`, `syscall-smoke`, ARM64 ELF loader
  и `libc.so.6` помещены во второй `newc` (kernel `gen_init_cpio -t 0`) и
  добавлены к встроенному initramfs. `tools/boot/mainline-probe.config`
  содержит `69` активных записей (включая `ARM64_VA_BITS_48`, `RELOCATABLE`,
  `ARM64_ERRATUM_843419`, `PANIC_TIMEOUT=10`, `MULTIUSER`, `FUTEX`,
  `POWER_RESET_MSM`, `HW_RANDOM`, `CRYPTO_DEV_QCOM_RNG`, без `SERIAL_MSM`).
  В `qemu-system-aarch64 -machine virt -cpu cortex-a53` с
  `rdinit=/debian-smoke` подтверждены `konos-debian13-dash-ok`,
  `konos-syscall-smoke-ok` и `konos-ram-probe-v1 pid=1 uid=0`
  (таймер 100 s `reboot: Restarting system` проверен на сборке `mainline-debian`,
  `Image.gz` `6028a7a015a96d53f2d3cc28771448661eca179be05a45474043b45021ce1994`).
  Актуальный `Image.gz` (`mainline-v4`):
  `812611fe255eb0c7628c17758fbcd5cc8baf7294f3b6cdd53bfdc3a99ba50671`.
  `tools/boot/build_mainline_boot.py` упаковал `Image.gz-dtb`
  (`5bbfde015c34e3987eb22cff504235f7c4bfc1a9e6b485fb82bc29e631cc0506`)
  в unsigned legacy v0 `konos-mainline-probe.img` (`mainline-boot-v4`,
  `a2827980a340555e9b56b894381be2f8eec06512b02fedafd66266b8e1d1470f`,
  4 108 288 B, `ramdisk=0`), проверенный `inspect_image.py` и `inspect_boot.py`;
  логи `artifacts/analysis/m2/mainline-{debian,v2,v3,v4}/virt*.log`.
- После подтверждения `/init` и USB NCM на плате: повторить ARM64 shell и
  `getrandom`/futex на устройстве, затем SSH по ключу и APT. Для первого
  прогона на stock оставить BusyBox PID 1: штатному systemd/udev не хватает
  DEVTMPFS и FHANDLE. Не использовать userdata как rootfs.

## Воспроизведение mainline на хосте

Проверено локально с `clang version 23.1.5` (`LLVM=1`), `qemu-aarch64-static`
и `qemu-system-aarch64` 11.1.4; устройство и `adb`/`fastboot` не требуются:

1. Юнит-тесты инструментов сборки и проверки образов:
   `python3 -m unittest discover -s tools/boot` (и аналогично для `tools/recovery`,
   `tools/root`, `tools/discovery`).
2. Исходные входы в локальном `artifacts/analysis/m2/`:
   - `linux-6.12.tar.xz` (`b1a2562be56e42afb3f8489d4c2a7ac472ac23098f1ef1c1e40da601f54625eb`,
     подпись проверена ключом Greg Kroah-Hartman);
   - `busybox-static_1:1.37.0-6+b9_arm64.deb`
     (`c833be48abfa16bc19c4966ec93e289ff1ce5d2f1476cad3a57bd105378cd15c`),
     `dash_0.5.12-12_arm64.deb`
     (`ce4c8688a1a3ea510186ba95aba74d4c49863094e47e1effc0b602839e840c04`),
     `libc6_2.41-12+deb13u5_arm64.deb`
     (`0966fc3da1a26cc57647c68b5736f791b6e7eb498173a7993f63b6c89b4ed4f5`).
3. Сборка initramfs-зонда и объединение с динамическим `dash` + `libc6` и
   проверкой `getrandom`/`futex`:
   - `python3 tools/boot/build_ram_probe.py STOCK_BOOT BUSYBOX OUT_DIR` →
     `gzip -dc OUT_DIR/initramfs.cpio.gz > probe.cpio`;
   - `clang --target=aarch64-linux-gnu -Os -ffreestanding -fno-stack-protector -nostdinc -nostdlib -static -fuse-ld=lld tools/boot/syscall_smoke.c -o syscall_smoke`;
   - второй архив `debian.cpio` собирается через `gen_init_cpio -t 0` из
     `dash`, `syscall_smoke`, `ld-linux-aarch64.so.1`, `libc.so.6` и скрипта
     `/debian-smoke`, после чего `cat probe.cpio debian.cpio > combined.cpio`.
4. Конфигурация и сборка ядра:
   `KCONFIG_ALLCONFIG=1 ARCH=arm64 LLVM=1` поверх `allnoconfig` с базой
   `tools/boot/mainline-probe.config` и `CONFIG_INITRAMFS_SOURCE=".../combined.cpio"`,
   затем `make ARCH=arm64 LLVM=1 Image.gz` (с фиксированными `KBUILD_BUILD_*`
   для воспроизводимости; `Image.gz`: `812611fe255eb0c7628c17758fbcd5cc8baf7294f3b6cdd53bfdc3a99ba50671`).
5. Проверка в QEMU:
   `qemu-system-aarch64 -machine virt -cpu cortex-a53 -m 256M -display none -monitor none -serial file:virt.log -no-reboot -kernel Image.gz -append 'console=ttyAMA0 rdinit=/debian-smoke skip_initramfs konos_probe=1'`
   печатает `konos-debian13-dash-ok`, `konos-syscall-smoke-ok`, затем
   `konos-ram-probe-v1 pid=1 uid=0` (автоперезагрузка через 100 s
   проверена с `-no-reboot` на `mainline-debian`, exit 0).
6. Сборка DTB (`tools/boot/sdm636-onyx-kontiki2-review.dts`) и legacy v0 образа:
   препроцессор `clang -E -nostdinc -undef -D__DTS__ -x assembler-with-cpp`
   с `-I.../arch/arm64/boot/dts -I.../include`, затем `scripts/dtc/dtc -I dts -O dtb`
   и `python3 tools/boot/build_mainline_boot.py STOCK_BOOT Image.gz board.dtb OUT_DIR`.

### Воспроизведение `diag-pre-sctlr-v4` без устройства

Из корня репозитория, после сборки и сверки входов `v4`. Блок `reset`
ниже побайтно совпадает с `psci-stub/Image[0x40:0x74]` и блоком
положительной пробы `diag-pre-mmu-v4`; он не зависит от адреса загрузки.

```bash
set -eu
umask 077
m=artifacts/analysis/m2
d="$m/diag-pre-sctlr-repro"
mkdir "$d"
python3 - "$m/mainline-v4/arch/arm64/boot/Image" "$d/Image" <<'PY'
import hashlib
from pathlib import Path
import struct
import sys

image = Path(sys.argv[1]).read_bytes()
assert hashlib.sha256(image).hexdigest() == '366b29878900f4dfc44de3e1b753423debde5d12bacacfb1e999921156ea933c'
site, target = 0x3d43b8, 0x3d4540
reset = bytes.fromhex('df4f03d5 20018052 0080b072 e1031faa e2031faa e3031faa 030000d4 '
                      '010098d2 4121a0f2 3f0000b9 9f3f03d5 7f2003d5 ffffff17')
assert struct.unpack_from('<5I', image, site - 16) == (0xd5182002, 0xaa0103e1, 0xd5182021, 0xd5033fdf, 0xd5181000)
assert image[target:target + len(reset)] == bytes(len(reset))
branch = struct.pack('<I', 0x14000000 | ((target - site) // 4))
with Path(sys.argv[2]).open('xb') as out:
    out.write(image[:site] + branch + image[site + 4:target] + reset + image[target + len(reset):])
PY
gzip -n -9 -c "$d/Image" > "$d/Image.gz"
python3 tools/boot/build_mainline_boot.py artifacts/analysis/m1/ota/boot.img \
  "$d/Image.gz" "$m/kontiki2-dt-review.v3/board.dtb" "$d/boot"
printf '%s  %s\n' 07c8453d3854dcc105931ed17ecc2922d0f1d6cee537ff9f9ab3e1e161a764af \
  "$d/boot/konos-mainline-probe.img" | sha256sum -c
```

### Воспроизведение `diag-sctlr-roundtrip-v4` без устройства

Из результата предыдущего шага (несжатый `Image`):

```bash
set -eu
umask 077
m=artifacts/analysis/m2
d="$m/diag-sctlr-roundtrip-repro"
mkdir "$d"
clang --target=aarch64-linux-gnu -c tools/boot/sctlr-roundtrip.S -o "$d/roundtrip.o"
llvm-readelf -rW "$d/roundtrip.o" | grep -Fx 'There are no relocations in this file.'
llvm-objcopy -O binary --only-section=.text "$d/roundtrip.o" "$d/roundtrip.bin"
python3 - "$m/diag-pre-sctlr-repro/Image" "$d" <<'PY'
import hashlib
from pathlib import Path
import sys

image = Path(sys.argv[1]).read_bytes()
d = Path(sys.argv[2])
assert hashlib.sha256(image).hexdigest() == '9b53e008fec435b375554029436575fed4fec7f54a2b9145909eab64209a56b3'
prefix = (d / 'roundtrip.bin').read_bytes()
assert len(prefix) == 64
start, end = 0x3d4540, 0x3d45b4
reset = image[start:start + 52]
assert len(prefix) + len(reset) == end - start
assert image[start + len(reset):end] == bytes(len(prefix))
with (d / 'Image').open('xb') as out:
    out.write(image[:start] + prefix + reset + image[end:])
PY
gzip -n -9 -c "$d/Image" > "$d/Image.gz"
python3 tools/boot/build_mainline_boot.py artifacts/analysis/m1/ota/boot.img \
  "$d/Image.gz" "$m/kontiki2-dt-review.v3/board.dtb" "$d/boot"
printf '%s  %s\n' 2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21 \
  "$d/boot/konos-mainline-probe.img" | sha256sum -c
```
