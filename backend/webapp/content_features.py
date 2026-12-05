"""Persistent, auditable two-level review for the male feature MVP."""
from __future__ import annotations
import csv, hashlib, json, sqlite3
from datetime import datetime, timezone
from pathlib import Path
from webapp import classification_data as cd
from novelscope_paths import BACKEND_ROOT, PROJECT_ROOT
from analysis.content_feature_library import retrieve_features
from analysis.content_feature_library import recommend_features as _recommend_features
ROOT=PROJECT_ROOT
REPORT=ROOT/"reports"/"male_content_features_mvp"
MIGRATION=BACKEND_ROOT/"database"/"migrations"/"content_features_phase2_v1.sql"
HISTORY_MIGRATION=BACKEND_ROOT/"database"/"migrations"/"recommendation_history_v1.sql"

def connect():
    db=sqlite3.connect(cd.DB_PATH, timeout=15); db.row_factory=sqlite3.Row; db.execute("PRAGMA foreign_keys=ON"); return db
def migrate():
    db=connect()
    try:
        db.executescript(MIGRATION.read_text(encoding="utf-8")); db.commit()
    finally: db.close()
def import_mvp():
    migrate(); db=connect(); counts={}
    try:
      db.execute("BEGIN IMMEDIATE")
      works=list(csv.DictReader((REPORT/"sample_works.csv").open(encoding="utf-8-sig",newline="")))
      feats=list(csv.DictReader((REPORT/"feature_library.csv").open(encoding="utf-8-sig",newline="")))
      rels=list(csv.DictReader((REPORT/"work_feature_relations.csv").open(encoding="utf-8-sig",newline="")))
      tags=list(csv.DictReader((REPORT/"platform_original_tags.csv").open(encoding="utf-8-sig",newline="")))
      stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
      for w in works:
        existing=db.execute("SELECT work_pk FROM works WHERE platform=? AND platform_work_id=?",(w["platform"],w["work_id"])).fetchone()
        if existing: continue
        db.execute("INSERT INTO works(platform,platform_work_id,title,gender,original_category,original_tags,description,first_imported_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",(w["platform"],w["work_id"],w["title"],"male",w["original_category"],w["original_tags"],"",stamp,stamp))
      for f in feats:
        db.execute("INSERT OR IGNORE INTO feature_entities(feature_key,feature_name,dimension,definition,judgment_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",(f["feature_id"],f["feature_name"],f["feature_dimension"],f.get("feature_description"),"pending",stamp,stamp))
      for r in rels:
        wp=db.execute("SELECT work_pk FROM works WHERE platform=? AND platform_work_id=?",(r["platform"],r["work_id"])).fetchone()
        if not wp: raise ValueError(f"Missing work {r['platform']}/{r['work_id']}")
        db.execute("INSERT OR IGNORE INTO feature_work_relations(work_pk,feature_key,evidence_text,source_type,source_feature_name,source_feature_value,judgment_status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",(wp[0],r["feature_id"],r.get("context_evidence") or r.get("evidence",""),r["source_type"],r["source_feature_name"],r["source_feature_value"],"pending",stamp,stamp))
      for t in tags:
        wp=db.execute("SELECT work_pk FROM works WHERE platform=? AND platform_work_id=?",(t["platform"],t["work_id"])).fetchone()
        if wp: db.execute("INSERT OR IGNORE INTO feature_original_tags(work_pk,original_tag,source_field,judgment_status) VALUES(?,?,?,?)",(wp[0],t["original_tag"],t["tag_source"],"pending"))
      counts={"works":db.execute("SELECT count(*) FROM works WHERE platform_work_id IN (SELECT platform_work_id FROM works)").fetchone()[0],"features":db.execute("SELECT count(*) FROM feature_entities").fetchone()[0],"relations":db.execute("SELECT count(*) FROM feature_work_relations").fetchone()[0],"tags":db.execute("SELECT count(*) FROM feature_original_tags").fetchone()[0]}
      db.commit(); return counts
    except: db.rollback(); raise
    finally: db.close()
def feature_list(status="pending",q="",dimension="",limit=100,offset=0):
    db=connect()
    try:
      where=["f.judgment_status=?"]; args=[status]
      if q: where.append("(f.feature_name LIKE ? OR f.feature_key LIKE ?)"); args += [f"%{q}%"]*2
      if dimension: where.append("f.dimension=?"); args.append(dimension)
      total=db.execute("SELECT count(*) FROM feature_entities f WHERE "+" AND ".join(where),args).fetchone()[0]
      rows=db.execute("SELECT f.*,count(DISTINCT r.work_pk) relation_count FROM feature_entities f LEFT JOIN feature_work_relations r ON r.feature_key=f.feature_key WHERE "+" AND ".join(where)+" GROUP BY f.feature_key ORDER BY f.feature_name LIMIT ? OFFSET ?",args+[limit,offset]).fetchall()
      return {"items":[dict(x) for x in rows],"total":total,"limit":limit,"offset":offset}
    finally: db.close()
def detail(key):
    db=connect()
    try:
      f=db.execute("SELECT * FROM feature_entities WHERE feature_key=?",(key,)).fetchone()
      if not f:return None
      rel=db.execute("SELECT r.*,w.platform,w.platform_work_id,w.title,w.description,w.original_category FROM feature_work_relations r JOIN works w USING(work_pk) WHERE r.feature_key=? ORDER BY w.title",(key,)).fetchall()
      logs=db.execute("SELECT * FROM feature_review_logs WHERE target_type='feature' AND target_id=? ORDER BY review_id DESC",(key,)).fetchall()
      return {"feature":dict(f),"relations":[dict(x) for x in rel],"history":[dict(x) for x in logs]}
    finally:db.close()
def review(kind,ident,action,reviewer,note=""):
    if kind not in ("feature","relation") or action not in ("approved","rejected"): raise ValueError("invalid review")
    db=connect(); stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
    try:
      db.execute("BEGIN IMMEDIATE"); table="feature_entities" if kind=="feature" else "feature_work_relations"; key="feature_key" if kind=="feature" else "relation_id"
      row=db.execute(f"SELECT judgment_status FROM {table} WHERE {key}=?",(ident,)).fetchone()
      if not row: raise LookupError("not found")
      old=row[0]; db.execute(f"UPDATE {table} SET judgment_status=?,updated_at=? WHERE {key}=?",(action,stamp,ident))
      db.execute("INSERT INTO feature_review_logs(target_type,target_id,action,old_status,new_status,reviewer,review_note,reviewed_at) VALUES(?,?,?,?,?,?,?,?)",(kind,str(ident),action,old,action,reviewer,note,stamp)); db.commit(); return {"target_type":kind,"target_id":ident,"old_status":old,"new_status":action}
    except:db.rollback();raise
    finally:db.close()
def history(limit=100):
    db=connect()
    try:return [dict(x) for x in db.execute("SELECT * FROM feature_review_logs ORDER BY review_id DESC LIMIT ?",(limit,))]
    finally:db.close()

def analytics(min_cooccurrence=1,dimension=""):
 db=connect()
 try:
  freq=db.execute("SELECT f.feature_key,f.feature_name,f.dimension,f.judgment_status,count(DISTINCT r.work_pk) work_count,group_concat(DISTINCT r.source_type) sources FROM feature_entities f JOIN feature_work_relations r USING(feature_key) WHERE f.judgment_status='approved' AND r.judgment_status='approved' GROUP BY f.feature_key ORDER BY work_count DESC").fetchall()
  pairs=db.execute("SELECT a.feature_key feature_a,b.feature_key feature_b,count(DISTINCT a.work_pk) work_count FROM feature_work_relations a JOIN feature_entities fa ON fa.feature_key=a.feature_key JOIN feature_work_relations b ON b.work_pk=a.work_pk AND b.feature_key>a.feature_key JOIN feature_entities fb ON fb.feature_key=b.feature_key WHERE a.judgment_status='approved' AND b.judgment_status='approved' AND fa.judgment_status='approved' AND fb.judgment_status='approved' AND (?='' OR fa.dimension=? OR fb.dimension=?) GROUP BY a.feature_key,b.feature_key HAVING work_count>=? ORDER BY work_count DESC",(dimension,dimension,dimension,min_cooccurrence)).fetchall()
  works=db.execute("SELECT count(*) FROM works WHERE work_pk IN (SELECT DISTINCT r.work_pk FROM feature_work_relations r JOIN feature_entities f USING(feature_key) WHERE r.judgment_status='approved' AND f.judgment_status='approved')").fetchone()[0]
  return {"approved_work_count":works,"frequency":[dict(x) for x in freq],"cooccurrence":[dict(x) for x in pairs],"scope":"仅统计实体和作品关系均已审核的数据；不代表全市场。"}
 finally:db.close()
