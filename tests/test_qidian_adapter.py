from __future__ import annotations

import unittest
from decimal import Decimal

from ingestion.adapters.qidian import adapt_row, parse_updated_at, to_unified


def row(**overrides):
    item = {
        "排名": "1",
        "书籍ID": "1051097451",
        "书名": "样例作品",
        "作者": "作者甲",
        "小标签": "玄幻·签约·热血",
        "更新时间": "2026-10-25 23:51:00",
        "最新章节": "第57章 新章",
        "总字数": "17.93万字",
        "总推荐": "698",
        "周推荐": "49",
        "本月票数": "276",
        "月票排名": "2151",
        "本周打赏人数": "0",
        "作品简介": "简介正文",
        "爬取日期": "2026-10-26",
        "详情链接": "https://www.qidian.com/book/1051097451/",
    }
    item.update(overrides)
    return item


class QidianAdapterTests(unittest.TestCase):
    def test_update_time_parses_shanghai_to_utc_and_keeps_raw_text(self):
        record = adapt_row(row())
        self.assertEqual(record.platform_updated_at_raw, "2026-10-25 23:51:00")
        self.assertEqual(record.platform_updated_at_utc.isoformat(sep=" "), "2026-10-25 15:51:00")
        self.assertEqual(record.platform_updated_at_status, "parsed")
        unified = to_unified(record)
        self.assertEqual(unified.updated_at_raw, "2026-10-25 23:51:00")
        self.assertEqual(unified.updated_at_utc.isoformat(sep=" "), "2026-10-25 15:51:00")
        self.assertEqual(unified.updated_at_status, "parsed")

    def test_update_time_statuses_distinguish_missing_and_invalid(self):
        self.assertEqual(parse_updated_at(""), (None, None, "not_provided"))
        raw, value, status = parse_updated_at("2026-02-30 12:00:00")
        self.assertEqual(raw, "2026-02-30 12:00:00")
        self.assertIsNone(value)
        self.assertEqual(status, "parse_failed")
        raw, value, status = parse_updated_at("unknown format")
        self.assertEqual(raw, "unknown format")
        self.assertIsNone(value)
        self.assertEqual(status, "parse_failed")

    def test_update_time_accepts_date_formats_and_preserves_failed_raw(self):
        raw, value, status = parse_updated_at("2026-10-26")
        self.assertEqual((raw, status), ("2026-10-26", "parsed"))
        self.assertEqual(value.isoformat(sep=" "), "2026-10-25 16:00:00")
        record = adapt_row(row(**{"更新时间": "bad date"}))
        self.assertEqual(record.platform_updated_at_raw, "bad date")
        self.assertIsNone(record.platform_updated_at_utc)
        self.assertEqual(record.platform_updated_at_status, "parse_failed")

    def test_source_reward_parse_status_is_kept_distinct_from_zero(self):
        missing = adapt_row(row(**{"本周打赏人数": "", "本周打赏人数解析状态": "not_provided"}))
        self.assertEqual(missing.metrics["weekly_reward_people"].status, "missing")
        self.assertIn("weekly_reward_people:not_provided", missing.missing_fields)
        failed = adapt_row(row(**{"本周打赏人数": "", "本周打赏人数解析状态": "parse_failed"}))
        self.assertIn("weekly_reward_people:parse_failed", failed.missing_fields)
        zero = adapt_row(row(**{"本周打赏人数": "0", "本周打赏人数解析状态": "parsed"}))
        self.assertEqual(zero.metrics["weekly_reward_people"].status, "parsed")
        self.assertEqual(zero.metrics["weekly_reward_people"].value, Decimal("0"))
        self.assertNotIn("weekly_reward_people:not_provided", zero.missing_fields)

    def test_maps_platform_metrics_without_merging_semantics(self):
        result = adapt_row(row())
        self.assertEqual(result.source_work_id, "1051097451")
        self.assertEqual(result.rank_position, 1)
        self.assertEqual(result.metrics["word_count"].value, Decimal("179300"))
        self.assertEqual(result.metrics["total_recommend"].value, Decimal("698"))
        self.assertEqual(result.metrics["weekly_recommend"].value, Decimal("49"))
        self.assertEqual(result.metrics["monthly_ticket_count"].value, Decimal("276"))
        self.assertEqual(result.metrics["monthly_ticket_rank"].value, Decimal("2151"))

    def test_failure_placeholders_are_missing_but_zero_reward_is_valid(self):
        result = adapt_row(row(作者="获取失败", **{"本周打赏人数": "0", "总字数": "获取失败"}))
        self.assertIsNone(result.author)
        self.assertEqual(result.metrics["word_count"].status, "missing")
        self.assertEqual(result.metrics["weekly_reward_people"].value, Decimal("0"))
        self.assertEqual(result.metrics["weekly_reward_people"].status, "parsed")
        self.assertIn("word_count:missing", result.missing_fields)

    def test_weekly_reward_zero_types_and_positive_values_are_preserved(self):
        key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570"
        status_key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001"
        for value in (0, 0.0, "0"):
            with self.subTest(value=value):
                record = adapt_row(row(**{key: value, status_key: "parsed"}))
                metric = record.metrics["weekly_reward_people"]
                self.assertEqual(metric.value, Decimal("0"))
                self.assertEqual(metric.status, "parsed")
                self.assertEqual(metric.raw, str(value))
                unified = to_unified(record)
                contract_metric = unified.metrics["weekly_reward_people"]
                self.assertEqual(contract_metric.numeric_value, Decimal("0"))
                self.assertEqual(contract_metric.raw_value, str(value))
                self.assertEqual(contract_metric.value_status, "parsed")
        positive = adapt_row(row(**{key: 7}))
        self.assertEqual(positive.metrics["weekly_reward_people"].value, Decimal("7"))
        self.assertEqual(positive.metrics["weekly_reward_people"].status, "parsed")

    def test_weekly_reward_missing_parse_failure_and_request_failure_are_distinct(self):
        key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570"
        status_key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001"
        for value in (None, ""):
            self.assertEqual(adapt_row(row(**{key: value})).metrics["weekly_reward_people"].status, "missing")
        absent = row()
        absent.pop(key)
        self.assertEqual(adapt_row(absent).metrics["weekly_reward_people"].status, "missing")
        invalid = adapt_row(row(**{key: "not-a-number"}))
        self.assertEqual(invalid.metrics["weekly_reward_people"].status, "parse_failed")
        source_parse_failure = adapt_row(row(**{key: "", status_key: "parse_failed"}))
        self.assertEqual(source_parse_failure.metrics["weekly_reward_people"].status, "parse_failed")
        request_failure = adapt_row(row(**{key: "\u83b7\u53d6\u5931\u8d25", status_key: "crawl_failed"}))
        self.assertEqual(request_failure.metrics["weekly_reward_people"].status, "crawl_failed")
        self.assertEqual(request_failure.record_status, "request_failed")
        self.assertIn("weekly_reward_people:request_failed", request_failure.missing_fields)

    def test_zero_value_and_missing_value_are_distinct(self):
        result = adapt_row(row(**{"总推荐": "0", "周推荐": ""}))
        self.assertEqual(result.metrics["total_recommend"].value, Decimal("0"))
        self.assertEqual(result.metrics["total_recommend"].status, "parsed")
        self.assertIsNone(result.metrics["weekly_recommend"].value)
        self.assertEqual(result.metrics["weekly_recommend"].status, "missing")

    def test_id_and_url_mismatch_invalidates_identity(self):
        result = adapt_row(row(书籍ID="123", 详情链接="https://www.qidian.com/book/456/"))
        self.assertIsNone(result.source_work_id)
        self.assertIsNone(result.canonical_url)


if __name__ == "__main__":
    unittest.main()
