from __future__ import annotations

import unittest
from decimal import Decimal

from ingestion.adapters.fanqie import adapt_row
from ingestion.normalization import normalize_source_id, parse_compact_number, split_tags


class NormalizationTests(unittest.TestCase):
    def test_chinese_units_keep_decimal_precision(self):
        self.assertEqual(parse_compact_number("76.4万次"), (Decimal("764000"), "parsed"))
        self.assertEqual(parse_compact_number("1.2亿"), (Decimal("120000000"), "parsed"))

    def test_zero_is_not_missing(self):
        self.assertEqual(parse_compact_number("0"), (Decimal("0"), "parsed"))
        self.assertEqual(parse_compact_number("暂无"), (None, "missing"))

    def test_unparseable_text_is_not_coerced_to_zero(self):
        self.assertEqual(parse_compact_number("12万次左右"), (None, "parse_failed"))

    def test_source_id_is_string_and_long_id_is_preserved(self):
        source_id = "7654593151348247614"
        self.assertEqual(normalize_source_id(source_id), source_id)
        self.assertIsNone(normalize_source_id("未知ID"))

    def test_tags_are_split_deduplicated_and_ordered(self):
        self.assertEqual(split_tags("连载中 西方奇幻 系统 连载中"), ["连载中", "西方奇幻", "系统"])

    def test_fanqie_adapter_marks_omitted_word_count_not_loaded(self):
        record = adapt_row({
            "排名": "1",
            "书籍id": "7654593151348247614",
            "书名": "样例作品",
            "作者": "样例作者",
            "连载状态": "连载中",
            "在读人数": "76.4万",
            "小标签": "西方奇幻 系统",
            "简介": "简介文本",
            "排行版更新日期": "统计时间截止至10-25 24:00",
        })
        self.assertEqual(record.reading_count_value, Decimal("764000"))
        self.assertEqual(record.word_count_status, "not_loaded")
        self.assertIn("字数(未提供)", record.missing_fields)
        self.assertEqual(record.canonical_url, "https://fanqienovel.com/page/7654593151348247614")


if __name__ == "__main__":
    unittest.main()
