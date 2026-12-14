# Kernel integration (`develop`)

`develop` merges every Kon-Tiki 2 bring-up branch into one tree with one build pipeline.
Nothing here has been run on the device as a combined image: see the runbook.

| Document | Content |
|---|---|
| [INTEGRATION_MANIFEST.md](INTEGRATION_MANIFEST.md) | component heads, merge order, conflicts and how they were resolved |
| [DEVICE_TREE_ARCHITECTURE.md](DEVICE_TREE_ARCHITECTURE.md) | board / rails / fragments layering |
| [POWER_RAILS.md](POWER_RAILS.md) | every rail and TLMM line, shared-rail hazards |
| [PROFILES.md](PROFILES.md) | `recovery` ... `integrated`, `experimental-*` |
| [BUILD_PIPELINE.md](BUILD_PIPELINE.md) | `kbuild` steps, pins, gates, reproducibility |
| [ADDING_DRIVERS.md](ADDING_DRIVERS.md) | how to add a driver or integrate another branch |
| [HARDWARE_VALIDATION_RUNBOOK.md](HARDWARE_VALIDATION_RUNBOOK.md) | supervised RAM-only test of the `integrated` image |
| [SUBSYSTEM_STATUS.md](SUBSYSTEM_STATUS.md) | evidence level per subsystem |
