from __future__ import annotations


import sqlite3
from pathlib import Path


from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot




@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = tmp_path / "feature-adapter-isolated.sqlite3"
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        dest.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    return target


def _sample(db: sqlite3.Connection, quality: str = "auto_accepted") -> dict:
    row = db.execute(
        """SELECT r.relation_id,r.work_pk,r.standard_concept_id
           FROM standard_feature_relations r
           WHERE r.judgment_status='pending' AND r.auto_quality_status=?
           ORDER BY r.relation_id LIMIT 1""", (quality,),
    ).fetchone()
    assert row
    return dict(row)


def _candidates(work_pk: int):
    work = next((x for channel in ("male", "female")
                 for x in cf.resolve_creation_work_scope(channel) if x["work_pk"] == work_pk), None)
    if work is None:
        return cf.creation_feature_candidates([work_pk], channel="male", include_rejection_reasons=True)
    return cf.creation_feature_candidates([work_pk], channel=work["channel"],
        genre=work["unified_genre"], original_category_platform=work["platform"],
        original_category_value=work["original_category"], include_rejection_reasons=True)


def test_manual_approved_and_auto_accepted_have_distinct_authorization(isolated_db: Path):
    db = cf.connect()
    try:
        auto = _sample(db)
        accepted = next((x for x in _candidates(auto["work_pk"])[0]
                         if x["feature_namespace"] == "standard"
                         and x["feature_id"] == auto["standard_concept_id"]), None)
        assert accepted
        assert accepted["authorization_source"] == "auto_accepted"
        assert accepted["judgment_status"] == "pending"
        assert accepted["auto_quality_status"] == "auto_accepted"
        assert accepted["source_dictionary"] and accepted["source_records"]
        assert accepted["evidence_text"]
        db.execute("UPDATE standard_feature_relations SET judgment_status='approved' WHERE relation_id=?",
                   (auto["relation_id"],))
        db.commit()
        approved = next(x for x in _candidates(auto["work_pk"])[0]
                        if x["feature_namespace"] == "standard"
                        and x["feature_id"] == auto["standard_concept_id"])
        assert approved["authorization_source"] == "manual_approved"
    finally:
        db.close()


@pytest.mark.parametrize("quality,expected_reason", [
    ("auto_uncertain", "auto_uncertain"),
])
def test_uncertain_and_legacy_null_are_excluded(isolated_db: Path, quality: str,
                                                expected_reason: str):
    db = cf.connect()
    try:
        row = _sample(db, quality)
        candidates, reasons = _candidates(row["work_pk"])
        assert not any(x["feature_namespace"] == "standard"
                       and x["feature_id"] == row["standard_concept_id"] for x in candidates)
        assert reasons[expected_reason] >= 1
        legacy = _sample(db, "auto_accepted")
        db.execute("UPDATE standard_feature_relations SET auto_quality_status=NULL WHERE relation_id=?",
                   (legacy["relation_id"],))
        db.commit()
        _, reasons = _candidates(legacy["work_pk"])
        assert reasons["legacy_null_quality"] >= 1
    finally:
        db.close()