def _snapshot_pair(db, genre="", work_pks=None):
 rows=db.execute("""WITH category_rows AS (
        SELECT a.platform,json_extract(a.normalized_json,'$.work_id') work_id,
          json_extract(a.classification_json,'$.unified_category_l1') category_l1,
          json_extract(a.classification_json,'$.unified_category_l2') category_l2,
          json_extract(a.classification_json,'$.classification_status') status,
          ROW_NUMBER() OVER(PARTITION BY a.platform,json_extract(a.normalized_json,'$.work_id') ORDER BY a.appearance_id DESC) rn
        FROM appearances a
        ), confirmed_category AS (
        SELECT platform,work_id,CASE WHEN status IN ('confirmed','confirmed_by_rule','confirmed_by_user','manual_confirmed','已确认','已匹配')
          THEN COALESCE(category_l1,category_l2) END unified_genre FROM category_rows WHERE rn=1
        )
        SELECT w.platform,w.work_pk,w.platform_work_id,w.title,w.original_category,
        COALESCE(cc.unified_genre,w.original_category) selected_genre,
        r.board_name,r.board_type,r.board_period,date(r.captured_at) captured_date
        FROM rank_appearances r JOIN works w USING(work_pk)
        LEFT JOIN confirmed_category cc ON cc.platform=w.platform AND cc.work_id=w.platform_work_id
        WHERE date(r.captured_at) IS NOT NULL
        ORDER BY w.platform,r.board_name,r.board_type,r.board_period,date(r.captured_at) DESC""").fetchall()
 groups={}
 allowed_work_pks=set(work_pks) if work_pks is not None else None
 for row in rows:
  if genre and str(row["selected_genre"] or "")!=genre:continue
  if allowed_work_pks is not None and row["work_pk"] not in allowed_work_pks:continue
  key=(row['platform'],row['board_name'],row['board_type'],row['board_period'])
  groups.setdefault(key,{}).setdefault(row['captured_date'],{})[row['work_pk']]=dict(row)
 candidates=[(key,dates) for key,dates in groups.items() if len(dates)>=2]
 if not candidates:return None
 key,dates=max(candidates,key=lambda x:max(x[1]))
 ordered=sorted(dates)
 return {"board":key,"older_date":ordered[-2],"newer_date":ordered[-1],"older":dates[ordered[-2]],"newer":dates[ordered[-1]]}


STRATEGY_RANK_CATEGORIES = {
    "heat": ("non_new_book",),
    "robust": ("non_new_book",),
    "innovation": ("non_new_book", "new_book"),
    "explore": ("new_book",),
}


def _ranked_creation_work_scope(db, work_pks, strategy):
    """Return strategy-approved rank works, deduplicated by local work_pk.

    rank_category is the imported business classification. A work present in
    both innovation sources appears once in work_pks and retains both source
    categories in work_categories.
    """
    categories = STRATEGY_RANK_CATEGORIES[strategy]
    scope = set(work_pks or ())
    if not scope:
        return {"categories": list(categories), "work_pks": set(), "work_categories": {}}
    category_marks = ",".join("?" for _ in categories)
    work_marks = ",".join("?" for _ in scope)
    rows = db.execute(
        f"SELECT DISTINCT ra.work_pk,ra.rank_category,ra.rank_appearance_id "
        f"FROM rank_appearances ra JOIN works w USING(work_pk) "
        f"WHERE ra.rank_category IN ({category_marks}) AND ra.work_pk IN ({work_marks})",
        (*categories, *sorted(scope)),
    ).fetchall()
    work_categories = {}
    for row in rows:
        work_categories.setdefault(row["work_pk"], set()).add(row["rank_category"])
    return {
        "categories": list(categories),
        "work_pks": set(work_categories),
        "work_categories": work_categories,
    }

def _snapshot_delta(db, relation_map, snapshot):
 old={(r['platform'],str(r['platform_work_id'])) for r in snapshot['older'].values()}
 new={(r['platform'],str(r['platform_work_id'])) for r in snapshot['newer'].values()}
 total_old=len(old);total_new=len(new);deltas={}
 for fid in {k[0] for k in relation_map}:
  support={(k[1],str(k[2])) for k in relation_map if k[0]==fid}
  before=len(old & support);after=len(new & support)
  deltas[fid]={"older_count":before,"newer_count":after,"older_rate":before/total_old if total_old else 0,
      "newer_rate":after/total_new if total_new else 0,"coverage_delta":after-before,
      "coverage_rate_delta":(after/total_new if total_new else 0)-(before/total_old if total_old else 0)}
 return {"deltas":deltas,"new_works":len(new-old),"left_works":len(old-new),"older_count":total_old,"newer_count":total_new}

