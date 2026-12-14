# Adding a driver or integrating another agent's branch

Do not merge a bring-up branch blindly and do not copy its standalone board DTS. Work through
this list; every step has a check in `kbuild` that fails if it is skipped.

1. **Audit the branch** against `develop`: `git merge-tree --write-tree develop <branch>`, then read
   its DTS, config fragment, patches and docs. Record its head in `integration/sources.json`.
   Expect conflicts in `README.md` only; anything else is a design question.
2. **Kernel patches** go into `tools/boot/patches/` with the next free `NNNN-` number (numbers are
   unique and sorted). Add the entry to `series.json` (`groups`, source commit, evidence label,
   SHA-256). Assign a **new patch group named after the feature**; share a patch between groups
   only if the content is byte-identical. `kbuild lint` rejects orphans, wrong hashes and misordering.
   Patches must apply with zero fuzz; regenerate hunks rather than relying on offsets.
3. **Config fragment**: add `tools/boot/<feature>.config`. It must not contain a bare `CONFIG_MODULES`,
   `DRM`, `FB`, `PM_AUTOSLEEP`, charger or MMC option unless policy explicitly allows it. If it
   conflicts with another fragment, declare the winning value and the reason in the feature's
   `config_overrides`; undeclared conflicts and stale overrides fail the build.
4. **Device tree**: add `tools/boot/dts/frag-<feature>.dtsi` (SPDX GPL-2.0-only).
   * Enable only what the feature needs; the baseline already keeps everything else disabled.
   * Reuse shared resources by including `rail-*.dtsi` / `bus-*.dtsi`; if you need a *new* shared
     resource, create a guarded `rail-`/`bus-` file instead of defining it twice.
   * New RPM rails go into `kontiki2-regulators.dtsi` behind `KONTIKI2_RAIL_<NAME>`; the fragment
     `#define`s the macro. Fragments may not touch `&rpm_requests`.
   * Do not set `gpio-reserved-ranges`, `regulator-always-on`, `regulator-boot-on`, `gpio-hog` or `wakeup-source`.
   * Record every GPIO/IRQ/I2C address and shared rail in [POWER_RAILS.md](POWER_RAILS.md); check for
     rail sharing against the stock DTB notes (`hw-discovery`).
5. **Feature entry** in `integration/profiles.json`: `summary`, `requires`, `config`, `dt`,
   `patch_groups`, `cmdline`, `owns_nodes`, `symbols` (driver structs that must exist in `vmlinux`),
   `checks`, and an honest `status`. A new feature starts as `OFFLINE`.
6. **Profile**: add `experimental-<feature>` extending `peripherals`
   (`"features": ["<feature>"]`). Never add it to `integrated` until the status is `VERIFIED_DEVICE`
   from a documented supervised run, and then only through a reviewed commit that updates
   [SUBSYSTEM_STATUS.md](SUBSYSTEM_STATUS.md).
7. **Tests**: port the branch's own tests (keep them in `tools/boot/test_<feature>.py`); if it
   needs the compiled DTB, add assertions to `tools/kbuild/test_dtb.py` rather than another compile
   harness. Add a negative control for each safety property you introduce.
8. **Run** `python3 tools/kbuild/kbuild.py lint`, then `release experimental-<feature>`.
9. **Document**: add the milestone document, update SUBSYSTEM_STATUS, and extend the hardware runbook
   with the feature's power-on and recovery steps.

## Rules that never relax

* No active charging control; no eMMC write path; the RO guard stays `LOCKED` and DT-paired.
* Physical device use only through the supervised RAM-only procedure in `docs/milestones/M2-handoff.md`.
* An unconfirmed rail is not enabled by default.
* Private EDL dumps and device logs stay in git-ignored `artifacts/`.
