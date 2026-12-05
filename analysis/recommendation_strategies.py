"""Pure ranking helpers for evidence based recommendation strategies."""
from __future__ import annotations



def rank_candidates(candidates: list[dict], strategy: str, sample_size: int, *, trend_deltas: dict[str, dict] | None = None) -> list[dict]:
    """Rank candidates with distinct, deterministic rules.

    Each candidate has ``features`` whose rows provide ``feature_key``,
    ``work_count`` and optionally ``supporting_work_ids``; candidates may also
    provide ``cooccurrence_count`` and ``coverage_rate``.
    """
    if strategy not in {"heat", "robust", "innovation", "explore"}:
        raise ValueError("invalid strategy")
    rows = [dict(c) for c in candidates]
    if strategy == "heat":
        return sorted(rows, key=lambda c: (
            -sum(int(f.get("work_count", 0)) for f in c["features"]),
            -float(c.get("coverage_rate", 0)), c.get("direction", "")))
    if strategy == "robust":
        return sorted(rows, key=lambda c: (
            -float(c.get("stability_rate", 0)),
            -int(c.get("stable_work_count", 0)), c.get("direction", "")))
    if strategy == "innovation":
        # Eligibility is evidence based, not gated by an arbitrary work-count
        # threshold. Callers should attach mature/new cohort comparison data.
        return sorted(rows, key=lambda c: (
            -float(c.get("new_book_rate", 0)) + float(c.get("mature_rate", 0)),
            -int(c.get("new_book_support", c.get("cooccurrence_count", 0))),
            c.get("direction", "")))
    deltas = trend_deltas or {}
    for row in rows:
        row["trend_score"] = sum(float(deltas.get(f.get("feature_key"), {}).get("coverage_rate_delta", 0)) for f in row["features"])
    return sorted(rows, key=lambda c: (-c["trend_score"], c.get("direction", "")))
