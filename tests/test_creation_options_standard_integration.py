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
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = tmp_path / "creator-standard-options.sqlite3"
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    return target


def _scoped_options():
    works = cf._creator_scope_works("male")
    candidates = cf.creation_feature_candidates(
        [item["work_pk"] for item in works], channel="male", include_legacy=False
    )
    work_pks = {item["work_pk"] for item in candidates}
    first = next(item for item in works if item["work_pk"] in work_pks)
    return first["unified_genre"], first["original_category_platform"], first["original_category"], cf.writing_options(
        "male", first["unified_genre"], first["original_category"],
        original_category_platform=first["original_category_platform"]
    )


def test_options_endpoint_returns_scoped_standard_candidates(isolated_db: Path):
    genre, category_platform, category, scope = _scoped_options()
    feature = next(x for x in scope["features"] if x["feature_namespace"] == "standard")
    assert feature["feature_id"]
    assert feature["dimension"]
    assert feature["source_dictionary"]
    assert feature["evidence_text"]
    assert feature["authorization_source"] in {"auto_accepted", "manual_approved"}
    assert feature["work_count"] >= 1

    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/options", json={
            "channel": "male", "genre": genre, "original_category": category,
            "original_category_platform": category_platform,
        })
    assert response.status_code == 200, response.text
    api_features = response.json()["features"]
    assert any(x["feature_namespace"] == "standard" and x["feature_id"] == feature["feature_id"]
               for x in api_features)
    actual = next(x for x in api_features if x["feature_namespace"] == "standard"
                  and x["feature_id"] == feature["feature_id"])
    assert {"feature_id", "feature_namespace", "feature_name", "dimension", "source_dictionary",
            "work_pk", "evidence_text", "evidence_start", "evidence_end", "source_type",
            "judgment_status", "auto_quality_status", "authorization_source"} <= actual.keys()
    assert actual["judgment_status"] == "pending" and actual["auto_quality_status"] == "auto_accepted"

    # Omitted platform remains backward compatible with category-value scope.
    with TestClient(api.app) as client:
        legacy = client.post("/api/v1/writing/options", json={
            "channel": "male", "genre": genre, "original_category": category,
        })
    assert legacy.status_code == 200, legacy.text
    assert legacy.json()["sample_size"] >= scope["sample_size"]
    assert any(x["feature_namespace"] == "standard" for x in legacy.json()["features"])


def test_original_category_platform_identity_and_legacy_omission(isolated_db: Path):
    source = next(w for w in cf._creator_scope_works("male")
                  if w["original_category_platform"] == "qimao")
    genre = source["unified_genre"]
    category = source["original_category"]
    source_platform = source["original_category_platform"]
    source_gender = source["gender"]
    other_platform = "fanqie"
    before_source = cf.writing_options("male", genre, category,
                                      original_category_platform=source_platform)["sample_size"]
    before_other = cf.writing_options("male", genre, category,
                                      original_category_platform=other_platform)["sample_size"]

    db = cf.connect()
    try:
        db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,?,?)",
                   ("platform-identity.csv", other_platform, "2026", 1, "[]"))
        import_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        work_pk = db.execute(
            "INSERT INTO works(platform,platform_work_id,title,gender,original_category,original_tags,description,first_imported_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (other_platform, "platform-identity-synthetic", "synthetic", source_gender, category,
             "[]", "synthetic description", "2026", "2026"),
        ).lastrowid
        classification = json.dumps({
            "channel": "male", "unified_category_l1": genre,
            "unified_category_l2": genre, "classification_status": cd.dictionary()["statuses"]["matched"],
        }, ensure_ascii=False)
        db.execute(
            "INSERT INTO appearances(import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) "
            "VALUES(?,?,?,?,?,?,?)",
            (import_id, "sheet", 1, other_platform,
             json.dumps({"work_id": "platform-identity-synthetic"}), "{}", classification),
        )
        db.commit()
    finally:
        db.close()

    strict_source = cf.writing_options("male", genre, category,
                                       original_category_platform=source_platform)
    strict_other = cf.writing_options("male", genre, category,
                                      original_category_platform=other_platform)
    legacy = cf.writing_options("male", genre, category)
    assert strict_source["sample_size"] == before_source
    assert strict_other["sample_size"] == before_other + 1
    assert legacy["sample_size"] == before_source + before_other + 1

    with TestClient(api.app) as client:
        source_response = client.post("/api/v1/writing/options", json={
            "channel": "male", "genre": genre, "original_category": category,
            "original_category_platform": source_platform,
        })
        other_response = client.post("/api/v1/writing/options", json={
            "channel": "male", "genre": genre, "original_category": category,
            "original_category_platform": other_platform,
        })
        legacy_response = client.post("/api/v1/writing/options", json={
            "channel": "male", "genre": genre, "original_category": category,
        })
    assert source_response.json()["sample_size"] == before_source
    assert other_response.json()["sample_size"] == before_other + 1
    assert legacy_response.json()["sample_size"] == before_source + before_other + 1
    assert work_pk in {w["work_pk"] for w in cf.resolve_creation_work_scope(
        "male", genre, other_platform, category
    )}


