from __future__ import annotations

import unittest
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from unittest.mock import patch

from webapp import workflow


class ExecutionWorkerTests(unittest.TestCase):
    def test_qimao_system_crawl_is_limited_to_three(self):
        with self.assertRaises(HTTPException) as raised:
            workflow.start_qimao_crawl(1, "request-key", limit=4)
        self.assertEqual(raised.exception.status_code, 422)

    def test_expired_plan_cannot_be_retried(self):
        plan = {
            "plan_id": "expired-plan",
            "execute_supported": True,
            "expires_at_utc": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1),
            "plan_status": "failed",
        }
        with self.assertRaises(HTTPException) as raised:
            workflow._create_execution_task(plan, "request-key", retry_of="old-task")
        self.assertEqual(raised.exception.status_code, 409)

    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "_finish_execution")
    @patch.object(workflow, "_find_crawl_task", return_value=9)
    @patch.object(workflow, "_run_command", return_value=(2, {"task_status": "partial", "saved_rows": 30, "failed_rows": 0}, False))
    @patch.object(workflow, "get_plan", return_value={"plan_version": 1, "payload_json": {"rank_definition_code": "rank_1_1_1141"}})
    @patch.object(workflow, "_set_task")
    def test_execution_loads_confirmed_plan_and_uses_its_rank_target(
        self, _set_task, get_plan, run_command, find_crawl_task, finish_execution, _append_log
    ):
        workflow._run_execution("task-1", "plan-1", workflow.Path("candidate.csv"), 1)

        get_plan.assert_called_once_with("plan-1")
        command = run_command.call_args.args[1]
        self.assertIn("rank_1_1_1141", command)
        self.assertIn("webplan:plan-1:v1", command)
        find_crawl_task.assert_called_once_with("plan-1", 1, "rank_1_1_1141", "fanqie")
        finish_execution.assert_called_once_with(
            "task-1", "plan-1", "partial", None,
            {"task_status": "partial", "saved_rows": 30, "failed_rows": 0}, 9,
        )

    @patch.object(workflow, "_append_log")
    @patch.object(workflow, "_finish_execution")
    @patch.object(workflow, "_run_command")
    @patch.object(workflow, "get_plan", return_value=None)
    @patch.object(workflow, "_set_task")
    def test_missing_plan_is_recorded_as_failed(
        self, _set_task, _get_plan, run_command, finish_execution, _append_log
    ):
        workflow._run_execution("task-1", "missing-plan", workflow.Path("candidate.csv"), 1)

        run_command.assert_not_called()
        finish_execution.assert_called_once()
        self.assertEqual(finish_execution.call_args.args[:3], ("task-1", "missing-plan", "failed"))


if __name__ == "__main__":
    unittest.main()
