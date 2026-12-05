"""Read-only statistics for standard content features.

Runtime APIs read the formal standard-feature tables from SQLite in read-only
mode. The verified Task 3 CSV loader is reserved for offline export and
migration validation; it is never a runtime fallback. This module never
initializes or mutates a database.
"""
from __future__ import annotations

import csv
import itertools
import sqlite3
from collections import defaultdict
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from novelscope_paths import PROJECT_ROOT

from webapp.classification_data import DB_PATH

ROOT = PROJECT_ROOT
AUDIT_DIR = ROOT / "AUDIT_PHASE6"
DIMENSIONS = ("主角人设", "人物关系", "核心设定", "剧情模式", "核心冲突", "情绪卖点")
# Conservative, human-authored review candidates only; never merge concepts or
# suppress their raw co-occurrence. IDs remain the authority across dictionaries.
SEMANTIC_OVERLAP_REVIEW_PAIRS = {
    frozenset(("word_0129d39762dada", "word_224d810dd85c6c")): "主角的穿越/转生身份与故事的穿越/转生设定相近，保留原始统计，建议人工判断是否互补。",
}
router = APIRouter(prefix="/api/v1/analysis/standard-features", tags=["standard-feature-analysis"])


class StandardFeatureSchemaUnavailable(RuntimeError):
    """Raised when the formal database has not yet received the standard schema."""


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def load_csv_snapshot(directory: Path = AUDIT_DIR) -> dict[str, Any]:
    """Load the verified 200-work snapshot without touching the formal DB."""
    works_rows = _read_csv(directory / "FEATURE_RECOGNITION_200.csv")
    evidence_rows = _read_csv(directory / "FEATURE_EVIDENCE_200.csv")
    concepts_rows = _read_csv(directory / "FEATURE_STANDARD_DICTIONARY_FINAL.csv")
    works: dict[str, dict[str, str]] = {}
    for row in works_rows:
        pk = str(row["work_pk"])
        works[pk] = {
            "work_pk": pk,
            "channel": "男频",  # Task 3 explicitly sampled confirmed male-channel works.
            "genre": row.get("genre", ""),  # Unified first-level genre in Task 3 output.
            "title": row.get("title", ""),
            "platform": row.get("platform", ""),
            "judgment_status": "pending" if int(row.get("feature_count") or 0) else "none",
        }
    concepts = {
        str(row["standard_concept_id"]): {
            "standard_concept_id": str(row["standard_concept_id"]),
            "concept_name": row["standard_concept_name"],
            "dimension": row["dimension"],
            "source_dictionary": row["source_file"],
        }
        for row in concepts_rows
    }
    relations: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for row in evidence_rows:
        pk, concept_id = str(row["work_pk"]), str(row["standard_concept_id"])
        key = (pk, concept_id)
        if key in seen:
            continue
        seen.add(key)
        if pk not in works or concept_id not in concepts:
            raise ValueError(f"CSV relation refers to unknown work or concept: {key}")
        relations.append({
            "work_pk": pk,
            "standard_concept_id": concept_id,
            "judgment_status": row.get("judgment_status", "pending"),
            "auto_quality_status": row.get("auto_quality_status") or None,
            "auto_quality_reason": row.get("auto_quality_reason", ""),
        })
    return {"works": works, "concepts": concepts, "relations": relations, "source": "task3_verified_csv_snapshot"}


