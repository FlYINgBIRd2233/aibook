from __future__ import annotations

from fastapi import APIRouter, Query

from analysis import female_relation

router = APIRouter()


@router.get("/api/v1/classification/female-relation/results")
def female_relation_results(limit: int = Query(100, ge=1, le=1000), offset: int = Query(0, ge=0)):
    return {"items": female_relation.query_results(limit=limit, offset=offset)}


@router.get("/api/v1/classification/female-relation/summary")
def female_relation_summary(unknown_as_no_cp_display: bool = False):
    return female_relation.relation_summary(unknown_as_no_cp_display=unknown_as_no_cp_display)