@pytest.mark.parametrize("mutation,expected_reason", [
    ("auto_rejected", "rejected"),
    ("human_rejected", "rejected"),
    ("invalid_dimension", "invalid_dimension"),
    ("invalid_source_scope", "invalid_source_dictionary_or_scope"),
    ("missing_source_dictionary", "invalid_source_dictionary_or_scope"),
    ("dictionary_version", "dictionary_version_mismatch"),
    ("missing_evidence", "missing_evidence_or_description"),
    ("evidence_identity", "evidence_relation_identity_mismatch"),
    ("bad_offsets", "evidence_span_mismatch"),
    ("bad_hash", "description_hash_mismatch"),
])
def test_auto_accepted_requires_valid_concept_dimension_and_evidence(
        isolated_db: Path, mutation: str, expected_reason: str):
    db = cf.connect()
    try:
        row = _sample(db)
        if mutation == "invalid_dimension":
            db.execute("UPDATE standard_feature_concepts SET dimension='invalid' WHERE standard_concept_id=?",
                       (row["standard_concept_id"],))
        elif mutation == "invalid_source_scope":
            db.execute("UPDATE standard_feature_concepts SET applicability_rule='' WHERE standard_concept_id=?",
                       (row["standard_concept_id"],))
        elif mutation == "dictionary_version":
            db.execute("UPDATE standard_feature_relations SET dictionary_version='unknown' WHERE relation_id=?",
                       (row["relation_id"],))
        elif mutation == "auto_rejected":
            db.execute("UPDATE standard_feature_relations SET auto_quality_status='rejected' WHERE relation_id=?",
                       (row["relation_id"],))
        elif mutation == "human_rejected":
            db.execute("UPDATE standard_feature_relations SET judgment_status='rejected' WHERE relation_id=?",
                       (row["relation_id"],))
        elif mutation == "missing_source_dictionary":
            db.execute("UPDATE standard_feature_concepts SET source_dictionary='' WHERE standard_concept_id=?",
                       (row["standard_concept_id"],))
        elif mutation == "missing_evidence":
            db.execute("DELETE FROM standard_feature_evidence WHERE relation_id=?", (row["relation_id"],))
        elif mutation == "evidence_identity":
            other_concept = db.execute(
                "SELECT standard_concept_id FROM standard_feature_concepts WHERE standard_concept_id<>? LIMIT 1",
                (row["standard_concept_id"],),
            ).fetchone()[0]
            db.execute("UPDATE standard_feature_evidence SET standard_concept_id=? WHERE relation_id=?",
                       (other_concept, row["relation_id"]))
        elif mutation == "bad_offsets":
            db.execute("UPDATE standard_feature_evidence SET evidence_start=evidence_start+1 WHERE relation_id=?",
                       (row["relation_id"],))
        else:
            db.execute("UPDATE standard_feature_evidence SET source_description_hash=? WHERE relation_id=?",
                       ("0" * 64, row["relation_id"]))
        db.commit()
        candidates, reasons = _candidates(row["work_pk"])
        assert not any(x["feature_namespace"] == "standard"
                       and x["feature_id"] == row["standard_concept_id"] for x in candidates)
        assert reasons[expected_reason] >= 1
    finally:
        db.close()


def test_missing_concept_is_rejected_without_name_fallback(isolated_db: Path):
    db = sqlite3.connect(isolated_db)
    db.row_factory = sqlite3.Row
    try:
        row = _sample(db)
        relation = db.execute("SELECT * FROM standard_feature_relations WHERE relation_id=?",
                              (row["relation_id"],)).fetchone()
        source = db.execute("SELECT * FROM standard_feature_relation_sources WHERE relation_id=? LIMIT 1",
                            (row["relation_id"],)).fetchone()
        db.execute("PRAGMA foreign_keys=OFF")
        db.execute(
            """INSERT INTO standard_feature_relations
               (work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,
                dictionary_version,judgment_status,created_at,updated_at,auto_quality_status,auto_quality_reason)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (relation["work_pk"], "missing_concept_id", relation["recognition_source"],
             relation["matching_method"], relation["recognition_version"], relation["dictionary_version"],
             "pending", relation["created_at"], relation["updated_at"], "auto_accepted", "isolated invalid-id test"),
        )
        new_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute(
            "INSERT INTO standard_feature_relation_sources VALUES(?,?,?,?,?,?)",
            (new_id, source["recognition_source"], source["matching_method"],
             source["recognition_version"], source["dictionary_version"], source["created_at"]),
        )
        db.commit()
        candidates, reasons = _candidates(row["work_pk"])
        assert not any(x["feature_id"] == "missing_concept_id" for x in candidates)
        assert reasons["missing_standard_concept"] >= 1
    finally:
        db.close()


def test_relation_to_missing_work_is_excluded(isolated_db: Path):
    db = sqlite3.connect(isolated_db)
    db.row_factory = sqlite3.Row
    try:
        row = _sample(db)
        relation = db.execute("SELECT * FROM standard_feature_relations WHERE relation_id=?",
                              (row["relation_id"],)).fetchone()
        source = db.execute("SELECT * FROM standard_feature_relation_sources WHERE relation_id=? LIMIT 1",
                            (row["relation_id"],)).fetchone()
        db.execute("PRAGMA foreign_keys=OFF")
        missing_work = 99999999
        db.execute(
            """INSERT INTO standard_feature_relations
               (work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,
                dictionary_version,judgment_status,created_at,updated_at,auto_quality_status,auto_quality_reason)
               VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
            (missing_work, relation["standard_concept_id"], relation["recognition_source"],
             relation["matching_method"], relation["recognition_version"], relation["dictionary_version"],
             "pending", relation["created_at"], relation["updated_at"], "auto_accepted", "isolated missing-work test"),
        )
        new_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
        db.execute(
            "INSERT INTO standard_feature_relation_sources VALUES(?,?,?,?,?,?)",
            (new_id, source["recognition_source"], source["matching_method"],
             source["recognition_version"], source["dictionary_version"], source["created_at"]),
        )
        db.commit()
        candidates, reasons = _candidates(missing_work)
        assert not any(x["work_pk"] == missing_work for x in candidates)
        # The shared scope resolver rejects forged work IDs before feature lookup.
        assert not reasons
    finally:
        db.close()


