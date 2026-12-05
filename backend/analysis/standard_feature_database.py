"""Versioned, batch-aware standard feature database for isolated SQLite imports."""
from __future__ import annotations
import hashlib,json,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from typing import Iterable
from webapp.classification_data import DB_PATH
from novelscope_paths import PROJECT_ROOT

SCHEMA_SQL=PROJECT_ROOT/'AUDIT_PHASE6'/'STANDARD_FEATURE_DATABASE_MIGRATION.sql'
SCHEMA="""
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS standard_feature_concepts(
 standard_concept_id TEXT PRIMARY KEY, source_dictionary TEXT NOT NULL, concept_name TEXT NOT NULL,
 document_scope TEXT NOT NULL DEFAULT '', dimension TEXT NOT NULL, subcategory TEXT NOT NULL DEFAULT '',
 original_keywords TEXT NOT NULL, related_expressions_not_to_merge TEXT NOT NULL DEFAULT '',
 applicability_rule TEXT NOT NULL DEFAULT '', definition_field TEXT NOT NULL DEFAULT '',
 expanded_keywords TEXT NOT NULL DEFAULT '[]', table_number TEXT NOT NULL DEFAULT '', row_number TEXT NOT NULL DEFAULT '',
 dictionary_version TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS standard_feature_dictionary_versions(
 dictionary_version TEXT PRIMARY KEY, source_sha256 TEXT NOT NULL, imported_at TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS idx_standard_concepts_dimension ON standard_feature_concepts(dimension,source_dictionary);
CREATE TABLE IF NOT EXISTS standard_feature_relations(
 relation_id INTEGER PRIMARY KEY, work_pk INTEGER NOT NULL, standard_concept_id TEXT NOT NULL,
 recognition_source TEXT NOT NULL, matching_method TEXT NOT NULL, recognition_version TEXT NOT NULL,
 dictionary_version TEXT NOT NULL, judgment_status TEXT NOT NULL CHECK(judgment_status IN ('pending','approved','rejected')),
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 auto_quality_status TEXT CHECK(auto_quality_status IN ('auto_accepted','auto_uncertain','rejected')),
 auto_quality_reason TEXT NOT NULL DEFAULT '', UNIQUE(work_pk,standard_concept_id),
 FOREIGN KEY(work_pk) REFERENCES works(work_pk),
 FOREIGN KEY(standard_concept_id) REFERENCES standard_feature_concepts(standard_concept_id));
CREATE INDEX IF NOT EXISTS idx_standard_rel_status ON standard_feature_relations(judgment_status,standard_concept_id);
CREATE INDEX IF NOT EXISTS idx_standard_rel_work ON standard_feature_relations(work_pk);
CREATE TABLE IF NOT EXISTS standard_feature_relation_sources(
 relation_id INTEGER NOT NULL, recognition_source TEXT NOT NULL, matching_method TEXT NOT NULL,
 recognition_version TEXT NOT NULL, dictionary_version TEXT NOT NULL, created_at TEXT NOT NULL,
 PRIMARY KEY(relation_id,recognition_source,matching_method,recognition_version,dictionary_version),
 FOREIGN KEY(relation_id) REFERENCES standard_feature_relations(relation_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS standard_feature_evidence(
 evidence_id INTEGER PRIMARY KEY, relation_id INTEGER NOT NULL, work_pk INTEGER NOT NULL,
 standard_concept_id TEXT NOT NULL, evidence_text TEXT NOT NULL, evidence_start INTEGER NOT NULL,
 evidence_end INTEGER NOT NULL, source_description_hash TEXT NOT NULL,
 recognition_source TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(relation_id,evidence_start,evidence_end,evidence_text),
 FOREIGN KEY(work_pk) REFERENCES works(work_pk),
 FOREIGN KEY(relation_id) REFERENCES standard_feature_relations(relation_id) ON DELETE CASCADE,
 FOREIGN KEY(standard_concept_id) REFERENCES standard_feature_concepts(standard_concept_id));
CREATE TABLE IF NOT EXISTS standard_feature_review_logs(
 review_id INTEGER PRIMARY KEY, relation_id INTEGER NOT NULL, old_status TEXT NOT NULL,
 new_status TEXT NOT NULL CHECK(new_status IN ('approved','rejected','pending')),
 reviewer TEXT NOT NULL, review_note TEXT NOT NULL DEFAULT '', reviewed_at TEXT NOT NULL,
 FOREIGN KEY(relation_id) REFERENCES standard_feature_relations(relation_id));
CREATE TRIGGER IF NOT EXISTS prevent_standard_review_log_update BEFORE UPDATE ON standard_feature_review_logs
 BEGIN SELECT RAISE(ABORT,'standard feature review history is append-only'); END;
CREATE TRIGGER IF NOT EXISTS prevent_standard_review_log_delete BEFORE DELETE ON standard_feature_review_logs
 BEGIN SELECT RAISE(ABORT,'standard feature review history is append-only'); END;
CREATE TABLE IF NOT EXISTS standard_feature_import_batches(
 batch_id TEXT PRIMARY KEY, payload_sha256 TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('started','complete','failed','rolled_back')),
 created_at TEXT NOT NULL, completed_at TEXT, error_text TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS standard_feature_batch_concepts(
 batch_id TEXT NOT NULL, standard_concept_id TEXT NOT NULL, inserted_by_batch INTEGER NOT NULL,
 PRIMARY KEY(batch_id,standard_concept_id), FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS standard_feature_batch_works(
 batch_id TEXT NOT NULL, work_pk INTEGER NOT NULL,
 PRIMARY KEY(batch_id,work_pk),
 FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE,
 FOREIGN KEY(work_pk) REFERENCES works(work_pk));
CREATE TABLE IF NOT EXISTS standard_feature_batch_relations(
 batch_id TEXT NOT NULL, work_pk INTEGER NOT NULL, standard_concept_id TEXT NOT NULL, inserted_by_batch INTEGER NOT NULL,
 PRIMARY KEY(batch_id,work_pk,standard_concept_id), FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS standard_feature_batch_sources(
 batch_id TEXT NOT NULL, work_pk INTEGER NOT NULL, standard_concept_id TEXT NOT NULL,
 recognition_source TEXT NOT NULL, matching_method TEXT NOT NULL, recognition_version TEXT NOT NULL,dictionary_version TEXT NOT NULL,
 inserted_by_batch INTEGER NOT NULL, PRIMARY KEY(batch_id,work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,dictionary_version),
 FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS standard_feature_batch_evidence(
 batch_id TEXT NOT NULL, work_pk INTEGER NOT NULL, standard_concept_id TEXT NOT NULL,
 evidence_start INTEGER NOT NULL, evidence_end INTEGER NOT NULL, evidence_text TEXT NOT NULL, inserted_by_batch INTEGER NOT NULL,
 PRIMARY KEY(batch_id,work_pk,standard_concept_id,evidence_start,evidence_end,evidence_text),
 FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
CREATE TABLE IF NOT EXISTS standard_feature_auto_qc_events(
 event_id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, work_pk INTEGER, standard_concept_id TEXT NOT NULL DEFAULT '',
 dimension TEXT NOT NULL DEFAULT '', auto_quality_status TEXT NOT NULL CHECK(auto_quality_status='rejected'),
 auto_quality_reason TEXT NOT NULL, recognition_source TEXT NOT NULL DEFAULT '', matching_method TEXT NOT NULL DEFAULT '',
 evidence_text TEXT NOT NULL DEFAULT '', evidence_start INTEGER, evidence_end INTEGER, created_at TEXT NOT NULL,
 FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
CREATE INDEX IF NOT EXISTS idx_standard_auto_qc_batch ON standard_feature_auto_qc_events(batch_id,auto_quality_status);
"""

