from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webapp import classification_data as data


class BinaryRankCategoryTests(unittest.TestCase):
    CASES = [
        ("qidian", "起点月票榜", "月榜", "non_new_book"),
        ("qidian", "起点签约新书榜", "新书榜", "new_book"),
        ("fanqie", "番茄阅读榜", "其他", "non_new_book"),
        ("fanqie", "番茄新书榜", "新书榜", "new_book"),
        ("qimao", "七猫大热榜", "日榜", "non_new_book"),
        ("qimao", "七猫大热榜", "月榜", "non_new_book"),
        ("qimao", "七猫新书榜", "日榜", "new_book"),
        ("qimao", "七猫新书榜", "月榜", "new_book"),
        ("jjwxc", "晋江新手金榜", "新书榜", "new_book"),
        ("jjwxc", "晋江月榜", "月榜", "non_new_book"),
    ]

    def test_ten_board_rules_ignore_period_words(self):
        for platform, name, raw_type, expected in self.CASES:
            with self.subTest(platform=platform, name=name, raw_type=raw_type):
                result = data._infer_rank_metadata(platform, [{
                    "normalized": {"board": name, "board_type": raw_type,
                                   "gender": "男频" if platform != "jjwxc" else "女频",
                                   "category": "分类甲"},
                    "raw": {"rank_type": raw_type},
                }])
                self.assertEqual(result["rank_category"], expected)
                self.assertEqual(result["conflicts"], [])

    def test_period_only_rank_name_is_non_new_book(self):
        result = data._infer_rank_metadata("qidian", [{
            "normalized": {"board": "\u6708\u699c", "board_type": "\u65e5\u699c"}, "raw": {},
        }])
        self.assertEqual(result["rank_category"], "non_new_book")
        self.assertNotIn("rank_category", result["needs_confirmation"])

    def test_rank_name_overrides_raw_rank_type(self):
        result = data._infer_rank_metadata("qidian", [{
            "normalized": {"board": "\u8d77\u70b9\u6708\u7968\u699c", "board_type": "\u65b0\u4e66\u699c"}, "raw": {},
        }])
        self.assertEqual(result["rank_category"], "non_new_book")
        self.assertEqual(result["raw_rank_type"], ["\u65b0\u4e66\u699c"])
        self.assertEqual(result["conflicts"], [])

    def test_legacy_database_values_are_filterable_and_return_canonical_codes(self):
        with tempfile.TemporaryDirectory(prefix="novelscope-rank-category-") as td:
            db_path = Path(td) / "isolated.sqlite3"
            with patch.object(data, "DB_PATH", db_path):
                stream = io.StringIO(newline="")
                writer = csv.writer(stream)
                writer.writerow(["platform_code", "rank_type", "rank_position", "work_id", "title", "author", "category", "tags"])
                writer.writerow(["qidian", "原始月票标签", "1", "991001", "测试作品", "测试作者", "都市", "[]"])
                metadata = {"platform": "qidian", "rank_name": "起点月票榜", "rank_category": "non_new_book",
                            "rank_scope": "全站总榜", "channel": "all", "platform_category": "不适用",
                            "period_type": "月榜", "period_code": "2026-11", "period_code_confirmed": True}
                data.import_confirmed("legacy-read.csv", stream.getvalue().encode("utf-8-sig"), "qidian", metadata)
                db = sqlite3.connect(db_path)
                db.execute("UPDATE rank_appearances SET rank_category='月票榜', board_type='阅读榜'")
                db.commit(); db.close()

                options = data.rank_record_options()
                self.assertEqual(options["rank_categories"], ["new_book", "non_new_book"])
                self.assertEqual(options["board_types"], ["new_book", "non_new_book"])
                result = data.rank_records({"rank_category": "non_new_book"})
                self.assertEqual(result["total"], 1)
                self.assertEqual(result["items"][0]["rank_category"], "non_new_book")
                self.assertEqual(result["items"][0]["board_type"], "non_new_book")

                db = sqlite3.connect(db_path)
                original = json.loads(db.execute("SELECT raw_json FROM appearances LIMIT 1").fetchone()[0])
                self.assertEqual(original["rank_type"], "原始月票标签")
                db.close()


if __name__ == "__main__":
    unittest.main()