def recommend(strategy,dimension="",limit=5,channel="all",test_mode=False,genre="",original_category="",*,require_scope=False,original_category_platform="",scope_work_pks=None):
 from itertools import combinations
 from analysis.recommendation_strategies import rank_candidates
 if strategy not in {"heat","robust","innovation","explore"}:raise ValueError("invalid strategy")
 scope="40 \u90e8\u7537\u9891 MVP \u8bd5\u9a8c\u6837\u672c\uff1b\u4e0d\u662f\u5168\u5e02\u573a\u7edf\u8ba1"
 def unavailable(reason,**extra):return {"strategy":strategy,"eligible":False,"test_mode":test_mode,"reason":reason,"recommendations":[],"scope":scope,**extra}
 if require_scope and (not channel or not genre or not original_category):
  return unavailable("频道、统一一级题材和作品原有分类必须全部指定。")
 if channel=="female":return unavailable("女频尚未开放正式素材推荐；当前阶段保留底层分类兼容。")
 if scope_work_pks is not None:
  scoped_work_pks={int(x) for x in scope_work_pks}
 elif channel in {"male","female"}:
  scoped_work_pks={x["work_pk"] for x in _creator_scope_works(channel,genre,original_category,original_category_platform)}
 elif channel=="all":
  scoped_work_pks={x["work_pk"] for gender in ("male","female")
                   for x in _creator_scope_works(gender,genre,original_category,original_category_platform)}
 else:scoped_work_pks=None
 statuses=("approved","pending") if test_mode else ("approved",)
 db=connect()
 try:
  allowed_gender="\u7537\u9891" if channel=="male" else "\u5973\u9891"
  approved_keys={r[0] for r in db.execute("SELECT feature_key FROM feature_entities WHERE judgment_status IN ("+",".join("?" for _ in statuses)+")",statuses)}
  query="""SELECT r.feature_key,r.work_pk,r.judgment_status relation_status,r.evidence_text,r.source_type,
   f.judgment_status feature_status,f.dimension feature_dimension,f.feature_name,
   w.platform,w.platform_work_id work_id,w.title,w.description,w.original_category,
   w.original_category selected_genre
   FROM feature_work_relations r JOIN feature_entities f ON f.feature_key=r.feature_key
   JOIN works w USING(work_pk)
   WHERE r.judgment_status IN ("""+",".join("?" for _ in statuses)+") AND f.judgment_status IN ("+",".join("?" for _ in statuses)+")"
  rank_scope=_ranked_creation_work_scope(db,scoped_work_pks,strategy)
  relations=[dict(r) for r in db.execute(query,(*statuses,*statuses))
             if r['feature_key'] in approved_keys
             and r['work_pk'] in rank_scope["work_pks"]
             and r['work_pk'] in (scoped_work_pks or set())]
 finally:db.close()
 # The database is authoritative for review eligibility. CSV rows provide the
 # original extracted evidence and may describe records before DB review.
 # Do not filter those rows by the CSV's extraction review_status here.
 rel_meta={(r["feature_id"],r["platform"],str(r["work_id"])):r for r in retrieve_features(REPORT,dimensions=[dimension] if dimension else None,review_statuses=("pending","approved","rejected"))["features"]}
 relation_map={}
 for r in relations:
  # Platform IDs are stored as TEXT in SQLite but the CSV reader yields their
  # original lexical form; normalize both sides to trimmed strings.
  meta=rel_meta.get((r['feature_key'],str(r['platform']).strip(),str(r['work_id']).strip()))
  # CSV is descriptive metadata only. DB feature/relation rows authorize use;
  # evidence and feature dimensions are taken from the current DB relationship.
  if (not dimension or r['feature_dimension']==dimension):
   meta=rel_meta.get((r['feature_key'],str(r['platform']).strip(),str(r['work_id']).strip()),{})
   relation_map[(r['feature_key'],r['platform'],str(r['work_id']))]={"feature_id":r['feature_key'],"feature_name":r['feature_name'],"feature_dimension":r['feature_dimension'],"feature_description":meta.get("feature_description",""),"platform":r['platform'],"work_id":str(r['work_id']),"evidence":r['evidence_text'] or "","source_type":r['source_type'],"review_status":r['relation_status'],"feature_status":r['feature_status'],"title":r['title'],"description":r['description'],"original_category":r['original_category'],"selected_genre":r['selected_genre'],"work_pk":r['work_pk']}
 if not rank_scope["work_pks"]:return unavailable("\u5f53\u524d\u7b5b\u9009\u8303\u56f4\u4e0b\u6307\u5b9a\u699c\u5355\u4f5c\u54c1\u4e0d\u8db3\u3002",rank_categories=rank_scope["categories"],ranked_unique_work_count=len(rank_scope["work_pks"]))
 if not relation_map:return unavailable("\u5f53\u524d\u6a21\u5f0f\u4e0b\u6ca1\u6709\u7b26\u5408\u5ba1\u6838\u72b6\u6001\u7684\u7279\u5f81\u4e0e\u4f5c\u54c1\u5173\u8054\u3002")
 ids=sorted({k[0] for k in relation_map}); features=[]
 for fid in ids:
  meta=next(v for k,v in relation_map.items() if k[0]==fid);support={(k[1],str(k[2])) for k in relation_map if k[0]==fid}
  features.append({"feature_key":fid,"feature_name":meta['feature_name'],"dimension":meta['feature_dimension'],"work_count":len(support),"supporting_work_ids":support,"supporting_works":sorted(support)})
 feature_by_id={f['feature_key']:f for f in features}; pairs=[]
 for left,right in combinations(features,2):
  overlap=len(left['supporting_work_ids'] & right['supporting_work_ids'])
  union=left['supporting_work_ids'] | right['supporting_work_ids']
  pairs.append({"features":[left,right],"direction":left['feature_name']+" + "+right['feature_name'],"cooccurrence_count":overlap,"coverage_rate":len(union)/max(1,len({(k[1],str(k[2])) for k in relation_map}))})
 sample_size=len(rank_scope["work_pks"])
 if strategy=="explore":
  ranked=sorted(pairs,key=lambda c:(-int(c.get("cooccurrence_count",0)),-sum(int(f.get("work_count",0)) for f in c["features"]),c.get("direction","")))
 else:ranked=rank_candidates(pairs,strategy,sample_size)
 if strategy=="robust":
  current_hot={(r["platform"],str(r["work_id"])) for r in relation_map.values()
               if r["work_pk"] in rank_scope["work_pks"]}
  for candidate in pairs:
   shared=candidate["features"][0]["supporting_work_ids"] & candidate["features"][1]["supporting_work_ids"] & current_hot
   candidate["stable_work_count"]=len(shared)
   candidate["stability_rate"]=len(shared)/max(1,len(current_hot))
  ranked=rank_candidates(pairs,"robust",sample_size)
 if strategy=="innovation" and not ranked:return unavailable("????????????????????????????????",sample_size=sample_size)
 outputs=[]
 for candidate in ranked[:limit]:
  rendered=[]; selected=set()
  for feature in candidate['features']:
   rendered.append({"feature_key":feature['feature_key'],"feature_name":feature['feature_name'],"dimension":feature['dimension'],"work_count":feature['work_count'],"coverage_rate":round(100*feature['work_count']/max(1,sample_size),2)})
   selected.update((feature['feature_key'],p,w) for p,w in feature['supporting_works'])
  works=[]
  for fid,platform,wid in sorted(selected):
   rel=relation_map.get((fid,platform,str(wid)))
   if rel:works.append({"title":rel['title'],"platform":platform,"platform_work_id":wid,"description":rel['description'] or "","evidence_text":rel['evidence'] or "","feature_name":rel['feature_name'],"dimension":rel['feature_dimension'],"channel":channel,"genre":rel['selected_genre'],"original_category":rel['original_category'],"feature_status":rel['feature_status'],"relation_status":rel['review_status'],"source_type":rel['source_type']})
  result={"direction":candidate["direction"],"topic":genre or dimension or "\u672a\u9650\u5b9a\u9898\u6750","strategy":strategy,"features":rendered,"coverage":len(set.intersection(*(f["supporting_work_ids"] for f in candidate["features"]))) if candidate["features"] else 0,"representative_works":works[:8],"rank_evidence":"\u7279\u5f81\u8986\u76d6\u4ec5\u8868\u793a\u5f53\u524d\u4f5c\u54c1\u6837\u672c\u8986\u76d6\uff0c\u4e0d\u4ee3\u8868\u699c\u5355\u8868\u73b0\u6216\u8bfb\u8005\u504f\u597d\u3002","reason":"\u4f9d\u636e\u6837\u672c\u5185\u7279\u5f81\u8986\u76d6\u4e0e\u5171\u73b0\u8ba1\u7b97\uff1b\u8bc1\u636e\u6765\u81ea\u5217\u51fa\u7684\u4f5c\u54c1\u5173\u8054\u3002","uncertainty":"\u8bd5\u9a8c\u6a21\u5f0f\u5305\u542b\u5f85\u5ba1\u6838\u6570\u636e\u3002\u6837\u672c\u6709\u9650\uff0c\u4e0d\u80fd\u5916\u63a8\u4e3a\u5e02\u573a\u89c4\u5f8b\u3002" if test_mode else "\u7ed3\u679c\u4ec5\u57fa\u4e8e\u5df2\u5ba1\u6838\u5173\u8054\uff0c\u6837\u672c\u6709\u9650\uff0c\u4e0d\u80fd\u5916\u63a8\u4e3a\u5e02\u573a\u89c4\u5f8b\u3002"}
  result["rank_categories"]=rank_scope["categories"]
  result["ranked_unique_work_count"]=len(rank_scope["work_pks"])
  if strategy=="robust":
   result["popular_board_evidence"]={"ranked_unique_works":len(current_hot),"supporting_pair_works":candidate["stable_work_count"],"scope":"\u4ec5\u5f53\u524d\u70ed\u95e8\u699c\u7b5b\u9009\u6837\u672c\uff0c\u672a\u4f7f\u7528\u5386\u53f2\u957f\u671f\u9a8c\u8bc1\u3002"}
   result["reason"]="\u6309\u5f53\u524d\u70ed\u95e8\u699c\u4f5c\u54c1\u53ca\u5176\u7279\u5f81\u5171\u73b0\u652f\u6301\u8ba1\u7b97\uff1b\u672a\u4f7f\u7528\u591a\u671f\u5386\u53f2\u6570\u636e\u3002"
  if strategy=="innovation":result["comparison"]={"basis":"Compares new-book and mature popular samples by support rate and co-occurrence. Single-work candidates are exploratory; low frequency alone is not treated as innovation.","cooccurrence_count":candidate["cooccurrence_count"],"validated":False}
  if strategy=="explore":result["source_note"]="\u672c\u7ed3\u679c\u4ec5\u6765\u81ea\u5f53\u524d\u65b0\u4e66\u699c\u6837\u672c\uff0c\u4e0d\u4ee3\u8868\u8fd1\u671f\u589e\u957f\u8d8b\u52bf\u3002"
  outputs.append(result)
 response={"strategy":strategy,"eligible":bool(outputs),"test_mode":test_mode,"reason":"" if outputs else "\u5f53\u524d\u7b5b\u9009\u4e0b\u6ca1\u6709\u53ef\u63a8\u8350\u7ec4\u5408\u3002","recommendations":outputs,"scope":scope,"sample_size":sample_size,"rank_categories":rank_scope["categories"],"ranked_unique_work_count":len(rank_scope["work_pks"])}
 return response

