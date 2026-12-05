"""Offline scorer for a manually reviewed CSV (no model calls)."""
from __future__ import annotations

import csv
from collections import Counter, defaultdict
from pathlib import Path

VALID = {"romance", "danmei", "baihe", "no_cp", "unknown"}


def evaluate(path: str | Path) -> dict:
    rows = list(csv.DictReader(Path(path).open(encoding="utf-8-sig", newline="")))
    rows = [r for r in rows if r.get("gold_relation_type") in VALID and r.get("predicted_relation_type") in VALID]
    correct = sum(r["gold_relation_type"] == r["predicted_relation_type"] for r in rows)
    per = {}
    for label in sorted(VALID):
        subset = [r for r in rows if r["gold_relation_type"] == label]
        per[label] = {"count": len(subset), "accuracy": sum(r["gold_relation_type"] == r["predicted_relation_type"] for r in subset) / len(subset) if subset else None}
    return {"total": len(rows), "accuracy": correct / len(rows) if rows else None,
            "by_gold_class": per,
            "unknown_gold_predicted_other": sum(r["gold_relation_type"] == "unknown" and r["predicted_relation_type"] != "unknown" for r in rows),
            "wrong_cases": [{k: r.get(k, "") for k in ("platform", "work_id", "gold_relation_type", "predicted_relation_type", "evidence", "reasoning")} for r in rows if r["gold_relation_type"] != r["predicted_relation_type"]]}


if __name__ == "__main__":
    import json, sys
    print(json.dumps(evaluate(sys.argv[1]), ensure_ascii=False, indent=2))
