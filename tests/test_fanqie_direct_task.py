from __future__ import annotations

import unittest
from unittest.mock import patch

from ingestion import cli, service


class FakeFanqieCrawler:
    def __init__(self, rows):
        self.rows = rows
        self.saved = False

    def get_fanqie_rank_all_30(self, **kwargs):
        self.kwargs = kwargs
        return [dict(row) for row in self.rows]

    def save_to_csv(self, rows, path):
        self.saved = True


class FanqieDirectTaskTests(unittest.TestCase):
    def test_direct_crawl_sends_structured_rows_to_unified_service_without_csv(self):
        crawler = FakeFanqieCrawler([{"涔︾睄id": "123", "鎺掑悕": "1"}])
        with (
            patch.object(cli, "_fanqie_target", return_value={"source_url": "https://example/rank", "source_category": None}),
            patch.object(cli, "_load_fanqie_crawler", return_value=crawler),
            patch.object(cli, "import_unified_records", return_value={
                "task_status": "complete", "saved_rows": 1, "failed_rows": 0,
                "new_source_work_ids": ["123"], "new_identity_count": 1,
            }) as ingest,
            patch.object(cli, "run_fanqie_detail_backfill", return_value={"task_status": "complete", "updated_rows": 1}),
        ):
            result = cli.run_fanqie_direct_crawl(
                limit=1, batch_key="test-batch", rank_definition_code="rank_1_1_1141",
            )

        self.assertEqual(crawler.kwargs["target_url"], "https://example/rank")
        self.assertFalse(crawler.saved)
        ingest.assert_called_once()
        self.assertEqual(ingest.call_args.args[0], "fanqie")
        self.assertEqual(ingest.call_args.args[1][0]["rank_definition_code"], "rank_1_1_1141")
        self.assertEqual(result["crawler_rows"], 1)
        self.assertEqual(result["detail_backfill"]["updated_rows"], 1)

    def test_unified_fanqie_route_uses_structured_writer_not_file_importer(self):
        row = {
            "涔︾睄id": "123", "涔﹀悕": "title", "浣滆€?": "author", "绠€浠?": "intro",
            "杩炶浇鐘舵€?": "连载中", "鎺掑悕": "1", "鍦ㄨ浜烘暟": "0", "灏忔爣绛?": "tag",
            "rank_definition_code": "rank_1_1_1141",
        }
        with (
            patch.object(service, "import_fanqie_records", return_value={"task_status": "complete"}) as writer,
            patch.object(service, "import_fanqie_csv") as file_import,
        ):
            result = service.import_unified_records("fanqie", [row], batch_key="test")
        writer.assert_called_once()
        file_import.assert_not_called()
        self.assertEqual(result["task_status"], "complete")


if __name__ == "__main__":
    unittest.main()
