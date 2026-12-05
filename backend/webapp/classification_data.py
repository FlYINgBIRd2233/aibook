"""Lossless spreadsheet import, dictionary-based classification and CSV export."""
from __future__ import annotations

import csv
import io
import json
import logging
import os
import re
import sqlite3
import hashlib
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from novelscope_paths import PROJECT_ROOT, classification_resource_path

from openpyxl import load_workbook

logger = logging.getLogger(__name__)
ROOT = PROJECT_ROOT
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("NOVELSCOPE_CLASSIFICATION_DB", DATA_DIR / "classification.sqlite3")).resolve()
DICT_PATH = classification_resource_path("classification_dictionary.json")
FEMALE_RELATION_TYPES = tuple(item["code"] for item in json.loads(DICT_PATH.read_text(encoding="utf-8"))["female"]["relation_codes"])
PLATFORMS = {"番茄": "fanqie", "番茄小说": "fanqie", "fanqie": "fanqie", "起点": "qidian", "起点中文网": "qidian", "qidian": "qidian", "七猫": "qimao", "七猫中文网": "qimao", "qimao": "qimao", "晋江": "jjwxc", "晋江文学城": "jjwxc", "jjwxc": "jjwxc", "jinjiang": "jjwxc"}
PLATFORM_NAMES = {"fanqie": "番茄", "qidian": "起点", "qimao": "七猫", "jjwxc": "晋江"}
ALIASES = {
    "title": ["\u4e66\u540d", "\u4f5c\u54c1\u540d", "\u5c0f\u8bf4\u540d", "\u6807\u9898", "title", "book_name", "\u4f5c\u54c1\u540d\u79f0", "\u4e66\u7c4d\u540d\u79f0"],
    "author": ["\u4f5c\u8005", "\u4f5c\u8005\u540d", "author", "\u7b14\u540d"],
    "work_id": ["\u6587\u7ae0ID", "\u6587\u7ae0id", "work_id", "book_id", "source_work_id", "platform_work_id", "bookid", "sourceworkid", "id", "\u4f5c\u54c1ID", "\u4f5c\u54c1id", "\u4e66\u7c4dID", "\u4e66\u7c4did", "\u5c0f\u8bf4ID", "\u4e66\u53f7", "\u4f5c\u54c1\u7f16\u53f7", "\u6587\u7ae0\u7f16\u53f7"],
    "category": ["\u539f\u59cb\u5206\u7c7b", "\u5e73\u53f0\u539f\u59cb\u5206\u7c7b", "\u5206\u7c7b", "\u4f5c\u54c1\u5206\u7c7b", "\u7c7b\u522b", "category", "original_category", "source_category", "\u9898\u6750", "\u7c7b\u578b"],
    "tags": ["\u539f\u59cb\u6807\u7b7e", "\u6807\u7b7e", "\u5c0f\u6807\u7b7e", "\u4f5c\u54c1\u6807\u7b7e", "\u5185\u5bb9\u6807\u7b7e", "tags", "tag"],
    "description": ["\u7b80\u4ecb", "\u4f5c\u54c1\u7b80\u4ecb", "\u5185\u5bb9\u7b80\u4ecb", "\u7b80\u4ecb\uff08\u6587\u6848\uff09", "\u7b80\u4ecb(\u6587\u6848)", "description", "intro", "\u4e66\u7c4d\u7b80\u4ecb"],
    "word_count": ["\u5b57\u6570", "\u603b\u5b57\u6570", "\u5b57\u6570\u7edf\u8ba1", "word_count", "word_count_raw"],
    "rank": ["\u6392\u540d", "\u6392\u884c", "\u540d\u6b21", "rank", "rank_position"],
    "board": ["\u699c\u5355\u540d\u79f0", "\u699c\u5355", "\u6392\u884c\u699c", "board_name", "ranking_name", "rank_name"],
    "board_type": ["\u699c\u5355\u7c7b\u578b", "\u6392\u884c\u7c7b\u578b", "\u699c\u5355\u5206\u7c7b", "board_type", "rank_type", "ranking_type"],
    "serial_status": ["\u8fde\u8f7d\u72b6\u6001", "serial_status", "status"],
    "rank_channel": ["\u699c\u5355\u9891\u9053", "\u699c\u5355\u6027\u522b", "rank_channel"],
    "channel": ["\u9891\u9053", "channel"],
    "work_gender": ["\u6027\u522b", "\u4f5c\u54c1\u9891\u9053", "\u4f5c\u54c1\u6027\u522b", "\u7537\u9891/\u5973\u9891", "\u7537\u9891\u5973\u9891", "gender", "work_gender"],
    "rank_scope": ["\u699c\u5355\u8303\u56f4", "\u699c\u5355\u7c7b\u578b\u8303\u56f4", "rank_scope", "board_scope"],
    "captured_at": ["captured_at", "captured_at_utc", "collected_at", "\u722c\u53d6\u65f6\u95f4", "\u722c\u53d6\u65e5\u671f", "\u91c7\u96c6\u65f6\u95f4", "\u91c7\u96c6\u65e5\u671f"],
    "captured_at_raw": ["captured_at_raw"],
    "work_url": ["work_url", "canonical_url", "\u8be6\u60c5\u94fe\u63a5", "\u4e66\u7c4d\u7f51\u5740"],
    "rank_period": ["rank_period", "\u699c\u5355\u5468\u671f", "rank_period_text"],
    "platform_code": ["platform_code"],
    "total_recommend": ["total_recommend", "\u603b\u63a8\u8350"],
    "weekly_recommend": ["weekly_recommend", "\u5468\u63a8\u8350"],
    "monthly_tickets": ["monthly_tickets", "\u672c\u6708\u7968\u6570"],
    "monthly_ticket_rank": ["monthly_ticket_rank", "\u6708\u7968\u6392\u540d"],
    "weekly_reward_people": ["weekly_reward_people", "\u672c\u5468\u6253\u8d4f\u4eba\u6570"],
    "update_time": ["update_time", "\u66f4\u65b0\u65f6\u95f4"],
    "latest_chapter": ["latest_chapter", "\u6700\u65b0\u7ae0\u8282"],
    "reading_count_raw": ["reading_count_raw"],
    "popularity_total_raw": ["popularity_total_raw", "\u7d2f\u8ba1\u4eba\u6c14\u503c"],
    "category1_name_raw": ["category1_name_raw"],
    "category2_name_raw": ["category2_name_raw"],
    "non_v_avg_clicks": ["non_v_avg_clicks", "non_v_avg_clicks_raw", "\u975eV\u7ae0\u8282\u7ae0\u5747\u70b9\u51fb\u6570"],
    "review_count_total": ["review_count_total", "review_count_total_raw", "\u603b\u4e66\u8bc4\u6570"],
    "collection_count_current": ["collection_count_current", "collection_count_current_raw", "\u5f53\u524d\u88ab\u6536\u85cf\u6570"],
    "nutrition_count": ["nutrition_count", "nutrition_count_raw", "\u8425\u517b\u6db2\u6570"],
    "article_score": ["article_score", "article_score_raw", "\u6587\u7ae0\u79ef\u5206"],
}
ALIAS_MAP = {re.sub(r"[\s_\-：:（）()]+", "", alias).casefold(): key for key, values in ALIASES.items() for alias in values}

JJWXC_INTEGER_METRICS = ("non_v_avg_clicks", "review_count_total", "collection_count_current", "nutrition_count", "article_score")
PLATFORM_METRIC_COLUMNS = {
    "qidian": ("total_recommend", "weekly_recommend", "monthly_tickets", "monthly_ticket_rank", "weekly_reward_people", "update_time", "latest_chapter"),
    "fanqie": ("reading_count_raw",),
    "qimao": ("reading_count_raw", "popularity_total_raw", "word_count_raw", "category1_name_raw", "category2_name_raw"),
    "jjwxc": JJWXC_INTEGER_METRICS,
}


