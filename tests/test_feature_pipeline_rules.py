import unittest

from scripts.classification.taxonomy.run_feature_taxonomy_isolated import clean_description


class FeaturePipelineRuleTests(unittest.TestCase):
    def test_intro_tags_and_external_work_list_are_blank_without_shifting_offsets(self):
        source = "【重生+轻松】\n主角穿越到异世界。\n（本书可能包含以下元素：魔兽争霸、指环王）"
        cleaned = clean_description(source, [], own_title="我的故事")
        self.assertEqual(len(source), len(cleaned))
        self.assertNotIn("重生", cleaned)
        self.assertIn("穿越到异世界", cleaned)
        self.assertNotIn("魔兽争霸", cleaned)

    def test_reference_same_as_own_title_is_preserved(self):
        source = "主角穿越到《吞噬星空》的世界。"
        cleaned = clean_description(source, [], own_title="吞噬星空之青帝")
        self.assertIn("吞噬星空", cleaned)


if __name__ == "__main__":
    unittest.main()
