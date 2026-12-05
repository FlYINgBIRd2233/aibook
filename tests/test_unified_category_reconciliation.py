from __future__ import annotations
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import pytest

from webapp import classification_data as cd
from webapp import content_features
from webapp import unified_categories as uc

pytestmark = pytest.mark.local_mapping


class UnifiedTopicReconciliationTests(unittest.TestCase):
    def test_exact_config_backfills_topic_without_touching_manual_or_relation_fields(self):
        with tempfile.TemporaryDirectory(prefix="novelscope-topic-reconcile-") as tmp:
            db_path = Path(tmp) / "isolated.sqlite3"
            female = "\u5973\u9891"
            raw_category = "\u53e4\u8a00\u8111\u6d1e"
            old_review = "\u9700\u8981\u4eba\u5de5\u5ba1\u6838"
            with patch.object(cd, "DB_PATH", db_path):
                db = cd.connect()
                db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,?,?)",
                           ("fixture.csv", "fanqie", "2026-01-01", 4, "[]"))
                imported_at = "2026-01-01"
                for work_pk, work_id in ((1, "auto-1"), (2, "manual-1"), (3, "locked-1"), (4, "conflict-1")):
                    db.execute("INSERT INTO works(work_pk,platform,platform_work_id,title,gender,original_category,original_tags,description,first_imported_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                               (work_pk, "fanqie", work_id, "fixture", female, raw_category, "[]", "desc", imported_at, imported_at))
                auto = {"channel": "female", "channel_status": "inferred", "channel_source": "rank_metadata_consensus",
                        "classification_source": "rank_metadata_consensus", "classification_status": old_review,
                        "classification_state": "pending_review", "unified_category_l2": None,
                        "female_relation": "danmei", "relation_status": "pending_review", "genre_status": "pending_review",
                        "classification_candidates": {"relationship_types": ["danmei"], "story_types": []}}
                manual = {"channel": "female", "channel_status": "confirmed", "channel_source": "manual",
                          "classification_source": "manual_user", "classification_status": "confirmed",
                          "classification_state": "confirmed", "unified_category_l2": "\u53e4\u4ee3",
                          "female_genre_source": "manual_user", "female_genre_evidence": {"manual_evidence": "reviewed"},
                          "female_relation": "romance", "relation_status": "confirmed", "genre_status": "confirmed"}
                locked = {"channel": "female", "channel_status": "inferred", "channel_source": "rank_metadata_consensus",
                          "classification_source": "dictionary_rule", "classification_status": "confirmed",
                          "classification_state": "confirmed", "unified_category_l2": "旧题材",
                          "female_genre_source": "dictionary_rule", "classification_locked": True,
                          "female_relation": "romance", "relation_status": "confirmed", "genre_status": "confirmed"}
                conflict = {"channel": "female", "channel_status": "inferred", "channel_source": "rank_metadata_consensus",
                            "classification_source": "dictionary_rule", "classification_status": "confirmed",
                            "classification_state": "confirmed", "unified_category_l2": "\u73b0\u4ee3",
                            "female_genre_source": "dictionary_rule", "female_relation": "romance",
                            "relation_status": "confirmed", "genre_status": "confirmed"}
                for appearance_id, work_id, cls in ((1, "auto-1", auto), (2, "manual-1", manual),
                                                     (3, "locked-1", locked), (4, "conflict-1", conflict)):
                    db.execute("INSERT INTO appearances(appearance_id,import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(?,1,'CSV',?,?,?,'{}',?)",
                               (appearance_id, appearance_id, "fanqie", json.dumps({"work_id": work_id, "tags": "[]", "description": "desc"}), json.dumps(cls, ensure_ascii=False)))
                db.commit()
                db.close()

                result = uc.reconcile_automatic_topics(db_path=db_path, apply=True)
                self.assertEqual(result["counts"]["topic_assigned"], 1)
                self.assertEqual(result["counts"]["became_pending"], 1)
                self.assertEqual(result["counts"]["manual_protected_skipped"], 2)
                db = sqlite3.connect(db_path)
                db.row_factory = sqlite3.Row
                auto_after = json.loads(db.execute("SELECT classification_json FROM appearances WHERE appearance_id=1").fetchone()[0])
                manual_after = json.loads(db.execute("SELECT classification_json FROM appearances WHERE appearance_id=2").fetchone()[0])
                locked_after = json.loads(db.execute("SELECT classification_json FROM appearances WHERE appearance_id=3").fetchone()[0])
                conflict_after = json.loads(db.execute("SELECT classification_json FROM appearances WHERE appearance_id=4").fetchone()[0])
                original = db.execute("SELECT original_category,original_tags,description FROM works WHERE work_pk=1").fetchone()
                relation_rows = db.execute("SELECT COUNT(*) FROM female_relation_classifications").fetchone()[0]
                db.close()
                self.assertEqual(auto_after["unified_category_l2"], "\u53e4\u4ee3")
                self.assertEqual(auto_after["unified_subcategory_id"], "female_ancient_brainhole")
                self.assertEqual(auto_after["unified_subcategory_mapping_status"], "unmapped_passthrough")
                self.assertEqual(auto_after["female_relation"], "danmei")
                self.assertEqual(auto_after["relation_status"], "pending_review")
                self.assertNotEqual(auto_after["classification_status"], old_review)
                self.assertEqual(auto_after["classification_state"], "confirmed")
                self.assertEqual(auto_after["classification_source"], "dictionary_rule")
                self.assertEqual(manual_after, manual)
                self.assertEqual(locked_after, locked)
                self.assertIsNone(conflict_after["unified_category_l2"])
                self.assertEqual(conflict_after["female_genre_source"], "automatic_rule_conflict_pending")
                self.assertEqual(conflict_after["female_genre_evidence"]["current_rule_candidate"], "\u53e4\u4ee3")
                self.assertEqual(tuple(original), (raw_category, "[]", "desc"))
                self.assertEqual(relation_rows, 0)
                with patch.object(cd, "DB_PATH", db_path):
                    rows = content_features.resolve_creation_work_scope("female")
                self.assertEqual({row["work_pk"] for row in rows}, {1, 2, 3})
                dry = uc.reconcile_automatic_topics(db_path=db_path, apply=False)
                self.assertEqual(dry["candidate_appearance_updates"], 0)
                db = sqlite3.connect(db_path)
                integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
                db.close()
                self.assertEqual(integrity, "ok")

    def test_same_topic_multiple_fine_rules_keeps_topic_without_guessing_subcategory(self):
        with tempfile.TemporaryDirectory(prefix="novelscope-topic-level-reconcile-") as tmp:
            db_path = Path(tmp) / "isolated.sqlite3"
            female = "\u5973\u9891"
            raw_category = "\u53e4\u8a00\u8111\u6d1e"
            topic = "\u53e4\u4ee3"
            with patch.object(cd, "DB_PATH", db_path):
                db = cd.connect()
                db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,?,?)",
                           ("fixture.csv", "fanqie", "2026-01-01", 1, "[]"))
                db.execute("INSERT INTO works(work_pk,platform,platform_work_id,title,gender,original_category,original_tags,description,first_imported_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                           (1, "fanqie", "level-1", "fixture", female, raw_category, "[]", "", "2026-01-01", "2026-01-01"))
                cls = {"channel": "female", "channel_status": "inferred", "channel_source": "rank_metadata_consensus",
                       "classification_source": "rank_metadata_consensus", "classification_status": "pending_review",
                       "classification_state": "pending_review", "genre_status": "pending_review"}
                db.execute("INSERT INTO appearances(appearance_id,import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(1,1,'CSV',1,'fanqie',?,'{}',?)",
                           (json.dumps({"work_id": "level-1", "original_category": raw_category}), json.dumps(cls)))
                db.commit(); db.close()
            source = {"platform": "fanqie", "original_category": raw_category}
            groups = [{"genre": topic, "unified_subcategory_id": "fine-a", "display_name": "fine A", "mapping_status": "mapped", "source_categories": [source]},
                      {"genre": topic, "unified_subcategory_id": "fine-b", "display_name": "fine B", "mapping_status": "mapped", "source_categories": [source]}]
            mapping = {"mapping_version": "isolated-test", "channels": {"female": {"groups": groups}}}
            unclassified = {"unified_category_l2": None, "genre_status": "pending_review",
                            "female_genre_source": "dictionary_no_match",
                            "classification_candidates": {"story_types": []}}
            with patch.object(uc, "load_mapping", return_value=mapping), patch.object(cd, "classify", return_value=unclassified):
                result = uc.reconcile_automatic_topics(db_path=db_path, apply=True)
            db = sqlite3.connect(db_path)
            after = json.loads(db.execute("SELECT classification_json FROM appearances WHERE appearance_id=1").fetchone()[0])
            db.close()
            self.assertEqual(after["unified_category_l2"], topic)
            self.assertEqual(after["genre_status"], "confirmed")
            self.assertNotIn("unified_subcategory_id", after)
            self.assertEqual(result["reason_counts"]["topic_confirmed_subcategory_pending"], 1)


if __name__ == "__main__":
    unittest.main()
