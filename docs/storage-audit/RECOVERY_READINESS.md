# KontikiOS — Recovery Readiness Audit

Companion to `STORAGE_SAFETY_AUDIT.md`. Branch `kernel-storage-audit` from
`kernel-integration-eink@4b5d590`, 2026-12-15, **offline only**: no device was
touched and no private dump was opened. Facts below are existing metadata,
hashes and reports from `edl-discovery@ebf1528`,
`hw-discovery` (M0/M1), `kontikios@f4dfe74`, `kontikios-installer`
(`bbcc33d`/`4589273`), the kernel M5 record, and the integrated QA run —
each labelled with its evidence level. Where this audit could not re-verify
a private artifact without opening it, that is stated as `UNKNOWN`.

Device constants: Kon-Tiki 2 (`Kon_Tiki2`, SDM636), Samsung DX68MB eMMC,
61,071,360 × 512 B user area = 31,268,536,320 B, 48 GPT partitions, stock
`3.3.2-mc` build 13752, unlocked bootloader. Serials are redacted throughout.

## 1. Evidence ladder — four claims kept separate

| Claim | Status | Basis |
|---|---|---|
| **Reading the device via EDL works** (Sahara ID, Firehose read of GPTs, boot0/1, single partitions, full LUN 0, resume after USB drops) | `VERIFIED_DEVICE` | edl-discovery runs: full dump 31,268,536,320 B in 22m31s; boot/recovery double-reads identical; interrupted-read resume byte-identical; returns to Android after every session |
| **Bounded writing works** — one 4,096 B `<program>` inside `rawdump` (LUN 0, LBA 10354688..10354695), then byte-exact restore of the original 4,096 B, both verified across two further EDL restarts through Android; GPTs untouched | `VERIFIED_DEVICE` | `firehose_wr_test.py` run recorded in `EDL_RECOVERY_REPORT.md` §3.5 (`rawdump` full-128 MiB diffs, pre/restored SHA-256 `254bcc3f…`) |
| **Full-device restore works** (flash `boot`/`system`/GPTs/`xbl`/`abl`/…, `<erase>`, `<patch>`, repartition, power loss mid-restore) | `UNVERIFIED` — assumed, never executed | No multi-partition flash of any kind has been run. `<patch>` GPT fixups, LUN 1/2 (`boot0`/`boot1`) programming, and mid-restore power loss are all untested mechanics |
| **Independent EDL entry without working XBL/ABL** (true brick recovery) | PBL fallback `INFERRED`; PCB test points `UNKNOWN` on this unit | ABL key handler and XBL dload cookie are `VERIFIED_SOURCE` (OTA disassembly); Qualcomm PBL ROM fallback to Sahara is standard SDM behaviour but untested here; Nova3 test-pad reports are `COMMUNITY_REPORTED` for a different PCB. The Kon-Tiki 2 has never been opened |

Two supporting `VERIFIED_DEVICE` facts:

- **RAM-boot loop**: `fastboot boot` of the integrated/storagero images
  returns to stock Android via watchdog or `systemctl reboot`
  (`sys.boot_completed=1`, build 13752) — many runs, incl. the 31-minute
  integrated soak. This is Tier-2 recovery (no flash involved) and is the
  only recovery path exercised repeatedly on hardware.
- **Stock recovery entry**: `adb reboot recovery` and the ABL 5×Power-click
  path reach stock Recovery `3.3.2-mc`. Hazards preserved from the design
  docs: never reformat `cache` as non-ext4, factory wipe also formats
  `userdata`, keep `misc` (BCB) clean, no ADB shell in stock recovery.

Paths **not** on the ladder because never walked: `fastboot flash boot
<backup>` (ABL flash path — plausible, unlocked, but `UNVERIFIED`), writing
`boot` via EDL `<program>` at scale, and any restore onto a *different*
physical unit (see §3).

## 2. Backup coverage — what exists, per manifests and hashes

Coverage is defined by the private archive assembled by
`edl-discovery/tools/recovery/build_proton_archive.py` (contents per
`docs/edl-recovery/backup-and-verification.md` §4) and verified by
`edl_backup.py verify`:

