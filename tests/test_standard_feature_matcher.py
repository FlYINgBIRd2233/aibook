import csv
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
import pytest

from analysis import standard_feature_matcher as matcher


class StandardFeatureMatcherTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.source_a = "a.docx"
        self.source_b = "b.docx"
        self.source_c = "c.docx"
        self.concepts = [
            {"standard_concept_id": "word_a", "source_file": self.source_a, "document_scope": "male urban",
             "dimension": "核心设定", "subcategory": "test", "standard_concept_name": "系统/任务面板",
             "original_keywords": "面板、系统", "related_expressions_not_to_merge": "无", "applicability_rule": "male"},
            {"standard_concept_id": "word_b", "source_file": self.source_b, "document_scope": "male fantasy",
             "dimension": "核心设定", "subcategory": "test", "standard_concept_name": "系统/任务面板",
             "original_keywords": "金手指", "related_expressions_not_to_merge": "无", "applicability_rule": "male"},
            {"standard_concept_id": "word_c", "source_file": self.source_c, "document_scope": "male urban subdictionary",
             "dimension": "核心设定", "subcategory": "test", "standard_concept_name": "系统/任务面板",
             "original_keywords": "面板", "related_expressions_not_to_merge": "无", "applicability_rule": "male"},
        ]
        self.dictionary = {"concepts": self.concepts,
            "by_id": {x["standard_concept_id"]: x for x in self.concepts},
            "by_dictionary": {self.source_a: [self.concepts[0]], self.source_b: [self.concepts[1]], self.source_c: [self.concepts[2]]},
            "by_keyword": {}}
        self.scope_path = self.root / "scope.csv"
        with self.scope_path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["source_file", "channel", "unified_genre",
                "original_category_aliases", "mapping_status", "mapping_basis"])
            writer.writeheader()
            writer.writerows([
                {"source_file": self.source_a, "channel": "male", "unified_genre": "都市",
                 "original_category_aliases": "都市|都市高武", "mapping_status": "confirmed", "mapping_basis": "fixture"},
                {"source_file": self.source_b, "channel": "male", "unified_genre": "玄幻奇幻",
                 "original_category_aliases": "玄幻|奇幻", "mapping_status": "confirmed", "mapping_basis": "fixture"},
                {"source_file": self.source_c, "channel": "male", "unified_genre": "都市",
                 "original_category_aliases": "都市|都市高武", "mapping_status": "confirmed", "mapping_basis": "fixture subdictionary"},
            ])

    def tearDown(self):
        self.tmp.cleanup()

    def test_dictionary_validation_unique_and_preserves_duplicate_names(self):
        result = matcher.validate_standard_dictionary(self.concepts)
        self.assertEqual(result["concept_count"], 3)
        self.assertNotEqual(self.concepts[0]["standard_concept_id"], self.concepts[1]["standard_concept_id"])
        self.assertEqual(self.concepts[0]["standard_concept_name"], self.concepts[1]["standard_concept_name"])
        with self.assertRaises(ValueError):
            matcher.validate_standard_dictionary([self.concepts[0], dict(self.concepts[0])])

    def test_dictionary_fixture_loads_once_and_indexes_sources(self):
        # Exercise CSV parsing/cache/index behavior with a synthetic fixture.
        path = self.root / "synthetic_dictionary_fixture.csv"
        with path.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=sorted(matcher.REQUIRED_FIELDS))
            writer.writeheader()
            writer.writerows(self.concepts)
        first = matcher.load_standard_dictionary(path)
        second = matcher.load_standard_dictionary(path)
        self.assertIs(first, second)
        self.assertEqual(first["validation"]["concept_count"], 3)
        self.assertEqual(first["validation"]["unique_id_count"], 3)
        self.assertEqual(first["validation"]["source_dictionary_count"], 3)
        self.assertEqual(len(first["by_keyword"]["面板"]), 2)

    @pytest.mark.local_snapshot
    def test_external_test_snapshot_has_expected_retained_taxonomy_counts(self):
        snapshot_value = os.environ.get("NOVELSCOPE_TEST_DB_SNAPSHOT")
        if not snapshot_value:
            self.skipTest("set NOVELSCOPE_TEST_DB_SNAPSHOT to an external test snapshot")
        snapshot = Path(snapshot_value).expanduser().resolve()
        project_root = Path(__file__).resolve().parents[1]
        try:
            snapshot.relative_to(project_root)
        except ValueError:
            pass
        else:
            self.fail("test snapshot must be outside the project tree")
        if not snapshot.is_file():
            self.skipTest("external taxonomy test snapshot is unavailable")
        source = sqlite3.connect(f"file:{snapshot.as_posix()}?mode=ro", uri=True)
        try:
            self.assertEqual(source.execute("SELECT COUNT(*) FROM standard_feature_concepts").fetchone()[0], 522)
            self.assertEqual(source.execute("SELECT COUNT(DISTINCT source_dictionary) FROM standard_feature_concepts").fetchone()[0], 9)
        finally:
            source.close()

    def test_scope_requires_existing_conditions_and_keeps_dictionary_separate(self):
        scope = matcher.get_dictionary_by_scope(channel="male", genre="都市",
            original_category="城市 / 都市高武", scope_map_path=self.scope_path)
        self.assertEqual(set(scope["source_dictionaries"]), {self.source_a, self.source_c})
        unresolved = matcher.get_dictionary_by_scope(channel="male", genre="科幻",
            original_category="科幻", scope_map_path=self.scope_path)
        self.assertEqual(unresolved["status"], "needs_confirmation")

    def test_matching_has_exact_unicode_evidence_context_and_deduplicates_relation(self):
        result = matcher.match_description(work_pk=5,
            description="主角获得了面板。随后面板再次出现。", channel="male", genre="都市",
            original_category="都市", scope_map_path=self.scope_path, dictionary=self.dictionary,
            work_title="测试作品")
        self.assertEqual(result["status"], "matched")
        self.assertEqual(len(result["matches"]), 2)
        self.assertEqual({x["standard_concept_id"] for x in result["matches"]}, {"word_a", "word_c"})
        for match in result["matches"]:
          self.assertEqual(len(match["evidence_records"]), 2)
          for row in match["evidence_records"]:
            source = "主角获得了面板。随后面板再次出现。"
            self.assertEqual(source[row["evidence_start"]:row["evidence_end"]], row["evidence_text"])
        # Common generic terms can be found, but are explicitly not treated as semantically confirmed.
        low = matcher.match_description(work_pk=6, description="这里出现系统一词。", channel="male", genre="都市",
            original_category="都市", scope_map_path=self.scope_path, dictionary=self.dictionary)
        self.assertEqual(low["matches"][0]["match_status"], "pending_review")

    def test_negation_and_unknown_scope_do_not_become_confirmed(self):
        result = matcher.match_description(work_pk=7, description="主角并没有获得面板。", channel="male",
            genre="都市", original_category="都市", scope_map_path=self.scope_path, dictionary=self.dictionary)
        self.assertEqual(result["matches"][0]["match_status"], "pending_review")
        unresolved = matcher.match_description(work_pk=8, description="主角很强。", channel="male",
            genre="科幻", original_category="科幻", scope_map_path=self.scope_path, dictionary=self.dictionary)
        self.assertEqual(unresolved["status"], "needs_confirmation")
        self.assertEqual(unresolved["matches"], [])

    def test_word_related_not_to_merge_is_not_a_match_term_and_contextual_expansion_is_review_only(self):
        unrelated = matcher.match_description(work_pk=71, description="简介提到金手指。", channel="male",
            genre="都市", original_category="都市", scope_map_path=self.scope_path, dictionary=self.dictionary)
        self.assertEqual(unrelated["status"], "unmatched")
        approved = self.root / "approved_context.csv"
        with approved.open("w", encoding="utf-8", newline="") as f:
            fields = ["standard_concept_id", "keyword", "keyword_type", "matching_rule", "exclusion_rule", "review_status"]
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerow({"standard_concept_id": "word_a", "keyword": "隐藏界面", "keyword_type": "contextual",
                "matching_rule": "仅当文本明确描述主角获得超常界面时适用", "exclusion_rule": "游戏软件界面", "review_status": "approved"})
        contextual = matcher.match_description(work_pk=72, description="主角获得隐藏界面。", channel="male",
            genre="都市", original_category="都市", scope_map_path=self.scope_path,
            dictionary=self.dictionary, approved_expansions_path=approved)
        self.assertEqual(contextual["matches"][0]["match_status"], "pending_review")
        self.assertEqual(contextual["matches"][0]["keyword_type"], "contextual")

    def test_only_explicit_approved_expansions_load(self):
        approved_rows = self.root / "candidate_expansions.csv"
        with approved_rows.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["standard_concept_id", "keyword", "keyword_type", "matching_rule", "exclusion_rule", "review_status"])
            writer.writeheader()
            writer.writerows([
                {"standard_concept_id": "word_a", "keyword": "模拟词", "keyword_type": "direct", "review_status": "mock"},
                {"standard_concept_id": "word_a", "keyword": "待审词", "keyword_type": "direct", "review_status": "pending"},
                {"standard_concept_id": "word_a", "keyword": "已审词", "keyword_type": "direct", "review_status": "approved"},
            ])
        rows = matcher.load_approved_expansions(approved_rows, dictionary=self.dictionary)
        self.assertEqual([x["keyword"] for x in rows], ["已审词"])
        mock_preview = self.root / "KEYWORD_EXPANSION_PREVIEW_FINAL.csv"
        with mock_preview.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["standard_concept_id", "keyword", "keyword_type", "review_status"])
            writer.writeheader()
            writer.writerow({"standard_concept_id": "word_a", "keyword": "演示词", "keyword_type": "direct", "review_status": "approved"})
        self.assertEqual(matcher.load_approved_expansions(mock_preview, dictionary=self.dictionary), [])

    def test_fallback_is_interface_only_and_zero_match_does_not_trigger(self):
        result = matcher.match_description(work_pk=9, description="一段无相关命中内容。", channel="male",
            genre="都市", original_category="都市", scope_map_path=self.scope_path, dictionary=self.dictionary)
        self.assertEqual(result["status"], "unmatched")
        self.assertFalse(result["fallback"]["eligible"])
        self.assertFalse(result["fallback"]["api_called"])
        self.assertEqual(result["fallback"]["candidate_concepts"], [])
        candidate = {"standard_concept_id": "word_a", "standard_concept_name": "系统/任务面板", "dimension": "核心设定"}
        repeated = matcher.make_fallback_candidate(work_pk="9", description="文本", candidate_concepts=[candidate],
            dictionary_id="a.docx", reason="test", previously_processed=True, input_changed=False)
        self.assertFalse(repeated["eligible"])
        self.assertFalse(repeated["api_called"])


if __name__ == "__main__":
    unittest.main()