def load_sqlite_snapshot(path: Path, mode: str = "trial") -> dict[str, Any]:
    """Read an existing standard-feature schema through SQLite mode=ro."""
    resolved = Path(path).resolve()
    if not resolved.exists():
        raise FileNotFoundError(resolved)
    uri = f"{resolved.as_uri()}?mode=ro"
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        required = {"standard_feature_concepts", "standard_feature_relations", "standard_feature_import_batches",
                    "standard_feature_batch_works", "works"}
        if not required.issubset(tables):
            raise StandardFeatureSchemaUnavailable("standard feature tables have not been migrated")
        work_cols = {r[1] for r in db.execute("PRAGMA table_info(works)")}
        genre_col = next((x for x in ("unified_genre", "genre", "primary_genre") if x in work_cols), None)
        channel_col = next((x for x in ("channel", "channel_name") if x in work_cols), None)
        if channel_col:
            channel_expr = f"w.{channel_col}"
        elif "gender" in work_cols:
            channel_expr = "CASE WHEN w.gender IN ('男频','male') THEN '男频' WHEN w.gender IN ('女频','female') THEN '女频' ELSE '' END"
        else:
            raise ValueError("works table must expose channel or gender for standard analytics")
        if genre_col:
            query = f"""SELECT w.work_pk,COALESCE(w.{genre_col},'') genre,{channel_expr} channel,w.title,w.platform
                FROM works w JOIN (SELECT DISTINCT bw.work_pk FROM standard_feature_batch_works bw
                  JOIN standard_feature_import_batches ib USING(batch_id) WHERE ib.status='complete') cohort
                  ON cohort.work_pk=w.work_pk"""
        elif "appearances" in tables:
            # Production stores confirmed unified L1 classification on the latest
            # appearance. Never substitute works.original_category here.
            query = f"""
                WITH latest_category AS (
                  SELECT a.platform,json_extract(a.normalized_json,'$.work_id') work_id,
                         json_extract(a.classification_json,'$.unified_category_l1') genre,
                         json_extract(a.classification_json,'$.classification_status') status,
                         ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
                  FROM appearances a
                )
                SELECT w.work_pk,COALESCE(c.genre,'') genre,{channel_expr} channel,w.title,w.platform
                FROM works w JOIN (SELECT DISTINCT bw.work_pk FROM standard_feature_batch_works bw
                  JOIN standard_feature_import_batches ib USING(batch_id) WHERE ib.status='complete') cohort
                  ON cohort.work_pk=w.work_pk
                LEFT JOIN latest_category c
                  ON c.platform=w.platform AND c.work_id=w.platform_work_id AND c.rn=1
                  AND c.status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配')
            """
        else:
            query = f"""SELECT w.work_pk,'' genre,{channel_expr} channel,w.title,w.platform
                FROM works w JOIN (SELECT DISTINCT bw.work_pk FROM standard_feature_batch_works bw
                  JOIN standard_feature_import_batches ib USING(batch_id) WHERE ib.status='complete') cohort
                  ON cohort.work_pk=w.work_pk"""
        works = {
            str(row["work_pk"]): {"work_pk": str(row["work_pk"]), "genre": row["genre"] or "", "channel": row["channel"] or "", "title": row["title"] or "", "platform": row["platform"] or ""}
            for row in db.execute(query)
        }
        concepts = {
            str(row["standard_concept_id"]): {"standard_concept_id": str(row["standard_concept_id"]), "concept_name": row["concept_name"], "dimension": row["dimension"], "source_dictionary": row["source_dictionary"]}
            for row in db.execute("SELECT standard_concept_id,concept_name,dimension,source_dictionary FROM standard_feature_concepts")
        }
        relation_cols = {r[1] for r in db.execute("PRAGMA table_info(standard_feature_relations)")}
        auto_status_expr = "auto_quality_status" if "auto_quality_status" in relation_cols else "NULL AS auto_quality_status"
        auto_reason_expr = "auto_quality_reason" if "auto_quality_reason" in relation_cols else "'' AS auto_quality_reason"
        relations = [dict(row) for row in db.execute(
            f"SELECT work_pk,standard_concept_id,judgment_status,{auto_status_expr},{auto_reason_expr} FROM standard_feature_relations WHERE work_pk IN (SELECT DISTINCT bw.work_pk FROM standard_feature_batch_works bw JOIN standard_feature_import_batches ib USING(batch_id) WHERE ib.status='complete')",
        )]
        return {"works": works, "concepts": concepts, "relations": relations, "source": "standard_feature_sqlite"}
    finally:
        db.close()


