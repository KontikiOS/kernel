# KontikiOS — Repository & Safety Rules (`kernel`)

*(Translated from the original `KonOS` safety policy; `kon-*`, `KonOS-RAM-Probe`, `konos_probe=1`, and `ram-init.sh` internal identifiers remain unchanged to preserve compatibility with existing probes and tests.)*

- Kernel bring-up experiments on physical hardware run **strictly RAM-only** via `fastboot boot` on an already unlocked **ONYX BOOX Kon-Tiki 2** (`Kon_Tiki2`). Never use `fastboot flash`, erase, relock, AVB modification, or bootloader replacement.
- Keep `CONFIG_BLOCK=n`, `CONFIG_MMC=n`, and eMMC/SDHCI (`sdhc_1`, `sdhc_2`) and display (`mdss`) DT nodes disabled in initial RAM-only probe configs until userspace `/init` and diagnostics are verified.
- Keep raw builds, vmlinux symbols, binaries, and private device logs in gitignored `artifacts/`. Commit only DTS, configs, builder scripts, tests, and sanitized documentation.
- Strictly distinguish **QEMU host results** from **physical hardware (`VERIFIED_DEVICE`)** results, `VERIFIED_SOURCE`, `INFERRED`, and `UNKNOWN`.
- Always confirm stock Android (`Kon_Tiki2`, `sys.boot_completed=1`, build `13752`) via ADB before and after every physical probe, use explicit timeouts, and never repeat an unresponsive boot image blindly without isolating a single diagnostic change.
- Licensing: Host tools/tests in `tools/boot/` are MIT; the review DTS and kernel config fragment are `GPL-2.0-only`; original documentation is CC-BY-SA-4.0. See the repository README and license texts. Keep third-party kernel trees out of this repo.
