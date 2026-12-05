from fastapi import APIRouter, HTTPException, Query

from webapp import cleanup
from webapp import classification_data
from webapp.api.cleanup_schemas import CleanupExecuteRequest, CleanupPreviewRequest

router = APIRouter()


@router.get("/api/v1/cleanup/overview")
def cleanup_overview():
    return cleanup.overview()


@router.get("/api/v1/cleanup/batches")
def cleanup_batches():
    return {"items": cleanup.overview()["batches"]}


@router.get("/api/v1/cleanup/works")
def cleanup_find_works(q: str = Query(..., min_length=1, max_length=200), platform: str | None = None):
    try:
        return {"items": cleanup.find_works(q, platform)}
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/v1/cleanup/preview")
def cleanup_preview(body: CleanupPreviewRequest):
    try:
        return cleanup.preview(body.scope)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/api/v1/cleanup/execute")
def cleanup_execute(body: CleanupExecuteRequest):
    try:
        return cleanup.execute(body.preview_token, body.confirmed)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/api/v1/cleanup/boards")
def cleanup_board_options(platform: str | None = None):
    db=classification_data._connect_export_readonly()
    try:
        clauses=[]; values=[]
        if platform:
            clauses.append("w.platform=?"); values.append(platform)
        where=("WHERE "+" AND ".join(clauses)) if clauses else ""
        items=[dict(r) for r in db.execute(f"SELECT w.platform,r.board_name,r.board_type,r.board_period,COUNT(*) rank_count FROM rank_appearances r JOIN works w USING(work_pk) {where} GROUP BY w.platform,r.board_name,r.board_type,r.board_period ORDER BY w.platform,r.board_name,r.board_type,r.board_period",values)]
        for item in items:
            item["board_type"] = classification_data.canonical_rank_category(item.get("board_type")) or item.get("board_type")
        return {"items":items}
    finally: db.close()
