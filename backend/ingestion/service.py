"""Transactional persistence for the first platform adapter (Fanqie)."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ingestion.adapters import fanqie
from ingestion.adapters import qidian
from ingestion.adapters import qimao
from ingestion.adapters import jinjiang
from ingestion.database import connect


def utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)


def _metric_id(cursor, platform_id: int, code: str) -> int:
    cursor.execute(
        "SELECT metric_definition_id FROM metric_definition "
        "WHERE platform_id=%s AND metric_code=%s",
        (platform_id, code),
    )
    row = cursor.fetchone()
    if not row:
        raise RuntimeError(f"Missing metric_definition for {fanqie.PLATFORM_CODE}.{code}")
    return int(row["metric_definition_id"])


def _upsert_tag_alias(cursor, platform_id: int, raw_label: str) -> tuple[int | None, str]:
    # Keep unreviewed platform labels separate. A globally shared canonical
    # tag is assigned only after a human confirms the mapping.
    cursor.execute(
        "INSERT INTO tag_alias (platform_id, raw_label, tag_id, mapping_status) "
        "VALUES (%s, %s, NULL, 'pending_review') "
        "ON DUPLICATE KEY UPDATE tag_alias_id=LAST_INSERT_ID(tag_alias_id)",
        (platform_id, raw_label),
    )
    cursor.execute(
        "SELECT tag_id,mapping_status FROM tag_alias WHERE platform_id=%s AND raw_label=%s",
        (platform_id, raw_label),
    )
    alias = cursor.fetchone()
    tag_id = int(alias["tag_id"]) if alias and alias["tag_id"] is not None else None
    return tag_id, (alias["mapping_status"] if alias else "pending_review")


def _insert_metric(
    cursor,
    *,
    metric_definition_id: int,
    platform_work_id: int,
    crawl_record_id: int,
    observed_at_utc: datetime,
    raw_value: str | None,
    numeric_value,
    value_status: str,
    source_timezone: str,
) -> None:
    value = format(numeric_value, "f") if numeric_value is not None else None
    cursor.execute(
        """INSERT INTO metric_observation
           (metric_definition_id, platform_work_id, crawl_record_id,
            observed_at_utc, numeric_value, raw_value, value_status, source_timezone)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
           ON DUPLICATE KEY UPDATE
             metric_observation_id=LAST_INSERT_ID(metric_observation_id)""",
        (
            metric_definition_id,
            platform_work_id,
            crawl_record_id,
            observed_at_utc,
            value,
            raw_value,
            value_status,
            source_timezone,
        ),
    )


def classify_task_status(saved_rows: int, failed_rows: int) -> str:
    if saved_rows <= 0:
        return "failed"
    return "partial" if failed_rows > 0 else "complete"


def aggregate_quality(partial_rows: int, pending_review_rows: int, complete_rows: int) -> str:
    if partial_rows:
        return "partial"
    if pending_review_rows:
        return "pending_review"
    if complete_rows:
        return "complete"
    return "unknown"


def import_fanqie_csv(
    csv_path: str | Path,
    *,
    batch_key: str | None = None,
    dry_run: bool = False,
    rank_definition_code: str = fanqie.RANK_DEFINITION_CODE,
) -> dict[str, Any]:
    path = Path(csv_path).resolve(strict=True)
    file_bytes = path.read_bytes()
    source_hash = hashlib.sha256(file_bytes).hexdigest()
    rows = []
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        rows.extend(csv.DictReader(stream))
    return _import_fanqie_rows(
        rows, batch_key=batch_key, dry_run=dry_run,
        rank_definition_code=rank_definition_code,
        source_file=str(path), source_hash=source_hash,
        captured_at_utc=datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).replace(tzinfo=None),
        task_type="file_import", captured_at_source="file_mtime_estimate",
    )


def import_fanqie_records(
    rows: list[dict[str, Any]], *, batch_key: str, dry_run: bool = False,
    rank_definition_code: str = fanqie.RANK_DEFINITION_CODE,
    captured_at_utc: datetime | None = None,
) -> dict[str, Any]:
    """Persist structured Fanqie crawler rows without a CSV round trip."""
    rows = [dict(row) for row in rows]
    captured_at_utc = utc_naive(captured_at_utc or datetime.now(timezone.utc))
    payload_hash = hashlib.sha256(_json(rows).encode("utf-8")).hexdigest()
    return _import_fanqie_rows(
        rows, batch_key=batch_key, dry_run=dry_run,
        rank_definition_code=rank_definition_code,
        source_file=f"fanqie-live://{rank_definition_code}/{batch_key}",
        source_hash=payload_hash, captured_at_utc=captured_at_utc,
        task_type="live_crawl", captured_at_source="crawler_capture_time",
    )


def _import_fanqie_rows(
    rows: list[dict[str, Any]], *, batch_key: str | None, dry_run: bool,
    rank_definition_code: str, source_file: str, source_hash: str,
    captured_at_utc: datetime, task_type: str, captured_at_source: str,
) -> dict[str, Any]:
    idempotency_key = f"fanqie:{rank_definition_code}:{batch_key or source_hash}"
    started_at_utc = datetime.now(timezone.utc).replace(tzinfo=None)
    adapted_rows = [fanqie.adapt_row(row) for row in rows]
    summary: dict[str, Any] = {
        "platform": fanqie.PLATFORM_CODE,
        "rank_definition_code": rank_definition_code,
        "source_file": source_file,
        "source_sha256": source_hash,
        "input_rows": len(rows),
        "saved_rows": 0,
        "partial_rows": 0,
        "pending_review_rows": 0,
        "complete_rows": 0,
        "failed_rows": 0,
        "tags_saved": 0,
        "new_identity_count": 0,
        "new_source_work_ids": [],
        "new_snapshot_count": 0,
        "rank_items_written": 0,
        "metric_observations_written": 0,
        "tags_written": 0,
        "quality_issue_count": 0,
        "dry_run": dry_run,
        "already_imported": False,
        "captured_at_utc_estimate": captured_at_utc.isoformat(sep=" "),
    }

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (fanqie.PLATFORM_CODE,))
            platform_row = cursor.fetchone()
            if not platform_row:
                raise RuntimeError("Fanqie platform is not seeded in the database")
            platform_id = int(platform_row["platform_id"])

            cursor.execute(
                """SELECT rank_definition_id,source_url,source_category,channel,board_type,
                          check_supported,execute_supported FROM rank_definition
                   WHERE platform_id=%s AND definition_code=%s AND is_active=1""",
                (platform_id, rank_definition_code),
            )
            rank_definition_row = cursor.fetchone()
            if not rank_definition_row:
                raise RuntimeError(f"Fanqie rank definition is not active: {rank_definition_code}")
            # A rollback-only ingestion rehearsal is safe for any active catalog
            # row. check_supported governs workflow checks; it is not a schema gate.
            if not dry_run and not rank_definition_row["execute_supported"]:
                raise RuntimeError(f"Fanqie rank target is not enabled for formal ingestion: {rank_definition_code}")
            rank_definition_id = int(rank_definition_row["rank_definition_id"])
            summary["rank_definition_id"] = rank_definition_id

            cursor.execute(
                """INSERT INTO crawl_task
                   (platform_id, task_type, idempotency_key, source_file,
                    source_file_sha256, started_at_utc, task_status,
                    source_timezone, input_row_count, task_config)
                   VALUES (%s, %s, %s, %s, %s, %s, 'running', %s, %s, %s)
                   ON DUPLICATE KEY UPDATE crawl_task_id=LAST_INSERT_ID(crawl_task_id)""",
                (
                    platform_id,
                    task_type,
                    idempotency_key,
                    source_file,
                    source_hash,
                    started_at_utc,
                    fanqie.SOURCE_TIMEZONE,
                    len(rows),
                    _json({
                        "adapter": "fanqie",
                        "adapter_version": 2,
                        "rank_definition_id": rank_definition_id,
                        "rank_definition_code": rank_definition_code,
                        "source_url": rank_definition_row["source_url"],
                        "source_category": rank_definition_row["source_category"],
                        "channel": rank_definition_row["channel"],
                        "board_type": rank_definition_row["board_type"],
                        "captured_at_source": captured_at_source,
                        "period_text_field": "排行版更新日期",
                    }),
                ),
            )
            crawl_task_id = int(cursor.lastrowid)
            cursor.execute(
                "SELECT task_status FROM crawl_task WHERE crawl_task_id=%s",
                (crawl_task_id,),
            )
            existing_task = cursor.fetchone()
            if existing_task and existing_task["task_status"] in ("complete", "partial"):
                summary.update({"already_imported": True, "task_status": existing_task["task_status"]})
                if dry_run:
                    connection.rollback()
                else:
                    connection.commit()
                return summary

            cursor.execute(
                """INSERT INTO rank_snapshot
                   (rank_definition_id, crawl_task_id, captured_at_utc,
                    source_period_text, snapshot_status, source_batch_key, raw_metadata)
                   VALUES (%s, %s, %s, %s, 'time_estimated', %s, %s)
                   ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                (
                    rank_definition_id,
                    crawl_task_id,
                    captured_at_utc,
                    adapted_rows[0].source_period_text if adapted_rows else None,
                    idempotency_key,
                    _json({
                        "source_file": Path(source_file).name if not source_file.startswith("fanqie-live://") else None,
                        "source_file_mtime_used_as_capture_estimate": captured_at_source == "file_mtime_estimate",
                        "captured_at_source": captured_at_source,
                        "rank_definition_code": rank_definition_code,
                        "source_url": rank_definition_row["source_url"],
                        "source_category": rank_definition_row["source_category"],
                        "channel": rank_definition_row["channel"],
                        "board_type": rank_definition_row["board_type"],
                    }),
                ),
            )
            rank_snapshot_id = int(cursor.lastrowid)

            reading_metric_id = _metric_id(cursor, platform_id, "reading_count")
            word_count_metric_id = _metric_id(cursor, platform_id, "word_count")

            for row_number, (raw_row, record) in enumerate(zip(rows, adapted_rows), start=1):
                source_record_key = f"work:{record.source_work_id}" if record.source_work_id else f"row:{row_number}"
                cursor.execute("SAVEPOINT row_ingest")
                try:
                    if not record.source_work_id:
                        raise ValueError("missing or invalid platform source work ID")
                    if record.rank_position is None:
                        raise ValueError("missing or invalid rank position")

                    cursor.execute(
                        "SELECT 1 FROM platform_work WHERE platform_id=%s AND source_work_id=%s FOR UPDATE",
                        (platform_id, record.source_work_id),
                    )
                    is_new_identity = cursor.fetchone() is None

                    cursor.execute(
                        """INSERT INTO platform_work
                           (platform_id, source_work_id, canonical_url, identity_method,
                            identity_confidence, first_seen_at_utc, last_seen_at_utc)
                           VALUES (%s, %s, %s, 'source_id', 1.000, %s, %s)
                           ON DUPLICATE KEY UPDATE
                             platform_work_id=LAST_INSERT_ID(platform_work_id),
                             last_seen_at_utc=GREATEST(last_seen_at_utc, VALUES(last_seen_at_utc))""",
                        (platform_id, record.source_work_id, record.canonical_url, captured_at_utc, captured_at_utc),
                    )
                    platform_work_id = int(cursor.lastrowid)

                    row_status = "success"
                    row_pending_review = False
                    for raw_label in record.tags:
                        cursor.execute(
                            "SELECT mapping_status FROM tag_alias WHERE platform_id=%s AND raw_label=%s",
                            (platform_id, raw_label),
                        )
                        alias_status = cursor.fetchone()
                        if not alias_status or alias_status["mapping_status"] == "pending_review":
                            row_pending_review = True
                    row_quality = (
                        "partial" if record.missing_fields
                        else "pending_review" if row_pending_review
                        else "complete"
                    )
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id, platform_work_id, source_record_key,
                            record_status, quality_status, missing_fields, error_message, raw_record, recorded_at_utc)
                           VALUES (%s, %s, %s, %s, %s, %s, NULL, %s, %s)
                           ON DUPLICATE KEY UPDATE
                             crawl_record_id=LAST_INSERT_ID(crawl_record_id),
                             platform_work_id=VALUES(platform_work_id),
                             record_status=VALUES(record_status),
                             quality_status=VALUES(quality_status),
                             missing_fields=VALUES(missing_fields),
                             error_message=NULL,
                             raw_record=VALUES(raw_record),
                             recorded_at_utc=VALUES(recorded_at_utc)""",
                        (
                            crawl_task_id,
                            platform_work_id,
                            source_record_key,
                            row_status,
                            row_quality,
                            _json(record.missing_fields) if record.missing_fields else None,
                            _json(raw_row),
                            started_at_utc,
                        ),
                    )
                    crawl_record_id = int(cursor.lastrowid)

                    cursor.execute(
                        """INSERT INTO work_snapshot
                           (platform_work_id, crawl_record_id, captured_at_utc, title,
                            author, description, serial_status, serial_status_raw,
                            source_timezone, raw_attributes)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                           ON DUPLICATE KEY UPDATE
                             work_snapshot_id=LAST_INSERT_ID(work_snapshot_id)""",
                        (
                            platform_work_id,
                            crawl_record_id,
                            captured_at_utc,
                            record.title,
                            record.author,
                            record.description,
                            record.serial_status,
                            raw_row.get("连载状态"),
                            fanqie.SOURCE_TIMEZONE,
                            _json({"source_columns": list(raw_row.keys())}),
                        ),
                    )
                    work_snapshot_id = int(cursor.lastrowid)

                    row_tag_count = 0
                    for tag_order, raw_label in enumerate(record.tags, start=1):
                        tag_id, mapping_status = _upsert_tag_alias(cursor, platform_id, raw_label)
                        cursor.execute(
                            """INSERT INTO work_tag
                               (work_snapshot_id, tag_id, raw_label, source_order, mapping_status)
                               VALUES (%s, %s, %s, %s, %s)
                               ON DUPLICATE KEY UPDATE work_tag_id=LAST_INSERT_ID(work_tag_id)""",
                            (work_snapshot_id, tag_id, raw_label, tag_order, mapping_status),
                        )
                        row_tag_count += 1

                    _insert_metric(
                        cursor,
                        metric_definition_id=reading_metric_id,
                        platform_work_id=platform_work_id,
                        crawl_record_id=crawl_record_id,
                        observed_at_utc=captured_at_utc,
                        raw_value=record.reading_count_raw,
                        numeric_value=record.reading_count_value,
                        value_status=record.reading_count_status,
                        source_timezone=fanqie.SOURCE_TIMEZONE,
                    )
                    _insert_metric(
                        cursor,
                        metric_definition_id=word_count_metric_id,
                        platform_work_id=platform_work_id,
                        crawl_record_id=crawl_record_id,
                        observed_at_utc=captured_at_utc,
                        raw_value=record.word_count_raw,
                        numeric_value=record.word_count_value,
                        value_status=record.word_count_status,
                        source_timezone=fanqie.SOURCE_TIMEZONE,
                    )

                    cursor.execute(
                        """INSERT INTO rank_item
                           (rank_snapshot_id, platform_work_id, crawl_record_id,
                            rank_position, displayed_metrics, raw_record)
                           VALUES (%s, %s, %s, %s, %s, %s)
                           ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                        (
                            rank_snapshot_id,
                            platform_work_id,
                            crawl_record_id,
                            record.rank_position,
                            _json({"reading_count": record.reading_count_raw}),
                            _json(raw_row),
                        ),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["saved_rows"] += 1
                    summary["tags_saved"] += row_tag_count
                    summary["tags_written"] += row_tag_count
                    summary["new_snapshot_count"] += 1
                    if is_new_identity:
                        summary["new_identity_count"] += 1
                        summary["new_source_work_ids"].append(record.source_work_id)
                    summary["rank_items_written"] += 1
                    summary["metric_observations_written"] += 2
                    summary["quality_issue_count"] += len(record.missing_fields)
                    if row_quality == "partial":
                        summary["partial_rows"] += 1
                    elif row_quality == "pending_review":
                        summary["pending_review_rows"] += 1
                    elif row_quality == "complete":
                        summary["complete_rows"] += 1
                except Exception as exc:
                    cursor.execute("ROLLBACK TO SAVEPOINT row_ingest")
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id, platform_work_id, source_record_key,
                            record_status, quality_status, missing_fields, error_message, raw_record, recorded_at_utc)
                           VALUES (%s, NULL, %s, 'ingest_failed', 'unknown', %s, %s, %s, %s)
                           ON DUPLICATE KEY UPDATE
                             crawl_record_id=LAST_INSERT_ID(crawl_record_id),
                             record_status='ingest_failed',
                             error_message=VALUES(error_message),
                             raw_record=VALUES(raw_record),
                             recorded_at_utc=VALUES(recorded_at_utc)""",
                        (
                            crawl_task_id,
                            source_record_key,
                            _json(record.missing_fields) if record.missing_fields else None,
                            str(exc)[:4000],
                            _json(raw_row),
                            started_at_utc,
                        ),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["failed_rows"] += 1

            task_status = classify_task_status(summary["saved_rows"], summary["failed_rows"])
            task_quality = aggregate_quality(
                summary["partial_rows"], summary["pending_review_rows"], summary["complete_rows"]
            )
            cursor.execute(
                """UPDATE crawl_task
                   SET completed_at_utc=%s, task_status=%s, quality_status=%s, success_count=%s,
                       skipped_count=0, failed_count=%s,
                       error_summary=%s
                   WHERE crawl_task_id=%s""",
                (
                    datetime.now(timezone.utc).replace(tzinfo=None),
                    task_status,
                    task_quality,
                    summary["saved_rows"],
                    summary["failed_rows"],
                    f"{summary['failed_rows']} row(s) failed ingestion"
                    if summary["failed_rows"]
                    else None,
                    crawl_task_id,
                ),
            )
            summary.update({"task_status": task_status, "quality_status": task_quality,
                            "crawl_task_id": crawl_task_id, "rank_snapshot_id": rank_snapshot_id})

        if dry_run:
            connection.rollback()
        else:
            connection.commit()
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def import_qidian_records(
    rows: list[dict[str, Any]], *, batch_key: str, dry_run: bool = False,
    rank_definition_code: str = qidian.RANK_DEFINITION_CODE,
) -> dict[str, Any]:
    """Persist live Qidian crawler rows through the shared relational model."""
    adapted = [qidian.adapt_row(row) for row in rows]
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    batch_key = f"qidian:{rank_definition_code}:{batch_key}"
    summary = {"platform": "qidian", "rank_definition_code": rank_definition_code,
               "input_rows": len(rows), "saved_rows": 0, "failed_rows": 0,
               "new_identity_count": 0, "new_source_work_ids": [],
               "new_snapshot_count": 0, "rank_items_written": 0,
               "metric_observations_written": 0, "tags_written": 0,
               "quality_issue_count": 0,
               "request_failed_rows": 0,
               "partial_rows": 0, "pending_review_rows": 0, "complete_rows": 0,
               "tags_saved": 0, "dry_run": dry_run, "already_imported": False}
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (qidian.PLATFORM_CODE,))
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError("Qidian platform is not seeded")
            platform_id = int(platform["platform_id"])
            cursor.execute(
                "SELECT rank_definition_id,source_url FROM rank_definition WHERE platform_id=%s AND definition_code=%s AND is_active=1",
                (platform_id, rank_definition_code),
            )
            rank = cursor.fetchone()
            if not rank:
                raise RuntimeError(f"Qidian rank definition is not active: {rank_definition_code}")
            rank_id = int(rank["rank_definition_id"])
            cursor.execute(
                """INSERT INTO crawl_task
                   (platform_id,task_type,idempotency_key,started_at_utc,task_status,source_timezone,
                    input_row_count,task_config)
                   VALUES (%s,'live_crawl',%s,%s,'running',%s,%s,%s)
                   ON DUPLICATE KEY UPDATE crawl_task_id=LAST_INSERT_ID(crawl_task_id)""",
                (platform_id, batch_key, started, qidian.SOURCE_TIMEZONE, len(rows),
                 _json({"adapter":"qidian","rank_definition_code":rank_definition_code,
                        "source_url":rank["source_url"],"live_crawl":True})),
            )
            task_id = int(cursor.lastrowid)
            cursor.execute("SELECT task_status FROM crawl_task WHERE crawl_task_id=%s", (task_id,))
            existing = cursor.fetchone()
            if existing and existing["task_status"] in ("complete", "partial"):
                summary.update({"already_imported": True, "task_status": existing["task_status"], "crawl_task_id":task_id})
                if dry_run: connection.rollback()
                else: connection.commit()
                return summary
            cursor.execute(
                """INSERT INTO rank_snapshot
                   (rank_definition_id,crawl_task_id,captured_at_utc,snapshot_status,source_batch_key,raw_metadata)
                   VALUES (%s,%s,%s,'time_estimated',%s,%s)
                   ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                (rank_id, task_id, started, batch_key,
                 _json({"source_url":rank["source_url"],"capture_time":"crawl_started_at_utc"})),
            )
            rank_snapshot_id = int(cursor.lastrowid)
            metric_ids = {code: _metric_id(cursor, platform_id, code) for code in (
                "word_count", "total_recommend", "weekly_recommend", "monthly_ticket_count",
                "monthly_ticket_rank", "weekly_reward_people")}
            for index, (raw, rec) in enumerate(zip(rows, adapted), 1):
                source_key = f"work:{rec.source_work_id}" if rec.source_work_id else f"url:{rec.canonical_url}"
                cursor.execute("SAVEPOINT row_ingest")
                try:
                    if not rec.source_work_id and not rec.canonical_url: raise ValueError("missing both Qidian source work ID and canonical URL")
                    if rec.rank_position is None: raise ValueError("missing or invalid rank position")
                    record_status = "request_failed" if rec.record_status == "request_failed" else "success"
                    if rec.source_work_id:
                        cursor.execute("SELECT 1 FROM platform_work WHERE platform_id=%s AND source_work_id=%s FOR UPDATE",
                                       (platform_id, rec.source_work_id))
                        is_new_identity = cursor.fetchone() is None
                    else:
                        is_new_identity = False
                    cursor.execute(
                        """INSERT INTO platform_work
                           (platform_id,source_work_id,canonical_url,identity_method,identity_confidence,first_seen_at_utc,last_seen_at_utc)
                           VALUES (%s,%s,%s,'source_id',1,%s,%s)
                           ON DUPLICATE KEY UPDATE platform_work_id=LAST_INSERT_ID(platform_work_id),last_seen_at_utc=GREATEST(last_seen_at_utc,VALUES(last_seen_at_utc))""",
                        (platform_id,rec.source_work_id,rec.canonical_url,started,started),
                    )
                    work_id = int(cursor.lastrowid)
                    pending_tags = False
                    for tag in rec.tags:
                        cursor.execute("SELECT mapping_status FROM tag_alias WHERE platform_id=%s AND raw_label=%s", (platform_id,tag))
                        found = cursor.fetchone()
                        if not found or found["mapping_status"] == "pending_review": pending_tags = True
                    quality = "partial" if rec.missing_fields else "pending_review" if pending_tags or any(m.status == "pending_review" for m in rec.metrics.values()) else "complete"
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id,platform_work_id,source_record_key,record_status,quality_status,missing_fields,raw_record,recorded_at_utc)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE crawl_record_id=LAST_INSERT_ID(crawl_record_id),platform_work_id=VALUES(platform_work_id),record_status=VALUES(record_status),quality_status=VALUES(quality_status),missing_fields=VALUES(missing_fields),raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id,work_id,source_key,record_status,quality,_json(rec.missing_fields) if rec.missing_fields else None,_json(raw),started),
                    )
                    record_id = int(cursor.lastrowid)
                    cursor.execute(
                        """INSERT INTO work_snapshot
                           (platform_work_id,crawl_record_id,captured_at_utc,title,author,description,word_count,word_count_raw,
                            latest_chapter,platform_updated_at_utc,platform_updated_at_raw,source_timezone,raw_attributes)
                           VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE work_snapshot_id=LAST_INSERT_ID(work_snapshot_id)""",
                        (work_id,record_id,started,rec.title,rec.author,rec.description,
                         int(rec.metrics["word_count"].value) if rec.metrics["word_count"].value is not None else None,
                         rec.metrics["word_count"].raw,rec.latest_chapter,rec.platform_updated_at_utc,
                         rec.platform_updated_at_raw,
                         qidian.SOURCE_TIMEZONE,_json({"source_columns":list(raw.keys())})),
                    )
                    snap_id = int(cursor.lastrowid)
                    for order, tag in enumerate(rec.tags,1):
                        tag_id, map_status = _upsert_tag_alias(cursor,platform_id,tag)
                        cursor.execute(
                            """INSERT INTO work_tag (work_snapshot_id,tag_id,raw_label,source_order,mapping_status)
                               VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE work_tag_id=LAST_INSERT_ID(work_tag_id)""",
                            (snap_id,tag_id,tag,order,map_status),
                        )
                        summary["tags_saved"] += 1
                    for code, metric in rec.metrics.items():
                        _insert_metric(cursor,metric_definition_id=metric_ids[code],platform_work_id=work_id,
                            crawl_record_id=record_id,observed_at_utc=started,raw_value=metric.raw,
                            numeric_value=metric.value,value_status=metric.status,source_timezone=qidian.SOURCE_TIMEZONE)
                    cursor.execute(
                        """INSERT INTO rank_item (rank_snapshot_id,platform_work_id,crawl_record_id,rank_position,displayed_metrics,raw_record)
                           VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                        (rank_snapshot_id,work_id,record_id,rec.rank_position,
                         _json({code:m.raw for code,m in rec.metrics.items()}),_json(raw)),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["saved_rows"] += 1
                    summary[f"{quality}_rows"] += 1
                    summary["new_snapshot_count"] += 1
                    summary["rank_items_written"] += 1
                    summary["metric_observations_written"] += len(rec.metrics)
                    summary["tags_written"] += len(rec.tags)
                    summary["quality_issue_count"] += len(rec.missing_fields)
                    if record_status == "request_failed":
                        summary["request_failed_rows"] += 1
                    if is_new_identity:
                        summary["new_identity_count"] += 1
                        summary["new_source_work_ids"].append(rec.source_work_id)
                except Exception as exc:
                    cursor.execute("ROLLBACK TO SAVEPOINT row_ingest")
                    cursor.execute(
                        """INSERT INTO crawl_record (crawl_task_id,source_record_key,record_status,quality_status,missing_fields,error_message,raw_record,recorded_at_utc)
                           VALUES (%s,%s,'ingest_failed','unknown',%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE record_status='ingest_failed',quality_status='unknown',error_message=VALUES(error_message),raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id,source_key,_json(rec.missing_fields) if rec.missing_fields else None,str(exc)[:4000],_json(raw),started),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["failed_rows"] += 1
            task_status = (
                "partial" if summary["request_failed_rows"]
                else classify_task_status(summary["saved_rows"],summary["failed_rows"])
            )
            task_quality = aggregate_quality(summary["partial_rows"],summary["pending_review_rows"],summary["complete_rows"])
            cursor.execute(
                """UPDATE crawl_task SET completed_at_utc=%s,task_status=%s,quality_status=%s,success_count=%s,failed_count=%s,
                   error_summary=%s WHERE crawl_task_id=%s""",
                (datetime.now(timezone.utc).replace(tzinfo=None),task_status,task_quality,summary["saved_rows"],summary["failed_rows"],
                 f"{summary['failed_rows']} row(s) failed ingestion" if summary["failed_rows"] else None,task_id),
            )
        if dry_run: connection.rollback()
        else: connection.commit()
        summary.update({"task_status":task_status,"quality_status":task_quality,"crawl_task_id":task_id,"rank_snapshot_id":rank_snapshot_id})
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def import_qimao_records(
    rows: list[dict[str, Any]], *, batch_key: str, dry_run: bool = False,
    rank_definition_code: str = qimao.RANK_DEFINITION_CODE,
) -> dict[str, Any]:
    """Persist Qimao rows through the same task, snapshot, metric, and tag tables."""
    adapted = [qimao.adapt_row(row) for row in rows]
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    batch_key = f"qimao:{rank_definition_code}:{batch_key}"
    summary = {"platform": "qimao", "rank_definition_code": rank_definition_code,
               "input_rows": len(rows), "saved_rows": 0, "failed_rows": 0,
               "new_identity_count": 0, "new_source_work_ids": [], "new_snapshot_count": 0,
               "request_failed_rows": 0, "rank_items_written": 0,
               "metric_observations_written": 0, "quality_warning_count": 0,
               "quality_issue_count": 0, "parse_failed_rows": 0,
               "partial_rows": 0, "pending_review_rows": 0, "complete_rows": 0,
               "tags_saved": 0, "dry_run": dry_run, "already_imported": False}
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (qimao.PLATFORM_CODE,))
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError("Qimao platform is not seeded")
            platform_id = int(platform["platform_id"])
            cursor.execute(
                "SELECT rank_definition_id,source_url FROM rank_definition WHERE platform_id=%s AND definition_code=%s AND is_active=1",
                (platform_id, rank_definition_code),
            )
            rank = cursor.fetchone()
            if not rank:
                raise RuntimeError(f"Qimao rank definition is not active: {rank_definition_code}")
            rank_id = int(rank["rank_definition_id"])
            cursor.execute(
                """INSERT INTO crawl_task (platform_id,task_type,idempotency_key,started_at_utc,task_status,
                   source_timezone,input_row_count,task_config) VALUES (%s,'live_crawl',%s,%s,'running',%s,%s,%s)
                   ON DUPLICATE KEY UPDATE crawl_task_id=LAST_INSERT_ID(crawl_task_id)""",
                (platform_id, batch_key, started, qimao.SOURCE_TIMEZONE, len(rows),
                 _json({"adapter": "qimao", "rank_definition_code": rank_definition_code,
                        "source_url": rank["source_url"], "live_crawl": True})),
            )
            task_id = int(cursor.lastrowid)
            cursor.execute("SELECT task_status FROM crawl_task WHERE crawl_task_id=%s", (task_id,))
            existing = cursor.fetchone()
            if existing and existing["task_status"] in ("complete", "partial"):
                summary.update({"already_imported": True, "task_status": existing["task_status"], "crawl_task_id": task_id})
                if dry_run:
                    connection.rollback()
                else:
                    connection.commit()
                return summary
            periods = sorted({rec.source_period_text for rec in adapted if rec.source_period_text})
            requested_months = sorted({normalize for normalize in (row.get("requested_month_code") for row in rows) if normalize})
            source_period = periods[0] if len(periods) == 1 else None
            cursor.execute(
                """INSERT INTO rank_snapshot
                   (rank_definition_id,crawl_task_id,captured_at_utc,source_period_text,snapshot_status,source_batch_key,raw_metadata)
                   VALUES (%s,%s,%s,%s,'time_estimated',%s,%s)
                   ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                (rank_id, task_id, started, source_period, batch_key,
                 _json({"source_url": rank["source_url"], "request_month_codes": requested_months,
                        "api_data_months": periods, "period_source": "data.page_data.data_month"})),
            )
            rank_snapshot_id = int(cursor.lastrowid)
            metric_ids = {code: _metric_id(cursor, platform_id, code) for code in (
                "word_count", "reading_count", "popularity_total")}
            for index, (raw, rec) in enumerate(zip(rows, adapted), 1):
                source_key = f"work:{rec.source_work_id}" if rec.source_work_id else f"url:{rec.canonical_url}"
                cursor.execute("SAVEPOINT row_ingest")
                try:
                    if raw.get("crawl_error"):
                        raise RuntimeError(f"detail_request_failed: {raw['crawl_error']}")
                    if not rec.source_work_id and not rec.canonical_url:
                        raise ValueError("missing both Qimao source work ID and canonical URL")
                    if not rec.canonical_url:
                        raise ValueError("missing or invalid Qimao canonical URL")
                    if rec.rank_position is None:
                        raise ValueError("missing or invalid API rank position")
                    cursor.execute("SELECT 1 FROM platform_work WHERE platform_id=%s AND source_work_id=%s FOR UPDATE",
                                   (platform_id, rec.source_work_id))
                    is_new_identity = cursor.fetchone() is None
                    cursor.execute(
                        """INSERT INTO platform_work
                           (platform_id,source_work_id,canonical_url,identity_method,identity_confidence,first_seen_at_utc,last_seen_at_utc)
                           VALUES (%s,%s,%s,'source_id',1,%s,%s)
                           ON DUPLICATE KEY UPDATE platform_work_id=LAST_INSERT_ID(platform_work_id),
                           canonical_url=VALUES(canonical_url),last_seen_at_utc=GREATEST(last_seen_at_utc,VALUES(last_seen_at_utc))""",
                        (platform_id, rec.source_work_id, rec.canonical_url, started, started),
                    )
                    work_id = int(cursor.lastrowid)
                    pending_tags = False
                    for tag in rec.tags:
                        cursor.execute("SELECT mapping_status FROM tag_alias WHERE platform_id=%s AND raw_label=%s", (platform_id, tag))
                        found = cursor.fetchone()
                        if not found or found["mapping_status"] == "pending_review":
                            pending_tags = True
                    pending_metrics = any(metric.status == "pending_review" for metric in rec.metrics.values())
                    quality = "partial" if rec.missing_fields else "pending_review" if pending_tags or pending_metrics else "complete"
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id,platform_work_id,source_record_key,record_status,quality_status,missing_fields,raw_record,recorded_at_utc)
                           VALUES (%s,%s,%s,'success',%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE crawl_record_id=LAST_INSERT_ID(crawl_record_id),platform_work_id=VALUES(platform_work_id),
                           record_status='success',quality_status=VALUES(quality_status),missing_fields=VALUES(missing_fields),
                           raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id, work_id, source_key, quality, _json(rec.missing_fields) if rec.missing_fields else None,
                         _json(raw), started),
                    )
                    record_id = int(cursor.lastrowid)
                    word = rec.metrics["word_count"]
                    cursor.execute(
                        """INSERT INTO work_snapshot
                           (platform_work_id,crawl_record_id,captured_at_utc,title,author,description,word_count,word_count_raw,
                            source_timezone,raw_attributes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE work_snapshot_id=LAST_INSERT_ID(work_snapshot_id)""",
                        (work_id, record_id, started, rec.title, rec.author, rec.description,
                         int(word.value) if word.value is not None else None, word.raw, qimao.SOURCE_TIMEZONE,
                         _json({"source_columns": list(raw.keys()), "source_period_text": rec.source_period_text,
                                "requested_month_code": raw.get("requested_month_code")})),
                    )
                    snap_id = int(cursor.lastrowid)
                    for order, tag in enumerate(rec.tags, 1):
                        tag_id, map_status = _upsert_tag_alias(cursor, platform_id, tag)
                        cursor.execute(
                            """INSERT INTO work_tag (work_snapshot_id,tag_id,raw_label,source_order,mapping_status)
                               VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE work_tag_id=LAST_INSERT_ID(work_tag_id)""",
                            (snap_id, tag_id, tag, order, map_status),
                        )
                        summary["tags_saved"] += 1
                    for code, metric in rec.metrics.items():
                        _insert_metric(cursor, metric_definition_id=metric_ids[code], platform_work_id=work_id,
                                       crawl_record_id=record_id, observed_at_utc=started, raw_value=metric.raw,
                                       numeric_value=metric.value, value_status=metric.status,
                                       source_timezone=qimao.SOURCE_TIMEZONE)
                    cursor.execute(
                        """INSERT INTO rank_item (rank_snapshot_id,platform_work_id,crawl_record_id,rank_position,displayed_metrics,raw_record)
                           VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                        (rank_snapshot_id, work_id, record_id, rec.rank_position,
                         _json({code: metric.raw for code, metric in rec.metrics.items()}), _json(raw)),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["saved_rows"] += 1
                    summary[f"{quality}_rows"] += 1
                    summary["new_snapshot_count"] += 1
                    summary["tags_written"] = summary.get("tags_written", 0) + len(rec.tags)
                    if is_new_identity:
                        summary["new_identity_count"] += 1
                        summary["new_source_work_ids"].append(rec.source_work_id)
                    summary["rank_items_written"] += 1
                    summary["metric_observations_written"] += len(rec.metrics)
                    summary["quality_issue_count"] += len(rec.missing_fields)
                    if any(metric.status == "parse_failed" for metric in rec.metrics.values()):
                        summary["parse_failed_rows"] += 1
                    if rec.metrics["word_count"].value is not None and rec.metrics["word_count"].value > 100_000_000:
                        summary["quality_warning_count"] += 1
                except Exception as exc:
                    cursor.execute("ROLLBACK TO SAVEPOINT row_ingest")
                    cursor.execute(
                        """INSERT INTO crawl_record (crawl_task_id,source_record_key,record_status,quality_status,
                           missing_fields,error_message,raw_record,recorded_at_utc)
                           VALUES (%s,%s,%s,'unknown',%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE record_status=VALUES(record_status),quality_status='unknown',
                           error_message=VALUES(error_message),raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id, source_key, "request_failed" if raw.get("crawl_error") else "ingest_failed",
                         _json(rec.missing_fields) if rec.missing_fields else None,
                         str(exc)[:4000], _json(raw), started),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["failed_rows"] += 1
                    if raw.get("crawl_error"):
                        summary["request_failed_rows"] += 1
            task_status = classify_task_status(summary["saved_rows"], summary["failed_rows"])
            task_quality = aggregate_quality(summary["partial_rows"], summary["pending_review_rows"], summary["complete_rows"])
            cursor.execute(
                """UPDATE crawl_task SET completed_at_utc=%s,task_status=%s,quality_status=%s,success_count=%s,
                   failed_count=%s,error_summary=%s WHERE crawl_task_id=%s""",
                (datetime.now(timezone.utc).replace(tzinfo=None), task_status, task_quality,
                 summary["saved_rows"], summary["failed_rows"],
                 f"{summary['failed_rows']} row(s) failed ingestion" if summary["failed_rows"] else None, task_id),
            )
        if dry_run:
            connection.rollback()
        else:
            connection.commit()
        summary.update({"task_status": task_status, "quality_status": task_quality,
                       "crawl_task_id": task_id, "rank_snapshot_id": rank_snapshot_id,
                       "source_period_text": source_period})
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def import_jinjiang_records(
    rows: list[dict[str, Any]], *, batch_key: str, dry_run: bool = False,
    rank_definition_code: str = jinjiang.RANK_DEFINITION_CODE,
) -> dict[str, Any]:
    """Persist Jinjiang rows through the same task, snapshot, metric, and tag tables."""
    adapted = [jinjiang.adapt_row(row) for row in rows]
    started = datetime.now(timezone.utc).replace(tzinfo=None)
    batch_key = f"jinjiang:{rank_definition_code}:{batch_key}"
    summary = {"platform": "jinjiang", "rank_definition_code": rank_definition_code,
               "input_rows": len(rows), "saved_rows": 0, "failed_rows": 0,
               "partial_rows": 0, "pending_review_rows": 0, "complete_rows": 0,
               "tags_saved": 0, "dry_run": dry_run, "already_imported": False}
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s", (jinjiang.PLATFORM_CODE,))
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError("Jinjiang platform is not seeded")
            platform_id = int(platform["platform_id"])
            cursor.execute(
                "SELECT rank_definition_id,source_url FROM rank_definition WHERE platform_id=%s AND definition_code=%s AND is_active=1",
                (platform_id, rank_definition_code),
            )
            rank = cursor.fetchone()
            if not rank:
                raise RuntimeError(f"Jinjiang rank definition is not active: {rank_definition_code}")
            rank_id = int(rank["rank_definition_id"])
            cursor.execute(
                """INSERT INTO crawl_task (platform_id,task_type,idempotency_key,started_at_utc,task_status,
                   source_timezone,input_row_count,task_config) VALUES (%s,'live_crawl',%s,%s,'running',%s,%s,%s)
                   ON DUPLICATE KEY UPDATE crawl_task_id=LAST_INSERT_ID(crawl_task_id)""",
                (platform_id, batch_key, started, jinjiang.SOURCE_TIMEZONE, len(rows),
                 _json({"adapter": "jinjiang", "rank_definition_code": rank_definition_code,
                        "source_url": rank["source_url"], "live_crawl": True, "rank_source": "explicit first td in source monthly ranking row"})),
            )
            task_id = int(cursor.lastrowid)
            cursor.execute("SELECT task_status FROM crawl_task WHERE crawl_task_id=%s", (task_id,))
            existing = cursor.fetchone()
            if existing and existing["task_status"] in ("complete", "partial"):
                summary.update({"already_imported": True, "task_status": existing["task_status"], "crawl_task_id": task_id})
                if dry_run:
                    connection.rollback()
                else:
                    connection.commit()
                return summary
            source_periods = {row.get("source_period_text") for row in rows if row.get("source_period_text")}
            source_period = next(iter(source_periods)) if len(source_periods) == 1 else None
            rank_captured_at = started
            if rows and rows[0].get("rank_captured_at_utc"):
                try:
                    rank_captured_at = utc_naive(datetime.fromisoformat(rows[0]["rank_captured_at_utc"]))
                except (TypeError, ValueError):
                    pass
            cursor.execute(
                """INSERT INTO rank_snapshot
                   (rank_definition_id,crawl_task_id,captured_at_utc,source_period_text,snapshot_status,source_batch_key,raw_metadata)
                   VALUES (%s,%s,%s,%s,'complete',%s,%s)
                   ON DUPLICATE KEY UPDATE rank_snapshot_id=LAST_INSERT_ID(rank_snapshot_id)""",
                (rank_id, task_id, rank_captured_at, source_period, batch_key,
                 _json({"source_url": rank["source_url"],
                        "rank_source": "explicit first td in the source monthly ranking row",
                        "period_type": "month", "period_text_source": "source monthly-rule text; no calendar-month label"})),
            )
            rank_snapshot_id = int(cursor.lastrowid)
            metric_ids = {code: _metric_id(cursor, platform_id, code) for code in (
                "word_count", "non_v_avg_clicks", "review_count_total", "collection_count_current", "nutrition_count", "article_score")}
            for index, (raw, rec) in enumerate(zip(rows, adapted), 1):
                captured_at = started
                if raw.get("captured_at_utc"):
                    try:
                        captured_at = utc_naive(datetime.fromisoformat(raw["captured_at_utc"]))
                    except (TypeError, ValueError):
                        pass
                source_key = f"work:{rec.source_work_id}" if rec.source_work_id else f"url:{rec.canonical_url}"
                cursor.execute("SAVEPOINT row_ingest")
                try:
                    if not rec.source_work_id and not rec.canonical_url:
                        raise ValueError("missing both Jinjiang source work ID and canonical URL")
                    if not rec.canonical_url:
                        raise ValueError("missing or invalid Jinjiang canonical URL")
                    if rec.rank_position is None:
                        raise ValueError("missing or invalid API rank position")
                    cursor.execute(
                        """INSERT INTO platform_work
                           (platform_id,source_work_id,canonical_url,identity_method,identity_confidence,first_seen_at_utc,last_seen_at_utc)
                           VALUES (%s,%s,%s,'source_id',1,%s,%s)
                           ON DUPLICATE KEY UPDATE platform_work_id=LAST_INSERT_ID(platform_work_id),
                           canonical_url=VALUES(canonical_url),last_seen_at_utc=GREATEST(last_seen_at_utc,VALUES(last_seen_at_utc))""",
                        (platform_id, rec.source_work_id, rec.canonical_url, captured_at, captured_at),
                    )
                    work_id = int(cursor.lastrowid)
                    pending_tags = False
                    for tag in rec.tags:
                        cursor.execute("SELECT mapping_status FROM tag_alias WHERE platform_id=%s AND raw_label=%s", (platform_id, tag))
                        found = cursor.fetchone()
                        if not found or found["mapping_status"] == "pending_review":
                            pending_tags = True
                    pending_metrics = any(metric.status == "pending_review" for metric in rec.metrics.values())
                    quality = "partial" if rec.missing_fields else "pending_review" if pending_tags or pending_metrics else "complete"
                    cursor.execute(
                        """INSERT INTO crawl_record
                           (crawl_task_id,platform_work_id,source_record_key,record_status,quality_status,missing_fields,raw_record,recorded_at_utc)
                           VALUES (%s,%s,%s,'success',%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE crawl_record_id=LAST_INSERT_ID(crawl_record_id),platform_work_id=VALUES(platform_work_id),
                           record_status='success',quality_status=VALUES(quality_status),missing_fields=VALUES(missing_fields),
                           raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id, work_id, source_key, quality, _json(rec.missing_fields) if rec.missing_fields else None,
                         _json(raw), captured_at),
                    )
                    record_id = int(cursor.lastrowid)
                    word = rec.metrics["word_count"]
                    cursor.execute(
                        """INSERT INTO work_snapshot
                           (platform_work_id,crawl_record_id,captured_at_utc,title,author,description,word_count,word_count_raw,
                            serial_status,serial_status_raw,source_timezone,raw_attributes) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE work_snapshot_id=LAST_INSERT_ID(work_snapshot_id)""",
                        (work_id, record_id, captured_at, rec.title, rec.author, rec.description,
                         int(word.value) if word.value is not None else None, word.raw, rec.serial_status, rec.serial_status_raw,
                         jinjiang.SOURCE_TIMEZONE,
                         _json({"source_columns": list(raw.keys()), "source_period_text": raw.get("source_period_text"),
                                "rank_source": raw.get("rank_source"), "parse_errors": raw.get("parse_errors"), "board_category_raw": raw.get("board_category_raw")})),
                    )
                    snap_id = int(cursor.lastrowid)
                    for order, tag in enumerate(rec.tags, 1):
                        tag_id, map_status = _upsert_tag_alias(cursor, platform_id, tag)
                        cursor.execute(
                            """INSERT INTO work_tag (work_snapshot_id,tag_id,raw_label,source_order,mapping_status)
                               VALUES (%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE work_tag_id=LAST_INSERT_ID(work_tag_id)""",
                            (snap_id, tag_id, tag, order, map_status),
                        )
                        summary["tags_saved"] += 1
                    for code, metric in rec.metrics.items():
                        _insert_metric(cursor, metric_definition_id=metric_ids[code], platform_work_id=work_id,
                                       crawl_record_id=record_id, observed_at_utc=captured_at, raw_value=metric.raw,
                                       numeric_value=metric.value, value_status=metric.status,
                                       source_timezone=jinjiang.SOURCE_TIMEZONE)
                    cursor.execute(
                        """INSERT INTO rank_item (rank_snapshot_id,platform_work_id,crawl_record_id,rank_position,displayed_metrics,raw_record)
                           VALUES (%s,%s,%s,%s,%s,%s) ON DUPLICATE KEY UPDATE rank_item_id=LAST_INSERT_ID(rank_item_id)""",
                         (rank_snapshot_id, work_id, record_id, rec.rank_position,
                         _json({code: metric.raw for code, metric in rec.metrics.items()}), _json(raw)),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["saved_rows"] += 1
                    summary[f"{quality}_rows"] += 1
                except Exception as exc:
                    cursor.execute("ROLLBACK TO SAVEPOINT row_ingest")
                    cursor.execute(
                        """INSERT INTO crawl_record (crawl_task_id,source_record_key,record_status,quality_status,
                           missing_fields,error_message,raw_record,recorded_at_utc)
                           VALUES (%s,%s,'ingest_failed','unknown',%s,%s,%s,%s)
                           ON DUPLICATE KEY UPDATE record_status='ingest_failed',quality_status='unknown',
                           error_message=VALUES(error_message),raw_record=VALUES(raw_record),recorded_at_utc=VALUES(recorded_at_utc)""",
                        (task_id, source_key, _json(rec.missing_fields) if rec.missing_fields else None,
                         str(exc)[:4000], _json(raw), captured_at),
                    )
                    cursor.execute("RELEASE SAVEPOINT row_ingest")
                    summary["failed_rows"] += 1
            task_status = classify_task_status(summary["saved_rows"], summary["failed_rows"])
            task_quality = aggregate_quality(summary["partial_rows"], summary["pending_review_rows"], summary["complete_rows"])
            cursor.execute(
                """UPDATE crawl_task SET completed_at_utc=%s,task_status=%s,quality_status=%s,success_count=%s,
                   failed_count=%s,error_summary=%s WHERE crawl_task_id=%s""",
                (datetime.now(timezone.utc).replace(tzinfo=None), task_status, task_quality,
                 summary["saved_rows"], summary["failed_rows"],
                 f"{summary['failed_rows']} row(s) failed ingestion" if summary["failed_rows"] else None, task_id),
            )
        if dry_run:
            connection.rollback()
        else:
            connection.commit()
        summary.update({"task_status": task_status, "quality_status": task_quality,
                       "crawl_task_id": task_id, "rank_snapshot_id": rank_snapshot_id,
                       "source_period_text": source_period})
        return summary
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def plan_unified_ingestion(platform_code: str, rows: list[dict[str, Any]], *,
                           rank_definition_code: str | None = None) -> dict[str, Any]:
    """Read-only validation/row-count plan for a unified crawler batch.

    Unlike the legacy importer dry_run mode, this function issues SELECT only,
    so it cannot transiently insert records or mutate metadata.
    """
    from ingestion.unified import adapt_many

    if not rows:
        raise ValueError("Cannot plan an empty crawler batch")
    records = adapt_many(platform_code, rows)
    codes = {r.rank_definition_code for r in records if r.rank_definition_code}
    code = rank_definition_code or (next(iter(codes)) if len(codes) == 1 else None)
    if not code or (codes and codes != {code}):
        raise ValueError("Rows do not resolve to exactly one configured rank definition")
    if any(r.platform_code != platform_code for r in records):
        raise ValueError("Unified records contain mixed platform identities")

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT platform_id FROM platform WHERE platform_code=%s AND is_active=1", (platform_code,))
            platform = cursor.fetchone()
            if not platform:
                raise RuntimeError(f"Active platform is not configured: {platform_code}")
            platform_id = int(platform["platform_id"])
            cursor.execute("SELECT rank_definition_id,source_url,integration_status,is_active FROM rank_definition WHERE platform_id=%s AND definition_code=%s", (platform_id, code))
            rank = cursor.fetchone()
            if not rank or not rank["is_active"]:
                raise RuntimeError(f"No active database rank definition: {platform_code}.{code}")
            all_metrics = sorted({metric for record in records for metric in record.metrics})
            cursor.execute("SELECT metric_code,metric_definition_id FROM metric_definition WHERE platform_id=%s AND metric_code IN (" + ",".join(["%s"]*len(all_metrics)) + ")" if all_metrics else "SELECT metric_code,metric_definition_id FROM metric_definition WHERE 1=0", (platform_id,*all_metrics) if all_metrics else ())
            metric_ids = {r["metric_code"]: int(r["metric_definition_id"]) for r in cursor.fetchall()}
            missing_metrics = sorted(set(all_metrics)-set(metric_ids))
            ids = sorted({r.source_work_id for r in records if r.source_work_id})
            known_ids = set()
            if ids:
                cursor.execute("SELECT source_work_id FROM platform_work WHERE platform_id=%s AND source_work_id IN (" + ",".join(["%s"]*len(ids)) + ")", (platform_id,*ids))
                known_ids = {r["source_work_id"] for r in cursor.fetchall()}
            valid_rows = [r for r in records if (r.source_work_id or r.canonical_url) and r.rank_position and r.record_status == "success"]
            tag_count = sum(len(r.tags) for r in valid_rows)
            return {
                "platform_code": platform_code, "platform_id": platform_id,
                "rank_definition_code": code, "rank_definition_id": int(rank["rank_definition_id"]),
                "source_url_configured": rank["source_url"],
                "integration_status": rank["integration_status"],
                "input_rows": len(rows), "mapped_rows": len(records),
                "eligible_rows": len(valid_rows),
                "field_mapping_success": {name: sum(getattr(r, name) is not None for r in records) for name in ("source_work_id","title","author","canonical_url","description","word_count_raw","serial_status","latest_chapter","rank_position")},
                "missing_fields": {name: sum(name in r.missing_fields for r in records) for name in sorted({m for r in records for m in r.missing_fields})},
                "metric_codes": all_metrics, "metric_definitions_found": metric_ids,
                "metric_definitions_missing": missing_metrics,
                "duplicate_source_ids_in_batch": sorted({i for i in ids if sum(r.source_work_id==i for r in records)>1}),
                "existing_source_ids": sorted(known_ids),
                "estimated_rows": {"crawl_task":1,"platform_work_new":len(set(ids)-known_ids),"crawl_record":len(valid_rows),"work_snapshot":len(valid_rows),"work_tag":tag_count,"rank_snapshot":1,"rank_item":sum(bool(r.rank_position) for r in valid_rows),"metric_observation":sum(len(set(r.metrics)&set(metric_ids)) for r in valid_rows)},
                "dry_run_mode":"read_only_select_only", "database_writes":0,
            }
    finally:
        connection.close()


def import_unified_records(platform_code: str, rows: list[dict[str, Any]], *,
                           batch_key: str, dry_run: bool = False,
                           rank_definition_code: str | None = None) -> dict[str, Any]:
    """Unified ingestion facade for supported live crawler row contracts.

    Platform-specific extraction remains in adapters; the persistence routines
    below remain the established transaction implementations. The Jinjiang
    new-hand legacy crawler has no rank positions and is intentionally rejected.
    """
    from ingestion.unified import adapt_many
    records = adapt_many(platform_code, rows)
    codes = {r.rank_definition_code for r in records if r.rank_definition_code}
    code = rank_definition_code or (next(iter(codes)) if len(codes) == 1 else None)
    if not code or (codes and codes != {code}):
        raise ValueError("Batch must map to one exact rank_definition code")
    if platform_code == "fanqie":
        return import_fanqie_records(rows, batch_key=batch_key, dry_run=dry_run,
                                     rank_definition_code=code)
    if platform_code == "qidian":
        return import_qidian_records(rows, batch_key=batch_key, dry_run=dry_run, rank_definition_code=code)
    if platform_code == "qimao":
        return import_qimao_records(rows, batch_key=batch_key, dry_run=dry_run, rank_definition_code=code)
    if platform_code == "jjwxc" and code == jinjiang.RANK_DEFINITION_CODE:
        return import_jinjiang_records(rows, batch_key=batch_key, dry_run=dry_run, rank_definition_code=code)
    if platform_code == "jjwxc" and code.startswith("new_hand_"):
        if any(record.rank_position is None for record in records):
            raise ValueError("Jinjiang new-hand rank has no source-provided positions; rank_item import is unsafe")
    raise ValueError(f"No safe persistence route for {platform_code}.{code}")
