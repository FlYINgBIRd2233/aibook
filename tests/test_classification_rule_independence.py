from __future__ import annotations
import csv, io, json, sqlite3, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from webapp import classification_data as cd

class LatestClassificationDictionaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.rules=cd.dictionary()
    def test_latest_docx_snapshot_and_twelve_male_l1(self):
        rules=self.rules
        self.assertEqual(rules["rule_version"],"1.3.3")
        self.assertEqual(rules["source_document"]["sha256"],"685cb140b89f7d7fe0c0bc680161ac22ea643b0c0ef087d3fa3095ac1b7000bb")
        self.assertEqual(len(rules["male"]),12)
        self.assertEqual(len(rules["female"]["relationship_types"]),4)
        self.assertIn("\u591a\u5143",rules["female"]["story_types"])
        self.assertNotIn("\u79d1\u5e7b\u4e0e\u672b\u4e16",rules["female"]["story_types"])
        self.assertIn("\u672a\u6765\u5e7b\u60f3\u7eaf\u7231",rules["female"]["story_source_categories"]["\u5e7b\u60f3"]["jjwxc"])
        self.assertNotIn("\u79d1\u5e7b\u4e0e\u672b\u4e16",rules["female"]["story_source_categories"])
        self.assertEqual(rules["female"]["story_source_categories"]["\u6e38\u620f\u4e0e\u865a\u62df\u4e16\u754c"]["jjwxc"],["\u672a\u6765\u6e38\u620f\u60ac\u7591"])
    def test_male_maps_and_qimao_parent_child_source_is_retained(self):
        self.assertEqual(cd.classify("qidian","\u7537\u9891","\u5386\u53f2")["unified_category_l1"],"\u5386\u53f2")
        self.assertEqual(cd.classify("fanqie","\u7537\u9891","\u6297\u6218\u8c0d\u6218")["unified_category_l1"],"\u519b\u4e8b")
        raw="\u5386\u53f2 / \u67b6\u7a7a\u5386\u53f2"
        result=cd.classify("qimao","\u7537\u9891",raw)
        self.assertEqual(result["unified_category_l1"],"\u5386\u53f2")
        self.assertEqual(result["original_category"],raw)
        self.assertIsNone(result["unified_category_l2"])
        self.assertEqual(cd.classify("qimao","\u7537\u9891","\u5947\u5e7b / \u897f\u65b9\u5947\u5e7b")["unified_category_l1"],"\u7384\u5e7b\u5947\u5e7b")
    def test_fanqie_scifi_apocalypse_moves_to_fantasy_only(self):
        fanqie = cd.classify("fanqie", "\u5973\u9891", "\u79d1\u5e7b\u672b\u4e16")
        self.assertEqual(fanqie["unified_category_l2"], "\u5e7b\u60f3")
        self.assertEqual(fanqie["classification_state"], "confirmed")
    def test_female_relation_uses_explicit_text_then_defaults_to_no_cp(self):
        result=cd.classify("fanqie","\u5973\u9891","\u73b0\u8a00\u8111\u6d1e",tags="\u7eaf\u7231",description="\u4e00\u6bb5\u539f\u59cb\u7b80\u4ecb")
        self.assertEqual(result["female_relation"],"danmei")
        self.assertEqual(result["unified_category_l1"],"\u7eaf\u7231")
        self.assertEqual(result["unified_category_l2"],"\u73b0\u4ee3")
        self.assertEqual(result["female_relation_source"],"rule_tags_description")
        default=cd.classify("qimao","\u5973\u9891","\u73b0\u4ee3\u8a00\u60c5 / \u603b\u88c1\u8c6a\u95e8",tags="\u804c\u573a",description="\u4f5c\u54c1\u7b80\u4ecb")
        self.assertEqual(default["female_relation"],"no_cp")
        self.assertEqual(default["unified_category_l2"],"\u73b0\u4ee3")
        missing=cd.classify("jjwxc","\u5973\u9891","\u672a\u77e5\u5206\u7c7b")
        self.assertEqual(missing["female_relation"],"no_cp")
        self.assertTrue(missing["evidence_insufficient"])
        self.assertNotEqual(missing["female_relation"],"unknown")
    def test_jjwxc_special_categories_use_only_source_category_and_tags(self):
        game=cd.classify("jjwxc","\u5973\u9891","\u672a\u6765\u6e38\u620f\u60ac\u7591",tags="\u6e38\u620f \u865a\u62df\u4e16\u754c")
        self.assertIsNone(game["female_genre"])
        self.assertEqual(game["classification_state"],"unknown")
        suspense=cd.classify("jjwxc","\u5973\u9891","\u672a\u6765\u6e38\u620f\u60ac\u7591",description="\u63a8\u7406\u4e0e\u6848\u4ef6")
        self.assertIsNone(suspense["female_genre"])
        self.assertEqual(suspense["classification_state"],"unknown")
        unknown=cd.classify("jjwxc","\u5973\u9891","\u672a\u6765\u6e38\u620f\u60ac\u7591")
        self.assertIsNone(unknown["female_genre"])
        self.assertEqual(unknown["genre_status"],"unknown")
        light=cd.classify("jjwxc","\u5973\u9891","\u539f\u521b\u8f7b\u5c0f\u8bf4",tags="\u8f7b\u5c0f\u8bf4")
        self.assertEqual(light["female_genre"],"light_novel")
        self.assertEqual(light["classification_state"],"confirmed")
        multi=cd.classify("jjwxc","\u5973\u9891","\u591a\u5143",tags="\u6c11\u56fd")
        self.assertEqual(multi["female_genre_code"],"multi")
        self.assertEqual(multi["classification_state"],"confirmed")
        unresolved=cd.classify("jjwxc","\u5973\u9891","\u591a\u5143",tags="\u73b0\u4ee3 \u60ac\u7591")
        self.assertEqual(unresolved["female_genre_code"],"multi")
        self.assertEqual(unresolved["classification_state"],"confirmed")

    def test_known_jjwxc_mapping_keeps_relationship_and_story_separate(self):
        result=cd.classify("jjwxc","\u5973\u9891","\u73b0\u4ee3\u90fd\u5e02\u7eaf\u7231")
        self.assertEqual(result["female_relation"],"danmei")
        self.assertEqual(result["female_genre"],"modern")
        self.assertEqual(result["original_category"],"\u73b0\u4ee3\u90fd\u5e02\u7eaf\u7231")
    def test_import_persists_auto_result_and_manual_confirmation_survives_reimport(self):
        with tempfile.TemporaryDirectory() as tmp:
            dbpath=Path(tmp)/"isolated.sqlite3"
            src=io.StringIO(newline=""); w=csv.writer(src)
            w.writerow(["platform_code","platform_work_id","title","author","channel","original_category","tags","description","rank_name","rank_type","rank_period","rank_position","collected_at"])
            row=["qimao","work-1","title","author","female","现代言情 / 总裁豪门","","","七猫女频新书榜","新书榜","2026-11","1","2026-11-08"]
            w.writerow(row); data=src.getvalue().encode("utf-8-sig")
            with patch.object(cd,"DB_PATH",dbpath):
                cd.import_files([("qimao.csv",data)])
                db=sqlite3.connect(dbpath); raw_class=json.loads(db.execute("select classification_json from appearances").fetchone()[0]); relation_code=db.execute("select relation_type from female_relation_classifications").fetchone()[0]; work_pk=db.execute("select work_pk from works").fetchone()[0]; db.close()
                self.assertEqual(raw_class["female_relation"],"no_cp"); self.assertEqual(raw_class["dictionary_version"],"1.3.3"); self.assertEqual(relation_code,"no_cp")
                cd.update_work_classification(work_pk,{"channel":"female","female_relation":"romance","female_genre":"\u73b0\u4ee3","evidence":"manual review"})
                cd.import_files([("qimao-reimport.csv",data)])
                db=sqlite3.connect(dbpath); latest=json.loads(db.execute("select classification_json from appearances order by appearance_id desc limit 1").fetchone()[0]); relation=db.execute("select relation_type,classification_source from female_relation_classifications").fetchone(); db.close()
                self.assertEqual(latest["female_relation"],"romance"); self.assertEqual(latest["classification_source"],"manual_user"); self.assertEqual(tuple(relation),("romance","manual_user"))

if __name__=="__main__": unittest.main()
