"""Adapter bridge from source rows to the platform-neutral ingestion contract."""
from __future__ import annotations

from datetime import datetime
from typing import Any

from ingestion.adapters import fanqie, jinjiang, qidian, qimao


ADAPTERS = {"fanqie": fanqie, "qidian": qidian, "qimao": qimao, "jjwxc": jinjiang}


def adapt_unified(platform_code: str, row: dict[str, Any]):
    """Adapt one untouched crawler row; unknown platforms fail closed."""
    module = ADAPTERS.get(platform_code)
    if module is None:
        raise ValueError(f"No source adapter registered for platform {platform_code!r}")
    record = module.adapt_row(row)
    unified = module.to_unified(record, row)
    captured = row.get("captured_at_utc")
    if isinstance(captured, str):
        try:
            from dataclasses import replace
            unified = replace(unified, captured_at_utc=datetime.fromisoformat(captured.replace("Z", "+00:00")))
        except ValueError:
            pass
    return unified


def adapt_many(platform_code: str, rows: list[dict[str, Any]]):
    return [adapt_unified(platform_code, row) for row in rows]
