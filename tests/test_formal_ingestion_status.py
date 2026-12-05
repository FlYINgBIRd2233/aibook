from __future__ import annotations

import sqlite3
import unittest
from unittest.mock import patch

from webapp import repository
from webapp.repository import FORMAL_INGESTION_EXISTS_SQL, _formal_ingestion_status


class FormalIngestionStatusTests(unittest.TestCase):
    """Exercise the production EXISTS predicate against isolated evidence rows."""

    PLATFORMS = ((1, 11, "qidian", "verified"), (2, 22, "qimao", "production_pending"))

    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.executescript(
            """
            CREATE TABLE platform (platform_id INTEGER PRIMARY KEY, platform_code TEXT);
            CREATE TABLE rank_definition (
                rank_definition_id INTEGER PRIMARY KEY, platform_id INTEGER,
                definition_code TEXT, integration_status TEXT, execute_supported INTEGER
            );
            CREATE TABLE crawl_task (
                crawl_task_id INTEGER PRIMARY KEY, platform_id INTEGER,
                task_status TEXT, quality_status TEXT, task_config TEXT
            );
            CREATE TABLE rank_snapshot (
                rank_snapshot_id INTEGER PRIMARY KEY, rank_definition_id INTEGER,
                crawl_task_id INTEGER, snapshot_status TEXT
            );
            CREATE TABLE rank_item (rank_item_id INTEGER PRIMARY KEY, rank_snapshot_id INTEGER);
            """
        )
        for platform_id, rank_id, code, integration_status in self.PLATFORMS:
            self.db.execute("INSERT INTO platform VALUES (?,?)", (platform_id, code))
            definition = "sign_new_book_chn21" if code == "qidian" else "boy_hot_month"
            self.db.execute(
                "INSERT INTO rank_definition VALUES (?,?,?,?,1)",
                (rank_id, platform_id, definition, integration_status),
            )
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def _clear_evidence(self):
        for table in ("rank_item", "rank_snapshot", "crawl_task"):
            self.db.execute(f"DELETE FROM {table}")
        self.db.commit()

    def _add_task(self, platform_id, task_id, task_status, quality_status="complete", task_config=None):
        self.db.execute(
            "INSERT INTO crawl_task VALUES (?,?,?,?,?)",
            (task_id, platform_id, task_status, quality_status, task_config),
        )

    def _add_snapshot(self, rank_id, task_id, snapshot_id, snapshot_status="complete", *, has_item=True):
        self.db.execute(
            "INSERT INTO rank_snapshot VALUES (?,?,?,?)",
            (snapshot_id, rank_id, task_id, snapshot_status),
        )
        if has_item:
            self.db.execute("INSERT INTO rank_item VALUES (?,?)", (snapshot_id, snapshot_id))

    def _assert_status_for_both(self, expected):
        for platform_id, rank_id, code, _ in self.PLATFORMS:
            with self.subTest(platform=code):
                has_evidence = self.db.execute(
                    f"""SELECT {FORMAL_INGESTION_EXISTS_SQL} AS has_formal_ingestion
                        FROM rank_definition r JOIN platform p ON p.platform_id=r.platform_id
                        WHERE r.rank_definition_id=?""",
                    (rank_id,),
                ).fetchone()[0]
                self.assertEqual(_formal_ingestion_status(True, bool(has_evidence)), expected)

    def test_enabled_board_without_formal_ingestion_is_pending(self):
        self._assert_status_for_both("first_ingestion_pending")

    def test_dry_run_only_task_without_committed_snapshot_is_pending(self):
        for platform_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "complete", task_config='{"dry_run":true}')
        self._assert_status_for_both("first_ingestion_pending")

    def test_failed_formal_task_is_not_ingested_even_if_snapshot_rows_exist(self):
        for platform_id, rank_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "failed")
            self._add_snapshot(rank_id, platform_id, platform_id)
        self._assert_status_for_both("first_ingestion_pending")

    def test_successful_task_without_valid_snapshot_is_pending(self):
        for platform_id, rank_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "complete")
            self._add_snapshot(rank_id, platform_id, platform_id, "invalid", has_item=False)
        self._assert_status_for_both("first_ingestion_pending")

    def test_successful_task_and_valid_snapshot_is_verified(self):
        for platform_id, rank_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "complete")
            self._add_snapshot(rank_id, platform_id, platform_id)
        self._assert_status_for_both("verified")

    def test_pending_review_quality_does_not_block_formal_ingestion_status(self):
        for platform_id, rank_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "complete", quality_status="pending_review")
            self._add_snapshot(rank_id, platform_id, platform_id, "time_estimated")
        self._assert_status_for_both("verified")

    def test_any_successful_snapshot_in_multiple_history_records_verifies(self):
        for platform_id, rank_id, *_ in self.PLATFORMS:
            self._add_task(platform_id, platform_id, "failed")
            self._add_snapshot(rank_id, platform_id, platform_id, "invalid")
            successful_task_id = platform_id + 10
            self._add_task(platform_id, successful_task_id, "partial", quality_status="partial")
            self._add_snapshot(rank_id, successful_task_id, successful_task_id, "complete")
        self._assert_status_for_both("verified")

    def test_platform_api_keeps_existing_fields_and_uses_snapshot_evidence(self):
        rows = []
        for platform_id, rank_id, code, integration_status in self.PLATFORMS:
            rows.append({
                "platform_id": platform_id,
                "platform_code": code,
                "platform_name": code,
                "base_url": None,
                "is_active": 1,
                "rank_definition_id": rank_id,
                "definition_code": "sign_new_book_chn21" if code == "qidian" else "boy_hot_month",
                "board_name": code,
                "board_type": "new_book" if code == "qidian" else "hot",
                "period_type": "week" if code == "qidian" else "month",
                "channel": None,
                "source_category": None,
                "source_url": "https://example.invalid/",
                "source_semantics_status": "confirmed",
                "integration_status": integration_status,
                "check_supported": 0,
                "execute_supported": 1,
                "has_formal_ingestion": code == "qidian",
            })
        with patch.object(repository, "_fetch_all", return_value=rows):
            result = {item["platform_code"]: item for item in repository.platforms()}
        self.assertEqual(result["qidian"]["integration_status"], "integrated")
        self.assertEqual(result["qimao"]["integration_status"], "partial")
        qidian_board = result["qidian"]["rank_definitions"][0]
        qimao_board = result["qimao"]["rank_definitions"][0]
        self.assertEqual(qidian_board["formal_ingestion_status"], "verified")
        self.assertEqual(qimao_board["formal_ingestion_status"], "first_ingestion_pending")
        self.assertIn("formal_ingestion_status", qimao_board)
        self.assertIn("execute_supported", qimao_board)


if __name__ == "__main__":
    unittest.main()
