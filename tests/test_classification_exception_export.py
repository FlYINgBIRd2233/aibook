from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from webapp import classification_data as cd
from webapp.app import app


class ClassificationExceptionExportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="novelscope-exception-export-")
        self.db_path = Path(self.temp.name) / "isolated.sqlite3"
        self.patch = patch.object(cd, "DB_PATH", self.db_path)
        self.patch.start()
        self._seed()

    def tearDown(self) -> None:
        self.patch.stop()
        self.temp.cleanup()

    def _seed(self) -> None:
        db = cd.connect()
        batch_id = db.execute("""INSERT INTO import_batches(platform,file_name,file_sha256,started_at,status)
            VALUES('jjwxc','seed.csv','seed-hash','2026-11-09T00:00:00','succeeded')""").lastrowid
        import_id = db.execute("""INSERT INTO imports(file_name,platform,imported_at,row_count,warnings)
            VALUES('seed.csv','jjwxc','2026-11-09T00:00:00',4,'[]')""").lastrowid
        female = "\u5973\u9891"
        male = "\u7537\u9891"
        no_cp = "no_cp"
        known_topic = cd.dictionary()["female"]["story_types"][0]
        known_male = next(iter(cd.dictionary()["male"]))
        records = [
            ("unknown", None, "原始晋江分类", {"channel": "unknown", "classification_status": "频道待识别"}, None),
            ("female_topic_pending", female, "多元", {"channel": "female", "female_relation": no_cp,
             "relation_status": "confirmed", "classification_status": "需要人工审核"}, (no_cp, "uncertain")),
            ("female_no_cp_valid", female, "无CP", {"channel": "female", "female_relation": no_cp,
             "unified_category_l2": known_topic, "classification_status": "已匹配"}, (no_cp, "confirmed")),
            ("male_topic_pending", male, "历史分类", {"channel": "male", "classification_status": "待分类"}, None),
            ("male_mapped", male, "已映射分类", {"channel": "male", "unified_category_l1": known_male,
             "classification_status": "已匹配"}, None),
        ]
        for work_id, gender, category, classification, relation in records:
            work_pk = db.execute("""INSERT INTO works(platform,platform_work_id,title,author,gender,
                original_category,original_tags,description,first_imported_at,updated_at,work_url)
                VALUES('jjwxc',?,?,?,?,?,?,?,?,?,?)""",
                (work_id, f"作品-{work_id}", "作者", gender, category, "[]", "", "2026-11-09", "2026-11-09",
                 f"https://example.test/{work_id}")).lastrowid
            appearance_id = db.execute("""INSERT INTO appearances(import_id,sheet_name,source_row,platform,
                normalized_json,raw_json,classification_json) VALUES(?,?,?,?,?,?,?)""",
                (import_id, "sheet1", work_pk, "jjwxc", json.dumps({"work_id": work_id}), "{}",
                 json.dumps(classification))).lastrowid
            if relation:
                db.execute("""INSERT INTO female_relation_classifications(platform,platform_work_id,relation_type,
                    relation_status,classification_source,classification_evidence,relation_rule_version,
                    classification_dictionary_version,classified_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    ("jjwxc", work_id, relation[0], relation[1], "test", "{\"source\":\"test\"}",
                     "test-v1", "1.1.0", "2026-11-09"))
            if work_id == "unknown":
                for suffix, captured in (("old", "2026-11-08"), ("latest", "2026-11-09")):
                    db.execute("""INSERT INTO rank_appearances(work_pk,batch_id,import_id,board_name,rank_category,
                        rank_scope,rank_position,captured_at,source_sheet,source_row)
                        VALUES(?,?,?,?,?,?,?,?,?,?)""",
                        (work_pk, batch_id, import_id, f"board-{suffix}", "new_book", "category", "1",
                         captured, "sheet1", work_pk))
        db.commit()
        db.close()

    def test_work_dedup_categories_rank_snapshot_and_no_cp_handling(self) -> None:
        rows = cd._classification_exception_rows("jjwxc")
        self.assertEqual({row["platform_work_id"] for row in rows["channel_pending"]}, {"unknown"})
        self.assertEqual({row["platform_work_id"] for row in rows["topic_pending"]},
                         {"female_topic_pending", "male_topic_pending"})
        unknown = rows["channel_pending"][0]
        self.assertEqual(unknown["rank_name"], "board-latest")
        self.assertEqual(unknown["rank_category"], "new_book")
        self.assertEqual(unknown["rank_scope"], "category")
        self.assertEqual(unknown["collected_at"], "2026-11-09")
        self.assertNotIn("female_no_cp_valid", {row["platform_work_id"] for row in rows["topic_pending"]})

        content, filename, count = cd.classification_exception_export_csv("jjwxc", "topic_pending")
        self.assertEqual(count, 2)
        self.assertTrue(filename.startswith("晋江_题材待识别_"))
        self.assertTrue(content.startswith(b"\xef\xbb\xbf"))
        parsed = list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"))))
        self.assertEqual(len(parsed), 2)
        self.assertEqual(set(parsed[0]), set(cd.CLASSIFICATION_EXCEPTION_FIELDS))
        self.assertEqual(parsed[0]["platform_code"], "jjwxc")

    def test_summary_and_http_download_are_read_only_and_platform_filtered(self) -> None:
        db = sqlite3.connect(self.db_path)
        try:
            before = db.execute("SELECT COUNT(*) FROM works").fetchone()[0]
        finally:
            db.close()
        summary = cd.classification_exception_export_summary("jjwxc")
        self.assertEqual(summary["exports"]["channel_pending"]["unique_work_count"], 1)
        self.assertEqual(summary["exports"]["topic_pending"]["unique_work_count"], 2)
        self.assertEqual(summary["exports"]["channel_pending"]["original_category_count"], 1)

        with TestClient(app) as client:
            preview = client.get("/api/v1/classification/exceptions/summary", params={"platform": "jjwxc"})
            self.assertEqual(preview.status_code, 200)
            response = client.get("/api/v1/classification/exceptions/export.csv",
                                  params={"platform": "jjwxc", "export_type": "channel_pending"})
            self.assertEqual(response.status_code, 200)
            self.assertIn("filename*=UTF-8''", response.headers["content-disposition"])
            self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
        db = sqlite3.connect(self.db_path)
        try:
            after = db.execute("SELECT COUNT(*) FROM works").fetchone()[0]
        finally:
            db.close()
        self.assertEqual(before, after)

    def test_invalid_platform_and_export_type_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            cd.classification_exception_export_summary("invalid")
        with self.assertRaises(ValueError):
            cd.classification_exception_export_csv("jjwxc", "other")


if __name__ == "__main__":
    unittest.main()
