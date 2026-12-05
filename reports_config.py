"""Shared default destination for generated reports and audit artifacts."""
from __future__ import annotations

import os
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
_configured_report_dir = os.environ.get("NOVELSCOPE_REPORT_DIR")
DEFAULT_REPORT_DIR = Path(_configured_report_dir).expanduser() if _configured_report_dir else PROJECT_ROOT.parent / f"{PROJECT_ROOT.name}output"


def report_path(*parts: str | os.PathLike[str], create_parent: bool = True) -> Path:
    """Return a report path under the shared output directory; honor absolute overrides."""
    root = DEFAULT_REPORT_DIR
    path = Path(*parts) if parts else Path()
    target = path if path.is_absolute() else root / path
    if create_parent:
        target.parent.mkdir(parents=True, exist_ok=True)
    return target


def timestamped_report_path(stem: str, suffix: str = ".md", *, directory: str | os.PathLike[str] | None = None) -> Path:
    from datetime import datetime
    folder = Path(directory) if directory is not None else DEFAULT_REPORT_DIR
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%d_%H%M%S")
    target = folder / f"{stem}_{stamp}{suffix}"
    counter = 1
    while target.exists():
        target = folder / f"{stem}_{stamp}_{counter}{suffix}"
        counter += 1
    return target
