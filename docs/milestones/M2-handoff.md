# KonOS — запуск RAM-пробы на другом ноутбуке

Архив `artifacts/handoff-sctlr-roundtrip.tar.gz` хранится вне Git.
Перенеси его с исходного ноутбука либо собери образ по [инструкции M2](M2-ram-bringup.md#воспроизведение-diag-sctlr-roundtrip-v4-без-устройства).
Если собираешь сам, положи рядом с образом файл `SHA256SUMS` с этой строкой:

```text
2d6a4c744e50357f959458e087fffcb1643dad59a4c76f8cf6cd1c6672fa1e21  konos-mainline-probe.img
```

Готовый `konos-mainline-probe.img` — `diag-sctlr-roundtrip-v4` из KonOS
[`90a8069`](https://github.com/blestafist/KonOS/commit/90a8069). Ничего
собирать не нужно. Ноутбук — только хост; образ запускается на том же
уже разблокированном BOOX Kon‑Tiki 2, а не на ноутбуке. Это диагностика
MMU, не установщик Debian. Проверено в QEMU, на BOOX этот образ ещё не запускался.

## Один запуск с Linux-ноутбука

Нужны `adb`, `fastboot`, `timeout`, USB-кабель с передачей данных. Отключи
от ноутбука другие Android/Fastboot-устройства. Подключи BOOX в штатном
Android и подтверди запрос USB-отладки на экране, если он появится.
Из распакованной папки выполни в Bash:

```bash
sha256sum -c SHA256SUMS &&
timeout -k 1s 5s adb -d get-state &&
timeout -k 1s 5s adb -d shell 'getprop ro.product.device; getprop sys.boot_completed; getprop ro.build.version.incremental'
```

Продолжай только при `OK`, `device` и значениях `Kon_Tiki2`, `1`, `13752`.

```bash
timeout -k 1s 5s adb -d reboot bootloader
```

Когда BOOX войдёт в Fastboot, выполни:

```bash
timeout -k 1s 5s fastboot getvar product &&
timeout -k 1s 5s fastboot getvar unlocked
```

Только при `product: sdm660` и `unlocked: yes` выполни **один раз**:

```bash
timeout -k 2s 25s fastboot boot ./konos-mainline-probe.img
```

Не используй `flash`, команды стирания, разблокировки или изменения AVB.
`Sending … OKAY` и `Booting … OKAY` означают принятие команды, не успех пробы.

## Как проверить результат

До 75 секунд после `fastboot boot` оставь USB подключённым и не нажимай
Power. Проверь возврат теми же двумя командами `adb` из первого блока:
успех — `Kon_Tiki2`, `sys.boot_completed=1`, `13752` без ручного сброса.
Это подтвердит диагностическое включение MMU и выполнение кода в одной
странице, но не полный запуск ядра. NCM и 100-секундный watchdog здесь не ожидаются.

Если BOOX остался в Fastboot, вернись через `timeout -k 1s 5s fastboot reboot`.
Если связи нет и Android сам не вернулся, удерживай Power около 20 секунд,
отпусти, подожди несколько секунд, нажми Power примерно на 3 секунды.
Проверь штатный Android через ADB. Не повторяй образ вслепую: отсутствие
автовозврата не отличает сбой MMU от несработавшего диагностического сброса.

## Промпт для агента на новом ноутбуке

Скопируй этот блок в новый сеанс агента в корне KonOS:

```text
Продолжи M2 проекта https://github.com/blestafist/KonOS на моём уже
разблокированном BOOX Kon‑Tiki 2. Ноутбук — Linux-хост, цель — нативный
Debian 13 ARM64 на читалке. Прочитай AGENTS.md, раздел про границу MMU
в docs/milestones/M2-ram-bringup.md и docs/milestones/M2-handoff.md.
Готовый образ ищи в перенесённом архиве handoff-sctlr-roundtrip.tar.gz;
архива и приватного artifacts/ в Git нет. Если образа нет, сначала
воспроизведи сборку по M2, не подменяй его другим образом.

Текущий результат: diag-pre-sctlr-v4 на BOOX дошёл до инструкции записи
SCTLR_EL1 (она была заменена переходом на сброс) после TTBR0/TTBR1 и
вернул Android 13752 за 27 с. Ранее diag-post-mmu-v4 не вернул Android за 75 с;
это не доказывает, что MMU не включилась. Его не повторяй.

Первый шаг: проверь SHA‑256 готового diag-sctlr-roundtrip-v4 по хэшу
в M2-handoff.md, а не только по файлу из архива. Проверь штатный Android
Kon_Tiki2, boot_completed=1, build 13752 и затем Fastboot sdm660/unlocked=yes.
Если владелец наблюдает за читалкой и готов вернуть Android кнопкой Power,
выполни одну RAM-пробу fastboot boot с таймаутами по инструкции handoff.
При неоднозначном USB-устройстве или несовпадении проверок остановись.
Зафиксируй UTC, SHA‑256, оба OKAY/exit code, время и факт полного возврата
Android по ADB за 75 с без Power. При потере связи сначала верни штатный
Android и подтверди его по ADB, не делай второй загрузки в том же сеансе.

Если Android вернулся сам: подтверждены включение MMU и исполнение кода
в одной странице начального idmap, но не штатный возврат из __enable_mmu.
Офлайн подготовь следующий маркер: сначала после штатных ic iallu и
барьеров, до ret, затем отдельно за ret и перед __pi_early_map_kernel.
Если автовозврата нет: не объявляй MMU неисправной. Разбери vmlinux и
Linux 6.12 head.S, proc.S и pi/map_range.c: начальный idmap, TCR/MAIR,
физическое размещение Image, исполнение после записи SCTLR и путь сброса.
Предложи один различающий контроль, меняющий одну проверяемую гипотезу;
проверь на хосте до нового отдельного аппаратного сеанса. QEMU не BOOX ABL.

Дальше по M2: доказать собственный /init (PID 1, UID 0), USB NCM
1d6b:0104 и HTTP 192.168.249.2:8080, затем штатный автовозврат через 100 с.
До этого — headless и RAM-only: не монтировать eMMC, не трогать экран,
не запускать Android-сервисы. Не прошивать, не стирать, не менять AVB
или загрузочную цепочку, не использовать EDL/programmer в этой ветке.
Малый read-only бэкап, Debian userspace, SSH и APT — следующие этапы,
не часть этой пробы; Android root не цель.

Обнови отчёт M2: отдели VERIFIED_DEVICE от QEMU, статического анализа
и гипотез. Сырые логи, дампы, серийники и MAC оставь вне Git. Публикуй
только воспроизводимые шаги, обезличенные результаты и хэши; перед
коммитом и пушем проверь diff и получи явное согласие в новом сеансе.
```
