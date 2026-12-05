from __future__ import annotations

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from webapp import app as app_module
from webapp import classification_data as cd



def csv_bytes(headers, rows):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(headers)
    writer.writerows(rows)
    return stream.getvalue().encode("utf-8-sig")


class ErrorHandlingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="novelscope-error-api-")
        self.db_path = Path(self.tmp.name) / "isolated.sqlite3"
        self.db_patch = patch.object(cd, "DB_PATH", self.db_path)
        self.db_patch.start()
        self.client = TestClient(app_module.app, raise_server_exceptions=False)

    def tearDown(self):
        self.db_patch.stop()
        self.tmp.cleanup()

    def preview(self, name, data):
        return self.client.post("/api/v1/classification/preview", files={"file": (name, data, "text/csv")})

    def test_synthetic_qimao_male_month_csv_previews(self):
        payload = csv_bytes(["platform_code", "channel", "rank_name", "rank_type", "rank_period",
                             "collected_at", "platform_work_id", "title", "original_category"],
                            [["qimao", "male", "qimao hot board", "hot", "2026-11",
                              "2026-11-08 09:00", "test-123", "Synthetic title", "city"]])
        response = self.preview("synthetic-qimao.csv", payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["platform"], "qimao")
        self.assertEqual(response.json()["row_count"], 1)
        self.assertTrue(response.json()["confirmation_token"])

    def test_unrecognized_encoding_has_stable_error_code_and_chinese_message(self):
        response = self.preview("qimao.csv", b"\xff\xfe\xff")
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_code"], "CSV_ENCODING_UNRECOGNIZED")
        self.assertIn("UTF-8", response.json()["message"])
        self.assertNotIn("UnicodeDecodeError", response.text)

    def test_malformed_csv_is_distinct_from_api_errors(self):
        payload = b'platform_code,title\nqimao,"unterminated\n'
        response = self.preview("malformed.csv", payload)
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_code"], "CSV_FORMAT_INVALID")

    def test_missing_id_column_and_empty_ids_are_preview_blockers(self):
        no_column = csv_bytes(["platform_code", "title"], [["qimao", "sample"]])
        response = self.preview("missing-id.csv", no_column)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(any("\u7f3a\u5c11\u5fc5\u8981\u5b57\u6bb5" in x for x in response.json()["blocking_issues"]))
        empty = csv_bytes(["platform_code", "platform_work_id", "title"], [["qimao", "", "sample"]])
        response = self.preview("empty-id.csv", empty)
        self.assertEqual(response.json()["quality_check"]["work_id_missing_count"], 1)
        self.assertGreater(response.json()["blocking_issue_count"], 0)

    def test_duplicate_ids_are_reported_in_quality_summary(self):
        payload = csv_bytes(["platform_code", "platform_work_id", "title"], [["qimao", "12345", "a"], ["qimao", "12345", "b"]])
        response = self.preview("duplicate.csv", payload)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["quality_check"]["duplicate_work_id_count"], 1)

    def test_channel_conflict_and_period_format_use_distinct_codes(self):
        payload = csv_bytes(["platform_code", "channel", "rank_name", "rank_type", "rank_period", "collected_at", "platform_work_id", "title", "original_category"],
                            [["qimao", "male", "qimao hot board", "hot", "2026-11", "2026-11-08 09:00", "12345", "title", "city"]])
        preview = self.preview("metadata.csv", payload).json()
        bad_channel = {"platform": "qimao", "rank_name": "qimao hot board", "rank_category": "non_new_book", "rank_scope": "total", "channel": "female", "platform_category": "N/A", "period_type": "\u6708\u699c", "period_code": "2026-11", "period_code_confirmed": True}
        response = self.client.post("/api/v1/classification/confirm", data={"platform": "qimao", "preview_token": preview["confirmation_token"], "rank_metadata_json": json.dumps(bad_channel)}, files={"file": ("metadata.csv", payload, "text/csv")})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_code"], "RANK_METADATA_CONFLICT")
        preview = self.preview("metadata-date.csv", payload).json()
        bad_date = {**bad_channel, "channel": "male", "period_code": "2026-11-08"}
        response = self.client.post("/api/v1/classification/confirm", data={"platform": "qimao", "preview_token": preview["confirmation_token"], "rank_metadata_json": json.dumps(bad_date)}, files={"file": ("metadata-date.csv", payload, "text/csv")})
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error_code"], "PERIOD_FORMAT_INVALID")

    def test_database_write_errors_are_classified_and_do_not_return_driver_text(self):
        payload = csv_bytes(["platform_code", "channel", "rank_name", "rank_type", "rank_period", "collected_at", "platform_work_id", "title", "original_category"],
                            [["qimao", "male", "qimao hot board", "hot", "2026-11", "2026-11-08 09:00", "12345", "title", "city"]])
        preview = self.preview("write.csv", payload).json()
        metadata = {"platform": "qimao", "rank_name": "qimao hot board", "rank_category": "non_new_book", "rank_scope": "total", "channel": "male", "platform_category": "N/A", "period_type": "\u6708\u699c", "period_code": "2026-11", "period_code_confirmed": True}
        with patch.object(cd, "import_confirmed", side_effect=sqlite3.OperationalError("disk I/O error")):
            response = self.client.post("/api/v1/classification/confirm", data={"platform": "qimao", "preview_token": preview["confirmation_token"], "rank_metadata_json": json.dumps(metadata)}, files={"file": ("write.csv", payload, "text/csv")})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error_code"], "DATABASE_WRITE_FAILED")
        self.assertNotIn("disk I/O error", response.text)

    def test_unexpected_api_error_is_logged_and_sanitized(self):
        with patch.object(cd, "preview_file", side_effect=RuntimeError("private trace detail")):
            response = self.preview("runtime.csv", b"platform_code\nqimao\n")
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json()["error_code"], "INTERNAL_ERROR")
        self.assertNotIn("private trace detail", response.text)

if __name__ == "__main__":
    unittest.main()