def _scope(snapshot: dict[str, Any], *, channel: str = "all", genre: str | None = None, mode: str = "trial") -> dict[str, Any]:
    if mode not in {"formal", "trial"}:
        raise ValueError("mode must be formal or trial")
    works = {pk: w for pk, w in snapshot["works"].items() if channel == "all" or w["channel"] == channel}
    if genre:
        works = {pk: w for pk, w in works.items() if w["genre"] == genre}
    concepts = snapshot["concepts"]
    relation_map: dict[tuple[str, str], dict[str, Any]] = {}
    excluded_quality_status_counts: dict[str, int] = defaultdict(int)
    for relation in snapshot["relations"]:
        work_pk = str(relation["work_pk"])
        concept_id = str(relation["standard_concept_id"])
        judgment = relation.get("judgment_status")
        auto_status = relation.get("auto_quality_status")
        if work_pk not in works or judgment == "rejected" or auto_status == "rejected":
            if auto_status == "rejected": excluded_quality_status_counts["rejected"] += 1
            if judgment == "rejected": excluded_quality_status_counts["human_rejected"] += 1
            continue
        if auto_status == "auto_accepted":
            pass
        elif auto_status == "auto_uncertain":
            if mode != "trial":
                excluded_quality_status_counts["auto_uncertain"] += 1
                continue
        elif auto_status is None:
            # Legacy rows retain their previous mode-dependent judgment policy.
            if judgment not in ({"approved"} if mode == "formal" else {"approved", "pending"}):
                continue
        else:
            excluded_quality_status_counts[str(auto_status)] += 1
            continue
        key = (work_pk, concept_id)
        previous = relation_map.get(key)
        priority = {"auto_accepted": 3, "auto_uncertain": 2, None: 1}
        if previous is None or priority.get(auto_status, 0) > priority.get(previous.get("auto_quality_status"), 0) or judgment == "approved":
            relation_map[key] = {**relation, "work_pk": work_pk, "standard_concept_id": concept_id,
                                 "quality_label": auto_status or f"legacy_{judgment}"}
    relations = list(relation_map.values())
    by_work: dict[str, set[str]] = defaultdict(set)
    by_concept: dict[str, set[str]] = defaultdict(set)
    quality_by_work_concept: dict[tuple[str, str], str] = {}
    for relation in relations:
        pk, cid = relation["work_pk"], relation["standard_concept_id"]
        if cid not in concepts:
            continue
        by_work[pk].add(cid)
        by_concept[cid].add(pk)
        quality_by_work_concept[(pk,cid)] = relation.get("quality_label", "legacy_pending")
    featured = {pk for pk, ids in by_work.items() if ids}
    quality_counts=defaultdict(int)
    for relation in relations: quality_counts[relation.get("quality_label","legacy_pending")]+=1
    return {"works": works, "concepts": concepts, "relations": relations, "by_work": by_work, "by_concept": by_concept,
            "quality_by_work_concept": quality_by_work_concept,"quality_status_counts":dict(quality_counts),
            "excluded_quality_status_counts":dict(excluded_quality_status_counts),
            "sample_denominator": len(works), "featured_denominator": len(featured), "featured_work_pks": featured,
            "mode": mode, "channel": channel, "genre": genre, "source": snapshot["source"]}


def _rate(count: int, denominator: int) -> float | None:
    return round(count / denominator, 6) if denominator else None


def _quality_counts(scope: dict[str, Any], concept_ids: set[str], work_pks: set[str] | None = None) -> dict[str, int]:
    counts: dict[str, int] = defaultdict(int)
    for (pk, cid), quality in scope.get("quality_by_work_concept", {}).items():
        if cid in concept_ids and (work_pks is None or pk in work_pks):
            counts[quality] += 1
    return dict(counts)


def overview(snapshot: dict[str, Any], *, channel: str = "all", genre: str | None = None, mode: str = "trial") -> dict[str, Any]:
    scope = _scope(snapshot, channel=channel, genre=genre, mode=mode)
    return {"source": scope["source"], "mode": mode, "channel": channel, "genre": genre,
            "sample_work_count": scope["sample_denominator"], "feature_bearing_work_count": scope["featured_denominator"],
            "feature_relation_count": len(scope["relations"]), "standard_concept_count": len(scope["concepts"]),
            "dimensions": list(DIMENSIONS), "auto_quality_status_counts": scope["quality_status_counts"],
            "excluded_auto_quality_status_counts": scope["excluded_quality_status_counts"],
            "quality_policy": "formal includes auto_accepted and legacy NULL rows approved; trial also includes auto_uncertain and legacy NULL rows pending; auto/human rejected excluded; auto status is not human approval"}


