"""Fail-closed SQLite isolation for the pytest suite.

By default tests receive a fresh empty database and never open the configured
application database. A separate external test snapshot can be supplied for
opt-in tests with NOVELSCOPE_TEST_DB_SNAPSHOT.
"""
from __future__ import annotations

import os
import sqlite3
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

import pytest

from webapp import classification_data as cd

# These historical tests import crawler modules from the protected personal
# directory or glob its local exports. Keep them out of collection entirely;
# do not import them merely to discover their tests.
collect_ignore = [
    "test_qimao_period_contract.py",
    "test_qidian_rank_extraction.py",
]


@pytest.fixture(scope="session", autouse=True)
def isolated_classification_database():
    project_root = Path(__file__).resolve().parents[1]
    production_path = Path(cd.DB_PATH).resolve()
    production_data_dir = Path(cd.DATA_DIR).resolve()
    temp = tempfile.TemporaryDirectory(prefix="novelscope-pytest-db-")
    target_data_dir = Path(temp.name) / "data"
    target_data_dir.mkdir()
    target = target_data_dir / "classification-test.sqlite3"

    external_snapshot = os.environ.get("NOVELSCOPE_TEST_DB_SNAPSHOT")
    if external_snapshot:
        snapshot_path = Path(external_snapshot).expanduser().resolve()
        try:
            snapshot_path.relative_to(project_root)
        except ValueError:
            pass
        else:
            temp.cleanup()
            raise RuntimeError(
                "NOVELSCOPE_TEST_DB_SNAPSHOT must be outside the project tree; "
                "tests must not read repository data or database files"
            )
        if snapshot_path == production_path or not snapshot_path.is_file():
            temp.cleanup()
            raise RuntimeError("NOVELSCOPE_TEST_DB_SNAPSHOT must name an existing external test snapshot")
        source = sqlite3.connect(f"file:{snapshot_path.as_posix()}?mode=ro", uri=True)
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
        finally:
            destination.close()
            source.close()
    else:
        # Create only an empty, disposable file. In particular, do not clone
        # cd.DB_PATH here: that path may identify the user's local database.
        sqlite3.connect(target).close()

    patches = []
    seen = set()
    for module in tuple(sys.modules.values()):
        namespace = getattr(module, "__dict__", None)
        if not namespace:
            continue
        for name, original, replacement in (
            ("DB_PATH", production_path, target),
            ("DATA_DIR", production_data_dir, target_data_dir),
        ):
            if name not in namespace:
                continue
            try:
                same_path = Path(namespace[name]).resolve() == original
            except (TypeError, OSError, ValueError):
                continue
            key = (id(module), name)
            if same_path and key not in seen:
                patches.append(patch.object(module, name, replacement))
                seen.add(key)

    for item in patches:
        item.start()
    try:
        yield target
    finally:
        for item in reversed(patches):
            item.stop()
        temp.cleanup()
