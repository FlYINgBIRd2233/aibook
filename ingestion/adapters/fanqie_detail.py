from __future__ import annotations

import json
import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from ingestion.normalization import normalize_source_id, parse_compact_number


@dataclass(frozen=True)
class FanqieDetailFields:
    source_work_id: str
    status: str
    title: str | None
    word_count_raw: str | None
    word_count_value: int | None
    error: str | None = None


def _object_after_marker(source: str, marker: re.Pattern[str]) -> str | None:
    match = marker.search(source)
    if not match:
        return None
    start = source.find("{", match.start())
    if start < 0:
        return None
    depth = 0
    quoted = False
    escaped = False
    for index in range(start, len(source)):
        char = source[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start : index + 1]
    return None


def _json_string(raw: str) -> str:
    try:
        return json.loads('"' + raw + '"')
    except json.JSONDecodeError:
        return raw.replace(r"\u002F", "/")


def _failure(source_work_id: str, status: str, error: str) -> FanqieDetailFields:
    return FanqieDetailFields(source_work_id, status, None, None, None, error)


def parse_fanqie_detail_html(
    html: str,
    expected_source_work_id: str,
    *,
    http_status: int = 200,
) -> FanqieDetailFields:
    source_work_id = normalize_source_id(expected_source_work_id)
    if not source_work_id:
        return _failure(str(expected_source_work_id), "parse_failed", "invalid requested work ID")
    if http_status < 200 or http_status >= 300:
        return _failure(source_work_id, "request_failed", f"HTTP {http_status}")

    page_state = _object_after_marker(html, re.compile(r'["\']page["\']\s*:'))
    if page_state is None:
        return _failure(source_work_id, "parse_failed", "Fanqie page state was not found")

    id_match = re.search(r'["\']bookId["\']\s*:\s*["\']?([A-Za-z0-9_-]+)', page_state)
    if not id_match or id_match.group(1) != source_work_id:
        return _failure(source_work_id, "parse_failed", "detail page book ID did not match the requested ID")

    title_match = re.search(r'["\']bookName["\']\s*:\s*"((?:\\.|[^"\\])*)"', page_state)
    title = _json_string(title_match.group(1)).strip() if title_match else None
    word_match = re.search(
        r'["\']wordNumber["\']\s*:\s*("(?:\\.|[^"\\])*"|null|-?\d+(?:\.\d+)?)',
        page_state,
    )
    if not word_match or word_match.group(1) == "null":
        return FanqieDetailFields(source_work_id, "field_missing", title, None, None, "wordNumber is missing")

    token = word_match.group(1)
    raw_value: Any = json.loads(token) if token.startswith('"') else token
    raw_text = str(raw_value).strip() if raw_value is not None else None
    value, parse_status = parse_compact_number(raw_text)
    if (
        parse_status != "parsed"
        or value is None
        or value <= 0
        or value != value.to_integral_value()
        or value > Decimal("9223372036854775807")
    ):
        return FanqieDetailFields(
            source_work_id,
            "parse_failed",
            title,
            raw_text,
            None,
            "wordNumber is not a positive integer word count",
        )
    return FanqieDetailFields(source_work_id, "success", title, raw_text, int(value), None)
