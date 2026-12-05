from __future__ import annotations

import unittest

from webapp.catalog import rank_targets
from webapp.planning import candidate_validation_errors


class FanqieRankTargetMappingTests(unittest.TestCase):
    def setUp(self):
        self.targets = {row["definition_code"]: row for row in rank_targets() if row["platform_code"] == "fanqie"}

    def test_pilot_urls_and_dimensions_are_exact(self):
        expected = {
            "rank_1_2_1140": ("reading", "男频", "东方仙侠", "https://fanqienovel.com/rank/1_2_1140"),
            "rank_1_1_1141": ("new_book", "男频", "西方奇幻", "https://fanqienovel.com/rank/1_1_1141"),
            "rank_0_2_1139": ("reading", "女频", "古风世情", "https://fanqienovel.com/rank/0_2_1139"),
        }
        for code, (board_type, channel, category, url) in expected.items():
            target = self.targets[code]
            self.assertEqual((target["board_type"], target["channel"], target["source_category"], target["source_url"]),
                             (board_type, channel, category, url))

    def test_partial_and_duplicate_candidates_do_not_pass_plan_gate(self):
        complete = {
            "crawler_rows": 30, "input_count": 30, "eligible_count": 30,
            "duplicate_source_work_ids": [], "duplicate_rank_positions": [],
            "rank_positions_complete": True,
        }
        self.assertEqual(candidate_validation_errors(complete), [])
        incomplete = {**complete, "crawler_rows": 28, "eligible_count": 28,
                      "duplicate_source_work_ids": ["123"], "rank_positions_complete": False}
        self.assertEqual(len(candidate_validation_errors(incomplete)), 4)


if __name__ == "__main__":
    unittest.main()
