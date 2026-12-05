from __future__ import annotations


import sqlite3
from pathlib import Path


from webapp import classification_data as cd
from webapp import content_features as cf
import pytest
pytestmark = pytest.mark.local_snapshot




@pytest.fixture
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = tmp_path / "batch-a-scope.sqlite3"
    dest = sqlite3.connect(target)
    try:
        source.backup(dest)
    finally:
        source.close()
        dest.close()
    monkeypatch.setattr(cd, "DB_PATH", target)
    monkeypatch.setattr(cf.cd, "DB_PATH", target)
    return target


def test_channel_topic_field_and_category_identity_are_shared(isolated_db: Path):
    male = cf.resolve_creation_work_scope("male")
    female = cf.resolve_creation_work_scope("female")
    assert male and female
    assert all(x["channel"] == "male" and x["unified_genre"] for x in male)
    assert all(x["channel"] == "female" and x["unified_genre"] for x in female)
    # All rows are one per work_pk; raw category identity is platform-qualified.
    assert len({x["work_pk"] for x in male}) == len(male)
    assert len({x["work_pk"] for x in female}) == len(female)
    assert all(x["original_category_platform"] == x["platform"] for x in male + female)
    assert all("classification_status" in x and "appearance_id" in x for x in male + female)


def test_options_direction_counts_reconcile_to_exact_scope(isolated_db: Path):
    result = cf.writing_options("male")
    scope = cf.resolve_creation_work_scope("male")
    for genre in result["direction_candidates"]:
        rows = [x for x in scope if x["unified_genre"] == genre["genre"]]
        assert len({x["work_pk"] for x in rows}) == genre["eligible_work_count"]
        for category in genre["original_categories"]:
            matching = [x for x in rows
                        if x["original_category_platform"] == category["platform"]
                        and x["original_category_value"] == category["value"]]
            assert len({x["work_pk"] for x in matching}) == category["eligible_work_count"]


def test_candidate_function_rejects_out_of_scope_work_ids(isolated_db: Path):
    male = cf.resolve_creation_work_scope("male")
    female_ids = {x["work_pk"] for x in cf.resolve_creation_work_scope("female")}
    foreign = next(iter(female_ids))
    candidates = cf.creation_feature_candidates([foreign], channel="male")
    assert not candidates
    assert foreign not in {x["work_pk"] for x in male}


@pytest.mark.parametrize("namespace,entity,relation,quality,expected", [
    ("standard", None, "pending", "auto_accepted", "auto_accepted"),
    ("standard", None, "approved", "auto_accepted", "manual_approved"),
    ("standard", None, "pending", "auto_uncertain", "auto_uncertain"),
    ("standard", None, "rejected", "auto_accepted", "rejected"),
    ("standard", None, "pending", "rejected", "rejected"),
    ("standard", None, "pending", None, "legacy_null_quality"),
])
def test_formal_authorization_state_precedence(namespace, entity, relation, quality, expected):
    assert cf._candidate_authorization_source(namespace, entity, relation, quality) == expected


def test_rejected_qc_event_overrides_auto_acceptance():
    # Event precedence is applied before concept/evidence qualification.
    assert cf._standard_candidate_qualification({}, rejected_event=True) == (
        False, "matching_rejected_qc_event"
    )
