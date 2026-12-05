"""Pure validation for analysis records."""
from __future__ import annotations

from dataclasses import dataclass
from analysis.contracts import AnalysisRecord


@dataclass(frozen=True)
class QualityResult:
    record_status: str
    missing_fields: tuple[str, ...]
    validation_issues: tuple[str, ...]


def check_quality(record: AnalysisRecord) -> QualityResult:
    missing = list(record.missing_fields)
    issues = list(record.validation_issues)
    if not record.platform:
        issues.append("platform is required")
    if record.platform_work_id is None:
        if "platform_work_id" not in missing:
            missing.append("platform_work_id")
    if record.rank_position is not None and record.rank_position <= 0:
        issues.append("rank_position must be positive")
    for idx, metric in enumerate(record.metrics):
        if metric.value_status == "parsed" and metric.numeric_value is None:
            issues.append(f"metrics[{idx}] is parsed but has no numeric_value")
        if metric.value_status == "parse_failed" and metric.numeric_value is not None:
            issues.append(f"metrics[{idx}] is parse_failed but has numeric_value")
    status = record.record_status
    if issues:
        status = "invalid"
    elif missing and status in {"success", "complete"}:
        status = "partial"
    return QualityResult(status, tuple(dict.fromkeys(missing)), tuple(dict.fromkeys(issues)))


def analyze_quality(record: AnalysisRecord) -> AnalysisRecord:
    result = check_quality(record)
    return __import__("dataclasses").replace(record, record_status=result.record_status,
        missing_fields=result.missing_fields, validation_issues=result.validation_issues)
