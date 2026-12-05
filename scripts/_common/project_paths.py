"""Stable project-root discovery for scripts at any directory depth."""
from __future__ import annotations

from pathlib import Path


def find_project_root(start: str | Path | None = None) -> Path:
    """Find NovelScope root by markers, independent of cwd or script depth."""
    origin = Path(start).resolve() if start is not None else Path(__file__).resolve()
    if origin.is_file():
        origin = origin.parent
    for candidate in (origin, *origin.parents):
        if (candidate / "webapp" / "app.py").is_file() and (candidate / "frontend" / "package.json").is_file():
            return candidate
    raise FileNotFoundError(f"Could not locate NovelScope project root from {origin}")


PROJECT_ROOT = find_project_root()
