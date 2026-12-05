from __future__ import annotations

import csv
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webapp import classification_data as cd


class JjwxcMetricImportTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="novelscope-jjwxc-metrics-")
        self.db_path = Path(self.temp.name) / "isolated.sqlite3"
        self.db_patch = patch.object(cd, "DB_PATH", self.db_path)
        self.db_patch.start()

    def tearDown(self):
        self.db_patch.stop()
        self.temp.cleanup()

    @staticmethod
    def payload(include_metrics=True, article_score="23,218,573,312"):
        fields = [
            "platform_code", "collected_at", "platform_work_id", "work_url", "title", "author",
            "channel", "original_category", "tags", "word_count", "serial_status", "description",
            "rank_name", "rank_type", "rank_period", "rank_position",
            *cd.JJWXC_INTEGER_METRICS,
        ]
        row = {
            "platform_code": "jinjiang", "collected_at": "2026-11-26 14:45",
            "platform_work_id": "11015621",
            "work_url": "https://www.jjwxc.net/onebook.php?novelid=11015621",
            "title": "sample", "author": "author", "channel": "female",
            "original_category": "\u53e4\u4ee3\u8a00\u60c5", "tags": "[]", "word_count": "201362",
            "serial_status": "\u8fde\u8f7d\u4e2d", "description": "sample description",
            "rank_name": "\u664b\u6c5f\u6708\u699c", "rank_type": "\u6708\u699c", "rank_period": "2026-11",
            "rank_position": "1", "non_v_avg_clicks": "23,218,573,312",
            "review_count_total": "0", "collection_count_current": "",
            "nutrition_count": "1,234", "article_score": article_score,
        }
        if not include_metrics:
            fields = [field for field in fields if field not in cd.JJWXC_INTEGER_METRICS]
            row = {key: value for key, value in row.items() if key in fields}
        stream = io.StringIO(newline="")
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerow(row)
        return stream.getvalue().encode("utf-8-sig")

    @staticmethod
    def metadata():
        return {
            "platform": "jjwxc", "rank_name": "\u664b\u6c5f\u6708\u699c", "rank_category": "non_new_book",
            "rank_scope": "total", "channel": "female", "platform_category": "\u4e0d\u9002\u7528",
            "period_type": "\u6708\u699c", "period_code": "2026-11", "period_code_confirmed": True,
        }

    def test_metrics_map_validate_import_and_read_back_exactly(self):
        content = self.payload()
        preview = cd.preview_file("metrics.csv", content, "jjwxc")
        self.assertEqual(preview["blocking_issue_count"], 0)
        self.assertEqual(preview["quality_check"]["metric_invalid_count"], 0)
        self.assertEqual(set(cd.JJWXC_INTEGER_METRICS) & set(preview["mappings"][0]["mapping"]), set(cd.JJWXC_INTEGER_METRICS))
        result = cd.import_confirmed("metrics.csv", content, "jjwxc", self.metadata())
        self.assertEqual(result["appearances"], 1)
        row = next(item for item in cd.list_rows({"platform": "jjwxc"})["items"] if item["import_id"] == result["import_id"])
        metrics = row["platform_metrics"]
        self.assertEqual(metrics["non_v_avg_clicks"], {"raw_value": "23,218,573,312", "numeric_value": "23218573312"})
        self.assertEqual(metrics["review_count_total"], {"raw_value": "0", "numeric_value": "0"})
        self.assertEqual(metrics["collection_count_current"], {"raw_value": None, "numeric_value": None})
        self.assertEqual(metrics["nutrition_count"], {"raw_value": "1,234", "numeric_value": "1234"})
        self.assertEqual(metrics["article_score"], {"raw_value": "23,218,573,312", "numeric_value": "23218573312"})

    def test_legacy_csv_and_duplicate_import_remain_compatible(self):
        content = self.payload(include_metrics=False)
        result = cd.import_confirmed("legacy.csv", content, "jjwxc", self.metadata())
        duplicate = cd.import_confirmed("legacy.csv", content, "jjwxc", self.metadata())
        self.assertTrue(duplicate["duplicate_file"])
        self.assertEqual(duplicate["appearances"], 0)
        db = sqlite3.connect(f"file:{self.db_path.as_posix()}?mode=ro", uri=True)
        try:
            for code in cd.JJWXC_INTEGER_METRICS:
                self.assertEqual(db.execute(
                    "SELECT raw_value,numeric_value FROM platform_metrics WHERE appearance_id=? AND metric_code=?",
                    (1, code),
                ).fetchone(), (None, None))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM appearances").fetchone()[0], result["appearances"])
        finally:
            db.close()

    def test_invalid_nonempty_metric_is_blocked_in_preview(self):
        preview = cd.preview_file("bad.csv", self.payload(article_score="12x"), "jjwxc")
        self.assertGreater(preview["blocking_issue_count"], 0)
        self.assertEqual(preview["quality_check"]["metric_invalid_count"], 1)


if __name__ == "__main__":
    unittest.main()
