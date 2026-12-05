from __future__ import annotations


import json
import sqlite3
from pathlib import Path


from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot




@pytest.fixture
def isolated_strategy_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = tmp_path / "creation-strategy-materials.sqlite3"
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        source.close()
        dest.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    works = cf._creator_scope_works("male")
    grouped = {}
    for work in works:
        grouped.setdefault((work["unified_genre"], work["original_category"], work["platform"]), []).append(work)
    candidate_scopes = {}
    for (genre, category, platform), items in grouped.items():
        candidate_scopes.setdefault((genre, category), []).append((platform, items))
    (genre, category), platform_groups = next((scope, groups) for scope, groups in candidate_scopes.items()
                                               if len(groups) > 1 and any(len(items) >= 8 for _, items in groups))
    platform, platform_items = next((platform, items) for platform, items in platform_groups if len(items) >= 8)
    selected = platform_items[:8]
    other_platform_work = next(item for other_platform, items in platform_groups if other_platform != platform for item in items)
    scope = (genre, category)
    scope_work_pks = {work["work_pk"] for work in works
                      if work["unified_genre"] == genre and work["original_category"] == category}
    db = cf.connect()
    try:
        db.executemany("DELETE FROM rank_appearances WHERE work_pk=?", [(work_pk,) for work_pk in scope_work_pks])
        for idx, work in enumerate(selected):
            tags = ["common"]
            if idx < 5:
                tags.append("supported_mid")
            if idx < 2:
                tags.append("supported_rare")
            if idx >= 6:
                tags.append("new_only")
            if idx in (0, 6):
                tags.append("innovation_rare")
            if idx == 0:
                tags.append("source_identity_probe")
            for tag_idx in range(6):
                if idx < 8 - tag_idx:
                    tags.append(f"candidate_{tag_idx}")
            db.execute("UPDATE works SET original_tags=? WHERE work_pk=?",
                       (json.dumps(tags, ensure_ascii=False), work["work_pk"]))
        other_row = db.execute("SELECT original_tags FROM works WHERE work_pk=?", (other_platform_work["work_pk"],)).fetchone()
        try: other_tags = json.loads(other_row[0] or "[]")
        except (TypeError, ValueError): other_tags = []
        if "source_identity_probe" not in other_tags: other_tags.append("source_identity_probe")
        db.execute("UPDATE works SET original_tags=? WHERE work_pk=?",
                   (json.dumps(other_tags, ensure_ascii=False), other_platform_work["work_pk"]))
        db.commit()
        base_rank = db.execute("SELECT batch_id,import_id,source_sheet,source_row FROM rank_appearances LIMIT 1").fetchone()
        for idx, ident in enumerate([x["work_pk"] for x in selected]):
            if idx < 6:
                db.execute("""INSERT INTO rank_appearances
                    (work_pk,batch_id,import_id,board_name,board_type,board_period,rank_position,captured_at,source_sheet,source_row,rank_category,channel)
                    VALUES(?,?,?,'synthetic-hot','non_new_book','synthetic-period',?,?,?,?,'non_new_book','male')""",
                    (ident, base_rank[0], base_rank[1], str(idx + 1), "2026-11-01", base_rank[2], base_rank[3]))
            if idx >= 4:
                db.execute("""INSERT INTO rank_appearances
                    (work_pk,batch_id,import_id,board_name,board_type,board_period,rank_position,captured_at,source_sheet,source_row,rank_category,channel)
                    VALUES(?,?,?,'synthetic-new','new_book','synthetic-period',?,?,?,?,'new_book','male')""",
                    (ident, base_rank[0], base_rank[1], str(idx + 1), "2026-11-01", base_rank[2], base_rank[3]))
        db.commit()
    finally:
        db.close()

    ids = [x["work_pk"] for x in selected]
    rows = []
    for ident in ids:
        rows.append(_candidate("concept-common", "常见元素", ident, "shared.docx"))
    for ident in ids[:5]:
        rows.append(_candidate("concept-mid", "中等覆盖", ident, "mid.docx"))
    for ident in ids[:2]:
        rows.append(_candidate("concept-rare", "有支持的少见元素", ident, "rare.docx"))
        rows.append(_candidate("concept-rare-other-word", "有支持的少见元素", ident, "another-word.docx"))
    for ident in ids[6:8]:
        rows.append(_candidate("concept-new", "新入榜线索", ident, "new.docx"))
    for ident in (ids[0], ids[6]):
        rows.append(_candidate("concept-innovation", "跨榜有支持元素", ident, "innovation.docx"))
    monkeypatch.setattr(cf, "creation_feature_candidates", lambda work_pks, **kwargs:
                        [x for x in rows if x["work_pk"] in set(work_pks)])
    monkeypatch.setattr(cf, "recommend", lambda *a, **k: {"strategy": k.get("strategy", a[0] if a else "heat"),
                        "eligible": False, "recommendations": [], "reason": "legacy fixture"})

    return scope, selected, scope_work_pks