def _parse_integer_metric(value: Any) -> str | None:
    """Parse exact integer metric text to decimal text (arbitrary precision)."""
    text = "" if value is None else str(value).strip()
    if not text:
        return None
    grouped = text.replace("\uff0c", ",")
    if not re.fullmatch(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)", grouped):
        raise ValueError(f"invalid integer metric: {text}")
    parsed = int(grouped.replace(",", ""))
    if parsed < 0:
        raise ValueError(f"negative integer metric: {text}")
    return str(parsed)


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("""CREATE TABLE IF NOT EXISTS imports(
        import_id INTEGER PRIMARY KEY, file_name TEXT NOT NULL, platform TEXT NOT NULL,
        imported_at TEXT NOT NULL, row_count INTEGER NOT NULL, warnings TEXT NOT NULL, rank_metadata_json TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS appearances(
        appearance_id INTEGER PRIMARY KEY, import_id INTEGER NOT NULL, sheet_name TEXT NOT NULL,
        source_row INTEGER NOT NULL, platform TEXT NOT NULL, normalized_json TEXT NOT NULL,
        raw_json TEXT NOT NULL, classification_json TEXT NOT NULL,
        FOREIGN KEY(import_id) REFERENCES imports(import_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS works(
        work_pk INTEGER PRIMARY KEY, platform TEXT NOT NULL, platform_work_id TEXT NOT NULL,
        title TEXT, author TEXT, gender TEXT, original_category TEXT, original_tags TEXT,
        description TEXT, word_count TEXT, first_imported_at TEXT NOT NULL, updated_at TEXT NOT NULL,
        UNIQUE(platform, platform_work_id))""")
    columns = {row[1] for row in db.execute("PRAGMA table_info(works)")}
    if "work_url" not in columns:
        db.execute("ALTER TABLE works ADD COLUMN work_url TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS import_batches(
        batch_id INTEGER PRIMARY KEY, platform TEXT NOT NULL, file_name TEXT NOT NULL,
        file_sha256 TEXT NOT NULL, started_at TEXT NOT NULL, completed_at TEXT, captured_at TEXT,
        success_count INTEGER NOT NULL DEFAULT 0, failed_count INTEGER NOT NULL DEFAULT 0,
        status TEXT NOT NULL, error_message TEXT, UNIQUE(platform, file_sha256))""")
    for table in ("imports", "import_batches"):
        columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
        if "rank_metadata_json" not in columns:
            db.execute(f"ALTER TABLE {table} ADD COLUMN rank_metadata_json TEXT")
    db.execute("""CREATE TABLE IF NOT EXISTS rank_appearances(
        rank_appearance_id INTEGER PRIMARY KEY, work_pk INTEGER NOT NULL, batch_id INTEGER NOT NULL,
        import_id INTEGER NOT NULL, board_name TEXT, board_type TEXT, board_period TEXT,
        rank_category TEXT, rank_scope TEXT, channel TEXT, platform_category TEXT,
        period_type TEXT, period_code TEXT, platform_rank_url TEXT, platform_rank_code TEXT,
        rank_position TEXT, captured_at TEXT, source_sheet TEXT NOT NULL, source_row INTEGER NOT NULL,
        UNIQUE(work_pk,batch_id,board_name,rank_position),
        FOREIGN KEY(work_pk) REFERENCES works(work_pk), FOREIGN KEY(batch_id) REFERENCES import_batches(batch_id),
        FOREIGN KEY(import_id) REFERENCES imports(import_id))""")
    # Preserve each source row as an appearance. Earlier uniqueness collapsed
    # equal positions across subcategories and repeated works within a board.
    indexes = db.execute("PRAGMA index_list(rank_appearances)").fetchall()
    if any(row["origin"] == "u" for row in indexes):
        db.execute("ALTER TABLE rank_appearances RENAME TO rank_appearances_legacy")
        db.execute("""CREATE TABLE rank_appearances(
            rank_appearance_id INTEGER PRIMARY KEY, work_pk INTEGER NOT NULL, batch_id INTEGER NOT NULL,
            import_id INTEGER NOT NULL, board_name TEXT, board_type TEXT, board_period TEXT,
            rank_category TEXT, rank_scope TEXT, channel TEXT, platform_category TEXT,
            period_type TEXT, period_code TEXT, platform_rank_url TEXT, platform_rank_code TEXT,
            rank_position TEXT, captured_at TEXT, source_sheet TEXT NOT NULL, source_row INTEGER NOT NULL,
            FOREIGN KEY(work_pk) REFERENCES works(work_pk), FOREIGN KEY(batch_id) REFERENCES import_batches(batch_id),
            FOREIGN KEY(import_id) REFERENCES imports(import_id))""")
        db.execute("""INSERT INTO rank_appearances SELECT rank_appearance_id,work_pk,batch_id,import_id,
            board_name,board_type,board_period,rank_category,rank_scope,channel,platform_category,
            period_type,period_code,platform_rank_url,platform_rank_code,rank_position,captured_at,source_sheet,source_row
            FROM rank_appearances_legacy""")
        db.execute("DROP TABLE rank_appearances_legacy")
    rank_columns = {row[1] for row in db.execute("PRAGMA table_info(rank_appearances)")}
    for column in ("rank_category", "rank_scope", "channel", "platform_category", "period_type", "period_code", "platform_rank_url", "platform_rank_code"):
        if column not in rank_columns:
            db.execute(f"ALTER TABLE rank_appearances ADD COLUMN {column} TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS idx_rank_appearances_metadata ON rank_appearances(platform_category,rank_category,rank_scope,channel,period_type,period_code)")
    db.execute("""CREATE TABLE IF NOT EXISTS cleanup_operations(
        operation_id INTEGER PRIMARY KEY, occurred_at TEXT NOT NULL, scope_json TEXT NOT NULL,
        preview_json TEXT NOT NULL, result_json TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS idx_cleanup_operations_occurred_at ON cleanup_operations(occurred_at)")
    db.execute("""CREATE TABLE IF NOT EXISTS platform_metrics(
        metric_id INTEGER PRIMARY KEY, appearance_id INTEGER NOT NULL, platform TEXT NOT NULL,
        metric_code TEXT NOT NULL, raw_value TEXT, numeric_value TEXT,
        FOREIGN KEY(appearance_id) REFERENCES appearances(appearance_id))""")
    db.execute("""CREATE TABLE IF NOT EXISTS content_features(
        feature_id INTEGER PRIMARY KEY, work_pk INTEGER NOT NULL, dictionary_name TEXT,
        dictionary_version TEXT, dimension_l1 TEXT, dimension_l2 TEXT, standard_concept TEXT,
        matched_text TEXT, source_field TEXT, match_method TEXT, judgment_status TEXT, evidence TEXT,
        FOREIGN KEY(work_pk) REFERENCES works(work_pk))""")
    db.execute("""CREATE TABLE IF NOT EXISTS female_relation_classifications(
        classification_id INTEGER PRIMARY KEY AUTOINCREMENT, platform TEXT NOT NULL,
        platform_work_id TEXT NOT NULL,
        relation_type TEXT NOT NULL CHECK(relation_type IN ('romance','danmei','baihe','no_cp','unknown')),
        relation_status TEXT NOT NULL CHECK(relation_status IN ('confirmed','uncertain')),
        classification_source TEXT NOT NULL, classification_evidence TEXT NOT NULL,
        relation_rule_version TEXT NOT NULL, classification_dictionary_version TEXT NOT NULL,
        classified_at TEXT NOT NULL, UNIQUE(platform,platform_work_id),
        FOREIGN KEY(platform,platform_work_id) REFERENCES works(platform,platform_work_id)
            ON UPDATE RESTRICT ON DELETE RESTRICT)""")
    db.commit()
    return db


def _connect_export_readonly() -> sqlite3.Connection:
    """Open the existing SQLite file without schema setup or journal changes."""
    db = sqlite3.connect(f"{DB_PATH.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.create_function("resolve_work_channel_json", 5, _resolve_work_channel_json)
    return db


def dictionary() -> dict[str, Any]:
    return json.loads(DICT_PATH.read_text(encoding="utf-8"))


def _tag_parts(value: str | list[str] | None) -> list[str]:
    """Read stored JSON-array tags as well as source-delimited tag strings."""
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value or "").strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except (TypeError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return [part.strip() for part in re.split(r"[,\uff0c\u3001;\uff1b|\s]+", text) if part.strip()]


def parse_jjwxc_monthly_category(value: str | None, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Parse Jinjiang monthly taxonomy as origin-relation-setting-content fields."""
    text = (value or "").strip()
    fields = [part.strip() for part in re.split(r"[-\uFF0D\u2014\u2013]", text)] if text else []
    result = {"raw": text, "fields": fields, "field_count": len(fields),
              "origin": fields[0] if fields else None,
              "relation": fields[1] if len(fields) > 1 else None,
              "setting": fields[2] if len(fields) > 2 else None,
              "content": fields[3] if len(fields) > 3 else None,
              "category": None, "basis": None}
    if not fields:
        return result
    derivative = "\u884d\u751f"
    modern = "\u73b0\u4ee3"; ancient = "\u53e4\u4ee3"; fantasy = "\u5e7b\u60f3"
    setting_map = {"\u8fd1\u4ee3\u73b0\u4ee3": modern, "\u67b6\u7a7a\u5386\u53f2": ancient,
                   "\u53e4\u8272\u53e4\u9999": ancient, "\u5e7b\u60f3\u672a\u6765": fantasy,
                   "\u6c11\u56fd": "\u6c11\u56fd"}
    if fields[0] == derivative:
        result.update(category=derivative, basis="origin")
        return result
    # Known complete legacy categories and explicit unified raw categories.
    female = (rules or dictionary()).get("female", {})
    exact_hits = [label for label, platform_values in female.get("story_source_categories", {}).items()
                  if text in platform_values.get("jjwxc", [])]
    if len(exact_hits) == 1:
        result.update(category=exact_hits[0], basis="exact_original_category")
        return result
    if result["setting"] in setting_map:
        result.update(category=setting_map[result["setting"]], basis="setting")
        return result
    if len(fields) == 1:
        if text == "\u591a\u5143": result.update(category="\u591a\u5143", basis="exact_original_category")
        elif text == "\u539f\u521b\u8f7b\u5c0f\u8bf4": result.update(category="\u8f7b\u5c0f\u8bf4", basis="exact_original_category")
    return result


def parse_jjwxc_exact_category(value: str | None, rules: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve legacy non-monthly source categories without assuming month fields."""
    text = (value or "").strip()
    female = (rules or dictionary()).get("female", {})
    hits = [label for label, platforms in female.get("story_source_categories", {}).items()
            if text and text in platforms.get("jjwxc", [])]
    category = hits[0] if len(hits) == 1 else None
    multi = "\u591a\u5143"; light = "\u8f7b\u5c0f\u8bf4"
    if text == multi: category = multi
    elif text == "\u539f\u521b\u8f7b\u5c0f\u8bf4": category = light
    return {"raw": text, "fields": [text] if text else [], "field_count": 1 if text else 0,
            "origin": text or None, "relation": None, "setting": None, "content": None,
            "category": category, "basis": "exact_original_category" if category else None,
            "exact_hits": hits}


def _jjwxc_board_profile(board_type: str | None, board_name: str | None,
                         rules: dict[str, Any]) -> str:
    configs = rules.get("classification_policy", {}).get("jinjiang_board_type_configs", {})
    identity = " ".join((str(board_type or ""), str(board_name or "")))
    for profile in ("monthly", "newcomer"):
        config = configs.get(profile, {})
        if any(token and token in identity for token in config.get("identifiers", [])):
            return profile
    return "default"


def _classify_jjwxc_female(result: dict[str, Any], rules: dict[str, Any],
                           source: str, tags: str | list[str] | None,
                           board_type: str | None = None, board_name: str | None = None) -> dict[str, Any]:
    """Apply only original_category and original_tags in the approved order."""
    female, policy, statuses = rules["female"], rules["classification_policy"], rules["statuses"]
    relation_codes = {x["label"]: x["code"] for x in female.get("relation_codes", [])}
    genre_codes = {x["label"]: x["code"] for x in female.get("story_type_codes", [])}
    profile = _jjwxc_board_profile(board_type, board_name, rules)
    parser_name = rules["classification_policy"].get("jinjiang_board_type_configs", {}).get(profile, {}).get("parser")
    parsed = (parse_jjwxc_monthly_category(source, rules) if parser_name == "jjwxc_monthly_fields"
              else parse_jjwxc_exact_category(source, rules))
    category = parsed.get("category")
    evidence = []
    basis = "original_category"
    candidates = [category] if category else []
    if category:
        basis = parsed.get("basis") or "exact_original_category"
        evidence = [{"category": category, "term": source, "source_field": "original_category",
                     "parsed_fields": parsed["fields"], "basis": parsed["basis"]}]
    else:
        parts = _tag_parts(tags)
        derivative_tags = set(policy.get("jinjiang_derivative_tags", []))
        derivatives = [t for t in parts if t in derivative_tags]
        tag_map = policy.get("jinjiang_story_tag_categories", {})
        hits = {label: [t for t in parts if t in terms]
                for label, terms in tag_map.items() if label not in ("\u884d\u751f", "\u8f7b\u5c0f\u8bf4")}
        hits = {label: ts for label, ts in hits.items() if ts}
        if derivatives:
            category, candidates, basis = "\u884d\u751f", ["\u884d\u751f", *hits], "derivative_tag"
            evidence = ([{"category": category, "term": t, "source_field": "original_tags"} for t in derivatives] +
                        [{"category": label, "term": t, "source_field": "original_tags"}
                         for label, ts in hits.items() for t in ts])
        else:
            candidates = list(hits)
            if len(candidates) == 1:
                category, basis = candidates[0], "tag_match"
                evidence = [{"category": label, "term": t, "source_field": "original_tags"}
                            for label, ts in hits.items() for t in ts]
            elif len(candidates) > 1:
                category, basis = "\u591a\u5143", "multiple_tag_topics"
                evidence = [{"category": label, "term": t, "source_field": "original_tags"}
                            for label, ts in hits.items() for t in ts]
            else:
                category, basis = None, "no_match"
    # Relationship dimension is retained independently; it never becomes a topic.
    source_text = _classification_source("jjwxc", source)
    relations = [label for label, platforms in female["relationship_source_categories"].items()
                 if any(_source_matches(source_text, raw, rules)
                        for raw in platforms.get("jjwxc", {}).get("raw_categories", []))]
    relation_field = parsed.get("relation")
    relation_aliases = {"\u8a00\u60c5": "\u8a00\u60c5", "\u7eaf\u7231": "\u7eaf\u7231",
                        "\u767e\u5408": "\u767e\u5408", "\u65e0CP": "\u65e0CP"}
    if relation_field in relation_aliases:
        relations = [relation_aliases[relation_field]]
    relation = relations[0] if len(relations) == 1 else "\u65e0CP"
    state = "confirmed" if category else "unknown"
    if evidence and all(item.get("source_field") == "original_category" for item in evidence):
        summary_prefix = "\u664b\u6c5f\u539f\u59cb\u5206\u7c7b\u89c4\u5219\u786e\u8ba4\uff1a"
    elif basis == "derivative_tag":
        summary_prefix = "\u664b\u6c5f\u884d\u751f\u4f18\u5148\u89c4\u5219\u786e\u8ba4\uff1a"
    elif basis == "multiple_tag_topics":
        summary_prefix = "\u664b\u6c5f\u591a\u5143\u5206\u7c7b\uff08\u591a\u4e2a\u5c0f\u6807\u7b7e\u9898\u6750\u547d\u4e2d\uff09\u786e\u8ba4\uff1a"
    elif category:
        summary_prefix = "\u664b\u6c5f\u5c0f\u6807\u7b7e\u89c4\u5219\u786e\u8ba4\uff1a"
    else:
        summary_prefix = "\u5c0f\u6807\u7b7e\u65e0\u6709\u6548\u6620\u5c04\uff1a"
    evidence_summary = summary_prefix + (category or "unknown") + "\uff1b" + json.dumps(evidence, ensure_ascii=False)
    result.update(unified_category_l1=relation, female_relation=relation_codes.get(relation),
        relation_status="confirmed", female_relation_source="dictionary_rule",
        female_relation_evidence={"original_category": source},
        unified_category_l2=category, female_genre=genre_codes.get(category) if category else None,
        female_genre_code=("multi" if category == "\u591a\u5143" else genre_codes.get(category)) if category else None,
        genre_status=state, female_genre_source="dictionary_" + basis,
        female_genre_evidence={"matched_evidence": evidence},
        classification_candidates={"relationship_types": relations, "story_types": candidates,
                                   "parsed_original_category": parsed},
        classification_status=statuses["matched"] if category else "unknown",
        classification_state=state,
        classification_basis=evidence_summary,
        classification_evidence=evidence_summary,
        rule_id="v1.3.3.jjwxc." + basis, evidence_insufficient=not bool(category))
    return result

def _source_matches(source: str, candidate: str, rules: dict[str, Any]) -> bool:
    """Apply the category comparison mode declared in the JSON policy."""
    mode = rules["classification_policy"]["source_category_matching"]
    if mode in ("exact_trimmed_string", "exact_trimmed_string_with_qimao_parent_child_parsing"):
        return bool(source) and source == str(candidate or "").strip()
    raise ValueError(f"Unsupported source category matching policy: {mode}")


def _classification_source(platform: str, source: str) -> str:
    """Keep source text intact while matching Qimao's parent category."""
    if platform == "qimao":
        return re.split(r"\s*/\s*", source, maxsplit=1)[0].strip()
    return source.strip()


def _norm_header(value: Any) -> str:
    return re.sub(r"[\s_\-：:（）()]+", "", str(value or "")).casefold()


def _detect_platform(filename: str, headers: list[str], rows: list[dict[str, Any]]) -> tuple[str | None, str]:
    # A declared source code is authoritative; filename is only a fallback.
    declared = next((str(row.get("platform_code", "")).strip().casefold() for row in rows
                     if str(row.get("platform_code", "")).strip()), "")
    declared = {"jjwxc": "jjwxc", "jinjiang": "jjwxc"}.get(declared, declared)
    if declared in PLATFORM_NAMES:
        return declared, "CSV platform_code 字段"
    haystack = " ".join([filename, *headers]).casefold()
    for key, code in PLATFORMS.items():
        if key.casefold() in haystack:
            return code, "文件名或字段命中平台名"
    joined = " ".join(headers)
    if "书籍ID" in joined or "月票排名" in joined or "总推荐" in joined:
        return "qidian", "命中起点导出字段"
    if "book_id" in joined and "reading_count_raw" in joined:
        return "qimao", "命中七猫爬虫字段"
    if "书籍id" in joined and ("排行榜更新日期" in joined or "captured_at_utc" in joined):
        return "fanqie", "命中番茄爬虫字段"
    compact_headers = {_norm_header(header).casefold() for header in headers}
    if (any(token in joined for token in ("文章id", "文章ID", "文章编号", "文章进度", "内容标签", "书籍网址", "爬虫时间"))
            or ("作品id" in compact_headers and "类别" in compact_headers and "内容标签" in compact_headers)):
        return "jjwxc", "命中晋江爬虫字段"
    if any("jjwxc" in str(v).casefold() or "晋江" in str(v) for row in rows[:3] for v in row.values()):
        return "jjwxc", "命中晋江记录"
    return None, "无法从文件名或字段可靠识别平台"


def _gender(platform: str, original: dict[str, Any], board: str, raw_category: str, tags: str,
            confirmed_channel: str | None = None) -> str | None:
    """Read explicit channel or infer only from a unique DOCX category mapping."""
    selected = _canonical_channel(confirmed_channel)
    if selected in {"male", "female"}:
        return "男频" if selected == "male" else "女频"
    explicit = " ".join(str(original.get(k, "")) for k in ALIASES["work_gender"])
    if re.search(r"\u7537\u9891|\u7537\u751f|boy|male", explicit, re.I):
        return "\u7537\u9891"
    if re.search(r"\u5973\u9891|\u5973\u751f|girl|female", explicit, re.I):
        return "\u5973\u9891"
    source = _classification_source(platform, (raw_category or "").strip())
    rules = dictionary()
    if platform == "jjwxc" and source in rules["female"].get("special_category_rules", {}).get("jjwxc", []):
        return "\u5973\u9891"
    if platform == "qimao":
        source = rules.get("classification_policy", {}).get("qimao_parent_aliases", {}).get(source, source)
    male_hits = [l1 for l1, platforms in rules["male"].items()
                 if any(_source_matches(source, raw, rules) for raw in platforms.get(platform, []))]
    female_hits = [l2 for l2, platforms in rules["female"]["story_source_categories"].items()
                   if any(_source_matches(source, raw, rules) for raw in platforms.get(platform, []))]
    if male_hits and not female_hits:
        return "\u7537\u9891"
    if female_hits and not male_hits:
        return "\u5973\u9891"
    if platform == "jjwxc" and source:
        relation_hits = [relation for relation, platforms in rules["female"]["relationship_source_categories"].items()
                         if any(_source_matches(source, raw, rules)
                                for raw in platforms["jjwxc"]["raw_categories"])]
        if relation_hits:
            return "\u5973\u9891"
    return None


def _resolve_work_channel_from_db(db: sqlite3.Connection, platform: str, work_id: str,
                                 dictionary_gender: str | None = None) -> dict[str, Any]:
    work = db.execute("SELECT work_pk,gender FROM works WHERE platform=? AND platform_work_id=?",
                       (platform, str(work_id))).fetchone()
    if not work:
        return resolve_work_channel(platform, str(work_id), [], dictionary_gender)
    appearance = db.execute("""SELECT classification_json FROM appearances
        WHERE platform=? AND json_extract(normalized_json,'$.work_id')=?
        ORDER BY appearance_id DESC LIMIT 1""", (platform, str(work_id))).fetchone()
    classification = json.loads(appearance[0] or "{}") if appearance else {}
    manual = None
    if classification.get("classification_source") in MANUAL_CLASSIFICATION_SOURCES:
        manual = {"channel": classification.get("channel"),
                  "classified_at": classification.get("classification_time"),
                  "evidence": classification.get("classification_evidence") or classification.get("classification_basis")}
    records = [dict(row) for row in db.execute("""SELECT rank_appearance_id,board_name,channel,rank_scope,batch_id,import_id
        FROM rank_appearances WHERE work_pk=? ORDER BY rank_appearance_id""", (work["work_pk"],))]
    current = "male" if work["gender"] == "男频" else "female" if work["gender"] == "女频" else ""
    fallback = dictionary_gender or current or classification.get("channel")
    return resolve_work_channel(platform, str(work_id), records, fallback, manual)
def classify(platform: str, gender: str | None, category: str, tags: str = "",
              description: str = "", *, board_type: str | None = None,
              board_name: str | None = None) -> dict[str, Any]:
    """Classify against the DOCX-derived JSON only; never mutate source fields."""
    rules = dictionary()
    policy = rules["classification_policy"]
    if not policy["female_dimensions_independent"]:
        raise ValueError("Female relationship and story dimensions must remain independent")
    statuses = rules["statuses"]
    source = (category or "").strip()
    relation_codes = {item["label"]: item["code"] for item in rules["female"].get("relation_codes", [])}
    genre_codes = {item["label"]: item["code"] for item in rules["female"].get("story_type_codes", [])}
    result: dict[str, Any] = {
        "channel": "male" if gender == "\u7537\u9891" else "female" if gender == "\u5973\u9891" else "unknown",
        "original_category": source or None,
        "original_tags": tags or None,
        "female_relation": None,
        "female_genre": None,
        "female_genre_code": None,
        "relation_status": "pending_review" if gender == "\u5973\u9891" and platform != "jjwxc" else "unknown",
        "genre_status": "pending_review" if gender == "\u5973\u9891" and platform != "jjwxc" else "unknown",
        "classification_source": "dictionary_rule",
        "unified_category_l1": None,
        "unified_category_l2": None,
        "classification_status": statuses[policy["no_matching_source_category"]],
        "classification_basis": policy["basis_templates"]["unmatched"],
        "rule_id": None,
        "classification_rule_version": rules["rule_version"],
        "classification_dictionary_version": rules["rule_version"],
        "dictionary_version": rules["rule_version"],
        "classification_candidates": [],
        "evidence_insufficient": False,
    }
    def finish() -> dict[str, Any]:
        result["classification_evidence"] = result.get("classification_basis")
        if result.get("classification_status") == statuses["matched"]:
            result["classification_state"] = "confirmed"
        elif result.get("classification_status") == statuses["manual_review"]:
            result["classification_state"] = "pending_review"
        elif result.get("classification_status") == "unknown":
            result["classification_state"] = "unknown"
        elif result.get("channel") == "unknown":
            result["classification_state"] = "unknown"
        else:
            result["classification_state"] = "unclassified"
        return result
    if gender == "男频":
        result["unified_category_l2"] = policy["male_secondary_category"]
        match_source = _classification_source(platform, source)
        if platform == "qimao":
            match_source = policy.get("qimao_parent_aliases", {}).get(match_source, match_source)
        hits = [l1 for l1, platforms in rules["male"].items()
                if any(_source_matches(match_source, raw, rules) for raw in platforms.get(platform, []))]
        if not hits and not source:
            tag_parts = [x.strip() for x in re.split(r"[,，、;；|\s]+", tags or "") if x.strip()]
            hits = [l1 for l1, platforms in rules["male"].items()
                    if any(_source_matches(tag, raw, rules)
                           for raw in platforms.get(platform, []) for tag in tag_parts)]
        if len(hits) == 1:
            l1 = hits[0]
            result.update(unified_category_l1=l1, classification_status=statuses["matched"],
                          classification_basis=policy["basis_templates"]["male_match"].format(
                              platform=platform, source=source or tags, l1=l1),
                          rule_id=f"v{rules['rule_version']}.male.{platform}.{l1}")
        elif len(hits) > 1:
            result.update(classification_status=statuses[policy["multiple_matching_unified_categories"]],
                          classification_basis=policy["basis_templates"]["multiple_matches"],
                          classification_candidates=hits,
                          rule_id=f"v{rules['rule_version']}.male.{platform}.multiple")
        return finish()

    if gender != "\u5973\u9891":
        if platform == "jjwxc":
            result.update(classification_status="unknown", classification_state="unknown",
                          classification_basis=policy["basis_templates"]["unknown_gender"],
                          classification_evidence=policy["basis_templates"]["unknown_gender"],
                          relation_status="unknown", genre_status="unknown",
                          rule_id=f"v{rules['rule_version']}.jjwxc.channel_unknown")
            return result
        result.update(classification_status=statuses[policy["unknown_gender_status"]],
                      classification_basis=policy["basis_templates"]["unknown_gender"],
                      rule_id=f"v{rules['rule_version']}.{platform}.gender_review")
        return finish()

    if platform == "jjwxc":
        return _classify_jjwxc_female(result, rules, source, tags, board_type, board_name)

    female = rules["female"]
    mapping_source = _classification_source(platform, source)
    relation_hits = [relation for relation, platforms in female["relationship_source_categories"].items()
                     if any(_source_matches(mapping_source, raw, rules)
                            for raw in platforms.get(platform, {}).get("raw_categories", []))]
    evidence_text = f"{tags or ''} {description or ''}"
    explicit_relations = []
    explicit_relation_terms = {}
    relation_label_by_code = {item["code"]: item["label"] for item in female.get("relation_codes", [])}
    for code, tokens in policy.get("female_relation_evidence_patterns", {}).items():
        for token in tokens:
            pattern = rf"(?<!\w){re.escape(token)}(?!\w)" if token.isascii() else re.escape(token)
            match = re.search(pattern, evidence_text, re.I)
            if match:
                label = relation_label_by_code.get(code)
                if label:
                    explicit_relations.append(label)
                    explicit_relation_terms[label] = match.group(0)
                break
    story_hits = [l2 for l2, platforms in female["story_source_categories"].items()
                  if any(_source_matches(mapping_source, raw, rules) for raw in platforms.get(platform, []))]
    if not relation_hits:
        relation_hits = explicit_relations[:1] if explicit_relations else ["无CP"]
        if explicit_relations:
            result["female_relation_source"] = "rule_tags_description"
            result["female_relation_evidence"] = {
                "matched_label": explicit_relations[0],
                "matched_term": explicit_relation_terms[explicit_relations[0]],
                "source_fields": [name for name, value in (("tags", tags), ("description", description)) if value and explicit_relation_terms[explicit_relations[0]] in value],
            }
        else:
            result["female_relation_source"] = "rule_default_no_cp"
            missing_evidence = not bool((tags or "").strip()) or not bool((description or "").strip())
            result["evidence_insufficient"] = missing_evidence
            result["classification_basis"] = (
                "未在原始标签或简介中发现明确的言情、纯爱或百合依据；按项目默认规则归入无CP。"
                + ("标签和简介均缺失，证据不足。" if missing_evidence else "")
            )
            result["female_relation_evidence"] = {"rule": "default_no_cp", "evidence_insufficient": missing_evidence,
                                                  "source_fields_present": [name for name, value in (("tags", tags), ("description", description)) if value and value.strip()]}
    result["classification_candidates"] = {
        "relationship_types": relation_hits,
        "story_types": story_hits,
    }
    dimensions = {
        "relationship_type": relation_hits,
        "story_type": story_hits,
    }
    result["relation_status"] = "confirmed" if len(relation_hits) == 1 else "ambiguous" if len(relation_hits) > 1 else "pending_review"
    result["genre_status"] = "confirmed" if len(story_hits) == 1 else "ambiguous" if len(story_hits) > 1 else "pending_review"
    if len(relation_hits) == 1:
        result["unified_category_l1"] = relation_hits[0]
        result["female_relation"] = relation_codes.get(relation_hits[0])
    if len(story_hits) == 1:
        result["unified_category_l2"] = story_hits[0]
        result["female_genre"] = genre_codes.get(story_hits[0])
        result["female_genre_code"] = genre_codes.get(story_hits[0])

    ambiguous_dimensions = [name for name, hits in dimensions.items() if len(hits) > 1]
    if ambiguous_dimensions:
        dimension_labels = policy["female_dimension_labels"]
        dimension_label = "、".join(dimension_labels[name] for name in ambiguous_dimensions)
        result.update(
            classification_status=statuses[policy["female_ambiguous_dimension_status"]],
            classification_basis=policy["basis_templates"]["female_ambiguous_dimension"].format(
                source=source, dimension=dimension_label),
            rule_id=f"v{rules['rule_version']}.female.{platform}.{source or 'missing'}.ambiguous",
        )
        return finish()

    required_dimensions = policy["female_matched_requires"]
    # Story genre and relationship are independent. A unique second-level
    # match remains confirmed even when relationship still needs review.
    if platform == "fanqie" and len(story_hits) == 1:
        result.update(
            classification_status=statuses["matched"],
            classification_basis=f"DOCX 女频映射：番茄原始分类“{source}”唯一映射到二级题材“{story_hits[0]}”；关系类型独立待审核。",
            rule_id=f"v{rules['rule_version']}.female.{platform}.{source}.genre",
        )
        return finish()

    if all(len(dimensions[name]) == 1 for name in required_dimensions):
        result.update(
            classification_status=statuses["matched"],
            classification_basis=policy["basis_templates"]["female_match"].format(source=source),
            rule_id=f"v{rules['rule_version']}.female.{platform}.{source}",
        )
        return finish()

    manual_platforms = policy["female_platforms_requiring_tag_or_description_identification"]
    matched_dimensions = [name for name in required_dimensions if len(dimensions[name]) == 1]
    if matched_dimensions:
        dimension_labels = policy["female_dimension_labels"]
        missing_dimensions = [name for name in required_dimensions if not dimensions[name]]
        result.update(
            classification_status=statuses[policy["female_missing_dimension_status"]],
            classification_basis=policy["basis_templates"]["female_missing_dimension"].format(
                source=source,
                matched_dimension="、".join(dimension_labels[name] for name in matched_dimensions),
                missing_dimension="、".join(dimension_labels[name] for name in missing_dimensions),
            ),
            rule_id=f"v{rules['rule_version']}.female.{platform}.{source or 'missing'}.incomplete",
        )
    elif platform in manual_platforms:
        result.update(
            classification_status=statuses[policy["female_missing_dimension_status"]],
            classification_basis=policy["basis_templates"]["female_relationship_review"],
            rule_id=f"v{rules['rule_version']}.female.{platform}.{source or 'missing'}.relationship_review",
        )
    else:
        result["classification_status"] = statuses[policy["female_no_dimension_status"]]
    return finish()

def _header_mapping(headers: list[str], field_mapping: dict[str, str] | None = None) -> dict[str, str]:
    if field_mapping is not None:
        valid_fields = set(ALIASES) | {"board_period", "popularity"}
        if not isinstance(field_mapping, dict):
            raise ValueError("field mapping must be an object")
        seen_sources: set[str] = set()
        validated: dict[str, str] = {}
        for standard_field, source_header in field_mapping.items():
            if standard_field not in valid_fields:
                raise ValueError(f"unsupported standard field: {standard_field}")
            if not isinstance(source_header, str) or source_header not in headers:
                raise ValueError(f"source column does not exist: {source_header}")
            if source_header in seen_sources:
                raise ValueError(f"source column is mapped more than once: {source_header}")
            seen_sources.add(source_header)
            validated[standard_field] = source_header
        return validated
    mapping = {}
    for index, header in enumerate(headers):
        compact_header = _norm_header(header).casefold()
        if compact_header == "gender":
            key = "work_gender"
        else:
            key = ALIAS_MAP.get(compact_header)
        if not key and index == 0 and compact_header in {"rank", "ranking", "排名"}: key = "rank"
        if not key and compact_header in {"rankposition"}: key = "rank"
        if not key and compact_header in {"workid", "bookid", "sourceworkid", "id"}: key = "work_id"
        if not key and compact_header in {"title", "booktitle", "name"}: key = "title"
        if not key and compact_header in {"authorname"}: key = "author"
        if not key:
            compact = _norm_header(header).casefold()
            if compact in {"rankposition"}: key="rank"
            elif compact in {"wordcountraw"}: key="word_count"
            elif compact in {"sourceperiodtext"}: key="board"
        if key and key not in mapping: mapping[key] = header
    extras = {"rankdefinitioncode":"board", "rankurl":"board", "rankposition":"rank",
              "sourceperiodtext":"board_period", "rankperiod":"board_period", "collectedat":"captured_at", "capturedatutc":"captured_at", "capturedat":"captured_at", "capturedatraw":"captured_at_raw",
              "文章进度":"serial_status", "类别":"category", "作品简介":"description",
              "书籍名称":"title", "文章积分":"popularity", "在读人数":"popularity",
              "连载状态":"serial_status", "排行榜更新日期":"board_period",
              "排行榜类型":"board_type", "榜单周期":"board_period"}
    for header in headers:
        key = extras.get(_norm_header(header).casefold())
        if key and key not in mapping: mapping[key] = header
    if "source_work_id" in mapping and "work_id" not in mapping:
        mapping["work_id"] = mapping["source_work_id"]
    if "source_work_id" in mapping:
        mapping["work_id"] = mapping["source_work_id"]
    return mapping


RANK_CATEGORY_LEGACY_VALUES = {
    "new_book": ("new_book", "新书榜", "新手金榜", "签约新书榜"),
    "non_new_book": ("non_new_book", "非新书榜", "阅读榜", "月票榜", "大热榜", "收藏榜", "其他"),
}


def canonical_rank_category(value: Any) -> str:
    """Read historical labels and current codes through the two-value contract."""
    text = str(value or "").strip()
    for code, aliases in RANK_CATEGORY_LEGACY_VALUES.items():
        if text in aliases:
            return code
    return ""


def _business_rank_category(value: Any, platform: str | None = None) -> str:
    """Infer binary business type from the explicit CSV rank_name only."""
    text = str(value or "").strip()
    if not text:
        return ""
    # A reliable board name that includes 新 is a new-book board. Do not infer
    # from rank_type, filename, work genre, or channel.
    return "new_book" if "新" in text else "non_new_book"


def _infer_rank_metadata(platform: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    normalized = [item.get("normalized", {}) for item in items]
    raw_names = {str(row.get("board") or "").strip() for row in normalized if str(row.get("board") or "").strip()}
    rank_name = next(iter(raw_names)) if len(raw_names) == 1 else ""
    rank_types = {str(row.get("board_type") or "").strip() for row in normalized if str(row.get("board_type") or "").strip()}
    raw_rows = [item.get("raw", {}) for item in items]
    rank_codes = sorted({str(row.get("rank_definition_code") or row.get("platform_rank_code") or row.get("rank_code") or "").strip()
                         for row in raw_rows if str(row.get("rank_definition_code") or row.get("platform_rank_code") or row.get("rank_code") or "").strip()})
    rank_urls = sorted({str(row.get("rank_url") or row.get("platform_rank_url") or "").strip()
                        for row in raw_rows if str(row.get("rank_url") or row.get("platform_rank_url") or "").strip()})
    name_category = _business_rank_category(rank_name, platform)
    conflicts = []
    if len(raw_names) > 1:
        conflicts.append({"field": "rank_name", "csv_values": sorted(raw_names)})
    if len(rank_types) > 1:
        conflicts.append({"field": "rank_type", "csv_values": sorted(rank_types)})
    # rank_type is preserved as raw source data; the explicit board name is
    # authoritative for the binary business category.
    rank_category = "" if len(raw_names) != 1 else name_category

    channel_values = {_canonical_channel(row.get("rank_channel") if row.get("rank_channel") not in (None, "") else row.get("channel"))
                      for row in normalized if str(row.get("rank_channel") or row.get("channel") or "").strip()}
    channel_values.discard("")
    channel = next(iter(channel_values)) if len(channel_values) == 1 else ""
    if len(channel_values) > 1:
        conflicts.append({"field": "channel", "csv_values": sorted(channel_values)})
    categories = set()
    for item in items:
        row = item.get("normalized", {})
        raw = item.get("raw", {})
        value = str(row.get("category") or raw.get("original_category") or "").strip()
        if not value:
            category1 = str(raw.get("category1_name_raw") or "").strip()
            category2 = str(raw.get("category2_name_raw") or "").strip()
            value = " / ".join(part for part in (category1, category2) if part)
        if value:
            categories.add(value)

    category_mode = "single" if len(categories) == 1 else ("multiple" if len(categories) > 1 else "single")
    is_jj_newbie_collection = platform == "jjwxc" and "\u65b0\u624b\u91d1\u699c" in rank_name and len(categories) > 1
    explicit_total = "\u603b\u699c" in rank_name or any("\u603b\u699c" in v for v in rank_types)
    explicit_scope_values = {str(row.get("rank_scope") or "").strip()
                             for row in raw_rows if str(row.get("rank_scope") or "").strip()}
    explicit_scope = _canonical_rank_scope(next(iter(explicit_scope_values))) if len(explicit_scope_values) == 1 else ""
    if len(explicit_scope_values) > 1:
        conflicts.append({"field": "rank_scope", "csv_values": sorted(explicit_scope_values)})
    if explicit_scope:
        rank_scope = explicit_scope
        if rank_scope == "total":
            platform_category = "不适用"
        elif rank_scope == "category":
            platform_category = next(iter(categories)) if len(categories) == 1 else ("不适用" if len(categories) > 1 else "")
        else:
            platform_category = ""
    elif explicit_total:
        rank_scope, platform_category = "total", "不适用"
    elif is_jj_newbie_collection:
        rank_scope, platform_category, category_mode = "category", "", "multiple"
    elif categories and len(categories) == 1:
        rank_scope = "category"
        platform_category = next(iter(categories))
        category_mode = "single"
    else:
        rank_scope, platform_category = "", ""

    if explicit_total:
        category_mode = "not_applicable"
    return {"rank_name": rank_name, "rank_category": rank_category, "rank_scope": rank_scope,
            "channel": channel, "platform_category": platform_category, "category_mode": category_mode,
            "raw_channel_values": sorted({str(row.get("rank_channel") or row.get("channel") or "").strip()
                                           for row in normalized if str(row.get("rank_channel") or row.get("channel") or "").strip()}),
            "raw_rank_name": sorted(raw_names), "raw_rank_type": sorted(rank_types),
            "raw_rank_codes": rank_codes, "raw_rank_urls": rank_urls,
            "conflicts": conflicts,
            "needs_confirmation": [key for key, value in (("rank_name", rank_name), ("rank_category", rank_category),
                ("rank_scope", rank_scope), ("channel", channel), ("platform_category", platform_category)) if not value and not (key == "platform_category" and category_mode == "multiple")]}


def _canonical_rank_scope(value: Any) -> str:
    aliases = {"total": "total", "全站总榜": "total", "总榜": "total", "全站": "total", "all": "total",
               "category": "category", "题材分类榜": "category", "分类榜": "category", "频道榜": "category",
               "其他/未知": "other"}
    return aliases.get(str(value or "").strip(), "")


def _explicit_csv_channels(raw_rows: list[dict[str, Any]] | None) -> set[str]:
    channels: set[str] = set()
    for row in raw_rows or []:
        mapping = _header_mapping(list(row.keys()))
        header = mapping.get("rank_channel") or mapping.get("channel")
        raw_value = row.get(header) if header else None
        if str(raw_value or "").strip():
            channels.add(_canonical_channel(raw_value) or "unknown")
    return channels


def _canonical_channel(value: Any) -> str:
    aliases = {"male": "male", "\u7537\u9891": "male", "\u7537\u751f": "male",
               "female": "female", "\u5973\u9891": "female", "\u5973\u751f": "female",
               "all": "all", "\u5168\u7ad9": "all", "\u5168\u7ad9\u6df7\u5408\u9891\u9053": "all", "\u6df7\u5408": "all",
               "unknown": "unknown", "\u672a\u77e5": "unknown", "\u672a\u77e5/\u5f85\u786e\u8ba4": "unknown", "\u5f85\u786e\u8ba4": "unknown"}
    return aliases.get(str(value or "").strip(), "")


MANUAL_CLASSIFICATION_SOURCES = {"manual_user", "manual_confirmed", "user_confirmed"}


def resolve_work_channel(platform: str, platform_work_id: str,
                         rank_records: list[dict[str, Any]] | None,
                         existing_channel: str | None = None,
                         manual_confirmation: dict[str, Any] | None = None) -> dict[str, Any]:
    """Resolve a work channel from manual confirmation, rank facts, then dictionary fallback.

    Rank scope and board names are evidence only; neither participates in the vote.
    The function is pure so import, list, export and historical preview share rules.
    """
    records = list(rank_records or [])
    channels = {_canonical_channel(row.get("channel")) for row in records}
    channels.discard("")
    votes = channels & {"male", "female"}
    opposite = False
    manual_channel = _canonical_channel((manual_confirmation or {}).get("channel"))
    if manual_channel not in {"male", "female"}:
        manual_channel = ""
    if manual_channel:
        opposite = bool(votes - {manual_channel})
        resolved = manual_channel
        status = "conflict" if opposite else "confirmed"
        source = "manual"
    elif len(votes) > 1:
        resolved, status, source = "unknown", "conflict", "rank_metadata_consensus"
    elif len(votes) == 1:
        resolved, status, source = next(iter(votes)), "inferred", "rank_metadata_consensus"
    elif records:
        # A work seen only on all/unknown/empty-channel boards has no board-level vote.
        resolved, status, source = "unknown", "pending", "unknown"
    else:
        fallback = _canonical_channel(existing_channel)
        if fallback in {"male", "female"}:
            resolved, status, source = fallback, "inferred", "dictionary_rule"
        else:
            resolved, status, source = "unknown", "pending", "unknown"

    evidence = {
        "platform": platform,
        "platform_work_id": str(platform_work_id),
        "rank_record_count": len(records),
        "rank_channels": sorted(channels),
        "source": source,
    }
    if manual_channel:
        evidence["manual_confirmation"] = {
            "channel": manual_channel,
            "classified_at": (manual_confirmation or {}).get("classified_at"),
            "evidence": (manual_confirmation or {}).get("evidence"),
        }
    if records:
        evidence["rank_records"] = [
            {key: row.get(key) for key in ("rank_appearance_id", "board_name", "channel", "rank_scope", "batch_id", "import_id")}
            for row in records
        ]
    conflict_rows = []
    if status == "conflict":
        conflict_rows = [dict(row) for row in records
                         if _canonical_channel(row.get("channel")) in ({"male", "female"} - ({manual_channel} if manual_channel else set()))
                         or (not manual_channel and _canonical_channel(row.get("channel")) in votes)]
    return {
        "resolved_channel": resolved,
        "channel_status": status,
        "channel_source": source,
        "channel_evidence": evidence,
        "conflict_details": conflict_rows,
    }


def _resolve_work_channel_json(platform: str, platform_work_id: str, rank_records_json: str,
                               existing_channel: str | None, manual_json: str | None) -> str:
    """Expose the shared channel resolver to read-only SQLite views."""
    try:
        rank_records = json.loads(rank_records_json or "[]")
    except (TypeError, ValueError):
        rank_records = []
    try:
        manual = json.loads(manual_json) if manual_json else None
    except (TypeError, ValueError):
        manual = None
    result = resolve_work_channel(platform, platform_work_id, rank_records,
                                  existing_channel, manual)
    return json.dumps({key: result[key] for key in
                       ("resolved_channel", "channel_status", "channel_source")}, ensure_ascii=False)


def normalize_rank_channel_value(value: Any) -> str:
    """Normalize explicit CSV board-channel vocabulary to the storage code."""
    return _canonical_channel(value)


def _url_work_id(platform: str, value: Any) -> str | None:
    """Extract a platform's canonical source ID from its work URL, if present."""
    url = str(value or "").strip()
    patterns = {
        "fanqie": r"/page/(\d+)(?:[/?#]|$)",
        "qidian": r"/book/(\d+)(?:[/?#]|$)",
        "qimao": r"/shuku/(\d+)(?:[/?#]|$)",
        "jjwxc": r"[?&]novelid=(\d+)(?:&|$)",
    }
    match = re.search(patterns.get(platform, r"(?!)"), url, re.I)
    return match.group(1) if match else None


def _id_validation_error(platform: str, work_id: Any, work_url: Any) -> str | None:
    value = str(work_id or "").strip()
    if not value:
        return "作品 ID 为空"
    if re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)[eE][+-]?\d+", value):
        return "作品 ID 为科学计数法文本，拒绝导入以避免精度丢失"
    url_id = _url_work_id(platform, work_url)
    if url_id and value != url_id:
        return f"作品 ID 与 URL 不一致（CSV={value}，URL={url_id}）"
    return None


def _normalized_serial_status(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "未知"
    if any(token in raw for token in ("已完结", "完结", "完本")):
        return "已完结"
    if any(token in raw for token in ("暂停", "停更")):
        return "暂停"
    if any(token in raw for token in ("连载", "更新中")):
        return "连载中"
    return raw


def _is_valid_capture_timestamp(value: Any) -> bool:
    """Return whether a value is a parseable ISO date or datetime."""
    text = str(value or "").strip()
    if not text:
        return False
    try:
        datetime.fromisoformat(text.replace("Z", "+00:00"))
        return True
    except ValueError:
        try:
            date.fromisoformat(text)
            return True
        except ValueError:
            return False


def _decode_csv(content: bytes) -> tuple[str, str]:
    if content.startswith(b"\xef\xbb\xbf"):
        try:
            return content.decode("utf-8-sig", errors="strict"), "UTF-8 BOM"
        except UnicodeDecodeError:
            pass
    try:
        return content.decode("utf-8", errors="strict"), "UTF-8"
    except UnicodeDecodeError:
        pass
    try:
        return content.decode("gb18030", errors="strict"), "GB18030"
    except UnicodeDecodeError:
        pass
    raise ValueError("CSV_ENCODING_UNRECOGNIZED")


def _read_file(name: str, content: bytes) -> list[tuple[str, list[dict[str, Any]]]]:
    suffix = Path(name).suffix.casefold()
    if suffix == ".csv":
        text, _ = _decode_csv(content)
        reader = csv.DictReader(io.StringIO(text), strict=True)
        return [("CSV", [dict(r) for r in reader])]
    if suffix in (".xlsx", ".xlsm"):
        wb = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        result = []
        for ws in wb.worksheets:
            rows = ws.iter_rows(values_only=True)
            headers = next(rows, None)
            if not headers: continue
            names = [str(x).strip() if x is not None else "" for x in headers]
            records = [dict(zip(names, row)) for row in rows if any(v is not None for v in row)]
            result.append((ws.title, records))
        return result
    if suffix == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise ValueError("读取 .xls 需要安装 xlrd；请运行 pip install xlrd 或另存为 .xlsx/CSV") from exc
        workbook = xlrd.open_workbook(file_contents=content)
        result = []
        for sheet in workbook.sheets():
            if sheet.nrows == 0: continue
            headers = [str(x).strip() for x in sheet.row_values(0)]
            records = [dict(zip(headers, sheet.row_values(row_no))) for row_no in range(1, sheet.nrows)
                       if any(value not in (None, "") for value in sheet.row_values(row_no))]
            result.append((sheet.name, records))
        return result
    raise ValueError("仅支持 .xlsx、.xlsm、.xls 和 .csv")


def preview_file(filename: str, content: bytes, platform: str | None = None,
                 field_mapping: dict[str, str] | None = None) -> dict[str, Any]:
    """Parse and validate a file without writing business data."""
    source_encoding = _decode_csv(content)[1] if Path(filename).suffix.casefold() == ".csv" else "Excel worksheet (Unicode)"
    sheets = _read_file(filename, content)
    if not sheets:
        raise ValueError("未发现包含表头的工作表")
    headers = list(sheets[0][1][0].keys()) if sheets[0][1] else []
    detected, evidence = _detect_platform(filename, headers, sheets[0][1])
    requested_platform = platform
    has_declared_code = any(str(row.get("platform_code") or "").strip() for row in sheets[0][1])
    if platform:
        if platform not in PLATFORM_NAMES:
            raise ValueError("请选择有效的平台")
        if not has_declared_code:
            detected, evidence = platform, "用户明确选择平台"
    if not detected:
        raise ValueError("无法识别平台，请明确选择平台")
    items, mappings, warnings, blocking_issues = [], [], [], []
    blocking_row_keys = set()
    if requested_platform and has_declared_code and requested_platform != detected:
        warnings.append(f"所选平台 {requested_platform} 与 CSV platform_code 识别结果 {detected} 不同；按 CSV 字段处理")
    seen = set()
    quality_check = {"work_id_missing_count": 0, "work_id_format_error_count": 0,
                     "duplicate_work_id_count": 0, "title_missing_count": 0,
                     "author_missing_count": 0, "url_missing_count": 0, "url_invalid_count": 0,
                     "category_missing_count": 0, "description_missing_count": 0,
                     "word_count_missing_count": 0, "word_count_invalid_count": 0,
                     "serial_status_missing_count": 0, "board_missing_count": 0,
                     "rank_missing_count": 0, "rank_invalid_count": 0,
                     "tags_missing_count": 0, "tags_invalid_count": 0, "metric_invalid_count": 0}
    for sheet, rows in sheets:
        fields = list(rows[0].keys()) if rows else []
        mapping = _header_mapping(fields, field_mapping)
        if "work_id" not in mapping:
            message = f"{sheet}: \u7f3a\u5c11\u5fc5\u8981\u5b57\u6bb5\uff1a\u4f5c\u54c1 ID"
            warnings.append(message)
            blocking_issues.append(message)
        mappings.append({"sheet": sheet, "headers": fields, "mapping": mapping,
                         "unmapped_columns": [field for field in fields if field not in mapping.values()]})
        for row_no, raw in enumerate(rows, 2):
            normalized = {key: raw.get(header) for key, header in mapping.items()}
            if detected == "jjwxc":
                for metric_code in JJWXC_INTEGER_METRICS:
                    value = raw.get(mapping.get(metric_code, metric_code))
                    if value is None or not str(value).strip():
                        continue
                    try:
                        _parse_integer_metric(value)
                    except ValueError:
                        quality_check["metric_invalid_count"] += 1
                        issue = f"{sheet} row {row_no}: invalid integer metric {metric_code}"
                        warnings.append(issue); blocking_issues.append(issue); blocking_row_keys.add((sheet, row_no))
            work_id = str(normalized.get("work_id") or "").strip()
            id_error = _id_validation_error(detected, work_id, normalized.get("work_url"))
            if not work_id:
                quality_check["work_id_missing_count"] += 1
            elif id_error:
                quality_check["work_id_format_error_count"] += 1
            if id_error:
                message = f"{sheet} 第{row_no}行：{id_error}"
                warnings.append(message)
                blocking_issues.append(message)
                blocking_row_keys.add((sheet, row_no))
            elif work_id in seen:
                quality_check["duplicate_work_id_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：文件内重复作品ID {work_id}（榜单记录仍会保留）")
            else: seen.add(work_id)
            if not normalized.get("title"):
                quality_check["title_missing_count"] += 1
                message = f"{sheet} 第{row_no}行：书名为空，无法可靠识别作品"
                warnings.append(message); blocking_issues.append(message)
                blocking_row_keys.add((sheet, row_no))
            if not str(normalized.get("author") or "").strip():
                quality_check["author_missing_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：作者为空")
            url = str(normalized.get("work_url") or "").strip()
            if not url:
                quality_check["url_missing_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：作品链接缺失")
            elif not re.match(r"^https?://\S+$", url, re.I):
                quality_check["url_invalid_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：作品链接格式异常")
            if not str(normalized.get("category") or "").strip():
                quality_check["category_missing_count"] += 1
            word_count = str(normalized.get("word_count") or "").strip()
            if not word_count:
                quality_check["word_count_missing_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：字数缺失")
            elif not re.fullmatch(r"\d+(?:\.\d+)?", word_count.replace(",", "")):
                quality_check["word_count_invalid_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：字数字段格式异常")
            if not str(normalized.get("serial_status") or "").strip():
                quality_check["serial_status_missing_count"] += 1
            if not str(normalized.get("board") or "").strip():
                quality_check["board_missing_count"] += 1
            rank_text = str(normalized.get("rank") or "").strip()
            if not rank_text:
                quality_check["rank_missing_count"] += 1
            elif not rank_text.isdigit() or int(rank_text) < 1:
                quality_check["rank_invalid_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：榜单排名格式异常")
            if not str(normalized.get("description") or "").strip():
                quality_check["description_missing_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：作品简介缺失")
            if not str(normalized.get("tags") or "").strip():
                quality_check["tags_missing_count"] += 1
                warnings.append(f"{sheet} 第{row_no}行：原始标签缺失")
            for field, label in (("serial_status", "连载状态"), ("category", "原始分类"),
                                 ("rank", "榜单排名"), ("captured_at", "采集时间")):
                if not str(normalized.get(field) or "").strip():
                    warnings.append(f"{sheet} 第{row_no}行：必要字段 {label} 为空")
            if str(normalized.get("captured_at") or "").strip() and not _is_valid_capture_timestamp(normalized["captured_at"]):
                warnings.append(f"{sheet} 第{row_no}行：采集时间格式异常，日期待核验；原值将保留且不参与有效日期统计")
            tags_value = normalized.get("tags")
            if tags_value not in (None, ""):
                try:
                    parsed_tags = json.loads(str(tags_value))
                    if not isinstance(parsed_tags, list) or any(not isinstance(tag, str) for tag in parsed_tags):
                        raise ValueError("标签 JSON 必须是字符串数组")
                except (json.JSONDecodeError, ValueError) as exc:
                    quality_check["tags_invalid_count"] += 1
                    warnings.append(f"{sheet} 第{row_no}行：标签格式异常：{exc}")
                    blocking_issues.append(f"{sheet} 第{row_no}行：标签格式异常")
                    blocking_row_keys.add((sheet, row_no))
            row_platform = str(raw.get("platform_code") or "").strip().casefold()
            mapped_platform = {"jinjiang": "jjwxc", "jjwxc": "jjwxc"}.get(row_platform, row_platform)
            if row_platform and mapped_platform not in PLATFORM_NAMES:
                issue = f"{sheet} row {row_no}: unsupported platform_code={row_platform}"
                warnings.append(issue); blocking_issues.append(issue); blocking_row_keys.add((sheet, row_no))
            elif row_platform and mapped_platform != detected:
                issue = f"{sheet} row {row_no}: platform_code={row_platform} does not match detected platform {detected}"
                warnings.append(issue); blocking_issues.append(issue); blocking_row_keys.add((sheet, row_no))
            author = str(normalized.get("author") or "")
            if platform == "qimao" and len(author) > 80:
                warnings.append(f"{sheet} 第{row_no}行：作者字段疑似混入页面导航/作品信息，请核对原始值")
            items.append({"sheet": sheet, "source_row": row_no, "raw": raw, "normalized": normalized})
    existing_ids = set()
    candidate_ids = sorted({str(item["normalized"].get("work_id") or "").strip() for item in items if item["normalized"].get("work_id")})
    if items:
        try:
            db = connect()
            existing_ids = {str(row[0]) for row in db.execute(
                "SELECT platform_work_id FROM works WHERE platform=? AND platform_work_id IN (" +
                ",".join("?" for _ in candidate_ids) + ")", (detected, *candidate_ids)
            )} if candidate_ids else set()
            db.close()
        except sqlite3.Error:
            existing_ids = set()
    unique_ids = set(candidate_ids)
    rank_keys = [(item["normalized"].get("board"), item["normalized"].get("board_type"), item["normalized"].get("category"), item["normalized"].get("rank"), item["normalized"].get("work_id")) for item in items]
    category_groups: dict[str, list[int]] = {}
    category_missing_count = 0
    category_mapping_success_count = 0
    category_mapping_failure_count = 0
    repeated_positions: dict[tuple[str, str], int] = {}
    position_categories: dict[str, set[str]] = {}
    for item in items:
        normalized = item["normalized"]
        category = str(normalized.get("category") or "").strip()
        rank = str(normalized.get("rank") or "").strip()
        if not category:
            category_missing_count += 1
            continue
        category_groups.setdefault(category, []).append(int(rank) if rank.isdigit() else 0)
        if rank:
            key = (category, rank)
            repeated_positions[key] = repeated_positions.get(key, 0) + 1
            position_categories.setdefault(rank, set()).add(category)
        if detected == "jjwxc":
            classification = classify(detected, "\u5973\u9891", category, str(normalized.get("tags") or ""), board_type=str(normalized.get("board_type") or ""), board_name=str(normalized.get("board") or ""))
            if classification.get("unified_category_l2") or classification.get("female_genre"):
                category_mapping_success_count += 1
            else:
                category_mapping_failure_count += 1
    category_distribution = [{"original_category": category, "work_count": len(positions),
                              "rank_min": min((value for value in positions if value > 0), default=None),
                              "rank_max": max((value for value in positions if value > 0), default=None)}
                             for category, positions in sorted(category_groups.items())]
    metric_fields = PLATFORM_METRIC_COLUMNS.get(detected, ())
    nonempty_metrics = {field: sum(bool(str(item["normalized"].get(field, item["raw"].get(field)) or "").strip()) for item in items) for field in metric_fields}
    field_sources = {"platform_code": "platform_code", "collected_at": "collected_at", "platform_work_id": "platform_work_id",
                     "work_url": "work_url", "title": "title", "author": "author", "channel": "channel",
                     "original_category": "original_category", "tags": "tags", "serial_status": "serial_status",
                     "rank_name": "rank_name", "rank_type": "rank_type", "rank_position": "rank_position",
                     "description": "description", "word_count": "word_count", **{name: name for name in metric_fields}}
    required_fields = ("platform_work_id",)
    optional_fields = ("description", "word_count", *metric_fields)
    field_audit = {}
    all_metric_fields = {name for names in PLATFORM_METRIC_COLUMNS.values() for name in names}
    for field_name, source_name in field_sources.items():
        applicable = field_name not in all_metric_fields or field_name in metric_fields
        present_count = sum(source_name in item["raw"] for item in items)
        nonempty_count = sum(bool(str(item["raw"].get(source_name) or "").strip()) for item in items)
        parse_error_count = 0
        if field_name == "tags":
            for item in items:
                value = item["raw"].get(source_name)
                if value in (None, ""):
                    continue
                try:
                    parsed = json.loads(str(value))
                    if not isinstance(parsed, list) or any(not isinstance(tag, str) for tag in parsed):
                        parse_error_count += 1
                except (json.JSONDecodeError, TypeError):
                    parse_error_count += 1
        field_audit[field_name] = {"source_column": source_name, "applicable": applicable,
                                   "field_present": present_count == len(items), "row_count": len(items),
                                   "nonempty_count": nonempty_count, "empty_count": len(items) - nonempty_count,
                                   "parse_error_count": parse_error_count}
    not_applicable_fields = sorted({name for names in PLATFORM_METRIC_COLUMNS.values() for name in names} - set(metric_fields))
    required_field_anomaly_count = sum(field_audit[field]["empty_count"] + field_audit[field]["parse_error_count"]
                                       for field in required_fields)
    metadata_suggestion = _infer_rank_metadata(detected, items)
    raw_period_rows = [item["raw"] for item in items]
    period_resolutions = {category: resolve_rank_period(detected, category, raw_period_rows)
                          for category in RANK_METADATA_OPTIONS["rank_category"]}
    period_resolutions_by_platform = {platform_code: {
        category: resolve_rank_period(platform_code, category, [item["raw"] for item in items])
        for category in RANK_METADATA_OPTIONS["rank_category"]} for platform_code in PLATFORM_NAMES}
    period_candidates = {}
    for period_label, period_key in (("日榜", "day"), ("月榜", "month"), ("周榜", "week")):
        resolved = resolve_rank_period(detected, "", raw_period_rows, period_label)
        period_candidates[period_key] = resolved["period_code"]
    blocking_record_count = len(blocking_row_keys)
    warning_row_keys = set()
    for warning in warnings:
        match = re.search(r"\u7b2c(\d+)\u884c", warning)
        if match:
            warning_row_keys.add((warning.split("\u7b2c", 1)[0], int(match.group(1))))
    warning_record_count = len(warning_row_keys)
    return {"filename": filename, "platform": detected, "platform_name": PLATFORM_NAMES[detected],
            "platform_evidence": evidence, "encoding": source_encoding,
            "mappings": mappings, "row_count": len(items),
            "new_work_count": len(unique_ids - existing_ids), "existing_work_count": len(unique_ids & existing_ids),
            "rank_record_count": len(items), "duplicate_rank_key_count": len(rank_keys) - len(set(rank_keys)),
            "category_distribution": category_distribution, "category_missing_count": category_missing_count,
            "category_mapping_success_count": category_mapping_success_count,
            "category_mapping_failure_count": category_mapping_failure_count,
            "same_category_duplicate_rank_count": sum(count > 1 for count in repeated_positions.values()),
            "cross_category_shared_rank_count": sum(len(categories) > 1 for categories in position_categories.values()),
            "key_field_completeness": round(sum(bool(item["normalized"].get(k)) for item in items for k in ("work_id", "title", "author", "rank")) / max(1, len(items) * 4), 4),
            "metric_nonempty_counts": nonempty_metrics,
             "field_audit": field_audit, "quality_check": quality_check,
             "metadata_suggestion": metadata_suggestion, "required_fields": list(required_fields),
             "optional_fields": list(optional_fields), "not_applicable_fields": not_applicable_fields,
             "required_field_anomaly_count": required_field_anomaly_count,
             "blocking_issue_count": len(blocking_issues), "blocking_record_count": blocking_record_count, "warning_record_count": warning_record_count, "importable_record_count": max(0, len(items)-blocking_record_count), "blocking_issues": blocking_issues[:200],
            "preview": items[:15], "warnings": warnings[:200], "warning_count": len(warnings),
            "sha256": hashlib.sha256(content).hexdigest(), "period_resolutions": period_resolutions,
             "period_code_candidates": period_candidates,
            "period_resolutions_by_platform": period_resolutions_by_platform}


RANK_METADATA_OPTIONS = {
    "rank_category": ("new_book", "non_new_book"),
    "rank_scope": ("total", "category"),
    "channel": ("male", "female", "all", "unknown"),
    "period_type": ("日榜", "周榜", "月榜", "累计榜", "平台自定义", "不适用"),
}

def resolve_rank_period(platform: str, rank_category: str = '', raw_rows: list[dict[str, Any]] | None = None,
                        selected_period_type: str = '') -> dict[str, Any]:
    """Resolve period independently from the binary new-book business type."""
    rows = raw_rows or []
    period_fields = ("rank_period", "period_code", "rank_period_text", "source_period_text", "board_period", "\u699c\u5355\u5468\u671f")
    period_candidates = [str(row.get(field) or '').strip() for row in rows for field in period_fields
                         if str(row.get(field) or '').strip()]
    captured_values = []
    for row in rows:
        captured = str(row.get('collected_at') or row.get('collected_at_raw') or row.get('collected_at_utc') or '').strip()
        match = re.search(r'\d{4}-\d{2}-\d{2}', captured)
        if match:
            captured_values.append(match.group(0))
    captured_date = captured_values[0] if captured_values and len(set(captured_values)) == 1 else ''
    board_names = {str(row.get('rank_name') or row.get('board') or '').strip()
                   for row in rows if str(row.get('rank_name') or row.get('board') or '').strip()}
    board_name = next(iter(board_names)) if len(board_names) == 1 else ''
    name = board_name
    rule = None
    if platform == 'qidian':
        if '\u6708\u7968' in name:
            rule = '\u6708\u699c'
        elif '\u7b7e\u7ea6' in name and '\u65b0' in name:
            rule = '\u5468\u699c'
    elif platform == 'fanqie' and name:
        rule = '\u65e5\u699c'
    elif platform == 'qimao' and any(token in name for token in ('\u5927\u70ed', '\u65b0\u4e66')):
        rule = 'manual'
    elif platform == 'jjwxc':
        if '\u65b0\u624b\u91d1\u699c' in name:
            rule = '\u65e5\u699c'
        elif '\u6708\u699c' in name:
            rule = '\u6708\u699c'

    period_type = selected_period_type if rule in ('manual', None) else rule
    expected_formats = {"\u65e5\u699c": r"\d{4}-\d{2}-\d{2}", "\u6708\u699c": r"\d{4}-\d{2}", "\u5468\u699c": r"\d{4}-W\d{2}"}
    period_pattern = expected_formats.get(period_type)
    matching_candidates = [value for value in period_candidates if not period_pattern or re.fullmatch(period_pattern, value)]
    qimao_snapshot = platform == 'qimao' and bool(captured_date) and period_type in ('\u65e5\u699c', '\u6708\u699c')
    if qimao_snapshot:
        candidate = captured_date if period_type == '\u65e5\u699c' else captured_date[:7]
        candidate_source = 'collected_at_snapshot'
    else:
        candidate = matching_candidates[0] if matching_candidates and len(set(matching_candidates)) == 1 else ''
        candidate_source = 'csv_period' if candidate else ''
    if not candidate and captured_date and period_type == '\u65e5\u699c':
        candidate, candidate_source = captured_date, 'collected_at_snapshot'
    elif not candidate and captured_date and period_type == '\u6708\u699c':
        candidate, candidate_source = captured_date[:7], 'collected_at_snapshot'
    return {'period_type': period_type or '', 'period_type_rule': rule or 'manual',
            'period_code': candidate, 'period_code_source': candidate_source,
            'period_code_conflict': bool(not qimao_snapshot and matching_candidates and len(set(matching_candidates)) > 1),
            'raw_period_candidates': sorted(set(period_candidates)),
            'period_code_confirmed': candidate_source in ('csv_period', 'collected_at_snapshot'),
            'requires_period_type_confirmation': rule in (None, 'manual'),
            'requires_period_code_confirmation': not bool(candidate),
            'period_code_candidate_notice': '' if not candidate_source or candidate_source == 'csv_period' else
                '\u6839\u636e collected_at \u751f\u6210\u91c7\u96c6\u5feb\u7167\u5019\u9009\u5468\u671f\uff0c\u5e76\u975e\u5e73\u53f0\u7edf\u8ba1\u533a\u95f4\u3002'}


def validate_rank_metadata(metadata: dict[str, Any], platform: str | None = None,
                           raw_rows: list[dict[str, Any]] | None = None,
                           field_mapping: dict[str, str] | None = None) -> dict[str, Any]:
    values = {key: str(metadata.get(key) or "").strip() for key in (
        "platform", "rank_name", "rank_category", "rank_scope", "channel", "category_mode",
        "platform_category", "period_type", "period_code")}
    values["platform"] = values["platform"] or str(platform or "").strip()
    if values["platform"] not in PLATFORM_NAMES:
        raise ValueError("请选择有效的平台")
    values["rank_category"] = canonical_rank_category(values["rank_category"])
    if values["rank_category"] not in RANK_METADATA_OPTIONS["rank_category"]:
        raise ValueError("请选择榜单业务类型")
    values["rank_scope"] = _canonical_rank_scope(values["rank_scope"])
    values["channel"] = _canonical_channel(values["channel"])
    if not values["rank_scope"]:
        raise ValueError("请选择榜单范围")
    if values["channel"] not in RANK_METADATA_OPTIONS["channel"]:
        raise ValueError("请选择频道，并区分不适用与未知")
    csv_channels = _explicit_csv_channels(raw_rows)
    if csv_channels and (len(csv_channels) != 1 or values["channel"] not in csv_channels) and not metadata.get("channel_override_confirmed"):
        raise ValueError("CSV channel conflicts with selected channel; confirm the manual correction")
    period_rows = [dict(row) for row in (raw_rows or [])]
    if values["rank_name"]:
        period_rows = [({**row, "rank_name": values["rank_name"]}) for row in period_rows]
    resolution = resolve_rank_period(values["platform"], values["rank_category"], period_rows,
                                     selected_period_type=values["period_type"])
    if values["period_type"] not in RANK_METADATA_OPTIONS["period_type"]:
        raise ValueError("请选择统计周期类型")
    if not values["rank_name"]:
        raise ValueError("请填写人工确认的榜单名称")
    if resolution["period_code_conflict"]:
        raise ValueError("CSV 中存在多个不同的有效周期标识，请先核对")
    if resolution["period_type_rule"] not in ("manual",) and values["period_type"] != resolution["period_type_rule"]:
        raise ValueError(f"{values['platform']} 的 {values['rank_category']} 预设周期为 {resolution['period_type_rule']}")
    qimao_period_board = values["platform"] == "qimao" and any(token in values["rank_name"] for token in ("大热", "新书"))
    if qimao_period_board and values["period_type"] not in {"日榜", "月榜"}:
        raise ValueError("七猫大热榜和新书榜仅支持日榜或月榜")
    automatic_sources = ("csv_period", "collected_at_snapshot")
    auto_code_overridden = resolution["period_code_source"] in automatic_sources and values["period_code"] != resolution["period_code"]
    if auto_code_overridden and not metadata.get("period_code_confirmed"):
        raise ValueError("\u81ea\u52a8\u8bfb\u53d6\u7684\u5468\u671f\u6807\u8bc6\u5df2\u88ab\u4fee\u6539\uff0c\u8bf7\u52fe\u9009\u786e\u8ba4\u624b\u52a8\u4fee\u6539")
    if resolution["period_code_source"] not in automatic_sources and not metadata.get("period_code_confirmed"):
        raise ValueError("\u8bf7\u786e\u8ba4\u699c\u5355\u5468\u671f\u6807\u8bc6\uff1b\u65e0\u6cd5\u786e\u5b9a\u65f6\u8bf7\u52fe\u9009\u786e\u8ba4\u7559\u7a7a")
    if values["period_code"]:
        expected_format = {"日榜": r"\d{4}-\d{2}-\d{2}", "月榜": r"\d{4}-\d{2}", "周榜": r"\d{4}-W\d{2}"}.get(values["period_type"])
        if expected_format and not re.fullmatch(expected_format, values["period_code"]):
            expected_label = {"日榜": "YYYY-MM-DD", "月榜": "YYYY-MM", "周榜": "YYYY-Www"}[values["period_type"]]
            raise ValueError(f"{values['period_type']}\u5468\u671f\u6807\u8bc6\u683c\u5f0f\u5e94\u4e3a {expected_label}")
        try:
            if values["period_type"] == "日榜":
                date.fromisoformat(values["period_code"])
            elif values["period_type"] == "月榜":
                datetime.strptime(values["period_code"], "%Y-%m")
            elif values["period_type"] == "周榜":
                year_text, week_text = values["period_code"].split("-W")
                date.fromisocalendar(int(year_text), int(week_text), 1)
        except (ValueError, TypeError):
            raise ValueError("周期标识不是有效的日历日期/ISO 周") from None
    if qimao_period_board and not values["period_code"]:
        raise ValueError("七猫该榜单必须填写已确认的日/月榜周期标识")
    values["period_code_source"] = "user_confirmed" if auto_code_overridden or resolution["period_code_source"] not in automatic_sources else resolution["period_code_source"]
    values["period_code_confirmed"] = bool(metadata.get("period_code_confirmed") or resolution["period_code_source"] in automatic_sources)
    values["period_type_source"] = "platform_category_rule" if resolution["period_type_rule"] != "manual" else "user_confirmed"
    if values["rank_scope"] == "total":
        values["category_mode"] = "not_applicable"
        values["platform_category"] = "不适用"
    elif values["rank_scope"] == "category":
        if values["channel"] not in ("male", "female"):
            raise ValueError("\u5206\u7c7b\u699c\u8bf7\u9009\u62e9\u7537\u9891\u6216\u5973\u9891")
        values["category_mode"] = values["category_mode"] or "single"
        if values["category_mode"] not in ("single", "multiple"):
            raise ValueError("\u5206\u7c7b\u699c\u8bf7\u9009\u62e9\u5355\u4e00\u5206\u7c7b\u6216\u591a\u5206\u7c7b\u6a21\u5f0f")
        if values["category_mode"] == "single" and not values["platform_category"]:
            raise ValueError("\u8bf7\u586b\u5199\u5e73\u53f0\u539f\u59cb\u5206\u7c7b")
        if values["category_mode"] == "multiple":
            category_values = set()
            category_header_found = False
            for row in raw_rows or []:
                mapping = _header_mapping(list(row.keys()), field_mapping)
                header = mapping.get("category")
                category_header_found = category_header_found or bool(header)
                value = str(row.get(header) or "").strip() if header else ""
                if value:
                    category_values.add(value)
            if not category_header_found or not category_values:
                raise ValueError("\u591a\u5206\u7c7b\u6a21\u5f0f\u672a\u627e\u5230\u9010\u884c\u539f\u59cb\u5206\u7c7b\u6570\u636e")
            if values["platform"] == "jjwxc" and "\u65b0\u624b\u91d1\u699c" in values["rank_name"] and len(category_values) < 2:
                raise ValueError("\u664b\u6c5f\u65b0\u624b\u91d1\u699c\u591a\u5206\u7c7b\u6a21\u5f0f\u81f3\u5c11\u9700\u8981\u4e24\u4e2a\u5206\u7c7b")
            values["platform_category"] = ""
            values["category_values"] = sorted(category_values)
    else:
        raise ValueError("请选择总榜或分类榜")
    if not values["rank_name"]:
        raise ValueError("请填写榜单名称")
    return values


def import_confirmed(filename: str, content: bytes, platform: str, rank_metadata: dict[str, Any],
                     field_mapping: dict[str, str] | None = None) -> dict[str, Any]:
    """Commit one explicitly confirmed upload as a traceable, idempotent batch."""
    preview = preview_file(filename, content, platform, field_mapping)
    raw_rows = [row for _, records in _read_file(filename, content) for row in records]
    metadata = validate_rank_metadata(rank_metadata, platform, raw_rows, field_mapping)
    if preview["blocking_issue_count"]:
        raise ValueError("导入已阻止：存在科学计数法/URL 不一致作品 ID 或无效标签，请先修正源 CSV 并重新预览")
    db = connect()
    started = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        existing = db.execute("SELECT batch_id,status FROM import_batches WHERE platform=? AND file_sha256=?",
                              (platform, preview["sha256"])).fetchone()
        if existing and existing["status"] == "succeeded":
            return {"batch_id": existing["batch_id"], "duplicate_file": True, "appearances": 0,
                    "message": "该文件已成功导入，本次未重复写入"}
        metadata_json = json.dumps(metadata, ensure_ascii=False)
        cur = db.execute("INSERT INTO import_batches(platform,file_name,file_sha256,started_at,status,rank_metadata_json) VALUES(?,?,?,?,?,?)",
                         (platform, filename, preview["sha256"], started, "running", metadata_json))
        batch_id = cur.lastrowid
        cur = db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings,rank_metadata_json) VALUES(?,?,?,?,?,?)",
                         (filename, platform, started, 0, "[]", metadata_json))
        import_id = cur.lastrowid
        rows_written, captured, warnings = 0, None, list(preview["warnings"])
        for sheet, records in _read_file(filename, content):
            if not records: continue
            mapping = _header_mapping(list(records[0].keys()), field_mapping)
            for row_no, raw in enumerate(records, 2):
                n = {key: raw.get(header) for key, header in mapping.items()}
                s = {key: "" if value is None else str(value).strip() for key, value in n.items()}
                if platform == "qimao" and len(s.get("author", "")) > 80:
                    match = re.search(r"作者\s*[:：]\s*([^\s]+)", s["author"])
                    if match: s["author"] = match.group(1)
                work_id, title = s.get("work_id", ""), s.get("title", "")
                board = metadata["rank_name"]
                period = metadata["period_code"]
                board_type = metadata["rank_category"]
                capture = s.get("captured_at", "")
                # Legacy Qidian and other exports may only expose the raw
                # timestamp column. Fanqie captured_at_raw is a reporting
                # cutoff string and must not become the acquisition time.
                if not capture and platform != "fanqie":
                    capture = s.get("captured_at_raw", "")
                captured = captured or capture or None
                gender = _gender(platform, raw, board, s.get("category", ""), s.get("tags", ""),
                                 metadata.get("channel")) or s.get("work_gender") or None
                result = (classify(platform, gender, s.get("category", ""), s.get("tags", ""), board_type=str(s.get("board_type") or ""), board_name=str(board or "")) if platform == "jjwxc" else classify(platform, gender, s.get("category", ""), s.get("tags", ""), s.get("description", "")))
                prior_classification = None
                if work_id:
                    prior_classification = db.execute("""SELECT a.classification_json FROM appearances a
                        WHERE a.platform=? AND json_extract(a.normalized_json,'$.work_id')=?
                        ORDER BY a.appearance_id DESC LIMIT 1""", (platform, work_id)).fetchone()
                if prior_classification:
                    saved_classification = json.loads(prior_classification["classification_json"] or "{}")
                    if saved_classification.get("classification_source") in ("manual_user", "manual_confirmed", "user_confirmed"):
                        result = saved_classification
                issues = [label + "为空" for key, label in (("work_id", "作品ID"), ("title", "书名"), ("author", "作者")) if not s.get(key)]
                if metadata.get("category_mode") == "multiple" and not s.get("category"):
                    issues.append("\u539f\u59cb\u5206\u7c7b\u7f3a\u5931\uff0c\u5f85\u68c0\u67e5")
                if capture and not _is_valid_capture_timestamp(capture):
                    issues.append("采集时间格式异常，日期待核验")
                n["serial_status_raw"] = s.get("serial_status", "")
                n.update(platform=platform, platform_name=PLATFORM_NAMES[platform], gender=gender,
                         serial_status=_normalized_serial_status(s.get("serial_status")),
                         board_name=board, board_type=board_type, board_period=period,
                         captured_at=capture, captured_at_utc=s.get("captured_at", ""),
                         captured_at_raw=s.get("captured_at_raw", ""),
                         source_sheet=sheet, source_row=row_no,
                         original_category=s.get("category", ""), original_tags=s.get("tags", ""),
                         original_description=s.get("description", ""), quality_issues=issues)
                appearance_id = db.execute("INSERT INTO appearances(import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(?,?,?,?,?,?,?)",
                           (import_id, sheet, row_no, platform, json.dumps(n, ensure_ascii=False, default=str),
                            json.dumps(raw, ensure_ascii=False, default=str), json.dumps(result, ensure_ascii=False))).lastrowid
                if work_id:
                    db.execute("""INSERT INTO works(platform,platform_work_id,title,author,gender,original_category,original_tags,description,word_count,first_imported_at,updated_at,work_url)
                                  VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform,platform_work_id) DO UPDATE SET
                                  title=COALESCE(NULLIF(excluded.title,''),works.title),author=COALESCE(NULLIF(excluded.author,''),works.author),gender=COALESCE(NULLIF(excluded.gender,''),works.gender),original_category=COALESCE(NULLIF(excluded.original_category,''),works.original_category),
                                  original_tags=COALESCE(NULLIF(excluded.original_tags,''),works.original_tags),description=COALESCE(NULLIF(excluded.description,''),works.description),word_count=COALESCE(NULLIF(excluded.word_count,''),works.word_count),work_url=COALESCE(NULLIF(excluded.work_url,''),works.work_url),updated_at=excluded.updated_at""",
                               (platform, work_id, title, s.get("author"), gender, s.get("category"), s.get("tags"),
                                s.get("description"), s.get("word_count"), started, started, s.get("work_url")))
                    work_pk = db.execute("SELECT work_pk FROM works WHERE platform=? AND platform_work_id=?", (platform, work_id)).fetchone()[0]
                    row_platform_category = (s.get("category", "") if metadata.get("category_mode") == "multiple"
                                             else metadata["platform_category"])
                    if metadata.get("category_mode") == "multiple" and not row_platform_category:
                        warnings.append(f"{sheet} row {row_no}: original category is missing; mark for review")
                    db.execute("""INSERT INTO rank_appearances(work_pk,batch_id,import_id,board_name,board_type,board_period,
                        rank_category,rank_scope,channel,platform_category,period_type,period_code,platform_rank_url,platform_rank_code,
                        rank_position,captured_at,source_sheet,source_row) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (work_pk, batch_id, import_id, board, board_type, period, metadata["rank_category"],
                         metadata["rank_scope"], metadata["channel"], row_platform_category,
                         metadata["period_type"], metadata["period_code"],
                         raw.get("rank_url") or raw.get("榜单URL") or raw.get("rank_url_raw"),
                         raw.get("rank_definition_code") or raw.get("rank_code") or raw.get("榜单编码"),
                         s.get("rank"), capture, sheet, row_no))
                    channel_result = _resolve_work_channel_from_db(db, platform, work_id, gender)
                    resolved_channel = channel_result["resolved_channel"]
                    resolved_gender = "男频" if resolved_channel == "male" else "女频" if resolved_channel == "female" else None
                    if channel_result["channel_source"] != "manual":
                        result = (classify(platform, resolved_gender, s.get("category", ""), s.get("tags", ""), board_type=str(s.get("board_type") or ""), board_name=str(board or ""))
                                  if platform == "jjwxc" and resolved_gender == "\u5973\u9891" else
                                  classify(platform, resolved_gender, s.get("category", ""), s.get("tags", ""), s.get("description", "")))
                    result.update(channel_result)
                    if channel_result["channel_status"] == "conflict" and channel_result["channel_source"] != "manual" and not (platform == "jjwxc" and resolved_gender == "\u5973\u9891"):
                        result["classification_status"] = "\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838"
                        result["classification_basis"] = "\u4e0d\u540c\u6709\u6548\u699c\u5355\u9891\u9053\u8bb0\u5f55\u4e92\u76f8\u51b2\u7a81\uff0c\u9700\u4eba\u5de5\u590d\u6838\u3002"
                        result["classification_evidence"] = result["classification_basis"]
                        result["classification_state"] = "pending_review"
                    db.execute("UPDATE works SET gender=?,updated_at=? WHERE work_pk=?",
                               (resolved_gender, started, work_pk))
                    n["gender"] = resolved_gender
                    db.execute("UPDATE appearances SET normalized_json=?,classification_json=? WHERE appearance_id=?",
                               (json.dumps(n, ensure_ascii=False, default=str),
                                json.dumps(result, ensure_ascii=False), appearance_id))
                    relation_code = result.get("female_relation")
                    if resolved_channel == "female" and channel_result["channel_status"] != "conflict" and relation_code in FEMALE_RELATION_TYPES:
                        db.execute("""INSERT INTO female_relation_classifications(
                            platform,platform_work_id,relation_type,relation_status,classification_source,
                            classification_evidence,relation_rule_version,classification_dictionary_version,classified_at)
                            VALUES(?,?,?,?,?,?,?,?,?)
                            ON CONFLICT(platform,platform_work_id) DO UPDATE SET
                            relation_type=excluded.relation_type,relation_status=excluded.relation_status,
                            classification_source=excluded.classification_source,
                            classification_evidence=excluded.classification_evidence,
                            relation_rule_version=excluded.relation_rule_version,
                            classification_dictionary_version=excluded.classification_dictionary_version,
                            classified_at=excluded.classified_at
                            WHERE female_relation_classifications.classification_source NOT IN
                                ('manual_user','manual_confirmed','user_confirmed')""",
                            (platform, work_id, relation_code,
                             "uncertain" if result.get("relation_status") in ("ambiguous", "pending_review") else "confirmed",
                             result.get("female_relation_source", result.get("classification_source", "dictionary_rule")),
                             json.dumps(result.get("female_relation_evidence", {"evidence": result.get("classification_basis")}), ensure_ascii=False),
                             result.get("classification_rule_version", "unknown"),
                             result.get("classification_dictionary_version", "unknown"), started))
                    metric_columns = PLATFORM_METRIC_COLUMNS.get(platform, ())
                    for metric_code in metric_columns:
                        raw_value = raw.get(mapping.get(metric_code, metric_code))
                        if raw_value is None and platform == "qidian":
                            aliases = {"total_recommend": "总推荐", "weekly_recommend": "周推荐", "monthly_tickets": "本月票数",
                                       "monthly_ticket_rank": "月票排名", "weekly_reward_people": "本周打赏人数",
                                       "update_time": "更新时间", "latest_chapter": "最新章节"}
                            raw_value = raw.get(aliases.get(metric_code, ""))
                        text_value = str(raw_value).strip() if raw_value is not None else ""
                        number_value = None
                        if metric_code in JJWXC_INTEGER_METRICS:
                            number_value = _parse_integer_metric(text_value)
                        elif metric_code not in ("update_time", "latest_chapter", "reading_count_raw", "category1_name_raw", "category2_name_raw") and text_value:
                            try: number_value = str(int(text_value.replace(",", "")))
                            except ValueError: pass
                        db.execute("INSERT INTO platform_metrics(appearance_id,platform,metric_code,raw_value,numeric_value) VALUES(?,?,?,?,?)",
                                   (appearance_id, platform, metric_code, text_value or None, number_value))
                rows_written += 1
        completed = datetime.now().astimezone().isoformat(timespec="seconds")
        db.execute("UPDATE imports SET row_count=?,warnings=? WHERE import_id=?", (rows_written, json.dumps(warnings, ensure_ascii=False), import_id))
        db.execute("UPDATE import_batches SET completed_at=?,captured_at=?,success_count=?,failed_count=?,status='succeeded' WHERE batch_id=?",
                   (completed, captured, rows_written, len(warnings), batch_id))
        db.commit()
        return {"batch_id": batch_id, "import_id": import_id, "file_name": filename,
                "platform": platform, "appearances": rows_written, "warnings": warnings[:100],
                "warning_count": len(warnings), "duplicate_file": False}
    except Exception as exc:
        db.rollback()
        db.execute("INSERT OR IGNORE INTO import_batches(platform,file_name,file_sha256,started_at,completed_at,status,error_message) VALUES(?,?,?,?,?,'failed',?)",
                   (platform, filename, preview["sha256"], started,
                    datetime.now().astimezone().isoformat(timespec="seconds"), str(exc)))
        db.commit()
        raise
    finally:
        db.close()


def import_files(files: list[tuple[str, bytes]]) -> dict[str, Any]:
    summaries = []
    seen_ids: dict[tuple[str, str], int] = {}
    seen_titles: dict[tuple[str, str, str], int] = {}
    db = connect()
    try:
        for previous in db.execute("SELECT appearance_id,platform,normalized_json FROM appearances"):
            previous_record = json.loads(previous["normalized_json"])
            previous_id = previous_record.get("work_id")
            if previous_id:
                seen_ids[(previous["platform"], str(previous_id))] = int(previous["appearance_id"])
        for filename, content in files:
            sheets = _read_file(filename, content)
            if not sheets: raise ValueError(f"{filename}: \u672a\u53d1\u73b0\u6709\u8868\u5934\u7684\u5de5\u4f5c\u8868")
            first_headers = list(sheets[0][1][0].keys()) if sheets[0][1] else []
            platform, evidence = _detect_platform(filename, first_headers, sheets[0][1])
            if not platform:
                raise ValueError(f"{filename}: \u65e0\u6cd5\u8bc6\u522b\u5e73\u53f0\uff1b\u8bf7\u5728\u6587\u4ef6\u540d\u6216\u5e73\u53f0\u5217\u4e2d\u6807\u660e\u5e73\u53f0\u540e\u91cd\u8bd5")
            imported_at = datetime.now().astimezone().isoformat(timespec="seconds")
            warnings = []
            cur = db.execute("INSERT INTO imports(file_name,platform,imported_at,row_count,warnings) VALUES(?,?,?,?,?)", (filename, platform, imported_at, 0, "[]"))
            import_id = cur.lastrowid
            count = 0
            for sheet_name, records in sheets:
                if not records: continue
                headers = list(records[0].keys())
                mapping = _header_mapping(headers)
                if "title" not in mapping: raise ValueError(f"{filename}/{sheet_name}: \u65e0\u6cd5\u8bc6\u522b\u4e66\u540d\u5217\uff1b\u8bf7\u68c0\u67e5\u8868\u5934")
                if not mapping: raise ValueError(f"{filename}/{sheet_name}: \u65e0\u6cd5\u8bc6\u522b\u4efb\u4f55\u5b57\u6bb5")
                for row_no, raw in enumerate(records, start=2):
                    norm = {key: raw.get(header) for key, header in mapping.items()}
                    strings = {k: "" if v is None else str(v) for k, v in norm.items()}
                    board = strings.get("board", "") or Path(filename).stem
                    if platform == "qimao":
                        strings["board"] = Path(filename).stem
                        board = strings["board"]
                    if "board_type" in mapping and strings.get("board_type", "").startswith("20"):
                        strings["board_type"] = ""
                    if not strings.get("board_type") and "\u6708\u699c" in board:
                        strings["board_type"] = "\u6708\u699c"
                    if not strings.get("board_type") and ("\u70ed\u699c" in board or "\u5927\u70ed" in board):
                        strings["board_type"] = "\u70ed\u699c"
                    work_id_value = strings.get("work_id", "").strip()
                    cat = strings.get("category", "")
                    tags = strings.get("tags", "")
                    channel_value = strings.get("rank_channel") or strings.get("channel") or strings.get("work_gender")
                    gender = _gender(platform, raw, board, cat, tags, channel_value) or strings.get("work_gender") or None
                    classification = (classify(platform, gender, cat, tags,
                                               board_type=str(strings.get("board_type") or ""), board_name=str(board or ""))
                                      if platform == "jjwxc" else
                                      classify(platform, gender, cat, tags, strings.get("description", "")))
                    if work_id_value:
                        prior = db.execute("SELECT classification_json FROM appearances WHERE platform=? AND json_extract(normalized_json,'$.work_id')=? ORDER BY appearance_id DESC LIMIT 1", (platform, work_id_value)).fetchone()
                        if prior:
                            saved = json.loads(prior["classification_json"] or "{}")
                            if saved.get("classification_source") in ("manual_user", "manual_confirmed", "user_confirmed"): classification = saved
                    issues = []
                    if not strings.get("work_id"): issues.append("\u4f5c\u54c1ID\u4e3a\u7a7a")
                    if not strings.get("title"): issues.append("\u4e66\u540d\u7f3a\u5931")
                    if not strings.get("author"): issues.append("\u4f5c\u8005\u7f3a\u5931")
                    if not strings.get("description"): issues.append("\u7b80\u4ecb\u7f3a\u5931")
                    identity = (platform, work_id_value)
                    if work_id_value and identity in seen_ids:
                        issues.append(f"\u540c\u5e73\u53f0\u91cd\u590d\u4f5c\u54c1ID\uff08\u9996\u6b21\u51fa\u73b0\u8bb0\u5f55\u5e8f\u53f7 {seen_ids[identity]}\uff09\uff1b\u672c\u6761\u699c\u5355\u8bb0\u5f55\u4ecd\u4fdd\u7559")
                    elif work_id_value:
                        seen_ids[identity] = count + 1
                    if not cat: issues.append("原始分类为空")
                    if not strings.get("board_type"): issues.append("榜单类型未识别")
                    if issues: warnings.extend(f"{sheet_name} \u7b2c{row_no}\u884c\uff1a{x}" for x in issues)
                    norm.update(platform=platform, platform_name=PLATFORM_NAMES[platform], gender=gender or strings.get("gender"),
                                board_name=board, source_sheet=sheet_name, source_row=row_no,
                                original_category=cat, original_tags=tags, original_description=strings.get("description", ""),
                                quality_issues=issues)
                    if work_id_value:
                        db.execute("""INSERT INTO works(platform,platform_work_id,title,author,gender,original_category,original_tags,description,word_count,first_imported_at,updated_at,work_url)
                            VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(platform,platform_work_id) DO UPDATE SET
                            title=COALESCE(NULLIF(excluded.title,''),works.title),author=COALESCE(NULLIF(excluded.author,''),works.author),gender=COALESCE(NULLIF(excluded.gender,''),works.gender),
                            original_category=COALESCE(NULLIF(excluded.original_category,''),works.original_category),original_tags=COALESCE(NULLIF(excluded.original_tags,''),works.original_tags),
                            description=COALESCE(NULLIF(excluded.description,''),works.description),word_count=COALESCE(NULLIF(excluded.word_count,''),works.word_count),work_url=COALESCE(NULLIF(excluded.work_url,''),works.work_url),updated_at=excluded.updated_at""",
                            (platform,work_id_value,strings.get("title"),strings.get("author"),gender,cat,tags,strings.get("description"),strings.get("word_count"),imported_at,imported_at,strings.get("work_url")))
                    db.execute("INSERT INTO appearances(import_id,sheet_name,source_row,platform,normalized_json,raw_json,classification_json) VALUES(?,?,?,?,?,?,?)",
                               (import_id, sheet_name, row_no, platform, json.dumps(norm, ensure_ascii=False, default=str), json.dumps(raw, ensure_ascii=False, default=str), json.dumps(classification, ensure_ascii=False)))
                    relation_code = classification.get("female_relation")
                    if work_id_value and gender == "女频" and relation_code in FEMALE_RELATION_TYPES:
                        db.execute("""INSERT INTO female_relation_classifications(platform,platform_work_id,relation_type,relation_status,classification_source,classification_evidence,relation_rule_version,classification_dictionary_version,classified_at)
                            VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT(platform,platform_work_id) DO UPDATE SET
                            relation_type=excluded.relation_type,relation_status=excluded.relation_status,classification_source=excluded.classification_source,
                            classification_evidence=excluded.classification_evidence,relation_rule_version=excluded.relation_rule_version,
                            classification_dictionary_version=excluded.classification_dictionary_version,classified_at=excluded.classified_at
                            WHERE female_relation_classifications.classification_source NOT IN ('manual_user','manual_confirmed','user_confirmed')""",
                            (platform,work_id_value,relation_code,"uncertain" if classification.get("relation_status") in ("ambiguous","pending_review") else "confirmed",
                             classification.get("female_relation_source",classification.get("classification_source","dictionary_rule")),
                             json.dumps(classification.get("female_relation_evidence", {"evidence":classification.get("classification_basis")}),ensure_ascii=False),
                             classification.get("classification_rule_version","unknown"),classification.get("classification_dictionary_version","unknown"),imported_at))
                    count += 1
            db.execute("UPDATE imports SET row_count=?,warnings=? WHERE import_id=?", (count, json.dumps(warnings, ensure_ascii=False), import_id))
            summaries.append({"import_id": import_id, "file_name": filename, "platform": platform, "sheets": len(sheets), "appearances": count, "warnings": warnings[:100], "warning_count": len(warnings)})
            logger.info("Imported %s: platform=%s appearances=%d", filename, platform, count)
        db.commit()
    except Exception:
        db.rollback(); logger.exception("Classification import failed"); raise
    finally:
        db.close()
    return {"imports": summaries, "overview": overview()}


def _all_rows() -> list[dict[str, Any]]:
    db = connect()
    try:
        records = db.execute("SELECT a.appearance_id,a.import_id,i.file_name,a.sheet_name,a.source_row,a.normalized_json,a.raw_json,a.classification_json FROM appearances a JOIN imports i USING(import_id) ORDER BY a.appearance_id DESC").fetchall()
        out=[]
        for r in records:
            item=json.loads(r["normalized_json"]); item.update(json.loads(r["classification_json"]))
            item["board_type"] = canonical_rank_category(item.get("board_type")) or item.get("board_type")
            item.update(appearance_id=r["appearance_id"], import_id=r["import_id"], source_file=r["file_name"], source_sheet=r["sheet_name"], source_row=r["source_row"], raw_fields=json.loads(r["raw_json"]))
            out.append(item)
        if out:
            ids = [item["appearance_id"] for item in out]
            metric_rows = db.execute(
                "SELECT appearance_id,metric_code,raw_value,numeric_value FROM platform_metrics WHERE appearance_id IN (" +
                ",".join("?" for _ in ids) + ")", ids,
            ).fetchall()
            metrics_by_appearance: dict[int, dict[str, dict[str, Any]]] = {}
            for metric in metric_rows:
                metrics_by_appearance.setdefault(metric["appearance_id"], {})[metric["metric_code"]] = {
                    "raw_value": metric["raw_value"], "numeric_value": metric["numeric_value"]}
            for item in out:
                item["platform_metrics"] = metrics_by_appearance.get(item["appearance_id"], {})
        return out
    finally: db.close()


def import_metrics(import_id: int) -> dict[str, int]:
    """Return per-file counts without conflating works and ranking appearances."""
    db = connect()
    try:
        rows = db.execute(
            "SELECT platform,normalized_json,classification_json FROM appearances WHERE import_id=?",
            (import_id,),
        ).fetchall()
        identities: set[tuple[str, str]] = set()
        counts = {label: 0 for label in dictionary()["statuses"].values()}
        counts["duplicate_warning_count"] = 0
        for row in rows:
            normalized = json.loads(row["normalized_json"])
            result = json.loads(row["classification_json"])
            work_id = normalized.get("work_id")
            identity = str(work_id) if work_id else f"title:{normalized.get('title') or ''}|{normalized.get('author') or ''}"
            identities.add((row["platform"], identity))
            status = result.get("classification_status")
            if status in counts:
                counts[status] += 1
            counts["duplicate_warning_count"] += sum(
                "重复作品ID" in issue or "Duplicate platform work ID" in issue
                for issue in normalized.get("quality_issues", [])
            )
        return {"appearance_count": len(rows), "unique_work_count": len(identities), **counts}
    finally:
        db.close()


def _filtered(filters: dict[str, str | None] | None = None) -> list[dict[str, Any]]:
    filters=filters or {}; rows=_all_rows(); q=(filters.get("q") or "").casefold()
    for key in ("platform", "gender", "unified_category_l1", "unified_category_l2", "board_type", "classification_status"):
        val=filters.get(key)
        if val:
            expected = canonical_rank_category(val) if key == "board_type" else ""
            rows=[r for r in rows if str(r.get(key) or "")== (expected or val)]
    if q: rows=[r for r in rows if q in str(r.get("title") or "").casefold()]
    return rows


def overview() -> dict[str, Any]:
    status_labels=dictionary()["statuses"]; db=_connect_export_readonly()
    try:
        rows=db.execute("SELECT platform,normalized_json,classification_json FROM appearances").fetchall()
        imports=[dict(r) for r in db.execute("SELECT import_id,file_name,platform,imported_at,row_count,warnings FROM imports ORDER BY import_id DESC")]
    finally: db.close()
    counts={p:sum(r["platform"]==p for r in rows) for p in PLATFORM_NAMES}
    identities=set()
    for row in rows:
        normalized=json.loads(row["normalized_json"] or "{}")
        identity=normalized.get("work_id") or ("title:"+str(normalized.get("title") or "")+"|"+str(normalized.get("author") or ""))
        identities.add((row["platform"],str(identity)))
    classified=unclassified=review=0
    for row in rows:
        status=json.loads(row["classification_json"] or "{}").get("classification_status")
        classified+=status==status_labels["matched"]
        unclassified+=status==status_labels["pending"]
        review+=status==status_labels["manual_review"]
    return {"import_file_count":len(imports),"unique_work_count":len(identities),"appearance_count":len(rows),"classified_count":classified,"unclassified_count":unclassified,"review_count":review,"platform_counts":counts,"imports":[{**i,"warnings":json.loads(i["warnings"])} for i in imports]}


def list_rows(filters: dict[str, str | None] | None = None, limit: int = 1000, offset: int = 0) -> dict[str, Any]:
    rows=_filtered(filters); return {"total":len(rows),"items":rows[offset:offset+limit],"filters":{k:sorted({str(r[k]) for r in _all_rows() if r.get(k)}) for k in ("platform","gender","unified_category_l1","unified_category_l2","board_type","classification_status")}}


def _latest_work_classification_sql() -> str:
    """Shared work view calls the same Python resolver used during import and preview."""
    return """WITH rank_votes AS (
        SELECT work_pk,
               json_group_array(json_object('rank_appearance_id',rank_appearance_id,'board_name',board_name,
                   'channel',channel,'rank_scope',rank_scope,'batch_id',batch_id,'import_id',import_id)) rank_records_json
        FROM rank_appearances GROUP BY work_pk
    ), resolved AS MATERIALIZED (
        SELECT w.work_pk,w.platform,w.platform_work_id,w.title,w.author,w.gender,w.original_category,w.word_count,
               w.updated_at,a.classification_json,a.normalized_json,a.appearance_id,
               fr.relation_type,fr.relation_status,fr.classification_source,fr.classification_evidence,
               fr.relation_rule_version,fr.classification_dictionary_version,fr.classified_at AS relation_classified_at,
               resolve_work_channel_json(w.platform,w.platform_work_id,COALESCE(rv.rank_records_json,'[]'),
                 CASE WHEN w.gender='\u7537\u9891' THEN 'male' WHEN w.gender='\u5973\u9891' THEN 'female'
                      WHEN json_extract(a.classification_json,'$.channel') IN ('male','female') THEN json_extract(a.classification_json,'$.channel')
                      WHEN fr.classification_id IS NOT NULL THEN 'female' ELSE 'unknown' END,
                 CASE WHEN json_extract(a.classification_json,'$.classification_source') IN ('manual_user','manual_confirmed','user_confirmed')
                           AND json_extract(a.classification_json,'$.channel') IN ('male','female')
                      THEN json_object('channel',json_extract(a.classification_json,'$.channel'),
                           'classified_at',json_extract(a.classification_json,'$.classification_time'),
                           'evidence',COALESCE(json_extract(a.classification_json,'$.classification_evidence'),
                                              json_extract(a.classification_json,'$.classification_basis')))
                      ELSE NULL END) AS channel_resolution_json
        FROM works w
        LEFT JOIN appearances a ON a.appearance_id=(
            SELECT MAX(a2.appearance_id) FROM appearances a2
            WHERE a2.platform=w.platform AND json_extract(a2.normalized_json,'$.work_id')=w.platform_work_id
        )
        LEFT JOIN female_relation_classifications fr ON fr.platform=w.platform AND fr.platform_work_id=w.platform_work_id
        LEFT JOIN rank_votes rv ON rv.work_pk=w.work_pk
    )
    SELECT work_pk,platform,platform_work_id,title,author,gender,original_category,word_count,updated_at,
           json_extract(channel_resolution_json,'$.resolved_channel') AS channel,
           json_extract(channel_resolution_json,'$.channel_status') AS channel_status,
           json_extract(channel_resolution_json,'$.channel_source') AS channel_source,
           classification_json,normalized_json,appearance_id,relation_type,relation_status,classification_source,
           classification_evidence,relation_rule_version,classification_dictionary_version,relation_classified_at
    FROM resolved"""


def classification_catalog() -> dict[str, Any]:
    """Return per-work classification counts and filter values using read-only SQL."""
    db = _connect_export_readonly()
    try:
        base = _latest_work_classification_sql()
        rows = db.execute("""SELECT channel,COUNT(*) total,SUM(CASE WHEN channel_status='conflict' THEN 1 ELSE 0 END) conflict_count,
            SUM(CASE WHEN channel='male' AND NULLIF(TRIM(json_extract(classification_json,'$.unified_category_l1')),'') IS NOT NULL THEN 1
                     WHEN channel='female' AND NULLIF(TRIM(json_extract(classification_json,'$.unified_category_l2')),'') IS NOT NULL THEN 1 ELSE 0 END) classified,
            SUM(CASE WHEN channel='unknown' OR (channel='male' AND NULLIF(TRIM(json_extract(classification_json,'$.unified_category_l1')),'') IS NULL)
                     OR (channel='female' AND NULLIF(TRIM(json_extract(classification_json,'$.unified_category_l2')),'') IS NULL) THEN 1 ELSE 0 END) pending,
            SUM(CASE WHEN json_extract(classification_json,'$.classification_status') IN ('需要人工审核','manual_review','待确认') OR relation_status='uncertain' THEN 1 ELSE 0 END) review
            FROM (""" + base + ") GROUP BY channel").fetchall()
        conflict_count = sum(int(row["conflict_count"] or 0) for row in rows)
        result = {"total": sum(int(row["total"]) for row in rows), "conflict_count": conflict_count}
        for channel in ("male", "female", "unknown"):
            row = next((r for r in rows if r["channel"] == channel), None)
            result[channel] = {"total": int(row["total"] or 0) if row else 0,
                               "classified": int(row["classified"] or 0) if row else 0,
                               "pending": int(row["pending"] or 0) if row else 0,
                               "review": int(row["review"] or 0) if row else 0}
        return result
    finally:
        db.close()


def classification_works(filters: dict[str, Any] | None = None, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    """Filter and paginate the work-level classification view, never appearances."""
    filters = filters or {}
    page = max(1, int(page)); page_size = int(page_size)
    if page_size not in {20, 50, 100}:
        raise ValueError("page_size must be 20, 50, or 100")
    base = _latest_work_classification_sql()
    query = "SELECT c.*,CASE WHEN c.channel='male' THEN json_extract(c.classification_json,'$.unified_category_l1') END male_genre, CASE WHEN c.channel='female' THEN c.relation_type END female_relation, CASE WHEN c.channel='female' THEN json_extract(c.classification_json,'$.unified_category_l2') END female_genre, CASE WHEN c.channel='male' THEN COALESCE(json_extract(c.classification_json,'$.classification_status'),'待分类') WHEN c.channel='female' THEN CASE WHEN json_extract(c.classification_json,'$.unified_category_l2') IS NOT NULL THEN COALESCE(json_extract(c.classification_json,'$.classification_status'),c.relation_status,'待分类') WHEN c.relation_status IS NOT NULL AND c.relation_status NOT IN ('confirmed','confirmed_by_rule','confirmed_by_user','已确认') THEN c.relation_status WHEN json_extract(c.classification_json,'$.classification_status') IN ('需要人工审核','manual_review','待确认') THEN json_extract(c.classification_json,'$.classification_status') ELSE '待分类' END ELSE '频道待识别' END classification_status, COALESCE(c.classification_evidence,json_extract(c.classification_json,'$.classification_basis')) classification_evidence FROM (" + base + ") c"
    query = query.replace("CASE WHEN c.channel='male'", "CASE WHEN c.channel_status='conflict' THEN '\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838' WHEN c.channel='male'")
    clauses: list[str] = []; params: list[Any] = []
    for key, column in (("channel", "channel"), ("platform", "platform"), ("original_category", "original_category")):
        if filters.get(key): clauses.append(f"{column}=?"); params.append(filters[key])
    if filters.get("q"):
        clauses.append("(title LIKE ? OR author LIKE ?)"); params.extend((f"%{filters['q']}%", f"%{filters['q']}%"))
    if filters.get("genre"):
        expression = "male_genre" if filters.get("channel") == "male" else "female_genre"
        if filters["genre"] == "__unclassified__": clauses.append(f"({expression} IS NULL OR TRIM({expression})='')")
        else: clauses.append(f"{expression}=?"); params.append(filters["genre"])
    if filters.get("relation_type"): clauses.append("female_relation=?"); params.append(filters["relation_type"])
    if filters.get("classification_status"): clauses.append("classification_status=?"); params.append(filters["classification_status"])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    db = _connect_export_readonly()
    try:
        page_sql = ("SELECT result.*,COUNT(*) OVER() AS __total_count FROM (" + query + ") result" + where +
                    " ORDER BY platform,title,work_pk LIMIT ? OFFSET ?")
        rows = db.execute(page_sql, (*params, page_size, (page - 1) * page_size)).fetchall()
        total = int(rows[0]["__total_count"]) if rows else int(
            db.execute("SELECT COUNT(*) FROM (" + query + ") result" + where, params).fetchone()[0])
        pages = (total + page_size - 1) // page_size
        page = min(page, max(1, pages))
        items = []
        for row in rows:
            item = dict(row); item["platform_name"] = PLATFORM_NAMES.get(item["platform"], item["platform"])
            classification = json.loads(item.pop("classification_json") or "{}")
            item["classification_time"] = classification.get("classification_time")
            for key in list(item):
                if key.startswith("classification_evidence") or key.startswith("channel_rank_") or key.startswith("channel_male_rank_") or key.startswith("channel_female_rank_"):
                    item.pop(key, None)
            item.pop("classification_source", None)
            item.pop("relation_rule_version", None)
            item.pop("normalized_json", None)
            items.append(item)
    finally:
        db.close()
    return {"items": items, "total": total, "page": page, "page_size": page_size, "page_count": pages,
            "male_genres": list(dictionary().get("male", {}).keys()),
            "female_genres": list(dictionary().get("female", {}).get("story_types", [])),
            "relation_types": list(FEMALE_RELATION_TYPES)}


def classification_work_detail(work_pk: int) -> dict[str, Any]:
    """Load long-form work fields only after the user opens a work detail panel."""
    db = _connect_export_readonly()
    try:
        row = db.execute("SELECT * FROM works WHERE work_pk=?", (work_pk,)).fetchone()
        if not row:
            raise LookupError(f"work not found: {work_pk}")
        work = dict(row)
        relation = db.execute("SELECT * FROM female_relation_classifications WHERE platform=? AND platform_work_id=?",
                              (work["platform"], work["platform_work_id"])).fetchone()
        rank_rows = db.execute("""SELECT r.rank_appearance_id,r.board_name,r.board_type,r.board_period,r.rank_category,
            r.rank_scope,r.channel,r.platform_category,r.period_type,r.period_code,r.rank_position,r.captured_at,
            r.batch_id,r.import_id,r.source_sheet,r.source_row,a.normalized_json
            FROM rank_appearances r LEFT JOIN appearances a ON a.import_id=r.import_id
              AND a.source_row=r.source_row AND a.sheet_name=r.source_sheet
            WHERE r.work_pk=? ORDER BY r.rank_appearance_id DESC""", (work_pk,)).fetchall()
        ranks = []
        for row in rank_rows:
            item = dict(row); normalized = json.loads(item.pop("normalized_json") or "{}")
            item["word_count"] = normalized.get("word_count"); item["serial_status"] = normalized.get("serial_status")
            ranks.append(item)
        latest_appearance = db.execute("""SELECT a.raw_json,a.normalized_json,a.classification_json
            FROM appearances a WHERE a.platform=? AND json_extract(a.normalized_json,'$.work_id')=?
            ORDER BY a.appearance_id DESC LIMIT 1""", (work["platform"], work["platform_work_id"])).fetchone()
        latest_data = json.loads(latest_appearance["normalized_json"] or "{}") if latest_appearance else {}
        classification = json.loads(latest_appearance["classification_json"] or "{}") if latest_appearance else {}
        manual = None
        if classification.get("classification_source") in MANUAL_CLASSIFICATION_SOURCES:
            manual = {"channel": classification.get("channel"),
                      "classified_at": classification.get("classification_time"),
                      "evidence": classification.get("classification_evidence") or classification.get("classification_basis")}
        existing = ("male" if work.get("gender") == "男频" else "female" if work.get("gender") == "女频"
                    else "female" if relation else classification.get("channel"))
        channel_resolution = resolve_work_channel(work["platform"], work["platform_work_id"], ranks,
                                                  existing, manual)
        category_mapping = None
        try:
            from webapp.unified_categories import load_mapping
            mapping = load_mapping()
            resolved_channel = channel_resolution["resolved_channel"]
            topic_key = "unified_category_l1" if resolved_channel == "male" else "unified_category_l2"
            topic_value = classification.get(topic_key)
            for group in mapping.get("channels", {}).get(resolved_channel, {}).get("groups", []):
                if group.get("genre") == topic_value and any(
                    source.get("platform") == work["platform"]
                    and source.get("original_category") == work.get("original_category")
                    for source in group.get("source_categories", [])
                ):
                    category_mapping = {"mapping_status": group.get("mapping_status"),
                        "unified_subcategory_id": group.get("unified_subcategory_id"),
                        "display_name": group.get("display_name"), "mapping_version": mapping.get("mapping_version")}
                    break
        except (OSError, ValueError):
            category_mapping = None
        classification.update(channel=channel_resolution["resolved_channel"],
                              channel_status=channel_resolution["channel_status"],
                              channel_source=channel_resolution["channel_source"],
                              channel_evidence=channel_resolution["channel_evidence"],
                              conflict_details=channel_resolution["conflict_details"])
        source_rows = db.execute("""SELECT i.import_id,i.file_name,i.platform,i.imported_at,i.row_count,
                a.appearance_id,a.source_row,a.raw_json,a.normalized_json,a.classification_json
            FROM appearances a LEFT JOIN imports i ON i.import_id=a.import_id
            WHERE a.platform=? AND json_extract(a.normalized_json,'$.work_id')=?
            ORDER BY a.appearance_id DESC""", (work["platform"], work["platform_work_id"])).fetchall()
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        standard_features = []
        if "content_features" in tables:
            standard_features = [dict(r) for r in db.execute("""SELECT feature_id,dictionary_name,dictionary_version,
                dimension_l1,dimension_l2,standard_concept,matched_text,source_field,match_method,
                judgment_status,evidence FROM content_features WHERE work_pk=? ORDER BY feature_id""", (work_pk,))]
        return {**work,
                "platform_name": PLATFORM_NAMES.get(work["platform"], work["platform"]),
                "channel": channel_resolution["resolved_channel"],
                "channel_status": channel_resolution["channel_status"],
                "channel_source": channel_resolution["channel_source"],
                "classification": classification,
                "classification_evidence": classification.get("classification_evidence") or classification.get("classification_basis"),
                "male_genre": classification.get("unified_category_l1"),
                "female_genre": classification.get("unified_category_l2"),
                "female_relation": (relation["relation_type"] if relation else classification.get("female_relation")),
                "category_mapping": category_mapping or {"mapping_status": "unmapped", "mapping_version": None},
                "serial_status": latest_data.get("serial_status"),
                "rank_history": ranks,
                "source_records": [{**dict(r), "raw_json": json.loads(r["raw_json"] or "{}"),
                    "normalized_json": json.loads(r["normalized_json"] or "{}"),
                    "classification_json": json.loads(r["classification_json"] or "{}")}
                    for r in source_rows],
                "standard_features": standard_features}
    finally:
        db.close()


def _admin_work_filter_sql(filters: dict[str, Any] | None = None) -> tuple[str, list[Any]]:
    """Build parameterized work-identity filters; appearance conditions use EXISTS."""
    from webapp.unified_categories import load_mapping

    filters = filters or {}
    base = _latest_work_classification_sql()
    query = "SELECT c.*,w.first_imported_at,w.work_url," \
        "json_extract(c.classification_json,'$.unified_category_l1') AS unified_genre," \
        "json_extract(c.classification_json,'$.unified_category_l2') AS unified_subcategory," \
        "json_extract(c.classification_json,'$.unified_subcategory_id') AS unified_subcategory_id," \
        "json_extract(c.normalized_json,'$.serial_status') AS serial_status," \
        "(SELECT r.rank_position FROM rank_appearances r WHERE r.work_pk=c.work_pk " \
        "ORDER BY (r.captured_at IS NOT NULL) DESC,r.captured_at DESC,r.rank_appearance_id DESC LIMIT 1) AS latest_rank_position," \
        "(SELECT r.captured_at FROM rank_appearances r WHERE r.work_pk=c.work_pk " \
        "ORDER BY (r.captured_at IS NOT NULL) DESC,r.captured_at DESC,r.rank_appearance_id DESC LIMIT 1) AS latest_rank_captured_at," \
        "(SELECT r.board_name FROM rank_appearances r WHERE r.work_pk=c.work_pk " \
        "ORDER BY (r.captured_at IS NOT NULL) DESC,r.captured_at DESC,r.rank_appearance_id DESC LIMIT 1) AS latest_board_name " \
        "FROM (" + base + ") c JOIN works w ON w.work_pk=c.work_pk"
    clauses: list[str] = []
    params: list[Any] = []

    for key, expr in (("platform", "c.platform"), ("channel", "c.channel"),
                      ("original_category", "c.original_category")):
        value = filters.get(key)
        if value and value != "all":
            clauses.append(f"{expr}=?"); params.append(value)
    if filters.get("q"):
        clauses.append("(c.title LIKE ? OR c.author LIKE ? OR CAST(c.platform_work_id AS TEXT) LIKE ?)")
        pattern = f"%{filters['q']}%"; params.extend((pattern, pattern, pattern))
    if filters.get("work_id"):
        clauses.append("CAST(c.platform_work_id AS TEXT) LIKE ?"); params.append(f"%{filters['work_id']}%")
    if filters.get("author"):
        clauses.append("c.author LIKE ?"); params.append(f"%{filters['author']}%")
    if filters.get("title"):
        clauses.append("c.title LIKE ?"); params.append(f"%{filters['title']}%")
    if filters.get("genre"):
        key = "unified_category_l1" if filters.get("channel") != "female" else "unified_category_l2"
        expr = f"json_extract(c.classification_json,'$.{key}')"
        if filters["genre"] == "__unclassified__": clauses.append(f"({expr} IS NULL OR TRIM(CAST({expr} AS TEXT))='')")
        else: clauses.append(f"{expr}=?"); params.append(filters["genre"])
    if filters.get("relation_type"):
        clauses.append("c.channel='female' AND c.relation_type=?"); params.append(filters["relation_type"])
    if filters.get("unified_subcategory_id"):
        mapping = load_mapping()
        group = next((g for channel_name in ("male", "female")
                      for g in mapping["channels"][channel_name]["groups"]
                      if g["unified_subcategory_id"] == filters["unified_subcategory_id"]), None)
        if group is None:
            raise ValueError("unknown unified subcategory ID")
        clauses.append("c.channel=?"); params.append(group["channel"])
        taxonomy_key = "unified_category_l1" if group["channel"] == "male" else "unified_category_l2"
        clauses.append(f"json_extract(c.classification_json,'$.{taxonomy_key}')=?"); params.append(group["genre"])
        source_pairs = group["source_categories"]
        if source_pairs:
            pair_sql = " OR ".join("(c.platform=? AND c.original_category=?)" for _ in source_pairs)
            clauses.append("(" + pair_sql + ")")
            for source in source_pairs: params.extend((source["platform"], source["original_category"]))
    for key, expression in (("word_min", "CAST(REPLACE(c.word_count,',','') AS INTEGER)"),
                            ("word_max", "CAST(REPLACE(c.word_count,',','') AS INTEGER)")):
        if filters.get(key) not in (None, ""):
            clauses.append(f"{expression}{'>=' if key == 'word_min' else '<='}?"); params.append(int(filters[key]))
    if filters.get("serial_status"):
        clauses.append("json_extract(c.normalized_json,'$.serial_status')=?"); params.append(filters["serial_status"])
    if filters.get("classification_status"):
        clauses.append("COALESCE(json_extract(c.classification_json,'$.classification_status'),c.relation_status)=?")
        params.append(filters["classification_status"])
    if filters.get("imported_from"):
        clauses.append("date(w.first_imported_at)>=date(?)"); params.append(filters["imported_from"])
    if filters.get("imported_to"):
        clauses.append("date(w.first_imported_at)<=date(?)"); params.append(filters["imported_to"])
    rank_clauses: list[str] = []
    rank_params: list[Any] = []
    if filters.get("board_name"):
        rank_clauses.append("r.board_name=?"); rank_params.append(filters["board_name"])
    if filters.get("board_type"):
        rank_clauses.append("(r.board_type=? OR r.rank_category=?)")
        rank_params.extend((filters["board_type"], filters["board_type"]))
    for key, operator in (("rank_min", ">="), ("rank_max", "<=")):
        if filters.get(key) not in (None, ""):
            rank_clauses.append(f"CAST(r.rank_position AS INTEGER){operator}?")
            rank_params.append(int(filters[key]))
    if filters.get("captured_from"):
        rank_clauses.append("date(r.captured_at)>=date(?)"); rank_params.append(filters["captured_from"])
    if filters.get("captured_to"):
        rank_clauses.append("date(r.captured_at)<=date(?)"); rank_params.append(filters["captured_to"])
    if rank_clauses:
        clauses.append("EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=c.work_pk AND " + " AND ".join(rank_clauses) + ")")
        params.extend(rank_params)
    if filters.get("has_board") == "yes": clauses.append("EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=c.work_pk)")
    if filters.get("has_board") == "no": clauses.append("NOT EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=c.work_pk)")
    if filters.get("tag"):
        clauses.append("c.work_pk IN (SELECT w2.work_pk FROM works w2 WHERE w2.original_tags LIKE ? ESCAPE '\\')")
        tag = str(filters["tag"]).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        params.append(f"%{tag}%")
    if filters.get("original_tag"):
        clauses.append("EXISTS(SELECT 1 FROM works tag_work,json_each(CASE WHEN json_valid(tag_work.original_tags) THEN tag_work.original_tags ELSE '[]' END) tag_value WHERE tag_work.work_pk=c.work_pk AND CAST(tag_value.value AS TEXT)=?)")
        params.append(filters["original_tag"])
    if filters.get("standard_dimension"):
        clauses.append("EXISTS(SELECT 1 FROM content_features cf WHERE cf.work_pk=c.work_pk AND (cf.dimension_l1=? OR cf.dimension_l2=?))")
        params.extend((filters["standard_dimension"], filters["standard_dimension"]))
    if filters.get("standard_feature"):
        clauses.append("EXISTS(SELECT 1 FROM content_features cf WHERE cf.work_pk=c.work_pk AND cf.standard_concept=?)"); params.append(filters["standard_feature"])
    if filters.get("feature_status"):
        clauses.append("EXISTS(SELECT 1 FROM content_features cf WHERE cf.work_pk=c.work_pk AND cf.judgment_status=?)"); params.append(filters["feature_status"])
    quality = filters.get("quality")
    quality_checks = {
        "missing_author": "NULLIF(TRIM(c.author),'') IS NULL",
        "missing_id": "NULLIF(TRIM(c.platform_work_id),'') IS NULL",
        "missing_title": "NULLIF(TRIM(c.title),'') IS NULL",
        "missing_url": "NULLIF(TRIM(w.work_url),'') IS NULL",
        "missing_description": "NULLIF(TRIM(w.description),'') IS NULL",
        "missing_category": "(c.channel='unknown' OR (c.channel='male' AND NULLIF(TRIM(json_extract(c.classification_json,'$.unified_category_l1')),'') IS NULL) OR (c.channel='female' AND NULLIF(TRIM(json_extract(c.classification_json,'$.unified_category_l2')),'') IS NULL))",
        "missing_word_count": "NULLIF(TRIM(c.word_count),'') IS NULL",
        "word_count_anomaly": "(NULLIF(TRIM(c.word_count),'') IS NOT NULL AND (TRIM(c.word_count) GLOB '*[^0-9,]*' OR CAST(REPLACE(c.word_count,',','') AS INTEGER)<0))",
        "missing_board": "NOT EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=c.work_pk)",
        "duplicate_identity": "EXISTS(SELECT 1 FROM works duplicate_work WHERE duplicate_work.platform=w.platform AND duplicate_work.platform_work_id=w.platform_work_id GROUP BY duplicate_work.platform,duplicate_work.platform_work_id HAVING COUNT(*)>1)",
        "rank_anomaly": "EXISTS(SELECT 1 FROM rank_appearances r WHERE r.work_pk=c.work_pk AND (NULLIF(TRIM(r.rank_position),'') IS NULL OR NULLIF(TRIM(r.captured_at),'') IS NULL))",
        "classification_conflict": "c.channel_status='conflict'",
        "classification_review": "(c.relation_status='uncertain' OR json_extract(c.classification_json,'$.classification_status') IN ('manual_review','pending_review','闇€瑕佷汉宸ュ鏍?,'寰呯‘璁?) )",
    }
    if quality in quality_checks: clauses.append(quality_checks[quality])
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    return query + where, params


def _validate_admin_work_filters(filters: dict[str, Any] | None) -> None:
    filters = filters or {}
    if filters.get("platform") and filters["platform"] not in PLATFORM_NAMES:
        raise ValueError("unsupported platform")
    if filters.get("channel") and filters["channel"] not in {"male", "female", "unknown"}:
        raise ValueError("unsupported channel")
    if filters.get("relation_type") and filters["relation_type"] not in FEMALE_RELATION_TYPES:
        raise ValueError("unsupported female relation type")
    if filters.get("has_board") not in (None, "", "yes", "no"):
        raise ValueError("has_board must be yes or no")
    for key in ("word_min", "word_max", "rank_min", "rank_max"):
        if filters.get(key) not in (None, ""):
            try: number = int(filters[key])
            except (TypeError, ValueError) as exc: raise ValueError(f"{key} must be a non-negative integer") from exc
            if number < (1 if key.startswith("rank_") else 0):
                raise ValueError(f"{key} must be a non-negative integer")
    for low, high in (("word_min", "word_max"), ("rank_min", "rank_max")):
        if filters.get(low) not in (None, "") and filters.get(high) not in (None, "") and int(filters[low]) > int(filters[high]):
            raise ValueError(f"{low} cannot exceed {high}")
    for key in ("captured_from", "captured_to", "imported_from", "imported_to"):
        if filters.get(key):
            try: date.fromisoformat(str(filters[key]))
            except ValueError as exc: raise ValueError(f"{key} must use YYYY-MM-DD") from exc
    for low, high in (("captured_from", "captured_to"), ("imported_from", "imported_to")):
        if filters.get(low) and filters.get(high) and date.fromisoformat(str(filters[low])) > date.fromisoformat(str(filters[high])):
            raise ValueError(f"{low} cannot be after {high}")


def admin_work_catalog(filters: dict[str, Any] | None = None, page: int = 1, page_size: int = 20,
                       sort_by: str = "title", sort_order: str = "ascend") -> dict[str, Any]:
    filters = filters or {}; _validate_admin_work_filters(filters); page = max(1, int(page)); page_size = int(page_size)
    if page_size not in {20, 50, 100}: raise ValueError("page_size must be 20, 50, or 100")
    sort_columns = {"title": "c.title", "author": "c.author", "platform": "c.platform",
                    "work_id": "c.platform_work_id", "word_count": "CAST(REPLACE(c.word_count,',','') AS INTEGER)",
                    "updated_at": "c.updated_at", "latest_rank": "latest_rank_position"}
    if sort_by not in sort_columns or sort_order not in {"ascend", "descend"}:
        raise ValueError("unsupported sort")
    query, params = _admin_work_filter_sql(filters)
    order = "DESC" if sort_order == "descend" else "ASC"
    sql = query + f" ORDER BY {sort_columns[sort_by]} {order},c.work_pk LIMIT ? OFFSET ?"
    db = _connect_export_readonly()
    try:
        rows = db.execute(sql, (*params, page_size, (page - 1) * page_size)).fetchall()
        total = int(db.execute("SELECT COUNT(*) FROM (" + query + ") filtered", params).fetchone()[0])
        total_pages = (total + page_size - 1) // page_size
        count_query, count_params = _admin_work_filter_sql({})
        summary = db.execute("SELECT COUNT(*) total,COUNT(DISTINCT CASE WHEN channel='male' THEN work_pk END) male_count,"
            "COUNT(DISTINCT CASE WHEN channel='female' THEN work_pk END) female_count,"
            "COUNT(DISTINCT CASE WHEN channel='unknown' THEN work_pk END) unknown_count FROM (" + count_query + ")", count_params).fetchone()
        platform_counts = {r["platform"]: int(r["work_count"]) for r in db.execute("SELECT platform,COUNT(*) work_count FROM works GROUP BY platform")}
        platform_expr = {"fanqie": "fanqie", "qidian": "qidian", "qimao": "qimao", "jjwxc": "jjwxc"}
        items = []
        for row in rows:
            item = dict(row); item["platform_name"] = PLATFORM_NAMES.get(item["platform"], item["platform"])
            item["latest_rank_position"] = item.get("latest_rank_position")
            classification = json.loads(item.get("classification_json") or "{}")
            item["classification_status"] = ("channel_conflict" if item.get("channel_status") == "conflict"
                else classification.get("classification_status") or item.get("relation_status"))
            item.pop("classification_json", None); item.pop("normalized_json", None)
            item.pop("classification_evidence", None); item.pop("channel_rank_records_json", None)
            items.append(item)
        return {"items": items, "total": total, "page": page, "page_size": page_size,
            "page_count": total_pages, "stats": {"total": int(summary["total"]), "male": int(summary["male_count"]),
            "female": int(summary["female_count"]), "unknown": int(summary["unknown_count"]), "platforms": platform_counts},
            "male_genres": list(dictionary().get("male", {}).keys()),
            "female_genres": list(dictionary().get("female", {}).get("story_types", [])),
            "relation_types": list(FEMALE_RELATION_TYPES)}
    finally: db.close()


def admin_work_filter_options() -> dict[str, Any]:
    db = _connect_export_readonly()
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        options = custom_export_options()
        work_view = _latest_work_classification_sql()
        options["original_categories"] = [dict(r) for r in db.execute("SELECT platform,channel,original_category,COUNT(*) work_count FROM (" + work_view + ") WHERE original_category IS NOT NULL AND TRIM(original_category)<>'' GROUP BY platform,channel,original_category ORDER BY platform,channel,original_category")]
        options["standard_dimensions"] = [r[0] for r in db.execute("SELECT DISTINCT dimension_l1 FROM content_features WHERE dimension_l1 IS NOT NULL AND TRIM(dimension_l1)<>'' UNION SELECT DISTINCT dimension_l2 FROM content_features WHERE dimension_l2 IS NOT NULL AND TRIM(dimension_l2)<>'' ORDER BY 1")] if "content_features" in tables else []
        options["standard_features"] = [r[0] for r in db.execute("SELECT DISTINCT standard_concept FROM content_features WHERE standard_concept IS NOT NULL AND TRIM(standard_concept)<>'' ORDER BY 1")] if "content_features" in tables else []
        options["feature_statuses"] = [r[0] for r in db.execute("SELECT DISTINCT judgment_status FROM content_features WHERE judgment_status IS NOT NULL AND TRIM(judgment_status)<>'' ORDER BY 1")] if "content_features" in tables else []
        options["original_tags"] = [r[0] for r in db.execute("SELECT DISTINCT CAST(tag.value AS TEXT) FROM works tag_work,json_each(CASE WHEN json_valid(tag_work.original_tags) THEN tag_work.original_tags ELSE '[]' END) tag WHERE tag.value IS NOT NULL AND TRIM(CAST(tag.value AS TEXT))<>'' ORDER BY 1 LIMIT 200")]
        return options
    finally: db.close()


def admin_work_export(filters: dict[str, Any] | None = None, granularity: str = "work") -> tuple[bytes, str, int]:
    """Export either one row per filtered work or one row per appearance history record."""
    _validate_admin_work_filters(filters)
    if granularity not in {"work", "rank_detail"}:
        raise ValueError("granularity must be work or rank_detail")
    filtered_sql, params = _admin_work_filter_sql(filters)
    db = _connect_export_readonly()
    try:
        if granularity == "work":
            rows = db.execute("""SELECT c.work_pk,c.platform,c.platform_work_id,c.title,c.author,c.channel,
                c.original_category,c.word_count,c.updated_at,c.first_imported_at,c.work_url,c.unified_genre,
                c.unified_subcategory,c.unified_subcategory_id,c.serial_status,c.latest_board_name,
                c.latest_rank_position,c.latest_rank_captured_at,w.original_tags,w.description,
                (SELECT json_group_array(DISTINCT cf.standard_concept) FROM content_features cf
                 WHERE cf.work_pk=c.work_pk AND cf.standard_concept IS NOT NULL AND TRIM(cf.standard_concept)<>'') AS standard_features
                FROM (""" + filtered_sql + ") c JOIN works w USING(work_pk) ORDER BY c.platform,c.platform_work_id", params).fetchall()
            headers = ["work_pk","platform","platform_work_id","title","author","channel","original_category","word_count","updated_at","first_imported_at","work_url","unified_genre","unified_subcategory","unified_subcategory_id","serial_status","latest_board_name","latest_rank_position","latest_rank_captured_at","original_tags","description","standard_features"]
        else:
            rows = db.execute("""SELECT c.work_pk,c.platform,c.platform_work_id,c.title,c.author,c.channel,
                c.original_category,c.word_count,r.rank_appearance_id,r.board_name,r.board_type,r.board_period,
                r.rank_category,r.rank_scope,r.channel AS rank_channel,r.platform_category,r.period_type,r.period_code,
                r.rank_position,r.captured_at,r.batch_id,r.import_id,r.source_sheet,r.source_row,
                (SELECT json_group_array(DISTINCT cf.standard_concept) FROM content_features cf
                 WHERE cf.work_pk=c.work_pk AND cf.standard_concept IS NOT NULL AND TRIM(cf.standard_concept)<>'') AS standard_features
                FROM (""" + filtered_sql + ") c JOIN rank_appearances r ON r.work_pk=c.work_pk "
                "ORDER BY c.platform,c.platform_work_id,r.captured_at,r.rank_appearance_id", params).fetchall()
            headers = ["work_pk","platform","platform_work_id","title","author","channel","original_category","word_count","rank_appearance_id","board_name","board_type","board_period","rank_category","rank_scope","rank_channel","platform_category","period_type","period_code","rank_position","captured_at","batch_id","import_id","source_sheet","source_row","standard_features"]
        output = io.StringIO(newline="")
        writer = csv.DictWriter(output, fieldnames=headers, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(dict(row) for row in rows)
        count = len(rows)
        suffix = "works" if granularity == "work" else "rank-history"
        return b"\xef\xbb\xbf" + output.getvalue().encode("utf-8"), f"novelscope_{suffix}.csv", count
    finally:
        db.close()


def confirm_work_channel(work_pk: int, channel: str, evidence: str) -> dict[str, Any]:
    """Persist a user-confirmed channel in the existing manual classification JSON."""
    channel = _canonical_channel(channel)
    evidence = str(evidence or "").strip()
    if channel not in {"male", "female"}:
        raise ValueError("channel must be male or female")
    if not evidence:
        raise ValueError("manual channel evidence is required")
    db = connect()
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        work = db.execute("SELECT platform,platform_work_id FROM works WHERE work_pk=?", (work_pk,)).fetchone()
        if not work:
            raise LookupError(f"work not found: {work_pk}")
        identity = (work["platform"], work["platform_work_id"])
        appearance = db.execute("""SELECT appearance_id,classification_json FROM appearances
            WHERE platform=? AND json_extract(normalized_json,'$.work_id')=?
            ORDER BY appearance_id DESC LIMIT 1""", identity).fetchone()
        if not appearance:
            raise ValueError("work has no appearance record")
        old = json.loads(appearance["classification_json"] or "{}")
        old.update(channel=channel, channel_status="confirmed", channel_source="manual",
                   channel_evidence={"manual_evidence": evidence}, channel_conflict_details=[],
                   classification_source="manual_user", classification_rule_version="manual-v1",
                   classification_evidence=evidence, classification_basis=evidence,
                   classification_time=stamp, classification_state="confirmed")
        # Keep confirmed value while flagging contradictory rank facts for review.
        work_pk_row = db.execute("SELECT work_pk FROM works WHERE platform=? AND platform_work_id=?", identity).fetchone()
        ranks = [dict(r) for r in db.execute("SELECT rank_appearance_id,board_name,channel,rank_scope,batch_id,import_id FROM rank_appearances WHERE work_pk=?",
                                              (work_pk_row[0],))]
        channel_result = resolve_work_channel(identity[0], identity[1], ranks, channel,
                                              {"channel": channel, "classified_at": stamp, "evidence": evidence})
        old.update(channel_result)
        if channel_result["channel_status"] == "conflict":
            old["classification_status"] = "\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838"
        db.execute("UPDATE works SET gender=?,updated_at=? WHERE work_pk=?",
                   ("男频" if channel == "male" else "女频", stamp, work_pk))
        db.execute("UPDATE appearances SET classification_json=? WHERE appearance_id=?",
                   (json.dumps(old, ensure_ascii=False), appearance["appearance_id"]))
        db.commit()
        return {"work_pk": work_pk, "channel": channel, "channel_status": old["channel_status"],
                "channel_source": "manual", "classified_at": stamp}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def historical_channel_backfill_preview(output_path: str | Path | None = None) -> dict[str, Any]:
    """Create a read-only proposal CSV for every work; never write classification data."""
    db = _connect_export_readonly()
    try:
        works = [dict(r) for r in db.execute("SELECT work_pk,platform,platform_work_id,title,gender FROM works ORDER BY platform,platform_work_id")]
        ranks: dict[int, list[dict[str, Any]]] = {int(w["work_pk"]): [] for w in works}
        for row in db.execute("""SELECT w.work_pk,r.rank_appearance_id,r.board_name,r.channel,r.rank_scope,r.batch_id,r.import_id
            FROM rank_appearances r JOIN works w USING(work_pk) ORDER BY w.platform,w.platform_work_id,r.rank_appearance_id"""):
            ranks[int(row["work_pk"])].append(dict(row))
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for row in db.execute("""SELECT a.platform,json_extract(a.normalized_json,'$.work_id') platform_work_id,
            a.classification_json,a.appearance_id FROM appearances a ORDER BY a.appearance_id"""):
            identity = (row["platform"], str(row["platform_work_id"] or ""))
            latest[identity] = {"classification": json.loads(row["classification_json"] or "{}"),
                                "appearance_id": row["appearance_id"]}
        relation_keys = {(r[0], r[1]) for r in db.execute("SELECT platform,platform_work_id FROM female_relation_classifications")}
        result_rows = []
        counts = {"safe_female": 0, "safe_male": 0, "unknown": 0, "conflict": 0,
                  "manual_confirmed": 0, "manual_rank_conflict": 0}
        for work in works:
            identity = (work["platform"], str(work["platform_work_id"]))
            current_class = latest.get(identity, {}).get("classification", {})
            manual = None
            if current_class.get("classification_source") in MANUAL_CLASSIFICATION_SOURCES and _canonical_channel(current_class.get("channel")) in {"male", "female"}:
                manual = {"channel": current_class.get("channel"),
                          "classified_at": current_class.get("classification_time"),
                          "evidence": current_class.get("classification_evidence") or current_class.get("classification_basis")}
                counts["manual_confirmed"] += 1
            if work["gender"] == "男频":
                current = "male"
            elif work["gender"] == "女频" or identity in relation_keys:
                current = "female"
            else:
                current = _canonical_channel(current_class.get("channel"))
                if current not in {"male", "female"}:
                    current = "unknown"
            fallback = _canonical_channel(current_class.get("channel"))
            if fallback not in {"male", "female"}:
                fallback = current
            resolution = resolve_work_channel(work["platform"], identity[1], ranks[int(work["work_pk"])], fallback, manual)
            status = resolution["channel_status"]
            proposed = resolution["resolved_channel"]
            if status == "conflict":
                counts["conflict"] += 1
            elif proposed == "unknown":
                counts["unknown"] += 1
            elif resolution["channel_source"] == "rank_metadata_consensus":
                counts["safe_female" if proposed == "female" else "safe_male"] += 1
            if manual and status == "conflict":
                counts["manual_rank_conflict"] += 1
            result_rows.append({
                "platform": work["platform"], "platform_work_id": identity[1], "book_name": work["title"] or "",
                "current_channel": current, "proposed_channel": proposed, "proposed_status": status,
                "source_rank_records": json.dumps(ranks[int(work["work_pk"])], ensure_ascii=False),
                "evidence": json.dumps(resolution["channel_evidence"], ensure_ascii=False),
                "conflict_details": json.dumps(resolution["conflict_details"], ensure_ascii=False),
                "manual_confirmation_status": ("confirmed" if manual and status != "conflict" else "confirmed_conflict" if manual else "none"),
            })
    finally:
        db.close()
    target = Path(output_path) if output_path else ROOT / "历史频道回填预览_20261110.csv"
    fields = ("platform", "platform_work_id", "book_name", "current_channel", "proposed_channel",
              "proposed_status", "source_rank_records", "evidence", "conflict_details", "manual_confirmation_status")
    with target.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(result_rows)
    return {"path": str(target), "work_count": len(result_rows), "counts": counts}


CLASSIFICATION_EXCEPTION_FIELDS = (
    "platform_code", "platform_work_id", "work_name", "author", "work_url",
    "original_category", "original_tags", "description", "channel", "channel_status",
    "male_primary_category", "female_relation_type", "female_secondary_category",
    "classification_status", "classification_evidence", "classification_dictionary_version",
    "rank_name", "rank_category", "rank_scope", "collected_at",
)
CLASSIFICATION_EXCEPTION_TYPES = ("channel_pending", "topic_pending")


def _classification_exception_rows(platform: str | None = None, include_details: bool = True,
                                   only_type: str | None = None) -> dict[str, list[dict[str, Any]]]:
    """Build one read-only row per platform work identity for exception exports."""
    if platform and platform not in PLATFORM_NAMES:
        raise ValueError("请选择有效的平台")
    base = _latest_work_classification_sql()
    detail_projection = ("w.work_url,w.original_tags,w.description" if include_details else
        "length(trim(coalesce(w.original_tags,'')))>0 AS _has_tags,"
        "length(trim(coalesce(w.description,'')))>0 AS _has_description")
    sql = """WITH latest_rank AS (
        SELECT r.*,ROW_NUMBER() OVER(PARTITION BY r.work_pk
            ORDER BY (r.captured_at IS NOT NULL) DESC,r.captured_at DESC,r.rank_appearance_id DESC) rn
        FROM rank_appearances r)
        SELECT c.*,""" + detail_projection + """,lr.board_name AS rank_name,lr.rank_category AS rank_category,
               lr.rank_scope AS rank_scope,lr.captured_at AS collected_at,
               json_extract(c.classification_json,'$.unified_category_l1') AS male_primary_category,
               COALESCE(c.relation_type,json_extract(c.classification_json,'$.female_relation')) AS female_relation_type,
               json_extract(c.classification_json,'$.unified_category_l2') AS female_secondary_category,
               COALESCE(c.classification_evidence,
                   json_extract(c.classification_json,'$.classification_evidence'),
                   json_extract(c.classification_json,'$.classification_basis')) AS resolved_classification_evidence,
               COALESCE(c.classification_dictionary_version,
                   json_extract(c.classification_json,'$.classification_dictionary_version'),
                   json_extract(c.classification_json,'$.dictionary_version')) AS resolved_dictionary_version
        FROM (""" + base + ") c JOIN works w ON w.work_pk=c.work_pk LEFT JOIN latest_rank lr ON lr.work_pk=c.work_pk AND lr.rn=1"
    params: tuple[Any, ...] = ()
    if platform:
        sql += " WHERE c.platform=?"
        params = (platform,)
    sql += " ORDER BY c.platform,c.platform_work_id"
    db = _connect_export_readonly()
    try:
        records = [dict(row) for row in db.execute(sql, params).fetchall()]
    finally:
        db.close()

    taxonomy = dictionary()
    male_values = set(taxonomy.get("male", {}).keys())
    female_values = set(taxonomy.get("female", {}).get("story_types", []))
    relation_values = set(FEMALE_RELATION_TYPES)
    statuses = taxonomy.get("statuses", {})
    pending_statuses = {statuses.get("pending"), statuses.get("manual_review"),
                        "pending_review", "manual_review", "uncertain", "待确认", "待分类", "待归类"}
    pending_statuses.discard(None)
    result: dict[str, list[dict[str, Any]]] = {kind: [] for kind in CLASSIFICATION_EXCEPTION_TYPES}
    for item in records:
        channel = item.get("channel") or "unknown"
        classification = json.loads(item.get("classification_json") or "{}")
        status = item.get("classification_status") or classification.get("classification_status") or ""
        if item.get("channel_status") == "conflict":
            status = "\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838"
        relation_status = item.get("relation_status") or classification.get("relation_status") or ""
        row = {
            "platform_code": item.get("platform") or "",
            "platform_work_id": item.get("platform_work_id") or "",
            "work_name": item.get("title") or "",
            "author": item.get("author") or "",
            "work_url": item.get("work_url") or "" if include_details else "",
            "original_category": item.get("original_category") or "",
            "original_tags": item.get("original_tags") or "" if include_details else "",
            "description": item.get("description") or "" if include_details else "",
            "channel": channel,
            "channel_status": "\u9891\u9053\u51b2\u7a81\u5f85\u590d\u6838" if item.get("channel_status") == "conflict" else "\u9891\u9053\u5f85\u8bc6\u522b" if channel == "unknown" else "\u5df2\u8bc6\u522b",
            "male_primary_category": item.get("male_primary_category") or "",
            "female_relation_type": item.get("female_relation_type") or "",
            "female_secondary_category": item.get("female_secondary_category") or "",
            "classification_status": status or ("频道待识别" if channel == "unknown" else "待分类"),
            "classification_evidence": item.get("resolved_classification_evidence") or "",
            "classification_dictionary_version": item.get("resolved_dictionary_version") or "",
            "rank_name": item.get("rank_name") or "",
            "rank_category": item.get("rank_category") or "",
            "rank_scope": item.get("rank_scope") or "",
            "collected_at": item.get("collected_at") or "",
        }
        if not include_details:
            row["_has_tags"] = bool(item.get("_has_tags"))
            row["_has_description"] = bool(item.get("_has_description"))
        if channel == "unknown":
            if only_type in (None, "channel_pending"):
                result["channel_pending"].append(row)
            continue
        if channel == "male":
            primary = row["male_primary_category"]
            topic_pending = primary not in male_values or status in pending_statuses
        elif channel == "female":
            relation = row["female_relation_type"]
            secondary = row["female_secondary_category"]
            topic_pending = (relation not in relation_values or secondary not in female_values
                             or relation_status in pending_statuses or status in pending_statuses)
        else:
            topic_pending = True
        if topic_pending and only_type in (None, "topic_pending"):
            result["topic_pending"].append(row)
    return result


def classification_exception_export_summary(platform: str | None = None) -> dict[str, Any]:
    """Read-only counts and source-category distribution for the two exports."""
    rows_by_type = _classification_exception_rows(platform, include_details=False)
    summary = {}
    distribution = []
    for kind, rows in rows_by_type.items():
        counts: dict[str, int] = {}
        for row in rows:
            category = str(row["original_category"] or "").strip()
            if category:
                counts[category] = counts.get(category, 0) + 1
        summary[kind] = {
            "work_count": len(rows),
            "unique_work_count": len({(row["platform_code"], row["platform_work_id"]) for row in rows}),
            "original_category_count": len(counts),
            "missing_original_category_count": sum(not str(row["original_category"] or "").strip() for row in rows),
            "missing_tags_count": sum(not row.get("_has_tags", False) for row in rows),
            "missing_description_count": sum(not row.get("_has_description", False) for row in rows),
        }
        distribution.extend({"export_type": kind, "original_category": category, "work_count": count}
                            for category, count in sorted(counts.items()))
    return {"platform": platform or "all", "exports": summary, "category_distribution": distribution}


def classification_exception_export_csv(platform: str | None, export_type: str) -> tuple[bytes, str, int]:
    """Return a UTF-8-SIG CSV and filename without writing to SQLite."""
    if export_type not in CLASSIFICATION_EXCEPTION_TYPES:
        raise ValueError("请选择有效的待识别导出类型")
    rows = _classification_exception_rows(platform, include_details=False, only_type=export_type)[export_type]
    if rows:
        db = _connect_export_readonly()
        try:
            by_identity: dict[tuple[str, str], dict[str, Any]] = {}
            identities = [(row["platform_code"], row["platform_work_id"]) for row in rows]
            for start in range(0, len(identities), 350):
                chunk = identities[start:start + 350]
                conditions = " OR ".join("(platform=? AND platform_work_id=?)" for _ in chunk)
                params = [value for identity in chunk for value in identity]
                for detail in db.execute("SELECT platform,platform_work_id,work_url,original_tags,description FROM works WHERE " + conditions, params):
                    by_identity[(detail["platform"], detail["platform_work_id"])] = dict(detail)
            for row in rows:
                detail = by_identity.get((row["platform_code"], row["platform_work_id"]), {})
                row.update(work_url=detail.get("work_url") or "", original_tags=detail.get("original_tags") or "",
                           description=detail.get("description") or "")
        finally:
            db.close()
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=CLASSIFICATION_EXCEPTION_FIELDS, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    label = "频道待识别" if export_type == "channel_pending" else "题材待识别"
    platform_label = "全平台" if not platform else PLATFORM_NAMES[platform]
    filename = f"{platform_label}_{label}_{date.today():%Y%m%d}.csv"
    return ("\ufeff" + output.getvalue()).encode("utf-8"), filename, len(rows)


def update_work_classification(work_pk: int, payload: dict[str, Any]) -> dict[str, Any]:
    return update_work_classifications([work_pk], payload)[0]


def update_work_classifications(work_pks: list[int], payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Persist a user-confirmed single or bulk classification atomically."""
    channel = payload.get("channel")
    evidence = str(payload.get("evidence") or "").strip()
    if not evidence: raise ValueError("请填写分类证据")
    if channel not in {"male", "female"}: raise ValueError("频道尚未明确，不能提交题材分类")
    male_genre = str(payload.get("male_genre") or "").strip()
    female_genre = str(payload.get("female_genre") or "").strip()
    relation_type = str(payload.get("female_relation") or "").strip()
    if channel == "male" and male_genre and male_genre not in set(dictionary().get("male", {})):
        raise ValueError("男频一级分类不在跨平台字典中")
    if channel == "female" and female_genre and female_genre not in set(dictionary().get("female", {}).get("story_types", [])):
        raise ValueError("女频二级题材不在跨平台字典中")
    if channel == "female" and relation_type and relation_type not in {"romance", "danmei", "baihe", "no_cp", "unknown"}:
        raise ValueError("女频关系类型无效")
    db = connect(); results = []; stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        for work_pk in dict.fromkeys(int(pk) for pk in work_pks):
            work = db.execute("SELECT * FROM works WHERE work_pk=?", (work_pk,)).fetchone()
            if not work: raise LookupError(f"作品不存在：{work_pk}")
            identity = (work["platform"], work["platform_work_id"])
            fr = db.execute("SELECT classification_id,relation_type,relation_status FROM female_relation_classifications WHERE platform=? AND platform_work_id=? ORDER BY classified_at DESC,classification_id DESC LIMIT 1", identity).fetchone()
            actual_channel = "male" if work["gender"] == "男频" else "female" if work["gender"] == "女频" or fr else "unknown"
            if channel != actual_channel: raise ValueError(f"作品 {work_pk} 的频道与批量修改频道不一致")
            appearance = db.execute("SELECT appearance_id,classification_json FROM appearances WHERE platform=? AND json_extract(normalized_json,'$.work_id')=? ORDER BY appearance_id DESC LIMIT 1", identity).fetchone()
            if not appearance: raise ValueError(f"作品 {work_pk} 没有可写入分类的原始出现记录")
            classification = json.loads(appearance["classification_json"] or "{}")
            classification.update(classification_basis=evidence, classification_status="已匹配",
                                  classification_source="manual_user", classification_rule_version="manual-v1",
                                  classification_dictionary_version=dictionary().get("rule_version", "unknown"),
                                  dictionary_version=dictionary().get("rule_version", "unknown"),
                                  classification_evidence=evidence, classification_time=stamp)
            classification["classification_state"] = "confirmed"
            classification["channel"] = channel
            taxonomy = dictionary().get("female", {})
            relation_code = {item["label"]: item["code"] for item in taxonomy.get("relation_codes", [])}
            genre_code = {item["label"]: item["code"] for item in taxonomy.get("story_type_codes", [])}
            if channel == "male":
                classification["unified_category_l1"] = male_genre or None
                classification["unified_category_l2"] = None
            else:
                classification["unified_category_l1"] = None
                classification["unified_category_l2"] = female_genre or None
                classification["female_relation"] = relation_type or (fr["relation_type"] if fr else classification.get("female_relation"))
                if relation_type:
                    classification["female_relation_source"] = "manual_user"
                    classification["female_relation_evidence"] = {"manual_evidence": evidence}
                classification["female_genre"] = genre_code.get(female_genre) if female_genre else None
                classification["female_genre_code"] = genre_code.get(female_genre) if female_genre else None
                if female_genre:
                    classification["female_genre_source"] = "manual_user"
                    classification["female_genre_evidence"] = {"manual_evidence": evidence}
                jjwxc_female = work["platform"] == "jjwxc" and channel == "female"
                classification["relation_status"] = ("confirmed" if relation_type else
                    "confirmed" if jjwxc_female else (fr["relation_status"] if fr else classification.get("relation_status", "pending_review")))
                classification["genre_status"] = ("confirmed" if female_genre else
                    classification.get("genre_status", "unknown") if jjwxc_female else "pending_review")
                if jjwxc_female:
                    topic_state = "confirmed" if classification.get("unified_category_l2") else "unknown"
                    classification["classification_state"] = topic_state
                    classification["classification_status"] = dictionary()["statuses"]["matched"] if topic_state == "confirmed" else "unknown"
                if relation_type:
                    if fr:
                        db.execute("UPDATE female_relation_classifications SET relation_type=?,relation_status=?,classification_source=?,classification_evidence=?,relation_rule_version=?,classification_dictionary_version=?,classified_at=? WHERE classification_id=?",
                                   (relation_type, "confirmed", "manual_user", evidence, "manual-v1", dictionary().get("rule_version", "unknown"), stamp, fr["classification_id"]))
                    else:
                        db.execute("INSERT INTO female_relation_classifications(platform,platform_work_id,relation_type,relation_status,classification_source,classification_evidence,relation_rule_version,classification_dictionary_version,classified_at) VALUES(?,?,?,?,?,?,?,?,?)",
                                   (*identity, relation_type, "confirmed", "manual_user", evidence, "manual-v1", dictionary().get("rule_version", "unknown"), stamp))
            db.execute("UPDATE appearances SET classification_json=? WHERE appearance_id=?",
                       (json.dumps(classification, ensure_ascii=False), appearance["appearance_id"]))
            results.append({"work_pk": work_pk, "classification_status": "已匹配", "classified_at": stamp})
        db.commit(); return results
    except Exception:
        db.rollback(); raise
    finally:
        db.close()


EXPORT_FIELDS = [
    {"id":"platform","label":"\u5e73\u53f0","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"works.platform"},
    {"id":"platform_work_id","label":"\u5e73\u53f0\u4f5c\u54c1ID","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"works.platform_work_id"},
    {"id":"work_url","label":"\u4f5c\u54c1\u94fe\u63a5","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"appearances.raw_json.canonical_url"},
    {"id":"title","label":"\u4e66\u540d","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"works.title"},
    {"id":"author","label":"\u4f5c\u8005","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"works.author"},
    {"id":"channel","label":"\u9891\u9053","group":"\u4f5c\u54c1\u57fa\u7840\u4fe1\u606f","source":"works.gender"},
    {"id":"original_category","label":"\u5e73\u53f0\u539f\u59cb\u5206\u7c7b","group":"\u5206\u7c7b\u4fe1\u606f","source":"works.original_category"},
    {"id":"male_genre","label":"\u7537\u9891\u7edf\u4e00\u4e00\u7ea7\u9898\u6750","group":"\u5206\u7c7b\u4fe1\u606f","source":"appearances.classification_json.unified_category_l1 (male only)"},
    {"id":"female_relation","label":"\u5973\u9891\u4e00\u7ea7\u60c5\u611f\u5173\u7cfb","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.relation_type"},
    {"id":"female_genre","label":"\u5973\u9891\u4e8c\u7ea7\u9898\u6750","group":"\u5206\u7c7b\u4fe1\u606f","source":"appearances.classification_json.unified_category_l2 (female only)"},
    {"id":"classification_status","label":"\u5206\u7c7b\u72b6\u6001","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.relation_status"},
    {"id":"classification_evidence","label":"\u5206\u7c7b\u8bc1\u636e","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.classification_evidence"},
    {"id":"classification_source","label":"\u5206\u7c7b\u6765\u6e90","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.classification_source"},
    {"id":"relation_rule_version","label":"\u5206\u7c7b\u89c4\u5219\u7248\u672c","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.relation_rule_version"},
    {"id":"dictionary_version","label":"\u5b57\u5178\u7248\u672c","group":"\u5206\u7c7b\u4fe1\u606f","source":"female_relation_classifications.classification_dictionary_version"},
    {"id":"description","label":"\u4f5c\u54c1\u7b80\u4ecb","group":"\u5185\u5bb9\u4fe1\u606f","source":"works.description"},
    {"id":"original_tags","label":"\u539f\u59cb\u5c0f\u6807\u7b7e","group":"\u5185\u5bb9\u4fe1\u606f","source":"works.original_tags"},
    {"id":"standard_tags","label":"\u6807\u51c6\u5316\u6807\u7b7e","group":"\u5185\u5bb9\u4fe1\u606f","source":"content_features.standard_concept"},
    {"id":"word_count","label":"\u5b57\u6570","group":"\u5185\u5bb9\u4fe1\u606f","source":"works.word_count"},
    {"id":"serial_status","label":"\u8fde\u8f7d\u72b6\u6001","group":"\u5185\u5bb9\u4fe1\u606f","source":"appearances.normalized_json.serial_status"},
    {"id":"platform_metrics","label":"\u5e73\u53f0\u4e13\u6709\u6307\u6807\uff08\u539f\u503c JSON\uff09","group":"\u5e73\u53f0\u4e13\u6709\u6307\u6807","source":"platform_metrics.metric_code/raw_value"},
    {"id":"board_name","label":"\u699c\u5355\u540d\u79f0","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.board_name"},
    {"id":"board_type","label":"\u699c\u5355\u7c7b\u578b","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.board_type"},
    {"id":"rank_category","label":"\u699c\u5355\u4e1a\u52a1\u7c7b\u578b","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.rank_category"},
    {"id":"rank_scope","label":"\u699c\u5355\u8303\u56f4","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.rank_scope"},
    {"id":"rank_channel","label":"\u699c\u5355\u9891\u9053","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.channel"},
    {"id":"platform_category","label":"\u5e73\u53f0\u539f\u59cb\u699c\u5355\u5206\u7c7b","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.platform_category"},
    {"id":"period_type","label":"\u7edf\u8ba1\u5468\u671f\u7c7b\u578b","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.period_type"},
    {"id":"period_code","label":"\u699c\u5355\u5468\u671f\u6807\u8bc6","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.period_code"},
    {"id":"rank_position","label":"\u699c\u5355\u6392\u540d","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.rank_position"},
    {"id":"captured_at","label":"\u91c7\u96c6\u65e5\u671f","group":"\u699c\u5355\u4fe1\u606f","source":"rank_appearances.captured_at"},
]
RELATION_TYPES = FEMALE_RELATION_TYPES
_EXPORT_BY_ID = {field["id"]: field for field in EXPORT_FIELDS}


def custom_export_options() -> dict[str, Any]:
    """Describe only fields that have a real source in the current SQLite schema."""
    db = _connect_export_readonly()
    try:
        tables = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        standard_count = db.execute("SELECT COUNT(*) FROM content_features WHERE standard_concept IS NOT NULL AND TRIM(standard_concept)<>''").fetchone()[0] if "content_features" in tables else 0
        fields = []
        for item in EXPORT_FIELDS:
            field = dict(item)
            field["available"] = field["id"] != "standard_tags" or standard_count > 0
            if field["id"] == "standard_tags" and not field["available"]:
                field["unavailable_reason"] = "\u5f53\u524d\u6ca1\u6709\u5df2\u6807\u51c6\u5316\u6807\u7b7e\u8bb0\u5f55"
            fields.append(field)
        platforms = [dict(r) for r in db.execute("SELECT platform,COUNT(*) AS work_count FROM works GROUP BY platform ORDER BY platform")]
        statuses = sorted({r[0] for r in db.execute("SELECT relation_status FROM female_relation_classifications WHERE relation_status IS NOT NULL AND TRIM(relation_status)<>''")} |
                          {r[0] for r in db.execute("SELECT DISTINCT json_extract(classification_json,'$.classification_status') FROM appearances WHERE json_extract(classification_json,'$.classification_status') IS NOT NULL AND TRIM(json_extract(classification_json,'$.classification_status'))<>''")})
        categories = [dict(r) for r in db.execute("""WITH latest AS (
            SELECT a.platform,json_extract(a.normalized_json,'$.work_id') AS platform_work_id,
                   json_extract(a.classification_json,'$.unified_category_l1') AS category_l1,
                   json_extract(a.classification_json,'$.unified_category_l2') AS category_l2,
                   ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
            FROM appearances a), feature_ranked AS (
            SELECT cf.*,ROW_NUMBER() OVER(PARTITION BY cf.work_pk ORDER BY cf.feature_id DESC) rn FROM content_features cf)
            SELECT DISTINCT CASE WHEN w.gender='男频' THEN 'male'
              WHEN w.gender='女频' OR EXISTS(SELECT 1 FROM female_relation_classifications fr WHERE fr.platform=w.platform AND fr.platform_work_id=w.platform_work_id) THEN 'female'
              ELSE 'unknown' END channel,
              COALESCE(latest.category_l1,cf.dimension_l1) category_l1,
              COALESCE(latest.category_l2,cf.dimension_l2) category_l2
            FROM works w LEFT JOIN latest ON latest.platform=w.platform AND latest.platform_work_id=w.platform_work_id AND latest.rn=1
            LEFT JOIN feature_ranked cf ON cf.work_pk=w.work_pk AND cf.rn=1
            WHERE COALESCE(latest.category_l1,cf.dimension_l1) IS NOT NULL
              AND TRIM(COALESCE(latest.category_l1,cf.dimension_l1))<>''
            ORDER BY channel,category_l1,category_l2""")]
        channels = [dict(r) for r in db.execute("""SELECT channel,COUNT(*) work_count FROM (
            SELECT w.platform,w.platform_work_id,CASE
              WHEN w.gender='男频' THEN 'male'
              WHEN w.gender='女频' OR EXISTS(SELECT 1 FROM female_relation_classifications fr WHERE fr.platform=w.platform AND fr.platform_work_id=w.platform_work_id) THEN 'female'
              ELSE 'unknown' END channel FROM works w) GROUP BY channel ORDER BY channel""")]
        male_genres = [r[0] for r in db.execute("""WITH latest AS (SELECT a.platform,json_extract(a.normalized_json,'$.work_id') work_id,json_extract(a.classification_json,'$.unified_category_l1') genre,ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn FROM appearances a)
            SELECT DISTINCT l.genre FROM latest l JOIN works w ON w.platform=l.platform AND w.platform_work_id=l.work_id WHERE l.rn=1 AND w.gender='男频' AND l.genre IS NOT NULL ORDER BY l.genre""")]
        # Selector options come from the complete taxonomy, not observed assignments.
        female_genres = list(dictionary().get("female", {}).get("story_types", []))
        boards = {key: [r[0] for r in db.execute(f"SELECT DISTINCT {column} FROM rank_appearances WHERE {column} IS NOT NULL AND TRIM({column})<>'' ORDER BY {column}")]
                  for key, column in (("board_names", "board_name"), ("board_types", "board_type"), ("board_periods", "board_period"))}
        boards["board_types"] = list(RANK_METADATA_OPTIONS["rank_category"])
        statuses_work = [r[0] for r in db.execute("SELECT DISTINCT json_extract(normalized_json,'$.serial_status') FROM appearances WHERE json_extract(normalized_json,'$.serial_status') IS NOT NULL AND TRIM(json_extract(normalized_json,'$.serial_status'))<>'' ORDER BY 1")]
        metric_count = db.execute("SELECT COUNT(*) FROM platform_metrics WHERE raw_value IS NOT NULL AND TRIM(raw_value)<>''").fetchone()[0] if "platform_metrics" in tables else 0
        for field in fields:
            if field["id"] == "platform_metrics":
                field["available"] = metric_count > 0
                if not field["available"]: field["unavailable_reason"] = "\u5f53\u524d\u6570\u636e\u5e93\u6ca1\u6709\u5e73\u53f0\u6307\u6807\u89c2\u6d4b\u503c"
        return {"fields": fields, "platforms": platforms, "relation_types": list(FEMALE_RELATION_TYPES), "statuses": statuses,
                "categories": categories, "male_genres": male_genres, "female_genres": female_genres,
                "channels": channels, "serial_statuses": statuses_work, **boards}
    finally:
        db.close()


def _export_rows(filters: dict[str, Any] | None = None) -> tuple[list[dict[str, Any]], dict[tuple[str, str], list[dict[str, Any]]]]:
    filters = filters or {}
    db = _connect_export_readonly()
    try:
        channel = filters.get("channel") or "female"
        clauses: list[str] = []
        params: list[Any] = []
        if channel == "female":
            clauses.append("(w.gender=? OR EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id))")
            params.append("\u5973\u9891")
        elif channel == "male":
            clauses.append("w.gender=?"); params.append("\u7537\u9891")
        elif channel == "unknown":
            clauses.append("(w.gender IS NULL OR TRIM(w.gender)='' OR w.gender NOT IN (?,?)) AND NOT EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id)"); params.extend(("\u7537\u9891", "\u5973\u9891"))
        if filters.get("platform"):
            clauses.append("w.platform=?"); params.append(filters["platform"])
        if filters.get("relation_type"):
            clauses.append("EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id AND f.classification_id=(SELECT MAX(f2.classification_id) FROM female_relation_classifications f2 WHERE f2.platform=w.platform AND f2.platform_work_id=w.platform_work_id) AND f.relation_type=?)"); params.append(filters["relation_type"])
        if filters.get("female_relation"):
            clauses.append("EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id AND f.classification_id=(SELECT MAX(f2.classification_id) FROM female_relation_classifications f2 WHERE f2.platform=w.platform AND f2.platform_work_id=w.platform_work_id) AND f.relation_type=?)"); params.append(filters["female_relation"])
        latest_class = lambda field: f"(SELECT json_extract(a.classification_json,'$.{field}') FROM appearances a WHERE a.platform=w.platform AND json_extract(a.normalized_json,'$.work_id')=w.platform_work_id ORDER BY a.appearance_id DESC LIMIT 1)"
        if filters.get("classification_status"):
            clauses.append("(EXISTS (SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id AND f.classification_id=(SELECT MAX(f2.classification_id) FROM female_relation_classifications f2 WHERE f2.platform=w.platform AND f2.platform_work_id=w.platform_work_id) AND f.relation_status=?) OR " + latest_class("classification_status") + "=?)"); params.extend((filters["classification_status"], filters["classification_status"]))
        for key, field, channel in (("male_genre", "unified_category_l1", "male"), ("female_genre", "unified_category_l2", "female")):
            if filters.get(key):
                expr = latest_class(field)
                if channel == "male": clauses.append("w.gender=?"); params.append("男频")
                else: clauses.append("(w.gender=? OR EXISTS(SELECT 1 FROM female_relation_classifications f WHERE f.platform=w.platform AND f.platform_work_id=w.platform_work_id))"); params.append("女频")
                if filters[key] == "__unclassified__": clauses.append(f"({expr} IS NULL OR TRIM(CAST({expr} AS TEXT))='')")
                else: clauses.append(f"{expr}=?"); params.append(filters[key])
        for key, field in (("category_l1", "unified_category_l1"), ("category_l2", "unified_category_l2")):
            if filters.get(key):
                expr=f"COALESCE({latest_class(field)},(SELECT cf.{ 'dimension_l1' if key == 'category_l1' else 'dimension_l2' } FROM content_features cf WHERE cf.work_pk=w.work_pk ORDER BY cf.feature_id DESC LIMIT 1))"
                if filters[key] == "__unclassified__": clauses.append(f"({expr} IS NULL OR TRIM(CAST({expr} AS TEXT))='')")
                else: clauses.append(f"{expr}=?"); params.append(filters[key])
        if filters.get("serial_status"):
            clauses.append("(SELECT json_extract(a.normalized_json,'$.serial_status') FROM appearances a WHERE a.platform=w.platform AND json_extract(a.normalized_json,'$.work_id')=w.platform_work_id ORDER BY a.appearance_id DESC LIMIT 1)=?"); params.append(filters["serial_status"])
        if filters.get("tag"):
            clauses.append("w.original_tags LIKE ? ESCAPE '\\'"); params.append("%" + str(filters["tag"]).replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%")
        if filters.get("word_min"):
            clauses.append("CAST(REPLACE(w.word_count,',','') AS INTEGER)>=?"); params.append(int(filters["word_min"]))
        if filters.get("word_max"):
            clauses.append("CAST(REPLACE(w.word_count,',','') AS INTEGER)<=?"); params.append(int(filters["word_max"]))
        rank_clauses: list[str] = []
        rank_params: list[Any] = []
        for key, column in (("board_name", "board_name"), ("board_type", "board_type"), ("board_period", "board_period")):
            if filters.get(key):
                if key == "board_type" and canonical_rank_category(filters[key]):
                    aliases = RANK_CATEGORY_LEGACY_VALUES[canonical_rank_category(filters[key])]
                    rank_clauses.append(f"r.{column} IN ({','.join('?' for _ in aliases)})"); rank_params.extend(aliases)
                else:
                    rank_clauses.append(f"r.{column}=?"); rank_params.append(filters[key])
        if filters.get("rank_min"):
            rank_clauses.append("CAST(r.rank_position AS INTEGER)>=?"); rank_params.append(int(filters["rank_min"]))
        if filters.get("rank_max"):
            rank_clauses.append("CAST(r.rank_position AS INTEGER)<=?"); rank_params.append(int(filters["rank_max"]))
        if filters.get("captured_from"):
            rank_clauses.append("date(r.captured_at)>=date(?)"); rank_params.append(filters["captured_from"])
        if filters.get("captured_to"):
            rank_clauses.append("date(r.captured_at)<=date(?)"); rank_params.append(filters["captured_to"])
        rank_where = " AND ".join(rank_clauses)
        rank_exists = "EXISTS (SELECT 1 FROM rank_appearances r WHERE r.work_pk=w.work_pk" + (" AND " + rank_where if rank_where else "") + ")"
        if rank_clauses:
            clauses.append(rank_exists); params.extend(rank_params)
        query = "SELECT w.* FROM works w" + (" WHERE " + " AND ".join(clauses) if clauses else "")
        works = [dict(r) for r in db.execute(query + " ORDER BY w.platform,w.platform_work_id", params)]
        identities = {(r["platform"], r["platform_work_id"]) for r in works}
        if not identities:
            return [], {}

        relation_rows = db.execute("""SELECT f.* FROM female_relation_classifications f
            JOIN (SELECT platform,platform_work_id,MAX(classification_id) AS classification_id
                  FROM female_relation_classifications GROUP BY platform,platform_work_id) latest
            USING(platform,platform_work_id,classification_id)""").fetchall()
        relations = {(r["platform"], r["platform_work_id"]): dict(r) for r in relation_rows}

        appearance_rows = db.execute("""SELECT a.appearance_id,a.platform,a.normalized_json,a.raw_json,a.classification_json
            FROM appearances a ORDER BY a.appearance_id DESC""").fetchall()
        appearance_data: dict[tuple[str, str], dict[str, Any]] = {}
        for row in appearance_rows:
            normalized = json.loads(row["normalized_json"] or "{}")
            identity = (row["platform"], str(normalized.get("work_id") or ""))
            if identity not in appearance_data:
                appearance_data[identity] = {
                    "normalized": normalized,
                    "raw": json.loads(row["raw_json"] or "{}"),
                    "classification": json.loads(row["classification_json"] or "{}"),
                    "appearance_id": int(row["appearance_id"]),
                }

        rank_rows: dict[tuple[str, str], list[dict[str, Any]]] = {identity: [] for identity in identities}
        rank_query = """SELECT w.platform,w.platform_work_id,r.board_name,r.board_type,r.board_period,
            r.rank_position,r.captured_at,r.rank_appearance_id
            FROM rank_appearances r JOIN works w USING(work_pk)
            """
        rank_values: list[Any] = []
        if rank_clauses:
            rank_query += " WHERE " + rank_where; rank_values.extend(rank_params)
        rank_data = db.execute(rank_query + " ORDER BY r.captured_at,r.rank_appearance_id", rank_values).fetchall()
        for row in rank_data:
            identity = (row["platform"], row["platform_work_id"])
            if identity in rank_rows:
                rank_rows[identity].append(dict(row))

        feature_rows = db.execute("""SELECT w.platform,w.platform_work_id,cf.standard_concept FROM content_features cf
            JOIN works w USING(work_pk) WHERE cf.standard_concept IS NOT NULL AND TRIM(cf.standard_concept)<>''
            ORDER BY cf.feature_id""").fetchall() if "content_features" in {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} else []
        features: dict[tuple[str, str], list[str]] = {}
        feature_dimensions: dict[tuple[str, str], dict[str, Any]] = {}
        for row in feature_rows:
            identity = (row["platform"], row["platform_work_id"])
            features.setdefault(identity, []).append(row["standard_concept"])
        dimension_rows = db.execute("""SELECT w.platform,w.platform_work_id,cf.dimension_l1,cf.dimension_l2
            FROM content_features cf JOIN works w USING(work_pk)
            WHERE cf.dimension_l1 IS NOT NULL OR cf.dimension_l2 IS NOT NULL
            ORDER BY cf.feature_id""").fetchall() if "content_features" in {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} else []
        for row in dimension_rows:
            feature_dimensions[(row["platform"], row["platform_work_id"])] = {"unified_category_l1": row["dimension_l1"], "unified_category_l2": row["dimension_l2"]}

        metric_rows = db.execute("""SELECT a.platform,json_extract(a.normalized_json,'$.work_id') AS platform_work_id,
            pm.metric_code,pm.raw_value FROM platform_metrics pm JOIN appearances a USING(appearance_id)
            WHERE pm.raw_value IS NOT NULL AND TRIM(pm.raw_value)<>'' ORDER BY a.appearance_id,pm.metric_code""").fetchall() if "platform_metrics" in {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")} else []
        metrics: dict[tuple[str, str], dict[str, str]] = {}
        for row in metric_rows:
            metrics.setdefault((row["platform"], str(row["platform_work_id"] or "")), {})[row["metric_code"]] = row["raw_value"]

        for work in works:
            identity = (work["platform"], work["platform_work_id"])
            work["_relation"] = relations.get(identity, {})
            work["_appearance"] = appearance_data.get(identity, {})
            work["_ranks"] = rank_rows.get(identity, [])
            work["_standard_tags"] = list(dict.fromkeys(features.get(identity, [])))
            work["_dimensions"] = feature_dimensions.get(identity, {})
            work["_platform_metrics"] = metrics.get(identity, {})
        return works, rank_rows
    finally:
        db.close()


def _female_export_rows(filters: dict[str, Any] | None = None):
    """Backward-compatible wrapper for existing female export callers."""
    return _export_rows({"channel": "female", **(filters or {})})


def rank_record_options() -> dict[str, list[str]]:
    db = _connect_export_readonly()
    try:
        categories = [dict(row) for row in db.execute("""WITH latest AS (
            SELECT a.platform,json_extract(a.normalized_json,'$.work_id') platform_work_id,
                   json_extract(a.classification_json,'$.unified_category_l1') category_l1,
                   json_extract(a.classification_json,'$.unified_category_l2') category_l2,
                   ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
            FROM appearances a), feature_ranked AS (
            SELECT cf.*,ROW_NUMBER() OVER(PARTITION BY cf.work_pk ORDER BY cf.feature_id DESC) rn FROM content_features cf)
            SELECT DISTINCT COALESCE(latest.category_l1,cf.dimension_l1) category_l1,
                   COALESCE(latest.category_l2,cf.dimension_l2) category_l2
            FROM works w LEFT JOIN latest ON latest.platform=w.platform AND latest.platform_work_id=w.platform_work_id AND latest.rn=1
            LEFT JOIN feature_ranked cf ON cf.work_pk=w.work_pk AND cf.rn=1
            WHERE COALESCE(latest.category_l1,cf.dimension_l1) IS NOT NULL ORDER BY category_l1,category_l2""")]
        relation_types = [r[0] for r in db.execute("SELECT DISTINCT relation_type FROM female_relation_classifications WHERE relation_type IS NOT NULL ORDER BY relation_type")]
        male_genres = [r[0] for r in db.execute("""WITH latest AS (SELECT a.platform,json_extract(a.normalized_json,'$.work_id') work_id,json_extract(a.classification_json,'$.unified_category_l1') genre,ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn FROM appearances a)
            SELECT DISTINCT l.genre FROM latest l JOIN works w ON w.platform=l.platform AND w.platform_work_id=l.work_id WHERE l.rn=1 AND w.gender='男频' AND l.genre IS NOT NULL ORDER BY l.genre""")]
        female_genres = list(dictionary().get("female", {}).get("story_types", []))
        return {
            "platforms": [r[0] for r in db.execute("SELECT DISTINCT platform FROM works ORDER BY platform")],
            "genders": ["\u7537\u9891", "\u5973\u9891", "unknown"],
            "board_names": [r[0] for r in db.execute("SELECT DISTINCT board_name FROM rank_appearances WHERE board_name IS NOT NULL AND TRIM(board_name)<>'' ORDER BY board_name")],
            "board_types": list(RANK_METADATA_OPTIONS["rank_category"]),
            "board_periods": [r[0] for r in db.execute("SELECT DISTINCT board_period FROM rank_appearances WHERE board_period IS NOT NULL AND TRIM(board_period)<>'' ORDER BY board_period")],
            "rank_categories": list(RANK_METADATA_OPTIONS["rank_category"]),
            "rank_scopes": [r[0] for r in db.execute("SELECT DISTINCT rank_scope FROM rank_appearances WHERE rank_scope IS NOT NULL AND TRIM(rank_scope)<>'' ORDER BY rank_scope")],
            "rank_channels": [r[0] for r in db.execute("SELECT DISTINCT channel FROM rank_appearances WHERE channel IS NOT NULL AND TRIM(channel)<>'' ORDER BY channel")],
            "platform_categories": [r[0] for r in db.execute("SELECT DISTINCT platform_category FROM rank_appearances WHERE platform_category IS NOT NULL AND TRIM(platform_category)<>'' ORDER BY platform_category")],
            "period_types": [r[0] for r in db.execute("SELECT DISTINCT period_type FROM rank_appearances WHERE period_type IS NOT NULL AND TRIM(period_type)<>'' ORDER BY period_type")],
            "period_codes": [r[0] for r in db.execute("SELECT DISTINCT period_code FROM rank_appearances WHERE period_code IS NOT NULL AND TRIM(period_code)<>'' ORDER BY period_code")],
            "categories": categories,
            "male_genres": male_genres,
            "female_genres": female_genres,
            "female_relations": relation_types,
        }
    finally:
        db.close()


def rank_records(filters: dict[str, Any] | None = None, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    """Filter and paginate rank appearances in SQLite, preserving each appearance row."""
    filters = filters or {}
    page = max(1, int(page)); page_size = max(1, min(100, int(page_size)))
    where: list[str] = []; params: list[Any] = []
    for key, column in (("platform", "platform"), ("gender", "gender"),
                        ("board_name", "board_name"), ("board_type", "board_type"),
                        ("board_period", "board_period"), ("rank_category", "rank_category"),
                        ("rank_scope", "rank_scope"), ("channel", "channel"),
                        ("platform_category", "platform_category"), ("period_type", "period_type"),
                        ("period_code", "period_code")):
        if filters.get(key):
            if key in {"board_type", "rank_category"} and canonical_rank_category(filters[key]):
                code = canonical_rank_category(filters[key])
                aliases = RANK_CATEGORY_LEGACY_VALUES[code]
                where.append(f"{column} IN ({','.join('?' for _ in aliases)})")
                params.extend(aliases)
            else:
                where.append(f"{column}=?"); params.append(filters[key])
    if filters.get("q"):
        where.append("(title LIKE ? OR platform_work_id LIKE ?)"); params.extend((f"%{filters['q']}%", f"%{filters['q']}%"))
    if filters.get("work_id"):
        where.append("platform_work_id LIKE ?"); params.append(f"%{filters['work_id']}%")
    if filters.get("author"):
        where.append("author LIKE ?"); params.append(f"%{filters['author']}%")
    for key, expr, op in (("rank_min", "CAST(rank_position AS INTEGER)", ">="),
                          ("rank_max", "CAST(rank_position AS INTEGER)", "<="),
                          ("captured_from", "date(captured_at)", ">="),
                          ("captured_to", "date(captured_at)", "<=")):
        if filters.get(key): where.append(f"{expr}{op}?"); params.append(filters[key])
    for key, expr in (("male_genre", "male_genre"), ("female_relation", "female_relation"), ("female_genre", "female_genre"),
                      ("category_l1", "category_l1"),
                      ("category_l2", "category_l2")):
        if filters.get(key) == "__unclassified__": where.append(f"({expr} IS NULL OR TRIM(CAST({expr} AS TEXT))='')")
        elif filters.get(key): where.append(f"{expr}=?"); params.append(filters[key])
    where_sql = " WHERE " + " AND ".join(where) if where else ""
    base = """WITH latest AS (
        SELECT a.platform,json_extract(a.normalized_json,'$.work_id') platform_work_id,
               json_extract(a.classification_json,'$.unified_category_l1') category_l1,
               json_extract(a.classification_json,'$.unified_category_l2') category_l2,
               ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
        FROM appearances a), latest_relation AS (
        SELECT f.*,ROW_NUMBER() OVER(PARTITION BY f.platform,f.platform_work_id ORDER BY f.classified_at DESC,f.classification_id DESC) rn FROM female_relation_classifications f), feature_ranked AS (
        SELECT cf.*,ROW_NUMBER() OVER(PARTITION BY cf.work_pk ORDER BY cf.feature_id DESC) rn FROM content_features cf)
        SELECT r.rank_appearance_id,r.work_pk,r.board_name,r.board_type,r.board_period,r.rank_category,r.rank_scope,
               r.channel,r.platform_category,r.period_type,r.period_code,r.platform_rank_url,r.platform_rank_code,r.rank_position,r.captured_at,
               r.source_sheet,r.source_row,w.platform,w.platform_work_id,w.title,w.author,
               CASE WHEN w.gender='\u7537\u9891' THEN '\u7537\u9891'
                    WHEN w.gender='\u5973\u9891' OR EXISTS(SELECT 1 FROM female_relation_classifications fr WHERE fr.platform=w.platform AND fr.platform_work_id=w.platform_work_id) THEN '\u5973\u9891'
                    ELSE 'unknown' END AS gender,w.original_category,w.original_tags,
               COALESCE(fc.category_l1,cf.dimension_l1) category_l1,COALESCE(fc.category_l2,cf.dimension_l2) category_l2,
               CASE WHEN w.gender='男频' THEN COALESCE(fc.category_l1,cf.dimension_l1) END male_genre,
               CASE WHEN w.gender='女频' OR fr.classification_id IS NOT NULL THEN fr.relation_type END female_relation,
               CASE WHEN w.gender='女频' OR fr.classification_id IS NOT NULL THEN COALESCE(fc.category_l2,cf.dimension_l2) END female_genre
        FROM rank_appearances r JOIN works w USING(work_pk)
        LEFT JOIN latest fc ON fc.platform=w.platform AND fc.platform_work_id=w.platform_work_id AND fc.rn=1
        LEFT JOIN feature_ranked cf ON cf.work_pk=w.work_pk AND cf.rn=1
        LEFT JOIN latest_relation fr ON fr.platform=w.platform AND fr.platform_work_id=w.platform_work_id AND fr.rn=1"""
    db = _connect_export_readonly()
    try:
        total = int(db.execute("SELECT COUNT(*) FROM (" + base + ") x" + where_sql, params).fetchone()[0])
        page_count = (total + page_size - 1)//page_size
        page = min(page, max(1, page_count))
        items = [dict(row) for row in db.execute("SELECT * FROM (" + base + ") x" + where_sql +
                    " ORDER BY date(captured_at) DESC,CAST(rank_position AS INTEGER),rank_appearance_id DESC LIMIT ? OFFSET ?",
                    (*params, page_size, (page-1)*page_size))]
        for item in items:
            item["rank_category"] = canonical_rank_category(item.get("rank_category")) or item.get("rank_category")
            item["board_type"] = canonical_rank_category(item.get("board_type")) or item.get("board_type")
        return {"items": items, "total": total, "page": page, "page_size": page_size,
                "page_count": page_count, "filters": filters}
    finally:
        db.close()


def _custom_export_record(work: dict[str, Any], field_id: str, granularity: str, rank: dict[str, Any] | None = None) -> Any:
    relation = work.get("_relation", {})
    appearance = work.get("_appearance", {})
    normalized = appearance.get("normalized", {})
    raw = appearance.get("raw", {})
    classification = appearance.get("classification", {})
    if field_id == "platform": return PLATFORM_NAMES.get(work.get("platform"), work.get("platform"))
    if field_id in {"platform_work_id", "title", "author", "original_category", "original_tags", "description", "word_count"}: return work.get(field_id)
    if field_id == "channel": return "男频" if work.get("gender") == "男频" else "女频" if relation else work.get("gender")
    if field_id == "work_url": return raw.get("canonical_url") or raw.get("work_url") or raw.get("url")
    if field_id == "male_genre": return (classification.get("unified_category_l1") or work.get("_dimensions", {}).get("unified_category_l1")) if work.get("gender") == "男频" else None
    if field_id == "female_genre": return (classification.get("unified_category_l2") or work.get("_dimensions", {}).get("unified_category_l2")) if work.get("gender") == "女频" or relation else None
    if field_id in {"female_relation", "female_relation_type"}: return relation.get("relation_type")
    if field_id == "classification_status": return relation.get("relation_status") or classification.get("classification_status")
    if field_id == "classification_evidence": return relation.get("classification_evidence") or classification.get("classification_basis")
    if field_id == "classification_source": return relation.get("classification_source") or classification.get("classification_source")
    if field_id == "relation_rule_version": return relation.get("relation_rule_version") or classification.get("classification_rule_version")
    if field_id == "dictionary_version": return relation.get("classification_dictionary_version")
    if field_id == "standard_tags": return work.get("_standard_tags") or None
    if field_id == "platform_metrics": return work.get("_platform_metrics") or None
    if field_id == "serial_status": return normalized.get("serial_status")
    rank = rank or {}
    if field_id == "board_name": return rank.get("board_name")
    if field_id == "board_type": return canonical_rank_category(rank.get("board_type")) or rank.get("board_type")
    if field_id in {"rank_category", "rank_scope", "rank_channel", "platform_category", "period_type", "period_code"}:
        value = rank.get({"rank_channel": "channel"}.get(field_id, field_id))
        return canonical_rank_category(value) or value if field_id == "rank_category" else value
    if field_id == "rank_position": return rank.get("rank_position")
    if field_id == "captured_at": return rank.get("captured_at")
    return None


def _validate_export_request(filters: dict[str, Any] | None, field_ids: list[str], granularity: str) -> list[dict[str, Any]]:
    filters = filters or {}
    if not field_ids:
        raise ValueError("\u8bf7\u81f3\u5c11\u9009\u62e9\u4e00\u4e2a\u5bfc\u51fa\u5b57\u6bb5")
    if len(set(field_ids)) != len(field_ids) or any(field_id not in _EXPORT_BY_ID for field_id in field_ids):
        raise ValueError("\u5bfc\u51fa\u5b57\u6bb5\u5305\u542b\u91cd\u590d\u9879\u6216\u4e0d\u652f\u6301\u7684\u5b57\u6bb5")
    if filters.get("relation_type") and filters["relation_type"] not in RELATION_TYPES:
        raise ValueError("\u5973\u9891\u5173\u7cfb\u7c7b\u578b\u65e0\u6548")
    if filters.get("channel") and filters["channel"] not in {"all", "male", "female", "unknown"}:
        raise ValueError("\u9891\u9053\u7b5b\u9009\u65e0\u6548")
    if filters.get("channel") == "male" and {"female_relation", "female_genre", "female_relation_type"} & set(field_ids):
        raise ValueError("\u7537\u9891\u5bfc\u51fa\u4e0d\u652f\u6301\u5973\u9891\u5173\u7cfb\u6216\u5973\u9891\u9898\u6750\u5b57\u6bb5")
    if filters.get("channel") == "female" and "male_genre" in field_ids:
        raise ValueError("\u5973\u9891\u5bfc\u51fa\u4e0d\u652f\u6301\u7537\u9891\u9898\u6750\u5b57\u6bb5")
    for key in ("word_min", "word_max", "rank_min", "rank_max"):
        if filters.get(key) and (not str(filters[key]).isdigit() or int(filters[key]) < 0):
            raise ValueError("\u5b57\u6570\u548c\u699c\u5355\u6392\u540d\u8303\u56f4\u5fc5\u987b\u4e3a\u975e\u8d1f\u6574\u6570")
    if filters.get("word_min") and filters.get("word_max") and int(filters["word_min"]) > int(filters["word_max"]):
        raise ValueError("\u6700\u5c0f\u5b57\u6570\u4e0d\u80fd\u5927\u4e8e\u6700\u5927\u5b57\u6570")
    if filters.get("rank_min") and filters.get("rank_max") and int(filters["rank_min"]) > int(filters["rank_max"]):
        raise ValueError("\u6700\u5c0f\u6392\u540d\u4e0d\u80fd\u5927\u4e8e\u6700\u5927\u6392\u540d")
    for key in ("captured_from", "captured_to"):
        if filters.get(key):
            try: date.fromisoformat(str(filters[key]))
            except ValueError as exc: raise ValueError("\u91c7\u96c6\u65e5\u671f\u5fc5\u987b\u4e3a YYYY-MM-DD") from exc
    if granularity not in {"work", "rank_detail"}:
        raise ValueError("\u5bfc\u51fa\u7c92\u5ea6\u65e0\u6548")
    rank_fields = {"board_name", "board_type", "rank_category", "rank_scope", "rank_channel", "platform_category", "period_type", "period_code", "rank_position", "captured_at"}
    if granularity == "rank_detail" and not rank_fields.intersection(field_ids):
        raise ValueError("\u699c\u5355\u660e\u7ec6\u6a21\u5f0f\u81f3\u5c11\u9700\u8981\u9009\u62e9\u4e00\u4e2a\u699c\u5355\u5b57\u6bb5")
    db = _connect_export_readonly()
    try:
        standard_count = db.execute("SELECT COUNT(*) FROM content_features WHERE standard_concept IS NOT NULL AND TRIM(standard_concept)<>''").fetchone()[0]
        metric_count = db.execute("SELECT COUNT(*) FROM platform_metrics WHERE raw_value IS NOT NULL AND TRIM(raw_value)<>''").fetchone()[0]
    finally:
        db.close()
    if "standard_tags" in field_ids and not standard_count:
        raise ValueError("\u5f53\u524d\u6570\u636e\u5e93\u6ca1\u6709\u53ef\u5bfc\u51fa\u7684\u6807\u51c6\u5316\u6807\u7b7e")
    if "platform_metrics" in field_ids and not metric_count:
        raise ValueError("\u5f53\u524d\u6570\u636e\u5e93\u6ca1\u6709\u5e73\u53f0\u6307\u6807\u89c2\u6d4b\u503c")
    return [_EXPORT_BY_ID[field_id] for field_id in field_ids]


def custom_export_preview(filters: dict[str, Any] | None, field_ids: list[str], granularity: str = "work") -> dict[str, Any]:
    selected = _validate_export_request(filters, field_ids, granularity)
    works, rank_rows = _export_rows(filters)
    rank_ids = {"board_name", "board_type", "rank_category", "rank_scope", "rank_channel", "platform_category", "period_type", "period_code", "rank_position", "captured_at"}
    has_rank_fields = any(field["id"] in rank_ids for field in selected)
    rows: list[dict[str, Any]] = []
    if granularity == "rank_detail" and has_rank_fields:
        for work in works:
            ranks = work.get("_ranks", [])
            for rank in ranks:
                rows.append({field["id"]: _custom_export_record(work, field["id"], granularity, rank) for field in selected})
    else:
        for work in works:
            record: dict[str, Any] = {}
            for field in selected:
                if field["id"] in rank_ids:
                    # Parallel JSON arrays retain all history without multiplying the work row.
                    values = [_custom_export_record(work, field["id"], "rank_detail", rank) for rank in work.get("_ranks", [])]
                    record[field["id"]] = values or None
                else:
                    record[field["id"]] = _custom_export_record(work, field["id"], granularity)
            rows.append(record)
    null_counts = {field["id"]: sum(record.get(field["id"]) in (None, "", []) for record in rows) for field in selected}
    return {
        "unique_work_count": len(works), "row_count": len(rows), "granularity": granularity,
        "filters": filters or {}, "fields": selected, "null_counts": null_counts,
        "sample_rows": rows[:5], "rank_fields_selected": has_rank_fields,
    }


def custom_export_csv(filters: dict[str, Any] | None, field_ids: list[str], granularity: str = "work") -> tuple[bytes, str, dict[str, Any]]:
    preview = custom_export_preview(filters, field_ids, granularity)
    selected = preview["fields"]
    works, _ = _export_rows(filters)
    rank_ids = {"board_name", "board_type", "rank_category", "rank_scope", "rank_channel", "platform_category", "period_type", "period_code", "rank_position", "captured_at"}
    rows: list[dict[str, Any]] = []
    if granularity == "rank_detail" and preview["rank_fields_selected"]:
        for work in works:
            for rank in work.get("_ranks", []):
                rows.append({field["id"]: _custom_export_record(work, field["id"], granularity, rank) for field in selected})
    else:
        for work in works:
            record = {}
            for field in selected:
                if field["id"] in rank_ids:
                    values = [_custom_export_record(work, field["id"], "rank_detail", rank) for rank in work.get("_ranks", [])]
                    record[field["id"]] = values or None
                else:
                    record[field["id"]] = _custom_export_record(work, field["id"], granularity)
            rows.append(record)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=[field["label"] for field in selected], extrasaction="ignore")
    writer.writeheader()
    for record in rows:
        writer.writerow({field["label"]: json.dumps(record[field["id"]], ensure_ascii=False) if isinstance(record.get(field["id"]), (list, dict)) else record.get(field["id"]) for field in selected})
    channel = (filters or {}).get("channel", "female")
    filename = f"NovelScope_{channel}_dataset_{date.today().isoformat()}.csv"
    return output.getvalue().encode("utf-8-sig"), filename, preview

