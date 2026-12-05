from __future__ import annotations

import unittest
from unittest.mock import patch

from ingestion import service


class Cursor:
    def __init__(self):
        self.lastrowid = 41
        self.statements = []
        self.responses = [
            {"platform_id": 3},
            {"rank_definition_id": 9, "source_url": "https://qimao.example/rank"},
            {"task_status": "running"},
            {"metric_definition_id": 1},
            {"metric_definition_id": 2},
            {"metric_definition_id": 3},
        ]

    def __enter__(self): return self
    def __exit__(self, *args): return False
    def execute(self, sql, params=None): self.statements.append((sql, params))
    def fetchone(self): return self.responses.pop(0)


class Connection:
    def __init__(self):
        self.db_cursor = Cursor()
        self.committed = False
        self.rolled_back = False
    def cursor(self): return self.db_cursor
    def commit(self): self.committed = True
    def rollback(self): self.rolled_back = True
    def close(self): pass


class QimaoRequestFailureIngestionTests(unittest.TestCase):
    def test_detail_request_failure_is_not_written_as_work_snapshot_or_rank_item(self):
        connection = Connection()
        row = {
            "source_work_id": "195958",
            "canonical_url": "https://www.qimao.com/shuku/195958/",
            "rank_position": 1,
            "title": "book title",
            "source_period_text": "2026-11",
            "crawl_error": "HTTP 503",
            "raw_api": {"book_id": "195958"},
        }
        with patch.object(service, "connect", return_value=connection):
            result = service.import_qimao_records([row], batch_key="failed-detail")

        sql = "\n".join(statement for statement, _ in connection.db_cursor.statements).lower()
        self.assertEqual(result["request_failed_rows"], 1)
        self.assertEqual(result["saved_rows"], 0)
        self.assertEqual(result["failed_rows"], 1)
        self.assertNotIn("insert into platform_work", sql)
        self.assertNotIn("insert into work_snapshot", sql)
        self.assertNotIn("insert into rank_item", sql)
        self.assertNotIn("insert into metric_observation", sql)
        self.assertTrue(connection.committed)


if __name__ == "__main__":
    unittest.main()
