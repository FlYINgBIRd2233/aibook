"""Analysis-layer data contracts; these are in-memory DTOs, not DB models."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any


@dataclass(frozen=True)
class AnalysisRank:
    rank_code: str | None = None
    rank_name: str | None = None
    rank_period: str | None = None
    rank_position: int | None = None
    captured_at: datetime | str | None = None


@dataclass(frozen=True)
class AnalysisMetric:
    metric_code: str
    metric_name: str | None = None
    raw_value: str | None = None
    numeric_value: Decimal | None = None
    unit: str | None = None
    period: str | None = None
    value_status: str = "missing"
    comparability_group: str | None = None


@dataclass(frozen=True)
class AnalysisSource:
    source_kind: str
    source_file: str | None = None
    source_sheet: str | None = None
    source_row: int | None = None
    source_batch_id: str | None = None


@dataclass(frozen=True)
class AnalysisRecord:
    platform: str
    platform_work_id: str | None
    title: str | None = None
    author: str | None = None
    introduction: str | None = None
    word_count_raw: str | None = None
    word_count_value: Decimal | None = None
    serial_status_raw: str | None = None
    serial_status_normalized: str | None = None
    chapter_count: int | None = None
    rank_code: str | None = None
    rank_name: str | None = None
    rank_period: str | None = None
    rank_position: int | None = None
    captured_at: datetime | str | None = None
    raw_tags: tuple[str, ...] = ()
    normalized_tags: tuple[str, ...] = ()
    tag_mapping_status: str | None = None
    metrics: tuple[AnalysisMetric, ...] = ()
    source_kind: str = "mysql"
    source_file: str | None = None
    source_sheet: str | None = None
    source_row: int | None = None
    source_batch_id: str | None = None
    record_status: str = "success"
    missing_fields: tuple[str, ...] = ()
    validation_issues: tuple[str, ...] = ()
    ranks: tuple[AnalysisRank, ...] = ()
    source_metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def identity(self) -> tuple[str, str | None]:
        """Platform-scoped identity; equal titles never establish identity."""
        return self.platform, self.platform_work_id


@dataclass(frozen=True)
class ConversionIssue:
    index: int
    message: str
    source_row: int | None = None


@dataclass(frozen=True)
class BatchConversionResult:
    records: tuple[AnalysisRecord, ...]
    errors: tuple[ConversionIssue, ...] = ()