def writing_options(channel, genre="", original_category="", strategy="heat", test_mode=False, dimension="", original_category_platform="", include_recommendations=True, unified_subcategory_id="", mapping_version=""):
 """Return real, channel-scoped creation choices; original platform categories remain independent."""
 if channel not in {"male", "female"}: raise ValueError("invalid channel")
 if strategy not in {"heat","robust","innovation","explore"}: raise ValueError("invalid strategy")
 db=connect()
 try:
  all_scope=resolve_creation_work_scope(channel, include_ineligible=True)
  works=[w for w in all_scope if w["feature_eligible"]]
  mapping_context=None
  if unified_subcategory_id:
   from webapp.unified_categories import resolve_mapped_creation_scope
   mapping_context=resolve_mapped_creation_scope(channel,genre,unified_subcategory_id)
   if not mapping_version or mapping_version!=mapping_context["mapping_version"]: raise ValueError("mapping_version is missing or stale")
   if not mapping_context["enabled_for_creation"]: raise ValueError("creation is disabled for this channel")
   if original_category or original_category_platform: raise ValueError("mapped scope cannot be combined with legacy category fields")
   scoped=mapping_context["works"]
  else:
   scoped=[w for w in works
           if (not genre or w["unified_genre"]==genre)
           and (not original_category or w["original_category_value"]==original_category)
           and (not original_category_platform or w["original_category_platform"]==original_category_platform)]
  genre_options=sorted({w["unified_genre"] for w in works if w["unified_genre"]})
  direction_map={}
  for work in works:
   g=work["unified_genre"]
   if not g: continue
   group=direction_map.setdefault(g,{"genre":g,"eligible_work_count":0,"original_categories":{}})
   group["eligible_work_count"]+=1
   ident=(work["original_category_platform"],work["original_category_value"])
   if ident[1]:
    cat=group["original_categories"].setdefault(ident,{"platform":ident[0],"value":ident[1],"eligible_work_count":0})
    cat["eligible_work_count"]+=1
  direction_candidates=[{"genre":item["genre"],"eligible_work_count":item["eligible_work_count"],
      "original_categories":sorted(item["original_categories"].values(),key=lambda x:(x["platform"],x["value"]))}
      for item in sorted(direction_map.values(),key=lambda x:x["genre"])]
  categories=sorted({w["original_category_value"] for w in works
                     if w["unified_genre"]==genre and w["original_category_value"]}) if genre else []
  # Use the platform-native works field as the source of truth. The review
  # table is an optional derivative and can be incomplete; do not merge it.
  tags={}; tags_by_platform={}
  from analysis.descriptive import _analysis_tags
  for w in scoped:
   raw_tags=db.execute("SELECT original_tags FROM works WHERE work_pk=?",(w['work_pk'],)).fetchone()
   try: parsed=json.loads(raw_tags[0] or "[]") if raw_tags else []
   except (TypeError,ValueError): parsed=[]
   if not isinstance(parsed,list): parsed=[]
   work_tags=set(_analysis_tags(w['platform'],json.dumps(parsed,ensure_ascii=False)))
   tags_by_platform[w['work_pk']]={(w['platform'],key) for key in work_tags}
   for key in work_tags:
    identity=(w['platform'],key)
    item=tags.setdefault(identity,{"tag_id":f"{w['platform']}:{key}","name":key,"platform":w['platform'],"work_count":0,"platforms":set()});item['work_count']+=1;item['platforms'].add(w['platform'])
  feats=[]; standard_rows=[]; strategy_feature_rows=[]
  statuses=("approved","pending") if test_mode else ("approved",)
  if scoped:
   placeholders=','.join('?' for _ in scoped); st=','.join('?' for _ in statuses)
   feats=[{**dict(r),"feature_id":r["feature_key"],"feature_namespace":"legacy",
           "authorization_source":"manual_approved","source_dictionary":None,
           "auto_quality_status":None} for r in db.execute(f"""SELECT f.feature_key,f.feature_name,f.dimension,f.judgment_status,count(DISTINCT r.work_pk) work_count,
      group_concat(DISTINCT w.platform) platforms,group_concat(DISTINCT w.title) source_titles,
      (SELECT r2.evidence_text FROM feature_work_relations r2 WHERE r2.feature_key=f.feature_key AND r2.judgment_status IN ({st}) AND r2.work_pk IN ({placeholders}) AND trim(r2.evidence_text)<>'' LIMIT 1) evidence_text
      FROM feature_entities f JOIN feature_work_relations r USING(feature_key) JOIN works w USING(work_pk)
      WHERE f.judgment_status IN ({st}) AND r.judgment_status IN ({st}) AND w.work_pk IN ({placeholders})
      GROUP BY f.feature_key ORDER BY work_count DESC,f.feature_name""",(*statuses,*[w['work_pk'] for w in scoped],*statuses,*statuses,*[w['work_pk'] for w in scoped])).fetchall()]
   strategy_feature_rows=creation_feature_candidates(
       [w["work_pk"] for w in scoped], channel=channel, genre=genre,
       original_category_platform="" if mapping_context else original_category_platform,
       original_category_value="" if mapping_context else original_category,
       include_legacy=not bool(mapping_context), include_standard=True
   )
   standard_rows=[x for x in strategy_feature_rows if x["feature_namespace"]=="standard"]
   standard_groups={}
   for item in standard_rows:
    key=(item["feature_namespace"],item["feature_id"])
    group=standard_groups.setdefault(key,{**item,"work_count":0,"platforms":set(),"source_titles":set()})
    group["work_count"]+=1
    if item.get("platform"):group["platforms"].add(item["platform"])
    if item.get("title"):group["source_titles"].add(item["title"])
   for item in standard_groups.values():
    item["platforms"]=sorted(item["platforms"])
    item["source_titles"]=",".join(sorted(item["source_titles"])[:20])
    item["evidence_text"]=item.get("evidence_text") or ""
    feats.append(item)
 finally: db.close()
 tag_items=[{**v,"platforms":sorted(v['platforms'])} for v in sorted(tags.values(),key=lambda x:(-x['work_count'],x['name']))]
 visible_features=[item for item in feats if item.get("feature_namespace")=="standard"] if mapping_context else feats
 if not include_recommendations:
  return {"channel":channel,"genre_options":genre_options,"direction_candidates":direction_candidates,
   "original_categories":categories,"original_category_options":next((x["original_categories"] for x in direction_candidates if x["genre"]==genre),[]),
   **({"unified_subcategory_id":mapping_context["unified_subcategory_id"],"display_name":mapping_context["display_name"],"mapping_version":mapping_context["mapping_version"],"source_categories":mapping_context["source_categories"]} if mapping_context else {}),
   "sample_size":len(scoped),"original_tags":tag_items,"tag_recommendations":[],
   "strategy_recommendations":None,"recommendation_snapshot":None,
   "dimensions":sorted({f["dimension"] for f in visible_features}),"features":visible_features,
   "recommendation":None,"recommendation_legacy":True,
   "warning":"女频数据不足：当前七维特征库仅覆盖男频 MVP 样本。" if channel=="female" and not feats else ""}
 scoped_ids={w['work_pk'] for w in scoped}
 rec=recommend(strategy,dimension=dimension,channel=channel,test_mode=test_mode,genre=genre,original_category=original_category,require_scope=bool((genre or original_category) and not mapping_context),original_category_platform=original_category_platform,scope_work_pks=scoped_ids if mapping_context else None)
 rankdb=connect()
 try:rank_scope=_ranked_creation_work_scope(rankdb,scoped_ids,strategy)
 finally:rankdb.close()
 ranked_ids=rank_scope["work_pks"]
 ranked_categories=rank_scope["work_categories"]
 rank_counts={category:sum(category in cats for cats in ranked_categories.values()) for category in rank_scope["categories"]}
 snapshot_dates_by_work={wp:set() for wp in ranked_ids}
 latest_date_by_work={wp:"" for wp in ranked_ids}
 if ranked_ids:
  observation_db=connect()
  try:
   marks=",".join("?" for _ in ranked_ids)
   observation_rows=observation_db.execute(f"SELECT DISTINCT work_pk,date(captured_at) observed FROM rank_appearances WHERE work_pk IN ({marks}) AND date(captured_at) IS NOT NULL",tuple(ranked_ids)).fetchall()
  finally: observation_db.close()
  for row in observation_rows:
   snapshot_dates_by_work.setdefault(row["work_pk"],set()).add(row["observed"])
   latest_date_by_work[row["work_pk"]]=max(latest_date_by_work.get(row["work_pk"],""),row["observed"])
 def unavailable_pair(reason):
  return {"status":"insufficient_data","message":reason,"rank_categories":rank_scope["categories"],
          "ranked_unique_work_count":len(ranked_ids),"source_rank_work_counts":rank_counts,
          "tag_recommendations":[],"feature_recommendations":[]}
 if not ranked_ids:
  strategy_recommendations=unavailable_pair("?????????????????????")
 else:
  tag_support={}
  for work_pk,pairs in tags_by_platform.items():
   if work_pk not in ranked_ids: continue
   for pair in pairs:
    bundle=tag_support.setdefault(pair,{"works":set(),"by_category":{}})
    bundle["works"].add(work_pk)
    for category in ranked_categories.get(work_pk,()): bundle["by_category"].setdefault(category,set()).add(work_pk)
  tag_rank=[]
  for (platform,name),bundle in tag_support.items():
   count=len(bundle["works"]); by={c:len(bundle["by_category"].get(c,set())) for c in rank_scope["categories"]}
   new=by.get("new_book",0); mature=by.get("non_new_book",0)
   if strategy=="innovation": score=(new/(1+mature),new,-mature)
   elif strategy=="explore": score=(new,count)
   elif strategy=="robust": score=(len({day for wp in bundle["works"] for day in snapshot_dates_by_work.get(wp,set())}),count)
   else: score=(mature or count,count)
   reason={"heat":"Popular-list representative original tag","robust":"Prioritized by repeated snapshot dates; sparse history is marked limited evidence","innovation":"New-book feature relatively uncommon in mature popular works","explore":"Recent new-book appearance; single-work candidate for exploration"}[strategy]
   tag_rank.append((score,{"tag_id":f"{platform}:{name}","tag_name":name,"name":name,"platform":platform,"platforms":[platform],"support_count":count,"work_count":count,"coverage_rate":round(count/max(1,len(ranked_ids)),4),"source_rank_categories":sorted(c for c,n in by.items() if n),"source_rank_work_counts":by,"strategy":strategy,"recommendation_source":"original_tags","reason":reason,"period_count":len({day for wp in bundle["works"] for day in snapshot_dates_by_work.get(wp,set())}),"evidence_level":"limited" if count<3 or (strategy=="robust" and len({day for wp in bundle["works"] for day in snapshot_dates_by_work.get(wp,set())})<2) else "supported"}))
  tag_rank.sort(key=lambda x:(tuple(-v for v in x[0]),x[1]["platform"],x[1]["tag_name"]))
  selected_tags=[x[1] for x in tag_rank[:15]]
  feature_support={}
  for candidate in strategy_feature_rows:
   wp=candidate["work_pk"]
   if wp not in ranked_ids: continue
   key=(candidate["feature_namespace"],candidate["feature_id"])
   bundle=feature_support.setdefault(key,{"candidate":candidate,"works":set(),"by_category":{},"periods":set(),"latest":""})
   bundle["works"].add(wp)
   bundle["periods"].update(snapshot_dates_by_work.get(wp,set()))
   bundle["latest"]=max(bundle["latest"],latest_date_by_work.get(wp,""))
   for category in ranked_categories.get(wp,()): bundle["by_category"].setdefault(category,set()).add(wp)
  # Distinct observed rank dates provide persistence evidence, never eligibility thresholds.
  feature_rank=[]
  for (namespace,ident),bundle in feature_support.items():
   item=bundle["candidate"]; count=len(bundle["works"])
   by={c:len(bundle["by_category"].get(c,set())) for c in rank_scope["categories"]}
   new=by.get("new_book",0); mature=by.get("non_new_book",0); periods=len(bundle["periods"])
   if strategy=="heat": score=(mature or count, count)
   elif strategy=="robust": score=(periods,mature or count,count)
   elif strategy=="innovation": score=(new/(1+mature),new,-mature)
   else: score=(1 if new else 0,bundle["latest"],count)
   reasons={"heat":"Popular-work representative feature","robust":f"Observed in {periods} distinct snapshot periods" if periods>1 else "Limited observation-period evidence","innovation":"New-book feature relatively uncommon in mature popular works" if new and mature<=new else "New-book exploratory candidate; limited market evidence","explore":"Recent new-book feature; exploratory single-work candidate" if count==1 else "Recent new-book feature"}
   feature_rank.append((score,{"feature_id":ident,"feature_namespace":namespace,"feature_name":item["feature_name"],"dimension":item["dimension"],"source_dictionary":item.get("source_dictionary"),"support_count":count,"work_count":count,"coverage_rate":round(count/max(1,len(ranked_ids)),4),"source_rank_categories":sorted(c for c,n in by.items() if n),"source_rank_work_counts":by,"strategy":strategy,"authorization_source":item["authorization_source"],"recommendation_source":"standard_feature_relations" if namespace=="standard" else "legacy_approved_feature_relations","tier1_name":item.get("tier1_name"),"tier2_id":item.get("tier2_id"),"tier2_name":item.get("tier2_name"),"period_count":periods,"recommendation_reason":reasons[strategy],"evidence_level":"limited" if count<3 or (strategy=="robust" and periods<2) else "supported"}))
  if strategy=="explore": feature_rank.sort(key=lambda x:(-x[0][0],x[0][1]*-1 if isinstance(x[0][1],(int,float)) else x[0][1],-x[0][2],x[1]["feature_name"]))
  else: feature_rank.sort(key=lambda x:(tuple(-v for v in x[0]),x[1]["feature_name"]))
  # Select by tier2 first, one representative per tier2 before considering any additions.
  selected_features=[]; seen_tier2=set()
  for _,item in feature_rank:
   tier=item.get("tier2_id") or f"legacy:{item['dimension']}"
   if tier in seen_tier2: continue
   selected_features.append(item); seen_tier2.add(tier)
   if len(selected_features)>=6: break
  selected_identity={(x["feature_namespace"],x["feature_id"]) for x in selected_features}
  for _,item in feature_rank:
   if len(selected_features)>=6: break
   identity=(item["feature_namespace"],item["feature_id"])
   if identity in selected_identity or not item.get("tier2_id") or item["tier2_id"] not in seen_tier2: continue
   if item["support_count"]<2: continue
   candidate_bundle=feature_support[identity]["works"]
   sibling=next((feature_support[(x["feature_namespace"],x["feature_id"])]["works"] for x in selected_features if x.get("tier2_id")==item["tier2_id"]),set())
   union=candidate_bundle | sibling
   similarity=len(candidate_bundle & sibling)/max(1,len(union))
   # Keep an additional sibling only when its observed work evidence is distinct enough.
   if similarity<0.8:
    selected_features.append(item); selected_identity.add(identity)
  selected_tags=[x[1] for x in tag_rank[:15]]
  messages={"heat":"Ranked by popular-work support and diversity across tier-two categories.","robust":"Ranked by recurrence across observed snapshot dates; sparse evidence lowers confidence, not eligibility.","innovation":"Compares new-book and mature popular samples; sparse candidates remain exploratory, not market-validated.","explore":"Surfaces recent new-book features; a single appearance is an observation, not a trend claim."}
  strategy_recommendations={"status":"available" if (selected_tags or selected_features) else "insufficient_data","message":messages[strategy] if (selected_tags or selected_features) else "Appears in new-book lists and less often in mature popular works","rank_categories":rank_scope["categories"],"ranked_unique_work_count":len(ranked_ids),"source_rank_work_counts":rank_counts,"tag_recommendations":selected_tags,"feature_recommendations":selected_features}
 tag_recommendations=strategy_recommendations["tag_recommendations"]
 # This snapshot is a structural view of the already-computed strategy result;
 # it must not query or rerank recommendation candidates.
 dimension_groups={dimension:[] for dimension in STANDARD_CREATION_DIMENSIONS}
 for item in strategy_recommendations["feature_recommendations"]:
  if item.get("feature_namespace")=="standard" and item.get("dimension") in dimension_groups:
   dimension_groups[item["dimension"]].append(item)
 snapshot={
  "creation_context":{"channel":channel,"genre":genre,"original_category":original_category,
   "original_category_platform":original_category_platform,"strategy":strategy,
   **({"unified_subcategory_id":mapping_context["unified_subcategory_id"],"display_name":mapping_context["display_name"],"mapping_version":mapping_context["mapping_version"],"source_categories":mapping_context["source_categories"]} if mapping_context else {})},
  "sample_metadata":{"sample_size":len(scoped),"rank_scope":{"categories":list(rank_scope["categories"]),
   "ranked_unique_work_count":len(ranked_ids),"source_rank_work_counts":dict(rank_counts)},
   "strategy":strategy,"status":strategy_recommendations["status"],
   "unavailable_reason":strategy_recommendations.get("message","") if strategy_recommendations["status"]!="available" else ""},
  "original_tags":[{**item,"tag":item.get("tag",item.get("tag_name",item.get("name",""))),
   "support_count":item.get("support_count",item.get("work_count",0))}
   for item in strategy_recommendations["tag_recommendations"]],
  "standard_features":dimension_groups,
  "feature_recommendations":list(strategy_recommendations["feature_recommendations"]),
 }
 return {"channel":channel,"genre_options":genre_options,"direction_candidates":direction_candidates,"original_categories":categories,"original_category_options":next((x["original_categories"] for x in direction_candidates if x["genre"]==genre),[]),**({"unified_subcategory_id":mapping_context["unified_subcategory_id"],"display_name":mapping_context["display_name"],"mapping_version":mapping_context["mapping_version"],"source_categories":mapping_context["source_categories"]} if mapping_context else {}),"sample_size":len(scoped),"original_tags":tag_items,"tag_recommendations":tag_recommendations,"strategy_recommendations":strategy_recommendations,"recommendation_snapshot":snapshot,"dimensions":sorted({f['dimension'] for f in visible_features}),"features":visible_features,"recommendation":rec,"recommendation_legacy":True,"warning":"\u5973\u9891\u6570\u636e\u4e0d\u8db3\uff1a\u5f53\u524d\u4e03\u7ef4\u7279\u5f81\u5e93\u4ec5\u8986\u76d6\u7537\u9891 MVP \u6837\u672c\u3002" if channel=='female' and not feats else ""}

