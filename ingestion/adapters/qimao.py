"""Loss-aware mappings for the Qimao male hot monthly chart."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from ingestion.normalization import normalize_source_id, normalize_text, parse_compact_number, split_tags


PLATFORM_CODE = "qimao"
RANK_DEFINITION_CODE = "boy_hot_month"
SOURCE_TIMEZONE = "Asia/Shanghai"


@dataclass(frozen=True)
class Metric:
    code: str
    raw: str | None
    value: Decimal | None
    status: str


@dataclass(frozen=True)
class QimaoRecord:
    source_work_id: str | None
    canonical_url: str | None
    rank_position: int | None
    title: str | None
    author: str | None
    description: str | None
    tags: list[str]
    source_period_text: str | None
    metrics: dict[str, Metric]
    missing_fields: list[str]
    raw_record: dict[str, Any]


def _metric(code: str, value: Any) -> Metric:
    raw = normalize_text(value)
    candidate = raw
    if raw:
        match = re.fullmatch(
            r"\s*([+-]?[\d,.]+)\s*(\u5343|\u4e07|\u4ebf)?\s*"
            r"(?:\u5b57|\u6b21\u9605\u8bfb|\u7d2f\u8ba1\u4eba\u6c14\u503c|\u4eba\u6c14\u503c)?\s*", raw
        )
        if match:
            candidate = f"{match.group(1)}{match.group(2) or ''}"
    parsed, status = parse_compact_number(candidate)
    return Metric(code, raw, parsed, status)


def adapt_row(row: dict[str, Any]) -> QimaoRecord:
    source_id = normalize_source_id(row.get("source_work_id") or row.get("book_id"))
    raw_url = normalize_text(row.get("canonical_url") or row.get("book_url"))
    canonical_url = None
    if raw_url:
        parsed = urlparse(raw_url)
        match = re.search(r"/shuku/(\d+)", parsed.path)
        if parsed.scheme in ("http", "https") and parsed.netloc.endswith("qimao.com") and match:
            url_id = normalize_source_id(match.group(1))
            if source_id and source_id != url_id:
                source_id = None
            else:
                source_id = url_id
                canonical_url = f"https://www.qimao.com/shuku/{url_id}/"

    try:
        rank = int(str(row.get("rank_position") or "").strip())
        if rank <= 0:
            rank = None
    except (TypeError, ValueError):
        rank = None

    tags_value = row.get("tags") if row.get("tags") is not None else row.get("小标签")
    if isinstance(tags_value, (list, tuple)):
        tags = list(dict.fromkeys(filter(None, (normalize_text(value) for value in tags_value))))
    else:
        tags = split_tags(tags_value)
    metrics = {
        "word_count": _metric("word_count", row.get("word_count_raw")),
        "reading_count": _metric("reading_count", row.get("reading_count_raw")),
        "popularity_total": _metric("popularity_total", row.get("popularity_total_raw")),
    }
    missing = []
    for name, value in (("source_work_id", source_id), ("rank_position", rank),
                        ("title", normalize_text(row.get("title"))),
                        ("author", normalize_text(row.get("author"))),
                        ("description", normalize_text(row.get("description"))),
                        ("tags", tags or None), ("source_period_text", normalize_text(row.get("source_period_text")))):
        if value is None:
            missing.append(name)
    for code, metric in metrics.items():
        if metric.status in ("missing", "parse_failed"):
            missing.append(f"{code}:{metric.status}")
    return QimaoRecord(
        source_id, canonical_url, rank, normalize_text(row.get("title")),
        normalize_text(row.get("author")), normalize_text(row.get("description")), tags,
        normalize_text(row.get("source_period_text")), metrics, missing,
        {str(key): value for key, value in row.items()},
    )


def to_unified(record: QimaoRecord, raw: dict[str, Any] | None = None):
    from ingestion.contracts import MetricValue, UnifiedRecord
    source = raw or record.raw_record
    word = record.metrics["word_count"]
    return UnifiedRecord(PLATFORM_CODE, record.source_work_id, record.title, record.author,
        record.canonical_url, record.description, word.raw, word.value, None, None,
        None, tuple(record.tags), source.get("rank_definition_code", RANK_DEFINITION_CODE),
        record.rank_position, {k: MetricValue(k, v.raw, v.value, v.status) for k, v in record.metrics.items()},
        source.get("captured_at"), None, source,
        "failed" if source.get("crawl_error") else "success", tuple(record.missing_fields))
