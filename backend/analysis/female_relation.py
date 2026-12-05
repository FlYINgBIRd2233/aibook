"""Female relationship type classification with conservative evidence handling.

This module is independent of the formal L1/L2 classifier. It never writes to
source fields or invokes an AI provider implicitly.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable
from novelscope_paths import PROJECT_ROOT

PROMPT_VERSION = "female-relation-1.0.0"
# Deterministic mapping version is tracked independently from the AI prompt.
RULE_VERSION = "female-relation-rules-1.0.0"
CLASSIFICATION_DICTIONARY_VERSION = "1.0.1"
SOURCE = "description_ai"
RELATIONS = {"言情": "romance", "纯爱": "danmei", "百合": "baihe", "无CP": "no_cp"}
JINJIANG_CATEGORY_RELATIONS = {
    "言情": "romance", "古代言情": "romance", "现代言情": "romance", "古代穿越": "romance",
    "幻想": "romance", "现言": "romance", "奇幻言情": "romance", "衍生言情": "romance",
    "二次元言情": "romance", "现代都市纯爱": "danmei", "现代幻想纯爱": "danmei",
    "古代纯爱": "danmei", "衍生纯爱": "danmei", "未来幻想纯爱": "danmei",
    "百合": "baihe", "无CP": "no_cp", "衍生无CP": "no_cp",
}
FANQIE_ROMANCE_TAGS = {"言情", "现代言情", "幻想言情"}
TAG_RELATIONS = {
    "fanqie": {**{tag: "romance" for tag in FANQIE_ROMANCE_TAGS}, "纯爱": "danmei", "百合": "baihe", "无CP": "no_cp"},
    "jjwxc": {**RELATIONS}, "qimao": {**RELATIONS}, "qidian": {**RELATIONS},
}
CATEGORY_SEPARATORS = re.compile(r"[-－—–/＞>：:|,，、·;；()（）\[\]【】\s]+")
DB_PATH = Path(os.environ.get("NOVELSCOPE_CLASSIFICATION_DB", PROJECT_ROOT / "data" / "classification.sqlite3")).resolve()

PROMPT = """你是女频作品关系类型审阅器。仅根据简介、原始分类和原始标签分析作品关系类型，不得仅根据人物性别、主角身份、故事题材或简介没有提及爱情推断关系类型。只有明确证据支持不存在CP时才可判断 no_cp；简介未提感情线应判断 unknown。多种关系并存且无法确定主要关系时判断 unknown。返回 JSON：relation_type（romance/danmei/baihe/no_cp/unknown）、confidence（0-1）、evidence（原文证据数组）、reasoning、status（confirmed/uncertain）。分析角色性别、人物关系、明确爱情、CP对象、感情线重要性、无CP设定与证据充分性。\n简介：{description}\n原始分类：{category}\n原始标签：{tags}"""


def connect(path: Path | str = DB_PATH) -> sqlite3.Connection:
    """Open the database without creating or changing its schema."""
    db = sqlite3.connect(str(path))
    db.row_factory = sqlite3.Row
    return db


def initialize_schema(path: Path | str = DB_PATH) -> None:
    """Create the result cache schema explicitly for setup and write flows."""
    db = connect(path)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS female_relation_results (
            result_id INTEGER PRIMARY KEY, work_id TEXT NOT NULL, platform TEXT NOT NULL,
            relation_type TEXT NOT NULL, status TEXT NOT NULL, evidence_sources TEXT NOT NULL,
            original_category TEXT, original_tags TEXT, description_hash TEXT NOT NULL,
            model_name TEXT NOT NULL, prompt_version TEXT NOT NULL, confidence REAL,
            evidence TEXT NOT NULL, reasoning TEXT NOT NULL, source TEXT NOT NULL,
            tokens_used INTEGER, called_at TEXT NOT NULL)""")
        db.execute("CREATE INDEX IF NOT EXISTS ix_frr_cache ON female_relation_results(platform,work_id,description_hash,prompt_version,result_id)")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def description_hash(description: str) -> str:
    return hashlib.sha256((description or "").encode("utf-8")).hexdigest()


