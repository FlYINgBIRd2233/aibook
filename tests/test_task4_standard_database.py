import tempfile,unittest,sqlite3
from pathlib import Path
from analysis.standard_feature_database import import_batch,init_database,rollback_batch,batch_counts,review_relation,ensure_auto_quality_schema

class StandardFeatureDatabaseTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/'stage.sqlite3'
  c=sqlite3.connect(self.db);c.execute('CREATE TABLE works(work_pk INTEGER PRIMARY KEY)');c.execute('INSERT INTO works VALUES(1)');c.commit();c.close();init_database(self.db)
 def tearDown(self):self.tmp.cleanup()
 def concepts(self):return [
  {'standard_concept_id':'a1','source_file':'a.docx','standard_feature_name':'same','standard_concept_name':'同名','dimension':'核心设定','original_keywords':'系统','dictionary_version':'v1'},
  {'standard_concept_id':'b1','source_file':'b.docx','standard_feature_name':'same','standard_concept_name':'同名','dimension':'核心设定','original_keywords':'设定','dictionary_version':'v1'}]
 def row(self,cid,source,method,text,start,rec='word_local_after_author_tags'):
  return {'work_pk':1,'standard_concept_id':cid,'source_dictionary':source,'applicable_dictionary_sources':[source],'standard_concept_name':'同名','dimension':'核心设定','recognition_source':rec,'matching_method':method,'recognition_version':'r1','dictionary_version':'v1','evidence_text':text,'evidence_start':start,'evidence_end':start+len(text),'auto_quality_status':'auto_accepted','auto_quality_reason':'exact dictionary evidence','confidence':0.95,'match_status':'matched'}
 def test_concepts_same_name_separate_and_multi_evidence_multi_source(self):
  rows=[self.row('a1','a.docx','local','系统',0),self.row('a1','a.docx','fallback','系统',0,'deepseek_fallback'),self.row('a1','a.docx','local','系统',5)]
  result=import_batch(self.db,'b1',self.concepts(),rows,{'1':'系统发生。系统再次出现。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  self.assertEqual(result['concept_count'],2);self.assertEqual(result['relation_count'],1);self.assertEqual(result['source_count'],2);self.assertEqual(result['evidence_count'],2)
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_relations where judgment_status="pending"').fetchone()[0],1);self.assertEqual(c.execute('select count(*) from standard_feature_relations where judgment_status="approved"').fetchone()[0],0);c.close()
 def test_idempotent_batch_and_rollback_only_its_new_rows(self):
  cs=self.concepts();r=[self.row('a1','a.docx','local','系统',0)]
  import_batch(self.db,'base',cs,r,{'1':'系统发生。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  replay=import_batch(self.db,'base',cs,r,{'1':'系统发生。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  self.assertTrue(replay['idempotent_replay'])
  r2=[self.row('b1','b.docx','local','发生',2)]
  import_batch(self.db,'extra',cs,r2,{'1':'系统发生。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  rollback_batch(self.db,'extra',formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_concepts').fetchone()[0],2);self.assertEqual(c.execute('select count(*) from standard_feature_relations').fetchone()[0],1);c.close()
 def test_invalid_evidence_is_recorded_as_rejected_event_not_relation(self):
  result=import_batch(self.db,'bad-evidence',self.concepts(),[self.row('a1','a.docx','local','不存在',0)],{'1':'系统出现。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_relations').fetchone()[0],0);self.assertEqual(c.execute('select count(*) from standard_feature_auto_qc_events where auto_quality_status="rejected"').fetchone()[0],1);self.assertEqual(c.execute('select status from standard_feature_import_batches').fetchone()[0],'complete');c.close()
  self.assertEqual(result['relation_count'],0)
 def test_missing_auto_status_fails_and_rolls_back_batch(self):
  bad=self.row('a1','a.docx','local','系统',0);bad.pop('auto_quality_status')
  with self.assertRaisesRegex(ValueError,'require explicit auto_quality_status'):
   import_batch(self.db,'missing-status',self.concepts(),[bad],{'1':'系统出现。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_concepts').fetchone()[0],0);self.assertEqual(c.execute('select status from standard_feature_import_batches').fetchone()[0],'failed');c.close()
 def test_accepted_low_confidence_is_downgraded_and_judgment_stays_pending(self):
  row=self.row('a1','a.docx','local','系统',0);row['confidence']=0.5
  import_batch(self.db,'uncertain',self.concepts(),[row],{'1':'系统。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select auto_quality_status,judgment_status from standard_feature_relations').fetchone(),('auto_uncertain','pending'));c.close()
 def test_explicit_rejected_candidate_is_a_qc_event_not_a_relation(self):
  row=self.row('missing','missing.docx','local','不存在',0);row.update(auto_quality_status='rejected',auto_quality_reason='unknown standard id')
  import_batch(self.db,'rejected-candidate',self.concepts(),[row],{'1':'系统。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_relations').fetchone()[0],0);self.assertEqual(c.execute('select standard_concept_id,auto_quality_status,auto_quality_reason from standard_feature_auto_qc_events').fetchone(),('missing','rejected','unknown standard id'));c.close()
 def test_legacy_schema_migration_preserves_judgment_and_leaves_auto_null(self):
  legacy=Path(self.tmp.name)/'legacy.sqlite3';c=sqlite3.connect(legacy)
  c.executescript("CREATE TABLE standard_feature_relations(relation_id INTEGER PRIMARY KEY,standard_concept_id TEXT,judgment_status TEXT);CREATE TABLE standard_feature_import_batches(batch_id TEXT PRIMARY KEY);INSERT INTO standard_feature_relations VALUES(1,'a','pending');")
  ensure_auto_quality_schema(c);ensure_auto_quality_schema(c);c.commit()
  self.assertEqual(c.execute('select judgment_status,auto_quality_status,auto_quality_reason from standard_feature_relations').fetchone(),('pending',None,''))
  self.assertEqual(c.execute("select count(*) from sqlite_master where type='table' and name='standard_feature_auto_qc_events'").fetchone()[0],1);c.close()
 def test_rollback_of_later_batch_preserves_prior_relation_and_evidence(self):
  cs=self.concepts();base=[self.row('a1','a.docx','local','系统',0)]
  import_batch(self.db,'base',cs,base,{'1':'系统出现。后来系统再现。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  later=[self.row('a1','a.docx','local','系统',7)]
  import_batch(self.db,'later',cs,later,{'1':'系统出现。后来系统再现。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  rollback_batch(self.db,'later',formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from standard_feature_relations').fetchone()[0],1);self.assertEqual(c.execute('select count(*) from standard_feature_evidence').fetchone()[0],1);c.close()
 def test_formal_database_path_guard(self):
  with self.assertRaisesRegex(ValueError,'formal database'):
   import_batch(self.db,'x',[],[],{},set(),formal_path=self.db)
  explicit=import_batch(self.db,'isolated-explicit-opt-in',[],[],{}, {1}, sample_work_pks={1}, formal_path=self.db, allow_formal=True)
  self.assertEqual(explicit['status'],'complete')
 def test_review_history_is_append_only(self):
  rows=[self.row('a1','a.docx','local','系统',0)]
  import_batch(self.db,'review',self.concepts(),rows,{'1':'系统。'},{1},formal_path=Path(self.tmp.name)/'formal.db')
  c=sqlite3.connect(self.db);relation_id=c.execute('select relation_id from standard_feature_relations').fetchone()[0];c.close()
  review_relation(self.db,relation_id,'approved','tester','evidence verified')
  c=sqlite3.connect(self.db)
  self.assertEqual(c.execute('select count(*) from standard_feature_review_logs').fetchone()[0],1)
  self.assertEqual(c.execute('select judgment_status from standard_feature_relations').fetchone()[0],'approved')
  with self.assertRaisesRegex(sqlite3.IntegrityError,'append-only'):
   c.execute('delete from standard_feature_review_logs')
  c.close()

if __name__=='__main__':unittest.main()
