from __future__ import annotations

import unittest
from decimal import Decimal
from unittest.mock import patch

from ingestion import service


def source_row(reward: int | float | str = 0) -> dict:
    return {
        "\u6392\u540d": "1",
        "\u4e66\u7c4dID": "1051326047",
        "\u4e66\u540d": "sample",
        "\u4f5c\u8005": "author",
        "\u5c0f\u6807\u7b7e": "fantasy",
        "\u66f4\u65b0\u65f6\u95f4": "2026-11-03 10:00:00",
        "\u6700\u65b0\u7ae0\u8282": "chapter 1",
        "\u603b\u5b57\u6570": "1000",
        "\u603b\u63a8\u8350": "10",
        "\u5468\u63a8\u8350": "2",
        "\u672c\u6708\u7968\u6570": "1",
        "\u6708\u7968\u6392\u540d": "4",
        "\u672c\u5468\u6253\u8d4f\u4eba\u6570": reward,
        "\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001": "parsed",
        "\u4f5c\u54c1\u7b80\u4ecb": "description",
        "\u722c\u53d6\u65e5\u671f": "2026-11-03",
        "\u8be6\u60c5\u94fe\u63a5": "https://www.qidian.com/book/1051326047/",
    }


class Cursor:
    def __init__(self):
        self.lastrowid = 0
        self.last_sql = ""
        self.statements = []

    def __enter__(self): return self
    def __exit__(self, *args): return False

    def execute(self, sql, params=None):
        self.last_sql = sql
        self.statements.append((sql, params))
        lowered = sql.lower()
        for marker, row_id in (
            ("insert into crawl_task", 11),
            ("insert into rank_snapshot", 22),
            ("insert into platform_work", 33),
            ("insert into crawl_record", 44),
            ("insert into work_snapshot", 55),
            ("insert into work_tag", 66),
        ):
            if marker in lowered:
                self.lastrowid = row_id
                break

    def fetchone(self):
        sql = self.last_sql.lower()
        if "select platform_id from platform" in sql:
            return {"platform_id": 2}
        if "select rank_definition_id,source_url from rank_definition" in sql:
            return {"rank_definition_id": 2, "source_url": "https://www.qidian.com/rank/signNewBkAll/chn21/"}
        if "select task_status from crawl_task" in sql:
            return {"task_status": "running"}
        if "select 1 from platform_work" in sql:
            return None
        if "select mapping_status from tag_alias" in sql:
            return {"mapping_status": "confirmed"}
        raise AssertionError(f"Unexpected fetchone SQL: {self.last_sql}")


class Connection:
    def __init__(self):
        self.db_cursor = Cursor()
        self.committed = False
        self.rolled_back = False

    def cursor(self): return self.db_cursor
    def commit(self): self.committed = True
    def rollback(self): self.rolled_back = True
    def close(self): pass


class QidianServiceZeroTests(unittest.TestCase):
    def test_source_zero_reaches_service_metric_payload_as_zero(self):
        connection = Connection()
        metric_calls = []

        def capture_metric(_cursor, **kwargs):
            metric_calls.append(kwargs)

        with (
            patch.object(service, "connect", return_value=connection),
            patch.object(service, "_metric_id", side_effect=range(1, 7)),
            patch.object(service, "_upsert_tag_alias", return_value=(9, "confirmed")),
            patch.object(service, "_insert_metric", side_effect=capture_metric),
        ):
            result = service.import_unified_records(
                "qidian", [source_row(0)], batch_key="mock-zero",
                rank_definition_code="sign_new_book_chn21",
            )

        self.assertEqual(result["saved_rows"], 1, connection.db_cursor.statements)
        weekly = next(call for call in metric_calls if call["metric_definition_id"] == 6)
        self.assertEqual(weekly["raw_value"], "0")
        self.assertEqual(weekly["numeric_value"], Decimal("0"))
        self.assertEqual(weekly["value_status"], "parsed")
        self.assertEqual(result["complete_rows"], 1)
        self.assertEqual(result["request_failed_rows"], 0)
        self.assertTrue(connection.committed)

    def test_request_failure_status_is_kept_separate_from_missing_and_parse_failed(self):
        connection = Connection()
        metric_calls = []

        def capture_metric(_cursor, **kwargs):
            metric_calls.append(kwargs)

        row = source_row("\u83b7\u53d6\u5931\u8d25")
        row["\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001"] = "crawl_failed"
        row["\u4f5c\u8005"] = "\u83b7\u53d6\u5931\u8d25"
        with (
            patch.object(service, "connect", return_value=connection),
            patch.object(service, "_metric_id", side_effect=range(1, 7)),
            patch.object(service, "_upsert_tag_alias", return_value=(9, "confirmed")),
            patch.object(service, "_insert_metric", side_effect=capture_metric),
        ):
            result = service.import_unified_records(
                "qidian", [row], batch_key="mock-request-failed",
                rank_definition_code="sign_new_book_chn21",
            )

        weekly = next(call for call in metric_calls if call["metric_definition_id"] == 6)
        self.assertEqual(weekly["value_status"], "crawl_failed")
        self.assertIsNone(weekly["numeric_value"])
        crawl_record = next(
            params for sql, params in connection.db_cursor.statements
            if "INSERT INTO crawl_record" in sql and "request_failed" not in sql
        )
        self.assertEqual(crawl_record[3], "request_failed")
        self.assertEqual(result["request_failed_rows"], 1)
        self.assertEqual(result["task_status"], "partial")


if __name__ == "__main__":
    unittest.main()
