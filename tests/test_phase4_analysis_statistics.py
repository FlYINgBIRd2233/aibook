from __future__ import annotations


import sqlite3
from pathlib import Path

from analysis import descriptive
from webapp import classification_data as cd
import pytest
pytestmark = pytest.mark.local_snapshot



def test_analysis_distributions_use_unique_works_and_keep_empty_states(tmp_path: Path, monkeypatch):
    target = tmp_path / "analysis-isolated.sqlite3"
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", target)

    scope = descriptive.workbench()
    genres = descriptive.genres()
    tags = descriptive.tags(limit=20)
    assert scope["sample_count"] == 3548
    assert genres["sample_count"] == scope["sample_count"]
    assert sum(x["work_count"] for x in genres["platform_distribution"]) == scope["sample_count"]
    assert sum(x["work_count"] for x in genres["gender_distribution"]) == scope["sample_count"]
    assert sum(x["work_count"] for x in scope["word_count_distribution"]) == scope["sample_count"]
    assert sum(x["work_count"] for x in scope["serial_status_distribution"]) == scope["sample_count"]
    assert all(x["work_count"] <= x["denominator"] for x in genres["category_l1"] + genres["category_l2"])
    assert len(tags["items"]) == 20
    assert tags["items"] == sorted(tags["items"], key=lambda x: (-x["work_count"], x["platform_code"], x["name"]))

    empty = descriptive.workbench(platform="not-a-platform")
    empty_genres = descriptive.genres(platform="not-a-platform")
    assert empty["sample_count"] == empty_genres["sample_count"] == 0
    assert empty["rank_appearance_count"] == 0
    assert not any(x["work_count"] for x in empty_genres["platform_distribution"])
