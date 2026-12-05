"""Read-only queries for dashboard and work management APIs."""

from __future__ import annotations

import json
from datetime import date, datetime
from typing import Any

from ingestion.database import connect
from webapp.catalog import JJWXC_DRY_RUN_VERIFIED_CODES, platform_integration_status


FORMAL_INGESTION_EXISTS_SQL = """
EXISTS (
    SELECT 1
    FROM rank_snapshot rs
    JOIN crawl_task ct ON ct.crawl_task_id = rs.crawl_task_id
    WHERE rs.rank_definition_id = r.rank_definition_id
      AND ct.platform_id = p.platform_id
      AND ct.task_status IN ('complete', 'succeeded', 'partial')
      AND rs.snapshot_status IN ('complete', 'time_estimated')
      AND EXISTS (
          SELECT 1 FROM rank_item ri
          WHERE ri.rank_snapshot_id = rs.rank_snapshot_id
      )
)
"""


def _formal_ingestion_status(execute_supported: bool, has_formal_ingestion: bool) -> str:
    """Report persisted ingestion evidence independently from data quality."""
    if not execute_supported:
        return "not_enabled"
    return "verified" if has_formal_ingestion else "first_ingestion_pending"


def _fetch_one(sql: str, params: tuple = ()) -> dict[str, Any] | None:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchone()
    finally:
        connection.close()


def _fetch_all(sql: str, params: tuple = ()) -> list[dict[str, Any]]:
    connection = connect()
    try:
        with connection.cursor() as cursor:
            cursor.execute(sql, params)
            return cursor.fetchall()
    finally:
        connection.close()


def platforms() -> list[dict[str, Any]]:
    rows = _fetch_all(
        f"""SELECT p.platform_id, p.platform_code, p.platform_name, p.base_url,
                  p.is_active, r.rank_definition_id, r.definition_code,
                  r.board_name, r.board_type, r.period_type, r.channel, r.source_category, r.source_url,
                  r.source_semantics_status,r.integration_status,r.check_supported,r.execute_supported,
                  {FORMAL_INGESTION_EXISTS_SQL} AS has_formal_ingestion
           FROM platform p LEFT JOIN rank_definition r ON r.platform_id=p.platform_id AND r.is_active=1
           ORDER BY p.platform_id, r.rank_definition_id"""
    )
    output: dict[str, dict[str, Any]] = {}
    for row in rows:
        item = output.setdefault(
            row["platform_code"],
            {
                "platform_id": int(row["platform_id"]),
                "platform_code": row["platform_code"],
                "platform_name": row["platform_name"],
                "base_url": row["base_url"],
                "is_active": bool(row["is_active"]),
                "connection_status": platform_integration_status(row["platform_code"])[0],
                "integration_status": platform_integration_status(row["platform_code"])[0],
                "can_check": False,
                "can_execute": False,
                "status_reason": platform_integration_status(row["platform_code"])[1],
                "rank_definitions": [],
            },
        )
        if row["rank_definition_id"] is not None:
            can_check = bool(row["check_supported"])
            can_execute = bool(row["execute_supported"])
            item["can_check"] = item["can_check"] or can_check
            item["can_execute"] = item["can_execute"] or can_execute
            item["status_reason"] = platform_integration_status(row["platform_code"])[1]
            item["rank_definitions"].append(
                {
                    "rank_definition_id": int(row["rank_definition_id"]),
                    "definition_code": row["definition_code"],
                    "board_name": row["board_name"],
                    "board_type": row["board_type"],
                    "period_type": row["period_type"],
                    "channel": row["channel"],
                    "source_category": row["source_category"],
                    "source_url": row["source_url"],
                    "semantics_status": row["source_semantics_status"],
                    "integration_status": row["integration_status"],
                    "formal_ingestion_status": _formal_ingestion_status(
                        can_execute, bool(row["has_formal_ingestion"])
                    ),
                    "check_supported": can_check,
                    "execute_supported": can_execute,
                    "can_check": can_check,
                    "can_execute": can_execute,
                    "supported": can_check,
                }
            )
    return list(output.values())


