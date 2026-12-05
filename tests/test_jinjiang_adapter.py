from __future__ import annotations

import unittest
from decimal import Decimal

from ingestion.adapters.jinjiang import adapt_row
from ingestion.service import import_unified_records


def sample(**overrides):
    row = {
        "source_work_id": "1234567",
        "canonical_url": "https://www.jjwxc.net/onebook.php?novelid=1234567",
        "rank_position": 1,
        "title": "Synthetic Sample",
        "author": "Synthetic Author",
        "description": "Synthetic description",
        "word_count_raw": "1.25万字",
        "serial_status_raw": "连载",
        "tags": ["都市", "破镜重圆", "都市"],
        "board_category_raw": "原创-言情-现代",
        "non_v_avg_clicks_raw": "0",
        "review_count_total_raw": "12",
        "collection_count_current_raw": "0",
        "nutrition_count_raw": "4.5万",
        "article_score_raw": "1,234,567",
        "rank_source": "explicit source position",
    }
    row.update(overrides)
    return row


class JinjiangAdapterTests(unittest.TestCase):
    def test_id_url_and_rank_are_consistent(self):
        result = adapt_row(sample())
        self.assertEqual(result.source_work_id, "1234567")
        self.assertEqual(result.canonical_url, "https://www.jjwxc.net/onebook.php?novelid=1234567")
        self.assertEqual(result.rank_position, 1)
        mismatch = adapt_row(sample(source_work_id="7654321"))
        self.assertIsNone(mismatch.source_work_id)
        self.assertIsNone(mismatch.canonical_url)

    def test_import_facade_rejects_missing_source_rank(self):
        row = {"source_work_id": "333", "canonical_url": "https://www.jjwxc.net/onebook.php?novelid=333",
               "rank_definition_code": "new_hand_01", "rank_position": None, "title": "Synthetic",
               "author": "Synthetic", "description": None, "tags": [], "word_count_raw": None}
        with self.assertRaisesRegex(ValueError, "no source-provided positions"):
            import_unified_records("jjwxc", [row], batch_key="synthetic-fixture", dry_run=True,
                                   rank_definition_code="new_hand_01")

    def test_compact_word_count_and_tag_order(self):
        result = adapt_row(sample())
        self.assertEqual(result.metrics["word_count"].value, Decimal("12500.00"))
        self.assertEqual(result.metrics["word_count"].raw, "1.25万字")
        self.assertEqual(result.tags, ["都市", "破镜重圆"])

    def test_board_category_is_not_promoted_to_content_tag(self):
        result = adapt_row(sample(tags=["都市"]))
        self.assertEqual(result.tags, ["都市"])
        self.assertNotIn("原创-言情-现代", result.tags)

    def test_jinjiang_metric_codes_keep_distinct_semantics(self):
        result = adapt_row(sample())
        self.assertEqual(set(result.metrics), {"word_count", "non_v_avg_clicks", "review_count_total",
                                               "collection_count_current", "nutrition_count", "article_score"})
        self.assertEqual(result.metrics["non_v_avg_clicks"].value, Decimal(0))
        self.assertEqual(result.metrics["non_v_avg_clicks"].status, "pending_review")
        self.assertEqual(result.metrics["nutrition_count"].value, Decimal("45000"))
        self.assertEqual(result.metrics["article_score"].value, Decimal("1234567"))

    def test_missing_and_parse_failure_remain_distinct(self):
        result = adapt_row(sample(nutrition_count_raw=None, article_score_raw="bad"))
        self.assertEqual(result.metrics["nutrition_count"].status, "missing")
        self.assertEqual(result.metrics["article_score"].status, "parse_failed")
        self.assertIn("nutrition_count:missing", result.missing_fields)
        self.assertIn("article_score:parse_failed", result.missing_fields)

    def test_parser_errors_contribute_to_partial_quality_fields(self):
        result = adapt_row(sample(parse_errors=["synthetic mismatch"]))
        self.assertIn("parse_error:synthetic mismatch", result.missing_fields)


if __name__ == "__main__":
    unittest.main()
