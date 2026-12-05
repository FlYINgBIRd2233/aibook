
import csv
import io
import sqlite3

from fastapi.testclient import TestClient

from webapp.app import app
from webapp import classification_data as cd
import pytest
pytestmark = pytest.mark.local_snapshot



def test_admin_work_stats_are_unique_and_pagination_is_stable():
    with TestClient(app) as client:
        first = client.get("/api/v1/classification/work-catalog", params={"page": 1, "page_size": 20})
        second = client.get("/api/v1/classification/work-catalog", params={"page": 2, "page_size": 20})
    assert first.status_code == second.status_code == 200
    data = first.json(); other = second.json()
    assert data["stats"]["total"] == data["total"]
    assert data["stats"]["male"] + data["stats"]["female"] + data["stats"]["unknown"] == data["stats"]["total"]
    ids = [row["work_pk"] for row in data["items"]]
    assert len(ids) == len(set(ids)) == 20
    assert set(ids).isdisjoint({row["work_pk"] for row in other["items"]})


def test_admin_work_filters_combine_and_preserve_work_ids_as_strings():
    with TestClient(app) as client:
        base = client.get("/api/v1/classification/work-catalog", params={"page": 1, "page_size": 20}).json()
        work = base["items"][0]
        response = client.get("/api/v1/classification/work-catalog", params={
            "platform": work["platform"], "channel": work["channel"],
            "work_id": work["platform_work_id"], "page_size": 20,
        })
        options = client.get("/api/v1/admin/works/options")
        invalid = client.get("/api/v1/classification/work-catalog", params={"unified_subcategory_id": "not-a-real-id"})
    assert response.status_code == 200
    rows = response.json()["items"]
    assert rows and all(str(row["platform_work_id"]) == str(work["platform_work_id"]) for row in rows)
    assert all(row["platform"] == work["platform"] and row["channel"] == work["channel"] for row in rows)
    assert options.status_code == 200 and options.json()["original_categories"]
    assert invalid.status_code == 422


def test_admin_rank_filters_use_same_appearance_and_work_rows_remain_unique():
    with TestClient(app) as client:
        options = client.get("/api/v1/admin/works/options").json()
        board = options["board_names"][0]
        ranked = client.get("/api/v1/classification/work-catalog", params={
            "board_name": board, "has_board": "yes", "page_size": 100,
        })
        bad_range = client.get("/api/v1/classification/work-catalog", params={"rank_min": 10, "rank_max": 1})
        bad_date = client.get("/api/v1/classification/work-catalog", params={"captured_from": "2026-11-16", "captured_to": "2020-01-01"})
        bad_platform = client.get("/api/v1/classification/work-catalog", params={"platform": "not-a-platform"})
    assert ranked.status_code == 200
    items = ranked.json()["items"]
    assert items and len({row["work_pk"] for row in items}) == len(items)
    assert bad_range.status_code == 422
    assert bad_date.status_code == bad_platform.status_code == 422