def test_generate_authorizes_standard_identity_and_preserves_auto_pending(isolated_db: Path,
                                                                          monkeypatch: pytest.MonkeyPatch):
    genre, category_platform, category, options = _scoped_options()
    standard = next(x for x in options["features"] if x["feature_namespace"] == "standard")
    standard_work = next(x for x in cf.creation_feature_candidates(
        [w["work_pk"] for w in cf._creator_scope_works("male", genre, category, category_platform)],
        channel="male", genre=genre, original_category_platform=category_platform,
        original_category_value=category, include_legacy=False,
    ) if x["feature_id"] == standard["feature_id"])
    config = {"channel": "male", "genre": genre,
              "original_category": category, "original_category_platform": category_platform,
              "strategy": "heat",
              "target_length": 600, "original_tags": [], "selected_dimensions": [],
              "features": [{"feature_id": standard["feature_id"], "feature_namespace": "standard"}]}
    calls = []
    monkeypatch.setattr(api, "_WRITING_REQUESTS", {})
    monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
    monkeypatch.setattr(api, "register_deepseek_provider", lambda service: None)
    monkeypatch.setattr(api.ai_service, "run", lambda action, **kwargs: calls.append((action, kwargs)) or {
        "status": "complete", "result": {"text": "x" * 500, "model": "stub"}
    })
    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/generate", json={"configuration": config})
    assert response.status_code == 200, response.text
    sent = calls[0][1]["configuration_data"]
    assert sent["features"] == [{"name": standard["feature_name"],
                                  "dimension": standard["dimension"],
                                  "feature_id": standard["feature_id"],
                                  "feature_namespace": "standard"}]
    assert sent["selected_feature_context"][0]["feature_namespace"] == "standard"
    assert sent["selected_feature_context"][0]["source_dictionary"] == standard["source_dictionary"]
    assert sent["structured_brief"]["original_category_platform"] == category_platform
    from analysis.deepseek_provider import _prompt
    prompt = _prompt(sent, "keep the user's confirmed feature set")
    assert standard["feature_id"] in prompt[1]["content"]
    assert '"feature_namespace":"standard"' in prompt[1]["content"]
    assert "keep the user's confirmed feature set" in prompt[1]["content"]
    assert standard_work["judgment_status"] == "pending"
    assert standard_work["auto_quality_status"] == "auto_accepted"


