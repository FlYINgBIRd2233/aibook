"""Word-anchored feature taxonomy helpers for offline audit and preview runs.

This module never writes to the production database. AI outputs are candidate
matching expressions attached to existing Word concepts, never new concepts.
"""
from __future__ import annotations

import json
import hashlib
import re
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

DIMENSIONS = {
    "主角人设": "protagonist",
    "人物关系": "relationship",
    "核心设定": "setting",
    "剧情模式": "plot_pattern",
    "核心冲突": "conflict",
    "情绪卖点": "emotional_appeal",
    "开篇吸引点": "opening_hook",
}

EXPANSION_SYSTEM_PROMPT = """你是网络文学内容概念的匹配词扩展助手。Word 标准概念表是唯一分类依据。
只为输入中已经存在的 standard_concept_id 扩展表达，绝不新增、改名、合并或改维度。
输出严格 JSON：{"items":[{"standard_concept_id":"...","keywords":[{"keyword":"...","keyword_type":"synonym|variant|contextual","matching_rule":"...","exclusion_rule":"...","confidence":"high|medium|low"}]}]}。
每个标准概念最多输出3个不重复表达。只输出与概念定义相符且能帮助从作品简介定位该概念的表达。易混淆表达放入 exclusion_rule；无法确定时返回空 keywords。
不得把普通高频词、运营状态、宣传语或作者 PS 当作内容特征。每个 keyword 必须逐项绑定输入中的一个标准 ID。"""


def _norm(value: str) -> str:
    return re.sub(r"[\s·/／、，,；;：:（）()【】\[\]—_-]+", "", str(value or "")).casefold()


def make_batches(concepts: Iterable[dict[str, Any]], max_concepts: int = 24) -> list[list[dict[str, Any]]]:
    """Group concepts by dimension, then chunk without mixing dimensions."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for concept in concepts:
        grouped[str(concept.get("dimension", "unknown"))].append(dict(concept))
    return [items[i:i + max_concepts] for dim in sorted(grouped) for items in [grouped[dim]]
            for i in range(0, len(items), max_concepts)]


def build_expansion_messages(concepts: list[dict[str, Any]]) -> list[dict[str, str]]:
    allowed = [{k: c.get(k, "") for k in (
        "standard_concept_id", "standard_concept_name", "dimension", "definition",
        "source_expressions", "applicability", "exclusion_rule")}
        for c in concepts]
    user = "仅依据以下 Word 标准概念扩展匹配词。不得输出列表之外的 standard_concept_id。\n" + json.dumps(
        {"allowed_concepts": allowed}, ensure_ascii=False, separators=(",", ":"))
    return [{"role": "system", "content": EXPANSION_SYSTEM_PROMPT}, {"role": "user", "content": user}]


def validate_expansion(payload: Any, allowed_concepts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Strictly validate a model response, preserving only known concepts."""
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict) or set(payload) != {"items"} or not isinstance(payload["items"], list):
        raise ValueError("response must be a JSON object with only an items array")
    allowed = {str(c["standard_concept_id"]): c for c in allowed_concepts}
    seen_ids: set[str] = set()
    result: list[dict[str, Any]] = []
    seen_terms: set[tuple[str, str]] = set()
    for item in payload["items"]:
        if not isinstance(item, dict) or set(item) != {"standard_concept_id", "keywords"}:
            raise ValueError("each item must contain only standard_concept_id and keywords")
        cid = str(item["standard_concept_id"])
        if cid not in allowed or cid in seen_ids or not isinstance(item["keywords"], list):
            raise ValueError("unknown or duplicate standard concept ID, or invalid keywords")
        seen_ids.add(cid)
        concept = allowed[cid]
        if len(item["keywords"]) > 3:
            raise ValueError("at most three keywords are allowed for each standard concept")
        source_terms = [concept.get("standard_concept_name", ""), *re.split(r"[、，,；;/|\s]+", str(concept.get("source_expressions", "")))]
        existing_terms = {_norm(x) for x in source_terms if _norm(x)}
        for kw in item["keywords"]:
            required = {"keyword", "keyword_type", "matching_rule", "exclusion_rule", "confidence"}
            if not isinstance(kw, dict) or set(kw) != required:
                raise ValueError("keyword object has missing or extra fields")
            term = str(kw["keyword"]).strip()
            if len(term) < 2 or len(term) > 80 or any(ord(c) < 32 for c in term):
                raise ValueError("keyword length or characters invalid")
            if kw["keyword_type"] not in {"direct", "synonym", "variant", "contextual", "semantic", "exclusion"}:
                raise ValueError("invalid keyword_type")
            if kw["confidence"] not in {"high", "medium", "low"}:
                raise ValueError("invalid confidence")
            key = (cid, _norm(term))
            if key in seen_terms or key[1] in existing_terms:
                continue
            seen_terms.add(key)
            result.append({
                "keyword_id": "kw_" + hashlib.sha256(f"{cid}|{key[1]}".encode("utf-8")).hexdigest()[:16],
                "standard_concept_id": cid,
                "standard_concept_name": concept.get("standard_concept_name", ""),
                "dimension": concept.get("dimension", ""),
                "keyword": term,
                "keyword_type": kw["keyword_type"],
                "matching_rule": str(kw["matching_rule"])[:500],
                "exclusion_rule": str(kw["exclusion_rule"])[:500],
                "source_type": "ai_expansion",
                "confidence": kw["confidence"],
                "review_status": "pending",
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            })
    return result


