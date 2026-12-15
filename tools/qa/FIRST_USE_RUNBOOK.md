# First use: supervised integrated regression (QA framework)

Minimal runbook for the **first real-device run** of `tools/qa/qa.py`,
reviewed in [`QA_FRAMEWORK_AUDIT.md`](QA_FRAMEWORK_AUDIT.md). Scope: one
RAM-only (`fastboot boot`) run of the `integrated` profile by the designated
hardware operator, physically present. This framework run is a **regression
smoke test, not a substitute** for
[`docs/integration/HARDWARE_VALIDATION_RUNBOOK.md`](../../docs/integration/HARDWARE_VALIDATION_RUNBOOK.md)
items 1–15 (30-minute soak, write-rejection tests, manual rail checks stay
manual). A framework PASS alone does not promote `integrated` to
`VERIFIED_DEVICE` — see §4 of that runbook.

Never `flash`, `erase`, `oem`, relock or change AVB. If anything unexpected
happens, stop and recover to stock Android per the integration runbook/M2.

## 0. Host-only preparation (no device contact)

```sh
python3 tools/run_offline_tests.py --tier full  # must be green: 0 failed, 0 skipped
python3 tools/kbuild/kbuild.py release integrated
(cd build/integrated && sha256sum -c SHA256SUMS)
```

Confirm in `build/integrated/manifest.json`: features are exactly
`debian-ram, opp-thermal, lid, peripherals, emmc-ro` and the cmdline contains
`systemd.restore_state=0 systemd.gpt_auto=0` without `mmc_core.ro_guard`.
Record the image SHA256 — it is the authorization digest used below.

## 1. Device baseline (operator)

- Exactly one device attached: stock Android, the operator-supplied serial (`$KONTIKI_QA_SERIAL` or untracked `tools/qa/local.json`),
  `ro.product.model=Kon_Tiki2`, `sys.boot_completed=1` (build `13752`).
- NCM watcher running as in the verified setups (`tools/boot/watch_ncm_ssh.sh`
  on the reader port, default USB port `3-3`); ssh key + known_hosts for
  `root@192.168.249.2` ready. The framework refuses to start if adb shows
  zero/multiple `device`-state units or a different serial.
- No other QA session running anywhere on this host (global device lock).

## 2. Plan, dry-run, mock sanity

```sh
SHA=$(sha256sum build/integrated/boot/kontiki2-integrated.img | cut -d' ' -f1)
python3 tools/qa/qa.py plan --profile integrated \
    --image build/integrated/boot/kontiki2-integrated.img \
    --expected-sha256 "$SHA" --expected-serial "$KONTIKI_QA_SERIAL" \
    --kernel-config build/integrated/out/.config \
    --build-manifest build/integrated/manifest.json \
    --out qa-plan-integrated.json
python3 tools/qa/qa.py run --plan qa-plan-integrated.json   # dry-run
python3 tools/qa/qa.py plan --profile integrated \
    --image build/integrated/boot/kontiki2-integrated.img \
    --expected-sha256 "$SHA" --expected-serial QA-TEST-0001 \
    --kernel-config build/integrated/out/.config --out qa-plan-mock.json
python3 tools/qa/qa.py run --plan qa-plan-mock.json \
    --mock tools/qa/fixtures/integrated-pass
```

For real QA, take the expected serial from the operator, not from discovery.
Set `KONTIKI_QA_SERIAL` or create ignored `tools/qa/local.json` with an
`expected_serial` field. Never commit generated plans containing the real serial.

Dry-run must show `safety=SAFE_READONLY` (the operator is nevertheless
physically present), step order
`android_baseline → boot → wait_ssh → collect_evidence → soak → wait_user×3
→ check → reboot_android`, and `match=True` for the image SHA. The mock
replay must end `PASS`; it validates plan/config/wiring only — it is not
device evidence.

## 3. Real run (supervised)

```sh
python3 tools/qa/qa.py run --plan qa-plan-integrated.json --real \
    --authorize-profile integrated --authorize-sha256 "$SHA" \
    --ssh-key ~/.ssh/id_ed25519 --known-hosts ~/.ssh/known_hosts --usb-port 3-3
```

The framework boots a hash-verified snapshot of the image with
`fastboot -s <operator-provided serial> boot …` (RAM-only), collects the read-only evidence
allowlist, soaks 3×60 s, then asks the operator prompts. **During each
prompt the operator performs the action first, then answers:**

- `frontlight_visual` — toggle warm then white independently and fully off
  (integration runbook item 9, one at a time, observe; then back to 0).
- `led_visual` — red/blue lit visibly, then off (item 11).
- `buttons_physical` — Power key, Back bezel key and cover (`SW_LID`) each
  operated and seen (item 10).

Answer `y` only for behaviour actually observed; the framework performs no
writes itself, so an unperformed prompt answered `y` is a false record.

**Stop conditions** (integration runbook §1): USB `05c6:900e`; no NCM
`1d6b:0104` within 170 s; frontlight or power LED lights without a write;
any `ro_guard blocked` line while no test is running; `Oops`/`BUG:` in
dmesg; any writable `mmcblk` (`ro≠1`) — stop and unplug per the runbook.
Ctrl-C once: the framework makes one best-effort recovery attempt. If
interrupted *during boot*, do not blindly resume — first verify USB/Android
state manually. Do not retry a failed image: isolate a single change first.

## 4. Acceptance and records

A first-use regression pass requires **all** of:

- exit code `0`, `overall_status=PASS`, `recovery.status=ok`;
- no `FAIL`/`BLOCKED`/`WAITING_FOR_USER` checks (integrated has no
  by-design `SKIPPED` checks);
- evidence artefacts + `boot-image.img` snapshot present in the session dir
  (`qa-evidence/runs/<session>/`, gitignored — do not commit);
- spot-check evidence hashes in `report.json` against the raw files.

Record session id, image SHA256, source commit and the report path in the QA
record. If a baseline report exists, `qa.py compare <old> <new>` must show no
regressions. `PASS`/`FAIL` sessions are terminal (start a **new** session after
isolating the cause). Only `WAITING_FOR_USER`/`BLOCKED` sessions may be
resumed, promptly, with the same transport kind and the same plan/config/
manifest/source identity. Resume always re-observes the device over ADB and
requires the expected serial (fresh identity): if the device is no longer
visible in Android ADB, identity is `UNCONFIRMED` and the session is `BLOCKED`,
never `PASS`; stale evidence/serials are never reused.

**Unanswered prompt contract:** if a `wait_user` prompt gets no answer
(EOF on non-interactive stdin, or any unanswered prompt), the run records `waiting` and
**pauses before `check` and `reboot_android`** (`paused_before_recovery=true`,
`return_to_android=WAITING_FOR_USER`). The device stays booted in the RAM
image rather than being recovered automatically: stop conditions still apply;
either answer/resume promptly while the session is alive (fresh ADB identity
required as above) or recover to stock Android manually. Never claim a
`WAITING_FOR_USER` session has returned to Android.

Promotion of `integrated` beyond `COMPONENTS_VERIFIED` still requires the
manual items of the integration runbook (including the 30-minute soak and
write-rejection items 3–4) recorded as `VERIFIED_DEVICE` there.
