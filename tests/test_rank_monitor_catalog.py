from __future__ import annotations

import unittest
from collections import Counter

from webapp.catalog import CATALOG_ENABLED_CODES, platform_integration_status, rank_targets
from webapp.repository import _monitor_status


class RankMonitorCatalogTests(unittest.TestCase):
    def test_catalog_counts_and_unique_platform_codes(self):
        rows = rank_targets()
        self.assertEqual(len(rows), 129)
        self.assertEqual(dict(Counter(row["platform_code"] for row in rows)), {
            "qidian": 30, "qimao": 8, "fanqie": 72, "jjwxc": 19,
        })
        keys = [(row["platform_code"], row["definition_code"]) for row in rows]
        self.assertEqual(len(keys), len(set(keys)))

    def test_jinjiang_categories_share_exact_page_but_remain_distinct(self):
        rows = [row for row in rank_targets() if row["platform_code"] == "jjwxc" and row["board_type"] == "new_hand"]
        self.assertEqual(len(rows), 18)
        self.assertEqual(len({row["source_url"] for row in rows}), 1)
        self.assertEqual(len({row["source_category"] for row in rows}), 18)

    def test_monthly_qidian_reference_is_not_a_fixed_period_rule(self):
        rows = [row for row in rank_targets() if row["platform_code"] == "qidian" and row["board_type"] == "monthly_ticket"]
        self.assertEqual(len(rows), 15)
        self.assertTrue(all(row["update_rule"]["period_parameter"] == "monthN" for row in rows))
        self.assertTrue(all("month10" in row["source_url"] for row in rows))

    def test_check_statuses_remain_distinct(self):
        cases = [
            ({"check_supported": False}, "not_integrated"),
            ({"check_supported": True}, "unchecked"),
            ({"check_supported": True, "check_status": "failed"}, "check_failed"),
            ({"check_supported": True, "check_status": "complete", "check_result_json": {"version_status": "unknown"}}, "unknown"),
            ({"check_supported": True, "check_status": "complete", "check_result_json": {"content_fingerprint": "a", "version_status": "unknown"}}, "success_unchanged"),
        ]
        for target, expected in cases:
            self.assertEqual(_monitor_status(target), expected)

    def test_gate_fields_remain_scoped_to_individual_supported_boards(self):
        targets = {(row["platform_code"], row["definition_code"]): row for row in rank_targets()}
        self.assertNotIn("rank_1_1_1140", __import__("webapp.catalog", fromlist=["FANQIE_CHECK_READY_CODES"]).FANQIE_CHECK_READY_CODES)
        self.assertNotIn("rank_1_1_1140", __import__("webapp.catalog", fromlist=["FANQIE_VERIFIED_CODES"]).FANQIE_VERIFIED_CODES)
        self.assertEqual(targets[("jjwxc", "monthly_orderstr_5")]["board_type"], "monthly")
        self.assertTrue(all(("jjwxc", f"new_hand_{i:02d}") in targets for i in range(1, 19)))

    def test_platform_readiness_is_separate_from_board_readiness(self):
        self.assertEqual(platform_integration_status("qidian")[0], "integrated")
        self.assertEqual(platform_integration_status("qimao")[0], "partial")
        self.assertIn("首次正式采集待验证", platform_integration_status("qimao")[1])
        self.assertEqual(platform_integration_status("jjwxc")[0], "partial")

    def test_only_authorized_rank_targets_are_enabled(self):
        targets = rank_targets()
        for platform_code, enabled_codes in CATALOG_ENABLED_CODES.items():
            codes = {row["definition_code"] for row in targets if row["platform_code"] == platform_code}
            self.assertTrue(enabled_codes <= codes)
        self.assertEqual(CATALOG_ENABLED_CODES["qidian"], {"sign_new_book_chn21"})
        self.assertEqual(CATALOG_ENABLED_CODES["qimao"], {"boy_hot_month"})
        self.assertEqual(CATALOG_ENABLED_CODES["jjwxc"], {"monthly_orderstr_5"})


if __name__ == "__main__":
    unittest.main()
