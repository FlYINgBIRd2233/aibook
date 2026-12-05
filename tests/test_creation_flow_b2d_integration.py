from __future__ import annotations


import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from webapp import app as api
from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot




@pytest.fixture
def isolated_creation_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = tmp_path / "creation-flow-b2d.sqlite3"
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    return target


def test_options_brief_generate_provider_save_read_chain(isolated_creation_db, monkeypatch):
    scope = cf._creator_scope_works("male")
    candidates = cf.creation_feature_candidates(
        [work["work_pk"] for work in scope], channel="male", include_legacy=False
    )
    eligible = {item["work_pk"] for item in candidates}
    direction = next(work for work in scope if work["work_pk"] in eligible)
    context = {
        "channel": "male",
        "genre": direction["unified_genre"],
        "original_category": direction["original_category_value"],
        "original_category_platform": direction["original_category_platform"],
        "strategy": "heat",
        "target_length": 500,
    }
    manual_tag_name = "b2d-manual-selection"
    seeded = sqlite3.connect(isolated_creation_db)
    try:
        row = seeded.execute("SELECT original_tags FROM works WHERE work_pk=?", (direction["work_pk"],)).fetchone()
        raw_tags = json.loads(row[0] or "[]") if row and row[0] else []
        if not isinstance(raw_tags, list):
            raw_tags = []
        raw_tags.append(manual_tag_name)
        seeded.execute("UPDATE works SET original_tags=? WHERE work_pk=?", (json.dumps(raw_tags), direction["work_pk"]))
        seeded.commit()
    finally:
        seeded.close()
    with TestClient(api.app) as client:
        options_response = client.post("/api/v1/writing/options", json=context)
        assert options_response.status_code == 200, options_response.text
        options = options_response.json()
        assert options["strategy_recommendations"]
        assert options["recommendation_snapshot"]
        legacy_response = client.get("/api/v1/recommendations", params={
            "channel": context["channel"], "genre": context["genre"],
            "original_category": context["original_category"],
            "original_category_platform": context["original_category_platform"],
            "strategy": context["strategy"],
        })
        assert legacy_response.status_code == 200, legacy_response.text
        assert {"eligible", "recommendations"} <= legacy_response.json().keys()

        authorized_tags = options["original_tags"]
        authorized_features = options["features"]
        assert authorized_tags and authorized_features
        recommended_tags = options["strategy_recommendations"]["tag_recommendations"]
        recommended_features = options["strategy_recommendations"]["feature_recommendations"]
        # Deliberately submit a user-edited subset: omit the rest of the
        # recommendation list, while retaining identities authorized by Options.
        assert recommended_tags
        chosen_tag = next(item for item in authorized_tags if item["name"] == manual_tag_name)
        assert not any(item["platform"] == chosen_tag["platform"] and item.get("tag_name", item["name"]) == chosen_tag["name"]
                       for item in recommended_tags)
        chosen_feature = next(
            item for item in authorized_features if item.get("feature_namespace") == "standard"
        )
        selection = {
            # Every original recommendation is removed; one separately
            # authorized manual tag is added to the final selection.
            "platform_original_tags": [{"platform": chosen_tag["platform"], "tag": chosen_tag["name"]}],
            "selected_features": [{
                "feature_namespace": chosen_feature["feature_namespace"],
                "feature_id": chosen_feature["feature_id"],
                "dimension": chosen_feature["dimension"],
            }],
        }
        brief_payload = {
            "creation_context": context,
            "recommendation_snapshot": options["recommendation_snapshot"],
            "final_selection": selection,
            "user_prompt": "Keep the ending hopeful and preserve the user's agency.",
        }
        def fail_if_recommended(*args, **kwargs):
            raise AssertionError("Brief/Generate authorization must not recompute recommendations")
        monkeypatch.setattr(cf, "recommend", fail_if_recommended)
        brief_response = client.post("/api/v1/recommendations/brief", json=brief_payload)
        assert brief_response.status_code == 200, brief_response.text
        brief = brief_response.json()
        brief_final = brief["final_selection"]
        assert brief_final["platform_original_tags"] == selection["platform_original_tags"]
        assert [(x["feature_namespace"], x["feature_id"]) for x in brief_final["selected_features"]] == [
            (selection["selected_features"][0]["feature_namespace"], selection["selected_features"][0]["feature_id"])
        ]
        assert brief["user_prompt"] == brief_payload["user_prompt"]

        provider_calls = []
        monkeypatch.setattr(api, "_WRITING_REQUESTS", {})
        monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
        monkeypatch.setattr(api, "register_deepseek_provider", lambda service: None)
        monkeypatch.setattr(
            api.ai_service,
            "run",
            lambda action, **kwargs: provider_calls.append((action, kwargs)) or {
                "status": "complete",
                "result": {"text": "x" * 400, "model": "mock-provider"},
            },
        )
        generate_response = client.post(
            "/api/v1/writing/generate",
            json={
                "creation_context": brief["creation_context"],
                "recommendation_snapshot": brief["recommendation_snapshot"],
                "final_selection": brief_final,
                "user_prompt": brief["user_prompt"],
            },
        )
        assert generate_response.status_code == 200, generate_response.text
        generated = generate_response.json()
        assert len(provider_calls) == 1
        provider_config = provider_calls[0][1]["configuration_data"]
        provider_final = provider_config["structured_brief"]["final_selection"]
        assert provider_final == brief_final
        assert provider_final["platform_original_tags"] == brief_final["platform_original_tags"]
        assert [(x["feature_namespace"], x["feature_id"]) for x in provider_final["selected_features"]] == [
            (x["feature_namespace"], x["feature_id"]) for x in brief_final["selected_features"]
        ]
        assert provider_config["structured_brief"]["user_prompt"] == brief["user_prompt"]
        assert provider_config["structured_brief"]["target_length"] == context["target_length"]

        saved_response = client.post("/api/v1/writing/works", json={
            "title": "B2D integration story",
            "body": generated["result"]["text"],
            "channel": context["channel"],
            "genre": context["genre"],
            "original_category": context["original_category"],
            "strategy": context["strategy"],
            "configuration": generated["configuration"],
            "model_name": generated["result"]["model"],
        })
        assert saved_response.status_code == 200, saved_response.text
        work_id = saved_response.json()["work_id"]
        read_response = client.get(f"/api/v1/writing/works/{work_id}")
        assert read_response.status_code == 200, read_response.text
        read_final = read_response.json()["configuration"]["final_selection"]
        assert generated["configuration"]["final_selection"] == brief_final
        assert read_final == generated["configuration"]["final_selection"]
        assert read_final["platform_original_tags"] == brief_final["platform_original_tags"]
        assert [(x["feature_namespace"], x["feature_id"]) for x in read_final["selected_features"]] == [
            (x["feature_namespace"], x["feature_id"]) for x in brief_final["selected_features"]
        ]
