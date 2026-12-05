"""Loss-aware conversions into the independent analysis contract."""
from __future__ import annotations

from dataclasses import replace
from decimal import Decimal, InvalidOperation
from typing import Any, Iterable

from analysis.contracts import (AnalysisMetric, AnalysisRank, AnalysisRecord,
                                AnalysisSource, BatchConversionResult, ConversionIssue)
from ingestion.contracts import UnifiedRecord


def _status_for_record(record: UnifiedRecord) -> str:
    return record.record_status or "unknown"


def unified_to_analysis(record: UnifiedRecord, *, source: AnalysisSource | None = None) -> AnalysisRecord:
    """Convert one existing ingestion record without changing its semantics."""
    source = source or AnalysisSource("mysql")
    source_metadata = dict(record.raw_record or {})
    period = record.updated_at_raw
    rank = AnalysisRank(record.rank_definition_code, None, period, record.rank_position,
                        record.captured_at_utc or record.captured_at_raw)
    metrics = tuple(AnalysisMetric(code, code, metric.raw_value, metric.numeric_value,
                                   None, period, metric.value_status,
                                   f"{record.platform_code}.{code}")
                    for code, metric in record.metrics.items())
    raw_tags = tuple(record.tags)
    issues = []
    if record.source_work_id is None:
        issues.append("platform_work_id is missing")
    return AnalysisRecord(
        platform=record.platform_code,
        platform_work_id=record.source_work_id,
        title=record.title, author=record.author, introduction=record.description,
        word_count_raw=record.word_count_raw, word_count_value=record.word_count_value,
        serial_status_raw=record.serial_status, serial_status_normalized=record.serial_status,
        rank_code=record.rank_definition_code, rank_period=period,
        rank_position=record.rank_position,
        captured_at=record.captured_at_utc or record.captured_at_raw,
        raw_tags=raw_tags, normalized_tags=raw_tags,
        tag_mapping_status="unmapped" if raw_tags else None,
        metrics=metrics,
        source_kind=source.source_kind, source_file=source.source_file,
        source_sheet=source.source_sheet, source_row=source.source_row,
        source_batch_id=source.source_batch_id,
        record_status=_status_for_record(record),
        missing_fields=tuple(record.missing_fields), validation_issues=tuple(issues),
        ranks=(rank,) if record.rank_definition_code or record.rank_position is not None else (),
        source_metadata=source_metadata,
    )


def unified_many_to_analysis(records: Iterable[UnifiedRecord], *, source: AnalysisSource | None = None) -> BatchConversionResult:
    converted, errors = [], []
    for index, record in enumerate(records, start=1):
        try:
            converted.append(unified_to_analysis(record, source=source))
        except Exception as exc:  # isolate bad rows and report their 1-based location
            errors.append(ConversionIssue(index, f"{type(exc).__name__}: {exc}", source.source_row if source else None))
    return BatchConversionResult(tuple(converted), tuple(errors))


def file_mapping_to_analysis(mapping: dict[str, Any], *, source: AnalysisSource) -> AnalysisRecord:
    """Convert a caller-mapped row. File reading/header detection is intentionally separate."""
    if source.source_kind not in {"csv", "excel", "json"}:
        raise ValueError("file mapping source_kind must be csv, excel, or json")
    if not mapping.get("platform"):
        raise ValueError("mapping must include platform")
    metrics = []
    for item in mapping.get("metrics", ()):
        if not item.get("metric_code"):
            raise ValueError("each mapped metric requires metric_code")
        raw = item.get("raw_value")
        value = item.get("numeric_value")
        status = item.get("value_status")
        if value is not None:
            try:
                value = Decimal(str(value))
            except (InvalidOperation, ValueError):
                value, status = None, "parse_failed"
        elif status is None:
            status = "missing" if raw is None else "not_parsed"
        metrics.append(AnalysisMetric(item["metric_code"], item.get("metric_name"),
            None if raw is None else str(raw), value, item.get("unit"), item.get("period"),
            status or "unknown", item.get("comparability_group")))
    tags = tuple(str(x) for x in mapping.get("raw_tags", ()) if x is not None)
    normalized = tuple(str(x) for x in mapping.get("normalized_tags", ()))
    rank = AnalysisRank(mapping.get("rank_code"), mapping.get("rank_name"),
        mapping.get("rank_period"), mapping.get("rank_position"), mapping.get("captured_at"))
    ranks = tuple(mapping.get("ranks", ())) or ((rank,) if any((rank.rank_code, rank.rank_position, rank.rank_period)) else ())
    return AnalysisRecord(platform=str(mapping["platform"]),
        platform_work_id=None if mapping.get("platform_work_id") is None else str(mapping["platform_work_id"]),
        title=mapping.get("title"), author=mapping.get("author"), introduction=mapping.get("introduction"),
        word_count_raw=mapping.get("word_count_raw"), word_count_value=mapping.get("word_count_value"),
        serial_status_raw=mapping.get("serial_status_raw"), serial_status_normalized=mapping.get("serial_status_normalized"),
        chapter_count=mapping.get("chapter_count"), rank_code=rank.rank_code, rank_name=rank.rank_name,
        rank_period=rank.rank_period, rank_position=rank.rank_position, captured_at=rank.captured_at,
        raw_tags=tags, normalized_tags=normalized, tag_mapping_status=mapping.get("tag_mapping_status"),
        metrics=tuple(metrics), source_kind=source.source_kind, source_file=source.source_file,
        source_sheet=source.source_sheet, source_row=source.source_row, source_batch_id=source.source_batch_id,
        record_status=mapping.get("record_status", "success"),
        missing_fields=tuple(mapping.get("missing_fields", ())),
        validation_issues=tuple(mapping.get("validation_issues", ())), ranks=ranks,
        source_metadata=dict(mapping.get("source_metadata", {})))
