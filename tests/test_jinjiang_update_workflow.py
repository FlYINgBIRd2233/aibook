from __future__ import annotations

import json
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo

from fastapi import HTTPException

from ingestion.adapters.jinjiang import adapt_row
from webapp import planning, workflow


def candidate_row(**updates):
    row = {
        "source_work_id": "1234567", "canonical_url": "https://www.jjwxc.net/onebook.php?novelid=1234567",
        "rank_position": 1, "title": "Sample", "author": "Writer", "description": "Blurb",
        "word_count_raw": "12000字", "serial_status_raw": "连载", "tags": ["都市"],
        "non_v_avg_clicks_raw": "100", "review_count_total_raw": "20",
        "collection_count_current_raw": "10", "nutrition_count_raw": "5", "article_score_raw": "1000",
        "source_period_text": "月榜：发文时间在第11-40天内按积分排序",
        "source_period_rule": "发文时间在第11-40天内按积分排序", "rank_cycle_type": "publication_age_days_11_40",
        "rank_page_generated_at_raw": datetime.now(ZoneInfo("Asia/Shanghai")).strftime("%Y-%m-%d %H:%M:%S"),
        "source_rank_rows_total": 200, "parse_errors": [],
    }
    row.update(updates)
    return row


class FakeCursor:
    def __init__(self, fetchone_values=None, fetchall_values=None):
        self.fetchone_values = list(fetchone_values or [])
        self.fetchall_values = list(fetchall_values or [])
        self.executed = []

    def __enter__(self): return self
    def __exit__(self, *_): return False
    def execute(self, sql, params=None): self.executed.append((sql, params))
    def fetchone(self): return self.fetchone_values.pop(0) if self.fetchone_values else None
    def fetchall(self): return self.fetchall_values.pop(0) if self.fetchall_values else []


class FakeConnection:
    def __init__(self, cursor): self._cursor = cursor; self.commits = 0; self.rollbacks = 0; self.closed = False
    def cursor(self): return self._cursor
    def commit(self): self.commits += 1
    def rollback(self): self.rollbacks += 1
    def close(self): self.closed = True


class JinjiangPlanningTests(unittest.TestCase):
    @patch("webapp.planning.connect")
    def test_plan_compares_source_period_and_builds_new_work_summary(self, connect):
        cursor = FakeCursor(
            fetchone_values=[
                {"definition_code": "monthly_orderstr_5", "source_url": "https://www.jjwxc.net/topten.php?orderstr=5&t=0",
                 "source_category": None, "channel": None, "board_type": "monthly", "period_type": "month"},
                None,
            ],
            fetchall_values=[[], [], []],
        )
        connection = FakeConnection(cursor)
        connect.return_value = connection
        row = candidate_row()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "candidate.json"
            path.write_text(json.dumps([row], ensure_ascii=False), encoding="utf-8")
            payload = planning.build_jinjiang_plan(path, 3, 4)
        errors = planning.jinjiang_candidate_validation_errors({**payload, "records": [row]})
        self.assertEqual(errors, [])
        self.assertEqual(payload["source_period_text"], row["source_period_text"])
        self.assertNotIn(datetime.now().strftime("%Y-%m"), payload["source_period_text"])
        self.assertEqual(payload["new_works"], [{"source_work_id": "1234567", "title": "Sample", "rank": 1}])
        self.assertEqual(payload["source_rank_rows_total"], 200)
        self.assertFalse(payload["business_snapshots_written"])

    def test_cycle_validation_rejects_missing_or_regressing_page_metadata(self):
        row = candidate_row()
        payload = {
            "records": [row], "source_period_text": row["source_period_text"],
            "source_period_rule": row["source_period_rule"], "rank_page_generated_at_utc": "2026-10-31T00:00:00+00:00",
            "rank_page_generated_at_raw": row["rank_page_generated_at_raw"], "source_page_stale": False,
            "source_page_older_than_previous_check": True, "source_rank_rows_total": 200,
        }
        self.assertTrue(any("moved backwards" in error for error in planning.jinjiang_candidate_validation_errors(payload)))


