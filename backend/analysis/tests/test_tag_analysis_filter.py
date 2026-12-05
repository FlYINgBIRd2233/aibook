from __future__ import annotations

import json
import sqlite3

from analysis import descriptive
from webapp import classification_data as cd


def _init_fixture(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE works (
      work_pk INTEGER PRIMARY KEY, platform TEXT, platform_work_id TEXT, title TEXT,
      author TEXT, description TEXT, word_count TEXT, gender TEXT,
      original_category TEXT, original_tags TEXT
    );
    CREATE TABLE appearances (
      appearance_id INTEGER PRIMARY KEY, platform TEXT, normalized_json TEXT,
      classification_json TEXT
    );
    CREATE TABLE female_relation_classifications (
      classification_id INTEGER PRIMARY KEY, platform TEXT, platform_work_id TEXT,
      relation_type TEXT, relation_status TEXT, classified_at TEXT
    );
    """)
    entries = [
        ("fanqie", "f1", "\u7537\u9891", ["\u8fde\u8f7d\u4e2d", "\u7a7f\u8d8a", "\u7cfb\u7edf", "\u81ea\u5b9a\u4e49\u672a\u77e5"]),
        ("fanqie", "f2", "\u7537\u9891", ["\u5df2\u5b8c\u7ed3", "\u7a7f\u8d8a", "\u7cfb\u7edf"]),
        ("fanqie", "f3", "\u7537\u9891", ["\u7b7e\u7ea6\u4f5c\u54c1", "\u7a7f\u8d8a"]),  # unknown platform-scoped tag remains
        ("qidian", "q1", "\u7537\u9891", ["\u8fde\u8f7d", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39", "\u7a7f\u8d8a", "\u7384\u5e7b"]),
        ("qidian", "q2", "\u7537\u9891", ["\u8fde\u8f7d", "\u7b7e\u7ea6", "\u7a7f\u8d8a", "\u7384\u5e7b"]),
        ("qimao", "m1", "\u7537\u9891", ["\u8fde\u8f7d\u4e2d", "\u7b7e\u7ea6\u4f5c\u54c1", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39", "\u73b0\u4ee3\u8a00\u60c5", "\u5c0f\u4f17\u8bcd"]),
        ("jjwxc", "j1", "\u5973\u9891", ["\u8fde\u8f7d", "\u7b7e\u7ea6", "\u751c\u6587"]),
    ]
    for i, (platform, work_id, gender, tags) in enumerate(entries, 1):
        db.execute("INSERT INTO works VALUES(?,?,?,?,?,?,?,?,?,?)", (
            i, platform, work_id, f"title-{work_id}", "author", "", "12345", gender,
            "\u6d4b\u8bd5\u5206\u7c7b", json.dumps(tags, ensure_ascii=False)))
    db.commit()
    db.close()


def test_operational_tags_filtered_before_frequency_pairs_and_denominators(tmp_path, monkeypatch):
    db_path = tmp_path / "isolated-tags.sqlite3"
    _init_fixture(db_path)
    monkeypatch.setattr(cd, "DB_PATH", db_path)

    before = sqlite3.connect(db_path)
    raw_before = before.execute("SELECT platform,platform_work_id,original_tags FROM works ORDER BY work_pk").fetchall()
    before.close()
    freq = descriptive.tags(limit=100)
    pairs = descriptive.tag_combinations(limit=100)
    by_platform = {(x["platform_code"], x["name"]): x for x in freq["items"]}
    assert ("fanqie", "\u8fde\u8f7d\u4e2d") not in by_platform
    assert ("fanqie", "\u5df2\u5b8c\u7ed3") not in by_platform
    assert ("qidian", "\u8fde\u8f7d") not in by_platform
    assert ("qidian", "\u7b7e\u7ea6") not in by_platform
    assert ("qidian", "VIP") not in by_platform
    assert ("qidian", "\u514d\u8d39") not in by_platform
    assert ("qimao", "\u7b7e\u7ea6\u4f5c\u54c1") not in by_platform
    # Platform-scoped and unknown labels remain available.
    assert ("fanqie", "\u7b7e\u7ea6\u4f5c\u54c1") in by_platform
    assert ("jjwxc", "\u7b7e\u7ea6") in by_platform
    assert ("fanqie", "\u81ea\u5b9a\u4e49\u672a\u77e5") in by_platform
    assert ("qimao", "\u5c0f\u4f17\u8bcd") in by_platform

    assert freq["tag_coverage_denominator"] == 7
    assert by_platform[("fanqie", "\u7a7f\u8d8a")]["coverage_denominator"] == 3
    assert by_platform[("qidian", "\u7a7f\u8d8a")]["coverage_denominator"] == 2
    pair_keys = {(x["platform_code"], x["left"], x["right"]): x for x in pairs["items"]}
    assert ("fanqie", "\u7a7f\u8d8a", "\u7cfb\u7edf") in pair_keys
    assert pair_keys[("fanqie", "\u7a7f\u8d8a", "\u7cfb\u7edf")]["work_count"] == 2
    excluded_by_platform = {
        "fanqie": {"\u8fde\u8f7d\u4e2d", "\u5df2\u5b8c\u7ed3", "\u8fde\u8f7d", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39"},
        "qidian": {"\u8fde\u8f7d", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39"},
        "qimao": {"\u8fde\u8f7d\u4e2d", "\u7b7e\u7ea6\u4f5c\u54c1", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39"},
    }
    assert all(not ({a, b} & excluded_by_platform.get(platform, set()))
               for platform, a, b in pair_keys)
    assert pairs["tag_coverage_denominator"] == 7

    after = sqlite3.connect(db_path)
    raw_after = after.execute("SELECT platform,platform_work_id,original_tags FROM works ORDER BY work_pk").fetchall()
    after.close()
    assert raw_after == raw_before


def test_exclusion_is_exact_and_unknown_platform_is_not_filtered():
    assert descriptive._analysis_tags("fanqie", '["\u8fde\u8f7d\u4e2d","\u7b7e\u7ea6\u4f5c\u54c1","\u8fde\u8f7d\u4e2dx"]') == ["\u7b7e\u7ea6\u4f5c\u54c1", "\u8fde\u8f7d\u4e2dx"]
    assert descriptive._analysis_tags("jjwxc", '["\u8fde\u8f7d","\u7b7e\u7ea6","VIP","\u514d\u8d39"]') == ["\u8fde\u8f7d", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39"]
