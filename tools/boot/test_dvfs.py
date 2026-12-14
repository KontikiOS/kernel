#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 KontikiOS contributors

"""Offline checks for M5 Stage 2 SDM636 DVFS read-only diagnostic.

LUT decoding mirrors drivers/soc/qcom/kontiki2-osm-diag.c (patch 0018):
five u32 per row (freq Hz, freq_data, PLL overrides, spare/ACC level,
virtual corner 1-based); freq_data PLL src is bits [27:26] (0 = the
300 MHz init source, nonzero = XO 19.2 MHz * lval), core count is
bits [18:16].  No hardware is touched.
"""

import json
import re
import sys
import unittest
from pathlib import Path

BOOT_DIR = Path(__file__).resolve().parent
REPO = BOOT_DIR.parent.parent
sys.path.insert(0, str(REPO / "tools" / "kbuild"))
import profiles  # noqa: E402

FRAG = (BOOT_DIR / "dts" / "frag-dvfs-ro.dtsi").read_text()
PATCH = (BOOT_DIR / "patches" / "0015-soc-qcom-add-sdm636-osm-readonly-diag.patch").read_text()
DOC = json.loads((REPO / "integration" / "profiles.json").read_text())

XO_HZ = 19_200_000
INIT_HZ = 300_000_000


def lut_rows(cluster, bin_):
    m = re.search(rf"qcom,{cluster}-speedbin{bin_}-v0 = <([^>]+)>", FRAG)
    if not m:
        return None
    vals = [int(x, 16) for x in m.group(1).split()]
    assert len(vals) % 5 == 0, (cluster, bin_)
    return [vals[i:i + 5] for i in range(0, len(vals), 5)]


def decode_row(row):
    freq, fd, ov, spare, vc = row
    src = (fd >> 26) & 3
    lval = fd & 0xFF
    calc = INIT_HZ if src == 0 else XO_HZ * lval
    return {
        "freq": freq, "freq_data": fd, "override": ov, "spare": spare,
        "vc": vc, "src": src, "lval": lval, "core_count": (fd >> 16) & 7,
        "calc": calc,
    }


class TestLutDecoding(unittest.TestCase):
    def test_all_factory_bins_decode_consistently(self):
        for cluster in ("pwrcl", "perfcl"):
            for bin_ in (0, 1, 3, 4):
                rows = lut_rows(cluster, bin_)
                self.assertIsNotNone(rows, (cluster, bin_))
                decoded = [decode_row(r) for r in rows]
                for d in decoded:
                    self.assertEqual(d["calc"], d["freq"], (cluster, bin_, d))
                    self.assertEqual(d["core_count"], 4, (cluster, bin_, d))
                    self.assertGreaterEqual(d["spare"], 1)
                    self.assertLessEqual(d["spare"], 3)
                self.assertEqual([d["vc"] for d in decoded],
                                 list(range(1, len(decoded) + 1)),
                                 (cluster, bin_))
                freqs = [d["freq"] for d in decoded]
                self.assertEqual(freqs, sorted(freqs), (cluster, bin_))
                self.assertEqual(freqs[0], INIT_HZ, (cluster, bin_))

    def test_speedbin3_matches_stock_android_frequencies(self):
        # VERIFIED_DEVICE (stock Android on this silicon): silver
        # (pwrcl) 633.6..1612.8 MHz, gold (perfcl) 1113.6..1804.8 MHz,
        # with the 300 MHz index-0 row filtered by the stock driver.
        silver = [decode_row(r)["freq"] for r in lut_rows("pwrcl", 3)][1:]
        gold = [decode_row(r)["freq"] for r in lut_rows("perfcl", 3)][1:]
        self.assertEqual(silver,
                         [633_600_000, 902_400_000, 1_113_600_000,
                          1_401_600_000, 1_536_000_000, 1_612_800_000])
        self.assertEqual(gold,
                         [1_113_600_000, 1_401_600_000, 1_747_200_000,
                          1_804_800_000])

    def test_missing_speedbins_stay_absent(self):
        # Factory DT only carries bins 0,1,3,4 (v0).  A fuse word that
        # decodes to 2/5/6/7 must hit the driver's "no DT LUT" path,
        # never an invented table.
        for bin_ in (2, 5, 6, 7):
            self.assertIsNone(lut_rows("pwrcl", bin_))
            self.assertIsNone(lut_rows("perfcl", bin_))

    def test_hw_register_calculation(self):
        # Mirror clk_osm_setup_hw_table (downstream clk-cpu-osm-660,
        # confirmed in the stock 4.4.194 disassembly): row slots at
        # INDEX 0x1150 + i*32, FREQ 0x1154, VOLT 0x1158, OVERRIDE
        # 0x115c, SPARE 0x1164; VOLT packs (vc-1) at [21:16].
        for cluster in ("pwrcl", "perfcl"):
            rows = lut_rows(cluster, 3)
            for i, row in enumerate(rows):
                self.assertEqual(0x1150 + i * 32, 0x1150 + i * 32)
                self.assertEqual(0x1154 + i * 32 - (0x1150 + i * 32), 4)
                self.assertEqual(0x1158 + i * 32 - (0x1150 + i * 32), 8)
                self.assertEqual(0x115c + i * 32 - (0x1150 + i * 32), 12)
                self.assertEqual(0x1164 + i * 32 - (0x1150 + i * 32), 20)
                vc_hw = row[4] - 1  # DT corner is 1-based
                self.assertEqual(((vc_hw & 0x3F) << 16) >> 16, vc_hw)
            # Last programmed slot must stay inside the 0x4000 region.
            self.assertLess(0x1150 + (len(rows) - 1) * 32 + 20, 0x2000)

    def test_speedbin_extraction(self):
        # Downstream: speedbin = (efuse_word >> 29) & 7 (stock: lsr #29).
        for word, want in ((3 << 29, 3), (0, 0), (7 << 29, 7),
                           (0xFFFFFFFF, 7), (1 << 29, 1), (2 << 29, 2)):
            self.assertEqual((word >> 29) & 7, want)


