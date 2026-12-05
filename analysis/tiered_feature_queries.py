"""Read-only views over existing work-to-concept relations and tier taxonomy.

This module does not recognize, create, update, or delete feature relations. It
adds level-1/level-2 labels to existing rows by joining through concept IDs.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any


def list_tiered_feature_relations(db_path: str | Path, *, work_pk: int | None = None) -> list[dict[str, Any]]:
    """Return existing relations with tier names derived from foreign-key joins.

    No category names are duplicated in relation rows. The database is opened
    with SQLite mode=ro and query_only enabled.
    """
    path = Path(db_path).resolve()
    if not path.is_file():
        raise FileNotFoundError(path)
    db = sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    try:
        cols = {r[1] for r in db.execute("PRAGMA table_info(standard_feature_concepts)")}
        required = {"tier2_id"}
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not required.issubset(cols) or not {"standard_feature_tier1_categories", "standard_feature_tier2_categories"}.issubset(tables):
            raise RuntimeError("tiered taxonomy schema is unavailable")
        where = "WHERE r.work_pk=?" if work_pk is not None else ""
        params = (work_pk,) if work_pk is not None else ()
        query = f"""
            SELECT r.relation_id,r.work_pk,r.standard_concept_id,r.recognition_source,
                   r.matching_method,r.recognition_version,r.dictionary_version,
                   r.judgment_status,r.created_at,r.updated_at,
                   c.concept_name AS feature_name,c.dimension,c.subcategory,c.tier2_id,
                   t2.name AS tier2_name,t1.name AS tier1_name,
                   e.evidence_id,e.evidence_text,e.evidence_start,e.evidence_end,
                   e.source_description_hash,e.recognition_source AS evidence_source
            FROM standard_feature_relations r
            JOIN standard_feature_concepts c ON c.standard_concept_id=r.standard_concept_id
            JOIN standard_feature_tier2_categories t2 ON t2.tier2_id=c.tier2_id
            JOIN standard_feature_tier1_categories t1 ON t1.tier1_id=t2.tier1_id
            LEFT JOIN standard_feature_evidence e ON e.relation_id=r.relation_id
            {where}
            ORDER BY r.relation_id,e.evidence_id
        """
        return [dict(row) for row in db.execute(query, params)]
    finally:
        db.close()
