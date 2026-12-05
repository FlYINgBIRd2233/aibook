
import json,shutil,sqlite3
from pathlib import Path
import tempfile
from unittest.mock import patch
from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot


def setup_module():
 global _test_tempdir, _db_patch, _cf_db_patch
 _test_tempdir=tempfile.TemporaryDirectory(prefix="novelscope-final-acceptance-"); dst=Path(_test_tempdir.name)/"final_acceptance_test.sqlite3"
 shutil.copy2(cd.DB_PATH,dst)
 _db_patch=patch.object(cd,"DB_PATH",dst); _db_patch.start()
 _cf_db_patch=patch.object(cf.cd,"DB_PATH",dst); _cf_db_patch.start(); cf.migrate_history()

def teardown_module():
 _cf_db_patch.stop()
 _db_patch.stop()
 _test_tempdir.cleanup()

def test_formal_and_experiment_history_snapshot_lifecycle():
 formal={"strategy":"heat","recommendations":[{"direction":"formal snapshot"}],"scope":"approved sample"}
 trial={"strategy":"explore","recommendations":[{"direction":"trial snapshot"}],"scope":"pending sample"}
 a=cf.save_recommendation("male","??","heat",{"channel":"male","genre":"??"},formal,"# ?? Brief",False)
 b=cf.save_recommendation("male","??","explore",{"channel":"male","genre":"??"},trial,"# ?? Brief",True)
 assert a["strategy"]=="heat" and not a["test_mode"] and a["brief_content"]=="# ?? Brief"
 assert b["strategy"]=="explore" and b["test_mode"] and b["result"]==trial
 assert len(cf.list_recommendations())==2
 assert cf.get_recommendation(a["recommendation_id"])["filters"]["genre"]=="??"
 db=cf.connect();db.execute("UPDATE feature_entities SET feature_name='changed' WHERE feature_key=(SELECT feature_key FROM feature_entities LIMIT 1)");db.commit();db.close()
 assert cf.get_recommendation(a["recommendation_id"])["result"]==formal
 assert cf.delete_recommendation(a["recommendation_id"])
 assert cf.get_recommendation(a["recommendation_id"]) is None and cf.get_recommendation(b["recommendation_id"]) is not None

def test_strategy_data_qualification_and_brief():
 assert cf.recommend("heat")["recommendations"]==[]
 assert cf.recommend("heat",test_mode=True)["recommendations"]
 innovation=cf.recommend("innovation",test_mode=True)
 assert innovation["recommendations"]==[] and not innovation["eligible"]
 assert "低频不等于市场机会" in innovation["reason"]
 assert cf.recommend("explore",test_mode=True)["recommendations"]
 assert cf.recommend("robust")["eligible"] is False
 # Rejected fixtures are also ineligible even in experiment mode.
 db=cf.connect(); db.execute("PRAGMA foreign_keys=OFF"); db.execute("UPDATE feature_entities SET judgment_status='rejected'"); db.execute("UPDATE feature_work_relations SET judgment_status='rejected'"); db.commit(); db.close()
 assert cf.recommend("heat",test_mode=True)["recommendations"]==[]
 assert cf.recommend("heat",channel="female")["recommendations"]==[]
 brief=cf.create_brief({"strategy":"heat","channel":"male","recommendation":{"recommendations":[],"scope":"isolated test"}})
 assert "risks" in brief and brief["data_scope"]!="isolated test"

def test_current_database_integrity_counts():
 db=sqlite3.connect(cd.DB_PATH)
 assert db.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
 assert db.execute("PRAGMA foreign_key_check").fetchall()==[]
 assert db.execute("SELECT count(*) FROM recommendation_history").fetchone()[0]>=0
 db.close()