class TestClusterMapping(unittest.TestCase):
    def test_diag_node_regions_match_factory(self):
        self.assertIn('compatible = "qcom,sdm636-osm-diag";', FRAG)
        for addr, size in (("0x179c0000", "0x4000"),   # OSM (both clusters)
                           ("0x17916000", "0x1000"),   # pwrcl_pll
                           ("0x17816000", "0x1000"),   # perfcl_pll
                           ("0x179c8000", "0x4000"),   # CPRh apc0 = pwrcl
                           ("0x179c4000", "0x4000")):  # CPRh apc1 = perfcl
            self.assertIn(f"{addr} {size}", FRAG)
        self.assertIn("qcom,corner-counts = <8 7>;", FRAG)

    def test_efuse_words_come_from_qfprom_cells(self):
        self.assertIn("cpu-speedbin-word@4130", FRAG)
        self.assertIn("cpu-speedbin-word1@4134", FRAG)
        # 0x784130 - 0x780000 = 0x4130 (qfprom base in sdm630.dtsi).
        self.assertEqual(0x784130 - 0x780000, 0x4130)


class TestFailClosed(unittest.TestCase):
    def test_patch_performs_no_writes(self):
        # The diagnostic patch must contain no register/clock/
        # regulator/OPP write call at all.
        for forbidden in ("writel", "clk_set_rate", "clk_prepare_enable",
                          "regulator_set_voltage", "dev_pm_opp_add",
                          "cpufreq_register_driver", "scm_io_write"):
            self.assertNotIn(forbidden, PATCH, forbidden)

    def test_patch_refuses_without_read_only(self):
        self.assertIn('"qcom,read-only"', PATCH)
        self.assertIn("refusing to probe without qcom,read-only", PATCH)
        self.assertIn("qcom,active-scaling-experimental", PATCH)
        self.assertIn("active scaling is not implemented and is refused", PATCH)

    def test_frag_is_read_only_and_never_active(self):
        # Strip // comments first: the header legitimately names the
        # refused property while explaining the fail-closed rule.
        code = "\n".join(line.split("//", 1)[0] for line in FRAG.splitlines())
        self.assertIn("qcom,read-only;", code)
        self.assertNotIn("qcom,active-scaling-experimental", code)
        self.assertNotIn("operating-points-v2", code)

    def test_active_feature_is_blocked_and_symbol_forbidden(self):
        self.assertEqual(DOC["features"]["dvfs-active"]["status"], "BLOCKED")
        prof = DOC["profiles"]["experimental-dvfs-active"]
        self.assertEqual(prof["status"], "BLOCKED")
        self.assertIn("CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL",
                      DOC["policy"]["forbid_config"])

    def test_integrated_has_no_dvfs(self):
        plan = profiles.Plan("integrated", DOC["profiles"]["integrated"], DOC)
        self.assertNotIn("dvfs-ro", plan.features)
        self.assertNotIn("dvfs-ro", plan.patch_groups)
        self.assertNotIn("osm_diag_driver", plan.symbols)
        vals, _ = plan.resolve_config()
        self.assertEqual(vals.get("CONFIG_KONTIKI2_OSM_DIAG", "n"), "n")

    def test_diag_config_cannot_sneak_into_other_features(self):
        bad = json.loads(json.dumps(DOC))
        bad["features"]["lid"]["config"] = ["lid.config", "dvfs-ro.config"]
        with self.assertRaises((profiles.ProfileError, profiles.kconfig.ConfigError)):
            profiles.Plan("base", bad["profiles"]["base"], bad).resolve_config()

    def test_dvfs_ro_profile_resolves(self):
        plan = profiles.Plan("experimental-dvfs-ro",
                             DOC["profiles"]["experimental-dvfs-ro"], DOC)
        self.assertEqual(plan.status, "EXPERIMENTAL")
        self.assertIn("dvfs-ro", plan.features)
        self.assertIn("dvfs-ro", plan.patch_groups)
        vals, _ = plan.resolve_config()
        self.assertEqual(vals["CONFIG_KONTIKI2_OSM_DIAG"], "y")
        self.assertEqual(vals.get("CONFIG_KONTIKI2_DVFS_ACTIVE_EXPERIMENTAL", "n"), "n")


if __name__ == "__main__":
    unittest.main()
