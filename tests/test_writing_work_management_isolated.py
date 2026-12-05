from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from webapp import app as api
from webapp import classification_data as class_data
from webapp import content_features as cf


@pytest.fixture
def isolated_writing_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    dest_path=tmp_path/"writing-management.sqlite3"
    dest=sqlite3.connect(dest_path);dest.close()
    monkeypatch.setattr(class_data,"DB_PATH",dest_path)
    monkeypatch.setattr(cf.cd,"DB_PATH",dest_path)
    cf.migrate_writing_works()
    return dest_path


def _configuration():
    return {"channel":"male","genre":"urban","original_category":"city","strategy":"heat","target_length":800,
            "user_requirements":"special ending","original_tags":["mystery"],"selected_dimensions":["relationship"],
            "features":[{"feature_key":"feature-a","name":"relationship tension","dimension":"relationship"}],
            "structured_brief":{"channel":"male","genre":"urban","original_category":"city","target_length":800},
            "generation_metadata":{"generated_at":"2026-11-12T01:00:00+00:00","model":"mock-model","character_count":600,
                                   "usage":{"prompt_tokens":10,"completion_tokens":20,"total_tokens":30,"source":"provider"}}}


def test_save_read_edit_and_delete_without_model_call(isolated_writing_db,monkeypatch):
    monkeypatch.setattr(api.ai_service,"run",lambda *a,**k:pytest.fail("save must not call the model"))
    payload={"title":"First story","body":"Original text","channel":"male","genre":"urban","original_category":"city","strategy":"heat","configuration":_configuration(),"model_name":"mock-model"}
    with TestClient(api.app) as client:
        saved=client.post("/api/v1/writing/works",json=payload)
        assert saved.status_code==200
        ident=saved.json()["work_id"]
        detail=client.get(f"/api/v1/writing/works/{ident}").json()
        assert detail["body"]=="Original text"
        assert detail["configuration"]["user_requirements"]=="special ending"
        assert detail["generation_metadata"]["usage"]["total_tokens"]==30
        created=detail["created_at"]
        edited=client.patch(f"/api/v1/writing/works/{ident}",json={"title":"Edited title","body":"Edited body"})
        assert edited.status_code==200
        reread=client.get(f"/api/v1/writing/works/{ident}").json()
        assert (reread["title"],reread["body"],reread["created_at"])==("Edited title","Edited body",created)
        assert reread["configuration"]["structured_brief"]==_configuration()["structured_brief"]
        listed=client.get("/api/v1/writing/works").json()["items"]
        assert len(listed)==1 and listed[0]["character_count"]==10
        assert client.delete(f"/api/v1/writing/works/{ident}").json()["deleted"] is True
        assert client.get(f"/api/v1/writing/works/{ident}").status_code==404


def test_regeneration_reauthorizes_saved_configuration_and_failure_preserves_work(isolated_writing_db,monkeypatch):
    saved=cf.save_writing_work({"title":"Preserved story","body":"Original body","channel":"male","genre":"urban","original_category":"city","strategy":"heat","configuration":_configuration(),"model_name":"old-model"})
    accepted={"sample_size":3,"dimensions":["relationship"],"features":[{"feature_key":"feature-a","feature_name":"canonical relationship","dimension":"relationship","evidence_text":"approved evidence","source_titles":"source title"}],"original_tags":[{"name":"mystery"}]}
    scope_calls=[]
    def options(channel,genre,original_category,strategy,test_mode,dimension,original_category_platform="",include_recommendations=True):
        scope_calls.append((channel,genre,original_category,strategy,test_mode,dimension))
        return accepted
    monkeypatch.setattr(api.content_features,"writing_options",options)
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    persistence=[]
    monkeypatch.setattr(api.content_features,"save_writing_work",lambda *a,**k:persistence.append((a,k)))
    generation_calls=[]
    monkeypatch.setattr(api.ai_service,"run",lambda action,**kwargs:(generation_calls.append((action,kwargs)) or {"status":"complete","result":{"text":"x"*500,"model":"mock-model","usage":{"source":"estimated"}}}))
    with TestClient(api.app) as client:
        result=client.post("/api/v1/writing/generate",json={"configuration":saved["configuration"],"user_requirements":saved["configuration"]["user_requirements"]})
        assert result.status_code==200
        assert "work_id" not in result.json() and persistence==[]
        assert result.json()["configuration"]["features"][0]["name"]=="canonical relationship"
        assert generation_calls[0][1]["configuration_data"]["structured_brief"]["original_category"]=="city"
        assert scope_calls[-1]==("male","urban","city","heat",False,"")
        stored=client.get(f"/api/v1/writing/works/{saved['work_id']}").json()
        assert (stored["title"],stored["body"],stored["model_name"])==("Preserved story","Original body","old-model")
        accepted["features"]=[]
        rejected=client.post("/api/v1/writing/generate",json={"configuration":saved["configuration"],"user_requirements":"special ending"})
        assert rejected.status_code==422
        still_stored=client.get(f"/api/v1/writing/works/{saved['work_id']}").json()
        assert still_stored["body"]=="Original body"
        assert len(generation_calls)==1
        accepted["features"]=[{"feature_key":"feature-a","feature_name":"canonical relationship","dimension":"relationship","evidence_text":"approved evidence","source_titles":"source title"}]
        from analysis.deepseek_provider import ProviderError
        monkeypatch.setattr(api.ai_service,"run",lambda *a,**k:(_ for _ in ()).throw(ProviderError("mock failure",retryable=True)))
        failed=client.post("/api/v1/writing/generate",json={"configuration":saved["configuration"],"user_requirements":"special ending"})
        assert failed.status_code==503
        assert client.get(f"/api/v1/writing/works/{saved['work_id']}").json()["body"]=="Original body"


def test_recommendation_history_is_separate_from_saved_works(isolated_writing_db):
    cf.save_writing_work({"title":"Stored","body":"Text","channel":"male","genre":"urban","original_category":"city","strategy":"heat","configuration":_configuration()})
    cf.migrate_history()
    cf.save_recommendation("male","urban","heat",{}, {"recommendations":[]})
    assert len(cf.list_writing_works())==1
    assert len(cf.list_recommendations())==1


def test_save_read_roundtrips_nested_creation_configuration(isolated_writing_db):
    configuration={"creation_context":{"channel":"male","genre":"urban","original_category":"city","original_category_platform":"qidian","strategy":"heat","target_length":700},"recommendation_snapshot":{"sample_metadata":{"sample_size":3}},"final_selection":{"platform_original_tags":[{"platform":"qidian","tag":"city"}],"selected_features":[{"feature_namespace":"standard","feature_id":"concept-1","dimension":"protagonist"}]},"user_prompt":"keep the ending hopeful","target_length":700,"strategy":"heat","original_category_platform":"qidian"}
    saved=cf.save_writing_work({"title":"Nested config","body":"Generated text","channel":"male","genre":"urban","original_category":"city","strategy":"heat","configuration":configuration})
    loaded=cf.get_writing_work(saved["work_id"])
    assert {k:v for k,v in loaded["configuration"].items() if k!="generation_metadata"}==configuration
    assert loaded["configuration"]["generation_metadata"]["generated_at"]

