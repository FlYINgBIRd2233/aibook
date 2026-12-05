"""Build an update plan by comparing a checked CSV with current MySQL state."""

from __future__ import annotations

import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from ingestion.adapters.fanqie import adapt_row
from ingestion.adapters import jinjiang
from ingestion.database import connect


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def candidate_validation_errors(payload: dict, expected_rows: int = 30) -> list[str]:
    errors = []
    if payload.get("crawler_rows") != expected_rows or payload.get("input_count") != expected_rows:
        errors.append(f"采集/导出行数未达到预期 {expected_rows} 行")
    if payload.get("eligible_count") != expected_rows:
        errors.append(f"有效作品 ID 和排名只有 {payload.get('eligible_count', 0)} 行")
    if payload.get("duplicate_source_work_ids"):
        errors.append(f"存在 {len(payload['duplicate_source_work_ids'])} 个重复作品 ID")
    if payload.get("duplicate_rank_positions"):
        errors.append(f"存在 {len(payload['duplicate_rank_positions'])} 个重复排名")
    if not payload.get("rank_positions_complete"):
        errors.append("排名不是从 1 开始的完整连续序列")
    return errors


def build_plan(csv_path: str | Path, platform_id: int, rank_definition_id: int) -> dict:
    path = Path(csv_path)
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        raw_rows = list(csv.DictReader(stream))
    adapted = [adapt_row(row) for row in raw_rows]

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT definition_code,source_url,source_category,channel,board_type
                   FROM rank_definition WHERE rank_definition_id=%s AND platform_id=%s""",
                (rank_definition_id, platform_id),
            )
            rank_target = cursor.fetchone()
            if not rank_target:
                raise RuntimeError("榜单监控目标与平台不匹配或不存在")
            cursor.execute(
                """SELECT pw.source_work_id, ri.rank_position
                   FROM rank_snapshot rs JOIN rank_item ri USING(rank_snapshot_id)
                   JOIN platform_work pw USING(platform_work_id)
                   WHERE rs.rank_snapshot_id=(
                     SELECT rs2.rank_snapshot_id FROM rank_snapshot rs2
                     WHERE rs2.rank_definition_id=%s
                     ORDER BY rs2.captured_at_utc DESC, rs2.rank_snapshot_id DESC LIMIT 1)""",
                (rank_definition_id,),
            )
            prior_ranks = {str(row["source_work_id"]): int(row["rank_position"]) for row in cursor.fetchall()}
            cursor.execute(
                """SELECT pw.source_work_id, ws.work_snapshot_id, ws.title, ws.author,
                          ws.description, ws.serial_status
                   FROM platform_work pw
                   LEFT JOIN work_snapshot ws ON ws.work_snapshot_id=(
                     SELECT ws2.work_snapshot_id FROM work_snapshot ws2
                     WHERE ws2.platform_work_id=pw.platform_work_id
                     ORDER BY ws2.captured_at_utc DESC, ws2.work_snapshot_id DESC LIMIT 1)
                   WHERE pw.platform_id=%s""",
                (platform_id,),
            )
            prior_works = {str(row["source_work_id"]): row for row in cursor.fetchall()}
            snapshot_ids = [int(row["work_snapshot_id"]) for row in prior_works.values() if row["work_snapshot_id"]]
            prior_tags: dict[int, list[str]] = {}
            if snapshot_ids:
                marks = ",".join(["%s"] * len(snapshot_ids))
                cursor.execute(
                    f"SELECT work_snapshot_id, raw_label FROM work_tag WHERE work_snapshot_id IN ({marks}) ORDER BY source_order",
                    tuple(snapshot_ids),
                )
                for row in cursor.fetchall():
                    prior_tags.setdefault(int(row["work_snapshot_id"]), []).append(row["raw_label"])
            cursor.execute(
                """SELECT source_work_id, numeric_value, raw_value, value_status FROM (
                     SELECT pw.source_work_id, mo.numeric_value, mo.raw_value, mo.value_status,
                            ROW_NUMBER() OVER (PARTITION BY pw.platform_work_id
                              ORDER BY mo.observed_at_utc DESC, mo.metric_observation_id DESC) AS rn
                     FROM platform_work pw JOIN metric_observation mo USING(platform_work_id)
                     JOIN metric_definition md USING(metric_definition_id)
                     WHERE pw.platform_id=%s AND md.metric_code='reading_count'
                   ) latest WHERE rn=1""",
                (platform_id,),
            )
            prior_metrics = {str(row["source_work_id"]): row for row in cursor.fetchall()}
            cursor.execute(
                """SELECT result_json FROM update_check WHERE rank_definition_id=%s
                   AND check_status='complete' AND result_json IS NOT NULL
                   ORDER BY created_at_utc DESC LIMIT 1""",
                (rank_definition_id,),
            )
            previous_check = cursor.fetchone()
    finally:
        connection.close()

    new_works: list[dict] = []
    rank_changes: list[dict] = []
    detail_refresh: list[dict] = []
    metric_changes: list[dict] = []
    exceptions: list[dict] = []
    unchanged = 0
    for row_number, (raw, record) in enumerate(zip(raw_rows, adapted), start=1):
        source_id = record.source_work_id
        if not source_id:
            exceptions.append({"row": row_number, "reason": "缺少或无法识别平台作品 ID", "title": record.title})
            continue
        if record.rank_position is None:
            exceptions.append({"row": row_number, "reason": "缺少或无法解析榜单排名", "source_work_id": source_id})
            continue
        existing = source_id in prior_works
        if not existing:
            new_works.append({"source_work_id": source_id, "title": record.title, "rank": record.rank_position})
            continue

        previous_rank = prior_ranks.get(source_id)
        if previous_rank is not None and previous_rank != record.rank_position:
            rank_changes.append({
                "source_work_id": source_id,
                "title": record.title or prior_works[source_id].get("title"),
                "from_rank": previous_rank,
                "to_rank": record.rank_position,
            })

        old = prior_works[source_id]
        snapshot_id = old.get("work_snapshot_id")
        old_tag_values = prior_tags.get(int(snapshot_id), []) if snapshot_id else []
        changed_fields = []
        for key, current, previous in (
            ("title", record.title, old.get("title")),
            ("author", record.author, old.get("author")),
            ("description", record.description, old.get("description")),
            ("serial_status", record.serial_status, old.get("serial_status")),
            ("tags", record.tags, old_tag_values),
        ):
            if current is not None and current != previous:
                changed_fields.append(key)
        if changed_fields:
            detail_refresh.append({
                "source_work_id": source_id,
                "title": record.title or old.get("title"),
                "changed_fields": changed_fields,
            })

        previous_metric = prior_metrics.get(source_id)
        if record.reading_count_status not in ("parsed", "missing"):
            exceptions.append({
                "row": row_number,
                "source_work_id": source_id,
                "title": record.title,
                "reason": f"在读人数解析失败：{record.reading_count_raw}",
            })
        elif previous_metric and record.reading_count_status == "parsed":
            old_value = previous_metric.get("numeric_value")
            if old_value is not None and record.reading_count_value != old_value:
                metric_changes.append({
                    "source_work_id": source_id,
                    "title": record.title,
                    "metric": "在读人数",
                    "from_value": str(old_value),
                    "to_value": str(record.reading_count_value),
                    "raw_value": record.reading_count_raw,
                })

        if (
            (previous_rank is None or previous_rank == record.rank_position)
            and not changed_fields
            and not (previous_metric and record.reading_count_value != previous_metric.get("numeric_value"))
        ):
            unchanged += 1

        for missing in record.missing_fields:
            if missing.startswith("在读人数"):
                exceptions.append({"row": row_number, "source_work_id": source_id, "reason": missing})

    file_hash = sha256_file(path)
    fingerprint_rows = sorted(
        ({"id": record.source_work_id, "rank": record.rank_position, "title": record.title,
          "author": record.author, "description": record.description, "serial_status": record.serial_status,
          "tags": record.tags, "reading_count": str(record.reading_count_value) if record.reading_count_value is not None else None}
         for record in adapted if record.source_work_id and record.rank_position is not None),
        key=lambda item: item["id"],
    )
    content_fingerprint = hashlib.sha256(
        json.dumps(fingerprint_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    previous_payload = previous_check.get("result_json") if previous_check else None
    if isinstance(previous_payload, str):
        try:
            previous_payload = json.loads(previous_payload)
        except ValueError:
            previous_payload = {}
    previous_fingerprint = (previous_payload or {}).get("content_fingerprint")
    version_status = "unknown" if not previous_fingerprint else (
        "unchanged" if previous_fingerprint == content_fingerprint else "changed"
    )
    valid_ids = [record.source_work_id for record in adapted if record.source_work_id and record.rank_position is not None]
    valid_ranks = [record.rank_position for record in adapted if record.source_work_id and record.rank_position is not None]
    duplicate_ids = sorted({value for value in valid_ids if valid_ids.count(value) > 1})
    duplicate_ranks = sorted({value for value in valid_ranks if valid_ranks.count(value) > 1})
    return {
        "platform_id": platform_id,
        "rank_definition_id": rank_definition_id,
        "rank_definition_code": rank_target["definition_code"],
        "source_url": rank_target["source_url"],
        "source_category": rank_target["source_category"],
        "channel": rank_target["channel"],
        "board_type": rank_target["board_type"],
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_file": str(path.resolve()),
        "candidate_sha256": file_hash,
        "content_fingerprint": content_fingerprint,
        "version_status": version_status,
        "input_count": len(raw_rows),
        "eligible_count": sum(1 for record in adapted if record.source_work_id and record.rank_position is not None),
        "duplicate_source_work_ids": duplicate_ids,
        "duplicate_rank_positions": duplicate_ranks,
        "rank_positions_complete": sorted(valid_ranks) == list(range(1, len(raw_rows) + 1)),
        "new_works": new_works,
        "rank_changes": rank_changes,
        "detail_refresh": detail_refresh,
        "metric_changes": metric_changes,
        "exceptions": exceptions,
        "partial_count": len(exceptions),
        "unchanged_count": unchanged,
        "unavailable_fields": ["字数：番茄现有 CSV 未导出"],
        "business_snapshots_written": False,
        "planned_import_count": sum(1 for record in adapted if record.source_work_id and record.rank_position is not None),
    }


def jinjiang_candidate_validation_errors(payload: dict) -> list[str]:
    errors = []
    rows = payload.get("records") or []
    if not 1 <= len(rows) <= 3:
        errors.append("Jinjiang monthly plan must contain 1-3 works")
    if not payload.get("source_period_text") or not payload.get("source_period_rule"):
        errors.append("The monthly period rule is missing from the source page")
    if not payload.get("rank_page_generated_at_utc"):
        errors.append("The source page generation timestamp is missing")
    try:
        source_count = int(payload.get("source_rank_rows_total"))
    except (TypeError, ValueError):
        source_count = 0
    if source_count < len(rows):
        errors.append("The source page row count is missing or smaller than the candidate")
    if payload.get("source_page_stale"):
        errors.append("The source page is older than the accepted cache window")
    if payload.get("source_page_older_than_previous_check"):
        errors.append("The source page timestamp moved backwards since the previous check")
    ids = [row.get("source_work_id") for row in rows]
    ranks = [row.get("rank_position") for row in rows]
    if any(not item for item in ids) or len(ids) != len(set(ids)):
        errors.append("Missing or duplicate Jinjiang work IDs")
    if ranks != list(range(1, len(rows) + 1)):
        errors.append("Jinjiang rank positions are not a contiguous top-of-board sequence")
    if any(row.get("parse_errors") for row in rows):
        errors.append("One or more Jinjiang detail pages reported parse errors")
    if any(row.get("source_period_text") != payload.get("source_period_text") for row in rows):
        errors.append("Candidate rows disagree on the source monthly period rule")
    if any(row.get("rank_page_generated_at_raw") != payload.get("rank_page_generated_at_raw") for row in rows):
        errors.append("Candidate rows disagree on the ranking page generation time")
    return errors


def build_jinjiang_plan(json_path: str | Path, platform_id: int, rank_definition_id: int) -> dict:
    """Compare a read-only Jinjiang candidate with committed platform history."""
    path = Path(json_path)
    rows = json.loads(path.read_text(encoding="utf-8"))
    records = [jinjiang.adapt_row(row) for row in rows]
    if not rows:
        raise ValueError("Jinjiang candidate contains no records")
    source_periods = {row.get("source_period_text") for row in rows if row.get("source_period_text")}
    generated_raw = rows[0].get("rank_page_generated_at_raw")
    generated_utc = None
    generated_local = None
    if generated_raw:
        try:
            from zoneinfo import ZoneInfo
            generated_local = datetime.strptime(generated_raw, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo("Asia/Shanghai"))
            generated_utc = generated_local.astimezone(timezone.utc)
        except (ValueError, TypeError):
            pass
    now = datetime.now(timezone.utc)
    stale = bool(generated_utc and (now - generated_utc).total_seconds() > 48 * 3600)

    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(
                """SELECT definition_code,source_url,source_category,channel,board_type,period_type
                   FROM rank_definition WHERE rank_definition_id=%s AND platform_id=%s""",
                (rank_definition_id, platform_id),
            )
            target = cursor.fetchone()
            if not target or target["definition_code"] != jinjiang.RANK_DEFINITION_CODE:
                raise RuntimeError("Jinjiang plan target does not match the monthly board")
            cursor.execute(
                """SELECT pw.source_work_id,ri.rank_position
                   FROM rank_snapshot rs JOIN rank_item ri USING(rank_snapshot_id)
                   JOIN platform_work pw USING(platform_work_id)
                   WHERE rs.rank_snapshot_id=(SELECT rs2.rank_snapshot_id FROM rank_snapshot rs2
                     JOIN crawl_task ct USING(crawl_task_id)
                     WHERE rs2.rank_definition_id=%s AND ct.task_status IN ('complete','partial')
                     ORDER BY rs2.captured_at_utc DESC,rs2.rank_snapshot_id DESC LIMIT 1)""",
                (rank_definition_id,),
            )
            prior_ranks = {str(row["source_work_id"]): int(row["rank_position"]) for row in cursor.fetchall()}
            cursor.execute(
                """SELECT pw.source_work_id,ws.work_snapshot_id,ws.title,ws.author,ws.description,ws.serial_status
                   FROM platform_work pw LEFT JOIN work_snapshot ws ON ws.work_snapshot_id=(
                     SELECT ws2.work_snapshot_id FROM work_snapshot ws2 WHERE ws2.platform_work_id=pw.platform_work_id
                     ORDER BY ws2.captured_at_utc DESC,ws2.work_snapshot_id DESC LIMIT 1)
                   WHERE pw.platform_id=%s""",
                (platform_id,),
            )
            prior_works = {str(row["source_work_id"]): row for row in cursor.fetchall()}
            snapshot_ids = [int(row["work_snapshot_id"]) for row in prior_works.values() if row.get("work_snapshot_id")]
            prior_tags: dict[int, list[str]] = {}
            if snapshot_ids:
                marks = ",".join(["%s"] * len(snapshot_ids))
                cursor.execute(f"SELECT work_snapshot_id,raw_label FROM work_tag WHERE work_snapshot_id IN ({marks}) ORDER BY source_order", tuple(snapshot_ids))
                for row in cursor.fetchall():
                    prior_tags.setdefault(int(row["work_snapshot_id"]), []).append(row["raw_label"])
            cursor.execute(
                """SELECT source_work_id,metric_code,numeric_value,raw_value,value_status FROM (
                     SELECT pw.source_work_id,md.metric_code,mo.numeric_value,mo.raw_value,mo.value_status,
                       ROW_NUMBER() OVER(PARTITION BY pw.platform_work_id,md.metric_code
                         ORDER BY mo.observed_at_utc DESC,mo.metric_observation_id DESC) rn
                     FROM platform_work pw JOIN metric_observation mo USING(platform_work_id)
                     JOIN metric_definition md USING(metric_definition_id)
                     WHERE pw.platform_id=%s AND md.metric_code IN
                       ('non_v_avg_clicks','review_count_total','collection_count_current','nutrition_count','article_score')
                   ) latest WHERE rn=1""",
                (platform_id,),
            )
            prior_metrics = {(str(row["source_work_id"]), row["metric_code"]): row for row in cursor.fetchall()}
            cursor.execute(
                """SELECT result_json FROM update_check WHERE rank_definition_id=%s AND check_status='complete'
                   AND result_json IS NOT NULL ORDER BY created_at_utc DESC LIMIT 1""",
                (rank_definition_id,),
            )
            previous_check = cursor.fetchone()
    finally:
        connection.close()

    previous_payload = previous_check.get("result_json") if previous_check else None
    if isinstance(previous_payload, str):
        try:
            previous_payload = json.loads(previous_payload)
        except ValueError:
            previous_payload = {}
    previous_generated = (previous_payload or {}).get("rank_page_generated_at_utc")
    previous_generated_dt = None
    if previous_generated:
        try:
            previous_generated_dt = datetime.fromisoformat(previous_generated.replace("Z", "+00:00"))
        except ValueError:
            pass
    older_than_previous = bool(generated_utc and previous_generated_dt and generated_utc < previous_generated_dt)

    new_works, rank_changes, detail_refresh, metric_changes, exceptions = [], [], [], [], []
    unchanged = 0
    for index, (raw, record) in enumerate(zip(rows, records), 1):
        source_id = record.source_work_id
        if not source_id or record.rank_position is None or not record.canonical_url:
            exceptions.append({"row": index, "reason": "missing or invalid Jinjiang identity/rank", "source_work_id": source_id})
            continue
        if raw.get("parse_errors"):
            exceptions.extend({"row": index, "source_work_id": source_id, "reason": message} for message in raw["parse_errors"])
        old = prior_works.get(source_id)
        if old is None:
            new_works.append({"source_work_id": source_id, "title": record.title, "rank": record.rank_position})
            continue
        old_rank = prior_ranks.get(source_id)
        if old_rank is not None and old_rank != record.rank_position:
            rank_changes.append({"source_work_id": source_id, "title": record.title or old.get("title"), "from_rank": old_rank, "to_rank": record.rank_position})
        old_tags = prior_tags.get(int(old["work_snapshot_id"]), []) if old.get("work_snapshot_id") else []
        changed_fields = [name for name, current, before in (
            ("title", record.title, old.get("title")), ("author", record.author, old.get("author")),
            ("description", record.description, old.get("description")),
            ("serial_status", record.serial_status, old.get("serial_status")), ("tags", record.tags, old_tags),
        ) if current is not None and current != before]
        if changed_fields:
            detail_refresh.append({"source_work_id": source_id, "title": record.title or old.get("title"), "changed_fields": changed_fields})
        metric_changed = False
        for code, metric in record.metrics.items():
            if code == "word_count" or metric.status in ("missing", "parse_failed"):
                if metric.status == "parse_failed":
                    exceptions.append({"row": index, "source_work_id": source_id, "reason": f"{code} parse failed: {metric.raw}"})
                continue
            previous = prior_metrics.get((source_id, code))
            if previous and previous.get("numeric_value") is not None and metric.value != previous["numeric_value"]:
                metric_changed = True
                metric_changes.append({"source_work_id": source_id, "title": record.title, "metric": code,
                                       "from_value": str(previous["numeric_value"]), "to_value": str(metric.value),
                                       "raw_value": metric.raw})
        if old_rank in (None, record.rank_position) and not changed_fields and not metric_changed:
            unchanged += 1

    fingerprint_rows = sorted(({"id": rec.source_work_id, "rank": rec.rank_position, "title": rec.title,
        "author": rec.author, "description": rec.description, "serial_status": rec.serial_status,
        "tags": rec.tags, "metrics": {code: str(metric.value) if metric.value is not None else None for code, metric in rec.metrics.items()}}
        for rec in records if rec.source_work_id and rec.rank_position is not None), key=lambda row: row["id"])
    fingerprint = hashlib.sha256(json.dumps(fingerprint_rows, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
    prior_fingerprint = (previous_payload or {}).get("content_fingerprint")
    version_status = "unknown" if not prior_fingerprint else "unchanged" if prior_fingerprint == fingerprint else "changed"
    ids = [rec.source_work_id for rec in records if rec.source_work_id]
    ranks = [rec.rank_position for rec in records if rec.source_work_id and rec.rank_position is not None]
    duplicate_ids = sorted({value for value in ids if ids.count(value) > 1})
    duplicate_ranks = sorted({value for value in ranks if ranks.count(value) > 1})
    payload = {
        "platform_id": platform_id, "platform_code": "jjwxc", "rank_definition_id": rank_definition_id,
        "rank_definition_code": target["definition_code"], "source_url": target["source_url"],
        "source_category": target["source_category"], "channel": target["channel"],
        "board_type": target["board_type"], "period_type": target["period_type"],
        "checked_at_utc": now.isoformat(), "source_file": str(path.resolve()),
        "candidate_sha256": sha256_file(path), "content_fingerprint": fingerprint,
        "version_status": version_status, "input_count": len(rows), "eligible_count": sum(1 for rec in records if rec.source_work_id and rec.rank_position is not None),
        "duplicate_source_work_ids": duplicate_ids, "duplicate_rank_positions": duplicate_ranks,
        "rank_positions_complete": ranks == list(range(1, len(rows) + 1)),
        "source_period_text": next(iter(source_periods)) if len(source_periods) == 1 else None,
        "source_period_rule": rows[0].get("source_period_rule"), "rank_cycle_type": rows[0].get("rank_cycle_type"),
        "rank_page_generated_at_raw": generated_raw,
        "rank_page_generated_at_utc": generated_utc.isoformat() if generated_utc else None,
        "source_page_stale": stale, "source_page_older_than_previous_check": older_than_previous,
        "source_rank_rows_total": rows[0].get("source_rank_rows_total"),
        "new_works": new_works, "rank_changes": rank_changes, "detail_refresh": detail_refresh,
        "metric_changes": metric_changes, "exceptions": exceptions, "partial_count": len(exceptions),
        "unchanged_count": unchanged, "unavailable_fields": [], "business_snapshots_written": False,
        "planned_import_count": sum(1 for rec in records if rec.source_work_id and rec.rank_position is not None),
        "counts": {"new_works": len(new_works), "rank_changes": len(rank_changes), "detail_refresh": len(detail_refresh),
                   "metric_changes": len(metric_changes), "exceptions": len(exceptions)},
    }
    payload["validation_errors"] = jinjiang_candidate_validation_errors({**payload, "records": rows})
    return payload
