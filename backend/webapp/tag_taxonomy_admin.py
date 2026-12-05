"""Admin API for the additive, review-gated standard tag taxonomy."""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import unicodedata
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

from analysis.hierarchical_feature_recognition import _author_tag_metadata
from webapp.classification_data import DB_PATH

router = APIRouter(prefix="/api/v1/admin/tag-taxonomy", tags=["tag-taxonomy-admin"])
ALLOWED_STATUS = {"pending", "approved", "rejected"}
SOURCE_TYPES = {"author_self_tag", "platform_original_tag", "ai_proposed_tag", "human"}


def _db():
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _review_action(old_status: str, new_status: str) -> str:
    if new_status == "pending": return "review_undone"
    if old_status == "pending" and new_status == "approved": return "approved"
    if old_status == "pending" and new_status == "rejected": return "rejected"
    if new_status == "approved": return "reapproved"
    return "rejected"


def _audit(db, kind, ident, action, old=None, new=None):
    db.execute("""INSERT INTO standard_feature_tag_audit_log
        (target_type,target_id,action,old_value,new_value,reviewer,created_at)
        VALUES(?,?,?,?,?,?,?)""", (kind, str(ident), action, json.dumps(old or {}, ensure_ascii=False),
        json.dumps(new or {}, ensure_ascii=False), "admin", _now()))


class CategoryInput(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    tier1_id: str | None = None
    tier2_id: str | None = None
    applicability_genres: list[str] = Field(default_factory=list, max_length=50)


class ReviewInput(BaseModel):
    status: str


class CandidateInput(BaseModel):
    level: str
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=1000)
    tier1_id: str | None = None
    tier2_id: str | None = None
    applicability_genres: list[str] = Field(default_factory=list, max_length=50)
    proposed_source: str = "human"
    evidence_text: str = Field(default="", max_length=2000)


class SourceTagInput(BaseModel):
    source_type: str
    work_pk: int
    raw_tag: str = Field(min_length=1, max_length=2000)
    ordinal: int = Field(default=0, ge=0)
    source_field: str = Field(default="", max_length=120)
    evidence_start: int | None = Field(default=None, ge=0)
    evidence_end: int | None = Field(default=None, ge=0)


class SourceTagBatch(BaseModel):
    items: list[SourceTagInput] = Field(min_length=1, max_length=5000)


class SourceTagMapping(BaseModel):
    tier2_id: str | None = None
    standard_concept_id: str | None = None


class SourceTagReview(BaseModel):
    status: str
    review_note: str = Field(default="", max_length=1000)


class SourceTagEdit(BaseModel):
    normalized_text: str = Field(min_length=1, max_length=2000)
    review_description: str = Field(default="", max_length=1000)


class AuthorOperationReview(BaseModel):
    status: str
    review_note: str = Field(default="", max_length=1000)

class AuthorOperationEdit(BaseModel):
    normalized_text: str = Field(min_length=1, max_length=2000)
    review_description: str = Field(default="", max_length=1000)

class AuthorOperationBulkReview(BaseModel):
    candidate_ids: list[int] = Field(min_length=1, max_length=5000)
    status: str
    review_note: str = Field(default="", max_length=1000)


class SourceTagBulkReview(BaseModel):
    source_tag_ids: list[int] = Field(min_length=1, max_length=5000)
    status: str
    review_note: str = Field(default="", max_length=1000)


class AuthorTagGroupReview(BaseModel):
    normalized_name: str = Field(min_length=1, max_length=2000)
    gender: str
    status: str
    tier2_id: str | None = None
    review_note: str = Field(default="", max_length=1000)


class AuthorTagGroupEdit(BaseModel):
    normalized_name: str = Field(min_length=1, max_length=2000)
    gender: str
    new_name: str = Field(min_length=1, max_length=2000)
    review_description: str = Field(default="", max_length=1000)


class SourceTagGroupMapping(BaseModel):
    tier2_id: str | None = None
    standard_concept_id: str | None = None


class AuthorTagExtractionBatch(BaseModel):
    work_pks: list[int] = Field(min_length=1, max_length=5000)


class WorkTagRelations(BaseModel):
    standard_concept_ids: list[str] = Field(min_length=1, max_length=100)


class RelationReview(BaseModel):
    status: str


@router.get("")
def taxonomy(*, search: str = "", tier1_id: str = "", tier2_id: str = "", level: str = "", status: str = "", source_type: str = ""):
    if level and level not in {"tier1","tier2","tier3"}:raise HTTPException(422,"标签级别无效。")
    if source_type and source_type not in SOURCE_TYPES:raise HTTPException(422,"标签来源无效。")
    db = _db()
    try:
        tier1 = [dict(r) for r in db.execute("SELECT * FROM standard_feature_tier1_categories ORDER BY name")]
        tier2 = [dict(r) for r in db.execute("SELECT t.*,t1.name tier1_name,(SELECT COUNT(*) FROM standard_feature_concepts c WHERE c.tier2_id=t.tier2_id) tier3_count FROM standard_feature_tier2_categories t JOIN standard_feature_tier1_categories t1 USING(tier1_id) ORDER BY t1.name,t.name")]
        concepts = [dict(r) for r in db.execute("""SELECT c.standard_concept_id,c.concept_name name,c.dimension,c.subcategory,c.tier2_id,
            t2.name tier2_name,t1.tier1_id,t1.name tier1_name,c.description,c.applicability_genres,c.review_status,c.source_type,
            (SELECT COUNT(DISTINCT r.work_pk) FROM standard_feature_relations r WHERE r.standard_concept_id=c.standard_concept_id) work_count
            FROM standard_feature_concepts c LEFT JOIN standard_feature_tier2_categories t2 USING(tier2_id)
            LEFT JOIN standard_feature_tier1_categories t1 USING(tier1_id) ORDER BY t1.name,t2.name,c.concept_name""")]
        candidates = [dict(r) for r in db.execute("SELECT * FROM standard_feature_tag_candidates ORDER BY created_at DESC")]
        term = search.strip().casefold()
        if term:
            tier1 = [x for x in tier1 if term in (x['name']+' '+x.get('description','')).casefold()]
            tier2 = [x for x in tier2 if term in (x['name']+' '+x['description']).casefold()]
            concepts = [x for x in concepts if term in (x['name']+' '+x['description']+' '+x['standard_concept_id']).casefold()]
            candidates = [x for x in candidates if term in (x['name']+' '+x['description']).casefold()]
        if tier1_id:
            tier2 = [x for x in tier2 if x['tier1_id']==tier1_id]
            concepts = [x for x in concepts if x['tier1_id']==tier1_id]
            candidates = [x for x in candidates if x['tier1_id']==tier1_id or (x['tier2_id'] and any(y['tier2_id']==x['tier2_id'] and y['tier1_id']==tier1_id for y in tier2))]
        if tier2_id:
            concepts = [x for x in concepts if x['tier2_id']==tier2_id]
            candidates = [x for x in candidates if x['tier2_id']==tier2_id]
        if level == "tier1":
            tier2=[];concepts=[];candidates=[]
        elif level == "tier2":
            concepts=[];candidates=[x for x in candidates if x['level']=='tier2']
        elif level == "tier3":
            candidates=[x for x in candidates if x['level']=='tier3']
        if source_type:
            candidates=[x for x in candidates if x['proposed_source']==source_type]
        if status:
            tier1 = [x for x in tier1 if x['review_status']==status]
            tier2 = [x for x in tier2 if x['review_status']==status]
            concepts = [x for x in concepts if x['review_status']==status]
            candidates = [x for x in candidates if x['status']==status]
        counts = {
            "tier1_count": len(tier1), "tier2_count": len(tier2), "tier3_count": len(concepts),
            "pending_count": sum(x['review_status']=='pending' for x in tier2+concepts)+sum(x['status']=='pending' for x in candidates),
            "published_count": sum(x['review_status']=='approved' for x in tier2+concepts),
            "concept_count": db.execute("SELECT COUNT(*) FROM standard_feature_concepts").fetchone()[0],
            "relation_count": db.execute("SELECT COUNT(*) FROM standard_feature_relations").fetchone()[0],
        }
        source_counts = {r['source_type']: r['n'] for r in db.execute("SELECT source_type,COUNT(*) n FROM standard_feature_source_tags GROUP BY source_type")}
        return {"dimensions": tier1, "categories": tier2, "tags": concepts, "candidates": candidates, "counts": counts, "source_counts": source_counts}
    finally:
        db.close()


@router.post("/categories")
def create_category(body: CategoryInput):
    if not body.tier1_id or body.tier2_id:
        raise HTTPException(422, "二级分类必须且只能指定一个一级维度。")
    db = _db()
    try:
        if not db.execute("SELECT 1 FROM standard_feature_tier1_categories WHERE tier1_id=?", (body.tier1_id,)).fetchone():
            raise HTTPException(422, "一级维度不存在。")
        duplicate = db.execute("SELECT tier2_id FROM standard_feature_tier2_categories WHERE tier1_id=? AND lower(name)=lower(?)",(body.tier1_id,body.name.strip())).fetchone()
        ident, now = "candidate_"+uuid.uuid4().hex, _now()
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO standard_feature_tag_candidates(candidate_id,level,name,description,tier1_id,proposed_source,evidence_text,status,created_at,updated_at) VALUES(?,'tier2',?,?,?,'human','', 'pending',?,?)", (ident,body.name.strip(),body.description.strip(),body.tier1_id,now,now))
        _audit(db,"candidate",ident,"created",new=body.model_dump())
        db.commit(); return {"candidate_id": ident, "status": "pending", "duplicate_warning": dict(duplicate) if duplicate else None}
    except sqlite3.IntegrityError as exc:
        db.rollback(); raise HTTPException(409, "该一级维度下已存在同名二级分类。") from exc
    finally: db.close()


@router.post("/tags")
def create_tag(body: CategoryInput):
    if not body.tier2_id or body.tier1_id:
        raise HTTPException(422, "三级标签必须且只能指定一个二级分类。")
    db = _db()
    try:
        parent = db.execute("SELECT t.*,p.name tier1_name FROM standard_feature_tier2_categories t JOIN standard_feature_tier1_categories p USING(tier1_id) WHERE tier2_id=?",(body.tier2_id,)).fetchone()
        if not parent: raise HTTPException(422,"二级分类不存在。")
        if parent['review_status']!='approved': raise HTTPException(409,"父级二级分类尚未审核通过。")
        dupe=db.execute("SELECT standard_concept_id,concept_name,tier2_id FROM standard_feature_concepts WHERE concept_name=?",(body.name.strip(),)).fetchall()
        ident="candidate_"+uuid.uuid4().hex; now=_now()
        db.execute("BEGIN IMMEDIATE")
        db.execute("INSERT INTO standard_feature_tag_candidates(candidate_id,level,name,description,tier2_id,applicability_genres,proposed_source,evidence_text,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'human','', 'pending',?,?)",(ident,"tier3",body.name.strip(),body.description.strip(),body.tier2_id,json.dumps(body.applicability_genres,ensure_ascii=False),now,now))
        _audit(db,"candidate",ident,"created",new=body.model_dump())
        db.commit();return {"candidate_id":ident,"status":"pending","duplicate_warning":[dict(x) for x in dupe]}
    finally: db.close()


