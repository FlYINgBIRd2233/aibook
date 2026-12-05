"""Repository-wide pytest labels for the existing test layout."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

_PROJECT_ROOT = Path(__file__).resolve().parent
_BACKEND_ROOT = _PROJECT_ROOT / "backend"
_pythonpath_entries = [str(_BACKEND_ROOT), str(_PROJECT_ROOT)]
if os.environ.get("PYTHONPATH"):
    _pythonpath_entries.extend(
        entry for entry in os.environ["PYTHONPATH"].split(os.pathsep) if entry
    )
os.environ["PYTHONPATH"] = os.pathsep.join(dict.fromkeys(_pythonpath_entries))


def pytest_collection_modifyitems(items):
    for item in items:
        if any(item.get_closest_marker(name) for name in ("unit", "integration", "api", "e2e")):
            continue
        path = item.path.as_posix().lower()
        module = getattr(item, "module", None)
        has_http_client = bool(module and "TestClient" in vars(module))
        if "browser" in path or "_e2e" in path:
            item.add_marker(pytest.mark.e2e)
            if has_http_client:
                item.add_marker(pytest.mark.api)
        elif "/analysis/tests/" in path:
            item.add_marker(pytest.mark.integration if "tag_analysis_filter" in path else pytest.mark.unit)
        elif "/scripts/tests/" in path:
            item.add_marker(pytest.mark.unit)
        elif has_http_client or any(token in path for token in ("api", "contract", "route", "openapi")):
            item.add_marker(pytest.mark.api)
        else:
            item.add_marker(pytest.mark.integration)
