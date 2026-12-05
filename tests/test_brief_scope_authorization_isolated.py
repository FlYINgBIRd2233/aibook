from __future__ import annotations


import json
import sqlite3
from pathlib import Path

from fastapi import HTTPException
from fastapi.testclient import TestClient

from webapp import app as api
from webapp import classification_data as class_data
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot




@pytest.fixture
def scoped_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # Copy the session-isolated test snapshot; tests write only to this copy.
    source=sqlite3.connect(f"file:{class_data.DB_PATH.as_posix()}?mode=ro",uri=True)
    target=tmp_path/"brief-scope.sqlite3"; dest=sqlite3.connect(target)
    try: source.backup(dest)
    finally: source.close();dest.close()
    monkeypatch.setattr(class_data,"DB_PATH",target);monkeypatch.setattr(cf.cd,"DB_PATH",target)
    db=cf.connect()
    try:
      # The copied test snapshot supplies schema only. Clear its
      # ordinary table data in this isolated clone before inserting fixtures.
      db.execute("PRAGMA foreign_keys=OFF")
      tables=db.execute("SELECT name,sql FROM sqlite_master WHERE type='table' "
                        "AND name NOT LIKE 'sqlite_%'").fetchall()
      for table in tables:
        if table["sql"] and "CREATE VIRTUAL TABLE" not in table["sql"].upper():
          db.execute('DELETE FROM "' + table["name"].replace('"','""') + '"')
      works=[
        ("qidian", "male-urban", "male", "\u90fd\u5e02", "\u90fd\u5e02", "\u7537\u9891", ["\u90fd\u5e02", "VIP", "\u7528\u6237\u672a\u77e5"]),
        ("qidian", "male-fantasy", "male", "\u7384\u5e7b\u5947\u5e7b", "\u7384\u5e7b", "\u7537\u9891", ["\u7384\u5e7b", "\u7a7f\u8d8a"]),
        ("qidian", "male-urban-2", "male", "\u90fd\u5e02", "\u90fd\u5e02", "\u7537\u9891", ["\u90fd\u5e02", "\u8fde\u8f7d\u4e2d", "\u7b7e\u7ea6"]),
        ("jjwxc", "female-modern", "female", "\u73b0\u4ee3", "\u73b0\u4ee3\u8a00\u60c5", "\u5973\u9891", ["\u73b0\u4ee3\u8a00\u60c5", "\u751c\u5ba0"]),
      ]
      db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,?,?)",("test.csv", "qidian", "2026", 1, "[]"))
      import_id=db.execute("SELECT last_insert_rowid()").fetchone()[0]
      db.execute("INSERT INTO import_batches(platform,file_name,file_sha256,started_at,success_count,failed_count,status) VALUES(?,?,?,?,?,?,?)",("qidian","test.csv","brief-scope-ranks","2026",4,0,"succeeded"))
      rank_batch_id=db.execute("SELECT last_insert_rowid()").fetchone()[0]
      for idx,(platform,wid,channel,unified,original,gender_category,tags) in enumerate(works,1):
        gender="\u5973\u9891" if channel=="female" else "\u7537\u9891"
        cur=db.execute("INSERT INTO works(platform,platform_work_id,title,gender,original_category,original_tags,description,first_imported_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",(platform,wid,wid,gender,original,json.dumps(tags,ensure_ascii=False),"\u57ce\u5e02\u56f0\u5883", "2026-01-01","2026-01-01"))
        pk=cur.lastrowid
        norm=json.dumps({"work_id":wid},ensure_ascii=False)
        cls=json.dumps({"unified_category_l1":unified,"unified_category_l2":unified,"classification_status":"confirmed","channel":channel},ensure_ascii=False)
        db.execute("INSERT INTO appearances(import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(?,?,?,?,?,?,?)",(import_id,"sheet",idx,platform,norm,"{}",cls))
        db.execute("INSERT INTO rank_appearances(work_pk,batch_id,import_id,board_name,board_type,board_period,rank_category,channel,rank_position,captured_at,source_sheet,source_row) VALUES(?,?,?,'synthetic-hot','non_new_book','2026-01','non_new_book',?,?,?,'sheet',?)",(pk,rank_batch_id,import_id,channel,str(idx),"2026-01-01",idx))
      entities=[("f_urban","\u57ce\u5e02\u56f0\u5883","conflict"),("f_urban2","\u804c\u573a\u7ade\u4e89","plot_pattern"),("f_urban_pending","\u672a\u5ba1\u7279\u5f81","plot_pattern"),("f_fantasy","\u7384\u5e7b\u6210\u957f","protagonist"),("f_rejected","\u9a73\u56de\u7279\u5f81","setting"),("f_wrong_dim","\u5173\u7cfb\u7ef4\u5ea6","relationship")]
      for key,name,dim in entities: db.execute("INSERT INTO feature_entities(feature_key,feature_name,dimension,definition,judgment_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(key,name,dim,"definition","approved","2026","2026"))
      # Set state matrix: entity/relation must both pass.
      db.execute("UPDATE feature_entities SET judgment_status='pending' WHERE feature_key='f_urban_pending'")
      db.execute("UPDATE feature_entities SET judgment_status='rejected' WHERE feature_key='f_rejected'")
      db.execute("UPDATE feature_work_relations SET judgment_status='rejected'") if db.execute("SELECT 1 FROM sqlite_master WHERE name='feature_work_relations'").fetchone() else None
      # Work IDs are looked up from isolated works.
      ids={r["platform_work_id"]:r["work_pk"] for r in db.execute("SELECT work_pk,platform_work_id FROM works")}
      links=[("male-urban","f_urban","approved","\u57ce\u5e02\u56f0\u5883\u57ce\u5e02\u56f0\u5883"),("male-urban-2","f_urban2","approved","\u804c\u573a\u7ade\u4e89\u8bc1\u636e"),("male-urban","f_urban_pending","pending","\u57ce\u5e02\u56f0\u5883??"),("male-fantasy","f_fantasy","approved","\u7384\u5e7b\u6210\u957f\u8bc1\u636e"),("male-urban","f_rejected","approved","\u57ce\u5e02\u56f0\u5883???"),("male-urban","f_wrong_dim","pending","\u57ce\u5e02\u56f0\u5883\u57ce\u5e02\u56f0\u5883"),("female-modern","f_urban","approved","\u57ce\u5e02\u56f0\u5883?")]
      for wid,key,status,evidence in links: db.execute("INSERT INTO feature_work_relations(work_pk,feature_key,evidence_text,source_type,judgment_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(ids[wid],key,evidence,"test",status,"2026","2026"))
      # Rejected relation paired with approved entity.
      db.execute("INSERT INTO feature_work_relations(work_pk,feature_key,evidence_text,source_type,judgment_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(ids["male-urban"],"f_urban","rejected relation","test","rejected","2026","2026"))
      db.commit()
    finally: db.close()
    return target


def test_genre_and_original_category_isolation_and_all_channel(scoped_db):
    urban=cf.recommend("heat",channel="male",genre="\u90fd\u5e02",original_category="\u90fd\u5e02",test_mode=False,require_scope=True)
    assert urban["eligible"]
    assert all(w["genre"]=="\u90fd\u5e02" and w["original_category"]=="\u90fd\u5e02" and w["channel"]=="male" for r in urban["recommendations"] for w in r["representative_works"])
    missing=cf.recommend("heat",channel="male",genre="\u90fd\u5e02",original_category="\u57ce\u5e02\u56f0\u5883?",require_scope=True)
    assert not missing["eligible"] and not missing["recommendations"]
    missing_genre=cf.recommend("heat",channel="male",genre="\u57ce\u5e02\u56f0\u5883?",original_category="\u90fd\u5e02",require_scope=True)
    assert not missing_genre["eligible"]
    all_market=cf.recommend("heat",channel="all",genre="\u90fd\u5e02",original_category="\u90fd\u5e02",test_mode=False,require_scope=True)
    assert all_market["eligible"]


def test_joint_review_rules_and_no_wrong_scope_or_forged_feature(scoped_db):
    formal=cf.recommend("heat",channel="male",genre="\u90fd\u5e02",original_category="\u90fd\u5e02",test_mode=False,require_scope=True)
    trial=cf.recommend("heat",channel="male",genre="\u90fd\u5e02",original_category="\u90fd\u5e02",test_mode=True,require_scope=True)
    formal_keys={f["feature_key"] for r in formal["recommendations"] for f in r["features"]}
    trial_keys={f["feature_key"] for r in trial["recommendations"] for f in r["features"]}
    assert "f_urban" in formal_keys and "f_urban_pending" not in formal_keys
    assert "f_urban_pending" in trial_keys
    assert "f_rejected" not in trial_keys and "f_wrong_dim" not in formal_keys
    assert "f_fantasy" not in formal_keys
    payload={"strategy":"heat","channel":"male","genre":"\u90fd\u5e02","original_category":"\u90fd\u5e02","final_selection":{"platform_original_tags":[],"selected_features":[{"feature_namespace":"legacy","feature_id":"f_urban"}]},"recommendation":{"recommendations":[{"features":[{"feature_key":"f_rejected"}]}]}}
    brief=cf.create_brief(payload)
    keys={f["feature_id"] for f in brief["final_selection"]["selected_features"]}
    assert "f_urban" in keys and "f_rejected" not in keys and brief["goal"]["genre"]=="\u90fd\u5e02"
    assert brief["platform_original_tags"]==[]
    # The fixture database is data-isolated and contains only this synthetic
    # female work in the selected topic/category scope.
    female_genre="\u73b0\u4ee3"
    female_category="\u73b0\u4ee3\u8a00\u60c5"
    options=cf.writing_options("female",female_genre,female_category,original_category_platform="jjwxc")
    assert options["sample_size"]==1
    assert {x["name"] for x in options["original_tags"]}=={female_category,"\u751c\u5ba0"}


def test_missing_brief_scope_fails_closed_and_generate_authorizes_before_provider(scoped_db,monkeypatch):
    brief=cf.create_brief({"strategy":"heat","channel":"male"})
    assert not brief["market_evidence"]["eligible"]
    with TestClient(api.app) as client:
      monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"dummy"})
      monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
      monkeypatch.setattr(api.ai_service,"run",lambda *a,**k:{"status":"complete","result":{"text":"ok"}})
      good={"configuration":{"channel":"male","genre":"\u90fd\u5e02","original_category":"\u90fd\u5e02","strategy":"heat","features":[{"feature_key":"f_urban","name":"FAKE"}],"original_tags":["VIP"]}}
      bad=client.post("/api/v1/writing/generate",json=good)
      assert bad.status_code==422
      good["configuration"]["features"]=[{"feature_key":"f_rejected"}]
      bad=client.post("/api/v1/writing/generate",json=good)
      assert bad.status_code==422


def test_writing_options_tag_recommendations_use_final_scope(scoped_db):
    male = cf.writing_options("male", genre="\u90fd\u5e02", original_category="\u90fd\u5e02", strategy="heat")
    names = {item["name"] for item in male["original_tags"]}
    assert {"\u90fd\u5e02", "\u7528\u6237\u672a\u77e5"} <= names
    assert not any(item["name"] in {"VIP", "\u8fde\u8f7d\u4e2d", "\u7b7e\u7ea6"} and "qidian" in item["platforms"] for item in male["original_tags"])
    assert all(item["name"] in names for item in male["tag_recommendations"])
    assert male["strategy_recommendations"]["status"] in {"available", "insufficient_data"}
    assert all(item["strategy"] == "heat" and item["recommendation_source"] == "original_tags" for item in male["tag_recommendations"])
    assert all("\u4e0d\u4ee3\u8868\u8bfb\u8005\u504f\u597d" in item["reason"] for item in male["tag_recommendations"])

    female = cf.writing_options("female", genre="\u73b0\u4ee3", original_category="\u73b0\u4ee3\u8a00\u60c5", strategy="heat")
    female_names = {item["name"] for item in female["original_tags"]}
    assert female["sample_size"] >= 1
    assert "\u751c\u5ba0" in female_names and "\u7528\u6237\u672a\u77e5" not in female_names


def test_nested_brief_http_contract_preserves_selection_without_recommend(scoped_db, monkeypatch):
    options=cf.writing_options("male", "\u90fd\u5e02", "\u90fd\u5e02", original_category_platform="qidian")
    tag=options["original_tags"][0]
    calls={"options":0}
    def tracked(*args, **kwargs):
        calls["options"]+=1
        return options
    monkeypatch.setattr(cf, "writing_options", tracked)
    monkeypatch.setattr(cf, "recommend", lambda *a, **k: (_ for _ in ()).throw(AssertionError("recommend called")))
    context={"channel":"male","genre":"\u90fd\u5e02","original_category":"\u90fd\u5e02","original_category_platform":"qidian","strategy":"heat","target_length":800}
    selected={"platform_original_tags":[{"platform":tag["platform"],"tag":tag["name"]}],"selected_features":[{"feature_namespace":"legacy","feature_id":"f_urban"}]}
    body={"creation_context":context,"recommendation_snapshot":{"forged":True},"final_selection":selected,"user_prompt":"keep this prompt"}
    with TestClient(api.app) as client:
        response=client.post("/api/v1/recommendations/brief",json=body)
    assert response.status_code==200,response.text
    result=response.json()
    assert result["creation_context"]["original_category_platform"]=="qidian"
    assert result["final_selection"]["platform_original_tags"]==selected["platform_original_tags"]
    assert result["final_selection"]["selected_features"][0]["feature_id"]=="f_urban"
    assert result["user_prompt"]=="keep this prompt"
    assert result["recommendation_snapshot"]=={"forged":True}
    assert result["market_evidence"]["legacy_compatibility"] is True
    assert calls["options"]==1


def test_brief_nested_and_flat_conflict_returns_422(scoped_db):
    body={"creation_context":{"channel":"male","genre":"\u90fd\u5e02","original_category":"\u90fd\u5e02","original_category_platform":"qidian","strategy":"heat"},"channel":"female","final_selection":{"platform_original_tags":[],"selected_features":[]}}
    with TestClient(api.app) as client:
        response=client.post("/api/v1/recommendations/brief",json=body)
    assert response.status_code==422


def test_brief_rejects_forged_snapshot_selection_and_preserves_legal_tag(scoped_db):
    options=cf.writing_options("male","\u90fd\u5e02","\u90fd\u5e02",original_category_platform="qidian")
    chosen=options["original_tags"][0]
    base={"creation_context":{"channel":"male","genre":"\u90fd\u5e02","original_category":"\u90fd\u5e02","original_category_platform":"qidian","strategy":"heat"},"final_selection":{"platform_original_tags":[{"platform":chosen["platform"],"tag":chosen["name"]}],"selected_features":[]},"recommendation_snapshot":{"authorized":True}}
    brief=cf.create_brief(base)
    assert brief["final_selection"]["platform_original_tags"]==[{"platform":chosen["platform"],"tag":chosen["name"]}]
    base["final_selection"]["platform_original_tags"]=[{"platform":"not-a-platform","tag":chosen["name"]}]
    with pytest.raises(ValueError): cf.create_brief(base)


def test_selection_identity_collision_is_platform_and_namespace_scoped():
    options={"original_tags":[{"platform":"qidian","name":"same"},{"platform":"fanqie","name":"same"}],"features":[
        {"feature_namespace":"legacy","feature_id":"same-id","feature_key":"same-id","feature_name":"Legacy","dimension":"plot_pattern"},
        {"feature_namespace":"standard","feature_id":"same-id","feature_name":"Standard","dimension":"\u4e3b\u89d2\u4eba\u8bbe"}]}
    with pytest.raises(ValueError,match="unambiguous"):
        cf.resolve_final_creation_selections({"platform_original_tags":["same"],"selected_features":[]},options)
    tags,features=cf.resolve_final_creation_selections({"platform_original_tags":[{"platform":"fanqie","tag":"same"}],"selected_features":[{"feature_namespace":"legacy","feature_id":"same-id"},{"feature_namespace":"standard","feature_id":"same-id"}]},options)
    assert tags==[{"platform":"fanqie","tag":"same"}]
    assert [(x["feature_namespace"],x["feature_id"]) for x in features]==[("legacy","same-id"),("standard","same-id")]
    with pytest.raises(ValueError,match="outside"):
        cf.resolve_final_creation_selections({"platform_original_tags":[{"platform":"qimao","tag":"same"}],"selected_features":[]},options)
