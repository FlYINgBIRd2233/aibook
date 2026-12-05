"""Stable NovelScope repository and runtime-resource paths."""
from __future__ import annotations

from pathlib import Path


def _is_project_root(candidate: Path) -> bool:
    frontend_marker = candidate / "frontend" / "package.json"
    backend_markers = (
        candidate / "webapp" / "app.py",
        candidate / "backend" / "webapp" / "app.py",
    )
    return frontend_marker.is_file() and any(marker.is_file() for marker in backend_markers)


def find_project_root(start: str | Path | None = None) -> Path:
    """Locate the repository from this module or an explicit file/directory."""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    if origin.is_file():
        origin = origin.parent
    for candidate in (origin, *origin.parents):
        if _is_project_root(candidate):
            return candidate
    raise FileNotFoundError(f"Could not locate NovelScope project root from {origin}")


PROJECT_ROOT = find_project_root()
BACKEND_ROOT = PROJECT_ROOT / "backend"
CLASSIFICATION_RESOURCE_DIR = BACKEND_ROOT / "resources" / "classification"

def classification_resource_path(name: str) -> Path:
    """Return the canonical path for a classification runtime resource."""
    return CLASSIFICATION_RESOURCE_DIR / name