def feature_ranking(snapshot: dict[str, Any], *, channel: str = "all", genre: str | None = None,
                    mode: str = "trial", dimension: str | None = None, limit: int | None = 20) -> list[dict[str, Any]]:
    scope = _scope(snapshot, channel=channel, genre=genre, mode=mode)
    if dimension and dimension not in DIMENSIONS:
        raise ValueError(f"unsupported dimension: {dimension}")
    rows = []
    for cid, concept in scope["concepts"].items():
        if dimension and concept["dimension"] != dimension:
            continue
        count = len(scope["by_concept"].get(cid, set()))
        quality_counts=_quality_counts(scope,{cid})
        rows.append({"standard_concept_id": cid, "standard_concept": concept["concept_name"], "dimension": concept["dimension"],
                     "source_dictionary": concept["source_dictionary"], "covered_work_count": count,
                     "sample_work_denominator": scope["sample_denominator"], "sample_coverage_rate": _rate(count, scope["sample_denominator"]),
                     "feature_bearing_work_denominator": scope["featured_denominator"],
                     "feature_bearing_coverage_rate": _rate(count, scope["featured_denominator"]),
                     "auto_quality_status_counts": quality_counts,"mode": mode})
    rows.sort(key=lambda x: (-x["covered_work_count"], x["dimension"], x["standard_concept_id"]))
    return rows if limit is None else rows[:limit]


def feature_combinations(snapshot: dict[str, Any], *, channel: str = "all", genre: str | None = None, mode: str = "trial",
                         dimensions: set[str] | None = None, size: int = 2, min_work_count: int = 3,
                         limit: int | None = 20) -> list[dict[str, Any]]:
    if size not in {2, 3}:
        raise ValueError("size must be 2 or 3")
    if min_work_count < 1:
        raise ValueError("min_work_count must be positive")
    if dimensions and not dimensions.issubset(DIMENSIONS):
        raise ValueError("unsupported dimension in filter")
    scope = _scope(snapshot, channel=channel, genre=genre, mode=mode)
    chosen = {cid for cid, c in scope["concepts"].items() if not dimensions or c["dimension"] in dimensions}
    supports: dict[tuple[str, ...], set[str]] = defaultdict(set)
    for pk, concept_ids in scope["by_work"].items():
        eligible = sorted(concept_ids & chosen)
        for combo in itertools.combinations(eligible, size):
            supports[combo].add(pk)
    rows = []
    for combo, work_pks in supports.items():
        count = len(work_pks)
        if count < min_work_count:
            continue
        member_supports = [scope["by_concept"].get(cid, set()) for cid in combo]
        union = set().union(*member_supports)
        min_member_count = min(map(len, member_supports))
        members = [scope["concepts"][cid] for cid in combo]
        overlap_notes = [note for pair, note in SEMANTIC_OVERLAP_REVIEW_PAIRS.items() if pair.issubset(combo)]
        row = {"combination_size": size, "standard_concept_ids": "|".join(combo),
               "standard_concepts": " + ".join(m["concept_name"] for m in members),
               "dimensions": "|".join(m["dimension"] for m in members),
               "covered_work_count": count, "sample_work_denominator": scope["sample_denominator"],
               "sample_coverage_rate": _rate(count, scope["sample_denominator"]),
               "feature_bearing_work_denominator": scope["featured_denominator"],
               "feature_bearing_coverage_rate": _rate(count, scope["featured_denominator"]),
               "member_support_counts": "|".join(str(len(x)) for x in member_supports),
               "jaccard_similarity": _rate(count, len(union)),
               "conditional_cooccurrence_ratio": _rate(count, min_member_count), "mode": mode,
               "semantic_similarity_review": "review_candidate" if overlap_notes else "none",
               "semantic_similarity_note": " | ".join(overlap_notes)}
        combo_auto_accepted=combo_auto_uncertain=combo_legacy=0
        for pk in work_pks:
            qs=[scope["quality_by_work_concept"].get((pk,cid),"") for cid in combo]
            if qs and all(q=="auto_accepted" for q in qs): combo_auto_accepted+=1
            elif "auto_uncertain" in qs: combo_auto_uncertain+=1
            elif qs and all(q.startswith("legacy_") for q in qs): combo_legacy+=1
        row["auto_accepted_work_count"]=combo_auto_accepted
        row["auto_uncertain_work_count"]=combo_auto_uncertain
        row["legacy_work_count"]=combo_legacy
        row["auto_quality_status_counts"]=_quality_counts(scope,set(combo),set(work_pks))
        if size == 2:
            row["conditional_b_given_a"] = _rate(count, len(member_supports[0]))
            row["conditional_a_given_b"] = _rate(count, len(member_supports[1]))
        else:
            row["conditional_both_given_a"] = _rate(count, len(member_supports[0]))
            row["conditional_both_given_b"] = _rate(count, len(member_supports[1]))
            row["conditional_both_given_c"] = _rate(count, len(member_supports[2]))
        rows.append(row)
    rows.sort(key=lambda x: (-x["covered_work_count"], -(x["jaccard_similarity"] or 0), x["standard_concept_ids"]))
    return rows if limit is None else rows[:limit]


