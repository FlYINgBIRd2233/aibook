
"""Destructive cleanup coverage against an explicitly isolated test snapshot."""
from __future__ import annotations

import shutil
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import time

from webapp import cleanup, classification_data
import pytest
pytestmark = pytest.mark.local_snapshot




class CleanupIsolatedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="novelscope-cleanup-")
        cls.base_path = Path(cls.tmp.name) / "baseline.sqlite3"
        shutil.copy2(classification_data.DB_PATH, cls.base_path)

    @classmethod
    def tearDownClass(cls):
        for path in Path(cls.tmp.name).glob("*.sqlite3*"):
            try:
                sqlite3.connect(path).close()
            except sqlite3.Error:
                pass
        cls.tmp.cleanup()

    def setUp(self):
        cleanup._PREVIEWS.clear()
        self.db_path=Path(self.tmp.name)/f"test-{self._testMethodName}.sqlite3"
        shutil.copy2(self.base_path,self.db_path)
        db=sqlite3.connect(self.db_path)
        db.execute("CREATE TABLE IF NOT EXISTS cleanup_operations(operation_id INTEGER PRIMARY KEY,occurred_at TEXT NOT NULL,scope_json TEXT NOT NULL,preview_json TEXT NOT NULL,result_json TEXT NOT NULL)")
        # Preserve the standard-feature tables and their stage-7 relationships.
        # Deletion success cases below use a platform with no standard-feature
        # work references; dependent platforms are covered by rejection tests.
        for table in ("feature_work_relations", "feature_original_tags", "feature_entities", "feature_review_logs"):
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                db.execute(f"DELETE FROM {table}")
        db.commit(); db.close()
        self.override=patch.object(classification_data,"DB_PATH",self.db_path); self.override.start()
        migration_db=classification_data.connect(); migration_db.close()

    def tearDown(self): self.override.stop()

    def snapshot(self):
        db=sqlite3.connect(self.db_path)
        try:
            out={t:db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("works","appearances","rank_appearances","female_relation_classifications","content_features","platform_metrics","imports","import_batches")}
            for t in ("standard_feature_concepts","standard_feature_relations","standard_feature_evidence","standard_feature_relation_sources","standard_feature_auto_qc_events","standard_feature_batch_works"):
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(t,)).fetchone():
                    out[t]=db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        finally: db.close()
        out["dictionary_hash"]=__import__("hashlib").sha256(classification_data.DICT_PATH.read_bytes()).hexdigest()
        out["male_json_hash"]=__import__("hashlib").sha256((classification_data.ROOT/"docs/reference/keyword_dictionaries/structured/male/male_history_v1.0.0_draft.json").read_bytes()).hexdigest()
        return out

    def test_preview_and_execute_batch_platform_rank_and_rollback(self):
        before=self.snapshot()
        for scope in ({"kind":"batch","batch_ids":[4]}, {"kind":"platform","platform":"jjwxc"}, {"kind":"rank","platform":"jjwxc"}):
            result=cleanup.preview(scope)
            self.assertEqual(result["plan"]["counts"]["rank_appearances"],len(result["plan"]["rank_appearance_ids"]))
            token=result["preview_token"]
            # Each proposed scope is still disposable: create a fresh copy for execution.
            temp=Path(self.tmp.name)/f"case-{len(list(Path(self.tmp.name).glob('case-*.sqlite3')))}.sqlite3"
            shutil.copy2(self.db_path,temp)
            with patch.object(classification_data,"DB_PATH",temp):
                check_db=sqlite3.connect(temp)
                case_baseline=check_db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0]
                check_db.close()
                result=cleanup.preview(scope)
                failing=result["preview_token"]
                with self.assertRaises(RuntimeError): cleanup.execute(failing,True,fail_after="ranks")
                check_db=sqlite3.connect(temp)
                expected_rank_count=check_db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0]
                expected_audit_count=check_db.execute("SELECT COUNT(*) FROM cleanup_operations").fetchone()[0]
                check_db.close()
                self.assertEqual(expected_rank_count, case_baseline)
                result=cleanup.preview(scope); expected=result["plan"]["counts"]
                planned_class_ids=set(result["plan"]["classification_ids"])
                check_db=sqlite3.connect(temp)
                unplanned_class_count=check_db.execute("SELECT COUNT(*) FROM female_relation_classifications WHERE classification_id NOT IN (SELECT value FROM json_each(?))",(json.dumps(sorted(planned_class_ids)),)).fetchone()[0]
                check_db.close()
                done=cleanup.execute(result["preview_token"],True)
                self.assertEqual(done["actual"]["rank_appearances"],expected["rank_appearances"])
                self.assertEqual(done["actual"]["female_relation_classifications"],expected["female_relation_classifications"])
                check_db=sqlite3.connect(temp)
                self.assertEqual(check_db.execute("SELECT COUNT(*) FROM cleanup_operations").fetchone()[0],expected_audit_count+1)
                after={t:check_db.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("works","appearances","rank_appearances","female_relation_classifications","content_features","platform_metrics","imports","import_batches")}
                check_db.close()
                self.assertEqual(after["imports"],before["imports"]); self.assertEqual(after["import_batches"],before["import_batches"])
                self.assertEqual(after["female_relation_classifications"],unplanned_class_count)
                self.assertEqual(after["content_features"],before["content_features"])


    def test_platform_delete_is_blocked_when_feature_relation_depends_on_work(self):
        db=sqlite3.connect(self.db_path)
        work=db.execute("SELECT work_pk FROM works WHERE platform='qidian' LIMIT 1").fetchone()[0]
        db.execute("INSERT INTO feature_entities(feature_key,feature_name,dimension,judgment_status,created_at,updated_at) VALUES('cleanup-test','test','plot_pattern','pending','now','now')")
        db.execute("INSERT INTO feature_work_relations(work_pk,feature_key,source_type,judgment_status,created_at,updated_at) VALUES(?, 'cleanup-test','test','pending','now','now')",(work,))
        db.commit(); db.close()
        with self.assertRaisesRegex(ValueError,"feature_work_relations"):
            cleanup.preview({"kind":"platform","platform":"qidian"})

    def test_platform_delete_is_blocked_when_standard_feature_data_depends_on_work(self):
        db=sqlite3.connect(self.db_path)
        count=db.execute("SELECT COUNT(*) FROM standard_feature_relations r JOIN works w USING(work_pk) WHERE w.platform='qidian'").fetchone()[0]
        db.close()
        self.assertGreater(count,0)
        with self.assertRaisesRegex(ValueError,"standard_feature_relations"):
            cleanup.preview({"kind":"platform","platform":"qidian"})

    def test_shared_work_can_remove_only_one_rank_occurrence(self):
        temp=Path(self.tmp.name)/"shared-case.sqlite3"; shutil.copy2(self.db_path,temp)
        with patch.object(classification_data,"DB_PATH",temp):
            db=sqlite3.connect(temp); base=db.execute("SELECT work_pk,batch_id,import_id,rank_position,captured_at,source_sheet,source_row FROM rank_appearances LIMIT 1").fetchone()
            db.execute("INSERT INTO rank_appearances(work_pk,batch_id,import_id,board_name,board_type,board_period,rank_position,captured_at,source_sheet,source_row) VALUES(?,?,?,'isolated-second-board',NULL,NULL,?,?,?,?)",base); db.commit()
            row=db.execute("SELECT rank_appearance_id,work_pk FROM rank_appearances WHERE board_name='isolated-second-board'").fetchone(); ids=[row[0]]; work1=row[1]; works_before=db.execute("SELECT COUNT(*) FROM works").fetchone()[0]; db.close()
            result=cleanup.preview({"kind":"rank_ids","rank_appearance_ids":ids})
            self.assertEqual(result["plan"]["counts"]["shared_works_retained"],1)
            cleanup.execute(result["preview_token"],True)
            check_db=sqlite3.connect(temp)
            self.assertEqual(check_db.execute("SELECT COUNT(*) FROM works WHERE work_pk=?",(work1,)).fetchone()[0],1)
            self.assertEqual(check_db.execute("SELECT COUNT(*) FROM works").fetchone()[0],works_before)
            check_db.close()

    def test_other_platform_and_configuration_are_unchanged(self):
        before=self.snapshot(); result=cleanup.preview({"kind":"platform","platform":"jjwxc"})
        db=sqlite3.connect(self.db_path); fanqie=db.execute("SELECT COUNT(*) FROM works WHERE platform='fanqie'").fetchone()[0]; db.close()
        cleanup.execute(result["preview_token"],True)
        after=self.snapshot(); self.assertEqual(before["dictionary_hash"],after["dictionary_hash"]); self.assertEqual(before["male_json_hash"],after["male_json_hash"])
        db=sqlite3.connect(self.db_path); self.assertEqual(fanqie,db.execute("SELECT COUNT(*) FROM works WHERE platform='fanqie'").fetchone()[0]); db.close()

    def test_expired_and_single_use_tokens(self):
        result=cleanup.preview({"kind":"rank_ids","rank_appearance_ids":[]})
        cleanup._PREVIEWS[result["preview_token"]]=(cleanup._PREVIEWS[result["preview_token"]][0],time.time()-1)
        with self.assertRaisesRegex(ValueError,"失效"):
            cleanup.execute(result["preview_token"],True)
        result=cleanup.preview({"kind":"batch","batch_ids":[4]})
        cleanup.execute(result["preview_token"],True)
        with self.assertRaisesRegex(ValueError,"失效"):
            cleanup.execute(result["preview_token"],True)

    def test_preview_change_rejected_without_partial_write(self):
        result=cleanup.preview({"kind":"batch","batch_ids":[4]})
        db=sqlite3.connect(self.db_path)
        db.execute("UPDATE rank_appearances SET board_name='changed-after-preview' WHERE rank_appearance_id=?",(result["plan"]["rank_appearance_ids"][0],))
        db.commit(); before=db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0]; db.close()
        with self.assertRaisesRegex(RuntimeError,"范围发生变化"):
            cleanup.execute(result["preview_token"],True)
        db=sqlite3.connect(self.db_path); self.assertEqual(db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0],before); db.close()

    def test_platform_isolation_and_audit_details(self):
        db=sqlite3.connect(self.db_path)
        fanqie_before=db.execute("SELECT COUNT(*) FROM works WHERE platform='fanqie'").fetchone()[0]
        imports_before=db.execute("SELECT COUNT(*) FROM imports").fetchone()[0]
        batches_before=db.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0]
        db.close()
        result=cleanup.preview({"kind":"platform","platform":"jjwxc"})
        expected=result["plan"]["counts"]
        done=cleanup.execute(result["preview_token"],True)
        self.assertEqual(done["actual"]["rank_appearances"],expected["rank_appearances"])
        db=sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM works WHERE platform='fanqie'").fetchone()[0],fanqie_before)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM imports").fetchone()[0],imports_before)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM import_batches").fetchone()[0],batches_before)
        row=db.execute("SELECT occurred_at,scope_json,preview_json,result_json FROM cleanup_operations ORDER BY operation_id DESC LIMIT 1").fetchone()
        self.assertTrue(row[0]); self.assertIn('"kind": "platform"',row[1]); self.assertIn('"rank_appearances"',row[2]); self.assertIn('"rank_appearances"',row[3])
        db.close()


if __name__ == "__main__": unittest.main()
