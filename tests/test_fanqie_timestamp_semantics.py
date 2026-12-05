import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webapp import classification_data


class FanqieTimestampSemanticsTests(unittest.TestCase):
    def _csv_bytes(self):
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow([
            "platform_code", "rank_definition_code", "rank_url", "canonical_url",
            "captured_at_raw", "captured_at_utc", "排名", "书籍id", "书名", "作者",
            "连载状态", "在读人数", "小标签", "简介", "排行榜更新日期",
        ])
        writer.writerow([
            "fanqie", "rank_0_2_79", "https://fanqienovel.com/rank/0_2_79",
            "https://fanqienovel.com/page/123", "统计时间截止至11-04 24:00",
            "2026-11-05T10:22:25.844561+00:00", "1", "123", "作品甲", "作者甲",
            "连载中", "100", "[\"小标签\"]", "简介甲", "统计时间截止至11-04 24:00",
        ])
        writer.writerow([
            "fanqie", "rank_0_2_79", "https://fanqienovel.com/rank/0_2_79",
            "https://fanqienovel.com/page/124", "未知",
            "采集时间异常", "2", "124", "作品乙", "作者乙", "连载中", "200",
            "[]", "简介乙", "未知",
        ])
        return stream.getvalue().encode("utf-8-sig")

    def test_fanqie_import_separates_cutoff_and_capture_time(self):
        payload = self._csv_bytes()
        with tempfile.TemporaryDirectory(prefix="novelscope-time-import-") as directory:
            db_path = Path(directory) / "isolated.sqlite3"
            with patch.object(classification_data, "DB_PATH", db_path):
                preview = classification_data.preview_file("fanqie_test.csv", payload)
                self.assertEqual(preview["platform"], "fanqie")
                self.assertEqual(preview["row_count"], 2)
                self.assertEqual(preview["mappings"][0]["mapping"]["captured_at"], "captured_at_utc")
                classification_data.import_confirmed("fanqie_test.csv", payload, "fanqie", {
                    "rank_name": "测试阅读榜", "rank_category": "阅读榜", "rank_scope": "全站总榜",
                    "channel": "all", "platform_category": "not_applicable", "period_type": "\u65e5\u699c", "period_code_confirmed": True})

            db = sqlite3.connect(db_path)
            db.row_factory = sqlite3.Row
            appearances = db.execute("SELECT normalized_json,raw_json FROM appearances ORDER BY source_row").fetchall()
            ranks = db.execute("SELECT captured_at FROM rank_appearances ORDER BY source_row").fetchall()
            normalized = [json.loads(row["normalized_json"]) for row in appearances]
            raw = [json.loads(row["raw_json"]) for row in appearances]
            self.assertEqual(raw[0]["captured_at_raw"], "统计时间截止至11-04 24:00")
            self.assertEqual(raw[0]["captured_at_utc"], "2026-11-05T10:22:25.844561+00:00")
            self.assertEqual(normalized[0]["captured_at_raw"], "统计时间截止至11-04 24:00")
            self.assertEqual(normalized[0]["captured_at_utc"], "2026-11-05T10:22:25.844561+00:00")
            self.assertEqual(ranks[0]["captured_at"], "2026-11-05T10:22:25.844561+00:00")
            self.assertEqual(ranks[1]["captured_at"], "采集时间异常")
            self.assertIn("采集时间格式异常，日期待核验", normalized[1]["quality_issues"])
            self.assertEqual(db.execute("SELECT count(*) FROM rank_appearances WHERE date(captured_at) IS NULL").fetchone()[0], 1)
            db.close()

    def test_other_platform_raw_timestamp_fallback_is_preserved(self):
        stream = io.StringIO(newline="")
        writer = csv.writer(stream)
        writer.writerow(["platform_code", "captured_at_raw", "rank_definition_code", "rank_position", "work_id", "title", "author", "work_url"])
        writer.writerow(["qidian", "2026-11-05", "board-x", "1", "work-1", "作品", "作者", "https://www.qidian.com/book/work-1/"])
        mapping = classification_data._header_mapping(next(csv.reader(io.StringIO(stream.getvalue()))))
        self.assertEqual(mapping["captured_at_raw"], "captured_at_raw")
        self.assertNotEqual(mapping.get("captured_at"), "captured_at_raw")
        with tempfile.TemporaryDirectory(prefix="novelscope-other-platform-time-") as directory:
            db_path = Path(directory) / "isolated.sqlite3"
            with patch.object(classification_data, "DB_PATH", db_path):
                classification_data.import_confirmed("qidian_test.csv", stream.getvalue().encode("utf-8"), "qidian", {
                    "rank_name": "测试月票榜", "rank_category": "月票榜", "rank_scope": "全站总榜",
                    "channel": "unknown", "platform_category": "not_applicable", "period_type": "\u6708\u699c", "period_code_confirmed": True})
            db = sqlite3.connect(db_path)
            self.assertEqual(db.execute("SELECT captured_at FROM rank_appearances").fetchone()[0], "2026-11-05")
            db.close()


if __name__ == "__main__":
    unittest.main()

