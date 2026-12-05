"""Lightweight, local checks for generated prose; never a quality or plagiarism verdict."""
from __future__ import annotations

import re
from typing import Any, Iterable


def _compact(text: str) -> str:
    return "".join(ch.lower() for ch in text if ch.isalnum() or "\u3400" <= ch <= "\u9fff")


def _shingles(text: str, width: int = 5) -> set[str]:
    compact = _compact(text)
    if len(compact) < width:
        return {compact} if compact else set()
    return {compact[i:i + width] for i in range(len(compact) - width + 1)}


def evaluate_generated_text(text: str, brief: dict[str, Any], reference_texts: Iterable[str] = ()) -> dict[str, Any]:
    """Return transparent heuristics. Literal misses and overlap are review prompts only."""
    target = int(brief.get("target_length", 0) or 0)
    char_count = sum(not ch.isspace() for ch in text)
    features = brief.get("features") or brief.get("selected_feature_context") or []
    selections = brief.get("final_selection", {}).get("selected_features", [])
    selected = features if features else selections
    literal = []
    for item in selected:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("tier3_feature") or "").strip()
        alternatives = [part.strip() for part in re.split(r"[/??,?;]", name) if len(part.strip()) >= 2]
        literal.append({"feature": name, "found": bool(name and name in text) or any(part in text for part in alternatives)})
    selected_names = [item["feature"] for item in literal if item["feature"]]
    max_names_in_sentence = max((sum(name in sentence for name in selected_names) for sentence in re.split(r"[???!?\n]", text)), default=0)
    tier_counts: dict[str, int] = {}
    for item in selected:
        if isinstance(item, dict) and item.get("tier2_id"):
            key = str(item["tier2_id"])
            tier_counts[key] = tier_counts.get(key, 0) + 1
    refs = [str(value)[:12000] for value in reference_texts if isinstance(value, str) and value.strip()][:12]
    generated_shingles = _shingles(text)
    max_overlap = 0.0
    for reference in refs:
        shingles = _shingles(reference)
        if shingles:
            max_overlap = max(max_overlap, len(generated_shingles & shingles) / max(1, len(generated_shingles)))
    return {
        "strategy_present": brief.get("strategy") in {"heat", "robust", "innovation", "explore"},
        "length": {"actual_non_whitespace": char_count, "target": target,
                   "within_target_band": not target or int(target * .60) <= char_count <= int(target * 1.20)},
        "feature_literal_checks": literal,
        "feature_literal_coverage": round(sum(x["found"] for x in literal) / max(1, len(literal)), 3) if literal else None,
        "same_tier2_multi_selection": [key for key, count in tier_counts.items() if count > 1],
        "possible_mechanical_stacking": max_names_in_sentence >= 3,
        "reference_overlap": {"method": "character 5-gram overlap divided by generated-text shingles",
                              "max_overlap": round(max_overlap, 4), "reference_count": len(refs),
                              "flagged_for_manual_review": max_overlap >= 0.25,
                              "scope_note": "Small selected-feature source sample only; not a corpus-wide similarity or plagiarism check."},
        "manual_reading_recommended": True,
        "limitations": ["Feature checks are literal-string heuristics; a concept may be expressed implicitly.",
                        "No authoritative incompatibility annotations exist for the taxonomy.",
                        "Reference overlap checks only the selected-feature source descriptions supplied to this request."],
    }