def migration_sql():
 body=SCHEMA.strip()
 if body.startswith('PRAGMA foreign_keys=ON;'):
  body=body[len('PRAGMA foreign_keys=ON;'):].lstrip()
 return 'PRAGMA foreign_keys=ON;\nBEGIN IMMEDIATE;\n'+body+'\nCREATE INDEX IF NOT EXISTS idx_standard_rel_auto_quality ON standard_feature_relations(auto_quality_status,standard_concept_id);\nCOMMIT;\n'

SOURCE_MAP={'author_leading_tag_exact':'author_tag_exact','author_tag_semantic':'author_tag_semantic',
 'word_local_after_author_tags':'word_local','word_original_keyword':'word_local','approved_ai_expansion':'word_expanded',
 'deepseek_fallback':'deepseek_fallback'}
def now():return datetime.now(timezone.utc).isoformat(timespec='seconds')
def connect(path):
 db=sqlite3.connect(Path(path));db.row_factory=sqlite3.Row;db.execute('PRAGMA foreign_keys=ON');return db

def ensure_auto_quality_schema(db):
 """Apply the additive auto-QC schema to an authorized target connection."""
 columns={r[1] for r in db.execute("PRAGMA table_info('standard_feature_relations')")}
 if 'auto_quality_status' not in columns:
  db.execute("ALTER TABLE standard_feature_relations ADD COLUMN auto_quality_status TEXT CHECK(auto_quality_status IN ('auto_accepted','auto_uncertain','rejected'))")
 if 'auto_quality_reason' not in columns:
  db.execute("ALTER TABLE standard_feature_relations ADD COLUMN auto_quality_reason TEXT NOT NULL DEFAULT ''")
 db.executescript("""
 CREATE TABLE IF NOT EXISTS standard_feature_auto_qc_events(
  event_id INTEGER PRIMARY KEY, batch_id TEXT NOT NULL, work_pk INTEGER, standard_concept_id TEXT NOT NULL DEFAULT '',
  dimension TEXT NOT NULL DEFAULT '', auto_quality_status TEXT NOT NULL CHECK(auto_quality_status='rejected'),
  auto_quality_reason TEXT NOT NULL, recognition_source TEXT NOT NULL DEFAULT '', matching_method TEXT NOT NULL DEFAULT '',
  evidence_text TEXT NOT NULL DEFAULT '', evidence_start INTEGER, evidence_end INTEGER, created_at TEXT NOT NULL,
  FOREIGN KEY(batch_id) REFERENCES standard_feature_import_batches(batch_id) ON DELETE CASCADE);
 CREATE INDEX IF NOT EXISTS idx_standard_rel_auto_quality ON standard_feature_relations(auto_quality_status,standard_concept_id);
 CREATE INDEX IF NOT EXISTS idx_standard_auto_qc_batch ON standard_feature_auto_qc_events(batch_id,auto_quality_status);
 """)