# The standard-concept taxonomy is deliberately a separate namespace from the
# legacy creator feature library. Keep these values aligned with the six
# dimensions currently represented in the Word concept catalog.
STANDARD_CREATION_DIMENSIONS = frozenset({
    "\u4e3b\u89d2\u4eba\u8bbe", "\u4eba\u7269\u5173\u7cfb", "\u6838\u5fc3\u8bbe\u5b9a",
    "\u5267\u60c5\u6a21\u5f0f", "\u6838\u5fc3\u51b2\u7a81", "\u60c5\u7eea\u5356\u70b9",
})


def _candidate_authorization_source(namespace, entity_status, relation_status, auto_quality_status):
    """Return the independent authorization source or a rejection code."""
    if namespace == "legacy":
        if entity_status == "approved" and relation_status == "approved":
            return "manual_approved"
        return "legacy_not_manually_approved"
    if namespace != "standard":
        return "unknown_feature_namespace"
    # Explicit human or independent QC rejection always overrides positive states.
    if relation_status == "rejected" or auto_quality_status == "rejected":
        return "rejected"
    if auto_quality_status == "auto_uncertain":
        return "auto_uncertain"
    if relation_status == "approved":
        return "manual_approved"
    # Auto acceptance is a formal authorization source in its own right; the
    # human review field remains independent and may still be pending.
    if auto_quality_status == "auto_accepted":
        return "auto_accepted"
    if relation_status == "pending" and auto_quality_status is None:
        return "legacy_null_quality"
    return "not_authorized"


