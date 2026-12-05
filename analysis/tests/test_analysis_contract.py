from datetime import datetime
from decimal import Decimal
import unittest

from analysis.adapters import file_mapping_to_analysis, unified_many_to_analysis, unified_to_analysis
from analysis.contracts import AnalysisSource
from analysis.quality import check_quality
from ingestion.contracts import MetricValue, UnifiedRecord


def sample(platform="fanqie", *, title="同名作品", work_id="123", metrics=None, tags=("原标签",), rank="top"):
    return UnifiedRecord(platform, work_id, title, "作者", "url", "简介", "0", Decimal("0"),
        "连载", None, None, tuple(tags), rank, 1,
        metrics or {"native_metric": MetricValue("native_metric", "0", Decimal("0"), "parsed")},
        "2026-01-01", datetime(2026, 1, 1), {"original": "kept"}, "success", ())


class AnalysisContractTests(unittest.TestCase):
    def test_four_platform_contract_samples(self):
        for platform in ("fanqie", "qidian", "qimao", "jjwxc"):
            with self.subTest(platform=platform):
                record = unified_to_analysis(sample(platform))
                self.assertEqual((record.platform, record.platform_work_id), (platform, "123"))
                self.assertEqual(record.word_count_value, Decimal("0"))

    def test_missing_and_real_zero_are_distinct(self):
        record = unified_to_analysis(sample(metrics={
            "missing": MetricValue("missing", None, None, "missing"),
            "zero": MetricValue("zero", "0", Decimal(0), "parsed")}))
        self.assertIsNone(record.metrics[0].numeric_value)
        self.assertEqual(record.metrics[0].value_status, "missing")
        self.assertEqual(record.metrics[1].numeric_value, Decimal(0))

    def test_parse_failure_and_raw_value_preserved(self):
        record = unified_to_analysis(sample(metrics={"score": MetricValue("score", "很多", None, "parse_failed")}))
        self.assertEqual(record.metrics[0].raw_value, "很多")
        self.assertEqual(record.metrics[0].value_status, "parse_failed")

    def test_raw_tags_and_native_metric_identity_preserved(self):
        record = unified_to_analysis(sample(metrics={"jjwxc_article_score": MetricValue("jjwxc_article_score", "7", Decimal(7), "parsed")}))
        self.assertEqual(record.raw_tags, ("原标签",))
        self.assertEqual(record.metrics[0].metric_code, "jjwxc_article_score")
        self.assertEqual(record.metrics[0].comparability_group, "fanqie.jjwxc_article_score")

    def test_multiple_rank_entries_can_coexist(self):
        mapped = file_mapping_to_analysis({"platform": "fanqie", "platform_work_id": "123",
            "ranks": [
                __import__("analysis.contracts", fromlist=["AnalysisRank"]).AnalysisRank("a", rank_position=1),
                __import__("analysis.contracts", fromlist=["AnalysisRank"]).AnalysisRank("b", rank_position=2)]},
            source=AnalysisSource("csv"))
        self.assertEqual([rank.rank_code for rank in mapped.ranks], ["a", "b"])

    def test_same_title_across_platforms_has_distinct_identity(self):
        left, right = unified_to_analysis(sample("fanqie")), unified_to_analysis(sample("qidian"))
        self.assertEqual(left.title, right.title)
        self.assertNotEqual(left.identity, right.identity)

    def test_file_source_row_is_retained(self):
        record = file_mapping_to_analysis({"platform": "qimao", "platform_work_id": "9"},
            source=AnalysisSource("excel", "books.xlsx", "榜单", 18, "batch-1"))
        self.assertEqual((record.source_kind, record.source_file, record.source_sheet,
                          record.source_row, record.source_batch_id),
                         ("excel", "books.xlsx", "榜单", 18, "batch-1"))

    def test_batch_isolates_bad_item(self):
        result = unified_many_to_analysis([sample(), object(), sample("qidian")])
        self.assertEqual(len(result.records), 2)
        self.assertEqual(len(result.errors), 1)
        self.assertEqual(result.errors[0].index, 2)

    def test_quality_result(self):
        rec = unified_to_analysis(sample(work_id=None))
        quality = check_quality(rec)
        self.assertIn("platform_work_id", quality.missing_fields)
        self.assertEqual(quality.record_status, "invalid")


if __name__ == "__main__":
    unittest.main()
