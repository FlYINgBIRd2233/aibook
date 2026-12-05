from __future__ import annotations

import unittest

from ingestion.adapters.fanqie_detail import parse_fanqie_detail_html
from ingestion.detail_service import _quality_for_detail, _result_fingerprint
from ingestion.service import aggregate_quality, classify_task_status


WORK_ID = "7077516958534470656"


class FanqieDetailParserTests(unittest.TestCase):
    def test_parses_matching_detail_id_and_word_count(self):
        html = f'<script>window.__INITIAL_STATE__={{"page":{{"bookId":"{WORK_ID}","bookName":"凡骨","wordNumber":8323357}}}}</script>'
        parsed = parse_fanqie_detail_html(html, WORK_ID)
        self.assertEqual(parsed.status, "success")
        self.assertEqual(parsed.title, "凡骨")
        self.assertEqual(parsed.word_count_raw, "8323357")
        self.assertEqual(parsed.word_count_value, 8323357)

    def test_missing_field_is_not_zero(self):
        html = f'<script>{{"page":{{"bookId":"{WORK_ID}","bookName":"凡骨","wordNumber":null}}}}</script>'
        parsed = parse_fanqie_detail_html(html, WORK_ID)
        self.assertEqual(parsed.status, "field_missing")
        self.assertIsNone(parsed.word_count_value)

    def test_invalid_values_are_parse_failures(self):
        for value in ("\"未知\"", "0", "-2", "1.5"):
            with self.subTest(value=value):
                html = f'<script>{{"page":{{"bookId":"{WORK_ID}","wordNumber":{value}}}}}</script>'
                parsed = parse_fanqie_detail_html(html, WORK_ID)
                self.assertEqual(parsed.status, "parse_failed")
                self.assertIsNone(parsed.word_count_value)

    def test_identity_mismatch_and_http_failure_are_distinct(self):
        mismatch = parse_fanqie_detail_html(
            '<script>{"page":{"bookId":"111","wordNumber":42}}</script>', WORK_ID
        )
        response = parse_fanqie_detail_html("", WORK_ID, http_status=503)
        self.assertEqual(mismatch.status, "parse_failed")
        self.assertEqual(response.status, "request_failed")

    def test_execution_quality_and_retry_idempotency_are_separate(self):
        self.assertEqual(classify_task_status(30, 0), "complete")
        self.assertEqual(classify_task_status(29, 1), "partial")
        self.assertEqual(classify_task_status(0, 30), "failed")
        self.assertEqual(aggregate_quality(30, 0, 0), "partial")
        self.assertEqual(aggregate_quality(0, 3, 27), "pending_review")
        self.assertEqual(aggregate_quality(0, 0, 30), "complete")
        self.assertEqual(aggregate_quality(0, 0, 0), "unknown")
        self.assertEqual(_quality_for_detail("success", [], True), "pending_review")
        self.assertEqual(_quality_for_detail("field_missing", [], False), "partial")
        self.assertEqual(_quality_for_detail("request_failed", [], False), "unknown")
        success = [{"source_work_id": WORK_ID, "request_status": "success",
                    "http_status": 200, "word_count_raw": "8323357",
                    "word_count_value": 8323357, "fetched_at_utc": "2026-10-27 00:00:00"}]
        duplicate = [{**success[0], "fetched_at_utc": "2026-10-28 00:00:00"}]
        self.assertEqual(_result_fingerprint(success), _result_fingerprint(duplicate))
        failed = [{**success[0], "request_status": "field_missing", "word_count_raw": None,
                   "word_count_value": None}]
        later_retry = [{**failed[0], "fetched_at_utc": "2026-10-28 00:00:00"}]
        self.assertNotEqual(_result_fingerprint(failed), _result_fingerprint(later_retry))


if __name__ == "__main__":
    unittest.main()
