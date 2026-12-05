from __future__ import annotations


import sqlite3
from pathlib import Path


from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot



@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Clone the session-isolated test snapshot through SQLite's backup API."""
    source = cd.DB_PATH
    target = tmp_path / "classification-test.sqlite3"
    src = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    return target


def test_history_formal_trial_snapshot_refresh_delete_and_restart(isolated_db: Path):
    formal_result = {
        "strategy": "heat", "eligible": True, "test_mode": False,
        "scope": "isolated", "recommendations": [{"direction": "formal", "features": [{"feature_key": "f1"}],
        "representative_works": [{"title": "work", "evidence_text": "evidence"}]}],
    }
    trial_result = {"strategy": "heat", "eligible": True, "test_mode": True,
                    "scope": "isolated", "recommendations": [{"direction": "trial"}]}
    brief = "# Brief\n\n" + ("evidence 演示。" * 30000)
    formal = cf.save_recommendation("male", "genre-A", "heat", {"channel": "male", "genre": "genre-A"},
                                    formal_result, brief, False)
    trial = cf.save_recommendation("male", "genre-B", "heat", {"channel": "male", "genre": "genre-B"},
                                   trial_result, "# trial", True)
    duplicate = cf.save_recommendation("male", "genre-B", "heat", {"channel": "male"},
                                       trial_result, "# trial", True)

    ids = {row["recommendation_id"] for row in cf.list_recommendations()}
    assert {formal["recommendation_id"], trial["recommendation_id"], duplicate["recommendation_id"]} <= ids
    assert cf.get_recommendation(formal["recommendation_id"])["filters"]["genre"] == "genre-A"
    assert cf.get_recommendation(formal["recommendation_id"])["brief_content"] == brief
    assert cf.get_recommendation(trial["recommendation_id"])["test_mode"] is True

    # A browser refresh or service restart is a new connection to the same file.
    assert cf.list_recommendations()[0]["recommendation_id"] == duplicate["recommendation_id"]
    db = cf.connect()
    db.execute("UPDATE feature_entities SET feature_name='source changed' WHERE feature_key=(SELECT feature_key FROM feature_entities LIMIT 1)")
    db.commit()
    db.close()
    assert cf.get_recommendation(formal["recommendation_id"])["result"] == formal_result

    assert cf.save_recommendation("all", "", "heat", {}, {"recommendations": []}, "", False)
    assert not cf.delete_recommendation(99999999)
    assert cf.delete_recommendation(trial["recommendation_id"])
    assert cf.get_recommendation(trial["recommendation_id"]) is None
    assert all(x["recommendation_id"] != trial["recommendation_id"] for x in cf.list_recommendations())
    db = sqlite3.connect(isolated_db)
    try:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        db.close()


def test_invalid_and_oversized_history_snapshots_are_rejected(isolated_db: Path):
    with pytest.raises(ValueError):
        cf.save_recommendation("male", "", "invalid", {}, {}, "")
    with pytest.raises(ValueError):
        cf.save_recommendation("male", "", "heat", {}, {"large": "x" * 2_000_001}, "")


def test_formal_trial_and_rejected_feature_status_are_isolated(isolated_db: Path):
    db = cf.connect()
    try:
        work = db.execute("SELECT work_pk FROM feature_work_relations GROUP BY work_pk HAVING count(DISTINCT feature_key)>=4 LIMIT 1").fetchone()[0]
        keys = [r[0] for r in db.execute("SELECT feature_key FROM feature_work_relations WHERE work_pk=? ORDER BY feature_key LIMIT 4", (work,))]
        assert len(keys) == 4
        db.execute("UPDATE feature_entities SET judgment_status='rejected'")
        db.execute("UPDATE feature_work_relations SET judgment_status='rejected'")
        db.execute("UPDATE feature_entities SET judgment_status='approved' WHERE feature_key IN (?,?)", keys[:2])
        db.execute("UPDATE feature_entities SET judgment_status='pending' WHERE feature_key=?", (keys[2],))
        db.execute("UPDATE feature_work_relations SET judgment_status='approved' WHERE work_pk=? AND feature_key IN (?,?)", (work, *keys[:2]))
        db.execute("UPDATE feature_work_relations SET judgment_status='pending' WHERE work_pk=? AND feature_key=?", (work, keys[2]))
        db.commit()
    finally:
        db.close()

    formal = cf.recommend("heat", test_mode=False, limit=30)
    trial = cf.recommend("heat", test_mode=True, limit=30)
    formal_keys = {f["feature_key"] for r in formal["recommendations"] for f in r["features"]}
    trial_keys = {f["feature_key"] for r in trial["recommendations"] for f in r["features"]}
    assert formal["eligible"] and set(keys[:2]) <= formal_keys
    assert keys[2] not in formal_keys
    assert trial["test_mode"] and keys[2] in trial_keys
    assert keys[3] not in trial_keys


@pytest.mark.parametrize("strategy", ["heat", "robust", "innovation", "explore"])
def test_all_strategies_apply_joint_review_filter(isolated_db: Path, strategy: str):
    db = cf.connect()
    try:
        row = db.execute("SELECT work_pk,feature_key FROM feature_work_relations LIMIT 1").fetchone()
        work, key = row[0], row[1]
        db.execute("UPDATE feature_entities SET judgment_status='rejected'")
        db.execute("UPDATE feature_work_relations SET judgment_status='rejected'")
        db.execute("UPDATE feature_entities SET judgment_status='approved' WHERE feature_key=?", (key,))
        db.execute("UPDATE feature_work_relations SET judgment_status='approved' WHERE work_pk=? AND feature_key=?", (work, key))
        db.commit()
    finally:
        db.close()
    # Strategy-specific snapshot/threshold gates can make a strategy ineligible;
    # regardless, no rejected or mismatched-status feature may leak into results.
    for test_mode in (False, True):
        result = cf.recommend(strategy, test_mode=test_mode, limit=30)
        returned = {f["feature_key"] for rec in result["recommendations"] for f in rec["features"]}
        assert returned <= {key}


def test_create_brief_does_not_query_unreviewed_features_when_no_recommendation(isolated_db: Path):
    db = cf.connect()
    try:
        db.execute("UPDATE feature_entities SET judgment_status='rejected'")
        db.execute("UPDATE feature_work_relations SET judgment_status='rejected'")
        db.commit()
    finally:
        db.close()
    brief = cf.create_brief({"strategy": "heat", "channel": "male", "test_mode": False})
    assert brief["market_evidence"]["recommendations"] == []

