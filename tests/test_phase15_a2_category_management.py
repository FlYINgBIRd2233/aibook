import json
import shutil
import pytest

from fastapi.testclient import TestClient

from webapp import app as api
from webapp import unified_categories

pytestmark = pytest.mark.local_mapping


def _install_isolated_mapping(monkeypatch, tmp_path):
    source = unified_categories.DEFAULT_MAPPING_PATH
    isolated = tmp_path / source.name
    shutil.copy2(source, isolated)
    monkeypatch.setattr(unified_categories, "DEFAULT_MAPPING_PATH", isolated)
    return isolated


def test_category_read_contains_real_gendered_trees_and_unmatched_sources():
    with TestClient(api.app) as client:
        male = client.get("/api/v1/writing/categories", params={"channel": "male", "include_unmapped": True})
        female = client.get("/api/v1/writing/categories", params={"channel": "female", "include_unmapped": True})
    assert male.status_code == female.status_code == 200
    assert {item["channel"] for item in male.json()["items"]} == {"male"}
    assert {item["channel"] for item in female.json()["items"]} == {"female"}
    assert male.json()["items"] and female.json()["items"]
    assert all(row["mapping_status"] == "unmapped" and row["sample_size"] >= 0
               for row in male.json()["unmapped_source_categories"])


def test_mapping_update_renames_display_name_and_keeps_ids_with_backup(monkeypatch, tmp_path):
    isolated = _install_isolated_mapping(monkeypatch, tmp_path)
    original = json.loads(isolated.read_text(encoding="utf-8"))
    with TestClient(api.app) as client:
        current = client.get("/api/v1/admin/category-mapping").json()
        update = json.loads(json.dumps(current["mapping"], ensure_ascii=False))
        update["mapping_version"] = current["mapping_version"] + "-a2-test"
        update["channels"]["male"]["groups"][0]["display_name"] += "测试"
        response = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": current["mapping_version"], "mapping": update,
        })
        latest = client.get("/api/v1/admin/category-mapping").json()
    assert response.status_code == 200, response.text
    saved = json.loads(isolated.read_text(encoding="utf-8"))
    assert saved["channels"]["male"]["groups"][0]["unified_subcategory_id"] == original["channels"]["male"]["groups"][0]["unified_subcategory_id"]
    assert saved["channels"]["male"]["groups"][0]["display_name"].endswith("测试")
    assert (tmp_path / response.json()["backup_name"]).exists()
    assert latest["mapping_version"] == update["mapping_version"]


def test_mapping_update_conflict_invalid_id_and_cross_channel_rejected_without_damage(monkeypatch, tmp_path):
    isolated = _install_isolated_mapping(monkeypatch, tmp_path)
    initial = isolated.read_bytes()
    with TestClient(api.app) as client:
        current = client.get("/api/v1/admin/category-mapping").json()
        stale = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": "stale", "mapping": current["mapping"],
        })
        invalid = json.loads(json.dumps(current["mapping"], ensure_ascii=False))
        invalid["mapping_version"] += "-invalid"
        invalid["channels"]["male"]["groups"][0]["unified_subcategory_id"] = "missing-id"
        bad_id = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": current["mapping_version"], "mapping": invalid,
        })
        crossed = json.loads(json.dumps(current["mapping"], ensure_ascii=False))
        crossed["mapping_version"] += "-cross-channel"
        crossed["channels"]["female"]["groups"].append(crossed["channels"]["male"]["groups"][0])
        cross_channel = client.put("/api/v1/admin/category-mapping", json={
            "expected_mapping_version": current["mapping_version"], "mapping": crossed,
        })
    assert stale.status_code == 409
    assert bad_id.status_code == 422
    assert cross_channel.status_code == 422
    assert isolated.read_bytes() == initial