| Item | Coverage | Evidence |
|---|---|---|
| Full LUN 0 raw (`mmcblk0_user_area.raw`, 31,268,536,320 B) | ✔ present in archive | `VERIFIED_DEVICE` dump + verify (sizes, SHA-256, GPT CRCs, primary==backup, 48-partition bounds, ext4 superblocks at `system`/`vendor`) |
| GPT main (`gpt_main0.bin`, LBA 0..33, `00a06830…`) + backup (`gpt_backup0.bin`, LBA 61071327.., `07099137…`) | ✔ separate slices + inside full raw | both headers/entry CRCs valid, match `rawprogram0.xml` (M0) and M5 kernel-side reads |
| `boot` (64 MiB), `recovery` (64 MiB), `vbmeta` (64 KiB, all-zero) slices | ✔ separate images + in full raw | double-read identical; prefixes match OTA `boot.img` (`bfb6f6e5…`) / rebuilt `stock-recovery.img` (`151fbe43…`) byte-for-byte, zero tails |
| `boot0`/`boot1` (LUN 1/2, 4 MiB each, all `0x00`) | ✔ read into archive | `VERIFIED_DEVICE` reads; writing them back is **untested** (§1) |
| RPMB (LUN 3, 4 MiB) | ✘ **by design** — never read, blocked in tooling | Non-clonable; see §3 |
| Official OTA `update.upx` (13752, `c2216ff7…`) | ✔ in archive | pinned hash |
| Firehose programmer `000cc0e100000000_7be49b72…fhprg_bqx2_peek.bin` (634,384 B, SHA-256 `b3e40955…`, MD5 `0f159e0b…`) | ✔ in archive | PBL accepts it (default `pk_hash` root); ELF/MBN hashes verified; Renate/mobile-read provenance — community test-key signature, **not** ONYX-signed supply; hash-pinning is the mitigation |
| Tooling snapshot + docs, `ARCHIVE_MANIFEST.json`, `SHA256SUMS` | ✔ in archive tar | builder refuses build with missing inputs; `sha256sum -c` is the pre-restore check |
| Cross-validation kernel↔EDL | ✔ | M5 (mainline RO kernel) read GPTs/boot0/boot1/boot/recovery prefixes/vbmeta/`rawdump` with SHA-256 **exactly matching** the EDL backup — two independent stacks, same bytes |

`edl_backup.py verify` checks byte lengths + SHA-256 of every manifest
entry, both GPT CRCs, primary==backup GPT equality, and slice references —
but reference-dir comparison **skips missing files and still exits
successfully**; the docs explicitly require
`full_dump_checks.matched_reference_partitions` to list all of
`boot`, `recovery`, `vbmeta` before claiming independent comparison. Treat
"verify passed" without that field as *incomplete*, not failed (finding
R-03).

This audit did **not** re-hash the private archive (task constraint: no
opening private dumps). Archive existence/integrity is therefore taken from
the edl-discovery records (`VERIFIED_DEVICE` at creation time) and is
`UNKNOWN` as of today until someone runs `sha256sum -c SHA256SUMS` +
`edl_backup.py verify` again — gate G-01 below.

## 3. Structural gaps in the backup

- **RPMB is unrecoverable by design.** Its 4 MiB area is never backed up
  (tooling blocks LUN 3) and cannot be cloned to another device. Any
  permanent-install design that needs to *rewrite* RPMB (key provisioning,
  authenticated boot state) cannot be rolled back from this archive.
  Current flash-lock/RPMB key state on the unit: `UNKNOWN` (fastboot reports
  `unlocked=yes`; RPMB partition state was deliberately never queried).
- **Per-unit partitions make the backup single-device.** `onyxconfig`,
  `persist`, `modemst1/2`, `fsg`, `fsc`, `ddr`, calibration and the
  `userdata` encryption footer are unit-specific. The archive can restore
  *this* device; it is not a generic factory image. Restoring it to a
  different unit risks mismatched calibration/modem data (untested —
  forbidden by procedure until studied).
- **`userdata` in the full dump includes user data** (books, accounts,
  encrypted `/data`). Handling/storage is a privacy obligation: keep the
  archive encrypted at rest, never public-share, and decide explicitly
  whether permanent install preserves or wipes `userdata` (wipe also
  destroys the only copy of user state unless separately exported).
- **Boot areas:** `boot0`/`boot1` are all-zero on this unit and XBL loads
  from GPT partitions on LUN 0, but programming LUN 1/2 through this
  programmer has never been exercised; a restore plan must not assume it
  works until rehearsed.
- **Single off-host copy** (Proton Drive archive + local gitignored
  artifacts). One copy is one failure away from no recovery. Gate G-01
  requires two independent copies on different media.

## 4. Installer readiness (`konctl`)

| Piece | State | Evidence |
|---|---|---|
| kontikios `konctl` (f4dfe74) | Offline prototype: GPT parser/verifier, backup-manifest verifier, write-allowlist (profile/area/LBA/protected-partitions), slot-state machine simulation. **No block-device writes.** | `VERIFIED_OFFLINE` unit tests incl. negative/fuzz cases (`9c39ef7`) |
| kontikios-installer branch | Transactional installer core: strict manifest, dry-run planner, temp-write + readback-hash + atomic rename + double-buffered SlotState, CRC journal, fault injection at every stage, rollback paths. Backends: **FileBackend (regular files only, refuses `/dev`/mmcblk paths) and FakeBackend. No block backend exists.** | `VERIFIED_OFFLINE` |
| Kernel scoped-write enforcement | **Does not exist.** Today's kernel either refuses all eMMC writes (locked guard) or is stock. The installer's LBA allowlist is userspace-only; no kernel profile enforces a per-partition write window yet. | design in `INSTALLATION_DESIGN.md` |
| Hardware power-loss / rollback rehearsal | Not run (needs a writable kernel + device window — hardware QA agent only) | `BLOCKED` |

