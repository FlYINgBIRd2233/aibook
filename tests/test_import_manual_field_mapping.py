from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from webapp import app as app_module
from webapp import classification_data as cd


PAYLOAD = (
    "platform_code,story_key,novel_heading,pen_name,raw_genre,position,board_name,board_kind,channel,collected_at\n"
    "qimao,98765432101234567890123,Long Identifier Story,Sample Author,Modern Romance,1,Daily Board,Daily,male,2026-11-08 12:00\n"
).encode("utf-8")
FIELD_MAPPING = {
    "work_id": "story_key", "title": "novel_heading", "author": "pen_name", "category": "raw_genre",
    "rank": "position", "board": "board_name", "board_type": "board_kind", "channel": "channel",
    "captured_at": "collected_at",
}
METADATA = {
    "platform": "qimao", "rank_name": "\u4e03\u732b\u5927\u70ed\u65e5\u699c", "rank_category": "non_new_book",
    "rank_scope": "total", "channel": "male", "category_mode": "single", "platform_category": "\u4e0d\u9002\u7528",
    "period_type": "\u65e5\u699c", "period_code": "2026-11-08", "period_code_confirmed": True,
}


class ManualFieldMappingApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="novelscope-field-map-")
        self.database = Path(self.temp.name) / "isolated.sqlite3"
        self.patch = patch.object(cd, "DB_PATH", self.database)
        self.patch.start()
        self.client = TestClient(app_module.app)

    def tearDown(self) -> None:
        self.client.close()
        self.patch.stop()
        self.temp.cleanup()

    def preview(self):
        return self.client.post(
            "/api/v1/classification/preview",
            data={"field_mapping_json": json.dumps(FIELD_MAPPING)},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )

    def test_manual_mapping_is_applied_and_bound_to_confirmation_token(self) -> None:
        preview_response = self.preview()
        self.assertEqual(preview_response.status_code, 200, preview_response.text)
        preview = preview_response.json()
        self.assertEqual(preview["mappings"][0]["mapping"]["work_id"], "story_key")
        self.assertEqual(preview["mappings"][0]["mapping"]["title"], "novel_heading")
        self.assertEqual(preview["preview"][0]["normalized"]["work_id"], "98765432101234567890123")
        self.assertEqual(preview["preview"][0]["normalized"]["title"], "Long Identifier Story")
        self.assertEqual(preview["blocking_issue_count"], 0)

        changed_mapping = {**FIELD_MAPPING, "title": "story_key"}
        mismatch = self.client.post(
            "/api/v1/classification/confirm",
            data={"platform": "qimao", "preview_token": preview["confirmation_token"],
                  "rank_metadata_json": json.dumps(METADATA), "field_mapping_json": json.dumps(changed_mapping)},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )
        self.assertEqual(mismatch.status_code, 409)

        empty_mapping = self.client.post(
            "/api/v1/classification/preview",
            data={"field_mapping_json": "{}"},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )
        self.assertEqual(empty_mapping.status_code, 200)
        self.assertGreater(empty_mapping.json()["blocking_issue_count"], 0)
        omitted_mapping = self.client.post(
            "/api/v1/classification/confirm",
            data={"platform": "qimao", "preview_token": empty_mapping.json()["confirmation_token"], "rank_metadata_json": "{}"},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )
        self.assertEqual(omitted_mapping.status_code, 409)

        preview = self.preview().json()
        confirmed = self.client.post(
            "/api/v1/classification/confirm",
            data={"platform": "qimao", "preview_token": preview["confirmation_token"],
                  "rank_metadata_json": json.dumps(METADATA), "field_mapping_json": json.dumps(FIELD_MAPPING)},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )
        self.assertEqual(confirmed.status_code, 200, confirmed.text)
        self.assertEqual(confirmed.json()["appearances"], 1)
        connection = sqlite3.connect(self.database)
        try:
            self.assertEqual(connection.execute("SELECT platform_work_id,title FROM works").fetchone(),
                             ("98765432101234567890123", "Long Identifier Story"))
            original = json.loads(connection.execute("SELECT raw_json FROM appearances").fetchone()[0])
            self.assertEqual(original["story_key"], "98765432101234567890123")
            self.assertEqual(connection.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0], 1)
        finally:
            connection.close()

        duplicate_preview = self.preview().json()
        duplicate = self.client.post(
            "/api/v1/classification/confirm",
            data={"platform": "qimao", "preview_token": duplicate_preview["confirmation_token"],
                  "rank_metadata_json": json.dumps(METADATA), "field_mapping_json": json.dumps(FIELD_MAPPING)},
            files={"file": ("qimao_manual_fields.csv", PAYLOAD, "text/csv")},
        )
        self.assertEqual(duplicate.status_code, 200, duplicate.text)
        self.assertTrue(duplicate.json()["duplicate_file"])


if __name__ == "__main__":
    unittest.main()
