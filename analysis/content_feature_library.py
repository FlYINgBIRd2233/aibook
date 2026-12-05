"""Read-only retrieval and combination helpers for the 40-work feature MVP."""
from __future__ import annotations

import csv
import itertools
import json
import random
from collections import defaultdict
from pathlib import Path
from typing import Iterable


DIMENSIONS = {
    "protagonist", "relationship", "setting", "plot_pattern",
    "conflict", "emotional_appeal", "opening_hook",
}
CONTENT_DIMENSIONS = {"protagonist", "relationship", "plot_pattern", "conflict"}


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def _tag_list(value: str) -> list[str]:
    try:
        parsed = json.loads(value or "[]")
    except (TypeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return list(dict.fromkeys(str(item).strip() for item in parsed if str(item).strip()))


def retrieve_features(
    report_dir: str | Path,
    *,
    category: str | None = None,
    original_tags: Iterable[str] = (),
    dimensions: Iterable[str] | None = None,
    selected_features: Iterable[str] = (),
    review_statuses: Iterable[str] = ("approved",),
) -> dict:
    """Filter sample works by existing unified category/platform tags, then return evidence-backed features.

    Tag matching uses OR semantics. ``selected_features`` also uses OR semantics.
    The returned denominators always identify the 40-work MVP sample scope.
    """
    root = Path(report_dir)
    works = _read_csv(root / "sample_works.csv")
    relations = _read_csv(root / "work_feature_relations.csv")
    wanted_tags = set(str(tag).strip() for tag in original_tags if str(tag).strip())
    wanted_dims = set(dimensions) if dimensions is not None else set(DIMENSIONS)
    wanted_features = set(selected_features)
    wanted_statuses = set(review_statuses)
    filtered = []
    for work in works:
        if category and work.get("category_l1") != category:
            continue
        tags = set(_tag_list(work.get("original_tags", "")))
        if wanted_tags and not wanted_tags.intersection(tags):
            continue
        filtered.append(work)
    keys = {(w["platform"], str(w["work_id"])) for w in filtered}
    result = []
    seen = set()
    for row in relations:
        key = (row["platform"], str(row["work_id"]))
        if key not in keys or row["feature_dimension"] not in wanted_dims:
            continue
        if row["review_status"] not in wanted_statuses:
            continue
        if wanted_features and row["feature_id"] not in wanted_features and row["feature_name"] not in wanted_features:
            continue
        unique = (key, row["feature_id"])
        if unique not in seen:
            seen.add(unique)
            result.append(row)
    return {
        "sample_work_count": len(filtered),
        "sample_denominator": len(works),
        "sample_scope": "40部男频试验作品；不是全市场统计",
        "works": filtered,
        "features": result,
    }


def recommend_features(
    report_dir: str | Path,
    *,
    strategy: str,
    category: str | None = None,
    original_tags: Iterable[str] = (),
    dimensions: Iterable[str] | None = None,
    count: int = 2,
    seed: int = 0,
    review_statuses: Iterable[str] = ("approved",),
) -> list[dict]:
    """Return evidence-traceable feature combinations using distinct practical strategies.

    Strategies: ``heat`` (sort by work coverage), ``robust`` (maximize distinct
    work support and prefer combinations observed together), ``innovation``
    (prefer low-cooccurrence combinations whose individual features have
    independent sample support), and ``explore`` (seeded weighted sampling).
    Pending-only MVP records require
    explicitly passing ``review_statuses=("pending",)``.
    """
    if count < 1:
        return []
    retrieved = retrieve_features(
        report_dir,
        category=category,
        original_tags=original_tags,
        dimensions=dimensions,
        review_statuses=review_statuses,
    )
    supports: dict[str, set[tuple[str, str]]] = defaultdict(set)
    rows_by_id: dict[str, dict] = {}
    for row in retrieved["features"]:
        supports[row["feature_id"]].add((row["platform"], str(row["work_id"])))
        rows_by_id.setdefault(row["feature_id"], row)
    ids = sorted(supports)
    if not ids:
        return []
    combos = list(itertools.combinations(ids, min(count, len(ids))))
    frequency = {fid: len(supports[fid]) for fid in ids}
    cooc_rows = _read_csv(Path(report_dir) / "feature_cooccurrence.csv")
    cooc = {tuple(sorted((r["feature_id_a"], r["feature_id_b"]))): int(r["cooccurring_work_count"]) for r in cooc_rows}

    def score(combo: tuple[str, ...]) -> tuple:
        pair_support = [cooc.get(tuple(sorted(pair)), 0) for pair in itertools.combinations(combo, 2)]
        conflict_penalty = sum(
            1 for a, b in itertools.combinations(combo, 2)
            if rows_by_id[a].get("conflict_group") and rows_by_id[a].get("conflict_group") == rows_by_id[b].get("conflict_group")
            and rows_by_id[a].get("conflict_polarity") and rows_by_id[b].get("conflict_polarity")
            and rows_by_id[a]["conflict_polarity"] != rows_by_id[b]["conflict_polarity"]
        )
        if strategy == "heat":
            return (-sum(frequency[x] for x in combo), -sum(pair_support), combo)
        if strategy == "robust":
            return (-min(frequency[x] for x in combo), -sum(pair_support), conflict_penalty,
                    tuple(-frequency[x] for x in combo), combo)
        if strategy == "innovation":
            return (sum(pair_support), -min(frequency[x] for x in combo), conflict_penalty,
                    tuple(-frequency[x] for x in combo), combo)
        raise ValueError("strategy must be one of: heat, robust, innovation, explore")

    if strategy == "explore":
        rng = random.Random(seed)
        # Inverse frequency weights favor less common, but still evidence-backed, features.
        weights = [1.0 / max(frequency[x], 1) for x in ids]
        sampled = []
        remaining = list(ids)
        while remaining and len(sampled) < min(count, len(ids)):
            total = sum(1.0 / max(frequency[x], 1) for x in remaining)
            pick = rng.random() * total
            for fid in remaining:
                pick -= 1.0 / max(frequency[fid], 1)
                if pick <= 0:
                    sampled.append(fid)
                    remaining.remove(fid)
                    break
        combos = [tuple(sampled)]
    else:
        combos.sort(key=score)
    output = []
    for combo in combos[:1 if strategy == "explore" else min(10, len(combos))]:
        features = []
        for fid in combo:
            item = dict(rows_by_id[fid])
            item["supporting_work_count"] = frequency[fid]
            item["supporting_works"] = sorted(supports[fid])
            features.append(item)
        output.append({"strategy": strategy, "seed": seed if strategy == "explore" else None,
                       "features": features, "conflict_check": "仅检查已标注的明确互斥关系；当前 MVP 尚无审核过的冲突规则"})
    return output
