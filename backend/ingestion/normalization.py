"""Shared, loss-aware normalization helpers for ingestion adapters."""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation
from typing import Any


PLACEHOLDERS = {
    "未知",
    "未知作者",
    "未知书名",
    "未知id",
    "未知 ID",
    "暂无",
    "暂无简介",
    "暂无文案",
    "获取失败",
    "抓取失败",
    "未加载",
    "--",
    "-",
    "n/a",
    "na",
    "null",
    "none",
    "nan",
}
UNIT_MULTIPLIERS = {
    "千": Decimal(1_000),
    "万": Decimal(10_000),
    "亿": Decimal(100_000_000),
}
TRAILING_UNITS = ("次", "人", "字", "票", "分", "个", "本", "篇", "章", "点击")


def normalize_text(value: Any, placeholders: tuple[str, ...] | set[str] | None = None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    tokens = PLACEHOLDERS if placeholders is None else {item.casefold() for item in placeholders}
    if text.casefold() in {item.casefold() for item in tokens}:
        return None
    return text


def normalize_source_id(value: Any) -> str | None:
    text = normalize_text(value)
    if text is None:
        return None
    text = text.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", text):
        return None
    return text


def parse_compact_number(value: Any) -> tuple[Decimal | None, str]:
    """Parse plain numbers and Chinese 千/万/亿 units without losing raw text."""
    text = normalize_text(value)
    if text is None:
        return None, "missing"

    normalized = text.replace(",", "").replace("，", "").replace(" ", "")
    multiplier = Decimal(1)
    for unit in UNIT_MULTIPLIERS:
        if unit in normalized:
            if normalized.count(unit) != 1:
                return None, "parse_failed"
            before, after = normalized.split(unit)
            if after:
                # Known count suffixes are accepted; additional text is not.
                suffix = after
                for ending in TRAILING_UNITS:
                    suffix = suffix.replace(ending, "")
                if suffix:
                    return None, "parse_failed"
            normalized = before
            multiplier = UNIT_MULTIPLIERS[unit]
            break

    for ending in TRAILING_UNITS:
        if normalized.endswith(ending):
            normalized = normalized[: -len(ending)]
            break

    if not re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", normalized):
        return None, "parse_failed"
    try:
        return Decimal(normalized) * multiplier, "parsed"
    except InvalidOperation:
        return None, "parse_failed"


def split_tags(value: Any) -> list[str]:
    text = normalize_text(value)
    if text is None:
        return []
    parts = re.split(r"[\s、,，|]+", text)
    output: list[str] = []
    seen: set[str] = set()
    for part in parts:
        label = part.strip()
        key = label.casefold()
        if label and key not in seen:
            seen.add(key)
            output.append(label)
    return output
