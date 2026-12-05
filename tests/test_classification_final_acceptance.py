from __future__ import annotations

import json
import unittest

from webapp import classification_data as cd


def u(codepoints: str) -> str:
    return "".join(chr(int(part, 16)) for part in codepoints.split())


class ClassificationFinalAcceptanceTests(unittest.TestCase):
    def test_tomato_mapping_is_channel_specific(self):
        raw = u("79d1 5e7b 672b 4e16")
        female = cd.classify("fanqie", u("5973 9891"), raw)
        male = cd.classify("fanqie", u("7537 9891"), raw)
        self.assertEqual(female["unified_category_l2"], u("5e7b 60f3"))
        self.assertEqual(female["classification_state"], "confirmed")
        self.assertEqual(male["unified_category_l1"], u("79d1 5e7b"))
        self.assertIsNone(male["unified_category_l2"])
        self.assertEqual(male["classification_state"], "confirmed")
        rules = cd.dictionary()
        self.assertIn(raw, rules["male"][u("79d1 5e7b")]["fanqie"])
        self.assertIn(raw, rules["female"]["story_source_categories"][u("5e7b 60f3")]["fanqie"])
        self.assertNotIn(u("79d1 5e7b 4e0e 672b 4e16"), rules["female"]["story_types"])

    def test_multi_and_tag_evidence_scenarios(self):
        female = u("5973 9891")
        unknown = u("672a 8bc6 522b")
        cases = [
            ("original_multi", u("591a 5143"), [u("90fd 5e02")], u("591a 5143"), [u("591a 5143")], "original_category"),
            ("ancient_plus_fantasy", unknown, [u("53e4 4ee3 5e7b 60f3"), u("897f 5e7b")], u("591a 5143"), [u("53e4 4ee3"), u("5e7b 60f3")], "original_tags"),
            ("modern_plus_fantasy", unknown, [u("90fd 5e02"), u("897f 5e7b")], u("591a 5143"), [u("73b0 4ee3"), u("5e7b 60f3")], "original_tags"),
            ("three_topics", unknown, [u("53e4 4ee3 5e7b 60f3"), u("897f 5e7b"), u("60ac 7591 63a8 7406")], u("591a 5143"), [u("53e4 4ee3"), u("5e7b 60f3"), u("60ac 7591")], "original_tags"),
            ("same_fantasy_topic", unknown, [u("897f 5e7b"), u("9b54 5e7b")], u("5e7b 60f3"), [u("5e7b 60f3")], "original_tags"),
            ("derivative_precedence", unknown, [u("706b 5f71"), u("897f 5e7b")], u("884d 751f"), [u("884d 751f"), u("5e7b 60f3")], "original_tags"),
        ]
        for name, raw_category, tags, expected, candidate_categories, source_field in cases:
            with self.subTest(case=name):
                result = cd.classify("jjwxc", female, raw_category,
                                     json.dumps(tags, ensure_ascii=False))
                self.assertEqual(result["unified_category_l2"], expected)
                self.assertEqual(result["classification_state"], "confirmed")
                evidence = result["female_genre_evidence"]["matched_evidence"]
                candidate_sources = {item["category"]: item["source_field"] for item in evidence}
                self.assertEqual(set(candidate_sources), set(candidate_categories))
                self.assertTrue(all(source == source_field for source in candidate_sources.values()))
                self.assertEqual(set(result["classification_candidates"]["story_types"]), set(candidate_categories))
                self.assertNotIn("description", json.dumps(evidence, ensure_ascii=False))


if __name__ == "__main__":
    unittest.main()