def expand_with_callable(concepts: list[dict[str, Any]], complete: Callable[[list[dict[str, str]]], str],
                         cache: dict[str, list[dict[str, Any]]] | None = None,
                         retries: int = 1) -> list[dict[str, Any]]:
    """Injectable runner for an authorized future provider call; tested with mocks."""
    cache = cache if cache is not None else {}
    out: list[dict[str, Any]] = []
    for batch in make_batches(concepts):
        cache_key = json.dumps(batch, ensure_ascii=False, sort_keys=True)
        if cache_key in cache:
            out.extend(cache[cache_key])
            continue
        last_error: Exception | None = None
        for _ in range(max(0, retries) + 1):
            try:
                parsed = validate_expansion(complete(build_expansion_messages(batch)), batch)
                cache[cache_key] = parsed
                out.extend(parsed)
                last_error = None
                break
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = exc
        if last_error:
            raise ValueError(f"batch validation failed after bounded attempts: {last_error}") from last_error
    return out


def build_recognition_messages(description: str, concepts: list[dict[str, Any]], original_tags: list[str] | None = None) -> list[dict[str, str]]:
    """Build a closed-set extraction request; no free-form concept output."""
    allowed = [{k: c.get(k, "") for k in (
        "standard_concept_id", "standard_concept_name", "dimension", "definition",
        "source_expressions", "exclusion_rule", "expanded_keywords")}
        for c in concepts]
    system = (
        "你是网络文学简介的七维标准概念识别器。只允许从给定standard_concept_id集合中识别，不能新增、改名或改变维度。"
        "排除作者PS、宣传语、平台运营信息、其他作品标题和被否定的内容。词面出现不等于概念成立；必须有语义支持。"
        "证据必须逐字来自给定简介，start/end为Python Unicode码点的零基半开区间，且 description[start:end] 必须等于 evidence_text。"
        "证据不能定位或不能支持概念时不返回该项。严格返回JSON："
        "{\"matches\":[{\"standard_concept_id\":\"...\",\"standard_concept_name\":\"...\",\"dimension\":\"...\","
        "\"evidence_text\":\"...\",\"evidence_start\":0,\"evidence_end\":1,\"matching_method\":\"ai_semantic\","
        "\"confidence\":0.0,\"explanation\":\"...\"}]}。没有匹配则matches为空数组。"
    )
    user = json.dumps({"description": str(description), "original_platform_tags": list(original_tags or [])[:30],
        "allowed_standard_concepts": allowed}, ensure_ascii=False, separators=(",", ":"))
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def validate_recognition(payload: Any, description: str, concepts: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict) or set(payload) != {"matches"} or not isinstance(payload["matches"], list):
        raise ValueError("recognition response must contain only a matches array")
    allowed = {str(c["standard_concept_id"]): c for c in concepts}
    required = {"standard_concept_id", "standard_concept_name", "dimension", "evidence_text",
        "evidence_start", "evidence_end", "matching_method", "confidence", "explanation"}
    seen = set()
    out = []
    for item in payload["matches"]:
        if not isinstance(item, dict) or set(item) != required:
            raise ValueError("recognition item fields invalid")
        cid = str(item["standard_concept_id"])
        if cid not in allowed or cid in seen:
            raise ValueError("unknown or duplicate standard concept ID")
        concept = allowed[cid]
        if item["standard_concept_name"] != concept.get("standard_concept_name") or item["dimension"] != concept.get("dimension"):
            raise ValueError("model changed standard concept name or dimension")
        start, end, evidence = item["evidence_start"], item["evidence_end"], item["evidence_text"]
        if not isinstance(start, int) or isinstance(start, bool) or not isinstance(end, int) or isinstance(end, bool):
            raise ValueError("evidence offsets must be integer codepoint indices")
        if not isinstance(evidence, str) or start < 0 or end <= start or description[start:end] != evidence:
            raise ValueError("evidence is not an exact source substring at the supplied offsets")
        confidence = item["confidence"]
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool) or not 0 <= confidence <= 1:
            raise ValueError("confidence must be numeric from 0 to 1")
        if item["matching_method"] != "ai_semantic" or not isinstance(item["explanation"], str) or len(item["explanation"]) > 500:
            raise ValueError("matching_method or explanation invalid")
        seen.add(cid)
        out.append({**item, "source_type": "ai", "review_status": "pending"})
    return out


def merge_local_ai_relations(local: Iterable[dict[str, Any]], ai: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge provenance per work-standard concept without duplicate coverage."""
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for source, rows in (("local_dictionary", local), ("ai", ai)):
        for row in rows:
            key = (str(row["work_id"]), str(row["standard_concept_id"]))
            target = merged.setdefault(key, {"work_id": key[0], "standard_concept_id": key[1],
                "source_types": [], "evidence_records": [], "review_status": "pending"})
            if source not in target["source_types"]:
                target["source_types"].append(source)
            record = {k: row[k] for k in row if k not in {"work_id", "standard_concept_id", "review_status"}}
            if record not in target["evidence_records"]:
                target["evidence_records"].append(record)
    return list(merged.values())


def should_call_fallback(*, description: str, local_matches: Iterable[dict[str, Any]],
                         candidate_concepts: Iterable[dict[str, Any]],
                         previously_processed: bool = False, input_changed: bool = False) -> bool:
    """Gate DeepSeek fallback; zero matches alone never trigger a request."""
    if not str(description or "").strip() or previously_processed and not input_changed:
        return False
    if any(x.get("review_status") == "approved_local" for x in local_matches):
        return False
    return any(str(c.get("standard_concept_id", "")).strip() for c in candidate_concepts)