def _standard_candidate_qualification(row, *, rejected_event=False):
    """Validate a standard relation without changing either review state."""
    if rejected_event:
        return False, "matching_rejected_qc_event"
    source = _candidate_authorization_source(
        "standard", row["relation_status"], row["relation_status"], row["auto_quality_status"]
    )
    if source not in {"manual_approved", "auto_accepted"}:
        return False, source
    if not row["concept_exists"]:
        return False, "missing_standard_concept"
    if row["concept_id"] != row["standard_concept_id"]:
        return False, "concept_relation_id_mismatch"
    if row["dimension"] not in STANDARD_CREATION_DIMENSIONS:
        return False, "invalid_dimension"
    if not row["source_dictionary"] or not row["document_scope"] or not row["applicability_rule"]:
        return False, "invalid_source_dictionary_or_scope"
    if not row["work_exists"]:
        return False, "missing_work"
    if row["relation_dictionary_version"] != row["concept_dictionary_version"]:
        return False, "dictionary_version_mismatch"
    if not row["dictionary_version_exists"]:
        return False, "unknown_dictionary_version"
    if not row["has_matching_relation_source"]:
        return False, "missing_matching_relation_source"
    if source == "auto_accepted":
        if not row["evidence_text"] or not row["description"]:
            return False, "missing_evidence_or_description"
        if (row["evidence_work_pk"] != row["work_pk"]
                or row["evidence_concept_id"] != row["standard_concept_id"]):
            return False, "evidence_relation_identity_mismatch"
        try:
            start, end = int(row["evidence_start"]), int(row["evidence_end"])
        except (TypeError, ValueError):
            return False, "invalid_evidence_offsets"
        if start < 0 or end <= start or row["description"][start:end] != row["evidence_text"]:
            return False, "evidence_span_mismatch"
        digest = hashlib.sha256(row["description"].encode("utf-8")).hexdigest()
        if digest.casefold() != str(row["source_description_hash"] or "").casefold():
            return False, "description_hash_mismatch"
    return True, source


def resolve_creation_work_scope(channel, genre="", original_category_platform="",
                                original_category_value="", *, include_ineligible=False):
    """Return one authoritative, read-only creation scope row per work_pk.

    Channel resolution and latest-snapshot selection are delegated to the shared
    classification view. This helper only applies channel-specific topic and
    classification eligibility rules; it never modifies classification data.
    """
    if channel not in {"male", "female"}:
        raise ValueError("invalid channel")
    from webapp import classification_data as cd
    matched_status = cd.dictionary()["statuses"]["matched"]
    allowed_statuses = {matched_status, "confirmed", "confirmed_by_rule",
                        "confirmed_by_user", "manual_confirmed", "已确认"}
    topic_path = "$.unified_category_l1" if channel == "male" else "$.unified_category_l2"
    class_db = cd._connect_export_readonly()
    try:
        base = cd._latest_work_classification_sql()
        rows = class_db.execute(
            "SELECT c.work_pk,c.platform,c.platform_work_id,c.title,c.original_category,"
            "c.gender,c.channel,c.channel_status,c.channel_source,c.appearance_id,"
            "json_extract(c.classification_json,'" + topic_path + "') unified_genre,"
            "json_extract(c.classification_json,'$.genre_status') topic_status,"
            "json_extract(c.classification_json,'$.classification_status') classification_status,"
            "json_extract(c.classification_json,'$.classification_state') classification_state "
            "FROM (" + base + ") c WHERE c.channel=?", (channel,)
        ).fetchall()
    finally:
        class_db.close()
    works = []
    for row in rows:
        work = dict(row)
        work["original_category_platform"] = work["platform"]
        work["original_category_value"] = work["original_category"]
        status = work["classification_status"]
        if channel == "female":
            # Female topic and relationship are independent dimensions. A topic with
            # explicit confirmation remains usable while the relationship awaits review.
            work["classification_eligible"] = bool(
                (work["unified_genre"] or "").strip()
                and work.get("topic_status") in {"confirmed", "confirmed_by_rule", "confirmed_by_user", "manual_confirmed"}
            )
        else:
            work["classification_eligible"] = status in allowed_statuses
        work["feature_eligible"] = bool(work["classification_eligible"] and
                                         work["channel_status"] != "conflict" and
                                         (work["unified_genre"] or "").strip() and
                                         (work["original_category_value"] or "").strip())
        if include_ineligible or work["feature_eligible"]:
            works.append(work)
    return [work for work in works
            if (not genre or work["unified_genre"] == genre)
            and (not original_category_value or
                 (work["original_category_value"] == original_category_value and
                  (not original_category_platform or
                   work["original_category_platform"] == original_category_platform)))]


def _creator_scope_works(channel, genre="", original_category="",
                          original_category_platform="", *, original_category_value=""):
    """Compatibility wrapper; an omitted category platform keeps legacy value matching."""
    value = original_category_value or original_category
    return resolve_creation_work_scope(
        channel, genre, original_category_platform, value
    )


def creation_feature_candidates(work_pks, *, channel, genre="",
                                 original_category_platform="", original_category_value="",
                                 include_legacy=True, include_standard=True,
                                 include_rejection_reasons=False):
    """Return qualified legacy and standard features in disjoint namespaces.

    ``work_pks`` is the caller's already authorized creator scope. Standard
    concept IDs remain unchanged and are never translated to legacy keys.
    When requested, the second return value counts exclusion reasons for audit.
    """
    scope = sorted({int(work_pk) for work_pk in (work_pks or [])})
    authorized_scope = {row["work_pk"] for row in resolve_creation_work_scope(
        channel, genre, original_category_platform, original_category_value
    )}
    scope = [work_pk for work_pk in scope if work_pk in authorized_scope]
    if not scope:
        return ([], {}) if include_rejection_reasons else []
    db = connect()
    candidates, rejected = [], {}
    marks = ",".join("?" for _ in scope)
    try:
        if include_legacy:
            rows = db.execute(f"""
                SELECT f.feature_key,f.feature_name,f.dimension,f.judgment_status entity_status,
                       r.work_pk,r.evidence_text,r.source_type,r.source_feature_name,
                       r.source_feature_value,r.judgment_status relation_status,
                       w.description,w.platform,w.platform_work_id,w.title
                FROM feature_work_relations r
                JOIN feature_entities f ON f.feature_key=r.feature_key
                JOIN works w ON w.work_pk=r.work_pk
                WHERE r.work_pk IN ({marks})
            """, scope).fetchall()
            for row in rows:
                auth = _candidate_authorization_source(
                    "legacy", row["entity_status"], row["relation_status"], None
                )
                if auth != "manual_approved":
                    rejected[auth] = rejected.get(auth, 0) + 1
                    continue
                candidates.append({
                    "feature_id": row["feature_key"], "feature_namespace": "legacy",
                    "feature_name": row["feature_name"], "dimension": row["dimension"],
                    "source_dictionary": None, "work_pk": row["work_pk"],
                    "evidence_text": row["evidence_text"] or "", "evidence_start": None,
                    "evidence_end": None, "source_type": row["source_type"],
                    "source_feature_name": row["source_feature_name"],
                    "source_feature_value": row["source_feature_value"],
                    "judgment_status": row["relation_status"], "auto_quality_status": None,
                    "authorization_source": "manual_approved", "platform": row["platform"],
                    "platform_work_id": row["platform_work_id"], "title": row["title"],
                    "description": row["description"] or "",
                })
        if include_standard:
            rows = db.execute(f"""
                SELECT r.relation_id,r.work_pk,r.standard_concept_id,r.judgment_status relation_status,
                       r.auto_quality_status,r.auto_quality_reason,
                       r.dictionary_version relation_dictionary_version,
                       r.recognition_source,r.matching_method,r.recognition_version,
                       c.standard_concept_id concept_id,c.concept_name,c.dimension,
                       c.source_dictionary,c.document_scope,c.applicability_rule,
                       c.tier2_id,t2.name tier2_name,t1.name tier1_name,
                       c.dictionary_version concept_dictionary_version,
                       CASE WHEN c.standard_concept_id IS NULL THEN 0 ELSE 1 END concept_exists,
                       CASE WHEN w.work_pk IS NULL THEN 0 ELSE 1 END work_exists,
                       w.description,w.platform,w.platform_work_id,w.title,
                       e.evidence_text,e.evidence_start,e.evidence_end,
                       e.source_description_hash,e.recognition_source evidence_source,
                       e.work_pk evidence_work_pk,e.standard_concept_id evidence_concept_id,
                       CASE WHEN v.dictionary_version IS NULL THEN 0 ELSE 1 END dictionary_version_exists,
                       CASE WHEN EXISTS (
                         SELECT 1 FROM standard_feature_relation_sources s
                         WHERE s.relation_id=r.relation_id
                           AND s.dictionary_version=r.dictionary_version
                           AND s.recognition_source=r.recognition_source
                           AND s.matching_method=r.matching_method
                           AND s.recognition_version=r.recognition_version
                       ) THEN 1 ELSE 0 END has_matching_relation_source,
                       CASE WHEN EXISTS (
                         SELECT 1 FROM standard_feature_auto_qc_events q
                         WHERE q.work_pk=r.work_pk
                           AND q.standard_concept_id=r.standard_concept_id
                           AND q.auto_quality_status='rejected'
                       ) THEN 1 ELSE 0 END matching_rejected_qc_event
                FROM standard_feature_relations r
                LEFT JOIN standard_feature_concepts c ON c.standard_concept_id=r.standard_concept_id
                LEFT JOIN standard_feature_tier2_categories t2 ON t2.tier2_id=c.tier2_id
                LEFT JOIN standard_feature_tier1_categories t1 ON t1.tier1_id=t2.tier1_id
                LEFT JOIN works w ON w.work_pk=r.work_pk
                LEFT JOIN standard_feature_evidence e ON e.relation_id=r.relation_id
                LEFT JOIN standard_feature_dictionary_versions v
                  ON v.dictionary_version=r.dictionary_version
                WHERE r.work_pk IN ({marks})
                ORDER BY r.relation_id,e.evidence_id
            """, scope).fetchall()
            grouped = {}
            for row in rows:
                grouped.setdefault(row["relation_id"], []).append(row)
            for key, evidence_rows in grouped.items():
                row = evidence_rows[0]
                auth = _candidate_authorization_source(
                    "standard", row["relation_status"], row["relation_status"], row["auto_quality_status"]
                )
                if auth == "auto_accepted":
                    checks = [(_standard_candidate_qualification(
                        evidence_row, rejected_event=bool(row["matching_rejected_qc_event"])
                    ), evidence_row) for evidence_row in evidence_rows]
                    valid = [(result, evidence_row) for result, evidence_row in checks if result[0]]
                    ok, reason = valid[0][0] if valid else checks[0][0]
                    if valid:
                        row = valid[0][1]
                else:
                    ok, reason = _standard_candidate_qualification(
                        row, rejected_event=bool(row["matching_rejected_qc_event"])
                    )
                if not ok:
                    rejected[reason] = rejected.get(reason, 0) + 1
                    continue
                # Multiple valid provenance records are kept intact for later
                # strategy/reporting use; no source or concept is collapsed.
                source_rows = [dict(x) for x in db.execute(
                    "SELECT recognition_source,matching_method,recognition_version,dictionary_version "
                    "FROM standard_feature_relation_sources WHERE relation_id=? "
                    "ORDER BY recognition_source,matching_method,recognition_version,dictionary_version",
                    (key,),
                ).fetchall()]
                candidates.append({
                    "feature_id": row["standard_concept_id"], "feature_namespace": "standard",
                    "feature_name": row["concept_name"], "dimension": row["dimension"],
                    "tier2_id": row["tier2_id"], "tier2_name": row["tier2_name"], "tier1_name": row["tier1_name"],
                    "source_dictionary": row["source_dictionary"], "work_pk": row["work_pk"],
                    "evidence_text": row["evidence_text"] or "",
                    "evidence_start": row["evidence_start"], "evidence_end": row["evidence_end"],
                    "source_type": row["recognition_source"], "source_records": source_rows,
                    "judgment_status": row["relation_status"],
                    "auto_quality_status": row["auto_quality_status"],
                    "auto_quality_reason": row["auto_quality_reason"],
                    "authorization_source": reason, "platform": row["platform"],
                    "platform_work_id": row["platform_work_id"], "title": row["title"],
                    "description": row["description"] or "",
                })
    finally:
        db.close()
    candidates.sort(key=lambda item: (item["feature_namespace"], item["feature_id"], item["work_pk"]))
    return (candidates, rejected) if include_rejection_reasons else candidates