def dashboard_summary() -> dict[str, Any]:
    row = _fetch_one(
        """SELECT
             (SELECT COUNT(*) FROM platform_work) AS work_count,
             (SELECT COUNT(*) FROM rank_item) AS rank_observation_count,
             (SELECT COUNT(*) FROM crawl_record
               WHERE quality_status IN ('partial','pending_review','unknown')) AS quality_issue_count,
             (SELECT COUNT(*) FROM metric_observation
               WHERE value_status IN ('parse_failed','pending_review','not_loaded','missing')) AS metric_issue_count"""
    ) or {}
    latest_web = _fetch_one(
        """SELECT task_id, task_type, status, phase, created_at_utc,
                  started_at_utc, finished_at_utc, result_json
           FROM web_task ORDER BY created_at_utc DESC LIMIT 1"""
    )
    latest_crawl = _fetch_one(
        """SELECT crawl_task_id, task_type, task_status, quality_status, started_at_utc,
                  completed_at_utc, success_count, failed_count
           FROM crawl_task ORDER BY started_at_utc DESC LIMIT 1"""
    )
    if latest_web:
        latest_task = {
            "task_id": latest_web["task_id"],
            "task_type": latest_web["task_type"],
            "status": latest_web["status"],
            "phase": latest_web["phase"],
            "started_at": latest_web["started_at_utc"],
            "completed_at": latest_web["finished_at_utc"],
            "source": "web_workflow",
        }
    elif latest_crawl:
        latest_task = {
            "task_id": f"crawl-{latest_crawl['crawl_task_id']}",
            "task_type": latest_crawl["task_type"],
            "status": latest_crawl["task_status"],
            "quality_status": latest_crawl["quality_status"],
            "phase": latest_crawl["task_status"],
            "started_at": latest_crawl["started_at_utc"],
            "completed_at": latest_crawl["completed_at_utc"],
            "source": "ingestion_history",
        }
    else:
        latest_task = None
    platform_rows = platforms()
    return {
        "work_count": int(row.get("work_count") or 0),
        "rank_observation_count": int(row.get("rank_observation_count") or 0),
        "rank_count_definition": "rank_item 行数；每行代表作品在一次榜单快照中的一个名次",
        "quality_issue_count": int(row.get("quality_issue_count") or 0)
        + int(row.get("metric_issue_count") or 0),
        "rank_monitor": rank_monitor_summary(),
        "latest_task": latest_task,
        "platforms": platform_rows,
        "recent_tasks": recent_tasks(8),
    }