def _category_relation_hits(category: str, platform: str | None) -> set[str]:
    cat = (category or "").strip()
    if not cat or platform != "jjwxc":
        return set()
    # Match complete category nodes only. Prefixes and sibling hierarchy nodes
    # are harmless; substrings inside an unlisted category never count.
    nodes = {node.strip() for node in CATEGORY_SEPARATORS.split(cat) if node.strip()}
    return {JINJIANG_CATEGORY_RELATIONS[node] for node in nodes if node in JINJIANG_CATEGORY_RELATIONS}


def _tag_tokens(tags: str | list[str]) -> list[str]:
    if isinstance(tags, list):
        return [str(tag).strip() for tag in tags if str(tag).strip()]
    return [tag.strip() for tag in re.split(r"[,，、;；|｜\s\n]+", tags or "") if tag.strip()]


def _tag_relation_hits(tags: str | list[str], platform: str | None) -> set[str]:
    aliases = TAG_RELATIONS.get(platform or "", {**RELATIONS})
    return {aliases[tag] for tag in _tag_tokens(tags) if tag in aliases}


def deterministic(category: str = "", tags: str | list[str] = "", platform: str | None = None) -> dict[str, Any]:
    """Classify only explicit category hierarchy nodes or exact relation tags."""
    category_hits = _category_relation_hits(category, platform)
    tag_hits = _tag_relation_hits(tags, platform)
    aliases = TAG_RELATIONS.get(platform or "", {**RELATIONS})
    matched_tags = [tag for tag in _tag_tokens(tags) if tag in aliases]
    evidence = ([category] if category_hits else []) + matched_tags
    all_hits = category_hits | tag_hits
    if len(all_hits) > 1:
        order = ["tags", "original_category"] if platform == "fanqie" else ["original_category", "tags"]
        return {"relation_type": "unknown", "status": "uncertain", "reason": "关系类型证据冲突", "evidence_sources": [source for source in order if (source == "original_category" and category_hits) or (source == "tags" and tag_hits)], "evidence": evidence}
    if len(all_hits) == 1:
        rel = next(iter(all_hits))
        order = ["tags", "original_category"] if platform == "fanqie" else ["original_category", "tags"]
        return {"relation_type": rel, "status": "confirmed", "confidence": 1.0,
                "reason": "原始分类或标签明确命中正式关系类型", "evidence_sources": [source for source in order if (source == "original_category" and category_hits) or (source == "tags" and tag_hits)], "evidence": evidence}
    return {"relation_type": "unknown", "status": "uncertain", "reason": "缺少明确关系类型证据", "evidence_sources": [], "evidence": []}


def summarize_relation_types(relation_types: list[str], *, unknown_as_no_cp_display: bool = False) -> dict[str, Any]:
    """Aggregate display counts without changing any item's true relation type."""
    counts = {relation: 0 for relation in (*RELATIONS.values(), "unknown")}
    for relation in relation_types:
        if relation in counts:
            counts[relation] += 1
    display_counts = dict(counts)
    if unknown_as_no_cp_display:
        display_counts["no_cp"] += display_counts["unknown"]
        display_counts["unknown"] = 0
    return {"true_relation_counts": counts, "display_counts": display_counts,
            "unknown_as_no_cp_display": unknown_as_no_cp_display}


def _validated_ai(result: dict[str, Any], model_name: str) -> dict[str, Any]:
    relation = result.get("relation_type", "unknown")
    if relation not in {"romance", "danmei", "baihe", "no_cp", "unknown"}:
        relation = "unknown"
    confidence = result.get("confidence", 0)
    try:
        confidence = max(0.0, min(1.0, float(confidence)))
    except (TypeError, ValueError):
        confidence = 0.0
    if confidence < 0.60:
        relation = "unknown"
    status = "confirmed" if confidence >= 0.85 and relation != "unknown" and result.get("status") == "confirmed" else "uncertain"
    return {"relation_type": relation, "confidence": confidence,
            "evidence": result.get("evidence", []), "reasoning": str(result.get("reasoning", "")),
            "status": status, "source": SOURCE, "model_name": model_name,
            "prompt_version": PROMPT_VERSION, "tokens_used": result.get("tokens_used")}