def scoped_creation_feature_candidates(channel, genre="", original_category="", *,
                                       include_legacy=True, include_standard=True,
                                       include_rejection_reasons=False):
    """Resolve a creator scope and return its independently authorized features."""
    works = _creator_scope_works(channel, genre, original_category)
    return creation_feature_candidates(
        [work["work_pk"] for work in works], channel=channel, genre=genre,
        original_category_platform=works[0]["original_category_platform"] if works and original_category else "",
        original_category_value=original_category,
        include_legacy=include_legacy,
        include_standard=include_standard, include_rejection_reasons=include_rejection_reasons,
    )
def migrate_writing_works():
 db=connect()
 try: db.executescript((BACKEND_ROOT/"database"/"migrations"/"writing_works_v1.sql").read_text(encoding="utf-8"));db.commit()
 finally: db.close()

def save_writing_work(body):
 import json
 from datetime import datetime,timezone
 migrate_writing_works();db=connect();stamp=datetime.now(timezone.utc).isoformat(timespec="seconds")
 try:
  channel=body['channel']
  strategy={'hot':'heat','stable':'robust','innovative':'innovation','trend':'explore'}.get(body['strategy'],body['strategy'])
  body={**body,'channel':channel,'strategy':strategy}
  if not str(body.get('title') or '').strip() or not str(body.get('body') or '').strip(): raise ValueError('title and body are required')
  if body.get('channel') not in {'male','female'} or body.get('strategy') not in {'heat','robust','innovation','explore'} or not body.get('genre') or not body.get('original_category'): raise ValueError('invalid writing scope or strategy')
  configuration=dict(body.get('configuration') or {})
  if not isinstance(configuration.get('generation_metadata'),dict): configuration['generation_metadata']={}
  configuration['generation_metadata'].setdefault('generated_at',stamp)
  cur=db.execute("INSERT INTO writing_works(title,body,channel,genre,original_category,strategy,configuration_json,model_name,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?)",(body['title'].strip(),body['body'],body['channel'],body['genre'],body['original_category'],body['strategy'],json.dumps(configuration,ensure_ascii=False),body.get('model_name',''),stamp,stamp));db.commit();return get_writing_work(cur.lastrowid)
 finally:db.close()

def _writing_row(row):
 import json
 d=dict(row);d['configuration']=json.loads(d.pop('configuration_json'));d['character_count']=sum(not c.isspace() for c in d['body']);d['target_length']=d['configuration'].get('target_length');d['generation_metadata']=d['configuration'].get('generation_metadata',{});return d

def get_writing_work(ident):
 migrate_writing_works();db=connect()
 try:
  row=db.execute("SELECT * FROM writing_works WHERE work_id=?",(ident,)).fetchone();return _writing_row(row) if row else None
 finally:db.close()

def list_writing_works():
 migrate_writing_works();db=connect()
 try:return [_writing_row(r) for r in db.execute("SELECT * FROM writing_works ORDER BY updated_at DESC")]
 finally:db.close()

def update_writing_work(ident,body):
 from datetime import datetime,timezone
 import json
 migrate_writing_works();db=connect()
 try:
  if not str(body.get('title') or '').strip() or not str(body.get('body') or '').strip(): raise ValueError('title and body are required')
  old=db.execute("SELECT configuration_json,model_name FROM writing_works WHERE work_id=?",(ident,)).fetchone()
  if not old:return None
  configuration=body.get('configuration')
  model_name=body.get('model_name') or old['model_name']
  cur=db.execute("UPDATE writing_works SET title=?,body=?,configuration_json=?,model_name=?,updated_at=? WHERE work_id=?",(body['title'].strip(),body['body'],json.dumps(configuration,ensure_ascii=False) if configuration is not None else old['configuration_json'],model_name,datetime.now(timezone.utc).isoformat(timespec="seconds"),ident));db.commit();return get_writing_work(ident) if cur.rowcount else None
 finally:db.close()

def delete_writing_work(ident):
 migrate_writing_works();db=connect()
 try:
  cur=db.execute("DELETE FROM writing_works WHERE work_id=?",(ident,));db.commit();return cur.rowcount>0
 finally:db.close()

def resolve_final_creation_selections(payload, options):
 """Resolve user-confirmed tag and feature selections against scoped options.

 This is shared by Brief preview and generation so recommendations never get
 re-added as selected content after the user removes them.
 """
 requested_tags=payload.get("platform_original_tags",payload.get("original_tag_sources",[]))
 if not isinstance(requested_tags,list) or len(requested_tags)>15:
  raise ValueError("platform_original_tags must contain at most 15 selections")
 valid_tags={(x.get("platform"),x.get("name")):x for x in options.get("original_tags",[]) if x.get("name")}
 selected_tags=[]
 seen_tags=set()
 for item in requested_tags:
  if isinstance(item,str):
   matches=[identity for identity in valid_tags if identity[1]==item]
   if len(matches)>1: raise ValueError("original tag requires an unambiguous platform source")
   if not matches: raise ValueError("selected original tag is outside the current authorized scope")
   identity=matches[0]
  elif isinstance(item,dict):
   identity=(item.get("platform"),item.get("tag",item.get("name")))
  else: raise ValueError("invalid original tag identity")
  if identity not in valid_tags: raise ValueError("selected original tag is outside the current authorized scope")
  if identity in seen_tags: raise ValueError("duplicate selected original tag")
  seen_tags.add(identity)
  selected_tags.append({"platform":identity[0],"tag":identity[1]})

 requested_features=payload.get("selected_features",payload.get("features",[]))
 if not isinstance(requested_features,list) or len(requested_features)>12:
  raise ValueError("selected_features must contain at most 12 feature identities")
 candidates=options.get("features",[])
 by_identity={(x.get("feature_namespace") or "legacy",str(x.get("feature_id",x.get("feature_key")))):x for x in candidates}
 selected_features=[]
 seen_features=set()
 for item in requested_features:
  if not isinstance(item,dict): raise ValueError("invalid selected feature identity")
  namespace=item.get("feature_namespace") or ("legacy" if item.get("feature_key") is not None else None)
  ident=item.get("feature_id",item.get("feature_key"))
  identity=(namespace,str(ident)) if namespace in {"legacy","standard"} and ident is not None else None
  if identity not in by_identity: raise ValueError("selected feature is outside the current authorized scope")
  if identity in seen_features: raise ValueError("duplicate selected feature")
  seen_features.add(identity)
  candidate=by_identity[identity]
  selected_features.append({"feature_id":candidate.get("feature_id",candidate.get("feature_key")),
   "feature_namespace":namespace,"name":candidate.get("feature_name",candidate.get("name")),
   "dimension":candidate.get("dimension"),"tier1_name":candidate.get("tier1_name"),
   "tier2_id":candidate.get("tier2_id"),"tier2_name":candidate.get("tier2_name"),
   "source_dictionary":candidate.get("source_dictionary"),
   "authorization_source":candidate.get("authorization_source"),
   "support_count":candidate.get("work_count",candidate.get("support_count",0))})
 return selected_tags,selected_features