def test_rejected_qc_event_only_blocks_its_exact_work_concept_pair(isolated_db: Path):
    db = cf.connect()
    try:
        row = _sample(db)
        batch_id = db.execute("SELECT batch_id FROM standard_feature_import_batches LIMIT 1").fetchone()[0]
        other_work = db.execute("SELECT work_pk FROM works WHERE work_pk<>? LIMIT 1", (row["work_pk"],)).fetchone()[0]
        db.execute(
            """INSERT INTO standard_feature_auto_qc_events
               (batch_id,work_pk,standard_concept_id,dimension,auto_quality_status,auto_quality_reason,
                recognition_source,matching_method,evidence_text,evidence_start,evidence_end,created_at)
               VALUES(?,?,?,'', 'rejected','unrelated work event','','','',NULL,NULL,'test')""",
            (batch_id, other_work, row["standard_concept_id"]),
        )
        db.commit()
        candidates, _ = _candidates(row["work_pk"])
        assert any(x["feature_namespace"] == "standard"
                   and x["feature_id"] == row["standard_concept_id"] for x in candidates)
        db.execute(
            """INSERT INTO standard_feature_auto_qc_events
               (batch_id,work_pk,standard_concept_id,dimension,auto_quality_status,auto_quality_reason,
                recognition_source,matching_method,evidence_text,evidence_start,evidence_end,created_at)
               VALUES(?,?,?,'', 'rejected','matching invalid event','','','',NULL,NULL,'test')""",
            (batch_id, row["work_pk"], row["standard_concept_id"]),
        )
        db.commit()
        candidates, reasons = _candidates(row["work_pk"])
        assert not any(x["feature_namespace"] == "standard"
                       and x["feature_id"] == row["standard_concept_id"] for x in candidates)
        assert reasons["matching_rejected_qc_event"] >= 1
    finally:
        db.close()


