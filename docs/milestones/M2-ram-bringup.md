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
| `diag-sctlr-roundtrip-v4` | Тот же переход `+0x3d43b8` → `+0x3d4540`; перед неизменным блоком сброса добавлена 64-байтная проверка `SCTLR_EL1.M: 0 → 1 → 0` с восстановлением исходного `SCTLR_EL1` | **UNKNOWN hardware:** проверен только в QEMU, на BOOX не запускался. |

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
```

**Host smoke:** все пять маркеров завершили QEMU 11.1.4 с кодом 0 при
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

**Граница доказанного:** на BOOX полноразмерный `v4` с диагностикой
проходит проверку гранулы, выполняет записи обоих `TTBR` и доходит до
точки **перед** записью `SCTLR_EL1`. Это не проверка чтения таблиц MMU.
Отрицательный `post-mmu` не доказывает, что MMU не включилась: мог не
сработать маркер или путь сброса. Этот образ не повторять. Следующая
одиночная RAM-проба — `diag-sctlr-roundtrip-v4`. Автовозврат подтвердит,
что процессор исполнил инструкции с включённой MMU по начальному idmap
в этой странице, но не штатный возврат из `__enable_mmu`. Отрицательный
исход не отличит сбой MMU от несработавшей проверки или сброса.
`/init`, NCM и 100 s watchdog на BOOX по-прежнему не подтверждены.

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