def _decode_json(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (TypeError, ValueError):
            return {}
    return value or {}


def _monitor_status(target: dict[str, Any]) -> str:
    if not target["check_supported"]:
        return "not_integrated"
    check_status = target.get("check_status")
    if not check_status:
        return "unchecked"
    if check_status in {"failed", "cancelled"}:
        return "check_failed"
    if check_status == "partial":
        return "partial"
    if check_status != "complete":
        return "checking"
    result = _decode_json(target.get("check_result_json"))
    target["check_result_json"] = result
    target["version_status"] = result.get("version_status", "unknown")
    if result.get("partial_count", len(result.get("exceptions", []))):
        return "partial"
    changes = sum(len(result.get(key, [])) for key in ("new_works", "rank_changes", "detail_refresh", "metric_changes"))
    if target["version_status"] == "changed" or changes:
        return "change_detected"
    if target["version_status"] == "unchanged" or ("content_fingerprint" in result and not result.get("exceptions")):
        return "success_unchanged"
    if target["version_status"] == "unknown":
        return "unknown"
    return "change_detected"


def rank_monitor_summary() -> dict[str, Any]:
    rows = _fetch_all(
        """SELECT p.platform_code, COUNT(*) AS target_count,
                  SUM(rd.check_supported=1) AS check_enabled_count,
                  SUM(rd.execute_supported=1) AS execute_enabled_count
           FROM rank_definition rd JOIN platform p USING(platform_id)
           WHERE rd.is_active=1 GROUP BY p.platform_code"""
    )
    today = _fetch_one(
        """SELECT COUNT(DISTINCT c.rank_definition_id) AS checked_today,
                  COUNT(DISTINCT CASE WHEN c.check_status='complete' THEN c.rank_definition_id END) AS successful_today,
                  COUNT(DISTINCT CASE WHEN c.check_status='failed' THEN c.rank_definition_id END) AS failed_today
           FROM update_check c WHERE c.created_at_utc >= UTC_DATE()"""
    ) or {}
    ingested = _fetch_one(
        """SELECT COUNT(DISTINCT rs.rank_definition_id) AS ingested_today
           FROM rank_snapshot rs JOIN crawl_task ct USING(crawl_task_id)
           WHERE rs.captured_at_utc >= UTC_DATE() AND ct.task_status IN ('complete','succeeded','partial')"""
    ) or {}
    status_rows = _fetch_all(
        """SELECT rd.check_supported,c.check_status,c.result_json
           FROM rank_definition rd
           LEFT JOIN update_check c ON c.check_id=(SELECT c2.check_id FROM update_check c2
             WHERE c2.rank_definition_id=rd.rank_definition_id
             ORDER BY c2.created_at_utc DESC LIMIT 1)
           JOIN platform p ON p.platform_id=rd.platform_id WHERE rd.is_active=1"""
    )
    statuses = {key: 0 for key in ("not_integrated", "unchecked", "check_failed", "success_unchanged", "change_detected", "unknown", "partial", "checking")}
    for target in status_rows:
        state = _monitor_status({
            "check_supported": bool(target["check_supported"]),
            "check_status": target["check_status"],
            "check_result_json": target["result_json"],
        })
        statuses[state] = statuses.get(state, 0) + 1
    return {
        "configured_count": sum(int(row["target_count"]) for row in rows),
        "by_platform": {row["platform_code"]: int(row["target_count"]) for row in rows},
        "checked_today": int(today.get("checked_today") or 0),
        "successful_today": int(today.get("successful_today") or 0),
        "failed_today": int(today.get("failed_today") or 0),
        "ingested_today": int(ingested.get("ingested_today") or 0),
        "status_counts": statuses,
        "range": "当前启用目录；今日按 UTC 日期统计，榜单检查记录以目标去重",
    }


def rank_targets(*, platform_code: str | None = None, board_type: str | None = None,
                 source_category: str | None = None, channel: str | None = None,
                 period_type: str | None = None, status: str | None = None,
                 task_status: str | None = None) -> list[dict[str, Any]]:
    clauses = ["rd.is_active=1"]
    params: list[Any] = []
    for value, column in ((platform_code, "p.platform_code"), (board_type, "rd.board_type"),
                          (source_category, "rd.source_category"), (channel, "rd.channel"),
                          (period_type, "rd.period_type")):
        if value:
            clauses.append(f"{column}=%s")
            params.append(value)
    rows = _fetch_all(
        f"""SELECT rd.rank_definition_id,rd.definition_code,rd.board_name,rd.board_type,
                   rd.period_type,rd.channel,rd.source_category,rd.source_url,rd.notes,
                   rd.integration_status,rd.check_supported,rd.execute_supported,rd.update_rule_json,
                   p.platform_code,p.platform_name,
                   c.check_id,c.check_status,c.created_at_utc AS last_checked_at_utc,
                   c.completed_at_utc AS check_completed_at_utc,c.error_text AS check_error,
                   c.result_json AS check_result_json,
                   (SELECT rs.captured_at_utc FROM rank_snapshot rs JOIN crawl_task ct USING(crawl_task_id)
                    WHERE rs.rank_definition_id=rd.rank_definition_id AND ct.task_status IN ('complete','succeeded','partial')
                    ORDER BY rs.captured_at_utc DESC,rs.rank_snapshot_id DESC LIMIT 1) AS last_snapshot_at_utc,
                   (SELECT rs.source_period_text FROM rank_snapshot rs JOIN crawl_task ct USING(crawl_task_id)
                    WHERE rs.rank_definition_id=rd.rank_definition_id AND ct.task_status IN ('complete','succeeded','partial')
                    ORDER BY rs.captured_at_utc DESC,rs.rank_snapshot_id DESC LIMIT 1) AS data_period,
                   (SELECT COALESCE(up.latest_task_id,wt.task_id) FROM update_check uc
                    JOIN web_task wt ON wt.task_id=uc.web_task_id LEFT JOIN update_plan up ON up.check_id=uc.check_id
                    WHERE uc.rank_definition_id=rd.rank_definition_id
                    ORDER BY uc.created_at_utc DESC LIMIT 1) AS latest_task_id,
                   (SELECT COALESCE(execution.status,wt.status) FROM update_check uc
                    JOIN web_task wt ON wt.task_id=uc.web_task_id LEFT JOIN update_plan up ON up.check_id=uc.check_id
                    LEFT JOIN web_task execution ON execution.task_id=up.latest_task_id
                    WHERE uc.rank_definition_id=rd.rank_definition_id
                    ORDER BY uc.created_at_utc DESC LIMIT 1) AS latest_task_status,
                   (SELECT IF(up.plan_status='ready' AND up.expires_at_utc<UTC_TIMESTAMP(6),'expired',up.plan_status)
                    FROM update_check uc JOIN update_plan up ON up.check_id=uc.check_id
                    WHERE uc.rank_definition_id=rd.rank_definition_id
                    ORDER BY uc.created_at_utc DESC LIMIT 1) AS latest_plan_status,
                   (SELECT older.result_json FROM update_check older
                    WHERE older.rank_definition_id=rd.rank_definition_id AND older.check_status='complete'
                    ORDER BY older.created_at_utc DESC LIMIT 1 OFFSET 1) AS latest_success_result
            FROM rank_definition rd JOIN platform p USING(platform_id)
            LEFT JOIN update_check c ON c.check_id=(SELECT c2.check_id FROM update_check c2
              WHERE c2.rank_definition_id=rd.rank_definition_id ORDER BY c2.created_at_utc DESC LIMIT 1)
            WHERE {' AND '.join(clauses)} ORDER BY p.platform_name,rd.board_type,rd.channel,rd.source_category,rd.board_name""",
        tuple(params),
    )
    output = []
    for row in rows:
        row["rank_definition_id"] = int(row["rank_definition_id"])
        row["check_supported"] = bool(row["check_supported"])
        row["execute_supported"] = bool(row["execute_supported"])
        row["update_rule_json"] = _decode_json(row["update_rule_json"])
        result = _decode_json(row.get("check_result_json"))
        previous_result = _decode_json(row.get("latest_success_result"))
        row["check_result_json"] = result
        row["new_work_count"] = len(result.get("new_works", []))
        row["rank_change_count"] = len(result.get("rank_changes", []))
        row["metric_change_count"] = len(result.get("metric_changes", []))
        row["exception_count"] = len(result.get("exceptions", []))
        row["version_status"] = result.get("version_status", "unknown")
        row["previous_version_status"] = previous_result.get("version_status", "unknown")
        row["monitor_status"] = _monitor_status(row)
        if row["platform_code"] == "jjwxc" and row["definition_code"] in JJWXC_DRY_RUN_VERIFIED_CODES:
            row["integration_status"] = "check_ready" if row["check_supported"] else "production_pending"
        if status and row["monitor_status"] != status:
            continue
        if task_status and (row.get("latest_task_status") or "none") != task_status:
            continue
        output.append(row)
    return output


def rank_target_history(rank_definition_id: int) -> dict[str, Any] | None:
    target = _fetch_one(
        """SELECT rd.*,p.platform_code,p.platform_name FROM rank_definition rd
           JOIN platform p USING(platform_id) WHERE rd.rank_definition_id=%s""",
        (rank_definition_id,),
    )
    if not target:
        return None
    checks = _fetch_all(
        """SELECT c.check_id,c.check_status,c.created_at_utc,c.completed_at_utc,c.error_text,c.result_json,
                  p.plan_id,IF(p.plan_status='ready' AND p.expires_at_utc<UTC_TIMESTAMP(6),'expired',p.plan_status) AS plan_status,
                  p.plan_version,p.expires_at_utc,p.latest_task_id,
                  wt.task_id,wt.status AS task_status,wt.phase,wt.crawl_task_id
           FROM update_check c JOIN web_task wt ON wt.task_id=c.web_task_id
           LEFT JOIN update_plan p ON p.check_id=c.check_id
           WHERE c.rank_definition_id=%s ORDER BY c.created_at_utc DESC LIMIT 100""",
        (rank_definition_id,),
    )
    snapshots = _fetch_all(
        """SELECT rs.rank_snapshot_id,rs.captured_at_utc,rs.source_period_text,rs.snapshot_status,
                  rs.source_batch_key,COUNT(ri.rank_item_id) AS item_count
           FROM rank_snapshot rs LEFT JOIN rank_item ri USING(rank_snapshot_id)
           WHERE rs.rank_definition_id=%s GROUP BY rs.rank_snapshot_id
           ORDER BY rs.captured_at_utc DESC LIMIT 100""",
        (rank_definition_id,),
    )
    items = _fetch_all(
        """SELECT rs.rank_snapshot_id,pw.platform_work_id,pw.source_work_id,
                  ws.title,ws.author,ri.rank_position,ri.displayed_metrics,
                  (SELECT mo.numeric_value FROM metric_observation mo
                   WHERE mo.platform_work_id=pw.platform_work_id
                   ORDER BY mo.observed_at_utc DESC,mo.metric_observation_id DESC LIMIT 1) AS latest_metric_value,
                  (SELECT md.metric_name FROM metric_observation mo
                   JOIN metric_definition md USING(metric_definition_id)
                   WHERE mo.platform_work_id=pw.platform_work_id
                   ORDER BY mo.observed_at_utc DESC,mo.metric_observation_id DESC LIMIT 1) AS latest_metric_name
           FROM rank_snapshot rs JOIN rank_item ri USING(rank_snapshot_id)
           JOIN platform_work pw USING(platform_work_id)
           LEFT JOIN work_snapshot ws ON ws.work_snapshot_id=(
             SELECT ws2.work_snapshot_id FROM work_snapshot ws2
             WHERE ws2.platform_work_id=pw.platform_work_id
             ORDER BY ws2.captured_at_utc DESC,ws2.work_snapshot_id DESC LIMIT 1)
           WHERE rs.rank_snapshot_id=(SELECT rs2.rank_snapshot_id FROM rank_snapshot rs2
             JOIN crawl_task ct ON ct.crawl_task_id=rs2.crawl_task_id
             WHERE rs2.rank_definition_id=%s AND ct.task_status IN ('complete','succeeded','partial')
             ORDER BY rs2.captured_at_utc DESC LIMIT 1)
           ORDER BY ri.rank_position LIMIT 200""",
        (rank_definition_id,),
    )
    return {"target": target, "checks": checks, "snapshots": snapshots, "latest_snapshot_items": items}


def recent_tasks(limit: int = 20) -> list[dict[str, Any]]:
    limit = max(1, min(int(limit), 100))
    web_rows = _fetch_all(
        """SELECT task_id, task_type, status, phase, created_at_utc,
                  started_at_utc, finished_at_utc, error_text, crawl_task_id
           FROM web_task ORDER BY created_at_utc DESC LIMIT %s""",
        (limit,),
    )
    crawl_rows = _fetch_all(
        """SELECT t.crawl_task_id, p.platform_name, t.task_type, t.task_status, t.quality_status,
                  t.started_at_utc, t.completed_at_utc, t.success_count,
                  t.failed_count, t.error_summary
           FROM crawl_task t JOIN platform p USING(platform_id)
           ORDER BY t.started_at_utc DESC LIMIT %s""",
        (limit,),
    )
    output = [
        {
            "task_id": row["task_id"],
            "task_type": row["task_type"],
            "status": row["status"],
            "phase": row["phase"],
            "created_at": row["created_at_utc"],
            "started_at": row["started_at_utc"],
            "completed_at": row["finished_at_utc"],
            "error": row["error_text"],
            "crawl_task_id": row["crawl_task_id"],
            "source": "web_workflow",
        }
        for row in web_rows
    ]
    output.extend(
        {
            "task_id": f"crawl-{row['crawl_task_id']}",
            "task_type": row["task_type"],
            "status": row["task_status"],
            "quality_status": row["quality_status"],
            "phase": row["task_status"],
            "created_at": row["started_at_utc"],
            "started_at": row["started_at_utc"],
            "completed_at": row["completed_at_utc"],
            "error": row["error_summary"],
            "crawl_task_id": row["crawl_task_id"],
            "platform_name": row["platform_name"],
            "success_count": row["success_count"],
            "failed_count": row["failed_count"],
            "source": "ingestion_history",
        }
        for row in crawl_rows
    )
    output.sort(key=lambda task: task["created_at"] or datetime.min, reverse=True)
    return output[:limit]


def works(
    *,
    q: str | None = None,
    author: str | None = None,
    platform_code: str | None = None,
    tag: str | None = None,
    serial_status: str | None = None,
    quality: str | None = None,
    collected_from: date | None = None,
    collected_to: date | None = None,
    page: int = 1,
    page_size: int = 25,
    sort: str = "last_seen_at_utc",
    order: str = "desc",
) -> dict[str, Any]:
    page = max(1, int(page))
    page_size = max(1, min(int(page_size), 100))
    sort_columns = {
        "title": "latest.title",
        "author": "latest.author",
        "platform": "p.platform_name",
        "word_count": "latest.word_count",
        "last_seen_at_utc": "pw.last_seen_at_utc",
    }
    sort_sql = sort_columns.get(sort, sort_columns["last_seen_at_utc"])
    order_sql = "ASC" if order.casefold() == "asc" else "DESC"
    filters: list[str] = []
    params: list[Any] = []
    if q:
        filters.append("(latest.title LIKE %s OR pw.source_work_id LIKE %s)")
        params.extend((f"%{q}%", f"%{q}%"))
    if author:
        filters.append("latest.author LIKE %s")
        params.append(f"%{author}%")
    if platform_code:
        filters.append("p.platform_code=%s")
        params.append(platform_code)
    if serial_status:
        filters.append("latest.serial_status=%s")
        params.append(serial_status)
    if tag:
        filters.append(
            "EXISTS (SELECT 1 FROM work_tag wt WHERE wt.work_snapshot_id=latest.work_snapshot_id AND wt.raw_label LIKE %s)"
        )
        params.append(f"%{tag}%")
    if quality == "issues":
        filters.append("COALESCE(latest.quality_status,'unknown') IN ('partial','pending_review','unknown')")
    elif quality == "clean":
        filters.append("COALESCE(latest.quality_status,'unknown')='complete'")
    elif quality in {"complete", "partial", "pending_review", "unknown"}:
        filters.append("COALESCE(latest.quality_status,'unknown')=%s")
        params.append(quality)
    if collected_from:
        filters.append("DATE(pw.last_seen_at_utc) >= %s")
        params.append(collected_from)
    if collected_to:
        filters.append("DATE(pw.last_seen_at_utc) <= %s")
        params.append(collected_to)
    where_sql = " WHERE " + " AND ".join(filters) if filters else ""
    cte = """WITH latest AS (
      SELECT ws.work_snapshot_id, ws.platform_work_id, ws.crawl_record_id,
             ws.captured_at_utc, ws.title, ws.author, ws.word_count,
             ws.serial_status, ws.description,
             cr.record_status, cr.quality_status, cr.missing_fields,
             ROW_NUMBER() OVER (PARTITION BY ws.platform_work_id
                                ORDER BY ws.captured_at_utc DESC, ws.work_snapshot_id DESC) AS rn
      FROM work_snapshot ws JOIN crawl_record cr USING(crawl_record_id)
    ) """
    base_from = """FROM platform_work pw JOIN platform p USING(platform_id)
      LEFT JOIN latest ON latest.platform_work_id=pw.platform_work_id AND latest.rn=1"""
    total_row = _fetch_one(
        cte + "SELECT COUNT(*) AS total " + base_from + where_sql,
        tuple(params),
    ) or {"total": 0}
    rows = _fetch_all(
        cte
        + """SELECT pw.platform_work_id, pw.source_work_id, pw.canonical_url,
                  p.platform_code, p.platform_name, pw.last_seen_at_utc,
                  latest.work_snapshot_id, latest.captured_at_utc,
                  latest.title, latest.author, latest.word_count,
                  latest.serial_status, latest.record_status, latest.quality_status, latest.missing_fields
           """
        + base_from
        + where_sql
        + f" ORDER BY {sort_sql} {order_sql}, pw.platform_work_id DESC LIMIT %s OFFSET %s",
        tuple(params + [page_size, (page - 1) * page_size]),
    )
    for row in rows:
        row["platform_work_id"] = int(row["platform_work_id"])
        if row.get("missing_fields") and isinstance(row["missing_fields"], str):
            import json
            row["missing_fields"] = json.loads(row["missing_fields"])
        row["tags"] = []
    snapshot_ids = [row["work_snapshot_id"] for row in rows if row["work_snapshot_id"]]
    if snapshot_ids:
        placeholders = ",".join(["%s"] * len(snapshot_ids))
        tag_rows = _fetch_all(
            f"SELECT work_snapshot_id, raw_label FROM work_tag WHERE work_snapshot_id IN ({placeholders}) ORDER BY source_order",
            tuple(snapshot_ids),
        )
        tags_by_snapshot: dict[int, list[str]] = {}
        for tag_row in tag_rows:
            tags_by_snapshot.setdefault(int(tag_row["work_snapshot_id"]), []).append(tag_row["raw_label"])
        for row in rows:
            row["tags"] = tags_by_snapshot.get(row.get("work_snapshot_id"), [])
    return {"items": rows, "page": page, "page_size": page_size, "total": int(total_row["total"])}


def work_detail(work_id: int) -> dict[str, Any] | None:
    row = _fetch_one(
        """SELECT pw.platform_work_id, pw.platform_id, pw.source_work_id,
                  pw.canonical_url, pw.first_seen_at_utc, pw.last_seen_at_utc,
                  p.platform_code, p.platform_name,
                  ws.work_snapshot_id, ws.captured_at_utc, ws.title, ws.author,
                  ws.description, ws.word_count, ws.word_count_raw,
                  ws.serial_status, ws.latest_chapter,
                  ws.platform_updated_at_utc, ws.platform_updated_at_raw,
                  cr.record_status, cr.quality_status, cr.missing_fields, cr.error_message
           FROM platform_work pw JOIN platform p USING(platform_id)
           LEFT JOIN work_snapshot ws ON ws.work_snapshot_id=(
             SELECT ws2.work_snapshot_id FROM work_snapshot ws2
             WHERE ws2.platform_work_id=pw.platform_work_id
             ORDER BY ws2.captured_at_utc DESC, ws2.work_snapshot_id DESC LIMIT 1)
           LEFT JOIN crawl_record cr ON cr.crawl_record_id=ws.crawl_record_id
           WHERE pw.platform_work_id=%s""",
        (work_id,),
    )
    if row and row.get("work_snapshot_id"):
        row["tags"] = _fetch_all(
            """SELECT wt.raw_label, wt.source_order, wt.mapping_status,
                      wt.tag_id, t.canonical_name, t.review_status
               FROM work_tag wt LEFT JOIN tag t USING(tag_id)
               WHERE wt.work_snapshot_id=%s ORDER BY wt.source_order""",
            (row["work_snapshot_id"],),
        )
    else:
        row["tags"] = [] if row else None
    if row and isinstance(row.get("missing_fields"), str):
        import json
        row["missing_fields"] = json.loads(row["missing_fields"])
    return row


def work_snapshots(work_id: int, limit: int = 100) -> list[dict[str, Any]]:
    return _fetch_all(
        """SELECT ws.work_snapshot_id, ws.captured_at_utc, ws.title, ws.author,
                  ws.word_count, ws.word_count_raw, ws.serial_status,
                  ws.platform_updated_at_utc, ws.platform_updated_at_raw,
                  cr.record_status, cr.quality_status, cr.missing_fields, cr.error_message
           FROM work_snapshot ws JOIN crawl_record cr USING(crawl_record_id)
           WHERE ws.platform_work_id=%s ORDER BY ws.captured_at_utc DESC LIMIT %s""",
        (work_id, max(1, min(int(limit), 500))),
    )


def work_metrics(work_id: int, limit: int = 300) -> list[dict[str, Any]]:
    return _fetch_all(
        """SELECT mo.metric_observation_id, md.metric_code, md.metric_name,
                  md.unit, md.period_type, md.semantic_status,
                  mo.observed_at_utc, mo.period_start_utc, mo.period_end_utc,
                  mo.numeric_value, mo.raw_value, mo.value_status
           FROM metric_observation mo JOIN metric_definition md USING(metric_definition_id)
           WHERE mo.platform_work_id=%s
           ORDER BY mo.observed_at_utc DESC, mo.metric_observation_id DESC LIMIT %s""",
        (work_id, max(1, min(int(limit), 1000))),
    )


def work_rankings(work_id: int, limit: int = 300) -> list[dict[str, Any]]:
    return _fetch_all(
        """SELECT ri.rank_item_id, ri.rank_position, rs.captured_at_utc,
                  rs.source_period_text, rs.snapshot_status, rd.board_name,
                  rd.definition_code, rd.period_type, p.platform_name
           FROM rank_item ri JOIN rank_snapshot rs USING(rank_snapshot_id)
           JOIN rank_definition rd USING(rank_definition_id)
           JOIN platform p USING(platform_id)
           WHERE ri.platform_work_id=%s
           ORDER BY rs.captured_at_utc DESC, ri.rank_item_id DESC LIMIT %s""",
        (work_id, max(1, min(int(limit), 1000))),
    )


def work_crawl_records(work_id: int, limit: int = 200) -> list[dict[str, Any]]:
    return _fetch_all(
        """SELECT cr.crawl_record_id, cr.source_record_key, cr.record_status, cr.quality_status,
                  cr.missing_fields, cr.error_message, cr.recorded_at_utc,
                  t.crawl_task_id, t.task_type, t.task_status, t.quality_status AS task_quality_status, t.source_file
           FROM crawl_record cr JOIN crawl_task t USING(crawl_task_id)
           WHERE cr.platform_work_id=%s ORDER BY cr.recorded_at_utc DESC LIMIT %s""",
        (work_id, max(1, min(int(limit), 500))),
    )