def genre_comparison(snapshot: dict[str, Any], *, channel: str = "男频", mode: str = "trial", min_genre_work_count: int = 5,
                     dimension: str | None = None, genres: set[str] | None = None) -> list[dict[str, Any]]:
    if dimension and dimension not in DIMENSIONS:
        raise ValueError(f"unsupported dimension: {dimension}")
    base = _scope(snapshot, channel=channel, mode=mode)
    genre_names = sorted({w["genre"] for w in base["works"].values() if w["genre"]} & genres if genres else {w["genre"] for w in base["works"].values() if w["genre"]})
    rows: list[dict[str, Any]] = []
    for genre_name in genre_names:
        scope = _scope(snapshot, channel=channel, genre=genre_name, mode=mode)
        low = scope["sample_denominator"] < min_genre_work_count
        for cid, concept in scope["concepts"].items():
            if dimension and concept["dimension"] != dimension:
                continue
            count = len(scope["by_concept"].get(cid, set()))
            rows.append({"genre": genre_name, "standard_concept_id": cid, "standard_concept": concept["concept_name"],
                         "dimension": concept["dimension"], "source_dictionary": concept["source_dictionary"],
                         "genre_work_count": scope["sample_denominator"], "min_recommended_work_count": min_genre_work_count,
                         "low_sample": low, "covered_work_count": count,
                         "within_genre_coverage_rate": _rate(count, scope["sample_denominator"]),
                         "feature_bearing_work_count": scope["featured_denominator"],
                         "within_feature_bearing_coverage_rate": _rate(count, scope["featured_denominator"]),
                         "auto_quality_status_counts":_quality_counts(scope,{cid}),
                         "mode": mode})
    rows.sort(key=lambda x: (x["genre"], -x["covered_work_count"], x["dimension"], x["standard_concept_id"]))
    return rows


def dimension_statistics(snapshot: dict[str, Any], *, channel: str = "all", genre: str | None = None, mode: str = "trial") -> list[dict[str, Any]]:
    scope = _scope(snapshot, channel=channel, genre=genre, mode=mode)
    rows = []
    for dim in DIMENSIONS:
        ids = {cid for cid, c in scope["concepts"].items() if c["dimension"] == dim}
        work_counts = {pk: len(features & ids) for pk, features in scope["by_work"].items()}
        covered = sum(1 for value in work_counts.values() if value)
        relation_count = sum(work_counts.values())
        qcounts=_quality_counts(scope,ids)
        qcovered={q:sum(1 for pk in scope["by_work"] if any(scope["quality_by_work_concept"].get((pk,cid))==q for cid in ids))
                  for q in ("auto_accepted","auto_uncertain","legacy_approved","legacy_pending")}
        rows.append({"dimension": dim, "standard_concept_count": len(ids), "observed_concept_count": sum(1 for cid in ids if scope["by_concept"].get(cid)),
                     "covered_work_count": covered, "sample_work_denominator": scope["sample_denominator"],
                     "sample_coverage_rate": _rate(covered, scope["sample_denominator"]),
                     "feature_bearing_work_denominator": scope["featured_denominator"],
                     "feature_bearing_coverage_rate": _rate(covered, scope["featured_denominator"]),
                     "relation_count": relation_count,
                     "average_features_per_sample_work": round(relation_count / scope["sample_denominator"], 6) if scope["sample_denominator"] else None,
                     "average_features_per_feature_bearing_work": round(relation_count / scope["featured_denominator"], 6) if scope["featured_denominator"] else None,
                     "auto_quality_status_counts":qcounts,"quality_covered_work_counts":qcovered,"mode": mode})
    return rows


