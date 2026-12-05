"""Field mapping for the existing Fanqie CSV export."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ingestion.normalization import normalize_source_id, normalize_text, parse_compact_number, split_tags


PLATFORM_CODE = "fanqie"
RANK_DEFINITION_CODE = "rank_1_1_1140"
SOURCE_TIMEZONE = "Asia/Shanghai"


@dataclass(frozen=True)
class FanqieRecord:
    source_work_id: str | None
    canonical_url: str | None
    rank_position: int | None
    title: str | None
    author: str | None
    description: str | None
    serial_status: str | None
    source_period_text: str | None
    tags: list[str]
    reading_count_raw: str | None
    reading_count_value: Decimal | None
    reading_count_status: str
    word_count_raw: str | None
    word_count_value: Decimal | None
    word_count_status: str
    missing_fields: list[str]
    raw_record: dict[str, Any]


def adapt_row(row: dict[str, Any]) -> FanqieRecord:
    source_work_id = normalize_source_id(row.get("书籍id") or row.get("书籍ID"))
    canonical_url = (
        f"https://fanqienovel.com/page/{source_work_id}"
        if source_work_id
        else normalize_text(row.get("canonical_url") or row.get("详情链接"), placeholders=())
    )


    title = normalize_text(row.get("书名"))
    author = normalize_text(row.get("作者"))
    description = normalize_text(row.get("简介"))
    serial_status = normalize_text(row.get("连载状态"))
    period_text = normalize_text(row.get("排行版更新日期") or row.get("排行榜更新日期"))

    try:
        rank_position = int(str(row.get("排名", "")).strip())
        if rank_position <= 0:
            rank_position = None
    except (TypeError, ValueError):
        rank_position = None

    reading_raw = normalize_text(row.get("在读人数"), placeholders=())
    reading_value, reading_status = parse_compact_number(row.get("在读人数"))

    # This Fanqie export does not include word count. Keep an explicit
    # not_loaded observation rather than manufacturing a zero.
    word_raw = normalize_text(row.get("字数"), placeholders=())
    word_value, word_status = parse_compact_number(row.get("字数"))
    if "字数" not in row:
        word_status = "not_loaded"

    missing_fields = []
    for field_name, value in (
        ("书籍id", source_work_id),
        ("排名", rank_position),
        ("书名", title),
        ("作者", author),
        ("简介", description),
        ("连载状态", serial_status),
    ):
        if value is None:
            missing_fields.append(field_name)
    if reading_status == "missing":
        missing_fields.append("在读人数")
    elif reading_status != "parsed":
        missing_fields.append(f"在读人数({reading_status})")
    if word_status != "parsed":
        missing_fields.append("字数(未提供)" if word_status == "not_loaded" else f"字数({word_status})")
    if not split_tags(row.get("小标签")):
        missing_fields.append("小标签")

    return FanqieRecord(
        source_work_id=source_work_id,
        canonical_url=canonical_url,
        rank_position=rank_position,
        title=title,
        author=author,
        description=description,
        serial_status=serial_status,
        source_period_text=period_text,
        tags=split_tags(row.get("小标签")),
        reading_count_raw=reading_raw,
        reading_count_value=reading_value,
        reading_count_status=reading_status,
        word_count_raw=word_raw,
        word_count_value=word_value,
        word_count_status=word_status,
        missing_fields=missing_fields,
        raw_record={str(key): value for key, value in row.items()},
    )


def to_unified(record: FanqieRecord, raw: dict[str, Any] | None = None):
    """Translate the existing Fanqie adapter result into the shared contract."""
    from ingestion.contracts import MetricValue, UnifiedRecord

    source = raw or record.raw_record
    return UnifiedRecord(
        platform_code=PLATFORM_CODE, source_work_id=record.source_work_id,
        title=record.title, author=record.author, canonical_url=record.canonical_url,
        description=record.description, word_count_raw=record.word_count_raw,
        word_count_value=record.word_count_value, serial_status=record.serial_status,
        latest_chapter=None, updated_at_raw=record.source_period_text,
        tags=tuple(record.tags), rank_definition_code=source.get("rank_definition_code", RANK_DEFINITION_CODE),
        rank_position=record.rank_position,
        metrics={"reading_count": MetricValue("reading_count", record.reading_count_raw,
                  record.reading_count_value, record.reading_count_status),
                 "word_count": MetricValue("word_count", record.word_count_raw,
                  record.word_count_value, record.word_count_status)},
        captured_at_raw=source.get("captured_at_raw") or record.source_period_text,
        raw_record=source, record_status="success", missing_fields=tuple(record.missing_fields),
    )
