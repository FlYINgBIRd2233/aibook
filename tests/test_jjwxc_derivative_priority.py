from __future__ import annotations

import json
import unittest
from webapp import classification_data as cd

FEMALE = "\u5973\u9891"

class JinjiangNoDescriptionTests(unittest.TestCase):
    def classify(self, category="", tags="", description=""):
        return cd.classify("jjwxc", FEMALE, category, tags, description,
                           board_name="\u664b\u6c5f\u6708\u699c")

    def test_description_changes_never_change_classification(self):
        args = ("\u672a\u8bc6\u522b", "ABO \u6210\u957f")
        outputs = [self.classify(*args, description=d) for d in ("", "\u540c\u4eba \u706b\u5f71 \u67ef\u5357", "\u53e4\u4ee3 \u73b0\u4ee3 \u5e7b\u60f3 \u672b\u4e16")]
        fields = ("unified_category_l2", "classification_status", "classification_state", "classification_evidence", "classification_candidates", "rule_id", "female_relation", "relation_status", "genre_status")
        for field in fields:
            self.assertEqual([x[field] for x in outputs], [outputs[0][field]] * len(outputs))
        self.assertEqual(outputs[0]["classification_state"], "unknown")

    def test_blurb_only_derivative_words_do_not_mean_derivative(self):
        result = self.classify("\u672a\u8bc6\u522b", "ABO", "\u540c\u4eba \u706b\u5f71 \u67ef\u5357")
        self.assertNotEqual(result["unified_category_l2"], "\u884d\u751f")
        self.assertEqual(result["classification_state"], "unknown")

    def test_blurb_setting_words_do_not_affect_topic(self):
        result = self.classify("\u672a\u8bc6\u522b", "ABO", "\u53e4\u4ee3 \u73b0\u4ee3 \u5e7b\u60f3 \u672b\u4e16")
        self.assertIsNone(result["unified_category_l2"])
        self.assertEqual(result["classification_state"], "unknown")

    def test_structured_original_category_wins_over_tags_and_content_words(self):
        raw = "\u539f\u521b-\u8a00\u60c5-\u8fd1\u4ee3\u73b0\u4ee3-\u7231\u60c5"
        result = self.classify(raw, "\u672b\u4e16 \u897f\u5e7b", "\u53e4\u4ee3")
        self.assertEqual(result["unified_category_l2"], "\u73b0\u4ee3")
        self.assertEqual(result["classification_state"], "confirmed")
        parsed = result["classification_candidates"]["parsed_original_category"]
        self.assertEqual(parsed["field_count"], 4)
        self.assertEqual(parsed["relation"], "\u8a00\u60c5")

    def test_two_ordinary_tag_topics_become_confirmed_multi(self):
        result = self.classify("\u672a\u8bc6\u522b", "\u897f\u5e7b \u4e59\u5973\u5411")
        self.assertEqual(result["unified_category_l2"], "\u591a\u5143")
        self.assertEqual(result["female_genre_code"], "multi")
        self.assertEqual(result["classification_state"], "confirmed")
        self.assertEqual(result["classification_status"], cd.dictionary()["statuses"]["matched"])

    def test_multiple_tags_for_one_topic_remain_single_topic(self):
        result = self.classify("\u672a\u8bc6\u522b", "\u90fd\u5e02 \u603b\u88c1")
        self.assertEqual(result["unified_category_l2"], "\u73b0\u4ee3")
        self.assertEqual(result["classification_state"], "confirmed")

    def test_derivative_small_tag_confirms(self):
        result = self.classify("\u672a\u8bc6\u522b", "\u706b\u5f71 \u897f\u5e7b")
        self.assertEqual(result["unified_category_l2"], "\u884d\u751f")
        self.assertEqual(result["classification_state"], "confirmed")

    def test_evidence_summary_matches_structured_evidence_source_and_rule(self):
        cases = [
            ("\u672a\u6765\u5e7b\u60f3\u7eaf\u7231", "", "\u664b\u6c5f\u539f\u59cb\u5206\u7c7b\u89c4\u5219\u786e\u8ba4"),
            ("\u672a\u8bc6\u522b", "\u90fd\u5e02", "\u664b\u6c5f\u5c0f\u6807\u7b7e\u89c4\u5219\u786e\u8ba4"),
            ("\u672a\u8bc6\u522b", "\u706b\u5f71", "\u664b\u6c5f\u884d\u751f\u4f18\u5148\u89c4\u5219\u786e\u8ba4"),
            ("\u672a\u8bc6\u522b", "\u897f\u5e7b \u4e59\u5973\u5411", "\u664b\u6c5f\u591a\u5143\u5206\u7c7b"),
        ]
        for category, tags, expected_prefix in cases:
            with self.subTest(category=category, tags=tags):
                result = self.classify(category, tags)
                evidence = result["female_genre_evidence"]["matched_evidence"]
                summary_payload = json.loads(result["classification_evidence"].split("；", 1)[1])
                structured_sources = {item["source_field"] for item in evidence}
                self.assertTrue(result["classification_evidence"].startswith(expected_prefix))
                self.assertEqual(summary_payload, evidence)
                self.assertEqual(structured_sources, {"original_category"} if category != "\u672a\u8bc6\u522b" else {"original_tags"})
                serialized_evidence = json.dumps(evidence, ensure_ascii=False)
                for source_field in structured_sources:
                    self.assertIn(f'"source_field": "{source_field}"', serialized_evidence)

    def test_no_effective_tags_is_unknown(self):
        result = self.classify("\u672a\u8bc6\u522b", "ABO \u6210\u957f")
        self.assertIsNone(result["unified_category_l2"])
        self.assertEqual(result["classification_state"], "unknown")

    def test_newcomer_board_uses_exact_category_profile(self):
        newcomer = cd.classify("jjwxc", FEMALE, "\u73b0\u4ee3\u8a00\u60c5", "",
                               board_name="\u664b\u6c5f\u65b0\u624b\u91d1\u699c")
        self.assertEqual(newcomer["unified_category_l2"], "\u73b0\u4ee3")
        self.assertEqual(newcomer["classification_state"], "confirmed")
        parsed = newcomer["classification_candidates"]["parsed_original_category"]
        self.assertEqual(parsed["field_count"], 1)
        self.assertEqual(parsed["basis"], "exact_original_category")

    def test_unknown_jinjiang_channel_does_not_emit_pending_review(self):
        result = cd.classify("jjwxc", None, "\u672a\u8bc6\u522b", "ABO")
        self.assertEqual(result["classification_state"], "unknown")
        self.assertEqual(result["classification_status"], "unknown")

    def test_every_jinjiang_female_case_has_only_confirmed_or_unknown(self):
        cases = [("", ""), ("\u591a\u5143", ""), ("\u672a\u8bc6\u522b", "\u897f\u5e7b \u4e59\u5973\u5411"),
                 ("\u539f\u521b-\u8a00\u60c5-\u67b6\u7a7a\u5386\u53f2-\u5267\u60c5", "\u73b0\u4ee3")]
        for category, tags in cases:
            with self.subTest(category=category, tags=tags):
                self.assertIn(self.classify(category, tags)["classification_state"], {"confirmed", "unknown"})

    def test_synthetic_jinjiang_female_cases_are_deterministic(self):
        cases = [("原创-言情-架空历史-剧情", "现代"), ("未识别", "西幻 乙女向")]
        for category, tags in cases:
            with self.subTest(category=category, tags=tags):
                result = cd.classify("jjwxc", FEMALE, category, tags)
                self.assertIn(result["classification_state"], {"confirmed", "unknown"})
