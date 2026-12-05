"""Read-only descriptive statistics over the authoritative SQLite catalog."""
from __future__ import annotations

import re
import json
import sqlite3
from statistics import median
from functools import lru_cache
from typing import Any
from datetime import datetime

from webapp import classification_data

# Exact platform-scoped exclusions for content-oriented raw-tag analysis.
# Keep source tags intact; this only changes the derived analytics view.
_OPERATIONAL_TAGS = {
    "fanqie": frozenset(("\u8fde\u8f7d\u4e2d", "\u5df2\u5b8c\u7ed3", "\u8fde\u8f7d", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39")),
    "qidian": frozenset(("\u8fde\u8f7d", "\u8fde\u8f7d\u4e2d", "\u5df2\u5b8c\u7ed3", "\u7b7e\u7ea6", "\u7b7e\u7ea6\u4f5c\u54c1", "VIP", "\u514d\u8d39")),
    "qimao": frozenset(("\u8fde\u8f7d\u4e2d", "\u7b7e\u7ea6\u4f5c\u54c1", "\u7b7e\u7ea6", "VIP", "\u514d\u8d39")),
}

PLATFORM_NAMES = {"fanqie": "番茄", "qidian": "起点", "qimao": "七猫", "jjwxc": "晋江"}
RELATION_TYPES = ("romance", "danmei", "baihe", "no_cp", "unknown")
_CACHE_SECONDS = 20
CONFIRMED_STATUSES = ("confirmed", "confirmed_by_rule", "confirmed_by_user", "manual_confirmed", "已确认", "已匹配")
PENDING_STATUSES = ("pending_review", "manual_review", "待确认", "需要人工审核")


def _original_tags(raw: Any) -> list[str]:
    """Parse raw tag storage without changing the source text."""
    if raw is None:
        return []
    text = str(raw).strip()
    if not text:
        return []
    try:
        parsed = json.loads(text)
    except (TypeError, ValueError):
        parsed = None
    if isinstance(parsed, list):
        return list(dict.fromkeys(str(item).strip() for item in parsed
                                  if isinstance(item, (str, int, float)) and str(item).strip()))
    if isinstance(parsed, str) and parsed.strip():
        return [parsed.strip()]
    # Legacy, non-JSON labels use punctuation separators; whitespace is preserved
    # because it may be part of a platform label.
    return list(dict.fromkeys(part.strip() for part in re.split(r"[,，、;；|]+", text) if part.strip()))


def _analysis_tags(platform: str, raw: Any) -> list[str]:
    """Return deduplicated content-analysis tags, preserving platform semantics."""
    excluded = _OPERATIONAL_TAGS.get(platform, frozenset())
    return [tag for tag in _original_tags(raw) if tag not in excluded]


def _classification_state(value: Any) -> str:
    text = str(value or "").strip()
    if text in CONFIRMED_STATUSES:
        return "confirmed"
    if text in PENDING_STATUSES:
        return "pending_review"
    if text in ("unknown", "未知"):
        return "unknown"
    return "unclassified"


def _db() -> sqlite3.Connection:
    db = sqlite3.connect(f"{classification_data.DB_PATH.as_uri()}?mode=ro", uri=True, timeout=3)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    return db


def _has_table(db: sqlite3.Connection, name: str) -> bool:
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _params(platform: str | None = None, gender: str | None = None,
            category_l1: str | None = None, category_l2: str | None = None,
            relation_type: str | None = None, board_name: str | None = None,
            board_type: str | None = None, board_period: str | None = None,
            captured_from: str | None = None, captured_to: str | None = None,
            classification_status: str | None = None) -> tuple[list[str], list[Any]]:
    clauses, values = [], []
    if platform:
        clauses.append("w.platform=?")
        values.append(platform)
    if gender:
        if gender == "unknown":
            clauses.append("(w.gender IS NULL OR trim(w.gender)='' OR w.gender NOT IN (?,?)) AND NOT EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id)")
            values.extend(("\u7537\u9891", "\u5973\u9891"))
        elif gender == "\u5973\u9891":
            clauses.append("(w.gender=? OR EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id))")
            values.append(gender)
        else:
            clauses.append("w.gender=?")
            values.append(gender)
    if category_l1 or category_l2:
        for value, expression in ((category_l1, "confirmed_category_l1"),
                                  (category_l2, "confirmed_category_l2")):
            if value == "__unclassified__":
                clauses.append(f"({expression} IS NULL OR TRIM(CAST({expression} AS TEXT))='')")
            elif value:
                clauses.append(f"{expression}=?")
                values.append(value)
    if relation_type:
        if relation_type == "unknown":
            clauses.append("lr.relation_type='unknown'")
        else:
            clauses.append("lr.relation_type=? AND lr.relation_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','已确认')")
            values.append(relation_type)
    if classification_status:
        clauses.append("classification_state=?")
        values.append(classification_status)
    for value, column in ((board_name, "board_name"), (board_type, "board_type"), (board_period, "board_period")):
        if value:
            clauses.append(f"EXISTS (SELECT 1 FROM rank_appearances r WHERE r.work_pk=w.work_pk AND r.{column}=?)")
            values.append(value)
    for value, op in ((captured_from, ">="), (captured_to, "<=")):
        if value:
            clauses.append(f"EXISTS (SELECT 1 FROM rank_appearances r WHERE r.work_pk=w.work_pk AND date(r.captured_at){op}?)")
            values.append(value)
    return clauses, values


def _filtered_works_sql(platform: str | None = None, gender: str | None = None,
                        category_l1: str | None = None, category_l2: str | None = None,
                        relation_type: str | None = None, board_name: str | None = None,
                        board_type: str | None = None, board_period: str | None = None,
                        captured_from: str | None = None, captured_to: str | None = None,
                        classification_status: str | None = None) -> tuple[str, list[Any]]:
    clauses, values = _params(platform, gender, category_l1, category_l2, relation_type,
                              board_name, board_type, board_period, captured_from,
                              captured_to, classification_status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    sql = f"""WITH latest_classification AS (
      SELECT a.platform, json_extract(a.normalized_json,'$.work_id') AS platform_work_id,
             json_extract(a.classification_json,'$.unified_category_l1') AS unified_category_l1,
             json_extract(a.classification_json,'$.unified_category_l2') AS unified_category_l2,
             json_extract(a.classification_json,'$.classification_status') AS raw_classification_status,
             ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id')
                               ORDER BY a.appearance_id DESC) AS rn
      FROM appearances a
    ), fc AS (SELECT latest_classification.*,
                    CASE WHEN raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN unified_category_l1 END AS confirmed_category_l1,
                    CASE WHEN raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN unified_category_l2 END AS confirmed_category_l2,
                    CASE WHEN raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN 'confirmed'
                         WHEN raw_classification_status IN ('pending_review','manual_review','待确认','需要人工审核') THEN 'pending_review'
                         WHEN raw_classification_status IN ('unknown','未知') THEN 'unknown' ELSE 'unclassified' END AS classification_state
             FROM latest_classification WHERE rn=1), latest_relation AS (
      SELECT fr.*,ROW_NUMBER() OVER(PARTITION BY fr.platform,fr.platform_work_id
                                    ORDER BY fr.classified_at DESC,fr.classification_id DESC) AS rn
      FROM female_relation_classifications fr
    ), lr AS (SELECT * FROM latest_relation WHERE rn=1)
    SELECT w.work_pk,w.platform,w.platform_work_id,w.title,w.author,w.description,w.word_count,w.gender,w.original_category,w.original_tags,
           fc.unified_category_l1 AS raw_category_l1,fc.unified_category_l2 AS raw_category_l2,
           CASE WHEN fc.raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN fc.unified_category_l1 END AS unified_category_l1,
           CASE WHEN fc.raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN fc.unified_category_l2 END AS unified_category_l2,
           fc.raw_classification_status,
           CASE WHEN fc.raw_classification_status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配') THEN 'confirmed'
                WHEN fc.raw_classification_status IN ('pending_review','manual_review','待确认','需要人工审核') THEN 'pending_review'
                WHEN fc.raw_classification_status IN ('unknown','未知') THEN 'unknown' ELSE 'unclassified' END AS classification_state,
           lr.relation_type,lr.relation_status,
           CASE WHEN w.gender='男频' THEN 'male'
                WHEN w.gender='女频' OR lr.relation_type IS NOT NULL THEN 'female' ELSE 'unknown' END AS channel
    FROM works w
    LEFT JOIN fc ON fc.platform=w.platform AND fc.platform_work_id=w.platform_work_id
    LEFT JOIN lr ON lr.platform=w.platform AND lr.platform_work_id=w.platform_work_id
    {where}"""
    return sql, values


def _count(db: sqlite3.Connection, sql: str, params: tuple[Any, ...] = ()) -> int:
    row = db.execute(sql, params).fetchone()
    return int(row[0] or 0)


def _overview_uncached() -> dict[str, Any]:
    with _db() as db:
        platform_rows = db.execute("SELECT platform,COUNT(DISTINCT platform_work_id) AS n FROM works GROUP BY platform ORDER BY platform").fetchall()
        platform_counts = {r["platform"]: int(r["n"]) for r in platform_rows}
        works = sum(platform_counts.values())
        ranks = _count(db, "SELECT count(*) FROM rank_appearances")
        valid_ranks = _count(db, "SELECT count(*) FROM rank_appearances WHERE date(captured_at) IS NOT NULL")
        batches = _count(db, "SELECT count(DISTINCT batch_id) FROM rank_appearances")
        classified = _count(db, "SELECT count(DISTINCT platform||':'||platform_work_id) FROM female_relation_classifications")
        tag_labels = {part.strip() for row in db.execute("SELECT original_tags FROM works")
                      for part in re.split(r"[,，、;；|\s]+", str(row[0] or "")) if part.strip()}
        captures = [row[0] for row in db.execute("SELECT DISTINCT captured_at FROM rank_appearances WHERE captured_at IS NOT NULL AND trim(captured_at)<>''")]
        parsed_captures = []
        for value in captures:
            try:
                parsed_captures.append(datetime.fromisoformat(str(value).replace("Z", "+00:00")))
            except ValueError:
                continue
        latest = max(parsed_captures).isoformat(sep=" ", timespec="seconds") if parsed_captures else None
        missing = {
            "作品ID或书名缺失": _count(db, "SELECT count(*) FROM works WHERE trim(platform_work_id)='' OR title IS NULL OR trim(title)=''"),
            "性别未标注": _count(db, "SELECT count(*) FROM works WHERE gender IS NULL OR trim(gender)='' OR gender NOT IN (?,?)", ("\u7537\u9891", "\u5973\u9891")),
            "原始分类缺失": _count(db, "SELECT count(*) FROM works WHERE original_category IS NULL OR trim(original_category)=''"),
            "标签缺失": _count(db, "SELECT count(*) FROM works WHERE original_tags IS NULL OR trim(original_tags)=''"),
            "简介缺失": _count(db, "SELECT count(*) FROM works WHERE description IS NULL OR trim(description)=''"),
            "字数缺失": _count(db, "SELECT count(*) FROM works WHERE word_count IS NULL OR trim(word_count)=''"),
        }
        return {"work_count": works, "platforms": [{"platform_code": code, "platform_name": name, "work_count": platform_counts.get(code, 0), "share": round((platform_counts.get(code, 0)/works*100), 2) if works else 0} for code,name in PLATFORM_NAMES.items()],
                "rank_appearance_count": ranks, "rank_appearance_valid_date_count": valid_ranks,
                "rank_appearance_date_unverified_count": ranks-valid_ranks,
                "rank_batch_count": batches, "classified_work_count": classified,
                "tag_count": len(tag_labels), "tagged_work_count": len({int(row[0]) for row in db.execute("SELECT work_pk,original_tags FROM works") if str(row[1] or "").strip()}),
                "latest_capture_date": latest, "missing": missing,
                "sample_scope": "当前已导入榜单/文件样本，不代表全网作品总体。"}


@lru_cache(maxsize=1)
def _cached_overview(cache_key: int) -> dict[str, Any]:
    return _overview_uncached()


def overview() -> dict[str, Any]:
    import time
    return _cached_overview(int(time.time() // _CACHE_SECONDS))


def workbench(platform: str | None = None, gender: str | None = None,
              category_l1: str | None = None, category_l2: str | None = None,
              relation_type: str | None = None, **scope: Any) -> dict[str, Any]:
    sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
    with _db() as db:
        rows = [dict(row) for row in db.execute(sql, params)]
        work_pks = [row["work_pk"] for row in rows]
        marks = ",".join("?" for _ in work_pks)
        word_counts = {"<10万": 0, "10–50万": 0, "50–100万": 0, "100万+": 0, "未知": 0}
        for row in rows:
            value = re.sub(r"[^0-9]", "", str(row.get("word_count") or ""))
            count = int(value) if value else None
            band = "未知" if count is None else "<10万" if count < 100000 else "10–50万" if count < 500000 else "50–100万" if count < 1000000 else "100万+"
            word_counts[band] += 1
        if work_pks:
            status_rows = db.execute(f"""WITH latest AS (
                SELECT a.platform,json_extract(a.normalized_json,'$.work_id') work_id,
                       json_extract(a.normalized_json,'$.serial_status') serial_status,
                       ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
                FROM appearances a)
                SELECT COALESCE(NULLIF(TRIM(latest.serial_status),''),'未知') status,COUNT(*) n
                FROM works w LEFT JOIN latest ON latest.platform=w.platform AND latest.work_id=w.platform_work_id AND latest.rn=1
                WHERE w.work_pk IN ({marks}) GROUP BY status""", work_pks).fetchall()
            serial_counts = {row["status"]: int(row["n"]) for row in status_rows}
            rank_where=[f"work_pk IN ({marks})"];rank_params=list(work_pks)
            for value,column in ((scope.get("board_name"),"board_name"),(scope.get("board_type"),"board_type"),(scope.get("board_period"),"board_period")):
                if value:rank_where.append(f"{column}=?");rank_params.append(value)
            for value,op in ((scope.get("captured_from"),">="),(scope.get("captured_to"),"<=")):
                if value:rank_where.append(f"date(captured_at){op}?");rank_params.append(value)
            rank_count = _count(db, "SELECT count(*) FROM rank_appearances WHERE "+" AND ".join(rank_where), tuple(rank_params))
            valid_rank_count = _count(db, "SELECT count(*) FROM rank_appearances WHERE "+" AND ".join(rank_where)+" AND date(captured_at) IS NOT NULL", tuple(rank_params))
        else:
            serial_counts, rank_count, valid_rank_count = {}, 0, 0
        female_ids = {(row[0], row[1]) for row in db.execute("SELECT DISTINCT platform,platform_work_id FROM female_relation_classifications")}
        male_total = sum(row["gender"] == "男频" for row in rows)
        female_total = sum(row["gender"] == "女频" or (row["platform"], row["platform_work_id"]) in female_ids for row in rows)
        male_classified = sum(row["gender"] == "男频" and bool(row["unified_category_l1"]) for row in rows)
        female_classified = sum((row["gender"] == "女频" or (row["platform"], row["platform_work_id"]) in female_ids) and bool(row["unified_category_l2"]) for row in rows)
        return {"sample_count": len(rows), "male_sample_count": male_total, "female_sample_count": female_total,
                "male_classified_count": male_classified, "female_classified_count": female_classified,
                "platform_distribution": [{"platform": code, "platform_name": PLATFORM_NAMES[code], "work_count": sum(row["platform"] == code for row in rows)} for code in PLATFORM_NAMES],
                "word_count_distribution": [{"name": name, "work_count": count} for name, count in word_counts.items()],
                "serial_status_distribution": [{"name": name, "work_count": count} for name, count in sorted(serial_counts.items(), key=lambda item: (-item[1], item[0]))],
                "rank_appearance_count": rank_count, "rank_appearance_valid_date_count": valid_rank_count,
                "rank_appearance_date_unverified_count": rank_count-valid_rank_count,
                "sample_scope": "当前已导入作品样本；榜单记录数按作品榜单出现次数统计，并分别提供有效日期和待核验日期数量。"}


def genres(platform: str | None = None, gender: str | None = None,
           category_l1: str | None = None, category_l2: str | None = None,
           relation_type: str | None = None, **scope: Any) -> dict[str, Any]:
    with _db() as db:
        sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
        rows = db.execute(sql, params).fetchall()
        male_rows = [row for row in rows if row["channel"] == "male"]
        female_rows = [row for row in rows if row["channel"] == "female"]

        def distribution(target_rows: list[sqlite3.Row], field: str) -> list[dict[str, Any]]:
            counts: dict[str, int] = {}
            for row in target_rows:
                value = row[field]
                if value is not None and str(value).strip():
                    key = str(value).strip()
                    counts[key] = counts.get(key, 0) + 1
            denom = len(target_rows)
            return [{"name": name, "work_count": count,
                     "share": round(count * 100 / denom, 2) if denom else 0,
                     "denominator": denom}
                    for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]

        gender_counts = {"男频": len(male_rows), "女频": len(female_rows),
                         "未知/未标注": sum(row["channel"] == "unknown" for row in rows)}
        relation_status_counts = {"confirmed": 0, "pending_review": 0, "unknown": 0, "unclassified": 0}
        relation_counts: dict[str, int] = {}
        for row in female_rows:
            relation = row["relation_type"]
            status = str(row["relation_status"] or "")
            if relation == "unknown" or status in ("uncertain", "unknown", "未知"):
                relation_status_counts["unknown"] += 1
            elif status in CONFIRMED_STATUSES:
                relation_status_counts["confirmed"] += 1
                if relation in RELATION_TYPES:
                    relation_counts[relation] = relation_counts.get(relation, 0) + 1
            elif status in PENDING_STATUSES:
                relation_status_counts["pending_review"] += 1
            else:
                relation_status_counts["unclassified"] += 1
        relation_denom = relation_status_counts["confirmed"]
        relations = [{"name": key, "work_count": relation_counts.get(key, 0),
                      "share": round(relation_counts.get(key, 0) * 100 / relation_denom, 2) if relation_denom else 0,
                      "denominator": relation_denom}
                     for key in ("romance", "danmei", "baihe", "no_cp")]
        status_counts = {
            channel: {state: sum(row["classification_state"] == state for row in target)
                      for state in ("confirmed", "pending_review", "unknown", "unclassified")}
            for channel, target in (("male", male_rows), ("female", female_rows))
        }
        platform_counts = {code: sum(row["platform"] == code for row in rows) for code in PLATFORM_NAMES}
        total = len(rows)
        return {
            "sample_count": total, "platform": platform, "gender": gender,
            "relation_type": relation_type, "category_l1_filter": category_l1,
            "category_l2_filter": category_l2,
            "gender_distribution": [{"name": key, "work_count": count,
                                     "share": round(count * 100 / total, 2) if total else 0}
                                    for key, count in gender_counts.items()],
            "platform_distribution": [{"name": PLATFORM_NAMES[code], "work_count": platform_counts[code],
                                       "share": round(platform_counts[code] * 100 / total, 2) if total else 0}
                                      for code in PLATFORM_NAMES],
            "category_l1": distribution(male_rows, "unified_category_l1"),
            "category_l1_sample_count": len(male_rows),
            "category_l1_confirmed_denominator": len(male_rows),
            "category_l1_unclassified_count": status_counts["male"]["unclassified"],
            "category_l2": distribution(female_rows, "unified_category_l2"),
            "category_l2_sample_count": len(female_rows),
            "category_l2_confirmed_denominator": len(female_rows),
            "category_status_counts": status_counts,
            "female_relation": relations,
            "female_relation_sample_count": relation_denom,
            "female_relation_status_counts": relation_status_counts,
            "female_relation_unknown_count": relation_status_counts["unknown"],
            "classification_source_note": "正式题材分布只统计最新 appearances.classification_json 中已确认的映射；不回退到 content_features。关系类型读取最新 female_relation_classifications，未知与未分类分开。"
        }


def genre_performance(platform: str | None = None, gender: str | None = None,
                      category_l1: str | None = None, category_l2: str | None = None,
                      relation_type: str | None = None, **scope: Any) -> dict[str, Any]:
    """Topic reach and rank stats isolated by comparable board snapshot."""
    sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
    with _db() as db:
        works = [dict(row) for row in db.execute(sql, params)]
        buckets: dict[tuple[str, str], dict[str, Any]] = {}
        status_counts: dict[str, dict[str, int]] = {"male_genre": {}, "female_relation": {}, "female_genre": {}}
        for work in works:
            dims=[]
            if work["channel"] == "male": dims.append(("male_genre", work["unified_category_l1"], work["classification_state"]))
            elif work["channel"] == "female":
                if work["relation_type"] and work["relation_status"] in CONFIRMED_STATUSES and work["relation_type"] != "unknown": dims.append(("female_relation",work["relation_type"],"confirmed"))
                dims.append(("female_genre",work["unified_category_l2"],work["classification_state"]))
            for dimension, topic, state in dims:
                if not topic:
                    status_counts[dimension][state]=status_counts[dimension].get(state,0)+1; continue
                entry=buckets.setdefault((dimension,str(topic)),{"dimension":dimension,"topic":str(topic),"ids":set(),"platforms":set(),"ranks":[],"rank_date_unverified_count":0})
                entry["ids"].add((work["platform"],work["platform_work_id"]));entry["platforms"].add(work["platform"])
        selected={(w["platform"],w["work_pk"]):w for w in works}
        if selected:
            marks=",".join("?" for _ in selected); where=[f"r.work_pk IN ({marks})"]; rp=[pk for _,pk in selected]
            for val,col in ((scope.get("board_name"),"board_name"),(scope.get("board_type"),"board_type"),(scope.get("board_period"),"board_period")):
                if val: where.append(f"r.{col}=?");rp.append(val)
            for val,op in ((scope.get("captured_from"),">="),(scope.get("captured_to"),"<=")):
                if val: where.append(f"date(r.captured_at){op}?");rp.append(val)
            ranks=db.execute("SELECT r.work_pk,w.platform,r.board_name,r.board_type,r.board_period,r.captured_at,date(r.captured_at) captured_date,r.rank_position FROM rank_appearances r JOIN works w ON w.work_pk=r.work_pk WHERE "+" AND ".join(where),rp).fetchall()
            for rank in ranks:
                work=selected.get((rank["platform"],rank["work_pk"]))
                if not work: continue
                dims=[]
                if work["channel"]=="male" and work["unified_category_l1"]: dims.append(("male_genre",str(work["unified_category_l1"])))
                elif work["channel"]=="female":
                    if work["relation_type"] and work["relation_status"] in CONFIRMED_STATUSES and work["relation_type"]!="unknown": dims.append(("female_relation",str(work["relation_type"])))
                    if work["unified_category_l2"]: dims.append(("female_genre",str(work["unified_category_l2"])))
                val=rank["rank_position"]; val=int(val) if str(val or "").strip().isdigit() else None
                for key in dims:
                    if key not in buckets: continue
                    if not rank["captured_date"]:
                        buckets[key]["rank_date_unverified_count"] += 1
                        continue
                    buckets[key]["ranks"].append({"platform":rank["platform"],"board_name":rank["board_name"],"board_type":rank["board_type"],"board_period":rank["board_period"],"captured_date":rank["captured_date"],"work_id":work["platform_work_id"],"rank":val})
        result=[]
        for e in buckets.values():
            groups={}
            for r in e["ranks"]:
                key=(r["platform"],r["board_name"],r["board_type"],r["board_period"],r["captured_date"])
                g=groups.setdefault(key,{"platform":key[0],"board_name":key[1],"board_type":key[2],"board_period":key[3],"captured_date":key[4],"ranks":{},"appearance_count":0})
                g["appearance_count"]+=1
                if r["rank"] is not None:g["ranks"][r["work_id"]]=min(r["rank"],g["ranks"].get(r["work_id"],r["rank"]))
            metrics=[]
            for g in groups.values():
                vals=sorted(g.pop("ranks").values()); n=len(vals)
                g.update({"ranked_unique_work_count":n,"average_rank":round(sum(vals)/n,2) if n else None,"median_rank":median(vals) if n else None,"top10_unique_work_count":sum(v<=10 for v in vals),"top20_unique_work_count":sum(v<=20 for v in vals),"top20_share":round(100*sum(v<=20 for v in vals)/n,2) if n else None,"comparable":bool(g["platform"] and g["board_name"] and g["board_type"] and g["captured_date"])})
                metrics.append(g)
            result.append({"dimension":e["dimension"],"topic":e["topic"],"unique_work_count":len(e["ids"]),"platform_count":len(e["platforms"]),"platforms":sorted(e["platforms"]),"rank_appearance_count":len(e["ranks"]),"rank_appearance_valid_date_count":len(e["ranks"]),"rank_appearance_date_unverified_count":e["rank_date_unverified_count"],"rank_groups":metrics})
        result.sort(key=lambda x:(x["dimension"],-x["unique_work_count"],x["topic"]))
        return {"sample_count":len(works),"topics":result,"unclassified_or_pending":status_counts,"metric_policy":"Unique works by platform work ID. Valid-date rank appearances and date-unverified appearances are counted separately; rank statistics use only valid dates and are grouped by platform, board name, type, period, and date."}


def tags(platform: str | None = None, gender: str | None = None, category_l1: str | None = None,
         category_l2: str | None = None, relation_type: str | None = None,
           limit: int = 20, offset: int = 0, q: str | None = None,
           sort: str = "frequency", **scope: Any) -> dict[str, Any]:
    limit = max(1, min(int(limit), 100))
    sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
    with _db() as db:
        works = [dict(row) for row in db.execute(sql, params)]
        tagged = [(row, _analysis_tags(row["platform"], row["original_tags"])) for row in works]
        taggable = [(row, labels) for row, labels in tagged if labels]
        counts: dict[str, set[int]] = {}
        sources: dict[str, dict[str, set[int]]] = {}
        topic_counts: dict[tuple[str, str, str], set[int]] = {}
        topic_denominators: dict[tuple[str, str], set[int]] = {}
        for row, labels in taggable:
            pk = int(row["work_pk"]); channel = row["channel"]
            topic_dimension = "male_genre" if channel == "male" else "female_genre" if channel == "female" else ""
            topic = row["unified_category_l1"] if channel == "male" else row["unified_category_l2"] if channel == "female" else None
            if topic and row["classification_state"] == "confirmed": topic_denominators.setdefault((topic_dimension, str(topic)), set()).add(pk)
            if channel == "female" and row["relation_type"] and row["relation_status"] in CONFIRMED_STATUSES: topic_denominators.setdefault(("female_relation", str(row["relation_type"])), set()).add(pk)
            for label in labels:
                counts.setdefault(label, set()).add(pk); sources.setdefault(label, {}).setdefault(row["platform"], set()).add(pk)
                if topic and row["classification_state"] == "confirmed": topic_counts.setdefault((topic_dimension, str(topic), label), set()).add(pk)
                if channel == "female" and row["relation_type"] and row["relation_status"] in CONFIRMED_STATUSES: topic_counts.setdefault(("female_relation", str(row["relation_type"]), label), set()).add(pk)
        denom = len({int(row["work_pk"]) for row, _ in taggable})
        items = [{"name": name, "platform_code": "all", "platform_name": "全部平台", "platforms": [{"platform": code, "platform_name": PLATFORM_NAMES.get(code, code), "work_count": len(ids)} for code, ids in sorted(sources[name].items())], "appearance_count": len(ids), "work_count": len(ids), "coverage_denominator": denom, "coverage_rate": round(100*len(ids)/denom, 2) if denom else 0} for name, ids in counts.items()]
        if sort == "name":
            items.sort(key=lambda x: (x["name"].casefold(), x["name"]))
        else:
            items.sort(key=lambda x: (-x["work_count"], x["name"]))
        if q:
            items = [item for item in items if q.casefold() in item["name"].casefold()]
        total_tag_count = len(items)
        platform_tag_counts = {code: sum(code in sources[name] for name in sources) for code in sorted({code for by_platform in sources.values() for code in by_platform})}
        page_items = items[max(0, int(offset)):max(0, int(offset)) + limit]
        topic_items=[]
        for (dim, topic, name), ids in topic_counts.items():
            d=len(topic_denominators.get((dim, topic), set()))
            topic_items.append({"dimension":dim,"topic":topic,"name":name,"work_count":len(ids),"coverage_denominator":d,"coverage_rate":round(100*len(ids)/d,2) if d else 0})
        topic_items.sort(key=lambda x:(-x["work_count"],x["dimension"],x["topic"],x["name"]))
        return {"sample_count":len(works),"tagged_work_count":denom,"tag_missing_work_count":len(works)-denom,"tag_coverage_denominator":denom,"tag_count":total_tag_count,"platform_tag_counts":platform_tag_counts,"offset":max(0,int(offset)),"limit":limit,"tag_kind":"\u5e73\u53f0\u539f\u59cb\u6807\u7b7e\uff08\u540c\u540d\u5408\u5e76\uff0c\u6309\u4f5c\u54c1\u53bb\u91cd\uff09","filters":{"platform":platform,"gender":gender,"category_l1":category_l1,"category_l2":category_l2,"relation_type":relation_type,"q":q,"sort":sort,**scope},"items":page_items,"topic_tag_items":topic_items[:max(limit,100)],"count_note":"\u7cbe\u786e\u5e73\u53f0\u8fd0\u8425\u6807\u7b7e\u5df2\u5728\u7edf\u8ba1\u6e90\u5934\u8fc7\u6ee4\uff1b\u540c\u540d\u6807\u7b7e\u8de8\u5e73\u53f0\u5408\u5e76\uff0c\u6309\u5168\u5c40 work_pk \u53bb\u91cd\u3002\u8986\u76d6\u7387\u5206\u6bcd\u4e3a\u7b5b\u9009\u8303\u56f4\u5185\u81f3\u5c11\u542b\u4e00\u4e2a\u6709\u6548\u6807\u7b7e\u7684\u552f\u4e00\u4f5c\u54c1\u6570\u3002"}


def tag_combinations(platform: str | None = None, gender: str | None = None,
                     category_l1: str | None = None, category_l2: str | None = None,
                     relation_type: str | None = None, limit: int = 20, **scope: Any) -> dict[str, Any]:
    sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
    with _db() as db:
        works=[dict(row) for row in db.execute(sql,params)]
        taggable=[(row,sorted(_analysis_tags(row["platform"],row["original_tags"]))) for row in works]
        taggable=[x for x in taggable if x[1]]; counts={}; reps={}
        for row,labels in taggable:
            pk=int(row["work_pk"]); channel=row["channel"]
            for i,left in enumerate(labels):
                for right in labels[i+1:]:
                    key=(left,right);counts.setdefault(key,set()).add(pk)
                    reps.setdefault(key,[]).append({"work_pk":pk,"platform":row["platform"],"platform_work_id":row["platform_work_id"],"title":row["title"],"author":row["author"],"description":row["description"],"original_tags":row["original_tags"],"channel":channel})
        denom=len({int(row["work_pk"]) for row,_ in taggable});items=[]
        for (left,right),ids in counts.items():
            members=reps[(left,right)]
            items.append({"left":left,"right":right,"work_count":len(ids),"coverage_denominator":denom,"coverage_rate":round(100*len(ids)/denom,2) if denom else 0,"platforms":sorted({m["platform"] for m in members}),"representative_works":members[:5]})
        items.sort(key=lambda x:(-x["work_count"],x["left"],x["right"]))
        return {"sample_count":len(works),"tagged_work_count":denom,"tag_coverage_denominator":denom,"items":items[:max(1,min(int(limit),100))],"filters":{"platform":platform,"gender":gender,"category_l1":category_l1,"category_l2":category_l2,"relation_type":relation_type,**scope},"count_note":"\u7ec4\u5408\u6309\u552f\u4e00 work_pk \u53bb\u91cd\uff1b\u8fd0\u8425\u6807\u7b7e\u5728\u914d\u5bf9\u524d\u8fc7\u6ee4\uff1b\u8de8\u5e73\u53f0\u540c\u540d\u6807\u7b7e\u5408\u5e76\u3002\u5171\u73b0\u4e0d\u8868\u793a\u56e0\u679c\u6216\u8bfb\u8005\u504f\u597d\u3002"}


def tag_trends(platform: str | None = None, gender: str | None = None, category_l1: str | None = None,
               category_l2: str | None = None, relation_type: str | None = None, limit: int = 20, **scope: Any) -> dict[str, Any]:
    """Return current raw-tag coverage and explicitly report absent historical tag snapshots."""
    current=tags(platform,gender,category_l1,category_l2,relation_type,limit,**scope)
    with _db() as db:
        dates=[r[0] for r in db.execute("SELECT DISTINCT date(captured_at) FROM rank_appearances WHERE date(captured_at) IS NOT NULL ORDER BY date(captured_at)")]
    return {"available":False,"comparable_snapshot_count":0,"observed_rank_snapshot_date_count":len(dates),"observed_rank_snapshot_dates":dates,"current_tagged_work_count":current["tagged_work_count"],"current_items":current["items"],"note":"\u6570\u636e\u5e93\u5b58\u6709\u699c\u5355\u5386\u53f2\u65e5\u671f\uff0c\u4f46 works.original_tags \u662f\u4f5c\u54c1\u5f53\u524d\u6807\u7b7e\u5b57\u6bb5\uff0c\u5e76\u65e0\u6309\u65e5\u5f52\u6863\u7684\u6807\u7b7e\u5feb\u7167\uff1b\u56e0\u6b64\u4e0d\u80fd\u56de\u586b\u5230\u5386\u53f2\u65e5\u671f\u751f\u6210\u8d8b\u52bf\u66f2\u7ebf\u3002\u4ee5\u4e0b\u4ec5\u4e3a\u5f53\u524d\u6807\u7b7e\u8986\u76d6\u60c5\u51b5\u3002"}

def popular(platform: str | None = None, gender: str | None = None,
            category_l1: str | None = None, category_l2: str | None = None,
            relation_type: str | None = None, limit: int = 50, **scope: Any) -> dict[str, Any]:
    sql,params=_filtered_works_sql(platform,gender,category_l1,category_l2,relation_type,**scope)
    with _db() as db:
        works=db.execute(sql,params).fetchall();by_pk={int(row["work_pk"]):dict(row) for row in works}
        if not by_pk:return {"sample_count":0,"items":[],"ai_features_available":False,"note":"\u5f53\u524d\u7b5b\u9009\u4e0b\u6ca1\u6709\u4f5c\u54c1\u6837\u672c\u3002"}
        pks=list(by_pk);marks=",".join("?" for _ in pks)
        rank_where=[f"r.work_pk IN ({marks}) AND r.rank_position IS NOT NULL AND date(r.captured_at) IS NOT NULL"];rank_params=list(pks)
        for val,col in ((scope.get("board_name"),"board_name"),(scope.get("board_type"),"board_type"),(scope.get("board_period"),"board_period")):
            if val:rank_where.append(f"r.{col}=?");rank_params.append(val)
        for val,op in ((scope.get("captured_from"),">="),(scope.get("captured_to"),"<=")):
            if val:rank_where.append(f"date(r.captured_at){op}?");rank_params.append(val)
        ranks=db.execute("SELECT r.work_pk,r.board_name,r.board_type,r.board_period,r.rank_position,r.captured_at FROM rank_appearances r WHERE "+" AND ".join(rank_where)+" ORDER BY CAST(r.rank_position AS INTEGER),date(r.captured_at) DESC,r.rank_appearance_id DESC",rank_params).fetchall()
        relation_rows=db.execute("""SELECT platform,platform_work_id,relation_type FROM (
            SELECT platform,platform_work_id,relation_type,ROW_NUMBER() OVER(PARTITION BY platform,platform_work_id ORDER BY classified_at DESC,classification_id DESC) rn
            FROM female_relation_classifications) WHERE rn=1""").fetchall()
        relation_by_identity={(row["platform"],row["platform_work_id"]):row["relation_type"] for row in relation_rows}
        seen=set();items=[]
        for rank in ranks:
            pk=int(rank["work_pk"])
            if pk in seen:continue
            seen.add(pk);work=by_pk[pk]
            identity=(work["platform"],work["platform_work_id"])
            items.append({"platform":work["platform"],"title":work["title"],"author":work["author"],
                "male_genre":work["unified_category_l1"] if work["gender"]=="男频" else None,
                "female_relation":relation_by_identity.get(identity) if work["gender"]=="女频" or identity in relation_by_identity else None,
                "female_genre":work["unified_category_l2"] if work["gender"]=="女频" or identity in relation_by_identity else None,
                "original_tags":work["original_tags"],"description":work["description"],"board_name":rank["board_name"],"board_type":rank["board_type"],"rank_position":rank["rank_position"],"captured_at":rank["captured_at"]})
            if len(items)>=max(1,min(int(limit),100)):break
        return {"sample_count":len(works),"ranked_work_count":len(seen),"items":items,"ai_features_available":False,
                "note":"\u5c55\u793a\u5df2\u6709\u699c\u5355\u4e0e\u4f5c\u54c1\u539f\u59cb\u5b57\u6bb5\u3002\u89d2\u8272\u8bbe\u5b9a\u3001\u6838\u5fc3\u51b2\u7a81\u548c\u60c5\u7eea\u5356\u70b9\u5c1a\u65e0\u5df2\u9a8c\u8bc1\u7684 AI \u7279\u5f81\u6570\u636e\uff0c\u4e0d\u4f1a\u81ea\u52a8\u63a8\u65ad\u3002"}


def representative_works(dimension=None,topic=None,tag=None,tag_a=None,tag_b=None,page=1,page_size=20,platform=None,gender=None,category_l1=None,category_l2=None,relation_type=None,**scope):
    page=max(1,int(page));page_size=max(1,min(int(page_size),100))
    sql,params=_filtered_works_sql(platform,gender,category_l1,category_l2,relation_type,**scope)
    with _db() as db:
        works=[dict(x) for x in db.execute(sql,params)]; selected=[]
        for w in works:
            ch=w["channel"]
            if dimension=="male_genre" and not (ch=="male" and topic==w["unified_category_l1"]):continue
            if dimension=="female_genre" and not (ch=="female" and topic==w["unified_category_l2"]):continue
            if dimension=="female_relation" and not (ch=="female" and topic==w["relation_type"] and w["relation_status"] in CONFIRMED_STATUSES):continue
            labels=set(_original_tags(w["original_tags"]))
            if tag and tag not in labels:continue
            if tag_a and tag_a not in labels:continue
            if tag_b and tag_b not in labels:continue
            selected.append(w)
        selected.sort(key=lambda w:(w["platform"],w["title"] or "",w["platform_work_id"]))
        total=len(selected);page_rows=selected[(page-1)*page_size:page*page_size];pks=[w["work_pk"] for w in page_rows];ranks_by_pk={pk:[] for pk in pks}
        if pks:
            marks=",".join("?" for _ in pks);where=[f"work_pk IN ({marks})"];rp=list(pks)
            for val,col in ((scope.get("board_name"),"board_name"),(scope.get("board_type"),"board_type"),(scope.get("board_period"),"board_period")):
                if val:where.append(f"{col}=?");rp.append(val)
            for val,op in ((scope.get("captured_from"),">="),(scope.get("captured_to"),"<=")):
                if val:where.append(f"date(captured_at){op}?");rp.append(val)
            for r in db.execute("SELECT work_pk,board_name,board_type,board_period,rank_position,captured_at,date(captured_at) capture_date FROM rank_appearances WHERE "+" AND ".join(where)+" ORDER BY date(captured_at) DESC,rank_appearance_id DESC",rp):
                target="rank_appearances" if r["capture_date"] else "unverified_rank_appearances"
                ranks_by_pk[r["work_pk"]].append((target,{"board_name":r["board_name"],"board_type":r["board_type"],"board_period":r["board_period"],"rank_position":r["rank_position"],"captured_at":r["captured_at"]}))
        items=[]
        for w in page_rows:
            records=ranks_by_pk[w["work_pk"]]
            items.append({"work_pk":w["work_pk"],"platform":w["platform"],"platform_work_id":w["platform_work_id"],"title":w["title"],"author":w["author"],"channel":w["channel"],"dimension":dimension,"topic":topic,"original_category":w["original_category"],"male_genre":w["unified_category_l1"],"female_relation":w["relation_type"],"female_genre":w["unified_category_l2"],"original_tags":w["original_tags"],"description":w["description"],"rank_appearances":[v for k,v in records if k=="rank_appearances"],"unverified_rank_appearances":[v for k,v in records if k=="unverified_rank_appearances"]})
        return {"total":total,"page":page,"page_size":page_size,"page_count":(total+page_size-1)//page_size,"items":items,"filters":{"dimension":dimension,"topic":topic,"tag":tag,"tag_a":tag_a,"tag_b":tag_b,**scope},"work_unit":"distinct work by platform and platform_work_id"}


def compare_platforms(gender: str | None = None, category_l1: str | None = None,
                      category_l2: str | None = None, relation_type: str | None = None, **scope: Any) -> dict[str, Any]:
    codes=list(PLATFORM_NAMES)
    platforms=[]
    for code in codes:
        genre=genres(platform=code,gender=gender,category_l1=category_l1,category_l2=category_l2,relation_type=relation_type,**scope)
        male_view=genres(platform=code,gender="\u7537\u9891",category_l1=category_l1 if gender=="\u7537\u9891" else None,**scope)
        female_view=genres(platform=code,gender="\u5973\u9891",category_l2=category_l2 if gender=="\u5973\u9891" else None,relation_type=relation_type,**scope)
        male_tags=tags(platform=code,gender="\u7537\u9891",category_l1=category_l1 if gender=="\u7537\u9891" else None,limit=12,**scope)
        female_tags=tags(platform=code,gender="\u5973\u9891",category_l2=category_l2 if gender=="\u5973\u9891" else None,relation_type=relation_type,limit=12,**scope)
        tag_data=tags(platform=code,gender=gender,category_l1=category_l1,category_l2=category_l2,relation_type=relation_type,limit=12,**scope)
        work_sql,work_params=_filtered_works_sql(code,gender,category_l1,category_l2,relation_type,**scope)
        with _db() as db:
            work_pks=[int(row["work_pk"]) for row in db.execute(work_sql,work_params)]
            if work_pks:
                marks=",".join("?" for _ in work_pks)
                rank_where=[f"work_pk IN ({marks})"];rank_params=list(work_pks)
                for val,col in ((scope.get("board_name"),"board_name"),(scope.get("board_type"),"board_type"),(scope.get("board_period"),"board_period")):
                    if val:rank_where.append(f"{col}=?");rank_params.append(val)
                for val,op in ((scope.get("captured_from"),">="),(scope.get("captured_to"),"<=")):
                    if val:rank_where.append(f"date(captured_at){op}?");rank_params.append(val)
                unverified_where=rank_where+["date(captured_at) IS NULL"]
                rank_unverified_count=_count(db,"SELECT count(*) FROM rank_appearances JOIN works USING(work_pk) WHERE "+" AND ".join(unverified_where),tuple(rank_params))
                rank_valid_count=_count(db,"SELECT count(*) FROM rank_appearances JOIN works USING(work_pk) WHERE "+" AND ".join(rank_where+["date(captured_at) IS NOT NULL"]),tuple(rank_params))
                rank_rows=db.execute("SELECT board_name,board_type,board_period,date(captured_at) day,platform_work_id,rank_position FROM rank_appearances JOIN works USING(work_pk) WHERE "+" AND ".join(rank_where+["date(captured_at) IS NOT NULL","rank_position IS NOT NULL"]),rank_params).fetchall()
                groups={}
                for rr in rank_rows:
                    try: rank_value=int(rr["rank_position"])
                    except (TypeError,ValueError): continue
                    group_key=(rr["board_name"],rr["board_type"],rr["board_period"] or "",rr["day"])
                    groups.setdefault(group_key,{})[rr["platform_work_id"]]=min(rank_value,groups.get(group_key,{}).get(rr["platform_work_id"],rank_value))
                rank_groups=[]
                for key,unique_ranks in groups.items():
                    vals=sorted(unique_ranks.values()); n=len(vals)
                    rank_groups.append({"board_name":key[0],"board_type":key[1],"board_period":key[2],"captured_date":key[3],"ranked_unique_work_count":n,"average_rank":round(sum(vals)/n,2) if n else None,"median_rank":median(vals) if vals else None,"top10_unique_work_count":sum(x<=10 for x in vals),"top20_unique_work_count":sum(x<=20 for x in vals)})
            else:rank_groups=[];rank_unverified_count=0;rank_valid_count=0
        platforms.append({"platform":code,"platform_name":PLATFORM_NAMES[code],"sample_count":genre["sample_count"],
            "male_sample_count":male_view["sample_count"],"female_sample_count":female_view["sample_count"],
            "male_genres":male_view["category_l1"],"female_relations":female_view["female_relation"],"female_genres":female_view["category_l2"],
            "male_tags":male_tags["items"],"female_tags":female_tags["items"],
            "category_l1":genre["category_l1"],"category_l2":genre["category_l2"],"tags":tag_data["items"],
            "rank_record_count":len(rank_rows) if work_pks else 0,
            "rank_appearance_valid_date_count":rank_valid_count if work_pks else 0,
            "rank_appearance_date_unverified_count":rank_unverified_count,"median_rank":None,
            "rank_groups":rank_groups,"rank_bands":[]})
    return {"platforms":platforms,"metric_policy":"\u4e0d\u5408\u5e76\u4e0d\u540c\u5e73\u53f0\u7684\u4e13\u6709\u6307\u6807\uff1b\u699c\u5355\u6392\u540d\u548c\u9898\u6750\u6807\u7b7e\u5355\u72ec\u5bf9\u6bd4\u3002"}


def trends(platform: str | None = None, gender: str | None = None,
           category_l1: str | None = None, category_l2: str | None = None,
           relation_type: str | None = None, **scope: Any) -> dict[str, Any]:
    """Compare only the latest two snapshots for each identical board definition and channel."""
    sql, params = _filtered_works_sql(platform, gender, category_l1, category_l2, relation_type, **scope)
    with _db() as db:
        works = [dict(row) for row in db.execute(sql, params)]
        by_pk = {int(w["work_pk"]): w for w in works}
        if not by_pk:
            return {"available": False, "analysis_kind": "snapshot_comparison", "groups": [], "note": "No works in the selected scope."}
        marks = ",".join("?" for _ in by_pk)
        where = [f"r.work_pk IN ({marks})"]
        rp: list[Any] = list(by_pk)
        for val, col in ((scope.get("board_name"), "board_name"), (scope.get("board_type"), "board_type"), (scope.get("board_period"), "board_period")):
            if val: where.append(f"r.{col}=?"); rp.append(val)
        for val, op in ((scope.get("captured_from"), ">="), (scope.get("captured_to"), "<=")):
            if val: where.append(f"date(r.captured_at){op}?"); rp.append(val)
        rows = db.execute("SELECT r.rank_appearance_id,r.work_pk,r.board_name,r.board_type,r.board_period,r.rank_position,date(r.captured_at) day,w.platform,w.platform_work_id FROM rank_appearances r JOIN works w ON w.work_pk=r.work_pk WHERE " + " AND ".join(where) + " AND date(r.captured_at) IS NOT NULL ORDER BY r.rank_appearance_id", rp).fetchall()
        series: dict[tuple[Any,...], dict[str,dict[str,dict[str,Any]]]] = {}
        for r in rows:
            work=by_pk.get(int(r["work_pk"]));
            if not work: continue
            channel=work["channel"]
            if gender == "男频" and channel != "male": continue
            if gender == "女频" and channel != "female": continue
            if gender == "unknown" and channel != "unknown": continue
            key=(r["platform"],r["board_name"],r["board_type"],r["board_period"] or "",channel)
            day=r["day"]; identity=r["platform_work_id"]
            snap=series.setdefault(key,{}).setdefault(day,{})
            rank=r["rank_position"]
            try: rank=int(rank)
            except (TypeError,ValueError): rank=None
            item={"platform":r["platform"],"work_id":identity,"title":work["title"],"rank":rank,"male_genre":work["unified_category_l1"] if channel=="male" else None,"female_genre":work["unified_category_l2"] if channel=="female" else None,"original_tags":work["original_tags"]}
            if identity not in snap or (rank is not None and (snap[identity]["rank"] is None or rank<snap[identity]["rank"])): snap[identity]=item
        groups=[]
        for key, snapshots in series.items():
            dates=sorted(snapshots)
            if len(dates)<2: continue
            older,newer=dates[-2],dates[-1]; old=snapshots[older]; new=snapshots[newer]
            old_ids,new_ids=set(old),set(new); shared=old_ids&new_ids
            changed=[{"title":new[i]["title"],"work_id":i,"previous_rank":old[i]["rank"],"rank":new[i]["rank"],"rank_change":old[i]["rank"]-new[i]["rank"] if old[i]["rank"] is not None and new[i]["rank"] is not None else None} for i in shared if old[i]["rank"]!=new[i]["rank"]]
            groups.append({"platform":key[0],"board_name":key[1],"board_type":key[2],"board_period":key[3],"channel":key[4],"dates":[older,newer],"previous_record_count":len(old),"current_record_count":len(new),"new_to_board":len(new_ids-old_ids),"left_board":len(old_ids-new_ids),"persistent":len(shared),"rank_change_count":len(changed),"new_items":[new[i] for i in sorted(new_ids-old_ids)[:10]],"left_items":[old[i] for i in sorted(old_ids-new_ids)[:10]],"rank_changes":sorted(changed,key=lambda x:(-(abs(x["rank_change"]) if x["rank_change"] is not None else 0),x["title"] or ""))[:10]})
        groups.sort(key=lambda x:(x["platform"],x["board_name"] or "",x["channel"]))
        return {"available":bool(groups),"analysis_kind":"snapshot_comparison","sample_count":len(works),"groups":groups,"note":"Each comparison uses the latest two dates for the same platform, board name, board type, period, and channel. New-to-board does not mean a new work; leaving a board does not mean popularity ended. With two snapshots this is a snapshot comparison, not a long-term trend." if groups else "No board has two comparable dated snapshots in the selected scope."}

