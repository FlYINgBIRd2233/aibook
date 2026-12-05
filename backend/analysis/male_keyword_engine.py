"""Conservative, local-only literal phrase matcher for reviewed male vocabularies."""
from __future__ import annotations

import re
from typing import Iterable


def literal_match(text: str, phrase: str, exclusions: Iterable[str] = ()) -> list[tuple[int, int, str]]:
    """Return exact occurrences unless an exclusion phrase occurs nearby (±40 chars)."""
    if not text or not phrase:
        return []
    results=[]
    for m in re.finditer(re.escape(phrase), text, flags=re.IGNORECASE):
        lo=max(0,m.start()-40); hi=min(len(text),m.end()+40)
        context=text[lo:hi]
        if any(x and re.search(re.escape(x),context,re.IGNORECASE) for x in exclusions):
            continue
        results.append((m.start(),m.end(),text[lo:hi]))
    return results


def applicable(entry: dict, category: str | None) -> bool:
    scope=(entry.get("applicable_category") or "通用").strip()
    if scope in ("通用","全部","未限定","男频","") or not category:
        return True
    scopes=[x.strip() for x in re.split(r"[；、，,|]",scope) if x.strip()]
    # Preserve an unrecognized source scope without guessing a mapping to unified L1.
    return category in scopes


def match_description(description: str, entries: list[dict], category: str | None) -> list[dict]:
    """Produce candidate observations, distinct from human-confirmed features."""
    output=[]
    for entry in entries:
        if not applicable(entry,category):
            continue
        phrases=[entry.get("standard_concept","")]
        phrases += [x.strip() for x in (entry.get("synonym_expressions") or "").split("；") if x.strip()]
        seen=set()
        for phrase in phrases:
            if not phrase or phrase in seen: continue
            seen.add(phrase)
            for start,end,context in literal_match(description,phrase,(entry.get("exclusion_rule") or "").split("；")):
                output.append({"concept_id":entry.get("concept_id"),"matched_phrase":phrase,"start":start,"end":end,
                    "context_evidence":context,"result_type":"词面候选（非人工确认）","human_status":"待人工审核"})
    return output
