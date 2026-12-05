from __future__ import annotations

import unittest

from webapp import classification_data as cd

FEMALE = "女频"


class JinjiangBoardCategoryParsingTests(unittest.TestCase):
    def test_monthly_parser_preserves_empty_and_missing_fields(self):
        parsed = cd.parse_jjwxc_monthly_category("原创--近代现代-爱情")
        self.assertEqual(parsed["field_count"], 4)
        self.assertEqual(parsed["relation"], "")
        self.assertEqual(parsed["setting"], "近代现代")
        self.assertEqual(parsed["category"], "现代")
        self.assertEqual(cd.parse_jjwxc_monthly_category("")["field_count"], 0)
        self.assertIsNone(cd.parse_jjwxc_monthly_category("原创-言情")["category"])

    def test_fourth_field_cannot_override_unknown_third_field(self):
        parsed = cd.parse_jjwxc_monthly_category("原创-言情-未知背景-仙侠")
        self.assertIsNone(parsed["category"])
        self.assertEqual(parsed["setting"], "未知背景")
        self.assertEqual(parsed["content"], "仙侠")

    def test_synthetic_monthly_categories_keep_four_level_shape(self):
        rows = [f"原创-言情-近代现代-题材{i}" for i in range(24)]
        states = {"confirmed": 0, "unknown": 0}
        self.assertEqual(cd._jjwxc_board_profile("", "晋江月榜", cd.dictionary()), "monthly")
        for raw in rows:
            parsed = cd.parse_jjwxc_monthly_category(raw)
            self.assertEqual(parsed["field_count"], 4)
            result = cd.classify("jjwxc", FEMALE, raw, "", "", board_type="月榜", board_name="晋江月榜")
            self.assertIn(result["classification_state"], states)
            states[result["classification_state"]] += 1
            self.assertNotIn('"source_field": "description"', str(result.get("classification_evidence", "")))

    def test_synthetic_newcomer_categories_use_exact_mapping(self):
        rows = [f"合成类别{i:02d}" for i in range(18)]
        for raw in rows:
            result = cd.classify("jjwxc", FEMALE, raw, "", "", board_type="新书榜", board_name="晋江新手金榜")
            self.assertIn(result["classification_state"], {"confirmed", "unknown"})
            parsed = result["classification_candidates"]["parsed_original_category"]
            self.assertLessEqual(parsed["field_count"], 1)


if __name__ == "__main__":
    unittest.main()
