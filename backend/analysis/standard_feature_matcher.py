"""Offline, Word-anchored feature dictionary loader and description matcher.

This module is intentionally read-only: it loads the frozen standard dictionary
and optional explicitly approved expansion rows, and returns preview records.
It never writes feature entities/relations or calls any AI provider.
"""
from __future__ import annotations

import csv
import hashlib
import json
import re
import unicodedata
from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable
from novelscope_paths import PROJECT_ROOT

ROOT = PROJECT_ROOT
DEFAULT_DICTIONARY = ROOT / "AUDIT_PHASE6" / "FEATURE_STANDARD_DICTIONARY_FINAL.csv"
DEFAULT_SCOPE_MAP = ROOT / "AUDIT_PHASE6" / "DICTIONARY_SCOPE_MAPPING.csv"
DEFAULT_APPROVED_EXPANSIONS = ROOT / "AUDIT_PHASE6" / "APPROVED_KEYWORD_EXPANSIONS.csv"
DICTIONARY_VERSION = "word-standard-final-522-v1"
MATCH_RULE_VERSION = "local-normalized-exact-v1"
REQUIRED_FIELDS = {
    "standard_concept_id", "source_file", "document_scope", "dimension",
    "subcategory", "standard_concept_name", "original_keywords",
    "related_expressions_not_to_merge", "applicability_rule",
}
MATCH_METHOD = "word_original_keyword"
APPROVED_STATUS = "approved"
LOW_SPECIFICITY_TERMS = {
    "工作", "系统", "轻松", "无敌", "力量", "意识", "危机", "大学", "同学", "世界",
    "能力", "强大", "生活", "发展", "成功", "失败", "问题", "现实", "机会", "身份",
}


