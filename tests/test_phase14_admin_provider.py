from fastapi.testclient import TestClient
from pathlib import Path
import json
import pytest

from webapp import app as api


def _options(*args, **kwargs):
    return {
        "sample_size": 2,
        "dimensions": ["人物关系"],
        "features": [{"feature_key": "f_ok", "feature_name": "server feature", "dimension": "人物关系"}],
        "original_tags": [{"name": "sweet", "tag_id": "qidian:sweet", "platform": "qidian", "work_count": 2}],
    }


def test_mock_provider_can_generate_without_api_key(monkeypatch):
    monkeypatch.setenv("NOVELSCOPE_AI_PROVIDER", "mock")
    monkeypatch.delenv("NOVELSCOPE_AI_API_KEY", raising=False)
    monkeypatch.setattr(api, "_WRITING_REQUESTS", {})
    monkeypatch.setattr(api.content_features, "writing_options", _options)
    body = {
        "configuration": {
            "channel": "male", "genre": "玄幻", "original_category": "东方玄幻",
            "strategy": "heat", "target_length": 300, "original_tags": ["sweet"],
            "original_tag_sources": [{"platform": "qidian", "tag": "sweet"}],
            "selected_dimensions": ["人物关系"],
            "features": [{"feature_namespace": "legacy", "feature_id": "f_ok", "dimension": "人物关系"}],
        },
        "user_requirements": "结尾温暖",
    }
    with TestClient(api.app) as client:
        status = client.get("/api/v1/writing/provider-status")
        response = client.post("/api/v1/writing/generate", json=body)
    assert status.status_code == 200
    assert status.json()["provider"] == "mock"
    assert "api_key" not in status.json()
    assert response.status_code == 200
    assert response.json()["source"] == "mock"
    assert response.json()["result"]["text"]
    assert response.json()["configuration"]["structured_brief"]["final_selection"]["platform_original_tags"] == [
        {"platform": "qidian", "tag": "sweet"}
    ]


def test_mock_provider_respects_long_target_length_for_create_flow():
    from analysis.mock_provider import generate_prose

    response = generate_prose({"structured_brief": {"target_length": 1500, "genre": "玄幻奇幻"}})
    assert response["model"] == "mock-local"
    assert response["character_count"] >= 900


@pytest.mark.local_mapping
def test_admin_category_mapping_is_readable_and_invalid_update_is_rejected_without_save():
    with TestClient(api.app) as client:
        current = client.get("/api/v1/admin/category-mapping")
        assert current.status_code == 200
        payload = current.json()
        bad_mapping = dict(payload["mapping"])
        bad_mapping["mapping_version"] = payload["mapping_version"] + "-invalid-test"
        bad_mapping["channels"] = {"male": {}, "female": {}}
        response = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": payload["mapping_version"], "mapping": bad_mapping,
        })
        after = client.get("/api/v1/admin/category-mapping")
    assert response.status_code == 422
    assert after.json()["mapping_version"] == payload["mapping_version"]


@pytest.mark.local_mapping
def test_admin_mapping_update_backs_up_and_validates_an_isolated_configuration(monkeypatch, tmp_path: Path):
    from webapp import unified_categories

    source = unified_categories.DEFAULT_MAPPING_PATH
    isolated = tmp_path / source.name
    isolated.write_bytes(source.read_bytes())
    monkeypatch.setattr(unified_categories, "DEFAULT_MAPPING_PATH", isolated)
    with TestClient(api.app) as client:
        current = client.get("/api/v1/admin/category-mapping").json()
        new_mapping = current["mapping"]
        new_mapping["mapping_version"] = current["mapping_version"] + "-isolated-test"
        response = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": current["mapping_version"], "mapping": new_mapping,
        })
    assert response.status_code == 200, response.text
    saved = response.json()
    assert saved["saved"] is True
    assert (tmp_path / saved["backup_name"]).is_file()
    assert json.loads(isolated.read_text(encoding="utf-8"))["mapping_version"] == saved["mapping_version"]


@pytest.mark.local_snapshot
def test_admin_standard_concept_detail_is_read_only_and_contains_quality_evidence():
    with TestClient(api.app) as client:
        ranking = client.get("/api/v1/analysis/standard-features/ranking?mode=formal&limit=10")
        assert ranking.status_code == 200
        concept_id = ranking.json()["items"][0]["standard_concept_id"]
        detail = client.get(f"/api/v1/admin/standard-features/{concept_id}")
    assert detail.status_code == 200
    assert detail.json()["concept"]["standard_concept_id"] == concept_id
    assert isinstance(detail.json()["relations"], list)
    assert isinstance(detail.json()["evidence"], list)
    assert isinstance(detail.json()["review_logs"], list)


def test_confirmed_final_selection_is_explicitly_in_prompt():
    from analysis.deepseek_provider import _prompt

    messages = _prompt({"structured_brief": {
        "channel": "male", "genre": "玄幻奇幻", "unified_subcategory_id": "male_eastern_fantasy",
        "display_name": "东方玄幻", "mapping_version": "v-test", "strategy": "heat",
        "final_selection": {
            "platform_original_tags": [{"platform": "qidian", "tag": "剑修"}],
            "selected_features": [{"feature_namespace": "standard", "feature_id": "concept-1", "name": "坚韧", "dimension": "主角人设"}],
        },
        "selected_feature_context": [{"feature_namespace": "standard", "feature_id": "concept-1", "name": "坚韧", "dimension": "主角人设"}],
        "target_length": 300,
    }})
    prompt = messages[1]["content"]
    assert '"male_eastern_fantasy"' in prompt
    assert '"confirmed_final_selection"' in prompt
    assert '"platform":"qidian","tag":"剑修"' in prompt
    assert '"feature_id":"concept-1"' in prompt


def test_existing_save_and_read_api_work_against_isolated_database(monkeypatch, tmp_path: Path):
    isolated_db = tmp_path / "writing-works.sqlite3"
    monkeypatch.setattr(api.content_features.cd, "DB_PATH", isolated_db)
    body = {
        "title": "isolated mock fixture", "body": "This fixture verifies the existing save/read API.",
        "channel": "male", "genre": "玄幻奇幻", "original_category": "东方玄幻",
        "strategy": "heat", "configuration": {"test_fixture": True}, "model_name": "mock-local",
    }
    with TestClient(api.app) as client:
        saved = client.post("/api/v1/writing/works", json=body)
        assert saved.status_code == 200
        read = client.get(f"/api/v1/writing/works/{saved.json()['work_id']}")
    assert read.status_code == 200
    assert read.json()["body"] == body["body"]
    assert read.json()["model_name"] == "mock-local"
