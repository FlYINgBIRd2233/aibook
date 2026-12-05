import json
import unittest
from unittest.mock import patch

from analysis.feature_taxonomy import (
    build_expansion_messages,
    build_recognition_messages,
    expand_with_callable,
    merge_local_ai_relations,
    make_batches,
    should_call_fallback,
    validate_recognition,
    validate_expansion,
)
from analysis import deepseek_provider


class FeatureTaxonomyExpansionTests(unittest.TestCase):
    def setUp(self):
        self.concepts = [
            {"standard_concept_id": "word-a", "standard_concept_name": "穿越者", "dimension": "主角人设",
             "definition": "来自其他时空的主角", "source_expressions": "穿越、转生", "applicability": "", "exclusion_rule": ""},
            {"standard_concept_id": "word-b", "standard_concept_name": "系统任务", "dimension": "核心设定",
             "definition": "系统发布任务并提供反馈", "source_expressions": "系统任务", "applicability": "", "exclusion_rule": ""},
        ]

    def test_batches_do_not_mix_dimensions(self):
        batches = make_batches(self.concepts, 1)
        self.assertEqual(len(batches), 2)
        self.assertTrue(all(len({c["dimension"] for c in batch}) == 1 for batch in batches))

    def test_prompt_declares_closed_standard_concept_set(self):
        joined = "\n".join(x["content"] for x in build_expansion_messages(self.concepts))
        self.assertIn("绝不新增", joined)
        self.assertIn("word-a", joined)
        self.assertIn("word-b", joined)

    def test_validation_allows_only_known_concept_ids(self):
        response = {"items": [{"standard_concept_id": "word-a", "keywords": [
            {"keyword": "穿越到异世界", "keyword_type": "contextual", "matching_rule": "结合上下文判断",
             "exclusion_rule": "引用时排除", "confidence": "medium"}]}]}
        result = validate_expansion(response, self.concepts)
        self.assertEqual(result[0]["standard_concept_name"], "穿越者")
        self.assertEqual(result[0]["source_type"], "ai_expansion")
        self.assertEqual(result[0]["review_status"], "pending")
        response["items"][0]["standard_concept_id"] = "invented"
        with self.assertRaises(ValueError):
            validate_expansion(response, self.concepts)

    def test_extra_fields_and_duplicate_ids_are_rejected(self):
        with self.assertRaises(ValueError):
            validate_expansion({"items": [], "new_concepts": ["x"]}, self.concepts)
        with self.assertRaises(ValueError):
            validate_expansion({"items": [
                {"standard_concept_id": "word-a", "keywords": []},
                {"standard_concept_id": "word-a", "keywords": []}]}, self.concepts)
        over_limit = [{"keyword": f"表达{i}", "keyword_type": "variant", "matching_rule": "上下文判断",
                       "exclusion_rule": "", "confidence": "medium"} for i in range(4)]
        with self.assertRaises(ValueError):
            validate_expansion({"items": [{"standard_concept_id": "word-a", "keywords": over_limit}]}, self.concepts)

    def test_callable_runner_caches_validated_batch(self):
        calls = []
        cache = {}
        def mock(messages):
            calls.append(messages)
            allowed = json.loads(messages[-1]["content"].split("\n", 1)[1])["allowed_concepts"]
            return json.dumps({"items": [{"standard_concept_id": c["standard_concept_id"], "keywords": []}
                for c in allowed]}, ensure_ascii=False)
        first = expand_with_callable(self.concepts, mock, cache=cache)
        second = expand_with_callable(self.concepts, mock, cache=cache)
        self.assertEqual(first, [])
        self.assertEqual(second, [])
        self.assertEqual(len(calls), 2)

    def test_provider_json_call_is_mocked_and_reports_usage(self):
        class FakeResponse:
            def __enter__(self): return self
            def __exit__(self, *args): return False
            def read(self):
                return json.dumps({"model": "mock-model", "choices": [{"message": {"content": '{"items": []}'}}],
                    "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}}).encode()
        with patch.object(deepseek_provider, "configuration", return_value={
            "base_url": "https://mock.invalid", "api_key": "test-only", "model": "mock-model"}):
            result = deepseek_provider.complete_json([{"role": "user", "content": "{}"}], opener=lambda *a, **k: FakeResponse())
        self.assertEqual(result["text"], '{"items": []}')
        self.assertEqual(result["usage"]["total_tokens"], 18)

    def test_recognition_requires_exact_source_evidence_and_fixed_taxonomy(self):
        concept = self.concepts[0]
        description = "主角醒来后发现自己穿越到了异世界。"
        message = build_recognition_messages(description, [concept])
        self.assertIn("standard_concept_id", message[-1]["content"])
        evidence = "穿越到了异世界"
        start = description.index(evidence)
        match = {"standard_concept_id": "word-a", "standard_concept_name": "穿越者", "dimension": "主角人设",
            "evidence_text": evidence, "evidence_start": start, "evidence_end": start + len(evidence),
            "matching_method": "ai_semantic", "confidence": 0.94, "explanation": "简介明确陈述穿越事实"}
        self.assertEqual(len(validate_recognition({"matches": [match]}, description, [concept])), 1)
        match["standard_concept_name"] = "新分类"
        with self.assertRaises(ValueError):
            validate_recognition({"matches": [match]}, description, [concept])

    def test_local_and_ai_sources_merge_as_one_coverage_relation(self):
        local = [{"work_id": "w1", "standard_concept_id": "word-a", "evidence_text": "穿越", "review_status": "pending"}]
        ai = [{"work_id": "w1", "standard_concept_id": "word-a", "evidence_text": "穿越到了异世界", "review_status": "pending"}]
        merged = merge_local_ai_relations(local, ai)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0]["source_types"], ["local_dictionary", "ai"])
        self.assertEqual(len(merged[0]["evidence_records"]), 2)

    def test_fallback_gate_does_not_call_on_zero_match_alone_or_repeat_old_input(self):
        candidates = [{"standard_concept_id": "word-a"}]
        self.assertFalse(should_call_fallback(description="有简介", local_matches=[], candidate_concepts=[]))
        self.assertFalse(should_call_fallback(description="有简介", local_matches=[], candidate_concepts=candidates,
            previously_processed=True, input_changed=False))
        self.assertTrue(should_call_fallback(description="有简介", local_matches=[], candidate_concepts=candidates))


if __name__ == "__main__":
    unittest.main()
