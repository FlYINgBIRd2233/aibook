from __future__ import annotations

import unittest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from webapp.app import ConfirmUpdateRequest, app, post_execute_plan
from webapp.workflow import start_update_check


class WebappContractTests(unittest.TestCase):
    def test_required_api_routes_are_registered(self):
        paths = app.openapi()["paths"]
        expected = {
            "/api/v1/dashboard/summary",
            "/api/v1/platforms",
            "/api/v1/health",
            "/api/v1/tasks/recent",
            "/api/v1/update-checks",
            "/api/v1/crawl-tasks",
            "/api/v1/update-checks/{check_id}",
            "/api/v1/update-plans/{plan_id}",
            "/api/v1/update-plans/{plan_id}/execute",
            "/api/v1/update-plans/{plan_id}/cancel",
            "/api/v1/tasks",
            "/api/v1/tasks/{task_id}",
            "/api/v1/tasks/{task_id}/logs",
            "/api/v1/tasks/{task_id}/cancel",
            "/api/v1/tasks/{task_id}/retry",
            "/api/v1/works",
            "/api/v1/works/{work_id}",
            "/api/v1/works/{work_id}/snapshots",
            "/api/v1/works/{work_id}/metrics",
            "/api/v1/works/{work_id}/rankings",
            "/api/v1/works/{work_id}/crawl-records",
        }
        self.assertTrue(expected.issubset(paths.keys()))

    def test_backend_root_points_to_vite_frontend(self):
        response = TestClient(app).get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["interface"], "React + Vite")
        self.assertTrue(response.json()["frontend_url"].endswith(":5173/"))

    def test_rank_monitor_endpoints_are_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/v1/rank-targets", paths)
        self.assertIn("/api/v1/rank-targets/{rank_definition_id}/history", paths)

    def test_confirmation_is_required_before_execute(self):
        with self.assertRaises(HTTPException) as raised:
            post_execute_plan("00000000-0000-0000-0000-000000000000", ConfirmUpdateRequest(confirmed=False))
        self.assertEqual(raised.exception.status_code, 400)

    def test_confirmed_plan_uses_shared_execution_entry(self):
        from unittest.mock import patch
        with patch("webapp.app.workflow.execute_plan", return_value={"task_id": "queued"}) as execute:
            result = post_execute_plan("plan-id", ConfirmUpdateRequest(confirmed=True), "00000000-0000-0000-0000-000000000044")
        self.assertEqual(result["task_id"], "queued")
        execute.assert_called_once()

    def test_unsupported_platform_check_is_rejected_before_database_access(self):
        with self.assertRaises(HTTPException) as raised:
            start_update_check("qidian", 1, "00000000-0000-0000-0000-000000000000")
        self.assertEqual(raised.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