def test_generate_authorizes_standard_manual_approved(isolated_db: Path,
                                                     monkeypatch: pytest.MonkeyPatch):
    genre, category_platform, category, options = _scoped_options()
    standard = next(x for x in options["features"] if x["feature_namespace"] == "standard")
    db = cf.connect()
    try:
        db.execute("UPDATE standard_feature_relations SET judgment_status='approved' "
                   "WHERE standard_concept_id=? AND work_pk=?",
                   (standard["feature_id"], standard["work_pk"]))
        db.commit()
    finally:
        db.close()
    config = {"channel": "male", "genre": genre, "original_category": category,
              "original_category_platform": category_platform, "strategy": "heat", "target_length": 600, "features": [
                  {"feature_id": standard["feature_id"], "feature_namespace": "standard"}]}
    calls = []
    monkeypatch.setattr(api, "_WRITING_REQUESTS", {})
    monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
    monkeypatch.setattr(api, "register_deepseek_provider", lambda service: None)
    monkeypatch.setattr(api.ai_service, "run", lambda action, **kwargs: calls.append(kwargs) or {
        "status": "complete", "result": {"text": "x" * 500, "model": "stub"}
    })
    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/generate", json={"configuration": config})
    assert response.status_code == 200, response.text
    context = calls[0]["configuration_data"]["selected_feature_context"][0]
    assert context["feature_namespace"] == "standard"
    assert context["authorization_source"] == "manual_approved"


def test_generate_rejects_standard_feature_from_another_genre_scope(isolated_db: Path,
                                                                   monkeypatch: pytest.MonkeyPatch):
    works = cf._creator_scope_works("male")
    candidates = cf.creation_feature_candidates([x["work_pk"] for x in works], channel="male", include_legacy=False)
    by_work = {x["work_pk"]: x for x in works}
    by_scope = {}
    for candidate in candidates:
        work = by_work[candidate["work_pk"]]
        key = (work["unified_genre"], work["original_category_platform"], work["original_category"])
        by_scope.setdefault(key, set()).add(candidate["feature_id"])
    scopes = list(by_scope.items())
    selected = None
    for (genre_a, platform_a, category_a), ids_a in scopes:
        for (genre_b, platform_b, category_b), ids_b in scopes:
            foreign = next(iter(ids_b - ids_a), None) if (genre_a, platform_a, category_a) != (genre_b, platform_b, category_b) else None
            if foreign:
                selected = (genre_a, platform_a, category_a, foreign)
                break
        if selected:break
    assert selected
    genre, category_platform, category, foreign_id = selected
    config = {"channel": "male", "genre": genre, "original_category": category,
              "original_category_platform": category_platform, "strategy": "heat", "target_length": 600,
              "features": [{"feature_id": foreign_id, "feature_namespace": "standard"}]}
    called = []
    monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
    monkeypatch.setattr(api.ai_service, "run", lambda *a, **k: called.append(True))
    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/generate", json={"configuration": config})
    assert response.status_code == 422
    assert not called


def test_female_options_do_not_receive_male_standard_candidates(isolated_db: Path):
    options = cf.writing_options("female")
    assert not any(x["feature_namespace"] == "standard" for x in options["features"])


@pytest.mark.parametrize("feature", [
    {"feature_key": "bad-standard-id"},
    {"feature_id": "bad-standard-id", "feature_namespace": "standard"},
    {"feature_id": "anything", "feature_namespace": "unknown"},
])
def test_generate_rejects_invalid_or_ambiguous_namespaced_identity(isolated_db: Path,
                                                                  monkeypatch: pytest.MonkeyPatch,
                                                                  feature: dict):
    genre, category_platform, category, options = _scoped_options()
    standard = next(x for x in options["features"] if x["feature_namespace"] == "standard")
    config = {"channel": "male", "genre": genre,
              "original_category": category, "original_category_platform": category_platform,
              "strategy": "heat",
              "target_length": 600, "original_tags": [], "features": [feature]}
    called = []
    monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
    monkeypatch.setattr(api.ai_service, "run", lambda *a, **k: called.append(True))
    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/generate", json={"configuration": config})
    assert response.status_code == 422
    assert not called