def _candidate(concept_id, name, work_pk, source):
    return {"feature_id": concept_id, "feature_namespace": "standard", "feature_name": name,
            "dimension": "核心设定", "source_dictionary": source, "work_pk": work_pk,
            "evidence_text": "evidence", "evidence_start": 0, "evidence_end": 8,
            "source_type": "test", "judgment_status": "pending",
            "auto_quality_status": "auto_accepted", "authorization_source": "auto_accepted",
            "platform": "qidian", "title": str(work_pk)}


def _run(scope, strategy):
    return cf.writing_options("male", scope[0], scope[1], strategy=strategy)


def test_heat_uses_scoped_tag_and_standard_feature_coverage(isolated_strategy_db):
    scope, _, _ = isolated_strategy_db
    result = _run(scope, "heat")["strategy_recommendations"]
    assert result["status"] == "available"
    assert result["tag_recommendations"][0]["support_count"] == max(x["support_count"] for x in result["tag_recommendations"])
    assert any(x["tag_name"] == "common" and x["support_count"] == 6 for x in result["tag_recommendations"])
    assert len(result["tag_recommendations"]) > 4
    assert result["feature_recommendations"][0]["feature_id"] == "concept-common"
    assert all(x["feature_namespace"] == "standard" for x in result["feature_recommendations"])


def test_same_name_different_word_sources_keep_independent_concept_ids(isolated_strategy_db):
    scope, _, _ = isolated_strategy_db
    result = _run(scope, "heat")
    same_name = [x for x in result["features"] if x["feature_name"] == "有支持的少见元素"]
    assert {(x["feature_id"], x["feature_namespace"], x["source_dictionary"]) for x in same_name} == {
        ("concept-rare", "standard", "rare.docx"),
        ("concept-rare-other-word", "standard", "another-word.docx"),
    }


def test_same_original_tag_text_keeps_platform_identity(isolated_strategy_db):
    scope, _, _ = isolated_strategy_db
    options = _run(scope, "heat")
    choices = [item for item in options["original_tags"] if item["name"] == "source_identity_probe"]
    assert len(choices) == 2
    assert len({item["tag_id"] for item in choices}) == 2
    assert len({item["platform"] for item in choices}) == 2


def test_innovation_uses_supported_but_lower_coverage_candidates(isolated_strategy_db):
    scope, _, _ = isolated_strategy_db
    result = _run(scope, "innovation")["strategy_recommendations"]
    assert result["status"] == "available"
    # Works present on both synthetic boards count once in the combined sample,
    # while their two board-source counts remain visible.
    assert result["ranked_unique_work_count"] == 8
    assert result["source_rank_work_counts"] == {"non_new_book": 6, "new_book": 4}
    assert any(x["tag_name"] == "innovation_rare" for x in result["tag_recommendations"])
    rare = next(x for x in result["feature_recommendations"] if x["feature_id"] == "concept-innovation")
    assert rare["support_count"] >= 2
    assert rare["source_rank_work_counts"] == {"non_new_book": 1, "new_book": 1}
    assert rare["support_count"] == 2