def test_admin_tag_relation_word_and_rank_date_filters_match_real_records():
    import json

    db = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        work = dict(db.execute("SELECT work_pk,platform,platform_work_id,word_count,original_tags FROM works WHERE word_count<>'' AND original_tags<>'' ORDER BY work_pk LIMIT 1").fetchone())
        tag = json.loads(work["original_tags"])[0]
        rank = dict(db.execute("SELECT work_pk,board_name,board_type,rank_position,captured_at FROM rank_appearances WHERE CAST(rank_position AS INTEGER)>0 AND captured_at IS NOT NULL ORDER BY rank_appearance_id LIMIT 1").fetchone())
        relation = db.execute("SELECT relation_type FROM female_relation_classifications ORDER BY classification_id LIMIT 1").fetchone()
    finally:
        db.close()
    day = rank["captured_at"][:10]
    with TestClient(app) as client:
        exact_tag = client.get("/api/v1/classification/work-catalog", params={"platform": work["platform"], "work_id": work["platform_work_id"], "original_tag": tag})
        keyword_tag = client.get("/api/v1/classification/work-catalog", params={"platform": work["platform"], "work_id": work["platform_work_id"], "tag": tag})
        word_count = int(str(work["word_count"]).replace(",", ""))
        words = client.get("/api/v1/classification/work-catalog", params={"platform": work["platform"], "work_id": work["platform_work_id"], "word_min": word_count, "word_max": word_count})
        ranks = client.get("/api/v1/classification/work-catalog", params={"board_name": rank["board_name"], "board_type": rank["board_type"], "rank_min": rank["rank_position"], "rank_max": rank["rank_position"], "captured_from": day, "captured_to": day})
        relations = client.get("/api/v1/classification/work-catalog", params={"channel": "female", "relation_type": relation[0]})
    assert exact_tag.status_code == keyword_tag.status_code == words.status_code == ranks.status_code == relations.status_code == 200
    assert any(row["work_pk"] == work["work_pk"] for row in exact_tag.json()["items"])
    assert any(row["work_pk"] == work["work_pk"] for row in keyword_tag.json()["items"])
    assert any(row["work_pk"] == work["work_pk"] for row in words.json()["items"])
    assert any(row["work_pk"] == rank["work_pk"] for row in ranks.json()["items"])
    assert all(row["channel"] == "female" for row in relations.json()["items"])


def test_admin_work_detail_has_rank_source_tag_and_standard_feature_sections():
    with TestClient(app) as client:
        listing = client.get("/api/v1/classification/work-catalog", params={"page_size": 20}).json()
        work_pk = listing["items"][0]["work_pk"]
        detail = client.get(f"/api/v1/classification/work-catalog/{work_pk}")
    assert detail.status_code == 200
    data = detail.json()
    assert data["work_pk"] == work_pk
    assert isinstance(data["rank_history"], list)
    assert isinstance(data["source_records"], list)
    assert isinstance(data["standard_features"], list)
    assert isinstance(data["platform_work_id"], str)


def test_admin_work_export_obeys_filters_and_keeps_utf8_bom():
    with TestClient(app) as client:
        listed = client.get("/api/v1/classification/work-catalog", params={"platform": "fanqie", "page_size": 100}).json()
        exported = client.post("/api/v1/admin/works/export.csv", json={"filters": {"platform": "fanqie"}, "granularity": "work"})
        rank_export = client.post("/api/v1/admin/works/export.csv", json={"filters": {"platform": "fanqie"}, "granularity": "rank_detail"})
    assert exported.status_code == rank_export.status_code == 200
    assert exported.content.startswith(b"\xef\xbb\xbf")
    assert int(exported.headers["X-Export-Row-Count"]) == listed["total"]
    parsed = list(csv.DictReader(io.StringIO(exported.content.decode("utf-8-sig"))))
    assert parsed and all(row["platform"] == "fanqie" for row in parsed)
    rank_db = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        expected_ranks = rank_db.execute("SELECT COUNT(*) FROM rank_appearances WHERE work_pk IN (SELECT work_pk FROM works WHERE platform='fanqie')").fetchone()[0]
    finally:
        rank_db.close()
    assert int(rank_export.headers["X-Export-Row-Count"]) == expected_ranks


def test_admin_work_quality_query_is_read_only():
    before = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        before_count = before.execute("SELECT COUNT(*) FROM works").fetchone()[0]
    finally:
        before.close()
    with TestClient(app) as client:
        response = client.get("/api/v1/classification/work-catalog", params={"quality": "missing_author", "page_size": 20})
    after = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    try:
        after_count = after.execute("SELECT COUNT(*) FROM works").fetchone()[0]
    finally:
        after.close()
    assert response.status_code == 200
    assert before_count == after_count
    assert all(not str(row.get("author") or "").strip() for row in response.json()["items"])
