"""Loss-aware mapping for the existing Qidian signed-new-books export."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from ingestion.normalization import normalize_source_id, normalize_text, parse_compact_number, split_tags


PLATFORM_CODE = "qidian"
RANK_DEFINITION_CODE = "sign_new_book_chn21"
SOURCE_TIMEZONE = "Asia/Shanghai"
_SOURCE_TZ = ZoneInfo(SOURCE_TIMEZONE)
_QIDIAN_UPDATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
)


def parse_updated_at(value: Any) -> tuple[str | None, datetime | None, str]:
    """Return preserved source text, UTC-naive DATETIME value, and parse status."""
    raw = normalize_text(value, placeholders=())
    if raw is None:
        return None, None, "not_provided"

    for format_string in _QIDIAN_UPDATE_FORMATS:
        try:
            local_time = datetime.strptime(raw, format_string).replace(tzinfo=_SOURCE_TZ)
        except ValueError:
            continue
        return raw, local_time.astimezone(timezone.utc).replace(tzinfo=None), "parsed"
    return raw, None, "parse_failed"


@dataclass(frozen=True)
class Metric:
    code: str
    raw: str | None
    value: Decimal | None
    status: str


@dataclass(frozen=True)
class QidianRecord:
    source_work_id: str | None
    canonical_url: str | None
    rank_position: int | None
    title: str | None
    author: str | None
    description: str | None
    tags: list[str]
    serial_status: str | None
    serial_status_raw: str | None
    platform_updated_at_raw: str | None
    platform_updated_at_utc: datetime | None
    platform_updated_at_status: str
    latest_chapter: str | None
    metrics: dict[str, Metric]
    missing_fields: list[str]
    raw_record: dict[str, Any]
    record_status: str = "success"


def _metric(code: str, value: Any, *, suspicious_zero: bool = False) -> Metric:
    raw = normalize_text(value, placeholders=())
    if suspicious_zero and raw == "0":
        return Metric(code, raw, None, "pending_review")
    parsed, status = parse_compact_number(value)
    return Metric(code, raw, parsed, status)


def _weekly_reward_metric(row: dict[str, Any]) -> Metric:
    """Preserve explicit zero and distinguish missing, parse, and request failures."""
    code = "weekly_reward_people"
    value_key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570"
    status_key = "\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001"
    source_status = normalize_text(row.get(status_key), placeholders=())
    raw = normalize_text(row.get(value_key), placeholders=())
    if source_status in {"crawl_failed", "request_failed"} or row.get("crawl_error"):
        return Metric(code, raw, None, "crawl_failed")
    if value_key not in row:
        return Metric(code, None, None, "missing")
    if source_status == "parse_failed":
        return Metric(code, raw, None, "parse_failed")
    if source_status == "not_provided" or row.get(value_key) is None or raw is None:
        return Metric(code, raw, None, "missing")
    numeric, status = parse_compact_number(row[value_key])
    if status == "missing":
        status = "parse_failed"
    return Metric(code, raw, numeric, status)


def adapt_row(row: dict[str, Any]) -> QidianRecord:
    source_id = normalize_source_id(row.get("\u4e66\u7c4dID") or row.get("\u4e66\u7c4dID"))
    raw_url = normalize_text(row.get("\u8be6\u60c5\u94fe\u63a5"))
    canonical_url = None
    if raw_url:
        parsed = urlparse(raw_url)
        match = re.search(r"/book/(\d+)", parsed.path)
        if parsed.scheme in ("http", "https") and parsed.netloc.endswith("qidian.com") and match:
            url_id = normalize_source_id(match.group(1))
            if source_id and source_id != url_id:
                source_id = None
            else:
                source_id = url_id
                canonical_url = f"https://www.qidian.com/book/{url_id}/"

    try:
        rank = int(str(row.get("\u6392\u540d", "")).strip())
        if rank <= 0:
            rank = None
    except (TypeError, ValueError):
        rank = None

    title = normalize_text(row.get("\u4e66\u540d"))
    author = normalize_text(row.get("\u4f5c\u8005"))
    description = normalize_text(row.get("\u4f5c\u54c1\u7b80\u4ecb"))
    tags = split_tags(row.get("\u5c0f\u6807\u7b7e"))
    update_raw, update_utc, update_status = parse_updated_at(row.get("\u66f4\u65b0\u65f6\u95f4"))
    chapter = normalize_text(row.get("\u6700\u65b0\u7ae0\u8282"))

    serial = None
    author = normalize_text(author)
    description = normalize_text(description)
    chapter = normalize_text(chapter)

    source_reward_status = normalize_text(row.get("\u672c\u5468\u6253\u8d4f\u4eba\u6570\u89e3\u6790\u72b6\u6001"), placeholders=())

    metrics = {
        "word_count": _metric("word_count", row.get("\u603b\u5b57\u6570")),
        "total_recommend": _metric("total_recommend", row.get("\u603b\u63a8\u8350")),
        "weekly_recommend": _metric("weekly_recommend", row.get("\u5468\u63a8\u8350")),
        "monthly_ticket_count": _metric("monthly_ticket_count", row.get("\u672c\u6708\u7968\u6570")),
        "monthly_ticket_rank": _metric("monthly_ticket_rank", row.get("\u6708\u7968\u6392\u540d"), suspicious_zero=True),
        "weekly_reward_people": _weekly_reward_metric(row),
    }
    missing = []
    for name, value in (("书籍ID", source_id), ("排名", rank), ("书名", title), ("作者", author), ("简介", description)):
        if value is None:
            missing.append(name)
    if not tags:
        missing.append("小标签")
    for code, metric in metrics.items():
        if code == "weekly_reward_people":
            if metric.status != "parsed":
                detail = "request_failed" if metric.status == "crawl_failed" else metric.status
                if metric.status == "missing" and source_reward_status == "not_provided":
                    detail = source_reward_status
                missing.append(f"weekly_reward_people:{detail}")
            continue
        if metric.status in ("missing", "parse_failed"):
            missing.append(f"{code}:{metric.status}")
    record_status = (
        "request_failed"
        if source_reward_status in {"crawl_failed", "request_failed"} or row.get("crawl_error")
        else "success"
    )
    return QidianRecord(source_id, canonical_url, rank, title, author, description, tags,
                        serial, None, update_raw, update_utc, update_status, chapter, metrics, missing,
                        {str(key): value for key, value in row.items()}, record_status)


def to_unified(record: QidianRecord, raw: dict[str, Any] | None = None):
    from ingestion.contracts import MetricValue, UnifiedRecord
    source = raw or record.raw_record
    word = record.metrics["word_count"]
    return UnifiedRecord(PLATFORM_CODE, record.source_work_id, record.title, record.author,
        record.canonical_url, record.description, word.raw, word.value, record.serial_status,
        record.latest_chapter, record.platform_updated_at_raw, tuple(record.tags),
        source.get("rank_definition_code", RANK_DEFINITION_CODE), record.rank_position,
        {k: MetricValue(k, v.raw, v.value, v.status) for k, v in record.metrics.items()},
        source.get("爬取日期"), None, source, record.record_status, tuple(record.missing_fields),
        updated_at_utc=record.platform_updated_at_utc,
        updated_at_status=record.platform_updated_at_status)