@pytest.mark.parametrize("quality", ["auto_uncertain", None, "rejected"])
def test_generate_rejects_non_candidate_standard_quality_state(isolated_db: Path,
                                                              monkeypatch: pytest.MonkeyPatch,
                                                              quality: str | None):
    db = cf.connect()
    try:
        relation = db.execute(
            "SELECT work_pk,standard_concept_id FROM standard_feature_relations "
            "WHERE judgment_status='pending' AND auto_quality_status='auto_accepted' LIMIT 1"
        ).fetchone()
        assert relation
        if quality == "rejected":
            db.execute("UPDATE standard_feature_relations SET auto_quality_status='rejected' "
                       "WHERE work_pk=? AND standard_concept_id=?",
                       (relation["work_pk"], relation["standard_concept_id"]))
        else:
            db.execute("UPDATE standard_feature_relations SET auto_quality_status=? "
                       "WHERE work_pk=? AND standard_concept_id=?",
                       (quality, relation["work_pk"], relation["standard_concept_id"]))
        db.commit()
        work = next(x for x in cf._creator_scope_works("male") if x["work_pk"] == relation["work_pk"])
    finally:
        db.close()
    config = {"channel": "male", "genre": work["unified_genre"],
              "original_category": work["original_category"],
              "original_category_platform": work["original_category_platform"], "strategy": "heat",
              "target_length": 600, "features": [{"feature_id": relation["standard_concept_id"],
                                                     "feature_namespace": "standard"}]}
    called = []
    monkeypatch.setattr(api, "deepseek_configuration", lambda: {"api_key": "mock-key"})
    monkeypatch.setattr(api.ai_service, "run", lambda *a, **k: called.append(True))
    with TestClient(api.app) as client:
        response = client.post("/api/v1/writing/generate", json={"configuration": config})
    assert response.status_code == 422
    assert not called


def test_brief_accepts_only_final_namespaced_standard_selection(isolated_db: Path):
    genre, category_platform, category, options = _scoped_options()
    standard = next(x for x in options["features"] if x["feature_namespace"] == "standard")
    payload = {"channel": "male", "genre": genre,
               "original_category": category, "original_category_platform": category_platform,
               "strategy": "heat",
               "selected_features": [{"feature_id": standard["feature_id"],
                                       "feature_namespace": "standard"}]}
    brief = cf.create_brief(payload)
    assert brief["goal"]["original_category_platform"] == category_platform
    with TestClient(api.app) as client:
        response = client.post("/api/v1/recommendations/brief", json=payload)
    assert response.status_code == 200, response.text
    assert response.json()["goal"]["original_category_platform"] == category_platform
    assert brief["selected_features"] == [{"feature_id": standard["feature_id"],
                                           "feature_namespace": "standard",
                                           "name": standard["feature_name"],
                                           "dimension": standard["dimension"],
                                           "source_dictionary": standard["source_dictionary"],
                                           "authorization_source": standard["authorization_source"]}]
    payload["selected_features"] = [{"feature_id": standard["feature_id"],
                                     "feature_namespace": "legacy"}]
    with pytest.raises(ValueError):
        cf.create_brief(payload)