@router.put("/categories/{tier2_id}")
def edit_category(tier2_id: str, body: CategoryInput):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_tier2_categories WHERE tier2_id=?",(tier2_id,)).fetchone()
        if not row:raise HTTPException(404,"二级分类不存在。")
        old=dict(row);now=_now(); db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE standard_feature_tier2_categories SET name=?,description=?,updated_at=? WHERE tier2_id=?",(body.name.strip(),body.description.strip(),now,tier2_id))
        db.execute("UPDATE standard_feature_concepts SET subcategory=? WHERE tier2_id=?",(body.name.strip(),tier2_id))
        _audit(db,"tier2",tier2_id,"edited",old,body.model_dump());db.commit();return {"tier2_id":tier2_id}
    except sqlite3.IntegrityError as exc:
        db.rollback();raise HTTPException(409,"该一级维度下已存在同名二级分类。") from exc
    finally:db.close()


@router.put("/tags/{concept_id}")
def edit_tag(concept_id: str, body: CategoryInput):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_concepts WHERE standard_concept_id=?",(concept_id,)).fetchone()
        if not row:raise HTTPException(404,"三级标签不存在。")
        if body.tier2_id and body.tier2_id != row['tier2_id']:
            raise HTTPException(422,"本次只允许编辑标签名称和描述，不能更改其层级归属。")
        old=dict(row);db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE standard_feature_concepts SET concept_name=?,definition_field=?,description=?,applicability_genres=?,updated_at=? WHERE standard_concept_id=?",(body.name.strip(),body.description.strip(),body.description.strip(),json.dumps(body.applicability_genres,ensure_ascii=False),_now(),concept_id))
        _audit(db,"tier3",concept_id,"edited",old,{"name":body.name,"description":body.description,"applicability_genres":body.applicability_genres});db.commit();return {"standard_concept_id":concept_id}
    except sqlite3.IntegrityError as exc:
        db.rollback();raise HTTPException(409,"更新冲突。") from exc
    finally:db.close()


@router.post("/candidates")
def propose_candidate(body: CandidateInput):
    if body.level not in {"tier2","tier3"} or body.proposed_source not in SOURCE_TYPES:
        raise HTTPException(422,"候选级别或来源无效。")
    if body.proposed_source == "author_self_tag" and _author_tag_metadata(body.name)["candidate_level"] == "long_text":
        raise HTTPException(422,"超过12个汉字的作者原始表达先保留在来源标签区，不直接作为标准标签候选。")
    if body.proposed_source == "ai_proposed_tag" and not body.evidence_text.strip():
        raise HTTPException(422,"AI新增标签候选必须提供原始证据。")
    db=_db()
    try:
        if body.level=="tier2" and (not body.tier1_id or body.tier2_id):raise HTTPException(422,"二级候选必须指定一级维度。")
        if body.level=="tier3" and (not body.tier2_id or body.tier1_id):raise HTTPException(422,"三级候选必须指定二级分类。")
        if body.tier1_id and not db.execute("SELECT 1 FROM standard_feature_tier1_categories WHERE tier1_id=?",(body.tier1_id,)).fetchone():raise HTTPException(422,"一级维度不存在。")
        if body.tier2_id and not db.execute("SELECT 1 FROM standard_feature_tier2_categories WHERE tier2_id=?",(body.tier2_id,)).fetchone():raise HTTPException(422,"二级分类不存在。")
        ident="candidate_"+uuid.uuid4().hex;now=_now()
        db.execute("INSERT INTO standard_feature_tag_candidates(candidate_id,level,name,description,tier1_id,tier2_id,applicability_genres,proposed_source,evidence_text,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,'pending',?,?)",(ident,body.level,body.name.strip(),body.description.strip(),body.tier1_id,body.tier2_id,json.dumps(body.applicability_genres,ensure_ascii=False),body.proposed_source,body.evidence_text,now,now))
        _audit(db,"candidate",ident,"proposed",new=body.model_dump());db.commit();return {"candidate_id":ident,"status":"pending"}
    finally:db.close()


@router.put("/candidates/{candidate_id}")
def edit_candidate(candidate_id: str, body: CandidateInput):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_tag_candidates WHERE candidate_id=?",(candidate_id,)).fetchone()
        if not row:raise HTTPException(404,"候选不存在。")
        if row['status']!='pending':raise HTTPException(409,"已审核候选不可编辑。")
        if body.level!=row['level'] or body.tier1_id!=row['tier1_id'] or body.tier2_id!=row['tier2_id']:
            raise HTTPException(422,"候选编辑不能更改层级或父级归属。")
        old=dict(row);now=_now();db.execute("UPDATE standard_feature_tag_candidates SET name=?,description=?,applicability_genres=?,evidence_text=?,updated_at=? WHERE candidate_id=?",(body.name.strip(),body.description.strip(),json.dumps(body.applicability_genres,ensure_ascii=False),body.evidence_text,now,candidate_id))
        _audit(db,"candidate",candidate_id,"edited",old,body.model_dump());db.commit();return {"candidate_id":candidate_id,"status":"pending"}
    finally:db.close()


@router.post("/candidates/{candidate_id}/review")
def review_candidate(candidate_id: str, body: ReviewInput):
    if body.status not in ALLOWED_STATUS:raise HTTPException(422,"审核状态无效。")
    db=_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM standard_feature_tag_candidates WHERE candidate_id=?",(candidate_id,)).fetchone()
        if not row:raise HTTPException(404,"候选不存在。")
        old=dict(row);old_status=row['status'];promoted=row['promoted_id'];now=_now()
        if old_status==body.status:
            db.commit();return {"candidate_id":candidate_id,"status":body.status,"promoted_id":promoted,"changed":False}

        def set_promoted_status(status: str):
            if not promoted:return
            if row['level']=='tier2':
                cursor=db.execute("UPDATE standard_feature_tier2_categories SET review_status=?,updated_at=? WHERE tier2_id=?",(status,now,promoted))
            else:
                cursor=db.execute("UPDATE standard_feature_concepts SET review_status=?,updated_at=? WHERE standard_concept_id=?",(status,now,promoted))
            if not cursor.rowcount:raise HTTPException(409,"已发布的候选对应正式记录不存在，未修改候选状态。")

        if body.status=='approved':
            if promoted:
                set_promoted_status("approved")
            elif row['level']=='tier2':
                duplicate=db.execute("SELECT tier2_id FROM standard_feature_tier2_categories WHERE tier1_id=? AND lower(name)=lower(?)",(row['tier1_id'],row['name'])).fetchone()
                if duplicate:raise HTTPException(409,"同一一级维度下已有同名二级分类，请先复用或编辑候选。")
                promoted="tier2_"+uuid.uuid4().hex[:16]
                db.execute("INSERT INTO standard_feature_tier2_categories(tier2_id,tier1_id,name,source_version,description,created_at,review_status,updated_at) VALUES(?,?,?,?,?,?,?,?)",(promoted,row['tier1_id'],row['name'],"admin-v1",row['description'],now,"approved",now))
            else:
                parent=db.execute("SELECT * FROM standard_feature_tier2_categories WHERE tier2_id=?",(row['tier2_id'],)).fetchone()
                if not parent or parent['review_status']!='approved':raise HTTPException(409,"父级二级分类尚未审核通过。")
                duplicate=db.execute("SELECT standard_concept_id FROM standard_feature_concepts WHERE tier2_id=? AND lower(concept_name)=lower(?)",(row['tier2_id'],row['name'])).fetchone()
                if duplicate:raise HTTPException(409,"该二级分类下已有同名三级标签，请先复用或编辑候选。")
                promoted=candidate_id;dims=db.execute("SELECT t.name FROM standard_feature_tier2_categories c JOIN standard_feature_tier1_categories t USING(tier1_id) WHERE c.tier2_id=?",(row['tier2_id'],)).fetchone()[0]
                db.execute("INSERT INTO standard_feature_concepts(standard_concept_id,source_dictionary,concept_name,document_scope,dimension,subcategory,original_keywords,related_expressions_not_to_merge,applicability_rule,definition_field,expanded_keywords,table_number,row_number,dictionary_version,created_at,updated_at,tier2_id,description,applicability_genres,source_type,review_status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",(promoted,"admin-approved",row['name'],"",dims,parent['name'],"","","",row['description'],"[]","","","admin-v1",now,now,row['tier2_id'],row['description'],row['applicability_genres'],row['proposed_source'],"approved"))
            db.execute("UPDATE standard_feature_tag_candidates SET status='approved',promoted_id=?,updated_at=? WHERE candidate_id=?",(promoted,now,candidate_id))
        else:
            # Reversal changes review state only. The candidate and any promoted
            # taxonomy row stay in place; relations are never deleted.
            if promoted:
                set_promoted_status(body.status)
            db.execute("UPDATE standard_feature_tag_candidates SET status=?,updated_at=? WHERE candidate_id=?",(body.status,now,candidate_id))
        _audit(db,"candidate",candidate_id,"review_status_changed",old,{"status":body.status,"promoted_id":promoted,"old_status":old_status,"action_type":"review_undone" if body.status=="pending" else body.status});db.commit();return {"candidate_id":candidate_id,"status":body.status,"promoted_id":promoted,"changed":True}
    except sqlite3.IntegrityError as exc:
        db.rollback();raise HTTPException(409,"同一分类下可能已有重名标签，请检查后处理。") from exc
    finally:db.close()