The installer core is real progress for rollback *logic*, but the distance
to a permanent install is: block backend → scoped-write kernel profile →
QEMU adversarial pass for the new write window → supervised hardware
rehearsal. None of the four steps may be skipped or reordered.

## 5. Gates before the first physical permanent installation

All gates are **mandatory**; "first" means the first `fastboot flash` /
EDL `<program>` intended to persist. Evidence must be recorded, not assumed.

- **G-01 Backup integrity, twice.** Two independent off-host copies of the
  archive; on each: `sha256sum -c SHA256SUMS`, `edl_backup.py verify`
  with `matched_reference_partitions` = boot+recovery+vbmeta, disk-space
  headroom ≥ 35 GiB free for a working restore staging area.
- **G-02 Restore rehearsal on hardware (owner-authorized window).**
  End-to-end: write a non-critical partition from backup via the exact
  planned restore path (EDL `<program>` beyond the 4 KiB `rawdump` precedent
  **and** `fastboot flash boot`), verify hashes, reboot to stock Android.
  Then a full dress rehearsal of the planned permanent-install rollback
  (restore stock `boot` + GPTs from archive) before touching anything else.
- **G-03 Independent EDL entry rehearsal.** Prove entry to Sahara/EDL
  without `adb` (ABL key sequence), and identify/photograph the Kon-Tiki 2
  PCB test points (no shorting of unverified pads; display-flex caution).
  PBL-fallback behaviour stays `INFERRED` until one of these is exercised.
- **G-04 Scoped-write kernel.** A new profile (never by flipping the RO
  guard): kernel-enforced LBA/area allowlist, boot0/boot1/RPMB and both GPTs
  denied at the request layer, QEMU adversarial suite (extended for the
  write window: allowed writes land, everything else refused, hash-checked)
  plus regression of the RO suite in RO mode. Offline tests green.
- **G-05 Installer block backend + power-loss test.** Backend over the
  scoped-write kernel only; fault-injection suite re-run against the block
  backend in QEMU (virtual disk), then on hardware: power cut at each
  journal stage leaves a bootable state (stock or previous slot).
- **G-06 Explicit data decisions.** `userdata` preserve-vs-wipe recorded;
  `cache` stays ext4; `misc` BCB kept clean; stock-recovery factory-wipe
  hazard briefed to the operator; archive privacy (encrypted, unshared).
- **G-07 Boot-image provenance procedure.** For every image ever flashed or
  `fastboot boot`ed: verify SHA-256 against the kbuild manifest on the host
  before transfer (the kernel cannot enforce this — S-04 in
  `STORAGE_SAFETY_AUDIT.md`). Unlocked-bootloader risk accepted explicitly
  by the device owner.
- **G-08 Rollback slot hardware test.** A/B slot flip + failed-boot
  fallback (`try_count` exhaustion) demonstrated on hardware with the real
  installer, including the `boot`-partition-never-flashed-during-update rule.

## 6. Findings

| ID | Sev | Finding | Status |
|---|---|---|---|
| R-01 | High (gate) | Full-device restore never executed; `<patch>`, GPT rewrite, LUN 1/2 programming, mid-restore power loss all untested | Open — G-02 |
| R-02 | High (gate) | Brick-level EDL entry (no XBL/ABL) rests on inferred PBL fallback; Kon-Tiki 2 test points unidentified | Open — G-03 |
| R-03 | Medium | `edl_backup.py verify` exits 0 with missing reference slices; "passed" can hide an incomplete cross-check | Open — procedural (require the matched list); consider a `--require-references` flag in edl-discovery |
| R-04 | Medium | Archive integrity not re-verified since creation; single off-host copy known | Open — G-01 |
| R-05 | Medium | RPMB/flash state unknown and unbackuppable; designs must never require RPMB rewrite | Open — state query (read-only) is safe to add to a future HW runbook |
| R-06 | Info | Bounded 4 KiB write/restore + GPT invariance + persistence across restarts is solid precedent that `<program>` mechanics work for small ranges on this programmer/unit | Closed (evidence) |

## 7. Bottom line

Reading recovery is proven end-to-end. Writing recovery is proven only at
4 KiB scale inside a scratch partition. Everything a permanent installation
actually depends on — full restore, brick entry, power-loss behaviour,
scoped-write enforcement — is designed and offline-tested in pieces, but
none of it is hardware-proven. The gates above are the difference between
"recoverable in principle" and "recoverable in fact"; until G-01…G-08 are
checked off with recorded evidence, the correct operational posture remains
exactly today's: RAM-only boots, locked read-only guard, factory partitions
untouched.