def test_robust_uses_current_popular_board_works_in_selected_scope(isolated_strategy_db):
    scope, selected, _ = isolated_strategy_db
    result = _run(scope, "robust")["strategy_recommendations"]
    assert result["rank_categories"] == ["non_new_book"]
    assert result["ranked_unique_work_count"] == 6
    assert all(x["source_rank_categories"] == ["non_new_book"] for x in result["tag_recommendations"])
    assert all(x["source_rank_categories"] == ["non_new_book"] for x in result["feature_recommendations"])


def test_explore_prioritizes_supported_new_ranked_work_materials(isolated_strategy_db):
    scope, _, _ = isolated_strategy_db
    result = _run(scope, "explore")["strategy_recommendations"]
    assert result["rank_categories"] == ["new_book"]
    assert result["ranked_unique_work_count"] == 4
    assert any(x["tag_name"] == "new_only" for x in result["tag_recommendations"])
    assert any(x["feature_id"] == "concept-new" for x in result["feature_recommendations"])


@pytest.mark.parametrize("strategy", ["heat", "robust", "innovation", "explore"])
def test_missing_configured_rank_source_returns_insufficient_without_fallback(isolated_strategy_db,
                                                                             strategy: str):
    scope, selected, scope_work_pks = isolated_strategy_db
    db = cf.connect()
    try:
        db.executemany("DELETE FROM rank_appearances WHERE work_pk=?", [(work_pk,) for work_pk in scope_work_pks])
        db.commit()
    finally:
        db.close()
    result = _run(scope, strategy)["strategy_recommendations"]
    assert result["status"] == "insufficient_data"
    assert not result["tag_recommendations"] and not result["feature_recommendations"]


def test_missing_or_other_scope_candidate_is_not_filled_from_another_genre(isolated_strategy_db):
    scope, selected, _ = isolated_strategy_db
    result = _run(scope, "heat")
    scoped_ids = {x["work_pk"] for x in selected}
    assert all(x["work_pk"] in scoped_ids for x in cf.creation_feature_candidates(
        list(scoped_ids), channel="male", genre=scope[0],
        original_category_platform=selected[0]["platform"], original_category_value=scope[1]))
    no_sample = cf.writing_options("male", "__missing_genre__", "__missing_category__", strategy="heat")
    assert no_sample["sample_size"] == 0
    assert no_sample["strategy_recommendations"]["status"] == "insufficient_data"
    assert result["strategy_recommendations"]["tag_recommendations"]


def test_recommendation_scope_is_recomputed_for_channel_genre_and_category(isolated_strategy_db):
    _, _, _ = isolated_strategy_db
    male_works = cf._creator_scope_works("male")
    female_works = cf._creator_scope_works("female")
    male_scopes = {}
    for work in male_works:
        male_scopes.setdefault((work["unified_genre"], work["original_category"]), []).append(work)
    scopes = [key for key, works in male_scopes.items() if len(works) >= 1]
    assert len(scopes) >= 2
    selected = scopes[0]
    different_genre = next(key for key in scopes if key[0] != selected[0])
    same_genre_other_category = next((key for key in scopes if key[0] == selected[0] and key[1] != selected[1]), None)
    assert same_genre_other_category is not None

    for genre, category in (selected, different_genre):
        options = cf.writing_options("male", genre, category, strategy="heat")
        assert options["sample_size"] == len(male_scopes[(genre, category)])
    if same_genre_other_category:
        genre, category = same_genre_other_category
        options = cf.writing_options("male", genre, category, strategy="heat")
        assert options["sample_size"] == len(male_scopes[(genre, category)])

    female_scope = next((work for work in female_works if work["unified_genre"] and work["original_category"]), None)
    assert female_scope is not None
    options = cf.writing_options("female", female_scope["unified_genre"], female_scope["original_category"], strategy="heat")
    expected = sum(work["unified_genre"] == female_scope["unified_genre"]
                   and work["original_category"] == female_scope["original_category"]
                   for work in female_works)
    assert options["sample_size"] == expected
