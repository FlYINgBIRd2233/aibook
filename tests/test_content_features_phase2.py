
import shutil, sqlite3
from pathlib import Path
import tempfile
from unittest.mock import patch
from webapp import classification_data as cd
from webapp import content_features as cf
from webapp.app import app
from fastapi.routing import APIRoute
import pytest
pytestmark = pytest.mark.local_snapshot


def setup_module():
    global _test_tempdir, _db_patch, _cf_db_patch
    _test_tempdir=tempfile.TemporaryDirectory(prefix="novelscope-phase2-")
    testdb=Path(_test_tempdir.name)/"phase2_test.sqlite3"
    shutil.copy2(cd.DB_PATH,testdb)
    _db_patch=patch.object(cd,"DB_PATH",testdb); _db_patch.start()
    _cf_db_patch=patch.object(cf.cd,"DB_PATH",testdb); _cf_db_patch.start()
    assert cf.import_mvp()=={"works":3548,"features":361,"relations":579,"tags":192}

def teardown_module():
    _cf_db_patch.stop()
    _db_patch.stop()
    _test_tempdir.cleanup()

def test_review_is_separate_and_audited():
    db=cf.connect(); fid=db.execute("select feature_key from feature_entities limit 1").fetchone()[0]; rid=db.execute("select relation_id from feature_work_relations where feature_key=? limit 1",(fid,)).fetchone()[0]; db.close()
    cf.review("feature",fid,"approved","test")
    d=cf.detail(fid); assert d["feature"]["judgment_status"]=="approved" and d["relations"][0]["judgment_status"]=="pending"
    cf.review("relation",rid,"rejected","test","bad evidence")
    assert cf.history(2)[0]["review_note"]=="bad evidence"

def test_api_pending_and_recommendation_isolation():
    assert cf.feature_list("pending")["total"]==360
    assert cf.recommend("heat")["recommendations"]==[]
    assert cf.analytics()["frequency"]==[]
    paths={route.path for route in app.routes if isinstance(route,APIRoute)}
    assert "/api/v1/features/{feature_id}/review" in paths and "/api/v1/recommendations/brief" in paths


def test_recommendation_history_snapshot_and_delete():
    saved=cf.save_recommendation("male","??","heat",{"channel":"male"},{"recommendations":[{"direction":"immutable"}],"scope":"test"},"# snapshot",True)
    ident=saved["recommendation_id"]
    assert cf.get_recommendation(ident)["result"]["recommendations"][0]["direction"]=="immutable"
    db=cf.connect();db.execute("UPDATE feature_entities SET feature_name='changed' WHERE feature_key=(SELECT feature_key FROM feature_entities LIMIT 1)");db.commit();db.close()
    assert cf.get_recommendation(ident)["result"]["recommendations"][0]["direction"]=="immutable"
    assert any(x["recommendation_id"]==ident for x in cf.list_recommendations())
    assert cf.delete_recommendation(ident) and cf.get_recommendation(ident) is None

def test_strategy_qualification_and_brief():
    assert not cf.recommend("robust")["eligible"]
    assert cf.recommend("heat",channel="female")["recommendations"]==[]
    brief=cf.create_brief({"strategy":"heat","channel":"male","recommendation":{"recommendations":[],"scope":"test"}})
    assert "risks" in brief and "content_direction" in brief
