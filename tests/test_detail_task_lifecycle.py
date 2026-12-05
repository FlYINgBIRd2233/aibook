from __future__ import annotations

import time
import unittest
import json
from datetime import datetime, timezone
from unittest.mock import patch

from ingestion import cli
from ingestion import detail_service


class DetailTaskLifecycleTests(unittest.TestCase):
    work_id = "7654593151348247614"

    def _success_result(self):
        return [{
            "source_work_id": self.work_id,
            "request_status": "success",
            "http_status": 200,
            "word_count_raw": "791873",
            "word_count_value": 791873,
            "error": None,
            "fetched_at_utc": datetime.now(timezone.utc).replace(tzinfo=None),
        }]

    def test_atomic_task_and_data_write_starts_after_request(self):
        order = []

        def slow_fetch(source_ids):
            time.sleep(0.02)
            order.append("request_started")
            result = self._success_result()
            result[0]["fetched_at_utc"] = datetime.now(timezone.utc).replace(tzinfo=None)
            return result

        def atomic_import(results, *, dry_run, batch_key):
            self.assertEqual(order, ["request_started"])
            order.append("atomic_transaction")
            return {
                "crawl_task_id": 9001, "task_status": "complete", "quality_status": "pending_review",
                "input_rows": 1, "request_success_rows": 1, "request_failed_rows": 0,
                "updated_rows": 1, "failed_rows": 0,
            }

        with (
            patch.object(cli, "select_fanqie_work_ids", return_value=[self.work_id]),
            patch.object(cli, "fetch_fanqie_word_counts", side_effect=slow_fetch),
            patch.object(cli, "import_fanqie_detail_batch_atomic", side_effect=atomic_import) as importer,
        ):
            result = cli.run_fanqie_detail_backfill(
                work_ids=[self.work_id], missing_word_count=False, limit=1, dry_run=True
            )

        self.assertEqual(order, ["request_started", "atomic_transaction"])
        importer.assert_called_once()
        self.assertEqual(importer.call_args.kwargs["dry_run"], True)

    def test_unexpected_request_failure_creates_no_database_task(self):
        with (
            patch.object(cli, "select_fanqie_work_ids", return_value=[self.work_id]),
            patch.object(cli, "fetch_fanqie_word_counts", side_effect=TimeoutError("slow request")),
            patch.object(cli, "import_fanqie_detail_batch_atomic") as importer,
        ):
            result = cli.run_fanqie_detail_backfill(
                work_ids=[self.work_id], missing_word_count=False, limit=1, dry_run=False
            )
        self.assertEqual(result["task_status"], "failed")
        self.assertIn("request_failed", result["error"])
        self.assertEqual(result["database_writes"], 0)
        importer.assert_not_called()

    def test_atomic_import_failure_reports_failure_without_success(self):
        with (
            patch.object(cli, "select_fanqie_work_ids", return_value=[self.work_id]),
            patch.object(cli, "fetch_fanqie_word_counts", return_value=self._success_result()),
            patch.object(cli, "import_fanqie_detail_batch_atomic", side_effect=RuntimeError("insert failed")),
        ):
            result = cli.run_fanqie_detail_backfill(
                work_ids=[self.work_id], missing_word_count=False, limit=1, dry_run=False
            )
        self.assertEqual(result["task_status"], "failed")
        self.assertEqual(result["request_success_rows"], 1)
        self.assertIn("ingest_failed", result["error"])
        self.assertEqual(result["database_writes"], 0)

    def test_task_initializer_persists_request_phase_and_start_time(self):
        class Cursor:
            lastrowid = 8123
            def __init__(self): self.statements = []
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, sql, params=None): self.statements.append((sql, params))
            def fetchone(self): return {"platform_id": 1}

        class Connection:
            def __init__(self): self.db_cursor = Cursor(); self.committed = False
            def cursor(self): return self.db_cursor
            def commit(self): self.committed = True
            def rollback(self): pass
            def close(self): pass

        connection = Connection()
        with patch.object(detail_service, "connect", return_value=connection):
            task = detail_service.create_fanqie_detail_task([self.work_id], dry_run=True)
        insert_sql, params = connection.db_cursor.statements[-1]
        config = json.loads(params[-1])
        self.assertIn("INSERT INTO crawl_task", insert_sql)
        self.assertEqual(task["crawl_task_id"], 8123)
        self.assertEqual(params[3], task["started_at_utc"])
        self.assertEqual(config["phase"], "request")
        self.assertEqual(config["request_started_at_utc"], task["started_at_utc"].isoformat(sep=" "))
        self.assertTrue(connection.committed)

    def test_failure_writer_keeps_request_and_ingest_failure_phase(self):
        class Cursor:
            def __init__(self): self.params = None
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def execute(self, sql, params=None): self.params = params
            def fetchone(self): return {"task_config": '{"phase":"ingest","request_started_at_utc":"2026-10-27 00:00:00"}'}

        class Connection:
            def __init__(self): self.db_cursor = Cursor(); self.committed = False
            def cursor(self): return self.db_cursor
            def commit(self): self.committed = True
            def rollback(self): pass
            def close(self): pass

        connection = Connection()
        with patch.object(detail_service, "connect", return_value=connection):
            detail_service.mark_fanqie_detail_task_failed(
                8124, phase="ingest", error="database constraint", request_success_count=1,
            )
        config = json.loads(connection.db_cursor.params[4])
        self.assertEqual(config["failure_phase"], "ingest")
        self.assertEqual(config["ingest_phase_status"], "failed")
        self.assertEqual(config["request_success_count"], 1)
        self.assertTrue(connection.committed)


if __name__ == "__main__":
    unittest.main()
