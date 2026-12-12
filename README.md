# KontikiOS — `kernel`

Эксперименты bring-up ядра Linux, конфигурации, Device Tree (DTS), earlycon/MMU-пробы и сборка тестовых RAM-only `boot.img` для **ONYX BOOX Kon-Tiki 2** (Qualcomm SDM636).

- [Исследование mainline-совместимости](docs/research/mainline-feasibility.md)
- [M2: RAM-only Linux Bring-Up](docs/milestones/M2-ram-bringup.md)
- [M2 Handoff](docs/milestones/M2-handoff.md)
- [DTS для ревью](tools/boot/sdm636-onyx-kontiki2-review.dts) и [конфигурация ядра](tools/boot/mainline-probe.config)

## Сборка и тесты (`tools/boot/`)

- `tools/boot/build_mainline_boot.py` — упаковка mainline `Image.gz` + DTB + минимального RAM-only initramfs.
- `tools/boot/build_ram_probe.py` — упаковка тестовых RAM-проб.

```sh
python3 -m unittest discover -s tools/boot -v
```

Часть организации [KontikiOS](https://github.com/KontikiOS): [`kontikios`](https://github.com/KontikiOS/kontikios) · [`hw-discovery`](https://github.com/KontikiOS/hw-discovery) · [`edl-discovery`](https://github.com/KontikiOS/edl-discovery).
