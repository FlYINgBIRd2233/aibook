
from __future__ import annotations

import sqlite3
from pathlib import Path
from fastapi.testclient import TestClient

from webapp import app as app_module
from webapp import classification_data as cd
import pytest
pytestmark = pytest.mark.local_snapshot



def test_work_detail_uses_only_present_fields_and_appearance_import_timestamp(tmp_path: Path, monkeypatch):
    isolated = tmp_path / "phase6-work-detail.sqlite3"
    source = sqlite3.connect(f"file:{cd.DB_PATH.as_posix()}?mode=ro", uri=True)
    target = sqlite3.connect(isolated)
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    monkeypatch.setattr(cd, "DB_PATH", isolated)

    with TestClient(app_module.app) as client:
        work_rows = client.get("/api/v1/works?page=1&page_size=1")
        assert work_rows.status_code == 200
        work_id = work_rows.json()["items"][0]["work_pk"]
        response = client.get(f"/api/v1/works/{work_id}")
        assert response.status_code == 200
        detail = response.json()
        assert detail["title"]
        assert detail["platform_name"]
        assert isinstance(detail["tags"], list)
        assert "??" not in str(detail)
        assert "captured_at" not in detail
