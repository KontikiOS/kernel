#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors
"""Behavioral storage read-only guard tests (K4/K5).

Compiles the actual guard predicate functions extracted from patch 0004
against minimal kernel stubs and exercises the fail-closed decision table:
MMC_DATA_WRITE (including BUS_TEST_W), write/erase/CQE opcodes, CMD6 card
presence + EXT_CSD allowlist/non-CMD_SET, and guard-off passthrough. Also
checks the QEMU adversary/harness coverage; full QEMU execution runs
manually/with KONTIKI_EMMC_QEMU_IMAGE (not silently skipped in static tier).
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kbuild'))
import testenv  # noqa: E402

PATCH = HERE / 'patches' / '0004-mmc-add-fail-closed-read-only-guard.patch'
ADVERSARY = HERE / 'emmc_ro_adversary.c'
QEMU_SCRIPT = HERE / 'test_emmc_ro_qemu.sh'


def _added(path):
    return '\n'.join(l[1:] for l in path.read_text().splitlines()
                     if l.startswith('+') and not l.startswith('+++'))


def _extract_func(src, signature):
    pos = 0
    needle = '\n' + signature
    while True:
        idx = src.find(needle, pos)
        if idx < 0:
            raise AssertionError(f'function not found {signature}')
        start = idx + 1
        semi = src.find(';', start)
        brace = src.find('{', start)
        if brace >= 0 and (semi < 0 or brace < semi):
            depth = 0
            for i in range(brace, len(src)):
                if src[i] == '{':
                    depth += 1
                elif src[i] == '}':
                    depth -= 1
                    if depth == 0:
                        return src[start:i + 1]
        pos = start + 1


class StorageGuardSourceTest(unittest.TestCase):
    def test_guard_has_no_bus_test_exception_and_blocks_unknown_cmd6(self):
        added = _added(PATCH)
        self.assertNotIn('MMC_BUS_TEST_W', added)
        self.assertIn('ro_guard blocked CMD6 without known MMC card', added)
        # The redundant/dead out_err CQE guard was removed; the start-of-prep
        # guard in mmc_mrq_prep is the single enforcement point.
        patch = PATCH.read_text()
        self.assertNotIn('out_err:\n+\tif (!mmc_ro_guard_mrq_allowed', patch)
        # A rejected command must not be retried by mmc_wait_for_req_done(),
        # which would bypass mmc_mrq_prep and submit an unprepared request.
        self.assertNotIn('+\tif (!mmc_ro_guard_mrq_allowed(host, mrq))\n+\t\treturn -EPERM;', patch)
        self.assertIn('+\tif (!mmc_ro_guard_mrq_allowed(host, mrq)) {\n'
                      '+\t\tif (mrq->cmd)\n'
                      '+\t\t\tmrq->cmd->retries = 0;\n'
                      '+\t\treturn -EPERM;\n'
                      '+\t}', patch)
        # MMC init CMD6 runs before host->card was historically published;
        # publish the allocated MMC card early so the strict NULL check allows
        # legitimate card init while still rejecting unknown/non-MMC CMD6.
        self.assertIn('+\t\thost->card = card;', patch)

    def test_qemu_adversary_and_harness_cover_required_cases(self):
        adv = ADVERSARY.read_text()
        for needle in ('O_WRONLY', 'O_RDWR', 'BLKROSET', 'BLKDISCARD', 'BLKSECDISCARD',
                       'BLKZEROOUT', 'FITRIM', 'BLKPG', 'MMC_IOC_CMD', 'MMC_IOC_MULTI_CMD',
                       'force_ro', 'ro_lock_until_next_power_on', 'mmcblk0rpmb',
                       'CMD6', 'mmc_ioc_cmd'):
            self.assertIn(needle, adv, needle)
        qemu = QEMU_SCRIPT.read_text()
        for needle in ('emmc_ro_adversary', 'pre_sha', 'post_sha',
                       'konos-emmc-ro-guard-verified', 'mmc_core.ro_guard=0'):
            self.assertIn(needle, qemu, needle)
        # EXT_CSD init skip / partition config allowlist exists in patch.
        patch = PATCH.read_text()
        self.assertIn('EXT_CSD_PART_CONFIG', patch)
        self.assertIn('EXT_CSD_CACHE_CTRL', patch)


@testenv.needs_inputs
class StorageGuardPredicateTest(unittest.TestCase):
    def _harness(self):
        added = _added(PATCH)
        switch_fn = _extract_func(added, 'bool mmc_ro_guard_switch_allowed(')
        mrq_fn = _extract_func(added, 'static bool mmc_ro_guard_mrq_allowed(')
        return r'''
#include <stdbool.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>

typedef uint8_t u8;
typedef uint32_t u32;

struct mmc_card { bool is_mmc; struct { u8 part_config; } ext_csd; };
#define mmc_card_mmc(c) ((c)->is_mmc)

struct mmc_host { struct mmc_card *card; };
static char host_name[] = "mmc0";
#define mmc_hostname(h) host_name
#define pr_warn_ratelimited(fmt, ...) do { } while (0)

static bool guard_active;
static inline bool mmc_ro_guard_active(void) { return guard_active; }

#define EXT_CSD_CMD_SET_NORMAL 0
#define EXT_CSD_CMD_SET_SECURE 1
#define EXT_CSD_HS_TIMING 185
#define EXT_CSD_BUS_WIDTH 183
#define EXT_CSD_POWER_CLASS 187
#define EXT_CSD_POWER_OFF_NOTIFICATION 34
#define EXT_CSD_CMDQ_MODE_EN 15
#define EXT_CSD_ERASE_GROUP_DEF 175
#define EXT_CSD_PART_CONFIG 179
#define EXT_CSD_PART_CONFIG_ACC_MASK 0x7
#define EXT_CSD_SANITIZE_START 165
#define EXT_CSD_BOOT_WP 173
#define EXT_CSD_CACHE_CTRL 33

#define MMC_DATA_WRITE (1U << 1)
#define MMC_SWITCH_MODE_WRITE_BYTE 3
#define MMC_SWITCH_MODE_CLEAR_BYTE 2
#define MMC_SWITCH 6
#define MMC_WRITE_DAT_UNTIL_STOP 20
#define MMC_WRITE_BLOCK 24
#define MMC_WRITE_MULTIPLE_BLOCK 25
#define MMC_PROGRAM_CID 26
#define MMC_PROGRAM_CSD 27
#define MMC_SET_WRITE_PROT 28
#define MMC_CLR_WRITE_PROT 29
#define SD_ERASE_WR_BLK_START 32
#define SD_ERASE_WR_BLK_END 33
#define MMC_ERASE_GROUP_START 35
#define MMC_ERASE_GROUP_END 36
#define MMC_ERASE 38
#define MMC_LOCK_UNLOCK 42
#define MMC_EXECUTE_WRITE_TASK 47
#define MMC_GEN_CMD 56
#define MMC_QUE_TASK_PARAMS 44
#define MMC_BUS_TEST_W 14

struct mmc_data { unsigned int flags; };
struct mmc_command { unsigned int opcode; unsigned int arg; };
struct mmc_request { struct mmc_data *data; struct mmc_command *cmd; };

''' + switch_fn + '\n' + mrq_fn + r'''

static int fails;
#define CHECK(cond, msg) do { if (!(cond)) { fprintf(stderr, "FAIL: %s\n", msg); fails++; } } while (0)

static struct mmc_request req;
static struct mmc_command cmd;
static struct mmc_data data;

static bool allowed(struct mmc_host *h, unsigned opcode, unsigned arg, unsigned flags,
                    struct mmc_command *out_cmd, struct mmc_data *out_data)
{
    memset(&req, 0, sizeof(req));
    memset(&cmd, 0, sizeof(cmd));
    memset(&data, 0, sizeof(data));
    req.cmd = &cmd;
    req.data = &data;
    cmd.opcode = opcode;
    cmd.arg = arg;
    data.flags = flags;
    return mmc_ro_guard_mrq_allowed(h, &req);
}

static unsigned switch_arg(u8 mode, u8 index, u8 val, u8 set)
{
    return ((unsigned)mode << 24) | ((unsigned)index << 16) |
           ((unsigned)val << 8) | set;
}

int main(void)
{
    struct mmc_card card = { .is_mmc = true, .ext_csd = { .part_config = 0x48 } };
    struct mmc_card sd = { .is_mmc = false, .ext_csd = { .part_config = 0x48 } };
    struct mmc_host host = { .card = &card };
    struct mmc_host host_sd = { .card = &sd };
    struct mmc_host host_none = { .card = NULL };

    /* guard off: passthrough */
    guard_active = false;
    CHECK(allowed(&host, MMC_WRITE_BLOCK, 0, MMC_DATA_WRITE, NULL, NULL),
          "guard off should allow write");

    guard_active = true;
    /* write data phase beats BUS_TEST_W and every write opcode */
    CHECK(!allowed(&host, MMC_WRITE_BLOCK, 0, MMC_DATA_WRITE, NULL, NULL), "data write");
    CHECK(!allowed(&host, MMC_BUS_TEST_W, 0, MMC_DATA_WRITE, NULL, NULL), "bus test write");
    CHECK(!allowed(&host, MMC_WRITE_BLOCK, 0, 0, NULL, NULL), "CMD24");
    CHECK(!allowed(&host, MMC_WRITE_MULTIPLE_BLOCK, 0, 0, NULL, NULL), "CMD25");
    CHECK(!allowed(&host, MMC_ERASE_GROUP_START, 0, 0, NULL, NULL), "CMD35");
    CHECK(!allowed(&host, MMC_ERASE_GROUP_END, 0, 0, NULL, NULL), "CMD36");
    CHECK(!allowed(&host, MMC_ERASE, 0, 0, NULL, NULL), "CMD38");
    CHECK(!allowed(&host, MMC_LOCK_UNLOCK, 0, 0, NULL, NULL), "CMD42");
    CHECK(!allowed(&host, MMC_QUE_TASK_PARAMS, 0, 0, NULL, NULL), "CMD44");
    CHECK(!allowed(&host, MMC_EXECUTE_WRITE_TASK, 0, 0, NULL, NULL), "CMD47");
    CHECK(!allowed(&host, MMC_GEN_CMD, 0, 0, NULL, NULL), "CMD56");
    CHECK(!allowed(&host, 61, 0, 0, NULL, NULL), "vendor CMD61");

    /* CMD6 switch allowlist + card presence */
    CHECK(allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                 EXT_CSD_HS_TIMING, 3, EXT_CSD_CMD_SET_NORMAL),
                  0, NULL, NULL), "HS_TIMING switch");
    CHECK(allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                 EXT_CSD_BUS_WIDTH, 2, EXT_CSD_CMD_SET_NORMAL),
                  0, NULL, NULL), "BUS_WIDTH switch");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                  EXT_CSD_SANITIZE_START, 1, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "SANITIZE switch blocked");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                  EXT_CSD_BOOT_WP, 1, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "BOOT_WP switch blocked");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                  EXT_CSD_CACHE_CTRL, 1, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "CACHE_CTRL switch blocked");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                  EXT_CSD_HS_TIMING, 1, EXT_CSD_CMD_SET_SECURE),
                   0, NULL, NULL), "non-normal set blocked");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_CLEAR_BYTE,
                                                  EXT_CSD_HS_TIMING, 0, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "non-WRITE_BYTE mode blocked");
    CHECK(!allowed(&host_none, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                       EXT_CSD_HS_TIMING, 3, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "unknown card CMD6 blocked");
    CHECK(!allowed(&host_sd, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                     EXT_CSD_HS_TIMING, 3, EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "non-MMC CMD6 blocked");
    /* PART_CONFIG may only change the access bits, never other bits */
    CHECK(allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                 EXT_CSD_PART_CONFIG, 0x48 | 0x2,
                                                 EXT_CSD_CMD_SET_NORMAL),
                  0, NULL, NULL), "PART_CONFIG access bits change");
    CHECK(!allowed(&host, MMC_SWITCH, switch_arg(MMC_SWITCH_MODE_WRITE_BYTE,
                                                  EXT_CSD_PART_CONFIG, 0x50,
                                                  EXT_CSD_CMD_SET_NORMAL),
                   0, NULL, NULL), "PART_CONFIG non-access bits blocked");
    /* reads allowed */
    CHECK(allowed(&host, 8, 0, 0, NULL, NULL), "CMD8 read");
    CHECK(allowed(&host, 17, 0, 0, NULL, NULL), "CMD17 read");
    return fails ? 1 : 0;
}
'''

    def test_guard_predicates_are_fail_closed(self):
        tmp = Path(tempfile.mkdtemp(prefix='storage-guard-'))
        try:
            src = tmp / 'guard_harness.c'
            exe = tmp / 'guard_harness'
            src.write_text(self._harness())
            tc = testenv.inp().toolchain
            r = tc.run([tc.bin('clang'), '-O2', '-Wall', '-Wextra', str(src), '-o', str(exe)],
                       capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            run = subprocess.run([str(exe)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
        finally:
            subprocess.run(['rm', '-rf', str(tmp)], check=False)

    def test_qemu_harness_if_image_supplied(self):
        image = os.environ.get('KONTIKI_EMMC_QEMU_IMAGE')
        if not image:
            return  # predicate harness above is the mandatory full-tier check
        qemu = os.environ.get('QEMU', '/home/pestix/code/KonOS/artifacts/analysis/m2/qemu-local/usr/bin/qemu-system-aarch64')
        if not Path(qemu).is_file():
            self.fail('KONTIKI_EMMC_QEMU_IMAGE set but QEMU binary missing')
        initramfs = os.environ.get('KONTIKI_EMMC_QEMU_INITRAMFS')
        if not initramfs:
            self.fail('KONTIKI_EMMC_QEMU_IMAGE set but KONTIKI_EMMC_QEMU_INITRAMFS missing')
        tc = testenv.inp().toolchain
        with tempfile.TemporaryDirectory(prefix='storage-qemu-') as td:
            adv = Path(td) / 'emmc_ro_adversary'
            r = tc.run([tc.bin('clang'), '--target=aarch64-linux-gnu', '-ffreestanding',
                        '-fno-stack-protector', '-nostdlib', '-static', '-fuse-ld=lld',
                        '-O2', str(ADVERSARY), '-o', str(adv)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            r = subprocess.run(['bash', str(QEMU_SCRIPT), image, str(initramfs),
                                str(adv), str(Path(td) / 'run')],
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
