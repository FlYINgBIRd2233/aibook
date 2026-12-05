from __future__ import annotations

from datetime import datetime, timezone
from time import sleep
from typing import Any

from playwright.sync_api import sync_playwright

from ingestion.adapters.fanqie_detail import FanqieDetailFields, parse_fanqie_detail_html


DETAIL_URL = "https://fanqienovel.com/page/{source_work_id}"


def _result(
    fields: FanqieDetailFields,
    url: str,
    http_status: int | None,
    fetched_at_utc: datetime,
) -> dict[str, Any]:
    return {
        "source_work_id": fields.source_work_id,
        "source_url": url,
        "http_status": http_status,
        "request_status": fields.status,
        "title": fields.title,
        "word_count_raw": fields.word_count_raw,
        "word_count_value": fields.word_count_value,
        "error": fields.error,
        "fetched_at_utc": fetched_at_utc,
    }


def fetch_fanqie_word_counts(
    source_work_ids: list[str], *, delay_seconds: float = 0.25
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/122.0.0.0 Safari/537.36"
                )
            )
            try:
                for source_work_id in source_work_ids:
                    url = DETAIL_URL.format(source_work_id=source_work_id)
                    http_status = None
                    try:
                        response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        http_status = response.status if response else None
                        if response is None:
                            fields = FanqieDetailFields(
                                source_work_id, "request_failed", None, None, None,
                                "navigation returned no HTTP response",
                            )
                        elif http_status < 200 or http_status >= 300:
                            fields = FanqieDetailFields(
                                source_work_id, "request_failed", None, None, None,
                                f"HTTP {http_status}",
                            )
                        else:
                            fields = parse_fanqie_detail_html(
                                page.content(), source_work_id, http_status=http_status
                            )
                    except Exception as exc:
                        fields = FanqieDetailFields(
                            source_work_id,
                            "request_failed",
                            None,
                            None,
                            None,
                            f"{type(exc).__name__}: {exc}"[:1000],
                        )
                    fetched_at = datetime.now(timezone.utc).replace(tzinfo=None)
                    results.append(_result(fields, url, http_status, fetched_at))
                    if delay_seconds > 0:
                        sleep(delay_seconds)
            finally:
                browser.close()
    except Exception as exc:
        for source_work_id in source_work_ids[len(results):]:
            fields = FanqieDetailFields(
                source_work_id,
                "request_failed",
                None,
                None,
                None,
                f"detail browser unavailable: {type(exc).__name__}: {exc}"[:1000],
            )
            results.append(
                _result(fields, DETAIL_URL.format(source_work_id=source_work_id), None,
                        datetime.now(timezone.utc).replace(tzinfo=None))
            )
    return results
