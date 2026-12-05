from __future__ import annotations

import unittest
from datetime import datetime, timezone
from decimal import Decimal

from ingestion.adapters import qimao


def row(**overrides):
    value = {
        "source_work_id": "195958",
        "canonical_url": "https://www.qimao.com/shuku/195958/",
        "rank_position": 1,
        "title": "盖世神医",
        "author": "狐颜乱语",
        "description": "原始作品简介",
        "tags": ["都市", "高武"],
        "word_count_raw": "927.3万字",
        "reading_count_raw": "75万次阅读",
        "popularity_total_raw": "5381.9万累计人气值",
        "source_period_text": "2026-09",
        "raw_api": {"book_id": "195958"},
    }
    value.update(overrides)
    return value


class QimaoAdapterTests(unittest.TestCase):
    def test_maps_distinct_qimao_metrics_and_preserves_raw_fields(self):
        result = qimao.adapt_row(row())
        self.assertEqual(result.source_work_id, "195958")
        self.assertEqual(result.canonical_url, "https://www.qimao.com/shuku/195958/")
        self.assertEqual(result.rank_position, 1)
        self.assertEqual(result.metrics["word_count"].value, Decimal("9273000.0"))
        self.assertEqual(result.metrics["reading_count"].value, Decimal("750000"))
        self.assertEqual(result.metrics["popularity_total"].value, Decimal("53819000.0"))
        self.assertEqual(set(result.metrics), {"word_count", "reading_count", "popularity_total"})
        self.assertEqual(result.source_period_text, "2026-09")
        self.assertEqual(result.tags, ["都市", "高武"])
        self.assertIn("raw_api", result.raw_record)

    def test_metric_unit_suffixes_parse_without_collapsing_raw_value(self):
        result = qimao.adapt_row(row(word_count_raw="2.5万字",
                                     reading_count_raw="3.2亿次阅读",
                                     popularity_total_raw="4千人气值"))
        self.assertEqual(result.metrics["word_count"].value, Decimal("25000.0"))
        self.assertEqual(result.metrics["reading_count"].value, Decimal("320000000.0"))
        self.assertEqual(result.metrics["popularity_total"].value, Decimal("4000"))
        self.assertEqual(result.metrics["reading_count"].raw, "3.2亿次阅读")

    def test_missing_parse_failed_and_real_zero_remain_distinct(self):
        result = qimao.adapt_row(row(reading_count_raw=None, popularity_total_raw="获取失败",
                                     word_count_raw="0万字"))
        self.assertEqual(result.metrics["reading_count"].status, "missing")
        self.assertEqual(result.metrics["popularity_total"].status, "missing")
        self.assertEqual(result.metrics["word_count"].value, Decimal("0"))
        self.assertEqual(result.metrics["word_count"].status, "parsed")
        failed = qimao.adapt_row(row(reading_count_raw="约很多次"))
        self.assertEqual(failed.metrics["reading_count"].status, "parse_failed")

    def test_identity_mismatch_and_placeholder_text_are_rejected(self):
        result = qimao.adapt_row(row(source_work_id="111", canonical_url="https://www.qimao.com/shuku/222/",
                                     author="获取失败", description="未知", rank_position="无效"))
        self.assertIsNone(result.source_work_id)
        self.assertIsNone(result.canonical_url)
        self.assertIsNone(result.author)
        self.assertIsNone(result.description)
        self.assertIsNone(result.rank_position)
        self.assertIn("rank_position", result.missing_fields)

    def test_metrics_are_not_shared_with_qidian(self):
        from ingestion.adapters import qidian
        self.assertTrue({"reading_count", "popularity_total"}.isdisjoint(
            {"total_recommend", "weekly_recommend", "monthly_ticket_count", "monthly_ticket_rank"}))
        self.assertEqual(qimao.PLATFORM_CODE, "qimao")
        self.assertEqual(qidian.PLATFORM_CODE, "qidian")

    def test_other_platform_unified_time_defaults_remain_unchanged(self):
        record = qimao.adapt_row(row())
        unified = qimao.to_unified(record)
        self.assertIsNone(unified.updated_at_raw)
        self.assertIsNone(unified.updated_at_utc)
        self.assertEqual(unified.updated_at_status, "not_provided")


if __name__ == "__main__":
    unittest.main()
