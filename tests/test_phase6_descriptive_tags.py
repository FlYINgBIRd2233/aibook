
from __future__ import annotations

import sqlite3
from pathlib import Path

from analysis import descriptive
from webapp import classification_data as cd
import pytest
pytestmark = pytest.mark.local_snapshot



def test_phase6_tag_analytics_uses_scoped_operational_filter_and_global_work_ids(tmp_path: Path, monkeypatch):
    isolated = tmp_path / "phase6-tags.sqlite3"
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(isolated)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", isolated)

    assert descriptive._analysis_tags("qidian", '["连载中","连载","已完结","签约","签约作品","VIP","免费","玄幻"]') == ["玄幻"]
    result = descriptive.tags(limit=100)
    assert result["tagged_work_count"] == result["tag_coverage_denominator"]
    assert all(item["platform_code"] == "all" for item in result["items"])
    assert all(item["coverage_denominator"] == result["tagged_work_count"] for item in result["items"])
    assert not {"连载中", "连载", "已完结", "签约", "签约作品", "VIP", "免费"}.intersection(item["name"] for item in result["items"])

    combinations = descriptive.tag_combinations(limit=100)
    assert combinations["tag_coverage_denominator"] == result["tagged_work_count"]
    assert all(item["coverage_denominator"] == result["tagged_work_count"] for item in combinations["items"])
    assert all("platform_code" not in item for item in combinations["items"])

    trend = descriptive.tag_trends(limit=10)
    assert trend["available"] is False
    assert trend["comparable_snapshot_count"] == 0
    assert trend["current_tagged_work_count"] == result["tagged_work_count"]