def test_same_name_concepts_remain_distinct_and_namespace_keys_do_not_collide(isolated_db: Path):
    db = cf.connect()
    try:
        pair = db.execute(
            """SELECT c1.standard_concept_id id1,c2.standard_concept_id id2,
                      r1.work_pk work1,r2.work_pk work2,c1.concept_name
               FROM standard_feature_concepts c1
               JOIN standard_feature_concepts c2 ON c1.concept_name=c2.concept_name
                    AND c1.standard_concept_id<c2.standard_concept_id
                    AND c1.source_dictionary<>c2.source_dictionary
               JOIN standard_feature_relations r1 ON r1.standard_concept_id=c1.standard_concept_id
                    AND r1.auto_quality_status='auto_accepted'
               JOIN standard_feature_relations r2 ON r2.standard_concept_id=c2.standard_concept_id
                    AND r2.auto_quality_status='auto_accepted'
               LIMIT 1"""
        ).fetchone()
        assert pair and pair["work1"] != pair["work2"]
        one = _candidates(pair["work1"])[0]
        two = _candidates(pair["work2"])[0]
        assert any(x["feature_id"] == pair["id1"] and x["feature_namespace"] == "standard" for x in one)
        assert any(x["feature_id"] == pair["id2"] and x["feature_namespace"] == "standard" for x in two)

        sample = _sample(db)
        standard = next(x for x in _candidates(sample["work_pk"])[0]
                        if x["feature_namespace"] == "standard"
                        and x["feature_id"] == sample["standard_concept_id"])
        db.execute(
            """INSERT INTO feature_entities(feature_key,feature_name,dimension,definition,judgment_status,created_at,updated_at)
               VALUES(?,?,?,'isolated namespace test','approved','test','test')""",
            (standard["feature_id"], "legacy colliding key", standard["dimension"]),
        )
        db.execute(
            """INSERT INTO feature_work_relations(work_pk,feature_key,evidence_text,source_type,
               judgment_status,created_at,updated_at) VALUES(?,?,?,'test','approved','test','test')""",
            (sample["work_pk"], standard["feature_id"], "legacy evidence"),
        )
        db.commit()
        both = _candidates(sample["work_pk"])[0]
        matches = [x for x in both if x["feature_id"] == standard["feature_id"]]
        assert {x["feature_namespace"] for x in matches} == {"legacy", "standard"}
    finally:
        db.close()


def test_scoped_adapter_filters_by_channel_genre_and_original_category(isolated_db: Path):
    all_male = cf._creator_scope_works("male")
    assert all_male
    genres = [x["unified_genre"] for x in all_male if x["unified_genre"] and x["original_category"]]
    assert genres
    genre = genres[0]
    category = next(x["original_category"] for x in all_male
                    if x["unified_genre"] == genre and x["original_category"])
    exact = cf._creator_scope_works("male", genre, category)
    assert exact and all(x["unified_genre"] == genre and x["original_category"] == category for x in exact)
    candidates = cf.scoped_creation_feature_candidates("male", genre, category)
    allowed_works = {x["work_pk"] for x in exact}
    assert all(x["work_pk"] in allowed_works for x in candidates)


def test_formal_auto_accepted_data_qualifies_on_an_isolated_copy(isolated_db: Path):
    db = cf.connect()
    try:
        rows = db.execute(
            """SELECT DISTINCT work_pk FROM standard_feature_relations
               WHERE auto_quality_status='auto_accepted' AND judgment_status='pending'"""
        ).fetchall()
        candidates, reasons = cf.creation_feature_candidates(
            [row[0] for row in rows], channel="male", include_legacy=False,
            include_rejection_reasons=True
        )
        accepted = [x for x in candidates if x["authorization_source"] == "auto_accepted"]
        assert len(accepted) == 896
        assert len({x["work_pk"] for x in accepted}) == 343
        assert len({x["feature_id"] for x in accepted}) == 282
        assert not any(reasons.get(k, 0) for k in (
            "missing_standard_concept", "invalid_dimension", "invalid_source_dictionary_or_scope",
            "missing_work", "dictionary_version_mismatch", "unknown_dictionary_version",
            "missing_matching_relation_source", "missing_evidence_or_description",
            "evidence_relation_identity_mismatch", "evidence_span_mismatch",
            "description_hash_mismatch", "matching_rejected_qc_event",
        ))
        assert db.execute(
            "SELECT count(*) FROM standard_feature_relations WHERE auto_quality_status='auto_accepted' AND judgment_status='pending'"
        ).fetchone()[0] == 896
    finally:
        db.close()