class JinjiangUpdateWorkflowTests(unittest.TestCase):
    @patch.object(workflow.WORKER_POOL, "submit")
    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "connect")
    def test_update_check_queues_into_shared_task_and_check_tables(self, connect, _log, submit):
        cursor = FakeCursor(fetchone_values=[None, {"platform_id": 3, "definition_code": "monthly_orderstr_5"}])
        connection = FakeConnection(cursor)
        connect.return_value = connection
        result = workflow.start_update_check("jjwxc", 4, "00000000-0000-0000-0000-000000000041")
        self.assertEqual(result["status"], "queued")
        self.assertTrue(any("INSERT INTO `update_check`" in sql for sql, _ in cursor.executed))
        submitted = submit.call_args.args
        self.assertEqual(submitted[0], workflow._run_check)
        self.assertEqual(submitted[-1], "jjwxc")

    @patch.object(workflow.WORKER_POOL, "submit")
    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "connect")
    def test_duplicate_check_request_is_idempotent(self, connect, _log, submit):
        cursor = FakeCursor(fetchone_values=[{"task_id": "existing-check", "status": "queued"}])
        connect.return_value = FakeConnection(cursor)
        result = workflow.start_update_check("jjwxc", 4, "00000000-0000-0000-0000-000000000042")
        self.assertTrue(result["replayed"])
        self.assertEqual(result["check_id"], "existing-check")
        submit.assert_not_called()

    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "_set_task")
    @patch.object(workflow, "connect")
    @patch.object(workflow, "_run_command")
    @patch.object(workflow, "build_jinjiang_plan")
    @patch.object(workflow, "jinjiang_candidate_validation_errors", return_value=[])
    def test_read_only_check_creates_shared_plan_without_import(self, _validate, build_plan, run_command, connect, set_task, _log):
        cursor = FakeCursor()
        connect.return_value = FakeConnection(cursor)
        with tempfile.TemporaryDirectory() as folder:
            with patch.object(workflow, "APP_ROOT", Path(folder)):
                def scrape(_task_id, command):
                    candidate = Path(command[command.index("--export-path") + 1])
                    candidate.parent.mkdir(parents=True, exist_ok=True)
                    candidate.write_text(json.dumps([candidate_row()], ensure_ascii=False), encoding="utf-8")
                    return 0, {"crawler_rows": 1}, False
                run_command.side_effect = scrape
                def plan_builder(path, platform_id, target_id):
                    from webapp.planning import sha256_file
                    return {"candidate_sha256": sha256_file(path), "new_works": [{"source_work_id": "1234567"}],
                            "rank_changes": [], "detail_refresh": [], "metric_changes": [], "exceptions": []}
                build_plan.side_effect = plan_builder
                workflow._run_check("check-1", 3, 4, "monthly_orderstr_5", "jjwxc")
        self.assertTrue(any("INSERT INTO `update_plan`" in sql for sql, _ in cursor.executed))
        self.assertTrue(any(call.kwargs.get("status") == "succeeded" for call in set_task.call_args_list))
        command = run_command.call_args.args[1]
        self.assertIn("scrape-jinjiang", command)

    def test_formal_execution_remains_closed_without_execute_support(self):
        with self.assertRaises(HTTPException) as raised:
            workflow._create_execution_task({"execute_supported": False}, "00000000-0000-0000-0000-000000000043")
        self.assertEqual(raised.exception.status_code, 422)

    @patch.object(workflow, "connect")
    def test_ready_plan_can_be_cancelled_without_creating_a_task(self, connect):
        future = datetime.now(timezone.utc).replace(tzinfo=None)
        cursor = FakeCursor(fetchone_values=[{"plan_status": "ready", "expires_at_utc": future}])
        connection = FakeConnection(cursor)
        connect.return_value = connection
        result = workflow.cancel_plan("plan-1")
        self.assertEqual(result["plan_status"], "cancelled")
        self.assertTrue(any("plan_status='cancelled'" in sql for sql, _ in cursor.executed))
        self.assertEqual(connection.commits, 1)

    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "_create_execution_task", return_value={"task_id": "retry-task", "status": "queued"})
    @patch.object(workflow, "get_plan", return_value={"plan_status": "failed", "execute_supported": True})
    @patch.object(workflow, "connect")
    def test_failed_execution_retry_uses_existing_retry_path(self, connect, _get_plan, create_execution, _log):
        cursor = FakeCursor(fetchone_values=[{"task_type": "execute_plan", "status": "failed",
                                             "crawl_task_id": None, "entity_id": "plan-1"}])
        connect.return_value = FakeConnection(cursor)
        result = workflow.retry_task("failed-task", "00000000-0000-0000-0000-000000000045")
        self.assertEqual(result["task_id"], "retry-task")
        self.assertEqual(create_execution.call_args.kwargs["retry_of"], "failed-task")

    def test_jinjiang_confirmed_plan_uses_jinjiang_candidate_importer(self):
        plan = {"plan_version": 1, "payload_json": {"platform_code": "jjwxc", "rank_definition_code": "monthly_orderstr_5"}}
        with patch.object(workflow, "get_plan", return_value=plan), \
             patch.object(workflow, "_set_task"), patch.object(workflow, "_append_log"), \
             patch.object(workflow, "_run_command", return_value=(0, {"task_status": "complete", "failed_rows": 0}, False)) as run_command, \
             patch.object(workflow, "_find_crawl_task", return_value=None), \
             patch.object(workflow, "_finish_execution"):
            with tempfile.TemporaryDirectory() as folder:
                workflow._run_execution("task-1", "plan-1", Path(folder) / "candidate.json", 1)
        self.assertIn("import-jinjiang-candidate", run_command.call_args.args[1])


if __name__ == "__main__":
    unittest.main()
