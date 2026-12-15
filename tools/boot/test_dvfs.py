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
sys.path.insert(0, str(BOOT_DIR))
sys.path.insert(0, str(REPO / "tools" / "kbuild"))
import profiles  # noqa: E402
from check_sdm636_power import check_rows, check_shape  # noqa: E402

FRAG = (BOOT_DIR / "dts" / "frag-dvfs-ro.dtsi").read_text()
PATCH = (BOOT_DIR / "patches" / "0018-soc-qcom-add-sdm636-osm-readonly-diag.patch").read_text()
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
        # Compare actual patch constants to the stock STR loop, including padding.
        regs = {k: int(v, 0) for k, v in re.findall(r"\+#define OSM_(\w+)\s+(0x[\da-f]+|\d+)", PATCH)}
        self.assertEqual(regs["TABLE_SIZE"], 40)
        self.assertEqual(regs["CLUSTER_STRIDE"], 0x2000)
        self.assertEqual(regs["DESIRED_REG"], 0x1f10)
        for base in (0, regs["CLUSTER_STRIDE"]):
            for i in range(regs["TABLE_SIZE"]):
                for field, delta in (("FREQ", 4), ("VOLT", 8), ("OVERRIDE", 12), ("SPARE", 20)):
                    address = base + regs[field + "_REG"] + i * regs["REG_SIZE"]
                    self.assertEqual(address, base + 0x1150 + i * 32 + delta)
                    self.assertLessEqual(address + 4, base + 0x2000)

    def test_speedbin_extraction(self):
        # Downstream: speedbin = (efuse_word >> 29) & 7 (stock: lsr #29).
        for word, want in ((3 << 29, 3), (0, 0), (7 << 29, 7),
                           (0xFFFFFFFF, 7), (1 << 29, 1), (2 << 29, 2)):
            self.assertEqual((word >> 29) & 7, want)


class TestOfflineDiscovery(unittest.TestCase):
    def test_bad_rows(self):
        rows = lut_rows("pwrcl", 3)
        corners = [row[0] for row in rows] + [1_843_200_000]
        requests = [hz // 1000 for hz in corners[1:]]
        self.assertEqual(check_rows(rows, corners, requests), list(range(1, 7)))
        for bad in ([], rows[:1], rows * 6, rows[:1] + rows, rows[::-1], [rows[0][:-1]] + rows[1:]):
            with self.assertRaises(ValueError):
                check_rows(bad, corners, requests)
        for field, value in ((0, rows[0][0]), (1, 0x09040021), (1, 0x04040021),
                             (2, 0), (3, 4), (4, 0)):
            bad = [row[:] for row in rows]
            bad[1][field] = value
            with self.assertRaises(ValueError):
                check_rows(bad, corners, requests)
        with self.assertRaises(ValueError):
            check_rows(rows, corners, [300_000] + requests)

    def test_padding_is_not_a_state(self):
        for cluster in ("pwrcl", "perfcl"):
            rows = lut_rows(cluster, 3)
            # Nonzero tags exercise bit packing; these are not voltages.
            slots = [[i, fd, ((vc - 1) << 16) | vc, ov, spare]
                     for i, (_, fd, ov, spare, vc) in enumerate(rows + [rows[-1]] * (40 - len(rows)))]
            check_shape({3: rows}, 3, 1, len(rows) - 1, slots)
            for speedbin, enabled, desired in ((None, 1, 1), (2, 1, 1), (3, None, 1),
                                               (3, 0, 1), (3, 1, None), (3, 1, -1), (3, 1, len(rows)),
                                               (3, 1, 39), (3, 1, 40), (3, 1, 0xffffffff)):
                with self.assertRaises(ValueError):
                    check_shape({3: rows}, speedbin, enabled, desired, slots)
            for bad in ([], slots[:-1], slots + slots[:1], [[0] * 5] * 40):
                with self.assertRaises(ValueError):
                    check_shape({3: rows}, 3, 1, 1, bad)
            for index, field, mask in ((1, 0, 1), (2, 1, 1), (0, 2, 1), (1, 2, 1 << 16),
                                       (3, 3, 1), (4, 4, 1), (39, 2, 1)):
                bad = [slot[:] for slot in slots]
                bad[index][field] ^= mask
                with self.assertRaises(ValueError):
                    check_shape({3: rows}, 3, 1, 1, bad)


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
        # Declared cells are useless unless the diag node consumes them:
        # the driver's by-name nvmem_cell_get() needs these phandles.
        self.assertIn("nvmem-cells = <&cpu_speedbin_word>, <&cpu_speedbin_word1>;", FRAG)
        self.assertIn('nvmem-cell-names = "cpu-speedbin-word", "cpu-speedbin-word1";', FRAG)

    def test_diag_script_stops_without_speedbin(self):
        # efuse failure is reported inline with exit success by the
        # driver; the script must refuse OSM/CPRh reads in that case.
        script = (BOOT_DIR / "dvfs-diag.sh").read_text()
        self.assertIn("*unavailable*)", script)
        self.assertIn("refusing OSM/CPRh reads (no speedbin)", script)
        self.assertLess(script.index("*unavailable*)"), script.index('"$DVFS/osm-pwrcl"'))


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