@router.get("/candidates/{candidate_id}/history")
def candidate_review_history(candidate_id: str):
    db=_db()
    try:
        if not db.execute("SELECT 1 FROM standard_feature_tag_candidates WHERE candidate_id=?",(candidate_id,)).fetchone():
            raise HTTPException(404,"候选不存在。")
        events=[]
        for entry in db.execute("SELECT audit_id,action,old_value,new_value,reviewer,created_at FROM standard_feature_tag_audit_log WHERE target_type='candidate' AND target_id=? ORDER BY audit_id",(candidate_id,)):
            try:old=json.loads(entry["old_value"] or "{}")
            except (ValueError,TypeError):old={}
            try:new=json.loads(entry["new_value"] or "{}")
            except (ValueError,TypeError):new={}
            events.append({"audit_id":entry["audit_id"],"action":entry["action"],"action_type":new.get("action_type",entry["action"]),"old_status":old.get("status"),"new_status":new.get("status"),"review_note":new.get("review_note",""),"reviewer":entry["reviewer"],"created_at":entry["created_at"]})
        return {"candidate_id":candidate_id,"items":events}
    finally:db.close()


@router.delete("/categories/{tier2_id}")
def delete_category(tier2_id: str):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_tier2_categories WHERE tier2_id=?",(tier2_id,)).fetchone()
        if not row:raise HTTPException(404,"二级分类不存在。")
        refs=db.execute("SELECT COUNT(*) FROM standard_feature_concepts WHERE tier2_id=?",(tier2_id,)).fetchone()[0]
        cand=db.execute("SELECT COUNT(*) FROM standard_feature_tag_candidates WHERE tier2_id=? AND status='pending'",(tier2_id,)).fetchone()[0]
        if refs or cand:raise HTTPException(409, f"分类仍有 {refs} 个三级标签或 {cand} 个待审候选；不会级联删除。")
        db.execute("DELETE FROM standard_feature_tier2_categories WHERE tier2_id=?",(tier2_id,));_audit(db,"tier2",tier2_id,"deleted",dict(row));db.commit();return {"deleted":tier2_id}
    finally:db.close()


@router.delete("/tags/{concept_id}")
def delete_tag(concept_id: str):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_concepts WHERE standard_concept_id=?",(concept_id,)).fetchone()
        if not row:raise HTTPException(404,"三级标签不存在。")
        refs=db.execute("SELECT COUNT(*) FROM standard_feature_relations WHERE standard_concept_id=?",(concept_id,)).fetchone()[0]
        if refs:raise HTTPException(409,f"该标签有 {refs} 条作品关联，不允许删除。")
        db.execute("DELETE FROM standard_feature_concepts WHERE standard_concept_id=?",(concept_id,));_audit(db,"tier3",concept_id,"deleted",dict(row));db.commit();return {"deleted":concept_id}
    finally:db.close()