def _read_csv(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"required dictionary file missing: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        fields = set(reader.fieldnames or [])
        missing = REQUIRED_FIELDS - fields if path.name == DEFAULT_DICTIONARY.name else set()
        if missing:
            raise ValueError(f"dictionary columns missing: {sorted(missing)}")
        return [{str(k): str(v or "").strip() for k, v in row.items()} for row in reader]


def validate_standard_dictionary(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    concepts = list(rows)
    ids = [str(x.get("standard_concept_id", "")).strip() for x in concepts]
    if any(not x for x in ids):
        raise ValueError("standard_concept_id cannot be empty")
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate standard_concept_id found")
    for row in concepts:
        missing = [k for k in REQUIRED_FIELDS if not str(row.get(k, "")).strip()]
        if missing:
            raise ValueError(f"incomplete standard concept {row.get('standard_concept_id')}: {missing}")
    return {"concept_count": len(concepts), "unique_id_count": len(set(ids)),
            "source_dictionary_count": len({x["source_file"] for x in concepts}),
            "version": DICTIONARY_VERSION}


@lru_cache(maxsize=4)
def _load_cached(path_string: str, mtime_ns: int, size: int) -> dict[str, Any]:
    del mtime_ns, size  # cache key invalidates when file changes
    rows = _read_csv(Path(path_string))
    validation = validate_standard_dictionary(rows)
    by_id = {r["standard_concept_id"]: r for r in rows}
    by_dictionary: dict[str, list[dict[str, str]]] = defaultdict(list)
    by_keyword: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_dictionary[row["source_file"]].append(row)
        for term in _split_terms(row["original_keywords"]):
            by_keyword[_normalize(term)].append({"concept": row, "term": term})
    return {"concepts": rows, "by_id": by_id, "by_dictionary": dict(by_dictionary),
            "by_keyword": dict(by_keyword), "validation": validation,
            "dictionary_sha256": hashlib.sha256(Path(path_string).read_bytes()).hexdigest()}


def load_standard_dictionary(path: str | Path = DEFAULT_DICTIONARY) -> dict[str, Any]:
    p = Path(path).resolve()
    if not p.is_file():
        raise FileNotFoundError(f"required dictionary file missing: {p}")
    st = p.stat()
    return _load_cached(str(p), st.st_mtime_ns, st.st_size)


def _split_terms(value: str) -> list[str]:
    # Split only explicit list separators; spaces inside a phrase are meaningful.
    return list(dict.fromkeys(x.strip() for x in re.split(r"[、，,；;|\r\n]+", value or "") if x.strip()))


_IGNORED = re.compile(r"[\s\u3000·•/／、，,；;：:。.!！?？（）()【】\[\]{}《》<>“”\"'‘’—–_\-]+")


def _normalize_with_offsets(text: str) -> tuple[str, list[int], list[int]]:
    chars: list[str] = []
    starts: list[int] = []
    ends: list[int] = []
    for i, char in enumerate(text):
        normalized = unicodedata.normalize("NFKC", char).casefold()
        for c in normalized:
            if _IGNORED.fullmatch(c):
                continue
            chars.append(c)
            starts.append(i)
            ends.append(i + 1)
    return "".join(chars), starts, ends


def _normalize(text: str) -> str:
    return _normalize_with_offsets(text)[0]


def _scope_rows(path: Path) -> list[dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"dictionary scope map missing: {path}")
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def get_dictionary_by_scope(*, channel: str, genre: str, original_category: str,
                            scope_map_path: str | Path = DEFAULT_SCOPE_MAP,
                            classification_dictionary: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve only a confirmed channel+unified-genre dictionary scope.

    Original category must be present and be a documented alias for the selected
    unified genre where the current platform mapping exposes aliases. A missing
    platform alias can still be resolved if the scope row explicitly allows it.
    """
    if channel != "male" or not genre or not original_category:
        return {"status": "needs_confirmation", "source_dictionaries": [],
                "reason": "channel, unified genre, and original category are all required"}
    candidates = [r for r in _scope_rows(Path(scope_map_path))
                  if r.get("channel") == channel and r.get("unified_genre") == genre]
    if not candidates:
        return {"status": "needs_confirmation", "source_dictionaries": [],
                "reason": "no dictionary scope maps to this unified genre"}
    if any(mapping.get("mapping_status") != "confirmed" for mapping in candidates):
        return {"status": "needs_confirmation", "source_dictionaries": [],
                "reason": next((m.get("mapping_basis") for m in candidates if m.get("mapping_status") != "confirmed"), "scope requires manual confirmation")}
    original_parts = [x.strip() for x in re.split(r"[/／|｜,，;；]+", original_category) if x.strip()]
    applicable = []
    for mapping in candidates:
        aliases = [x.strip() for x in (mapping.get("original_category_aliases") or "").split("|") if x.strip()]
        if not aliases or any(part in aliases for part in original_parts):
            applicable.append(mapping)
    if not applicable:
        # Verify whether project-level aliases support this original category.
        existing_aliases = set()
        if classification_dictionary:
            platforms = classification_dictionary.get("male", {}).get(genre, {})
            existing_aliases = {x for values in platforms.values() for x in values}
        if not any(part in existing_aliases for part in original_parts):
            return {"status": "needs_confirmation", "source_dictionaries": [],
                    "reason": "original category does not match the existing mapping for the selected genre"}
        return {"status": "needs_confirmation", "source_dictionaries": [],
                "reason": "existing platform category has no confirmed Word dictionary scope"}
    return {"status": "matched", "source_dictionaries": [m["source_file"] for m in applicable],
            "mapping_basis": " | ".join(dict.fromkeys(m.get("mapping_basis", "") for m in applicable)), "unified_genre": genre,
            "original_category": original_category}


def get_concepts_by_dictionary(dictionary_id: str, *, dictionary: dict[str, Any] | None = None) -> list[dict[str, str]]:
    data = dictionary or load_standard_dictionary()
    if dictionary_id not in data["by_dictionary"]:
        raise KeyError(f"unknown source dictionary: {dictionary_id}")
    return list(data["by_dictionary"][dictionary_id])


def get_concept_by_id(concept_id: str, *, dictionary: dict[str, Any] | None = None) -> dict[str, str] | None:
    return (dictionary or load_standard_dictionary())["by_id"].get(concept_id)


def load_approved_expansions(path: str | Path = DEFAULT_APPROVED_EXPANSIONS,
                             *, dictionary: dict[str, Any] | None = None) -> list[dict[str, str]]:
    """Load only human-approved expansions from a separate allowlisted file.

    Missing file means no approved expansions. Preview/mock files are never read.
    """
    p = Path(path)
    if not p.exists():
        return []
    if any(marker in p.stem.casefold() for marker in ("preview", "mock", "sample")):
        return []
    with p.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    required = {"standard_concept_id", "keyword", "keyword_type", "review_status"}
    if rows and not required.issubset(rows[0]):
        raise ValueError(f"approved expansion columns missing: {sorted(required - set(rows[0]))}")
    ids = (dictionary or load_standard_dictionary())["by_id"]
    out = []
    for row in rows:
        if row.get("review_status", "").strip().casefold() != APPROVED_STATUS:
            continue
        cid, keyword = row.get("standard_concept_id", "").strip(), row.get("keyword", "").strip()
        if cid not in ids or not keyword:
            raise ValueError("approved expansion references unknown concept or empty keyword")
        if any(marker in str(row.get("source_type", "")).casefold() for marker in ("mock", "preview", "fixture")):
            continue
        if row.get("keyword_type", "").strip().casefold() not in {"direct", "synonym", "variant", "contextual", "semantic", "exclusion"}:
            raise ValueError("approved expansion has an unsupported keyword_type")
        out.append({**row, "standard_concept_id": cid, "keyword": keyword,
                    "source_type": "approved_ai_expansion"})
    return out


def _evidence_exclusion(text: str, start: int, end: int, term: str) -> tuple[str, str] | None:
    # Exclude author notes and obvious marketing/listing text from confirmed use.
    line_start = max(text.rfind("\n", 0, start), text.rfind("。", 0, start), text.rfind("！", 0, start), text.rfind("？", 0, start)) + 1
    line_end_candidates = [x for x in (text.find("\n", end), text.find("。", end), text.find("！", end), text.find("？", end)) if x >= 0]
    line_end = min(line_end_candidates) + 1 if line_end_candidates else len(text)
    context = text[line_start:line_end]
    if re.search(r"(?:作者有话说|作者的话|PS[:：]|注[:：]|广告|宣传|上架|签约|连载|免费阅读)", context, re.I):
        return "pending_review", "hit appears in author note, promotion, or platform operation context"
    if (text.rfind("【", 0, start) > text.rfind("】", 0, start)
            or text.rfind("[", 0, start) > text.rfind("]", 0, start)):
        return "pending_review", "hit appears inside a bracketed tag or promotional phrase"
    if "《" in context and "》" in context:
        return "pending_review", "hit occurs in a sentence citing a named work or title"
    if re.search(r"(?:记者|采访|访谈)\s*[:：]", context):
        return "pending_review", "hit appears in interview/dialogue material; character role needs review"
    before = text[max(0, start - 8):start]
    if re.search(r"(?:没有|并非|不是|未曾|从未|不再|不会|无法|拒绝|否认).{0,4}$", before):
        return "pending_review", "possible negation context"
    # A mention followed by title-like citation can be an external work reference.
    if re.search(r"(?:看过|讀過|读过|像|仿佛|致敬|改编自).{0,10}$", before) or re.match(r".{0,10}(?:原著|作品|小說|小说)$", text[end:min(len(text), end + 12)]):
        return "pending_review", "possible cited-title or external-work context"
    return None


def _sentence_span(text: str, start: int, end: int) -> tuple[int, int]:
    """Return exact source sentence/line bounds containing a literal keyword hit."""
    left_marks = [text.rfind(mark, 0, start) for mark in "。！？!?\n\r"]
    left = max(left_marks) + 1
    right_candidates = [text.find(mark, end) for mark in "。！？!?\n\r"]
    right_candidates = [x for x in right_candidates if x >= 0]
    right = min(right_candidates) + 1 if right_candidates else len(text)
    while left < right and text[left].isspace():
        left += 1
    return left, right


def match_description(*, work_pk: str | int, description: str, channel: str, genre: str,
                      original_category: str, scope_map_path: str | Path = DEFAULT_SCOPE_MAP,
                      dictionary: dict[str, Any] | None = None,
                      classification_dictionary: dict[str, Any] | None = None,
                      approved_expansions_path: str | Path = DEFAULT_APPROVED_EXPANSIONS,
                      work_title: str = "") -> dict[str, Any]:
    data = dictionary or load_standard_dictionary()
    scope = get_dictionary_by_scope(channel=channel, genre=genre,
        original_category=original_category, scope_map_path=scope_map_path,
        classification_dictionary=classification_dictionary)
    if scope["status"] != "matched":
        return {"work_pk": str(work_pk), "status": "needs_confirmation", "matches": [],
                "scope": scope, "fallback": make_fallback_candidate(work_pk=str(work_pk),
                description=description, candidate_concepts=[], dictionary_id="", reason=scope["reason"])}
    source_files = scope["source_dictionaries"]
    concepts = [concept for source_file in source_files
                for concept in get_concepts_by_dictionary(source_file, dictionary=data)]
    expansions = [x for x in load_approved_expansions(approved_expansions_path, dictionary=data)
                  if x.get("standard_concept_id") in {c["standard_concept_id"] for c in concepts}]
    normalized, starts, ends = _normalize_with_offsets(description or "")
    title_norm = _normalize(work_title)
    # Title is not itself evidence. If a keyword hit is wholly identical to title,
    # it is classified for review to avoid treating title references as plot evidence.
    candidates: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for concept in concepts:
        terms = [(x, "word_original_keyword", "direct", "", "", "")
                 for x in _split_terms(concept["original_keywords"])]
        terms += [(x["keyword"], "approved_ai_expansion", x.get("keyword_type", ""),
                   x.get("matching_rule", ""), x.get("exclusion_rule", ""), x.get("exclusion_terms", ""))
                  for x in expansions if x["standard_concept_id"] == concept["standard_concept_id"]]
        for term, source, keyword_type, matching_rule, exclusion_rule, exclusion_terms in terms:
            if keyword_type in {"semantic", "exclusion"}:
                continue
            nt = _normalize(term)
            if len(nt) < 2:
                continue
            pos = 0
            while True:
                idx = normalized.find(nt, pos)
                if idx < 0:
                    break
                end_norm = idx + len(nt)
                hit_start, hit_end = starts[idx], ends[end_norm - 1]
                start, end = _sentence_span(description, hit_start, hit_end)
                evidence = description[start:end]
                exclusion = _evidence_exclusion(description, hit_start, hit_end, term)
                status, reason = (exclusion if exclusion else ("matched", ""))
                if source == "approved_ai_expansion" and keyword_type == "contextual":
                    status, reason = "pending_review", "contextual expansion requires its declared rule to be reviewed"
                excluded_by_rule = [x for x in _split_terms(str(exclusion_terms).replace("|", "、"))
                                    if _normalize(x) and _normalize(x) in _normalize(evidence)]
                if excluded_by_rule:
                    status, reason = "pending_review", "evidence contains an approved expansion exclusion term"
                if _normalize(term) in LOW_SPECIFICITY_TERMS:
                    status, reason = "pending_review", "low-specificity keyword requires semantic context review"
                if title_norm and _normalize(description[hit_start:hit_end]) == title_norm:
                    status, reason = "pending_review", "hit matches the work title; description context requires review"
                candidates[concept["standard_concept_id"]].append({
                    "work_pk": str(work_pk), "standard_concept_id": concept["standard_concept_id"],
                    "standard_concept_name": concept["standard_concept_name"],
                    "source_dictionary": concept["source_file"], "dimension": concept["dimension"],
                    "subcategory": concept["subcategory"],
                    "original_keyword": term if source == "word_original_keyword" else "",
                    "matched_keyword": term, "keyword_source": source,
                    "keyword_type": keyword_type, "matching_rule": matching_rule,
                    "exclusion_rule": exclusion_rule,
                    "evidence_text": evidence, "evidence_start": start, "evidence_end": end,
                    "matching_method": MATCH_METHOD if source == "word_original_keyword" else source,
                    "confidence": 0.8 if status == "matched" else 0.45,
                    "review_status": "pending" if status != "matched" else "pending",
                    "match_status": status, "review_reason": reason,
                    "dictionary_version": DICTIONARY_VERSION, "matching_rule_version": MATCH_RULE_VERSION,
                    "concept_id": concept["standard_concept_id"],
                })
                pos = idx + 1
    # One relation per work+concept; retain unique evidence records.
    matches = []
    for cid, evidence_rows in candidates.items():
        distinct = []
        seen = set()
        for row in evidence_rows:
            key = (row["evidence_start"], row["evidence_end"], row["matched_keyword"], row["match_status"])
            if key not in seen:
                seen.add(key)
                distinct.append(row)
        primary = next((x for x in distinct if x["match_status"] == "matched"), distinct[0])
        matches.append({**primary, "match_status": "matched" if any(x["match_status"] == "matched" for x in distinct) else "pending_review",
                        "evidence_records": distinct})
    matches.sort(key=lambda x: (x["dimension"], x["standard_concept_name"], x["standard_concept_id"]))
    local_confirmed = [x for x in matches if x["match_status"] == "matched"]
    pending = [x for x in matches if x["match_status"] == "pending_review"]
    status = "matched" if local_confirmed else ("pending_review" if pending else "unmatched")
    # Lexical absence does not establish semantic candidacy. A later semantic
    # triage stage must explicitly supply candidate concepts before queuing AI.
    fallback = make_fallback_candidate(work_pk=str(work_pk), description=description,
        candidate_concepts=[], dictionary_id="|".join(source_files),
        reason="local-only phase: no semantic candidate triage has been run", local_matches=matches)
    if local_confirmed:
        fallback = {**fallback, "eligible": False, "reason": "local standard concept matches already exist"}
    elif not description.strip():
        fallback = {**fallback, "eligible": False, "reason": "empty description"}
    return {"work_pk": str(work_pk), "status": status, "matches": matches, "scope": scope,
            "fallback": fallback, "counts": {"concept_match_count": len(matches),
                "matched_count": len(local_confirmed), "pending_review_count": len(pending),
                "approved_expansion_match_count": sum(r["keyword_source"] == "approved_ai_expansion" for x in matches for r in x["evidence_records"]),
                "dictionary_concept_count": len(concepts)}}


def make_fallback_candidate(*, work_pk: str, description: str,
                            candidate_concepts: Iterable[dict[str, Any]], dictionary_id: str,
                            reason: str, local_matches: Iterable[dict[str, Any]] = (),
                            previously_processed: bool = False, input_changed: bool = False) -> dict[str, Any]:
    from analysis.feature_taxonomy import should_call_fallback

    candidates = [{"standard_concept_id": x.get("standard_concept_id"),
                   "standard_concept_name": x.get("standard_concept_name"),
                   "dimension": x.get("dimension")} for x in candidate_concepts]
    eligible = should_call_fallback(description=description, local_matches=local_matches,
        candidate_concepts=candidates, previously_processed=previously_processed,
        input_changed=input_changed)
    return {"work_pk": work_pk, "dictionary_id": dictionary_id, "unresolved_text": description,
            "candidate_concepts": candidates, "reason_for_fallback": reason,
            "eligible": eligible, "api_called": False}


def match_batch(works: Iterable[dict[str, Any]], **kwargs: Any) -> list[dict[str, Any]]:
    """Small-batch helper; callers should supply already-loaded work records."""
    return [match_description(work_pk=w["work_pk"], description=w.get("description", ""),
        channel=w.get("channel", ""), genre=w.get("genre", ""),
        original_category=w.get("original_category", ""), work_title=w.get("title", ""), **kwargs)
        for w in works]
