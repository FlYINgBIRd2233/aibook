"""Loss-aware mapping for Jinjiang monthly ranking records."""
from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse, parse_qs

from ingestion.normalization import normalize_text, split_tags

PLATFORM_CODE = "jjwxc"
RANK_DEFINITION_CODE = "monthly_orderstr_5"
SOURCE_TIMEZONE = "Asia/Shanghai"


@dataclass(frozen=True)
class Metric:
    code: str
    raw: str | None
    value: Decimal | None
    status: str


@dataclass(frozen=True)
class JinjiangRecord:
    source_work_id: str | None
    canonical_url: str | None
    rank_position: int | None
    title: str | None
    author: str | None
    description: str | None
    tags: list[str]
    serial_status: str | None
    serial_status_raw: str | None
    metrics: dict[str, Metric]
    missing_fields: list[str]
    raw_record: dict[str, Any]


def _number(code: str, value: Any, *, word_count: bool = False, pending_review: bool = False) -> Metric:
    raw = normalize_text(value, placeholders=())
    if raw is None:
        return Metric(code, None, None, "missing")
    text = raw.replace(",", "").replace(" ", "")
    if word_count:
        text = re.sub(r"(?:字|words?)$", "", text, flags=re.I)
    match = re.fullmatch(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))([千萬万亿億]?)", text)
    if not match:
        return Metric(code, raw, None, "parse_failed")
    multiplier = {"": 1, "千": 1000, "万": 10000, "萬": 10000, "亿": 100000000, "億": 100000000}.get(match.group(2))
    if multiplier is None:
        return Metric(code, raw, None, "parse_failed")
    try:
        value = Decimal(match.group(1)) * multiplier
        if word_count and value != value.to_integral_value():
            return Metric(code, raw, None, "parse_failed")
        return Metric(code, raw, value, "pending_review" if pending_review else "parsed")
    except InvalidOperation:
        return Metric(code, raw, None, "parse_failed")


def adapt_row(row: dict[str, Any]) -> JinjiangRecord:
    raw_url = normalize_text(row.get("canonical_url") or row.get("书籍网址"), placeholders=())
    id_from_url = None
    canonical_url = None
    if raw_url:
        parsed = urlparse(raw_url)
        match = re.fullmatch(r"onebook\.php", parsed.path.rsplit("/", 1)[-1])
        candidate = parse_qs(parsed.query).get("novelid", [None])[0] if match else None
        if parsed.scheme in ("http", "https") and parsed.netloc.endswith("jjwxc.net") and candidate and candidate.isdigit():
            id_from_url = candidate
            canonical_url = f"https://www.jjwxc.net/onebook.php?novelid={candidate}"
    given_id = normalize_text(row.get("source_work_id") or row.get("文章ID"), placeholders=())
    source_id = given_id if given_id and given_id.isdigit() else id_from_url
    if given_id and id_from_url and given_id != id_from_url:
        source_id = None
        canonical_url = None
    try:
        rank = int(str(row.get("rank_position") or "").strip())
        if rank <= 0:
            rank = None
    except (TypeError, ValueError):
        rank = None
    tags_raw = row.get("tags") if row.get("tags") is not None else row.get("内容标签")
    tags = list(dict.fromkeys(normalize_text(x, placeholders=()) for x in tags_raw if normalize_text(x, placeholders=()))) if isinstance(tags_raw, (list, tuple)) else split_tags(tags_raw)
    metrics = {
        "word_count": _number("word_count", row.get("word_count_raw", row.get("字数")), word_count=True),
        "non_v_avg_clicks": _number("non_v_avg_clicks", row.get("non_v_avg_clicks_raw", row.get("非V章节章均点击数")), pending_review=True),
        "review_count_total": _number("review_count_total", row.get("review_count_total_raw", row.get("总书评数"))),
        "collection_count_current": _number("collection_count_current", row.get("collection_count_current_raw", row.get("当前被收藏数"))),
        "nutrition_count": _number("nutrition_count", row.get("nutrition_count_raw", row.get("营养液数"))),
        "article_score": _number("article_score", row.get("article_score_raw", row.get("文章积分")), pending_review=True),
    }
    fields = {
        "source_work_id": source_id,
        "canonical_url": canonical_url,
        "rank_position": rank,
        "title": normalize_text(row.get("title") or row.get("书籍名称")),
        "author": normalize_text(row.get("author") or row.get("作者")),
        "description": normalize_text(row.get("description") or row.get("简介/文案")),
        "tags": tags or None,
        "serial_status": normalize_text(row.get("serial_status_raw") or row.get("文章进度")),
    }
    missing = [name for name, value in fields.items() if value is None]
    for code, metric in metrics.items():
        if metric.status in ("missing", "parse_failed"):
            missing.append(f"{code}:{metric.status}")
    if row.get("parse_errors"):
        missing.extend(f"parse_error:{message}" for message in row["parse_errors"])
    # A missing category/tag is not fabricated from the monthly board category.
    return JinjiangRecord(source_id, canonical_url, rank, fields["title"], fields["author"],
                          fields["description"], tags, fields["serial_status"],
                          normalize_text(row.get("serial_status_raw")), metrics, missing,
                          {str(k): v for k, v in row.items()})


def to_unified(record: JinjiangRecord, raw: dict[str, Any] | None = None):
    from ingestion.contracts import MetricValue, UnifiedRecord
    source = raw or record.raw_record
    word = record.metrics["word_count"]
    return UnifiedRecord(PLATFORM_CODE, record.source_work_id, record.title, record.author,
        record.canonical_url, record.description, word.raw, word.value, record.serial_status,
        None, None, tuple(record.tags), source.get("rank_definition_code", RANK_DEFINITION_CODE),
        record.rank_position, {k: MetricValue(k, v.raw, v.value, v.status) for k, v in record.metrics.items()},
        source.get("captured_at_utc"), None, source,
        "failed" if source.get("parse_errors") else "success", tuple(record.missing_fields))
