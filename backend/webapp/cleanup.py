"""Preview and transactionally execute scoped SQLite business-data cleanup."""
from __future__ import annotations

import json
import os
import secrets
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from webapp import classification_data

_PREVIEWS: dict[str, tuple[dict[str, Any], float]] = {}
PLATFORMS = {"qidian", "fanqie", "qimao", "jjwxc"}


def _connect() -> sqlite3.Connection:
    db = sqlite3.connect(classification_data.DB_PATH, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _backup_path() -> Path:
    directory = classification_data.DB_PATH.parent / "backups"
    return directory / f"{classification_data.DB_PATH.stem}_before_cleanup_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.sqlite3"


def _backup_database() -> Path:
    destination = _backup_path()
    destination.parent.mkdir(parents=True, exist_ok=True)
    source = sqlite3.connect(classification_data.DB_PATH, timeout=10)
    target = sqlite3.connect(destination)
    try:
        source.backup(target)
        integrity = target.execute("PRAGMA integrity_check").fetchone()[0]
        foreign = target.execute("PRAGMA foreign_key_check").fetchall()
        target.commit()
        if integrity != "ok" or foreign:
            raise RuntimeError(f"自动备份校验失败：integrity_check={integrity}, foreign_key_check={len(foreign)}")
    except Exception:
        target.close(); source.close()
        destination.unlink(missing_ok=True)
        raise
    target.close(); source.close()
    return destination


def _backup_available() -> bool:
    try:
        directory = classification_data.DB_PATH.parent / "backups"
        directory.mkdir(parents=True, exist_ok=True)
        return os.access(directory, os.W_OK)
    except OSError:
        return False


def overview() -> dict[str, Any]:
    db = _connect()
    try:
        counts = {row["platform"]: {"works": row["works"], "ranks": row["ranks"]} for row in db.execute("SELECT w.platform,COUNT(DISTINCT w.work_pk) works,COUNT(r.rank_appearance_id) ranks FROM works w LEFT JOIN rank_appearances r USING(work_pk) GROUP BY w.platform")}
        latest = db.execute("SELECT MAX(started_at) FROM import_batches").fetchone()[0]
        batches = [dict(r) for r in db.execute("SELECT b.*, (SELECT COUNT(*) FROM rank_appearances r WHERE r.batch_id=b.batch_id) rank_count, (SELECT COUNT(*) FROM imports i WHERE i.platform=b.platform AND i.file_name=b.file_name AND i.imported_at=b.started_at) import_count FROM import_batches b ORDER BY batch_id DESC")]
        for batch in batches:
            batch["appearance_count"] = 0
            related = db.execute("SELECT import_id FROM imports WHERE platform=? AND file_name=? AND imported_at=?",(batch["platform"],batch["file_name"],batch["started_at"])).fetchall()
            for imported in related:
                batch["appearance_count"] += db.execute("SELECT COUNT(*) FROM appearances WHERE import_id=?",(imported[0],)).fetchone()[0]
        return {"totals": {"works": db.execute("SELECT COUNT(*) FROM works").fetchone()[0], "rank_appearances": db.execute("SELECT COUNT(*) FROM rank_appearances").fetchone()[0], "latest_import": latest}, "platforms": counts, "batches": batches}
    finally: db.close()


# Audit rows in imports/import_batches are always retained.
def _scope_sql(scope: dict[str, Any]) -> tuple[str, list[Any]]:
    kind = scope.get("kind")
    if kind == "batch":
        ids = sorted({int(x) for x in scope.get("batch_ids", [])})
        if not ids or len(ids) > 100: raise ValueError("请选择 1 到 100 个导入批次")
        return f"r.batch_id IN ({','.join('?' for _ in ids)})", ids
    if kind == "platform":
        platform = scope.get("platform")
        if platform not in PLATFORMS: raise ValueError("不支持的平台")
        return "w.platform=?", [platform]
    if kind == "rank":
        clauses, values = [], []
        if scope.get("platform"):
            if scope["platform"] not in PLATFORMS: raise ValueError("不支持的平台")
            clauses.append("w.platform=?"); values.append(scope["platform"])
        for field in ("board_name", "board_type", "board_period", "rank_scope", "rank_category", "period_type", "period_code"):
            if scope.get(field): clauses.append(f"r.{field}=?"); values.append(scope[field])
        if scope.get("channel"): clauses.append("r.channel=?"); values.append(scope["channel"])
        for field, op in (("captured_from", ">="), ("captured_to", "<=")):
            if scope.get(field): clauses.append(f"substr(r.captured_at,1,10){op}?"); values.append(scope[field])
        if not clauses: raise ValueError("榜单清理至少需要一个筛选条件")
        return " AND ".join(clauses), values
    if kind in {"rank_ids", "frozen"}:
        ids = sorted({int(x) for x in scope.get("rank_appearance_ids", [])})
        if len(ids) > 1000: raise ValueError("一次最多清理 1000 条榜单出现记录")
        if not ids: return "0", []
        return f"r.rank_appearance_id IN ({','.join('?' for _ in ids)})", ids
    if kind == "work":
        query = str(scope.get("query", "")).strip()
        if not query: raise ValueError("请输入作品 ID 或书名")
        clauses, values = ["(w.platform_work_id=? OR w.title=?)"], [query, query]
        if scope.get("platform"):
            if scope["platform"] not in PLATFORMS: raise ValueError("不支持的平台")
            clauses.append("w.platform=?"); values.append(scope["platform"])
        return " AND ".join(clauses), values
    if kind == "work_entity":
        return "w.work_pk=?", [int(scope["work_pk"])]
    raise ValueError("未知清理范围")


def _work_appearance_ids(db: sqlite3.Connection, work_pk: int) -> list[int]:
    work = db.execute("SELECT platform,platform_work_id,title FROM works WHERE work_pk=?", (work_pk,)).fetchone()
    if not work: return []
    ids = []
    for row in db.execute("SELECT appearance_id,normalized_json FROM appearances WHERE platform=?", (work["platform"],)):
        try: normalized = json.loads(row["normalized_json"])
        except (ValueError, TypeError): normalized = {}
        wid = str(normalized.get("work_id") or normalized.get("platform_work_id") or "")
        title = str(normalized.get("title") or normalized.get("book_name") or "")
        if wid == work["platform_work_id"] or (not wid and title and title == (work["title"] or "")):
            ids.append(row["appearance_id"])
    return ids


def _counts(db: sqlite3.Connection, scope: dict[str, Any]) -> dict[str, Any]:
    kind = scope.get("kind")
    where, values = _scope_sql(scope)
    ranks = db.execute(f"SELECT r.* FROM rank_appearances r JOIN works w USING(work_pk) WHERE {where}", values).fetchall()
    rank_ids = sorted(r["rank_appearance_id"] for r in ranks)
    rank_work_ids = sorted({r["work_pk"] for r in ranks})
    import_ids: set[int] = set()
    if kind == "batch":
        for batch_id in values:
            batch = db.execute("SELECT platform,file_name,started_at FROM import_batches WHERE batch_id=?", (batch_id,)).fetchone()
            if not batch: raise ValueError(f"导入批次 {batch_id} 不存在")
            found = db.execute("SELECT import_id FROM imports WHERE platform=? AND file_name=? AND imported_at=?",
                               (batch["platform"], batch["file_name"], batch["started_at"])).fetchall()
            if not found: raise ValueError(f"批次 {batch_id} 无法精确关联到 imports，已阻止删除")
            import_ids.update(row[0] for row in found)
    elif kind == "platform":
        import_ids.update(row[0] for row in db.execute("SELECT import_id FROM imports WHERE platform=?", (scope["platform"],)))

    appearance_ids: set[int] = set()
    if kind in {"batch", "platform"} and import_ids:
        marks = ",".join("?" for _ in import_ids)
        appearance_ids.update(row[0] for row in db.execute(f"SELECT appearance_id FROM appearances WHERE import_id IN ({marks})", sorted(import_ids)))
    work_row = None
    if kind == "work_entity":
        work_row = db.execute("SELECT * FROM works WHERE work_pk=?", (int(scope["work_pk"]),)).fetchone()
        if not work_row: raise ValueError("指定作品不存在")
        rank_work_ids = [work_row["work_pk"]]
        appearance_ids.update(_work_appearance_ids(db, work_row["work_pk"]))
    elif kind == "platform":
        rank_work_ids = [row[0] for row in db.execute("SELECT work_pk FROM works WHERE platform=?", (scope["platform"],))]

    appearance_ids = sorted(appearance_ids)
    rank_work_ids = sorted(set(rank_work_ids))
    candidates = []
    if kind == "platform": candidates = rank_work_ids[:]
    elif kind == "work_entity": candidates = rank_work_ids[:]
    elif kind == "batch": candidates = rank_work_ids[:]
    appearance_ids = sorted(set(appearance_ids))
    deletable_work_ids = sorted(set(candidates)) if kind in {"platform", "work_entity"} else []
    if kind == "batch":
        for pk in candidates:
            remaining_apps = set(_work_appearance_ids(db, pk)) - set(appearance_ids)
            if not db.execute("SELECT 1 FROM rank_appearances WHERE work_pk=? AND rank_appearance_id NOT IN (SELECT value FROM json_each(?)) LIMIT 1", (pk, json.dumps(rank_ids))).fetchone() and not remaining_apps:
                deletable_work_ids.append(pk)
    deleting = bool(deletable_work_ids)
    feature_ids: list[int] = []
    class_ids: list[int] = []
    if deleting:
        marks = ",".join("?" for _ in deletable_work_ids)
        feature_ids = [row[0] for row in db.execute(f"SELECT feature_id FROM content_features WHERE work_pk IN ({marks})", deletable_work_ids)]
        class_ids = [row[0] for row in db.execute(f"SELECT f.classification_id FROM female_relation_classifications f JOIN works w USING(platform,platform_work_id) WHERE w.work_pk IN ({marks})", deletable_work_ids)]
        for table in (r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'") if r[0] not in {"rank_appearances", "content_features"}):
            for fk in db.execute(f"PRAGMA foreign_key_list({table})"):
                if fk[2] == "works" and table not in {"female_relation_classifications"} and db.execute(f"SELECT 1 FROM {table} WHERE {fk[3]} IN ({marks}) LIMIT 1", deletable_work_ids).fetchone():
                    raise ValueError(f"存在未纳入安全删除计划的依赖表 {table}，已阻止删除")
    metric_ids = []
    if appearance_ids:
        marks = ",".join("?" for _ in appearance_ids)
        metric_ids = [row[0] for row in db.execute(f"SELECT metric_id FROM platform_metrics WHERE appearance_id IN ({marks})", appearance_ids)]
    shared_work_ids = []
    for pk in rank_work_ids:
        if pk in deletable_work_ids: continue
        remaining_rank = db.execute("SELECT 1 FROM rank_appearances WHERE work_pk=? AND rank_appearance_id NOT IN (SELECT value FROM json_each(?)) LIMIT 1", (pk, json.dumps(rank_ids))).fetchone()
        remaining_apps = set(_work_appearance_ids(db, pk)) - set(appearance_ids)
        if kind in {"rank", "rank_ids", "work"} or remaining_rank or remaining_apps:
            shared_work_ids.append(pk)
    work_rows = [dict(row) for row in db.execute(f"SELECT * FROM works WHERE work_pk IN ({','.join('?' for _ in rank_work_ids)})", rank_work_ids)] if rank_work_ids else []
    rank_rows = [dict(row) for row in ranks]
    appearance_rows = [dict(row) for row in db.execute(f"SELECT appearance_id,import_id,sheet_name,source_row,platform,normalized_json,raw_json FROM appearances WHERE appearance_id IN ({','.join('?' for _ in appearance_ids)})", appearance_ids)] if appearance_ids else []
    feature_rows = [dict(row) for row in db.execute(f"SELECT * FROM content_features WHERE feature_id IN ({','.join('?' for _ in feature_ids)})", feature_ids)] if feature_ids else []
    class_rows = [dict(row) for row in db.execute(f"SELECT * FROM female_relation_classifications WHERE classification_id IN ({','.join('?' for _ in class_ids)})", class_ids)] if class_ids else []
    metric_rows = [dict(row) for row in db.execute(f"SELECT * FROM platform_metrics WHERE metric_id IN ({','.join('?' for _ in metric_ids)})", metric_ids)] if metric_ids else []
    cross_matches = []
    for work in work_rows:
        cross_matches.extend(dict(row) for row in db.execute("SELECT work_pk,platform,platform_work_id,title FROM works WHERE work_pk<>? AND (platform_work_id=? OR (?<>'' AND title=?))", (work["work_pk"], work["platform_work_id"], work["title"] or "", work["title"] or "")))
    if kind in {"rank", "rank_ids", "work"}:
        appearance_ids, metric_ids, feature_ids, class_ids, deletable_work_ids = [], [], [], [], []
        appearance_rows, metric_rows, feature_rows, class_rows = [], [], [], []
    batch_ids = sorted({r["batch_id"] for r in ranks})
    return {"rank_appearance_ids": rank_ids, "rank_fingerprint": [tuple(r) for r in ranks],
            "appearance_ids": appearance_ids, "appearance_fingerprint": [tuple(r) for r in appearance_rows],
            "metric_ids": metric_ids, "feature_ids": feature_ids, "classification_ids": class_ids,
            "work_ids": rank_work_ids, "deletable_work_ids": deletable_work_ids,
            "batch_ids": batch_ids, "import_ids": sorted(import_ids), "platforms": sorted({r["platform"] for r in work_rows}),
            "counts": {"works": len(deletable_work_ids), "appearances": len(appearance_ids),
                       "rank_appearances": len(rank_ids), "female_relation_classifications": len(class_ids),
                       "content_features": len(feature_ids), "platform_metrics": len(metric_ids),
                       "shared_works_retained": len(shared_work_ids), "unmatched_appearance_rows": 0},
            "details": {"works": work_rows, "rank_appearances": rank_rows, "appearances": appearance_rows,
                        "classifications": class_rows, "content_features": feature_rows,
                        "platform_metrics": metric_rows, "cross_platform_matches": cross_matches}}


def find_works(query: str, platform: str | None = None) -> list[dict[str, Any]]:
    db = _connect()
    try:
        clauses = ["(w.platform_work_id=? OR w.title LIKE ?)"]
        values: list[Any] = [query.strip(), f"%{query.strip()}%"]
        if platform:
            if platform not in PLATFORMS: raise ValueError("不支持的平台")
            clauses.append("w.platform=?"); values.append(platform)
        rows = db.execute("SELECT w.* FROM works w WHERE " + " AND ".join(clauses) + " ORDER BY w.platform,w.title LIMIT 50", values).fetchall()
        results = []
        for row in rows:
            item = dict(row); pk = item["work_pk"]
            item["rankings"] = [dict(x) for x in db.execute("SELECT * FROM rank_appearances WHERE work_pk=? ORDER BY captured_at DESC,rank_appearance_id", (pk,))]
            item["classifications"] = [dict(x) for x in db.execute("SELECT * FROM female_relation_classifications WHERE platform=? AND platform_work_id=?", (item["platform"], item["platform_work_id"]))]
            item["features"] = [dict(x) for x in db.execute("SELECT * FROM content_features WHERE work_pk=?", (pk,))]
            item["appearances"] = []
            for a in db.execute("SELECT * FROM appearances WHERE platform=?", (item["platform"],)):
                try: n = json.loads(a["normalized_json"])
                except (ValueError, TypeError): n = {}
                wid = str(n.get("work_id") or n.get("platform_work_id") or "")
                title = str(n.get("title") or n.get("book_name") or "")
                if wid == item["platform_work_id"] or (not wid and title and title == (item["title"] or "")):
                    item["appearances"].append({"appearance_id": a["appearance_id"], "import_id": a["import_id"], "sheet_name": a["sheet_name"], "source_row": a["source_row"]})
            item["platform_metrics"] = [dict(x) for x in db.execute("SELECT p.* FROM platform_metrics p JOIN appearances a USING(appearance_id) WHERE a.appearance_id IN (SELECT appearance_id FROM appearances WHERE platform=?) AND json_extract(a.normalized_json,'$.work_id')=?", (item["platform"], item["platform_work_id"]))]
            item["rank_count"] = len(item["rankings"]); item["feature_count"] = len(item["features"]); item["female_classification_count"] = len(item["classifications"])
            item["metrics_count"] = len(item["platform_metrics"])
            item["cross_platform_matches"] = [dict(x) for x in db.execute("SELECT work_pk,platform,platform_work_id,title FROM works WHERE platform<>? AND (platform_work_id=? OR (?<>'' AND title=?))", (item["platform"], item["platform_work_id"], item["title"] or "", item["title"] or ""))]
            results.append(item)
        return results
    finally: db.close()


def preview(scope: dict[str, Any]) -> dict[str, Any]:
    db = _connect()
    try:
        plan = _counts(db, scope)
        if scope.get("kind") == "platform":
            expected = db.execute("SELECT COUNT(*) FROM works WHERE platform=?", (scope["platform"],)).fetchone()[0]
            if expected != len(plan["work_ids"]): raise ValueError("平台作品范围无法完整映射，已停止预览")
    finally: db.close()
    token = secrets.token_urlsafe(32)
    _PREVIEWS[token] = ({"plan": plan, "scope": scope}, time.time() + 600)
    db = _connect()
    try: audit_ready = bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cleanup_operations'").fetchone())
    finally: db.close()
    backup_ready = _backup_available()
    return {"preview_token": token, "scope": scope, "plan": plan,
            "will_affect_other_platforms": len(plan["platforms"]) > 1,
            "backup_required": True, "batch_audit_preserved": True,
            "audit_ready": audit_ready, "backup_ready": backup_ready,
            "execution_enabled": bool(audit_ready and backup_ready)}


def execute(token: str, confirmed: bool, fail_after: str | None = None) -> dict[str, Any]:
    if not confirmed: raise ValueError("必须二次确认后才能执行")
    record = _PREVIEWS.pop(token, None)
    if not record or record[1] < time.time(): raise ValueError("预览已失效，请重新生成")
    expected, scope = record[0]["plan"], record[0]["scope"]
    if not _backup_available(): raise RuntimeError("自动在线备份不可用，已阻止删除")
    backup_path = _backup_database()
    db = _connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        current = _counts(db, scope)
        if current != expected: raise RuntimeError("预览后范围发生变化（数据或关联记录变化），请重新预览")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='cleanup_operations'").fetchone():
            raise RuntimeError("cleanup_operations 审计表未迁移，已阻止删除")
        def delete_ids(table: str, column: str, ids: list[int]) -> int:
            if not ids: return 0
            total = 0
            for start in range(0, len(ids), 500):
                part = ids[start:start+500]; marks = ",".join("?" for _ in part)
                cur = db.execute(f"DELETE FROM {table} WHERE {column} IN ({marks})", part); total += cur.rowcount
            return total
        actual = {"platform_metrics": delete_ids("platform_metrics", "metric_id", expected["metric_ids"])}
        if fail_after == "metrics": raise RuntimeError("simulated failure")
        actual["appearances"] = delete_ids("appearances", "appearance_id", expected["appearance_ids"])
        actual["rank_appearances"] = delete_ids("rank_appearances", "rank_appearance_id", expected["rank_appearance_ids"])
        actual["content_features"] = delete_ids("content_features", "feature_id", expected["feature_ids"])
        actual["female_relation_classifications"] = delete_ids("female_relation_classifications", "classification_id", expected["classification_ids"])
        if fail_after == "ranks": raise RuntimeError("simulated failure")
        actual["works"] = delete_ids("works", "work_pk", expected["deletable_work_ids"])
        actual["shared_works_retained"] = expected["counts"]["shared_works_retained"]
        actual["unmatched_appearance_rows"] = 0
        actual["backup_path"] = str(backup_path)
        db.execute("INSERT INTO cleanup_operations(occurred_at,scope_json,preview_json,result_json) VALUES(?,?,?,?)",
                   (datetime.now(timezone.utc).isoformat(), json.dumps(scope, ensure_ascii=False, default=str),
                    json.dumps(expected["counts"], ensure_ascii=False), json.dumps(actual, ensure_ascii=False)))
        db.commit()
        return {"actual": actual, "retained_shared_works": actual["shared_works_retained"],
                "operation_at": datetime.now(timezone.utc).isoformat(), "scope": scope, "status": "succeeded", "exceptions": []}
    except Exception:
        db.rollback(); raise
    finally: db.close()