def init_database(path):
 p=Path(path).resolve()
 if p==Path(DB_PATH).resolve():raise ValueError('refusing to initialize the formal database')
 db=connect(p)
 try:db.executescript(SCHEMA);ensure_auto_quality_schema(db);db.commit()
 finally:db.close()
 return p

def payload_hash(concepts,records,descriptions=None,sample_work_pks=None):
 desc_hashes={str(k):hashlib.sha256(str(v).encode('utf-8')).hexdigest() for k,v in (descriptions or {}).items()}
 raw=json.dumps({'concepts':concepts,'records':records,'description_hashes':desc_hashes,
                 'sample_work_pks':sorted(int(x) for x in (sample_work_pks or []))},ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')
 return hashlib.sha256(raw).hexdigest().upper()

def _log_auto_rejection(db,batch_id,record,reason,stamp):
 try: work_pk=int(record.get('work_pk'))
 except (TypeError,ValueError): work_pk=None
 try: start=int(record.get('evidence_start')) if record.get('evidence_start') is not None else None
 except (TypeError,ValueError): start=None
 try: end=int(record.get('evidence_end')) if record.get('evidence_end') is not None else None
 except (TypeError,ValueError): end=None
 db.execute('INSERT INTO standard_feature_auto_qc_events(batch_id,work_pk,standard_concept_id,dimension,auto_quality_status,auto_quality_reason,recognition_source,matching_method,evidence_text,evidence_start,evidence_end,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
  (batch_id,work_pk,str(record.get('standard_concept_id') or ''),str(record.get('dimension') or ''),'rejected',str(reason),str(record.get('recognition_source') or ''),str(record.get('matching_method') or ''),str(record.get('evidence_text') or ''),start,end,stamp))

def import_batch(path, batch_id:str, concepts:list[dict], records:list[dict], descriptions:dict[str,str],
                 existing_work_pks:set[int], *, sample_work_pks:set[int]|None=None, formal_path=DB_PATH,
                 allow_formal:bool=False):
 target=Path(path).resolve()
 if target==Path(formal_path).resolve() and not allow_formal:raise ValueError('refusing to import into formal database without explicit authorization')
 sample_work_pks=set(sample_work_pks if sample_work_pks is not None else (int(r['work_pk']) for r in records))
 ph=payload_hash(concepts,records,descriptions,sample_work_pks);stamp=now();db=connect(target)
 try:
  db.executescript(SCHEMA)
  ensure_auto_quality_schema(db)
  previous=db.execute('SELECT * FROM standard_feature_import_batches WHERE batch_id=?',(batch_id,)).fetchone()
  if previous and previous['status']=='complete' and previous['payload_sha256']==ph:
   return {'batch_id':batch_id,'status':'complete','idempotent_replay':True,**batch_counts(db)}
  if previous and previous['payload_sha256']!=ph and previous['status']!='failed':raise ValueError('batch_id already exists with a different payload')
  try:
   db.execute('BEGIN IMMEDIATE')
   db.execute("INSERT INTO standard_feature_import_batches(batch_id,payload_sha256,status,created_at) VALUES(?,?,'started',?) ON CONFLICT(batch_id) DO UPDATE SET payload_sha256=excluded.payload_sha256,status='started',error_text='',completed_at=NULL",(batch_id,ph,stamp))
   unknown_sample=sample_work_pks-existing_work_pks
   if unknown_sample:raise ValueError(f'unknown sample work_pk: {min(unknown_sample)}')
   db.executemany('INSERT OR IGNORE INTO standard_feature_batch_works(batch_id,work_pk) VALUES(?,?)',
                  [(batch_id,int(work_pk)) for work_pk in sorted(sample_work_pks)])
   concept_by_id={c['standard_concept_id']:c for c in concepts}
   if len(concept_by_id)!=len(concepts):raise ValueError('duplicate standard concept ID in import payload')
   versions={c.get('dictionary_version','word-standard-final-522-v1') for c in concepts}
   version_hash=hashlib.sha256(json.dumps(concepts,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode('utf-8')).hexdigest().upper()
   for version in versions:
    existing_version=db.execute('SELECT source_sha256 FROM standard_feature_dictionary_versions WHERE dictionary_version=?',(version,)).fetchone()
    if existing_version and existing_version[0]!=version_hash:raise ValueError(f'dictionary version hash conflict: {version}')
    db.execute('INSERT OR IGNORE INTO standard_feature_dictionary_versions(dictionary_version,source_sha256,imported_at) VALUES(?,?,?)',(version,version_hash,stamp))
   for c in concepts:
    required=['standard_concept_id','source_file','standard_concept_name','dimension','original_keywords']
    if any(not str(c.get(k,'')).strip() for k in required):raise ValueError('incomplete concept record')
    existed=db.execute('SELECT 1 FROM standard_feature_concepts WHERE standard_concept_id=?',(c['standard_concept_id'],)).fetchone() is not None
    db.execute('INSERT INTO standard_feature_concepts(standard_concept_id,source_dictionary,concept_name,document_scope,dimension,subcategory,original_keywords,related_expressions_not_to_merge,applicability_rule,definition_field,expanded_keywords,table_number,row_number,dictionary_version,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(standard_concept_id) DO NOTHING',
      (c['standard_concept_id'],c['source_file'],c['standard_concept_name'],c.get('document_scope',''),c['dimension'],c.get('subcategory',''),c['original_keywords'],c.get('related_expressions_not_to_merge',''),c.get('applicability_rule',''),c.get('definition_field',''),'[]',c.get('table_number',''),c.get('row_number',''),c.get('dictionary_version','word-standard-final-522-v1'),stamp,stamp))
    existing=db.execute('SELECT source_dictionary,concept_name,dimension FROM standard_feature_concepts WHERE standard_concept_id=?',(c['standard_concept_id'],)).fetchone()
    if tuple(existing)!=(c['source_file'],c['standard_concept_name'],c['dimension']):raise ValueError(f"concept metadata conflict: {c['standard_concept_id']}")
    db.execute('INSERT OR REPLACE INTO standard_feature_batch_concepts VALUES(?,?,?)',(batch_id,c['standard_concept_id'],0 if existed else 1))
   batch_created=set()
   for r in records:
    if 'auto_quality_status' not in r or 'auto_quality_reason' not in r:
     raise ValueError('new feature records require explicit auto_quality_status and auto_quality_reason')
    declared=r.get('auto_quality_status')
    if declared not in {'auto_accepted','auto_uncertain','rejected'}:
     raise ValueError(f'invalid auto_quality_status: {declared}')
    if declared=='rejected':
     reason=str(r.get('auto_quality_reason') or '').strip()
     if not reason: raise ValueError('auto_quality_reason cannot be empty for rejected candidates')
     _log_auto_rejection(db,batch_id,r,reason,stamp)
     continue
    try: work_pk=int(r['work_pk'])
    except (KeyError,TypeError,ValueError):
     _log_auto_rejection(db,batch_id,r,'invalid_work_pk',stamp);continue
    cid=str(r.get('standard_concept_id') or '')
    key=(work_pk,cid)
    c=concept_by_id.get(cid)
    invalid=[]
    if work_pk not in existing_work_pks: invalid.append('unknown_work_pk')
    if not c: invalid.append('unknown_standard_concept_id')
    if c and c['dimension']!=r.get('dimension'): invalid.append('dimension_mismatch')
    if c and c['source_file']!=r.get('source_dictionary'): invalid.append('source_dictionary_mismatch')
    allowed_sources=r.get('applicable_dictionary_sources')
    if not isinstance(allowed_sources,(list,tuple,set)) or not c or c['source_file'] not in allowed_sources:
     invalid.append('dictionary_outside_confirmed_scope')
    desc=descriptions.get(str(work_pk),'');txt=str(r.get('evidence_text') or '')
    try: start=int(r.get('evidence_start'));end=int(r.get('evidence_end'))
    except (TypeError,ValueError): start,end=-1,-1;invalid.append('invalid_evidence_offsets')
    if start<0 or end<=start or desc[start:end]!=txt: invalid.append('evidence_span_mismatch')
    if not txt or txt not in desc: invalid.append('evidence_not_found')
    method=str(r.get('matching_method') or '')
    if declared=='auto_accepted' and method in {'author_leading_tag_exact','word_local_after_author_tags','word_original_keyword'}:
     keyword=str(r.get('matched_keyword') or r.get('original_keyword') or '')
     if not keyword or keyword.casefold() not in txt.casefold(): invalid.append('matched_keyword_not_supported_by_evidence')
    src=SOURCE_MAP.get(r.get('recognition_source'))
    if not src: invalid.append('unknown_recognition_source')
    if invalid:
     _log_auto_rejection(db,batch_id,r,';'.join(sorted(set(invalid))),stamp);continue
    quality=declared;reason=str(r['auto_quality_reason']).strip()
    if not reason: raise ValueError('auto_quality_reason cannot be empty')
    try: confidence=float(r.get('confidence')) if r.get('confidence') is not None else None
    except (TypeError,ValueError): confidence=None
    if quality=='auto_accepted' and (r.get('match_status','matched')!='matched' or confidence is None or confidence<0.8):
     quality='auto_uncertain';reason=f'{reason}; confidence or match status does not meet auto_accepted threshold'
    existed=db.execute('SELECT relation_id FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?',key).fetchone()
    db.execute('INSERT INTO standard_feature_relations(work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,dictionary_version,judgment_status,created_at,updated_at,auto_quality_status,auto_quality_reason) VALUES(?,?,?,?,?,?,\'pending\',?,?,?,?) ON CONFLICT(work_pk,standard_concept_id) DO NOTHING',
      (key[0],key[1],src,r['matching_method'],r.get('recognition_version','hierarchical-v1.1'),r.get('dictionary_version','word-standard-final-522-v1'),stamp,stamp,quality,reason))
    rel=db.execute('SELECT relation_id FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?',key).fetchone()[0]
    if existed is None: batch_created.add(key)
    elif key in batch_created:
     current=db.execute('SELECT auto_quality_status FROM standard_feature_relations WHERE relation_id=?',(rel,)).fetchone()[0]
     if current=='auto_accepted' and quality=='auto_uncertain':
      db.execute('UPDATE standard_feature_relations SET auto_quality_status=?,auto_quality_reason=? WHERE relation_id=?',(quality,reason,rel))
    source_key=(rel,src,r['matching_method'],r.get('recognition_version','hierarchical-v1.1'),r.get('dictionary_version','word-standard-final-522-v1'))
    source_existed=db.execute('SELECT 1 FROM standard_feature_relation_sources WHERE relation_id=? AND recognition_source=? AND matching_method=? AND recognition_version=? AND dictionary_version=?',source_key).fetchone() is not None
    db.execute('INSERT OR IGNORE INTO standard_feature_relation_sources VALUES(?,?,?,?,?,?)',(*source_key,stamp))
    db.execute('INSERT OR IGNORE INTO standard_feature_evidence(relation_id,work_pk,standard_concept_id,evidence_text,evidence_start,evidence_end,source_description_hash,recognition_source,created_at) VALUES(?,?,?,?,?,?,?,?,?)',
      (rel,key[0],key[1],txt,start,end,hashlib.sha256(desc.encode('utf-8')).hexdigest(),src,stamp))
    ev= db.execute('SELECT changes()').fetchone()[0]
    db.execute('INSERT OR IGNORE INTO standard_feature_batch_relations VALUES(?,?,?,?)',(batch_id,key[0],key[1],0 if existed else 1))
    db.execute('INSERT OR IGNORE INTO standard_feature_batch_sources VALUES(?,?,?,?,?,?,?,?)',(batch_id,key[0],key[1],src,r['matching_method'],r.get('recognition_version','hierarchical-v1.1'),r.get('dictionary_version','word-standard-final-522-v1'),0 if source_existed else 1))
    db.execute('INSERT OR IGNORE INTO standard_feature_batch_evidence VALUES(?,?,?,?,?,?,?)',(batch_id,key[0],key[1],start,end,txt,ev))
   db.execute("UPDATE standard_feature_import_batches SET status='complete',completed_at=? WHERE batch_id=?",(now(),batch_id));db.commit()
  except Exception as exc:
   db.rollback()
   # Failed batch audit is a separate short transaction; no feature rows survive.
   db.execute("INSERT INTO standard_feature_import_batches(batch_id,payload_sha256,status,created_at,completed_at,error_text) VALUES(?,?,'failed',?,?,?) ON CONFLICT(batch_id) DO UPDATE SET status='failed',completed_at=excluded.completed_at,error_text=excluded.error_text",
    (batch_id,ph,stamp,now(),str(exc)[:1000]));db.commit()
   raise
  return {'batch_id':batch_id,'status':'complete','idempotent_replay':False,**batch_counts(db)}
 finally:db.close()

def batch_counts(db):
 return {'concept_count':db.execute('select count(*) from standard_feature_concepts').fetchone()[0],
  'relation_count':db.execute('select count(*) from standard_feature_relations').fetchone()[0],
  'source_count':db.execute('select count(*) from standard_feature_relation_sources').fetchone()[0],
  'evidence_count':db.execute('select count(*) from standard_feature_evidence').fetchone()[0]}

def rollback_batch(path,batch_id,*,formal_path=DB_PATH):
 if Path(path).resolve()==Path(formal_path).resolve():raise ValueError('refusing to rollback formal database')
 db=connect(path)
 try:
  db.execute('BEGIN IMMEDIATE')
  batch=db.execute('SELECT status FROM standard_feature_import_batches WHERE batch_id=?',(batch_id,)).fetchone()
  if not batch:raise KeyError(batch_id)
  for r in db.execute('SELECT * FROM standard_feature_batch_evidence WHERE batch_id=? AND inserted_by_batch=1',(batch_id,)).fetchall():
   other=db.execute('SELECT count(*) FROM standard_feature_batch_evidence WHERE work_pk=? AND standard_concept_id=? AND evidence_start=? AND evidence_end=? AND evidence_text=? AND batch_id<>?',(r['work_pk'],r['standard_concept_id'],r['evidence_start'],r['evidence_end'],r['evidence_text'],batch_id)).fetchone()[0]
   if not other:
    rel=db.execute('SELECT relation_id FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?',(r['work_pk'],r['standard_concept_id'])).fetchone()
    if rel:db.execute('DELETE FROM standard_feature_evidence WHERE relation_id=? AND evidence_start=? AND evidence_end=? AND evidence_text=?',(rel[0],r['evidence_start'],r['evidence_end'],r['evidence_text']))
  for r in db.execute('SELECT * FROM standard_feature_batch_sources WHERE batch_id=? AND inserted_by_batch=1',(batch_id,)).fetchall():
   other=db.execute('SELECT count(*) FROM standard_feature_batch_sources WHERE work_pk=? AND standard_concept_id=? AND recognition_source=? AND matching_method=? AND recognition_version=? AND dictionary_version=? AND batch_id<>?',(r['work_pk'],r['standard_concept_id'],r['recognition_source'],r['matching_method'],r['recognition_version'],r['dictionary_version'],batch_id)).fetchone()[0]
   if not other:
    rel=db.execute('SELECT relation_id FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?',(r['work_pk'],r['standard_concept_id'])).fetchone()
    if rel:db.execute('DELETE FROM standard_feature_relation_sources WHERE relation_id=? AND recognition_source=? AND matching_method=? AND recognition_version=? AND dictionary_version=?',(rel[0],r['recognition_source'],r['matching_method'],r['recognition_version'],r['dictionary_version']))
  for r in db.execute('SELECT * FROM standard_feature_batch_relations WHERE batch_id=?',(batch_id,)).fetchall():
   if r['inserted_by_batch']:
    refs=db.execute('SELECT count(*) FROM standard_feature_batch_relations WHERE work_pk=? AND standard_concept_id=? AND batch_id<>?',(r['work_pk'],r['standard_concept_id'],batch_id)).fetchone()[0]
    if not refs:db.execute('DELETE FROM standard_feature_relations WHERE work_pk=? AND standard_concept_id=?',(r['work_pk'],r['standard_concept_id']))
  for r in db.execute('SELECT * FROM standard_feature_batch_concepts WHERE batch_id=? AND inserted_by_batch=1',(batch_id,)).fetchall():
   used=db.execute('SELECT 1 FROM standard_feature_relations WHERE standard_concept_id=?',(r['standard_concept_id'],)).fetchone()
   refs=db.execute('SELECT count(*) FROM standard_feature_batch_concepts WHERE standard_concept_id=? AND batch_id<>?',(r['standard_concept_id'],batch_id)).fetchone()[0]
   if not used and not refs:db.execute('DELETE FROM standard_feature_concepts WHERE standard_concept_id=?',(r['standard_concept_id'],))
  db.execute('DELETE FROM standard_feature_auto_qc_events WHERE batch_id=?',(batch_id,))
  db.execute("UPDATE standard_feature_import_batches SET status='rolled_back',completed_at=? WHERE batch_id=?",(now(),batch_id));db.commit()
 finally:db.close()

def review_relation(path,relation_id,new_status,reviewer,note=''):
 if new_status not in {'approved','rejected','pending'}:raise ValueError('invalid status')
 db=connect(path)
 try:
  db.execute('BEGIN IMMEDIATE');row=db.execute('SELECT judgment_status FROM standard_feature_relations WHERE relation_id=?',(relation_id,)).fetchone()
  if not row:raise KeyError(relation_id)
  db.execute('UPDATE standard_feature_relations SET judgment_status=?,updated_at=? WHERE relation_id=?',(new_status,now(),relation_id))
  db.execute('INSERT INTO standard_feature_review_logs(relation_id,old_status,new_status,reviewer,review_note,reviewed_at) VALUES(?,?,?,?,?,?)',(relation_id,row[0],new_status,reviewer,note,now()));db.commit()
 finally:db.close()
