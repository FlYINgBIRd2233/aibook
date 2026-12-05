from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from ingestion.adapters import fanqie
from ingestion.database import connect
from ingestion.service import _json
from ingestion.normalization import parse_compact_number


def select_fanqie_work_ids(
    *, work_ids: list[str] | None = None, missing_word_count: bool = False, limit: int = 30
) -> list[str]:
    requested = list(dict.fromkeys(str(value).strip() for value in (work_ids or []) if str(value).strip()))
    if not requested and not missing_word_count:
        raise ValueError("Provide --work-id or enable missing-word-count selection")
    if limit < 1 or limit > 500:
        raise ValueError("limit must be between 1 and 500")

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                "SELECT platform_id FROM platform WHERE platform_code=%s",
                (fanqie.PLATFORM_CODE,),
            )
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError("Fanqie platform is not seeded")
            platform_id = int(platform["platform_id"])
            selected: list[str] = []
            if requested:
                placeholders = ",".join(["%s"] * len(requested))
                cursor.execute(
                    f"""SELECT source_work_id FROM platform_work
                        WHERE platform_id=%s AND source_work_id IN ({placeholders})""",
                    (platform_id, *requested),
                )
                found = {row["source_work_id"] for row in cursor.fetchall()}
                missing = sorted(set(requested) - found)
                if missing:
                    raise ValueError(f"Unknown Fanqie platform work ID(s): {', '.join(missing)}")
                if missing_word_count:
                    cursor.execute(
                        f"""SELECT pw.source_work_id FROM platform_work pw
                            LEFT JOIN work_snapshot latest ON latest.work_snapshot_id=(
                              SELECT ws.work_snapshot_id FROM work_snapshot ws
                              WHERE ws.platform_work_id=pw.platform_work_id
                              ORDER BY ws.captured_at_utc DESC,ws.work_snapshot_id DESC LIMIT 1)
                            WHERE pw.platform_id=%s AND pw.source_work_id IN ({placeholders})
                              AND latest.word_count IS NULL""",
                        (platform_id, *requested),
                    )
                    selected.extend(row["source_work_id"] for row in cursor.fetchall())
                else:
                    selected.extend(requested)
            if missing_word_count and not requested:
                cursor.execute(
                    """SELECT pw.source_work_id
                       FROM platform_work pw
                       LEFT JOIN work_snapshot latest ON latest.work_snapshot_id=(
                         SELECT ws.work_snapshot_id FROM work_snapshot ws
                         WHERE ws.platform_work_id=pw.platform_work_id
                         ORDER BY ws.captured_at_utc DESC,ws.work_snapshot_id DESC LIMIT 1)
                       WHERE pw.platform_id=%s AND latest.word_count IS NULL
                       ORDER BY pw.platform_work_id LIMIT %s""",
                    (platform_id, limit),
                )
                for row in cursor.fetchall():
                    if row["source_work_id"] not in selected:
                        selected.append(row["source_work_id"])
            return selected[:limit]
    finally:
        connection.close()


def _decode_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return dict(value)
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, dict) else {}
        except json.JSONDecodeError:
            return {}
    return {}


def _result_fingerprint(results: list[dict[str, Any]]) -> str:
    canonical = []
    for row in sorted(results, key=lambda item: str(item.get("source_work_id"))):
        item = {
            "source_work_id": str(row.get("source_work_id")),
            "request_status": row.get("request_status"),
            "http_status": row.get("http_status"),
            "word_count_raw": row.get("word_count_raw"),
            "word_count_value": row.get("word_count_value"),
            "error_kind": (row.get("error") or "").split(":", 1)[0][:100],
        }
        if row.get("request_status") != "success":
            item["fetched_at_utc"] = str(row.get("fetched_at_utc"))
        canonical.append(item)
    return hashlib.sha256(_json(canonical).encode("utf-8")).hexdigest()


class FanqieDetailBatchError(RuntimeError):
    """A detail batch failed a precondition and was rolled back as a unit."""


