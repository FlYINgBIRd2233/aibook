"""Stable project-root discovery for scripts at any directory depth."""
from __future__ import annotations

import sys
from pathlib import Path


def find_project_root(start: str | Path | None = None) -> Path:
    """Find NovelScope root by markers, independent of cwd or script depth."""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    if origin.is_file():
        origin = origin.parent
    for candidate in (origin, *origin.parents):
        frontend_marker = candidate / "frontend" / "package.json"
        backend_markers = (
            candidate / "webapp" / "app.py",
            candidate / "backend" / "webapp" / "app.py",
        )
        if frontend_marker.is_file() and any(marker.is_file() for marker in backend_markers):
            return candidate
    raise FileNotFoundError(f"Could not locate NovelScope project root from {origin}")


PROJECT_ROOT = find_project_root()
BACKEND_ROOT = PROJECT_ROOT / "backend"

# Keep direct maintenance-script execution compatible with the backend source
# root while preserving the repository root as cwd and as the resource base.
for _import_root in (PROJECT_ROOT, BACKEND_ROOT):
    _import_root_text = str(_import_root)
    if _import_root_text not in sys.path:
        sys.path.insert(0, _import_root_text)