def _author_source_clauses(*, source_type: str = "author_self_tag", gender: str = "", platform: str = "", candidate_level: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    clauses = ["s.source_type=?"]
    params: list[object] = [source_type]
    if gender == "male": clauses.append("w.gender IN ('男频','male')")
    elif gender == "female": clauses.append("w.gender IN ('女频','female')")
    elif gender == "unknown": clauses.append("(w.gender IS NULL OR TRIM(w.gender)='' OR w.gender NOT IN ('男频','male','女频','female'))")
    elif gender not in {"", "all"}: raise HTTPException(422, "gender 参数无效。")
    if platform: clauses.append("s.platform=?"); params.append(platform)
    if candidate_level: clauses.append("s.candidate_level=?"); params.append(candidate_level)
    if review_status: clauses.append("s.review_status=?"); params.append(review_status)
    if confidence: clauses.append("s.detection_confidence=?"); params.append(confidence)
    if created_from: clauses.append("date(s.created_at)>=date(?)"); params.append(created_from)
    if created_to: clauses.append("date(s.created_at)<=date(?)"); params.append(created_to)
    if q.strip():
        clauses.append("(s.raw_tag LIKE ? OR COALESCE(s.normalized_text,'') LIKE ? OR COALESCE(s.original_block,'') LIKE ? OR w.title LIKE ? OR CAST(w.work_pk AS TEXT)=?)")
        term=f"%{q.strip()}%"; params.extend([term,term,term,term,q.strip()])
    return clauses, params


def _tag_group_name(value: str | None) -> str:
    return unicodedata.normalize("NFKC", value or "").strip()


def _source_tag_group_rows(db, source_type: str, gender: str, normalized_name: str):
    if gender not in {"male", "female"}:
        raise HTTPException(422, "频道只能为 male 或 female。")
    gender_sql = "w.gender IN ('男频','male')" if gender == "male" else "w.gender IN ('女频','female')"
    rows = db.execute(f"SELECT s.*,w.title,w.gender actual_gender FROM standard_feature_source_tags s JOIN works w USING(work_pk) WHERE s.source_type=? AND {gender_sql} ORDER BY s.source_tag_id", (source_type,)).fetchall()
    target = _tag_group_name(normalized_name)
    return [row for row in rows if _tag_group_name(row["normalized_text"] or row["raw_tag"]) == target]


def _author_tag_group_id(gender: str, normalized_name: str) -> str:
    return f"{gender}:{_tag_group_name(normalized_name)}"


def _require_author_operation_table(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='author_description_operation_candidates'").fetchone():
        raise HTTPException(503, "作者运营信息候选表尚未安装；请先在隔离副本验证迁移，再安排正式数据库迁移。")


def _author_operation_clauses(*, gender: str = "", platform: str = "", record_kind: str = "", operation_type: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    clauses: list[str] = []
    params: list[object] = []
    if gender == "male": clauses.append("w.gender IN ('男频','male')")
    elif gender == "female": clauses.append("w.gender IN ('女频','female')")
    elif gender == "unknown": clauses.append("(w.gender IS NULL OR TRIM(w.gender)='' OR w.gender NOT IN ('男频','male','女频','female'))")
    elif gender not in {"", "all"}: raise HTTPException(422, "gender 参数无效。")
    if platform: clauses.append("c.platform=?"); params.append(platform)
    if record_kind: clauses.append("c.record_kind=?"); params.append(record_kind)
    if operation_type: clauses.append("c.operation_type=?"); params.append(operation_type)
    if review_status: clauses.append("c.review_status=?"); params.append(review_status)
    if confidence: clauses.append("c.detection_confidence=?"); params.append(confidence)
    if created_from: clauses.append("date(c.created_at)>=date(?)"); params.append(created_from)
    if created_to: clauses.append("date(c.created_at)<=date(?)"); params.append(created_to)
    if q.strip():
        clauses.append("(c.original_item LIKE ? OR c.normalized_text LIKE ? OR c.original_block LIKE ? OR c.classification_reason LIKE ? OR w.title LIKE ? OR CAST(w.work_pk AS TEXT)=?)")
        term=f"%{q.strip()}%"; params.extend([term,term,term,term,term,q.strip()])
    return clauses, params


@router.get("/sources/stats")
def author_source_tag_stats(gender: str = "", platform: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = "", candidate_level: str = ""):
    db=_db()
    try:
        clauses=["s.source_type='author_self_tag'"];params=[]
        if gender=="male": clauses.append("w.gender IN ('男频','male')")
        elif gender=="female": clauses.append("w.gender IN ('女频','female')")
        elif gender=="unknown": clauses.append("(w.gender IS NULL OR TRIM(w.gender)='' OR w.gender NOT IN ('男频','male','女频','female'))")
        elif gender not in {"","all"}: raise HTTPException(422,"gender 参数无效。")
        if platform: clauses.append("s.platform=?");params.append(platform)
        if candidate_level: clauses.append("s.candidate_level=?");params.append(candidate_level)
        if review_status:
            if review_status not in ALLOWED_STATUS: raise HTTPException(422,"review_status 参数无效。")
            clauses.append("s.review_status=?");params.append(review_status)
        if confidence: clauses.append("s.detection_confidence=?");params.append(confidence)
        if created_from: clauses.append("date(s.created_at)>=date(?)");params.append(created_from)
        if created_to: clauses.append("date(s.created_at)<=date(?)");params.append(created_to)
        if q.strip():
            term=f"%{q.strip()}%";clauses.append("(s.raw_tag LIKE ? OR s.normalized_text LIKE ? OR s.original_block LIKE ? OR w.title LIKE ? OR CAST(w.work_pk AS TEXT)=?)");params.extend([term,term,term,term,q.strip()])
        where=" WHERE "+" AND ".join(clauses);join=" FROM standard_feature_source_tags s JOIN works w USING(work_pk)"
        total=db.execute("SELECT COUNT(*)"+join+where,params).fetchone()[0]
        statuses={r['review_status']:r['n'] for r in db.execute("SELECT s.review_status,COUNT(*) n"+join+where+" GROUP BY s.review_status",params)}
        genders={r['gender_group']:r['n'] for r in db.execute("SELECT CASE WHEN w.gender IN ('男频','male') THEN 'male' WHEN w.gender IN ('女频','female') THEN 'female' ELSE 'unknown' END gender_group,COUNT(*) n"+join+where+" GROUP BY gender_group",params)}
        unique=db.execute("SELECT COUNT(DISTINCT COALESCE(NULLIF(TRIM(s.normalized_text),''),TRIM(s.raw_tag)))"+join+where,params).fetchone()[0]
        platforms=[dict(r) for r in db.execute("SELECT s.platform,COUNT(*) count FROM standard_feature_source_tags s WHERE s.source_type='author_self_tag' GROUP BY s.platform ORDER BY s.platform")]
        return {"total":total,"pending":statuses.get('pending',0),"approved":statuses.get('approved',0),"rejected":statuses.get('rejected',0),"male":genders.get('male',0),"female":genders.get('female',0),"unknown_gender":genders.get('unknown',0),"unique_names":unique,"platforms":platforms}
    finally: db.close()


@router.get("/sources/author-operations/stats")
def author_operation_stats(gender: str = "", platform: str = "", record_kind: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    db=_db()
    try:
        _require_author_operation_table(db)
        if review_status and review_status not in ALLOWED_STATUS: raise HTTPException(422,"review_status 参数无效。")
        clauses,params=_author_operation_clauses(gender=gender,platform=platform,record_kind=record_kind,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to)
        where=" WHERE "+" AND ".join(clauses) if clauses else "";join=" FROM author_description_operation_candidates c JOIN works w USING(work_pk)"
        rows=[dict(r) for r in db.execute("SELECT c.record_kind,c.review_status,COUNT(*) count"+join+where+" GROUP BY c.record_kind,c.review_status",params)]
        total=sum(r["count"] for r in rows)
        by_kind={kind:sum(r["count"] for r in rows if r["record_kind"]==kind) for kind in ("operation_info","needs_review")}
        by_status={status:sum(r["count"] for r in rows if r["review_status"]==status) for status in ("pending","approved","rejected")}
        confidence=[dict(r) for r in db.execute("SELECT c.detection_confidence,COUNT(*) count"+join+where+" GROUP BY c.detection_confidence",params)]
        unique=db.execute("SELECT COUNT(DISTINCT c.normalized_text)"+join+where,params).fetchone()[0]
        genders=[dict(r) for r in db.execute("SELECT CASE WHEN w.gender IN ('男频','male') THEN 'male' WHEN w.gender IN ('女频','female') THEN 'female' ELSE 'unknown' END gender_group,COUNT(*) count"+join+where+" GROUP BY gender_group",params)]
        platforms=[dict(r) for r in db.execute("SELECT platform,COUNT(*) count FROM author_description_operation_candidates GROUP BY platform ORDER BY platform")]
        return {"available":True,"total":total,"operation_info":by_kind["operation_info"],"needs_review":by_kind["needs_review"],
                "unique_names":unique,"confidence":confidence,**by_status,"genders":genders,"platforms":platforms}
    finally: db.close()


@router.get("/sources/managed/stats")
def managed_author_stats(gender: str = "", platform: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = "", candidate_level: str = ""):
    a=author_source_tag_stats(gender,platform,review_status,q,confidence,created_from,created_to,candidate_level)
    o=author_operation_stats(gender,platform,"",review_status,q,confidence,created_from,created_to) if not candidate_level else {"operation_info":0,"needs_review":0,"pending":0,"approved":0,"rejected":0}
    return {"author_content_tags":a["total"],"author_operations":o["operation_info"],"needs_review":o["needs_review"],"pending":a["pending"]+o["pending"],"content":a,"operations":o}


@router.get("/sources/managed")
def managed_author_records(source: str = "all", gender: str = "", platform: str = "", candidate_level: str = "", review_status: str = "", confidence: str = "", created_from: str = "", created_to: str = "", q: str = "", limit: int = 50, offset: int = 0, normalized_text: str = ""):
    if source not in {"all","author_self_tag","operation_info","needs_review"}: raise HTTPException(422,"source 参数无效。")
    if limit<1 or limit>5000 or offset<0: raise HTTPException(422,"分页参数超出范围。")
    db=_db()
    try:
        _require_author_operation_table(db)
        content_clause="s.source_type='author_self_tag'"; content_params=[]
        op_clause="1=1"; op_params=[]
        if gender:
            if gender=="male": gc="w.gender IN ('男频','male')"
            elif gender=="female": gc="w.gender IN ('女频','female')"
            elif gender=="unknown": gc="(w.gender IS NULL OR TRIM(w.gender)='' OR w.gender NOT IN ('男频','male','女频','female'))"
            else: raise HTTPException(422,"gender 参数无效。")
            content_clause+=f" AND {gc}"; op_clause+=f" AND {gc}"
        if platform: content_clause+=" AND s.platform=?"; content_params.append(platform); op_clause+=" AND c.platform=?"; op_params.append(platform)
        if normalized_text:
            content_clause+=" AND COALESCE(NULLIF(TRIM(s.normalized_text),''),TRIM(s.raw_tag))=?"
            content_params.append(normalized_text.strip())
        if candidate_level: content_clause+=" AND s.candidate_level=?"; content_params.append(candidate_level)
        if review_status: content_clause+=" AND s.review_status=?"; content_params.append(review_status); op_clause+=" AND c.review_status=?"; op_params.append(review_status)
        if confidence: content_clause+=" AND s.detection_confidence=?"; content_params.append(confidence); op_clause+=" AND c.detection_confidence=?"; op_params.append(confidence)
        if created_from: content_clause+=" AND date(s.created_at)>=date(?)"; content_params.append(created_from); op_clause+=" AND date(c.created_at)>=date(?)"; op_params.append(created_from)
        if created_to: content_clause+=" AND date(s.created_at)<=date(?)"; content_params.append(created_to); op_clause+=" AND date(c.created_at)<=date(?)"; op_params.append(created_to)
        if q.strip():
            term=f"%{q.strip()}%"; content_clause+=" AND (s.raw_tag LIKE ? OR s.normalized_text LIKE ? OR s.original_block LIKE ? OR w.title LIKE ? OR CAST(w.work_pk AS TEXT)=?)"; content_params.extend([term]*4+[q.strip()])
            op_clause+=" AND (c.original_item LIKE ? OR c.normalized_text LIKE ? OR c.original_block LIKE ? OR c.classification_reason LIKE ? OR w.title LIKE ? OR CAST(w.work_pk AS TEXT)=?)"; op_params.extend([term]*5+[q.strip()])
        content="SELECT s.source_tag_id id,'author_self_tag' source_type,'content_tag' record_kind,s.work_pk,s.platform,w.title,w.gender actual_gender,CASE WHEN w.gender IN ('男频','male') THEN 'male' WHEN w.gender IN ('女频','female') THEN 'female' ELSE 'unknown' END gender_group,s.raw_tag,s.original_block,s.normalized_text,s.candidate_level,s.chinese_char_count,s.detection_confidence,s.detection_method,'' classification_reason,s.review_status,s.ordinal tag_order,s.block_start start_position,s.block_end end_position,s.created_at,s.review_description,s.raw_tag original_item FROM standard_feature_source_tags s JOIN works w USING(work_pk) WHERE "+content_clause
        operation="SELECT c.candidate_id id,'operation_candidate' source_type,c.record_kind,c.work_pk,c.platform,w.title,w.gender actual_gender,CASE WHEN w.gender IN ('男频','male') THEN 'male' WHEN w.gender IN ('女频','female') THEN 'female' ELSE 'unknown' END gender_group,NULL raw_tag,c.original_block,c.normalized_text,NULL candidate_level,NULL chinese_char_count,c.detection_confidence,c.detection_method,c.classification_reason,c.review_status,c.tag_order,c.start_position,c.end_position,c.created_at,'' review_description,c.original_item FROM author_description_operation_candidates c JOIN works w USING(work_pk) WHERE "+op_clause
        parts=[];params=[]
        if source in {"all","author_self_tag"}: parts.append(content);params.extend(content_params)
        if source in {"all","operation_info","needs_review"} and not candidate_level:
            if source!="all": operation=operation.replace("WHERE "+op_clause,"WHERE "+op_clause+" AND c.record_kind=?");op_params=op_params+[source]
            parts.append(operation);params.extend(op_params)
        union=" UNION ALL ".join(parts)
        total=db.execute("SELECT COUNT(*) FROM ("+union+")",params).fetchone()[0]
        rows=[dict(r) for r in db.execute("SELECT * FROM ("+union+") ORDER BY created_at DESC,work_pk,tag_order LIMIT ? OFFSET ?",(*params,limit,offset))]
        for item in rows:
            if item["source_type"]=="operation_candidate":
                audit=db.execute("SELECT new_value FROM standard_feature_tag_audit_log WHERE target_type='author_operation_candidate' AND target_id=? AND action='edited' ORDER BY created_at DESC LIMIT 1",(str(item["id"]),)).fetchone()
                if audit:
                    try:item["review_description"]=json.loads(audit[0]).get("review_description","")
                    except (ValueError,TypeError): pass
        platforms=[r[0] for r in db.execute("SELECT platform FROM (SELECT DISTINCT platform FROM standard_feature_source_tags WHERE source_type='author_self_tag' UNION SELECT DISTINCT platform FROM author_description_operation_candidates) ORDER BY platform")]
        return {"total":total,"items":rows,"limit":limit,"offset":offset,"platforms":platforms}
    finally: db.close()


@router.get("/sources/managed/aggregates")
def managed_author_tag_aggregates(gender: str = "", platform: str = "", candidate_level: str = "", review_status: str = "", confidence: str = "", created_from: str = "", created_to: str = "", q: str = ""):
    """Read-only aggregation across every matching author content-tag record."""
    groups = {}
    offset = 0
    while True:
        page = managed_author_records(
            source="author_self_tag", gender=gender, platform=platform,
            candidate_level=candidate_level, review_status=review_status,
            confidence=confidence, created_from=created_from, created_to=created_to,
            q=q, limit=5000, offset=offset,
        )
        for row in page["items"]:
            name = (row.get("normalized_text") or "").strip() or (row.get("raw_tag") or "").strip()
            if not name:
                name = "（空标签名）"
            group = groups.setdefault(name, {
                "normalized_text": name, "total": 0,
                "gender": {"male": 0, "female": 0, "unknown": 0},
                "platforms": {},
                "statuses": {"pending": 0, "approved": 0, "rejected": 0},
            })
            group["total"] += 1
            group["gender"][row.get("gender_group") or "unknown"] += 1
            group["platforms"][row.get("platform") or "（未知平台）"] = group["platforms"].get(row.get("platform") or "（未知平台）", 0) + 1
            status = row.get("review_status") or "pending"
            group["statuses"][status] = group["statuses"].get(status, 0) + 1
        offset += len(page["items"])
        if offset >= page["total"] or not page["items"]:
            break
    items = sorted(groups.values(), key=lambda group: (-group["total"], group["normalized_text"].casefold()))
    return {"total": sum(group["total"] for group in items), "group_count": len(items), "items": items}


@router.get("/sources/managed/review-history")
def author_tag_review_history(record_type: str, record_id: int):
    if record_type not in {"content_tag", "operation_candidate"}:
        raise HTTPException(422, "record_type 参数无效。")
    db = _db()
    try:
        if record_type == "content_tag":
            row = db.execute("SELECT 1 FROM standard_feature_source_tags WHERE source_tag_id=? AND source_type='author_self_tag'", (record_id,)).fetchone()
            target_type = "source_tag"
        else:
            _require_author_operation_table(db)
            row = db.execute("SELECT 1 FROM author_description_operation_candidates WHERE candidate_id=?", (record_id,)).fetchone()
            target_type = "author_operation_candidate"
        if not row:
            raise HTTPException(404, "作者标签记录不存在。")
        events = []
        for entry in db.execute("SELECT audit_id,action,old_value,new_value,reviewer,created_at FROM standard_feature_tag_audit_log WHERE target_type=? AND target_id=? ORDER BY audit_id", (target_type, str(record_id))):
            try: old = json.loads(entry["old_value"] or "{}")
            except (ValueError, TypeError): old = {}
            try: new = json.loads(entry["new_value"] or "{}")
            except (ValueError, TypeError): new = {}
            old_status = old.get("review_status")
            new_status = new.get("review_status")
            if entry["action"] == "review_status_changed" and not new_status:
                new_status = new.get("status")
            events.append({
                "audit_id": entry["audit_id"], "action": entry["action"],
                "action_type": new.get("action_type", entry["action"]),
                "old_status": old_status, "new_status": new_status,
                "review_note": new.get("review_note", ""),
                "reviewer": entry["reviewer"], "created_at": entry["created_at"],
            })
        return {"record_type": record_type, "record_id": record_id, "items": events}
    finally:
        db.close()


@router.get("/sources/managed/export.csv")
def export_managed_author_csv(source: str = "all", gender: str = "", platform: str = "", candidate_level: str = "", review_status: str = "", confidence: str = "", created_from: str = "", created_to: str = "", q: str = ""):
    result=managed_author_records(source,gender,platform,candidate_level,review_status,confidence,created_from,created_to,q,5000,0); items=list(result["items"]); offset=len(items)
    while offset<result["total"]:
        part=managed_author_records(source,gender,platform,candidate_level,review_status,confidence,created_from,created_to,q,5000,offset);items.extend(part["items"]);offset+=len(part["items"])
    fields=("id","source_type","record_kind","work_pk","title","platform","gender_group","raw_tag","original_item","original_block","normalized_text","candidate_level","chinese_char_count","detection_confidence","detection_method","classification_reason","review_status","tag_order","start_position","end_position","created_at")
    out=io.StringIO(); writer=csv.writer(out);writer.writerow(fields)
    for item in items: writer.writerow([item.get(k) for k in fields])
    return Response(content="\ufeff"+out.getvalue(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=author_tag_management.csv"})


@router.get("/sources/managed/export.xlsx")
def export_managed_author_xlsx(source: str = "all", gender: str = "", platform: str = "", candidate_level: str = "", review_status: str = "", confidence: str = "", created_from: str = "", created_to: str = "", q: str = ""):
    try: from openpyxl import Workbook
    except ImportError as exc: raise HTTPException(503,"Excel 导出依赖 openpyxl 不可用。") from exc
    result=managed_author_records(source,gender,platform,candidate_level,review_status,confidence,created_from,created_to,q,5000,0);items=list(result["items"]);offset=len(items)
    while offset<result["total"]:
        part=managed_author_records(source,gender,platform,candidate_level,review_status,confidence,created_from,created_to,q,5000,offset);items.extend(part["items"]);offset+=len(part["items"])
    fields=("id","source_type","record_kind","work_pk","title","platform","gender_group","raw_tag","original_item","original_block","normalized_text","candidate_level","chinese_char_count","detection_confidence","detection_method","review_status","tag_order","start_position","end_position","created_at")
    wb=Workbook(write_only=True);ws=wb.create_sheet("作者标签管理记录");ws.append(list(fields))
    for item in items: ws.append([item.get(k) for k in fields])
    buffer=io.BytesIO();wb.save(buffer)
    return Response(content=buffer.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=author_tag_management.xlsx"})


@router.get("/sources/author-operations")
def author_operation_records(gender: str = "", platform: str = "", record_kind: str = "", operation_type: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = "", limit: int = 50, offset: int = 0):
    if limit<1 or limit>5000 or offset<0: raise HTTPException(422,"分页参数超出范围。")
    if record_kind and record_kind not in {"operation_info","needs_review"}: raise HTTPException(422,"record_kind无效。")
    allowed_types={"rating_status","contract_status","publication_status","update_schedule","promotion","author_notice","other"}
    if operation_type and operation_type not in allowed_types: raise HTTPException(422,"operation_type无效。")
    if review_status and review_status not in ALLOWED_STATUS: raise HTTPException(422,"review_status无效。")
    db=_db()
    try:
        _require_author_operation_table(db)
        clauses,params=_author_operation_clauses(gender=gender,platform=platform,record_kind=record_kind,operation_type=operation_type,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to)
        where=" WHERE "+" AND ".join(clauses) if clauses else ""
        join=" FROM author_description_operation_candidates c JOIN works w USING(work_pk)"
        total=db.execute("SELECT COUNT(*)"+join+where,params).fetchone()[0]
        rows=[dict(r) for r in db.execute("SELECT c.*,w.title,w.platform_work_id,w.gender actual_gender,w.original_category FROM author_description_operation_candidates c JOIN works w USING(work_pk)"+where+" ORDER BY c.work_pk,c.start_position,c.candidate_id LIMIT ? OFFSET ?",(*params,limit,offset))]
        platforms=[r[0] for r in db.execute("SELECT DISTINCT platform FROM author_description_operation_candidates ORDER BY platform")]
        return {"total":total,"items":rows,"limit":limit,"offset":offset,"platforms":platforms}
    finally: db.close()


@router.put("/sources/author-operations/{candidate_id}/review")
def review_author_operation(candidate_id: int, body: AuthorOperationReview):
    if body.status not in ALLOWED_STATUS: raise HTTPException(422,"审核状态无效。")
    db=_db()
    try:
        _require_author_operation_table(db)
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM author_description_operation_candidates WHERE candidate_id=?",(candidate_id,)).fetchone()
        if not row: raise HTTPException(404,"作者运营候选不存在。")
        old=dict(row); old_status=row["review_status"]
        if old_status == body.status:
            db.commit(); return {"candidate_id":candidate_id,"review_status":body.status,"changed":False}
        now=_now()
        db.execute("UPDATE author_description_operation_candidates SET review_status=?,updated_at=? WHERE candidate_id=?",(body.status,now,candidate_id))
        _audit(db,"author_operation_candidate",candidate_id,"review_status_changed",old,{"review_status":body.status,"action_type":_review_action(old_status,body.status),"review_note":body.review_note.strip()})
        db.commit()
        return {"candidate_id":candidate_id,"review_status":body.status,"changed":True}
    except Exception: db.rollback();raise
    finally: db.close()


@router.put("/sources/author-operations/{candidate_id}")
def edit_author_operation(candidate_id: int, body: AuthorOperationEdit):
    db=_db()
    try:
        _require_author_operation_table(db)
        row=db.execute("SELECT * FROM author_description_operation_candidates WHERE candidate_id=?",(candidate_id,)).fetchone()
        if not row: raise HTTPException(404,"作者运营候选不存在。")
        old=dict(row); db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE author_description_operation_candidates SET normalized_text=?,updated_at=? WHERE candidate_id=?",(body.normalized_text.strip(),_now(),candidate_id))
        _audit(db,"author_operation_candidate",candidate_id,"edited",old,{"normalized_text":body.normalized_text.strip(),"review_description":body.review_description.strip()})
        db.commit()
        return {"candidate_id":candidate_id,"normalized_text":body.normalized_text.strip(),"review_description":body.review_description.strip()}
    except Exception: db.rollback(); raise
    finally: db.close()


@router.post("/sources/author-operations/review-batch")
def review_author_operations_batch(body: AuthorOperationBulkReview):
    if body.status not in ALLOWED_STATUS: raise HTTPException(422,"审核状态无效。")
    ids=list(dict.fromkeys(body.candidate_ids)); db=_db()
    try:
        _require_author_operation_table(db); db.execute("BEGIN IMMEDIATE")
        rows=db.execute(f"SELECT * FROM author_description_operation_candidates WHERE candidate_id IN ({','.join('?' for _ in ids)})",ids).fetchall()
        if len(rows)!=len(ids): raise HTTPException(404,"部分候选不存在；没有执行批量审核。")
        now=_now()
        for row in rows:
            if row["review_status"] == body.status: continue
            db.execute("UPDATE author_description_operation_candidates SET review_status=?,updated_at=? WHERE candidate_id=?",(body.status,now,row["candidate_id"]))
            _audit(db,"author_operation_candidate",row["candidate_id"],"review_status_changed",dict(row),{"review_status":body.status,"action_type":_review_action(row["review_status"],body.status),"review_note":body.review_note.strip()})
        db.commit(); return {"updated":sum(r["review_status"] != body.status for r in rows),"review_status":body.status}
    except Exception: db.rollback(); raise
    finally: db.close()


@router.get("/sources/author-operations/export.csv")
def export_author_operations_csv(gender: str = "", platform: str = "", record_kind: str = "", operation_type: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    items=[];offset=0
    while True:
        page=author_operation_records(gender=gender,platform=platform,record_kind=record_kind,operation_type=operation_type,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=offset)
        items.extend(page["items"]);offset+=len(page["items"])
        if len(page["items"])<5000: break
    fields=("candidate_id","work_pk","title","actual_gender","platform","record_kind","original_block","original_item","normalized_text","operation_type","classification_reason","detection_confidence","detection_method","review_status","start_position","end_position","tag_order")
    out=io.StringIO();writer=csv.writer(out);writer.writerow(fields)
    for item in items: writer.writerow([item.get(field) for field in fields])
    return Response(content="\ufeff"+out.getvalue(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":"attachment; filename=author_operation_candidates.csv"})


@router.get("/sources/author-operations/export.xlsx")
def export_author_operations_xlsx(gender: str = "", platform: str = "", record_kind: str = "", operation_type: str = "", review_status: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise HTTPException(503,"Excel 导出依赖 openpyxl 不可用。") from exc
    page=author_operation_records(gender=gender,platform=platform,record_kind=record_kind,operation_type=operation_type,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=0)
    items=list(page["items"]);offset=len(items)
    while offset<page["total"]:
        nxt=author_operation_records(gender=gender,platform=platform,record_kind=record_kind,operation_type=operation_type,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=offset)
        items.extend(nxt["items"]);offset+=len(nxt["items"])
    fields=("candidate_id","work_pk","title","actual_gender","platform","record_kind","original_block","original_item","normalized_text","operation_type","classification_reason","detection_confidence","detection_method","review_status","start_position","end_position","tag_order")
    wb=Workbook(write_only=True);ws=wb.create_sheet("作者运营信息候选");ws.append(list(fields))
    for item in items: ws.append([item.get(field) for field in fields])
    buffer=io.BytesIO();wb.save(buffer)
    return Response(content=buffer.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=author_operation_candidates.xlsx"})


@router.get("/sources")
def source_tags(source_type: str = "author_self_tag", platform: str = "", genre: str = "", candidate_level: str = "", review_status: str = "", gender: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = "", limit: int = 50, offset: int = 0):
    if limit<1 or limit>5000 or offset<0:raise HTTPException(422,"分页参数超出范围。")
    if source_type not in {"author_self_tag","platform_original_tag"}:raise HTTPException(422,"source_type无效。")
    if candidate_level and candidate_level not in {"priority","extended","long_text"}:raise HTTPException(422,"candidate_level无效。")
    if review_status and review_status not in {"pending","approved","rejected","source_only"}:raise HTTPException(422,"review_status无效。")
    db=_db()
    try:
        clauses,params=_author_source_clauses(source_type=source_type,gender=gender,platform=platform,candidate_level=candidate_level,review_status=review_status,q=q,confidence=confidence,created_from=created_from,created_to=created_to)
        if genre:clauses.append("s.work_pk IN (SELECT work_pk FROM works WHERE original_category=?)");params.append(genre)
        where=" WHERE "+" AND ".join(clauses) if clauses else ""
        join=" FROM standard_feature_source_tags s JOIN works w USING(work_pk)"
        total=db.execute("SELECT COUNT(*)"+join+where,params).fetchone()[0]
        rows=[dict(r) for r in db.execute("SELECT s.*,s.raw_tag original_text,w.platform_work_id,w.title,w.original_category genre,w.gender,CASE WHEN w.gender IN ('男频','male') THEN 'male' WHEN w.gender IN ('女频','female') THEN 'female' ELSE 'unknown' END gender_group"+join+where+" ORDER BY s.work_pk,s.ordinal LIMIT ? OFFSET ?",(*params,limit,offset))]
        return {"total":total,"items":rows,"limit":limit,"offset":offset,"platforms":[r['platform'] for r in db.execute("SELECT DISTINCT platform FROM standard_feature_source_tags WHERE source_type=? ORDER BY platform",(source_type,))]}
    finally:db.close()


@router.put("/sources/{source_tag_id}")
def edit_author_source_tag(source_tag_id: int, body: SourceTagEdit):
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=? AND source_type='author_self_tag'",(source_tag_id,)).fetchone()
        if not row: raise HTTPException(404,"作者自标标签不存在。")
        old=dict(row);db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE standard_feature_source_tags SET normalized_text=?,review_description=? WHERE source_tag_id=?",(body.normalized_text.strip(),body.review_description.strip(),source_tag_id))
        _audit(db,"source_tag",source_tag_id,"edited",old,{"normalized_text":body.normalized_text.strip(),"review_description":body.review_description.strip()})
        db.commit()
        updated=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=?",(source_tag_id,)).fetchone()
        return dict(updated)
    except Exception: db.rollback();raise
    finally: db.close()


@router.post("/sources/review-batch")
def review_author_source_tags_batch(body: SourceTagBulkReview):
    if body.status not in ALLOWED_STATUS: raise HTTPException(422,"审核状态无效。")
    ids=list(dict.fromkeys(body.source_tag_ids));db=_db()
    try:
        db.execute("BEGIN IMMEDIATE");changed=0
        for ident in ids:
            row=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=? AND source_type='author_self_tag'",(ident,)).fetchone()
            if not row: raise HTTPException(404,f"作者自标标签不存在：{ident}")
            old=dict(row)
            if row["review_status"] == body.status: continue
            db.execute("UPDATE standard_feature_source_tags SET review_status=? WHERE source_tag_id=?",(body.status,ident))
            _audit(db,"source_tag",ident,"review_status_changed",old,{"review_status":body.status,"action_type":_review_action(row["review_status"],body.status),"review_note":body.review_note.strip()})
            changed+=1
        db.commit();return {"updated":changed,"review_status":body.status,"source_tag_ids":ids}
    except Exception: db.rollback();raise
    finally: db.close()


@router.post("/works/{work_pk}/relations")
def add_work_relations(work_pk: int, body: WorkTagRelations):
    db=_db()
    try:
        if not db.execute("SELECT 1 FROM works WHERE work_pk=? AND gender IN ('男频','male')",(work_pk,)).fetchone():raise HTTPException(404,"男频作品不存在。")
        ids=list(dict.fromkeys(body.standard_concept_ids))
        if len(ids)!=len(body.standard_concept_ids):raise HTTPException(422,"标签列表中存在重复 ID。")
        db.execute("BEGIN IMMEDIATE");out=[];now=_now()
        for ident in ids:
            concept=db.execute("SELECT c.*,t.review_status tier2_status FROM standard_feature_concepts c JOIN standard_feature_tier2_categories t USING(tier2_id) WHERE c.standard_concept_id=?",(ident,)).fetchone()
            if not concept or concept['review_status']!='approved' or concept['tier2_status']!='approved':raise HTTPException(422,f"标签不存在或未发布：{ident}")
            found=db.execute("SELECT relation_id FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?",(work_pk,ident)).fetchone()
            if found:out.append(found['relation_id']);continue
            cur=db.execute("INSERT INTO standard_feature_relations(work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,dictionary_version,judgment_status,created_at,updated_at,auto_quality_status,auto_quality_reason) VALUES(?,?,?,?,?,?,?,?,?,?,?)",(work_pk,ident,"admin_manual","admin_manual","admin-v1",concept['dictionary_version'],"pending",now,now,None,""))
            rid=cur.lastrowid
            db.execute("INSERT INTO standard_feature_relation_sources(relation_id,recognition_source,matching_method,recognition_version,dictionary_version,created_at) VALUES(?,?,?,?,?,?)",(rid,"admin_manual","admin_manual","admin-v1",concept['dictionary_version'],now))
            out.append(rid)
        db.commit();return {"relation_ids":out,"judgment_status":"pending"}
    except Exception:
        db.rollback();raise
    finally:db.close()


@router.post("/relations/{relation_id}/review")
def review_work_relation(relation_id: int, body: RelationReview):
    if body.status not in {"approved","rejected"}:raise HTTPException(422,"关联状态只能设为通过或驳回。")
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_relations WHERE relation_id=?",(relation_id,)).fetchone()
        if not row:raise HTTPException(404,"作品标签关联不存在。")
        old=dict(row);db.execute("BEGIN IMMEDIATE");db.execute("UPDATE standard_feature_relations SET judgment_status=?,updated_at=? WHERE relation_id=?",(body.status,_now(),relation_id))
        _audit(db,"relation",relation_id,"reviewed",old,{"judgment_status":body.status});db.commit();return {"relation_id":relation_id,"judgment_status":body.status}
    finally:db.close()


@router.post("/sources")
def add_source_tag(body: SourceTagInput):
    if body.source_type not in {"author_self_tag","platform_original_tag"}:raise HTTPException(422,"仅接受作者自标或平台原始标签来源。")
    if body.evidence_start is not None and body.evidence_end is not None and body.evidence_end<body.evidence_start:raise HTTPException(422,"证据位置无效。")
    db=_db()
    try:
        w=db.execute("SELECT platform FROM works WHERE work_pk=?" if body.source_type=='author_self_tag' else "SELECT platform FROM works WHERE work_pk=? AND gender IN ('男频','male')",(body.work_pk,)).fetchone()
        if not w:raise HTTPException(404,"作品不存在。")
        now=_now();meta=_author_tag_metadata(body.raw_tag) if body.source_type=='author_self_tag' else {}
        db.execute("""INSERT OR IGNORE INTO standard_feature_source_tags
          (source_type,work_pk,platform,raw_tag,ordinal,source_field,evidence_start,evidence_end,created_at,
           normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status)
          VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(body.source_type,body.work_pk,w['platform'],body.raw_tag,body.ordinal,body.source_field,body.evidence_start,body.evidence_end,now,
          meta.get('normalized_text'),meta.get('chinese_char_count'),meta.get('other_char_count'),meta.get('character_count'),meta.get('character_type'),meta.get('candidate_level'),'pending' if body.source_type=='author_self_tag' else 'source_only'))
        db.commit()
        row=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_type=? AND work_pk=? AND raw_tag=? AND ordinal=? AND source_field=?",(body.source_type,body.work_pk,body.raw_tag,body.ordinal,body.source_field)).fetchone();return dict(row)
    finally:db.close()


@router.post("/sources/extract-author-tags")
def extract_author_tags(body: AuthorTagExtractionBatch):
    """Route one explicitly requested batch into content, operation, and review-only stores."""
    from analysis.hierarchical_feature_recognition import classify_author_preface
    db=_db()
    try:
        columns={r[1] for r in db.execute("PRAGMA table_info(standard_feature_source_tags)")}
        metadata_columns={"original_block","original_item","block_start","block_end","detection_method","detection_confidence"}
        if not metadata_columns.issubset(columns):
            raise HTTPException(503,"请先应用 author_self_tag_detector_v3 数据库迁移，再启用结构化作者标签提取。")
        _require_author_operation_table(db)
        db.execute("BEGIN IMMEDIATE");selected=list(dict.fromkeys(body.work_pks));stamp=_now();inserted=0;extracted=0;works_seen=0
        operation_extracted=0;operation_inserted=0;uncertain_extracted=0;uncertain_inserted=0
        for work_pk in selected:
            work=db.execute("SELECT platform,gender,description FROM works WHERE work_pk=?",(work_pk,)).fetchone()
            if not work:raise HTTPException(404,f"作品不存在：{work_pk}")
            works_seen+=1
            routed=classify_author_preface(work['description'] or '')
            for ordinal,tag in enumerate(routed["content_tags"],1):
                extracted+=1
                original=tag.get('original_text',tag['tag']);meta=_author_tag_metadata(original)
                cur=db.execute("""INSERT OR IGNORE INTO standard_feature_source_tags
                    (source_type,work_pk,platform,raw_tag,ordinal,source_field,evidence_start,evidence_end,created_at,
                     normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status,
                     original_block,original_item,block_start,block_end,detection_method,detection_confidence)
                    VALUES('author_self_tag',?,?,?,?,?,?,?, ?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(work_pk,work['platform'],original,tag.get('tag_order',ordinal),'description',tag['start'],tag['end'],stamp,
                    tag.get('normalized_text',meta['normalized_text']),tag.get('chinese_char_count',meta['chinese_char_count']),tag.get('other_char_count',meta['other_char_count']),tag.get('character_count',meta['character_count']),tag.get('character_type',meta['character_type']),tag.get('candidate_level',meta['candidate_level']),'pending',
                    tag.get('original_block',''),tag.get('original_item',original),tag.get('block_start'),tag.get('block_end'),tag.get('detection_method',''),tag.get('confidence','')))
                inserted+=cur.rowcount
            for record_kind,records in (("operation_info",routed["operation_infos"]),("needs_review",routed["uncertain_candidates"])):
                for candidate in records:
                    if record_kind=="operation_info": operation_extracted+=1
                    else: uncertain_extracted+=1
                    cur=db.execute("""INSERT OR IGNORE INTO author_description_operation_candidates
                        (work_pk,gender,platform,record_kind,original_block,original_item,normalized_text,operation_type,
                         classification_reason,detection_confidence,detection_method,review_status,start_position,end_position,
                         tag_order,created_at,updated_at)
                        VALUES(?,?,?,?,?,?,?,?,?,?,?,'pending',?,?,?,?,?)""",(work_pk,work['gender'] or 'unknown',work['platform'],record_kind,candidate.get('original_block',''),
                         candidate.get('original_item',candidate.get('original_text','')),candidate.get('normalized_text',''),
                         candidate.get('operation_type') if record_kind=="operation_info" else None,
                         candidate.get('classification_reason',''),candidate.get('classification_confidence',candidate.get('confidence','low')),
                         candidate.get('detection_method',''),candidate.get('start',0),candidate.get('end',0),
                         candidate.get('tag_order',0),stamp,stamp))
                    if record_kind=="operation_info": operation_inserted+=cur.rowcount
                    else: uncertain_inserted+=cur.rowcount
        db.commit();return {"works_processed":works_seen,"tags_extracted":extracted,"new_records":inserted,"duplicates":extracted-inserted,
            "operation_infos_extracted":operation_extracted,"operation_infos_saved":operation_inserted,
            "uncertain_candidates_extracted":uncertain_extracted,"uncertain_candidates_saved":uncertain_inserted,
            "review_status":"pending","operation_review_status":"pending"}
    except Exception:
        db.rollback();raise
    finally:db.close()


@router.post("/sources/import")
def import_source_tags(body: SourceTagBatch):
    db=_db()
    try:
        db.execute("BEGIN IMMEDIATE");now=_now();added=0
        for item in body.items:
            if item.source_type not in {"author_self_tag","platform_original_tag"}:
                raise HTTPException(422,"批量导入仅接受作者自标或平台原始标签。")
            work=db.execute("SELECT platform FROM works WHERE work_pk=?" if item.source_type=='author_self_tag' else "SELECT platform FROM works WHERE work_pk=? AND gender IN ('男频','male')",(item.work_pk,)).fetchone()
            if not work:raise HTTPException(404,f"作品不存在：{item.work_pk}")
            if item.evidence_start is not None and item.evidence_end is not None and item.evidence_end<item.evidence_start:
                raise HTTPException(422,"证据位置无效。")
            meta=_author_tag_metadata(item.raw_tag) if item.source_type=='author_self_tag' else {}
            cur=db.execute("""INSERT OR IGNORE INTO standard_feature_source_tags
              (source_type,work_pk,platform,raw_tag,ordinal,source_field,evidence_start,evidence_end,created_at,
               normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status)
              VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",(item.source_type,item.work_pk,work['platform'],item.raw_tag,item.ordinal,item.source_field,item.evidence_start,item.evidence_end,now,
              meta.get('normalized_text'),meta.get('chinese_char_count'),meta.get('other_char_count'),meta.get('character_count'),meta.get('character_type'),meta.get('candidate_level'),'pending' if item.source_type=='author_self_tag' else 'source_only'))
            added+=cur.rowcount
        db.commit();return {"submitted":len(body.items),"inserted":added,"duplicates":len(body.items)-added}
    except Exception:
        db.rollback();raise
    finally:db.close()


@router.put("/sources/{source_tag_id}/mapping")
def map_source_tag(source_tag_id: int, body: SourceTagMapping):
    if body.tier2_id and body.standard_concept_id:
        raise HTTPException(422,"一次只能关联一个二级分类或三级标签。")
    db=_db()
    try:
        row=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=?",(source_tag_id,)).fetchone()
        if not row:raise HTTPException(404,"原始标签不存在。")
        if body.tier2_id and not db.execute("SELECT 1 FROM standard_feature_tier2_categories WHERE tier2_id=? AND review_status='approved'",(body.tier2_id,)).fetchone():raise HTTPException(422,"目标二级分类不存在或尚未审核。")
        if body.standard_concept_id and not db.execute("SELECT 1 FROM standard_feature_concepts c JOIN standard_feature_tier2_categories t USING(tier2_id) WHERE c.standard_concept_id=? AND c.review_status='approved' AND t.review_status='approved'",(body.standard_concept_id,)).fetchone():raise HTTPException(422,"目标三级标签不存在或尚未审核。")
        old=dict(row);db.execute("UPDATE standard_feature_source_tags SET mapped_tier2_id=?,standard_concept_id=?,mapping_status=? WHERE source_tag_id=?",(body.tier2_id,body.standard_concept_id,"mapped" if body.tier2_id or body.standard_concept_id else "unmapped",source_tag_id))
        _audit(db,"source_tag",source_tag_id,"mapped",old,body.model_dump());db.commit();return {"source_tag_id":source_tag_id,"mapping_status":"mapped" if body.tier2_id or body.standard_concept_id else "unmapped"}
    finally:db.close()


@router.post("/sources/{source_tag_id}/review")
def review_source_tag(source_tag_id: int, body: SourceTagReview):
    if body.status not in ALLOWED_STATUS:raise HTTPException(422,"审核状态无效。")
    db=_db()
    try:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=?",(source_tag_id,)).fetchone()
        if not row:raise HTTPException(404,"来源标签不存在。")
        if row['source_type']!='author_self_tag':raise HTTPException(422,"平台原始标签保留为来源记录，不使用作者自标审核状态。")
        old=dict(row);old_status=row['review_status']
        if old_status==body.status:
            db.commit();return {"source_tag_id":source_tag_id,"review_status":body.status,"changed":False}
        db.execute("UPDATE standard_feature_source_tags SET review_status=? WHERE source_tag_id=?",(body.status,source_tag_id))
        _audit(db,"source_tag",source_tag_id,"review_status_changed",old,{"review_status":body.status,"action_type":_review_action(old_status,body.status),"review_note":body.review_note.strip()});db.commit()
        return {"source_tag_id":source_tag_id,"review_status":body.status,"changed":True}
    finally:db.close()


@router.put("/sources/author-tags/edit-group")
def edit_author_tag_group(body: AuthorTagGroupEdit):
    old_name = _tag_group_name(body.normalized_name)
    new_name = _tag_group_name(body.new_name)
    if not old_name or not new_name:
        raise HTTPException(422, "标签名称不能为空。")
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        rows = _source_tag_group_rows(db, "author_self_tag", body.gender, old_name)
        if not rows:
            raise HTTPException(404, "该频道下没有找到对应作者自标记录。")
        collisions = _source_tag_group_rows(db, "author_self_tag", body.gender, new_name)
        if collisions and {row["source_tag_id"] for row in collisions} != {row["source_tag_id"] for row in rows}:
            raise HTTPException(409, "该名称已存在于另一组作者自标记录，请先单独处理，避免隐式合并。")
        for row in rows:
            old = dict(row)
            db.execute("UPDATE standard_feature_source_tags SET normalized_text=?,review_description=? WHERE source_tag_id=? AND source_type='author_self_tag'", (new_name, body.review_description.strip(), row["source_tag_id"]))
            _audit(db, "source_tag", row["source_tag_id"], "edited", old, {"normalized_text": new_name, "review_description": body.review_description.strip(), "group_name": old_name})
        _audit(db, "author_tag_group", _author_tag_group_id(body.gender, old_name), "edited", {"normalized_name": old_name, "source_count": len(rows)}, {"normalized_name": new_name, "source_count": len(rows)})
        db.commit()
        return {"normalized_name": new_name, "updated": len(rows)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.post("/sources/author-tags/review-group")
def review_author_tag_group(body: AuthorTagGroupReview):
    if body.status not in ALLOWED_STATUS:
        raise HTTPException(422, "审核状态无效。")
    name = _tag_group_name(body.normalized_name)
    if not name:
        raise HTTPException(422, "标签名称不能为空。")
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        rows = _source_tag_group_rows(db, "author_self_tag", body.gender, name)
        if not rows:
            raise HTTPException(404, "该频道下没有找到对应作者自标记录。")
        now = _now()
        if body.status == "approved":
            # The current formal taxonomy is male-scoped in practice but the
            # schema has no gender key. Never route female data into it.
            if body.gender != "male":
                raise HTTPException(409, "当前正式分类目录尚无女频独立范围，不能将女频标签写入男频正式词库。")
            if not body.tier2_id:
                raise HTTPException(422, "通过作者标签前必须选择一个已审核的二级分类。")
            category = db.execute("SELECT t.*,d.name tier1_name FROM standard_feature_tier2_categories t JOIN standard_feature_tier1_categories d USING(tier1_id) WHERE t.tier2_id=? AND t.review_status='approved'", (body.tier2_id,)).fetchone()
            if not category:
                raise HTTPException(422, "目标二级分类不存在或尚未审核通过。")
            mapped_ids = {row["standard_concept_id"] for row in rows if row["standard_concept_id"]}
            mapped_tier2 = {row["mapped_tier2_id"] for row in rows if row["mapped_tier2_id"]}
            if mapped_ids or (mapped_tier2 and mapped_tier2 != {body.tier2_id}):
                raise HTTPException(409, "来源组已有不同的人工分类映射，请先核对映射冲突。")

            matches = []
            for concept in db.execute("SELECT standard_concept_id,concept_name,tier2_id,review_status,source_type FROM standard_feature_concepts"):
                if _tag_group_name(concept["concept_name"]) == name:
                    matches.append(concept)
            if len(matches) > 1:
                raise HTTPException(409, "正式词库中已有多个同名概念，无法安全判断应复用哪一条。")
            concept_id = None
            if matches:
                concept = matches[0]
                if concept["tier2_id"] != body.tier2_id:
                    raise HTTPException(409, "同名正式标签已归属其他二级分类；不会重复创建或自动移动，请先处理现有概念。")
                if concept["review_status"] != "approved":
                    if concept["source_type"] != "author_self_tag":
                        raise HTTPException(409, "同名正式概念尚未审核通过；请先完成该概念自身的审核，避免作者来源操作覆盖其审核状态。")
                    db.execute("UPDATE standard_feature_concepts SET review_status='approved',updated_at=? WHERE standard_concept_id=?", (now, concept["standard_concept_id"]))
                concept_id = concept["standard_concept_id"]
            else:
                concept_id = "author_" + uuid.uuid4().hex[:20]
                db.execute("""INSERT INTO standard_feature_concepts
                    (standard_concept_id,source_dictionary,concept_name,document_scope,dimension,subcategory,
                     original_keywords,related_expressions_not_to_merge,applicability_rule,definition_field,
                     expanded_keywords,table_number,row_number,dictionary_version,created_at,updated_at,tier2_id,
                     description,applicability_genres,source_type,review_status)
                    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (concept_id,"author-self-tag-review",name,"",category["tier1_name"],category["name"],"","","", "","[]","","","author-self-v1",now,now,body.tier2_id,"","[]","author_self_tag","approved"))

            # Keep an audit snapshot, but do not create work-to-concept rows.
            evidence = [{"source_tag_id": row["source_tag_id"], "work_pk": row["work_pk"], "platform": row["platform"],
                         "raw_tag": row["raw_tag"], "original_block": row["original_block"], "normalized_text": row["normalized_text"],
                         "ordinal": row["ordinal"], "review_status": row["review_status"]} for row in rows]
            deleted = 0
            for row in rows:
                deleted += db.execute("DELETE FROM standard_feature_source_tags WHERE source_type='author_self_tag' AND source_tag_id=?", (row["source_tag_id"],)).rowcount
            if deleted != len(rows):
                raise HTTPException(409, "来源组在清理时发生变化，事务已回滚。")
            _audit(db, "author_tag_group", _author_tag_group_id(body.gender, name), "approved_and_cleaned",
                   {"normalized_name": name, "source_count": len(rows), "sources": evidence},
                   {"status": "approved", "standard_concept_id": concept_id, "tier1_id": category["tier1_id"],
                    "tier2_id": body.tier2_id, "source_count": len(rows), "work_count": len({row["work_pk"] for row in rows}),
                    "review_note": body.review_note.strip(), "work_relations_created": 0, "source_records_deleted": deleted})
            db.commit()
            return {"normalized_name": name, "status": "approved", "standard_concept_id": concept_id,
                    "source_count": len(rows), "work_count": len({row["work_pk"] for row in rows}),
                    "source_records_deleted": deleted, "work_relations_created": 0}

        old_statuses = {}
        for row in rows:
            old_statuses[row["review_status"]] = old_statuses.get(row["review_status"], 0) + 1
            if row["review_status"] == body.status:
                continue
            old = dict(row)
            db.execute("UPDATE standard_feature_source_tags SET review_status=? WHERE source_type='author_self_tag' AND source_tag_id=?", (body.status, row["source_tag_id"]))
            _audit(db, "source_tag", row["source_tag_id"], "review_status_changed", old,
                   {"review_status": body.status, "action_type": _review_action(row["review_status"], body.status), "review_note": body.review_note.strip()})
        _audit(db, "author_tag_group", _author_tag_group_id(body.gender, name), "review_status_changed",
               {"normalized_name": name, "statuses": old_statuses, "source_count": len(rows)},
               {"review_status": body.status, "source_count": len(rows), "review_note": body.review_note.strip(),
                "action_type": "review_undone" if body.status == "pending" else body.status})
        db.commit()
        return {"normalized_name": name, "review_status": body.status, "updated": len(rows), "source_count": len(rows)}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/sources/author-tags/group-history")
def author_tag_group_history(gender: str, normalized_name: str):
    db = _db()
    try:
        target = _author_tag_group_id(gender, normalized_name)
        events = []
        for entry in db.execute("SELECT audit_id,action,old_value,new_value,reviewer,created_at FROM standard_feature_tag_audit_log WHERE target_type='author_tag_group' AND target_id=? ORDER BY audit_id", (target,)):
            try: old = json.loads(entry["old_value"] or "{}")
            except (ValueError, TypeError): old = {}
            try: new = json.loads(entry["new_value"] or "{}")
            except (ValueError, TypeError): new = {}
            events.append({"audit_id": entry["audit_id"], "action": entry["action"], "action_type": new.get("action_type", entry["action"]),
                           "old_status": old.get("review_status", old.get("status")), "new_status": new.get("review_status", new.get("status")),
                           "review_note": new.get("review_note", ""), "source_count": new.get("source_count", old.get("source_count", 0)),
                           "reviewer": entry["reviewer"], "created_at": entry["created_at"]})
        return {"normalized_name": _tag_group_name(normalized_name), "items": events}
    finally:
        db.close()


@router.put("/sources/{source_tag_id}/mapping-group")
def map_source_tag_group(source_tag_id: int, body: SourceTagGroupMapping, gender: str):
    if body.tier2_id and body.standard_concept_id:
        raise HTTPException(422, "一次只能关联一个二级分类或三级标签。")
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        target = db.execute("SELECT * FROM standard_feature_source_tags WHERE source_tag_id=? AND source_type='platform_original_tag'", (source_tag_id,)).fetchone()
        if not target:
            raise HTTPException(404, "平台原始标签不存在。")
        rows = _source_tag_group_rows(db, "platform_original_tag", gender, target["normalized_text"] or target["raw_tag"])
        if source_tag_id not in {row["source_tag_id"] for row in rows}:
            raise HTTPException(409, "来源记录不属于所选性别频道。")
        if body.tier2_id and not db.execute("SELECT 1 FROM standard_feature_tier2_categories WHERE tier2_id=? AND review_status='approved'", (body.tier2_id,)).fetchone():
            raise HTTPException(422, "目标二级分类不存在或尚未审核。")
        if body.standard_concept_id and not db.execute("SELECT 1 FROM standard_feature_concepts c JOIN standard_feature_tier2_categories t USING(tier2_id) WHERE c.standard_concept_id=? AND c.review_status='approved' AND t.review_status='approved'", (body.standard_concept_id,)).fetchone():
            raise HTTPException(422, "目标三级标签不存在或尚未审核。")
        for row in rows:
            old = dict(row)
            db.execute("UPDATE standard_feature_source_tags SET mapped_tier2_id=?,standard_concept_id=?,mapping_status=? WHERE source_type='platform_original_tag' AND source_tag_id=?", (body.tier2_id, body.standard_concept_id, "mapped" if body.tier2_id or body.standard_concept_id else "unmapped", row["source_tag_id"]))
            _audit(db, "source_tag", row["source_tag_id"], "mapped", old, {**body.model_dump(), "gender": gender, "group_name": _tag_group_name(target["normalized_text"] or target["raw_tag"])})
        db.commit()
        return {"updated": len(rows), "gender": gender, "normalized_name": _tag_group_name(target["normalized_text"] or target["raw_tag"])}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.put("/tags/{concept_id}/review")
def review_author_promoted_concept(concept_id: str, body: ReviewInput):
    if body.status not in ALLOWED_STATUS:
        raise HTTPException(422, "审核状态无效。")
    db = _db()
    try:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM standard_feature_concepts WHERE standard_concept_id=?", (concept_id,)).fetchone()
        if not row or row["source_type"] != "author_self_tag":
            raise HTTPException(404, "作者自标来源的正式标签不存在。")
        old = dict(row)
        if row["review_status"] == body.status:
            db.commit()
            return {"standard_concept_id": concept_id, "review_status": body.status, "changed": False, "source_records_restored": 0}
        db.execute("UPDATE standard_feature_concepts SET review_status=?,updated_at=? WHERE standard_concept_id=?", (body.status, _now(), concept_id))
        _audit(db, "concept", concept_id, "review_status_changed", old,
               {"review_status": body.status, "action_type": _review_action(row["review_status"], body.status), "source_records_restored": 0})
        db.commit()
        return {"standard_concept_id": concept_id, "review_status": body.status, "changed": True, "source_records_restored": 0}
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


@router.get("/tags/{concept_id}/history")
def author_promoted_concept_history(concept_id: str):
    db = _db()
    try:
        row = db.execute("SELECT source_type FROM standard_feature_concepts WHERE standard_concept_id=?", (concept_id,)).fetchone()
        if not row or row["source_type"] != "author_self_tag":
            raise HTTPException(404, "作者自标来源的正式标签不存在。")
        events = []
        for entry in db.execute("SELECT audit_id,action,old_value,new_value,reviewer,created_at FROM standard_feature_tag_audit_log WHERE target_type='concept' AND target_id=? ORDER BY audit_id", (concept_id,)):
            try: old = json.loads(entry["old_value"] or "{}")
            except (ValueError, TypeError): old = {}
            try: new = json.loads(entry["new_value"] or "{}")
            except (ValueError, TypeError): new = {}
            events.append({"audit_id": entry["audit_id"], "action": entry["action"], "action_type": new.get("action_type", entry["action"]),
                           "old_status": old.get("review_status"), "new_status": new.get("review_status"), "review_note": new.get("review_note", ""),
                           "reviewer": entry["reviewer"], "created_at": entry["created_at"]})
        return {"standard_concept_id": concept_id, "items": events}
    finally:
        db.close()


@router.get("/sources/export.csv")
def export_source_tags(source_type: str = "author_self_tag", platform: str = "", genre: str = "", candidate_level: str = "", review_status: str = "", gender: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    items=[];offset=0
    while True:
        page=source_tags(source_type=source_type,platform=platform,genre=genre,candidate_level=candidate_level,review_status=review_status,gender=gender,q=q,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=offset)
        items.extend(page['items']);offset+=len(page['items'])
        if len(page['items'])<5000:break
    fields=("work_pk","title","platform_work_id","platform","gender","original_block","raw_tag","normalized_text","candidate_level","chinese_char_count","detection_confidence","review_status","ordinal","original_item","block_start","block_end","detection_method","review_description")
    out=io.StringIO();w=csv.writer(out);w.writerow(fields)
    for x in items:w.writerow([x.get(k) for k in fields])
    return Response(content="\ufeff"+out.getvalue(),media_type="text/csv; charset=utf-8",headers={"Content-Disposition":f"attachment; filename={source_type}.csv"})


@router.get("/sources/export.xlsx")
def export_source_tags_xlsx(source_type: str = "author_self_tag", platform: str = "", genre: str = "", candidate_level: str = "", review_status: str = "", gender: str = "", q: str = "", confidence: str = "", created_from: str = "", created_to: str = ""):
    try:
        from openpyxl import Workbook
    except ImportError as exc:
        raise HTTPException(503,"Excel 导出依赖 openpyxl 不可用。") from exc
    page=source_tags(source_type=source_type,platform=platform,genre=genre,candidate_level=candidate_level,review_status=review_status,gender=gender,q=q,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=0)
    items=list(page['items']);offset=len(items)
    while offset<page['total']:
        next_page=source_tags(source_type=source_type,platform=platform,genre=genre,candidate_level=candidate_level,review_status=review_status,q=q,gender=gender,confidence=confidence,created_from=created_from,created_to=created_to,limit=5000,offset=offset)
        items.extend(next_page['items']);offset+=len(next_page['items'])
    fields=("work_pk","title","platform_work_id","platform","gender","original_block","raw_tag","normalized_text","candidate_level","chinese_char_count","detection_confidence","review_status","ordinal","original_item","block_start","block_end","detection_method","review_description")
    wb=Workbook(write_only=True);ws=wb.create_sheet("作者自标标签")
    ws.append(list(fields))
    for item in items: ws.append([item.get(field) for field in fields])
    buffer=io.BytesIO();wb.save(buffer)
    return Response(content=buffer.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f"attachment; filename={source_type}.xlsx"})
