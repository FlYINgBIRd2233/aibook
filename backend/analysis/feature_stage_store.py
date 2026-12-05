"""Isolated staging schema prototype; refuses the configured formal database."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from webapp.classification_data import DB_PATH

SCHEMA="""
CREATE TABLE IF NOT EXISTS standard_feature_staging(
 standard_concept_id TEXT PRIMARY KEY, source_dictionary TEXT NOT NULL,
 standard_concept_name TEXT NOT NULL, dimension TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS recognized_feature_staging(
 relation_id INTEGER PRIMARY KEY, work_pk INTEGER NOT NULL, standard_concept_id TEXT NOT NULL,
 recognition_source TEXT NOT NULL, matching_method TEXT NOT NULL, recognition_version TEXT NOT NULL,
 dictionary_version TEXT NOT NULL, judgment_status TEXT NOT NULL DEFAULT 'pending',
 UNIQUE(work_pk,standard_concept_id), FOREIGN KEY(standard_concept_id) REFERENCES standard_feature_staging(standard_concept_id));
CREATE TABLE IF NOT EXISTS recognition_evidence_staging(
 evidence_id INTEGER PRIMARY KEY, relation_id INTEGER NOT NULL, evidence_text TEXT NOT NULL,
 evidence_start INTEGER NOT NULL, evidence_end INTEGER NOT NULL,
 UNIQUE(relation_id,evidence_start,evidence_end,evidence_text),
 FOREIGN KEY(relation_id) REFERENCES recognized_feature_staging(relation_id));
"""
def stage_records(path: str|Path, records:list[dict], descriptions:dict[str,str], *, formal_path: str|Path=DB_PATH)->dict:
 target=Path(path).resolve()
 if target==Path(formal_path).resolve(): raise ValueError('refusing to stage into configured formal database')
 db=sqlite3.connect(target);db.execute('PRAGMA foreign_keys=ON')
 try:
  db.executescript(SCHEMA);db.execute('BEGIN')
  for r in records:
   cid=str(r.get('standard_concept_id','')); text=str(r.get('evidence_text','')); start=int(r.get('evidence_start',-1));end=int(r.get('evidence_end',-1)); desc=descriptions.get(str(r.get('work_pk')),'')
   if not cid or not text or start<0 or end<=start or desc[start:end]!=text: raise ValueError('invalid concept ID or source evidence span')
   db.execute('INSERT OR IGNORE INTO standard_feature_staging VALUES(?,?,?,?)',(cid,r['source_dictionary'],r['standard_concept_name'],r['dimension']))
   db.execute('INSERT OR IGNORE INTO recognized_feature_staging(work_pk,standard_concept_id,recognition_source,matching_method,recognition_version,dictionary_version,judgment_status) VALUES(?,?,?,?,?,?,?)',
    (r['work_pk'],cid,r['recognition_source'],r['matching_method'],r['recognition_version'],r['dictionary_version'],'pending'))
   relation=db.execute('SELECT relation_id FROM recognized_feature_staging WHERE work_pk=? AND standard_concept_id=?',(r['work_pk'],cid)).fetchone()[0]
   db.execute('INSERT OR IGNORE INTO recognition_evidence_staging(relation_id,evidence_text,evidence_start,evidence_end) VALUES(?,?,?,?)',(relation,text,start,end))
  db.commit()
  return {'concepts':db.execute('select count(*) from standard_feature_staging').fetchone()[0],
          'relations':db.execute('select count(*) from recognized_feature_staging').fetchone()[0],
          'evidence':db.execute('select count(*) from recognition_evidence_staging').fetchone()[0]}
 except Exception:
  db.rollback();raise
 finally:db.close()