@pytest.mark.parametrize("strategy", ["heat", "robust", "innovation", "explore"])
def test_options_recommendation_snapshot_wraps_strategy_branch(isolated_db: Path, strategy: str):
    genre, platform, category, _ = _scoped_options()
    options = cf.writing_options("male", genre, category, strategy=strategy,
                                 original_category_platform=platform)
    snapshot = options["recommendation_snapshot"]
    current = options["strategy_recommendations"]
    assert snapshot["creation_context"] == {
        "channel": "male", "genre": genre, "original_category": category,
        "original_category_platform": platform, "strategy": strategy,
    }
    assert snapshot["sample_metadata"]["strategy"] == strategy
    assert snapshot["sample_metadata"]["sample_size"] == options["sample_size"]
    assert snapshot["sample_metadata"]["status"] == current["status"]
    assert len(snapshot["original_tags"]) == len(current["tag_recommendations"])
    for wrapped, original in zip(snapshot["original_tags"], current["tag_recommendations"]):
        assert wrapped["platform"] == original["platform"]
        assert wrapped["tag"] == original.get("tag_name", original["name"])
        assert wrapped["support_count"] == original["support_count"]
        assert all(wrapped.get(k) == v for k, v in original.items())
    assert snapshot["feature_recommendations"] == current["feature_recommendations"]
    assert sum(len(items) for items in snapshot["standard_features"].values()) == sum(
        item["feature_namespace"] == "standard" for item in current["feature_recommendations"]
    )
    assert set(snapshot["standard_features"]) == set(cf.STANDARD_CREATION_DIMENSIONS)
    assert options["recommendation_legacy"] is True
    assert isinstance(options["recommendation"], dict)


def test_options_snapshot_does_not_derive_from_legacy_recommendation(isolated_db: Path,
                                                                       monkeypatch: pytest.MonkeyPatch):
    genre, platform, category, _ = _scoped_options()
    legacy = {"eligible": False, "reason": "legacy sentinel", "recommendations": []}
    monkeypatch.setattr(cf, "recommend", lambda *args, **kwargs: legacy)
    options = cf.writing_options("male", genre, category, strategy="heat",
                                 original_category_platform=platform)
    assert options["recommendation"] == legacy
    assert [x["platform"] for x in options["recommendation_snapshot"]["original_tags"]] == [x["platform"] for x in options["strategy_recommendations"]["tag_recommendations"]]
    assert [x["tag"] for x in options["recommendation_snapshot"]["original_tags"]] == [x.get("tag_name", x["name"]) for x in options["strategy_recommendations"]["tag_recommendations"]]
    assert options["recommendation_snapshot"]["feature_recommendations"] == options["strategy_recommendations"]["feature_recommendations"]



def test_nested_generate_prompt_and_saved_selection_match_final_selection(isolated_db: Path, monkeypatch: pytest.MonkeyPatch):
    genre, platform, category, options = _scoped_options()
    feature = next(x for x in options["features"] if x["feature_namespace"] == "standard")
    tag = options["original_tags"][0]
    chosen_tags=[{"platform":tag["platform"],"tag":tag["name"]}]
    chosen_features=[{"feature_namespace":"standard","feature_id":feature["feature_id"],"dimension":feature["dimension"]}]
    selected={"platform_original_tags":chosen_tags,"selected_features":chosen_features,"selected_dimensions":[feature["dimension"]]}
    context={"channel":"male","genre":genre,"original_category":category,"original_category_platform":platform,"strategy":"heat","target_length":500}
    calls=[]
    monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    monkeypatch.setattr(api.ai_service,"run",lambda action,**kwargs: calls.append(kwargs) or {"status":"complete","result":{"text":"x"*400,"model":"mock"}})
    with TestClient(api.app) as client:
        response=client.post("/api/v1/writing/generate",json={"creation_context":context,"recommendation_snapshot":{"forged":True},"final_selection":selected,"user_prompt":"retain my ending"})
    assert response.status_code==200,response.text
    received=calls[0]["configuration_data"]
    brief=received["structured_brief"]
    assert brief["final_selection"]["platform_original_tags"]==chosen_tags
    assert brief["final_selection"]["selected_features"][0]["feature_id"]==feature["feature_id"]
    assert brief["final_selection"]["selected_features"][0]["feature_namespace"]=="standard"
    assert brief["user_prompt"]=="retain my ending"
    assert brief["target_length"]==500
    assert received["recommendation_snapshot"]=={"forged":True}
    assert response.json()["configuration"]["final_selection"]==brief["final_selection"]
