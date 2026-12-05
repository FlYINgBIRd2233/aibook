import json
import csv
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from webapp import cleanup, classification_data


class CleanupWorkEntityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="novelscope-work-delete-")
        self.path = Path(self.temp.name) / "isolated.sqlite3"
        self.db_patch = patch.object(classification_data, "DB_PATH", self.path)
        self.db_patch.start()
        cleanup._PREVIEWS.clear()
        db = classification_data.connect()
        db.execute("INSERT INTO import_batches(platform,file_name,file_sha256,started_at,status) VALUES('qidian','seed.csv','seed','2026-11-08','succeeded')")
        batch = db.execute("SELECT batch_id FROM import_batches").fetchone()[0]
        for impid, name in ((1,"seed.csv"),(2,"other.csv")):
            db.execute("INSERT INTO imports(import_id,file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,'2026-11-08',1,'[]')",(impid,name,"qidian"))
        db.execute("INSERT INTO works(work_pk,platform,platform_work_id,title,author,first_imported_at,updated_at) VALUES(1,'qidian','11111','目标作品','甲','now','now')")
        db.execute("INSERT INTO works(work_pk,platform,platform_work_id,title,author,first_imported_at,updated_at) VALUES(2,'qidian','22222','无关作品','乙','now','now')")
        db.execute("INSERT INTO works(work_pk,platform,platform_work_id,title,author,first_imported_at,updated_at) VALUES(3,'fanqie','11111','跨平台同ID作品','丙','now','now')")
        for appearance_id, import_id, work_id, title in ((1,1,"11111","目标作品"),(2,2,"11111","目标作品"),(3,1,"22222","无关作品"),(4,1,"11111","跨平台同ID作品")):
            platform = "fanqie" if appearance_id == 4 else "qidian"
            db.execute("INSERT INTO appearances(appearance_id,import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(?,?,'CSV',?,?,?,'{}','{}')",
                (appearance_id,import_id,appearance_id,platform,json.dumps({"work_id":work_id,"title":title}),))
        for rank_id, import_id, board in ((1,1,"榜单甲"),(2,1,"榜单乙"),(3,1,"其他作品榜"),(4,1,"跨平台榜")):
            work_pk = 3 if rank_id == 4 else 2 if rank_id == 3 else 1
            db.execute("INSERT INTO rank_appearances(rank_appearance_id,work_pk,batch_id,import_id,board_name,rank_position,captured_at,source_sheet,source_row) VALUES(?,?,?,?,?,'1','2026-11-08','CSV',?)",
                (rank_id,work_pk,batch,import_id,board,rank_id))
        db.execute("INSERT INTO content_features(feature_id,work_pk,standard_concept) VALUES(1,1,'feature')")
        db.execute("INSERT INTO female_relation_classifications(classification_id,platform,platform_work_id,relation_type,relation_status,classification_source,classification_evidence,relation_rule_version,classification_dictionary_version,classified_at) VALUES(1,'qidian','11111','unknown','uncertain','test','fixture','test-v1','test-v1','now')")
        db.execute("INSERT INTO platform_metrics(metric_id,appearance_id,platform,metric_code,raw_value) VALUES(1,1,'qidian','metric','7')")
        db.commit(); db.close()

    def tearDown(self):
        self.db_patch.stop()
        try:
            sqlite3.connect(self.path).close()
        except sqlite3.Error:
            pass
        self.temp.cleanup()

    def test_entity_preview_execute_preserves_other_and_cross_platform_records(self):
        found = cleanup.find_works("11111", "qidian")
        self.assertEqual(len(found), 1)
        self.assertEqual(len(found[0]["rankings"]), 2)
        self.assertEqual(len(found[0]["appearances"]), 2)
        self.assertEqual(len(found[0]["classifications"]), 1)
        self.assertEqual(len(found[0]["features"]), 1)
        self.assertEqual(len(found[0]["platform_metrics"]), 1)
        self.assertEqual(len(found[0]["cross_platform_matches"]), 1)
        preview = cleanup.preview({"kind":"work_entity","work_pk":found[0]["work_pk"]})
        counts = preview["plan"]["counts"]
        self.assertEqual((counts["works"],counts["rank_appearances"],counts["appearances"],counts["content_features"],counts["female_relation_classifications"],counts["platform_metrics"]),(1,2,2,1,1,1))
        self.assertEqual(len(preview["plan"]["details"]["rank_appearances"]),2)
        result = cleanup.execute(preview["preview_token"], True)
        self.assertTrue(Path(result["actual"]["backup_path"]).exists())
        db=sqlite3.connect(self.path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM works").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM appearances").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM imports").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0],1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM female_relation_classifications").fetchone()[0],0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM content_features").fetchone()[0],0)
        db.close()

    def test_failed_entity_delete_rolls_back_every_related_table(self):
        preview=cleanup.preview({"kind":"work_entity","work_pk":1})
        with self.assertRaisesRegex(RuntimeError,"simulated failure"):
            cleanup.execute(preview["preview_token"],True,fail_after="metrics")
        db=sqlite3.connect(self.path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM works WHERE work_pk=1").fetchone()[0],1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances WHERE work_pk=1").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM appearances WHERE appearance_id IN (1,2)").fetchone()[0],2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM cleanup_operations").fetchone()[0],0)
        db.close()

    def test_delete_then_reimport_recreates_work_and_rank_snapshot(self):
        preview=cleanup.preview({"kind":"work_entity","work_pk":1})
        cleanup.execute(preview["preview_token"],True)
        stream=io.StringIO(newline=""); writer=csv.writer(stream)
        writer.writerow(["platform_code","rank_period","rank_position","work_id","title","author","category","tags","collected_at"])
        writer.writerow(["qidian","2026-11","1","11111","目标作品","甲","原始分类",'["原标签"]',"2026-11-08"])
        metadata={"platform":"qidian","rank_name":"qidian monthly","rank_category":"non_new_book","rank_scope":"total",
                  "channel":"male","platform_category":"not_applicable","period_type":"\u6708\u699c","period_code":"2026-11",
                  "period_code_confirmed":True}
        result=classification_data.import_confirmed("reimport.csv",stream.getvalue().encode("utf-8-sig"),"qidian",metadata)
        self.assertEqual(result["appearances"],1)
        db=sqlite3.connect(self.path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM works WHERE platform='qidian' AND platform_work_id='11111'").fetchone()[0],1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances r JOIN works w USING(work_pk) WHERE w.platform='qidian' AND w.platform_work_id='11111'").fetchone()[0],1)
        self.assertEqual(db.execute("SELECT rank_category,rank_scope,period_type,period_code FROM rank_appearances r JOIN works w USING(work_pk) WHERE w.platform='qidian' AND w.platform_work_id='11111'").fetchone(),("non_new_book","total","\u6708\u699c","2026-11"))
        db.close()
        db.close()


if __name__ == "__main__":
    unittest.main()