def create_brief(payload):
  def reconcile(nested, flat, key):
   if nested is not None and flat is not None and nested != flat:
    raise ValueError(f"conflicting nested and legacy Brief field: {key}")
   return nested if nested is not None else flat
  nested_context=payload.get("creation_context")
  flat_context={k:payload[k] for k in ("channel","genre","original_category","original_category_platform","strategy","target_length","dimension","test_mode","selected_dimensions","unified_subcategory_id","mapping_version","source_categories") if k in payload}
  context=reconcile(nested_context,flat_context if flat_context else None,"creation_context") or {}
  if nested_context is not None:
   for key,value in flat_context.items():
    if key in context and context[key] != value: raise ValueError(f"conflicting nested and legacy Brief field: creation_context.{key}")
  channel=context.get("channel","all");genre=context.get("genre","")
  original_category=context.get("original_category","");platform=context.get("original_category_platform","")
  dimension=context.get("dimension","");strategy=context.get("strategy","heat");test_mode=bool(context.get("test_mode"))
  mapped_id=context.get("unified_subcategory_id","")
  options=writing_options(channel,genre,original_category,strategy,test_mode,dimension,platform,include_recommendations=False,unified_subcategory_id=mapped_id,mapping_version=context.get("mapping_version","")) if channel in {"male","female"} and genre and (original_category or mapped_id) else {"original_tags":[],"features":[],"sample_size":0,"recommendation_snapshot":None}
  if mapped_id and context.get("source_categories") and context["source_categories"]!=options.get("source_categories"):
   raise ValueError("mapping source categories changed; refresh Options")
  nested_selection=payload.get("final_selection")
  flat_selection={"platform_original_tags":payload.get("platform_original_tags",payload.get("original_tag_sources",[])),"selected_features":payload.get("selected_features",payload.get("features",[]))}
  if nested_selection is not None:
   nested_tags=nested_selection.get("platform_original_tags",[]);nested_features=nested_selection.get("selected_features",[])
   if ("platform_original_tags" in payload or "original_tag_sources" in payload) and nested_tags != flat_selection["platform_original_tags"]: raise ValueError("conflicting nested and legacy Brief field: final_selection.platform_original_tags")
   if ("selected_features" in payload or "features" in payload) and nested_features != flat_selection["selected_features"]: raise ValueError("conflicting nested and legacy Brief field: final_selection.selected_features")
   selection={"platform_original_tags":nested_tags,"selected_features":nested_features}
  else: selection=flat_selection
  selected_tags,selected_features=resolve_final_creation_selections(selection,options)
  selected_dimensions=context.get("selected_dimensions",payload.get("selected_dimensions",[])) or list(dict.fromkeys(x["dimension"] for x in selected_features if x.get("dimension")))
  target_length=context.get("target_length",1500)
  prompt=reconcile(payload.get("user_prompt"),payload.get("user_requirements"),"user_prompt") or ""
  snapshot=payload.get("recommendation_snapshot") or options.get("recommendation_snapshot")
  creation_context={"channel":channel,"genre":genre,"original_category":original_category,"original_category_platform":platform,"strategy":strategy,"target_length":target_length,"dimension":dimension,"selected_dimensions":selected_dimensions,"test_mode":test_mode}
  if mapped_id:
   creation_context.update({"unified_subcategory_id":mapped_id,"mapping_version":options.get("mapping_version"),"display_name":options.get("display_name"),"source_categories":options.get("source_categories",[])})
  final_selection={"platform_original_tags":selected_tags,"selected_features":selected_features,"selected_dimensions":selected_dimensions}
  structured={"creation_context":creation_context,"recommendation_snapshot":snapshot,"final_selection":final_selection,"user_prompt":prompt}
  # Keep market_evidence's legacy object shape; it now explicitly says this Brief did not rerun market ranking.
  legacy_evidence={"eligible":False,"reason":"Brief validates selections only; market ranking is provided by Options.","recommendations":[],"legacy_compatibility":True}
  return {"creation_context":creation_context,"recommendation_snapshot":snapshot,"final_selection":final_selection,"user_prompt":prompt,"structured_brief":structured,"validation":{"authorized":True,"sample_size":options.get("sample_size",0)},"goal":{"channel":channel,"genre":genre,"original_category":original_category,"original_category_platform":platform,"dimension":dimension,"selected_dimensions":selected_dimensions,"strategy":strategy,"test_mode":test_mode,"target_length":target_length,"user_requirements":prompt},"market_evidence":legacy_evidence,"content_direction":[],"platform_original_tags":[f"{x['platform']} · {x['tag']}" for x in selected_tags],"platform_original_tag_sources":selected_tags,"selected_features":selected_features,"market_evidence_note":"Recommendation snapshot is provenance only; authorization is rechecked against the current scope.","creative_guidance":"Use the user's confirmed selections and prompt.","differentiation":"User prompt guides differentiation.","risks":["Sample coverage is not market preference."],"data_scope":"Current direction authorization scope","format":"markdown-ready"}

def migrate_history():
 db=connect()
 try:db.executescript(HISTORY_MIGRATION.read_text(encoding="utf-8"));db.commit()
 finally:db.close()
def save_recommendation(channel,genre,strategy,filters,result,brief="",test_mode=False):
 import json
 from datetime import datetime,timezone
 if channel not in {"male","female","all"} or strategy not in {"heat","robust","innovation","explore"}:raise ValueError("invalid channel or strategy")
 if not isinstance(result,dict) or not isinstance(filters,dict) or len(json.dumps(result,ensure_ascii=False))>2_000_000:raise ValueError("invalid or oversized snapshot")
 migrate_history(); db=connect()
 try:
  cur=db.execute("INSERT INTO recommendation_history(created_at,channel,selected_genre,strategy,filters_json,result_json,brief_content,data_scope,strategy_version,test_mode) VALUES(?,?,?,?,?,?,?,?,?,?)",(datetime.now(timezone.utc).isoformat(timespec="seconds"),channel,genre,strategy,json.dumps(filters,ensure_ascii=False),json.dumps(result,ensure_ascii=False),brief,str(result.get("scope") or "40 部男频 MVP 试验样本；不是全市场统计"),"phase4-rules-v2",int(bool(test_mode))))
  db.commit();return get_recommendation(cur.lastrowid)
 finally:db.close()
def _history_row(row):
 import json
 d=dict(row);d["filters"]=json.loads(d.pop("filters_json"));d["result"]=json.loads(d.pop("result_json"));d["test_mode"]=bool(d["test_mode"]);return d
def list_recommendations(limit=50):
 migrate_history();db=connect()
 try:
  rows=db.execute("SELECT recommendation_id,created_at,channel,selected_genre,strategy,brief_content,data_scope,strategy_version,test_mode,result_json FROM recommendation_history ORDER BY recommendation_id DESC LIMIT ?",(limit,)).fetchall()
  return [{**dict(r),"direction_count":len(json.loads(r["result_json"]).get("recommendations",[]))} for r in rows]
 finally:db.close()
def get_recommendation(ident):
 migrate_history();db=connect()
 try:
  row=db.execute("SELECT * FROM recommendation_history WHERE recommendation_id=?",(ident,)).fetchone();return _history_row(row) if row else None
 finally:db.close()
def delete_recommendation(ident):
 db=connect()
 try:db.execute("BEGIN IMMEDIATE");cur=db.execute("DELETE FROM recommendation_history WHERE recommendation_id=?",(ident,));db.commit();return cur.rowcount>0
 except:db.rollback();raise
 finally:db.close()
def dashboard_features():
 db=connect()
 try:
  f=db.execute("SELECT count(*) total,sum(judgment_status='approved') approved,sum(judgment_status='pending') pending FROM feature_entities").fetchone(); rel=db.execute("SELECT count(DISTINCT work_pk) n FROM feature_work_relations").fetchone()[0];hist=db.execute("SELECT strategy,count(*) n FROM recommendation_history GROUP BY strategy").fetchall() if db.execute("SELECT 1 FROM sqlite_master WHERE name='recommendation_history'").fetchone() else []; recent=db.execute("SELECT recommendation_id,created_at,selected_genre,strategy,test_mode,brief_content FROM recommendation_history ORDER BY recommendation_id DESC LIMIT 5").fetchall() if hist else []
  return {"features":dict(f),"relation_work_count":rel,"strategy_counts":[dict(x) for x in hist],"recent_recommendations":[dict(x) for x in recent]}
 finally:db.close()
