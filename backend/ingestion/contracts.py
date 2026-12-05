"""Platform-neutral ingestion record contract; platform metrics stay keyed by native code."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class MetricValue:
    code: str
    raw_value: str | None
    numeric_value: Decimal | None
    value_status: str


@dataclass(frozen=True)
class UnifiedRecord:
    platform_code: str
    source_work_id: str | None
    title: str | None
    author: str | None
    canonical_url: str | None
    description: str | None
    word_count_raw: str | None
    word_count_value: Decimal | None
    serial_status: str | None
    latest_chapter: str | None
    updated_at_raw: str | None
    tags: tuple[str, ...] = ()
    rank_definition_code: str | None = None
    rank_position: int | None = None
    metrics: dict[str, MetricValue] = field(default_factory=dict)
    captured_at_raw: str | None = None
    captured_at_utc: datetime | None = None
    raw_record: dict[str, Any] = field(default_factory=dict)
    record_status: str = "success"
    missing_fields: tuple[str, ...] = ()
    updated_at_utc: datetime | None = None
    updated_at_status: str = "not_provided"