def _snapshot(mode: str) -> dict[str, Any]:
    # Runtime APIs only read the configured database. CSV snapshots remain for
    # migration/export validation and are never a runtime fallback.
    try:
        return load_sqlite_snapshot(Path(DB_PATH), mode=mode)
    except StandardFeatureSchemaUnavailable:
        return {"works": {}, "concepts": {}, "relations": [], "source": "standard_feature_schema_not_migrated"}


def _validate_common(channel: str, mode: str) -> None:
    if channel not in {"all", "男频", "女频"}:
        raise HTTPException(status_code=422, detail="channel must be all, 男频 or 女频")
    if mode not in {"formal", "trial"}:
        raise HTTPException(status_code=422, detail="mode must be formal or trial")


@router.get("/overview")
def api_overview(channel: str = "all", genre: str | None = None, mode: str = "formal"):
    _validate_common(channel, mode)
    return overview(_snapshot(mode), channel=channel, genre=genre, mode=mode)


@router.get("/ranking")
def api_ranking(channel: str = "all", genre: str | None = None, mode: str = "formal", dimension: str | None = None,
                limit: str = "20"):
    _validate_common(channel, mode)
    if limit not in {"10", "20", "all"}:
        raise HTTPException(status_code=422, detail="limit must be 10, 20 or all")
    try:
        return {"meta": overview(_snapshot(mode), channel=channel, genre=genre, mode=mode),
                "items": feature_ranking(_snapshot(mode), channel=channel, genre=genre, mode=mode,
                                         dimension=dimension, limit=None if limit == "all" else int(limit))}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/combinations")
def api_combinations(channel: str = "all", genre: str | None = None, mode: str = "formal", dimension: list[str] | None = Query(default=None),
                     size: int = 2, min_work_count: int = 3, limit: int = 20):
    _validate_common(channel, mode)
    if limit < 1 or limit > 1000:
        raise HTTPException(status_code=422, detail="limit must be between 1 and 1000")
    try:
        snap = _snapshot(mode)
        return {"meta": overview(snap, channel=channel, genre=genre, mode=mode),
                "items": feature_combinations(snap, channel=channel, genre=genre, mode=mode,
                    dimensions=set(dimension) if dimension else None, size=size, min_work_count=min_work_count, limit=limit)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/genre-comparison")
def api_genre_comparison(channel: str = "男频", mode: str = "formal", min_genre_work_count: int = 5, dimension: str | None = None,
                        genre: list[str] | None = Query(default=None)):
    _validate_common(channel, mode)
    if channel != "男频":
        raise HTTPException(status_code=422, detail="this sample comparison is limited to male-channel works")
    try:
        return {"meta": overview(_snapshot(mode), channel=channel, mode=mode),
                "items": genre_comparison(_snapshot(mode), channel=channel, mode=mode,
                                          min_genre_work_count=min_genre_work_count, dimension=dimension,
                                          genres=set(genre) if genre else None)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/dimensions")
def api_dimensions(channel: str = "all", genre: str | None = None, mode: str = "formal"):
    _validate_common(channel, mode)
    snap = _snapshot(mode)
    return {"meta": overview(snap, channel=channel, genre=genre, mode=mode),
            "items": dimension_statistics(snap, channel=channel, genre=genre, mode=mode)}