def import_fanqie_detail_batch_atomic(
    results: list[dict[str, Any]], *, batch_key: str | None = None, dry_run: bool = False
) -> dict[str, Any]:
    """Write detail snapshots and inherited tags in one transaction.

    This path deliberately does not call the metric observation writer or any
    rank ingestion code. A missing identity or incomplete tag copy aborts the
    whole batch. A work whose word count is already present is counted as
    skipped; all other eligible works commit together.
    """
    if not results:
        raise ValueError("No detail results to import")
    source_ids = [str(row.get("source_work_id", "")).strip() for row in results]
    if any(not source_id for source_id in source_ids):
        raise ValueError("Every detail result must include a platform source work ID")
    if len(set(source_ids)) != len(source_ids):
        raise ValueError("Duplicate source work IDs in one detail batch")

    fingerprint = _result_fingerprint(results)
    stable_batch_key = batch_key or f"fanqie:detail:v2:{fingerprint}"
    if len(stable_batch_key) > 191:
        raise ValueError("Detail batch key exceeds 191 characters")
    fetched_at_by_id: dict[str, datetime] = {}
    for row in results:
        if row.get("request_status") != "success":
            raise FanqieDetailBatchError(
                f"Batch requires successful detail results; {row['source_work_id']} is {row.get('request_status')}"
            )
        if row.get("http_status") is None or not 200 <= int(row["http_status"]) < 300:
            raise FanqieDetailBatchError(f"Non-2xx detail response for {row['source_work_id']}")
        raw = str(row.get("word_count_raw") or "").strip()
        value = row.get("word_count_value")
        parsed, status = parse_compact_number(raw)
        if status != "parsed" or parsed is None or parsed <= 0 or parsed != int(parsed):
            raise FanqieDetailBatchError(f"Invalid raw wordNumber for {row['source_work_id']}")
        if value is None or int(value) != int(parsed):
            raise FanqieDetailBatchError(f"Raw and converted word counts disagree for {row['source_work_id']}")
        fetched_at = row.get("fetched_at_utc") or datetime.now(timezone.utc).replace(tzinfo=None)
        if isinstance(fetched_at, str):
            fetched_at = datetime.fromisoformat(fetched_at.replace("Z", "+00:00"))
        if getattr(fetched_at, "tzinfo", None):
            fetched_at = fetched_at.astimezone(timezone.utc).replace(tzinfo=None)
        fetched_at_by_id[row["source_work_id"]] = fetched_at

    connection = connect()
    summary = {
        "platform": fanqie.PLATFORM_CODE,
        "task_type": "detail_backfill",
        "input_rows": len(results),
        "request_success_rows": len(results),
        "request_failed_rows": 0,
        "updated_rows": 0,
        "skipped_rows": 0,
        "already_imported": False,
        "result_fingerprint": fingerprint,
        "idempotency_key": stable_batch_key,
        "dry_run": dry_run,
    }
    try:
        connection.begin()
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (fanqie.PLATFORM_CODE,))
            platform = cursor.fetchone()
            if not platform:
                raise FanqieDetailBatchError("Fanqie platform is not seeded")
            platform_id = int(platform["platform_id"])

            cursor.execute(
                "SELECT crawl_task_id,task_status,quality_status,task_config FROM crawl_task WHERE platform_id=%s AND idempotency_key=%s FOR UPDATE",
                (platform_id, stable_batch_key),
            )
            existing_task = cursor.fetchone()
            if existing_task:
                existing_config = _decode_json(existing_task.get("task_config"))
                if existing_config.get("result_fingerprint") != fingerprint:
                    raise FanqieDetailBatchError(
                        "Batch key already exists with a different result fingerprint"
                    )
                if existing_task["task_status"] in ("complete", "partial"):
                    summary.update({
                        "crawl_task_id": int(existing_task["crawl_task_id"]),
                        "task_status": existing_task["task_status"],
                        "quality_status": existing_task["quality_status"],
                        "already_imported": True,
                    })
                    connection.rollback()
                    return summary
                raise FanqieDetailBatchError(
                    f"Batch key is already held by nonterminal task {existing_task['crawl_task_id']}"
                )

            eligible: list[tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]] = []
            skipped_ids: list[str] = []
            for result in sorted(results, key=lambda item: str(item["source_work_id"])):
                source_work_id = str(result["source_work_id"])
                cursor.execute(
                    "SELECT platform_work_id FROM platform_work WHERE platform_id=%s AND source_work_id=%s FOR UPDATE",
                    (platform_id, source_work_id),
                )
                identity = cursor.fetchone()
                if not identity:
                    raise FanqieDetailBatchError(f"Fanqie work identity does not exist: {source_work_id}")
                platform_work_id = int(identity["platform_work_id"])
                cursor.execute(
                    "SELECT * FROM work_snapshot WHERE platform_work_id=%s ORDER BY captured_at_utc DESC,work_snapshot_id DESC LIMIT 1 FOR UPDATE",
                    (platform_work_id,),
                )
                latest = cursor.fetchone()
                if not latest:
                    raise FanqieDetailBatchError(f"Fanqie work has no source snapshot: {source_work_id}")
                if latest.get("word_count") is not None:
                    skipped_ids.append(source_work_id)
                    continue
                cursor.execute(
                    "SELECT tag_id,raw_label,source_order,mapping_status FROM work_tag WHERE work_snapshot_id=%s ORDER BY source_order",
                    (latest["work_snapshot_id"],),
                )
                tags = cursor.fetchall()
                if not tags:
                    raise FanqieDetailBatchError(f"Source snapshot has no inherited tags: {source_work_id}")
                eligible.append((result, latest, tags))

            summary["skipped_rows"] = len(skipped_ids)
            summary["skipped_source_work_ids"] = skipped_ids
            if not eligible:
                summary.update({"task_status": "complete", "quality_status": "unknown"})
                connection.rollback()
                return summary

            now = datetime.now(timezone.utc).replace(tzinfo=None)
            config = {
                "adapter": "fanqie_detail",
                "adapter_version": 1,
                "source_type": "detail_backfill",
                "quality_scope": ["word_count"],
                "phase": "complete",
                "request_success_count": len(results),
                "request_failed_count": 0,
                "result_fingerprint": fingerprint,
                "batch_source_work_ids": source_ids,
                "metric_observation_write": False,
                "rank_write": False,
                "ingest_phase_status": "succeeded",
            }
            cursor.execute(
                """INSERT INTO crawl_task
                   (platform_id,task_type,idempotency_key,source_file,source_file_sha256,started_at_utc,
                    completed_at_utc,task_status,quality_status,source_timezone,input_row_count,
                    success_count,skipped_count,failed_count,task_config)
                   VALUES (%s,'detail_backfill',%s,%s,%s,%s,%s,'complete','complete',%s,%s,%s,%s,0,%s)""",
                (platform_id, stable_batch_key, f"fanqie-detail://{fingerprint}", fingerprint,
                 now, now, fanqie.SOURCE_TIMEZONE, len(results), len(eligible), len(skipped_ids), _json(config)),
            )
            crawl_task_id = int(cursor.lastrowid)

            for result, latest, tags in eligible:
                source_work_id = str(result["source_work_id"])
                platform_work_id = int(latest["platform_work_id"])
                fetched_at = fetched_at_by_id[source_work_id]
                raw_record = {
                    "source_work_id": source_work_id,
                    "source_url": result.get("source_url"),
                    "http_status": int(result["http_status"]),
                    "request_status": "success",
                    "word_count_raw": str(result["word_count_raw"]),
                    "word_count_value": int(result["word_count_value"]),
                    "fetched_at_utc": fetched_at,
                    "quality_scope": ["word_count"],
                    "source_type": "detail_backfill",
                }
                record_quality = (
                    "pending_review"
                    if any(tag.get("mapping_status") == "pending_review" for tag in tags)
                    else "complete"
                )
                cursor.execute(
                    """INSERT INTO crawl_record
                       (crawl_task_id,platform_work_id,source_record_key,record_status,quality_status,
                        missing_fields,error_message,raw_record,recorded_at_utc)
                       VALUES (%s,%s,%s,'success',%s,NULL,NULL,%s,%s)""",
                    (crawl_task_id, platform_work_id, f"work:{source_work_id}", record_quality,
                     _json(raw_record), fetched_at),
                )
                crawl_record_id = int(cursor.lastrowid)

                raw_attributes = _decode_json(latest.get("raw_attributes"))
                raw_attributes["fanqie_detail_backfill"] = {
                    "source_type": "detail_backfill",
                    "source_url": result.get("source_url"),
                    "http_status": int(result["http_status"]),
                    "word_number_raw": str(result["word_count_raw"]),
                    "fetched_at_utc": fetched_at,
                    "tags_inherited_from_work_snapshot_id": int(latest["work_snapshot_id"]),
                }
                cursor.execute(
                    """INSERT INTO work_snapshot
                       (platform_work_id,crawl_record_id,captured_at_utc,title,author,description,
                        word_count,word_count_raw,serial_status,serial_status_raw,latest_chapter,
                        platform_updated_at_utc,platform_updated_at_raw,source_timezone,raw_attributes)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (platform_work_id, crawl_record_id, fetched_at, latest.get("title"), latest.get("author"),
                     latest.get("description"), int(result["word_count_value"]), str(result["word_count_raw"]),
                     latest.get("serial_status"), latest.get("serial_status_raw"), latest.get("latest_chapter"),
                     latest.get("platform_updated_at_utc"), latest.get("platform_updated_at_raw"),
                     latest.get("source_timezone") or fanqie.SOURCE_TIMEZONE, _json(raw_attributes)),
                )
                new_snapshot_id = int(cursor.lastrowid)
                cursor.execute(
                    """INSERT INTO work_tag
                       (work_snapshot_id,tag_id,raw_label,source_order,mapping_status)
                       SELECT %s,tag_id,raw_label,source_order,mapping_status
                       FROM work_tag WHERE work_snapshot_id=%s ORDER BY source_order""",
                    (new_snapshot_id, latest["work_snapshot_id"]),
                )
                if int(cursor.rowcount) != len(tags):
                    raise FanqieDetailBatchError(
                        f"Inherited tag count mismatch for {source_work_id}: expected {len(tags)}, copied {cursor.rowcount}"
                    )
                summary["updated_rows"] += 1

            quality = "pending_review" if any(
                tag.get("mapping_status") == "pending_review" for _, _, tags in eligible for tag in tags
            ) else "complete"
            if quality != "complete":
                cursor.execute("UPDATE crawl_task SET quality_status=%s WHERE crawl_task_id=%s", (quality, crawl_task_id))
            summary.update({
                "crawl_task_id": crawl_task_id,
                "task_status": "complete",
                "quality_status": quality,
            })
        if dry_run:
            connection.rollback()
            summary["task_status"] = "dry_run_rolled_back"
            summary["database_writes"] = 0
        else:
            connection.commit()
            summary["database_writes"] = 1
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def create_fanqie_detail_task(source_work_ids: list[str], *, dry_run: bool = False) -> dict[str, Any]:
    """Commit the task row before the caller begins any detail-page requests."""
    if not source_work_ids:
        raise ValueError("A detail task requires at least one source work ID")
    started_at_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    run_key = f"fanqie:detail:run:{uuid4().hex}"
    config = {
        "adapter": "fanqie_detail",
        "adapter_version": 1,
        "quality_scope": ["word_count"],
        "phase": "request",
        "request_started_at_utc": started_at_utc.isoformat(sep=" "),
        "requested_work_count": len(source_work_ids),
        "dry_run": dry_run,
    }
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (fanqie.PLATFORM_CODE,))
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError("Fanqie platform is not seeded")
            cursor.execute(
                """INSERT INTO crawl_task
                   (platform_id,task_type,idempotency_key,source_file,started_at_utc,
                    task_status,quality_status,source_timezone,input_row_count,task_config)
                   VALUES (%s,'detail_backfill',%s,%s,%s,'running','unknown',%s,%s,%s)""",
                (
                    int(platform["platform_id"]), run_key, f"fanqie-detail://run/{run_key}",
                    started_at_utc, fanqie.SOURCE_TIMEZONE, len(source_work_ids), _json(config),
                ),
            )
            task_id = int(cursor.lastrowid)
        connection.commit()
        return {"crawl_task_id": task_id, "started_at_utc": started_at_utc, "idempotency_key": run_key}
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def mark_fanqie_detail_task_failed(
    crawl_task_id: int,
    *,
    phase: str,
    error: str,
    request_success_count: int = 0,
    request_failed_count: int = 0,
    result_fingerprint: str | None = None,
) -> None:
    """Record request- or ingest-stage failures after the business transaction rolls back."""
    completed_at = datetime.now(timezone.utc).replace(tzinfo=None)
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_config FROM crawl_task WHERE crawl_task_id=%s", (crawl_task_id,))
            row = cursor.fetchone()
            if not row:
                raise RuntimeError(f"Detail task {crawl_task_id} disappeared before failure recording")
            config = _decode_json(row.get("task_config"))
            config.update({
                "phase": "failed",
                "failure_phase": phase,
                "failure_detail": error[:3000],
                "ingest_phase_status": "failed" if phase == "ingest" else "not_started",
                "request_success_count": request_success_count,
                "request_failed_count": request_failed_count,
            })
            if result_fingerprint:
                config["result_fingerprint"] = result_fingerprint
            cursor.execute(
                """UPDATE crawl_task SET completed_at_utc=%s,task_status='failed',quality_status='unknown',
                   success_count=%s,failed_count=%s,error_summary=%s,task_config=%s WHERE crawl_task_id=%s""",
                (
                    completed_at, request_success_count, request_failed_count,
                    f"{phase}_failed: {error}"[:4000], _json(config), crawl_task_id,
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _persist_dry_run_task_result(
    crawl_task_id: int, *, task_status: str, quality_status: str,
    success_count: int, failed_count: int, result_fingerprint: str,
    request_completed_at_utc: datetime | None,
) -> None:
    """Keep the operational task audit while rolling back all business rows."""
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_config FROM crawl_task WHERE crawl_task_id=%s", (crawl_task_id,))
            row = cursor.fetchone()
            if not row:
                raise RuntimeError(f"Detail task {crawl_task_id} disappeared after dry-run rollback")
            config = _decode_json(row.get("task_config"))
            config.update({
                "phase": "complete",
                "result_fingerprint": result_fingerprint,
                "request_success_count": success_count,
                "request_failed_count": failed_count,
                "request_completed_at_utc": request_completed_at_utc.isoformat(sep=" ") if request_completed_at_utc else None,
                "request_phase_status": "failed" if failed_count and not success_count else "partial" if failed_count else "complete",
                "quality_status": quality_status,
                "dry_run": True,
                "business_writes_rolled_back": True,
                "ingest_phase_status": "rolled_back_dry_run",
            })
            cursor.execute(
                """UPDATE crawl_task SET completed_at_utc=%s,task_status=%s,quality_status=%s,
                   success_count=%s,failed_count=%s,task_config=%s WHERE crawl_task_id=%s""",
                (
                    datetime.now(timezone.utc).replace(tzinfo=None), task_status, quality_status,
                    success_count, failed_count, _json(config), crawl_task_id,
                ),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _set_detail_task_phase(crawl_task_id: int, phase: str) -> None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT task_config FROM crawl_task WHERE crawl_task_id=%s", (crawl_task_id,))
            row = cursor.fetchone()
            if not row:
                raise RuntimeError(f"Detail task {crawl_task_id} does not exist")
            config = _decode_json(row.get("task_config"))
            config["phase"] = phase
            if phase == "ingest":
                config["ingest_started_at_utc"] = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ")
            cursor.execute(
                "UPDATE crawl_task SET task_config=%s WHERE crawl_task_id=%s",
                (_json(config), crawl_task_id),
            )
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _quality_for_detail(status: str, remaining_missing: list[Any], pending_tags: bool) -> str:
    if status in ("request_failed", "unknown"):
        return "unknown"
    if status in ("field_missing", "parse_failed") or remaining_missing:
        return "partial"
    if pending_tags:
        return "pending_review"
    return "complete"


def import_fanqie_detail_results(
    results: list[dict[str, Any]], *, dry_run: bool = False, crawl_task_id: int | None = None
) -> dict[str, Any]:
    """Compatibility entry point routed through the atomic, metric-free writer."""
    if crawl_task_id is not None:
        raise ValueError(
            "Pre-created detail tasks are not accepted; task creation must share the business transaction"
        )
    return import_fanqie_detail_batch_atomic(results, dry_run=dry_run)
