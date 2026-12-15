# Build optimization — operator guide

New infrastructure lives in `tools/kbuild/{cache,sched,inventory}.py`;
design rationale in `BUILD_CACHE_ARCHITECTURE.md`, measurements in
`BUILD_PERFORMANCE_REPORT.md` (repo root).

## Normal use (unchanged commands)

```sh
python3 tools/kbuild/kbuild.py build peripherals --force -j4
python3 tools/kbuild/kbuild.py release integrated --force   # gate runs once per input key
python3 tools/kbuild/kbuild.py campaign peripherals experimental-battery -j4
```

Slots and thread budget are enforced inside kbuild (`sched.py`): the old
`/tmp/opencode/final/run.sh` batch wrappers are obsolete — a slot is held
only for the duration of one profile build and released on process death.
Effective `-j` = min(requested, remaining global thread budget); the value
used and the slot wait are recorded in the manifest (`cache.jobs_effective`).

## Knobs (environment)

| Var | Default | Meaning |
|---|---|---|
| `KONTIKI_BUILD_CACHE` | `/tmp/opencode/kontikios-build-cache` | shared src + CAS + ccache root |
| `KONTIKI_NO_CACHE=1` | off | independent clean build: extract locally, plain clang, no CAS |
| `KONTIKI_NO_CAS=1` | off | compile always, but ccache/shared-src still on (bench) |
| `KONTIKI_NO_SHARED_SRC=1` | off | legacy per-profile extract |
| `KONTIKI_CCACHE=1` | off | opt-in ccache (measured ~0 neighbour hits; see architecture doc) |
| `KONTIKI_NO_CCACHE=1` | off | plain clang, CAS/shared-src still on |
| `KONTIKI_BUILD_THREADS` | measured optimum | global thread-token budget |
| `KONTIKI_BUILD_SLOTS` | 2 | max concurrent builds |
| `KONTIKI_BUILD_WAIT_SEC` | 3600 | slot wait timeout (no infinite wait) |
| `KONTIKI_MIN_FREE_GB` | 15 | refuse to build below this free-space floor |
| `KONTIKI_CACHE_MAX_GB` | 30 | CAS budget for `cache gc` LRU eviction |
| `KONTIKI_PROFILE_TIMEOUT_SEC` | 1800 | per-profile timeout in `campaign` |

ccache binary: system `ccache` if present, else `<cache>/ccache-bin/ccache`.
To install system-wide on this Arch host: `sudo pacman -S ccache`
(password required — not done by the tooling).

## Cache inspection / cleanup (opt-in, our cache only)

```sh
python3 tools/kbuild/kbuild.py cache stats    # sizes, ccache hit counters
python3 tools/kbuild/kbuild.py cache verify   # sha256-check every CAS entry
python3 tools/kbuild/kbuild.py cache gc --dry-run
python3 tools/kbuild/kbuild.py cache gc
```

`gc` never touches build trees, evidence, or git — only the cache root.
Disk inventory snapshot: `python3 tools/kbuild/inventory.py` regenerates
`ARTIFACT_INVENTORY.{json,md}`.

## What a manifest now records

`phase_seconds` (src/configure/compile/dtb/package), `cache.hits`
(Image/DTB/boot hit|miss + keys), `cache.src_key`, `cache.jobs_effective`,
`cache.slot_wait_seconds`, `cache.ccache`, and
`cache.toolchain_bin_sha256` (binary hashes beyond the version pin).
Restored artifacts still pass every named check in `checks_passed`.
