from __future__ import annotations

import unittest
from datetime import datetime, timezone

from ingestion.adapters import qimao
from pachong import qimao_latest as crawler


class QimaoPeriodContractTests(unittest.TestCase):
    def test_month_code_uses_shanghai_month(self):
        # UTC 2026-10-31 16:30 is already November 1 in Shanghai.
        now = datetime(2026, 10, 31, 16, 30, tzinfo=timezone.utc)
        self.assertEqual(crawler._get_date_code(now), "202611")

    def test_api_period_mismatch_stops_before_import_rows_are_built(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"data": {"page_data": {"data_month": "2026-10"}, "table_data": []}}

        class Session:
            def get(self, *args, **kwargs):
                return Response()

        rows = crawler.crawl_qimao(limit=1, delay_seconds=0, session=Session(),
                                   now=datetime(2026, 11, 1, tzinfo=timezone.utc))
        self.assertEqual(rows, [])

    def test_monthly_api_request_parameters_and_returned_period(self):
        class Response:
            def raise_for_status(self):
                return None

            def json(self):
                return {"data": {"page_data": {"data_month": "2026-10", "page_size": 20},
                                 "table_data": [{"book_id": "1"}]}}

        class Session:
            def __init__(self):
                self.call = None

            def get(self, url, *, params, timeout):
                self.call = (url, params, timeout)
                return Response()

        session = Session()
        data = crawler.fetch_rank_page(session, date_code="202611", page=1)
        url, params, _ = session.call
        self.assertEqual(url, crawler.API_URL)
        self.assertEqual(params, {
            "is_girl": 1, "rank_type": 2, "date_type": 2, "date": "202611", "page": 1,
        })
        self.assertEqual(data["page_data"]["data_month"], "2026-10")

    def test_native_metrics_are_distinct_in_unified_record(self):
        record = qimao.adapt_row({
            "source_work_id": "123", "canonical_url": "https://www.qimao.com/shuku/123/",
            "rank_position": 1, "title": "sample", "word_count_raw": "1200",
            "reading_count_raw": "4.2", "popularity_total_raw": "9.1",
        })
        unified = qimao.to_unified(record)
        self.assertEqual(set(unified.metrics), {"word_count", "reading_count", "popularity_total"})
        self.assertEqual(unified.metrics["reading_count"].raw_value, "4.2")


if __name__ == "__main__":
    unittest.main()