def classify(*, work_id: str, platform: str, category: str = "", tags: str | list[str] = "",
             description: str = "", ai: Callable[..., dict[str, Any]] | None = None,
             model_name: str = "not_configured", db_path: Path | str = DB_PATH) -> dict[str, Any]:
    det = deterministic(category, tags, platform)
    if platform == "jjwxc":
        return {**det, "source": "deterministic", "model_name": "none",
                "prompt_version": PROMPT_VERSION, "confidence": det.get("confidence"),
                "reasoning": det.get("reason", ""), "cached": False}
    digest = description_hash(description)
    initialize_schema(db_path)
    db = connect(db_path)
    try:
        if det["relation_type"] and det["status"] == "confirmed":
            result = {**det, "source": "deterministic", "model_name": "none", "prompt_version": PROMPT_VERSION,
                      "confidence": det.get("confidence"), "evidence": det.get("evidence", []), "reasoning": det["reason"]}
        else:
            cache = db.execute("SELECT * FROM female_relation_results WHERE platform=? AND work_id=? AND description_hash=? AND prompt_version=? ORDER BY result_id DESC LIMIT 1",
                               (platform, str(work_id), digest, PROMPT_VERSION)).fetchone()
            if cache:
                return {**dict(cache), "cached": True}
            if ai is None and description.strip():
                return {"relation_type": "unknown", "confidence": 0.0, "evidence": [],
                        "reasoning": "AI provider 未配置", "status": "uncertain",
                        "source": "description_ai", "model_name": model_name,
                        "prompt_version": PROMPT_VERSION, "cached": False}
            if not description.strip():
                result = {"relation_type": "unknown", "confidence": 0.0, "evidence": [],
                          "reasoning": "简介缺失或 AI 未配置，证据不足", "status": "uncertain",
                          "source": "description_ai", "model_name": model_name, "prompt_version": PROMPT_VERSION}
            else:
                raw = ai(prompt=PROMPT.format(description=description, category=category, tags=tags), description=description,
                         category=category, tags=tags, prompt_version=PROMPT_VERSION)
                result = _validated_ai(raw, model_name)
        sources = list(det.get("evidence_sources", []))
        if result.get("source") == SOURCE and description.strip():
            sources.append("description")
        db.execute("""INSERT INTO female_relation_results(work_id,platform,relation_type,status,evidence_sources,original_category,original_tags,description_hash,model_name,prompt_version,confidence,evidence,reasoning,source,tokens_used,called_at)
                      VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                   (str(work_id), platform, result["relation_type"], result["status"], json.dumps(sources, ensure_ascii=False), category,
                    json.dumps(tags, ensure_ascii=False) if isinstance(tags, list) else tags, digest, result["model_name"], result["prompt_version"],
                    result.get("confidence"), json.dumps(result.get("evidence", []), ensure_ascii=False), result.get("reasoning", ""), result["source"],
                    result.get("tokens_used"), datetime.now(timezone.utc).isoformat()))
        db.commit()
        return {**result, "cached": False}
    finally:
        db.close()


def query_results(*, limit: int = 100, offset: int = 0, db_path: Path | str = DB_PATH) -> list[dict[str, Any]]:
    db = connect(db_path)
    try:
        db.execute("PRAGMA query_only=ON")
        return [dict(row) for row in db.execute("SELECT * FROM female_relation_results ORDER BY result_id DESC LIMIT ? OFFSET ?", (limit, offset))]
    finally:
        db.close()


def relation_summary(*, unknown_as_no_cp_display: bool = False, db_path: Path | str = DB_PATH) -> dict[str, Any]:
    db = connect(db_path)
    try:
        db.execute("PRAGMA query_only=ON")
        rows = db.execute("""SELECT r.relation_type FROM female_relation_results r
            JOIN (SELECT platform,work_id,MAX(result_id) AS result_id
                  FROM female_relation_results GROUP BY platform,work_id) latest
              ON latest.result_id=r.result_id""").fetchall()
        return summarize_relation_types([row["relation_type"] for row in rows],
                                        unknown_as_no_cp_display=unknown_as_no_cp_display)
    finally:
        db.close()
