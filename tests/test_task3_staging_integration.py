import tempfile,unittest
from pathlib import Path
from analysis.feature_stage_store import stage_records

class StagingIntegrationTests(unittest.TestCase):
 def setUp(self): self.tmp=tempfile.TemporaryDirectory();self.db=Path(self.tmp.name)/'isolated.sqlite3'
 def tearDown(self): self.tmp.cleanup()
 def record(self,start,text): return {'work_pk':7,'standard_concept_id':'word_a','source_dictionary':'a.docx','standard_concept_name':'概念A','dimension':'核心设定','recognition_source':'local_original_keyword','matching_method':'word_local','recognition_version':'v1','dictionary_version':'d1','evidence_text':text,'evidence_start':start,'evidence_end':start+len(text)}
 def test_idempotent_import_and_multi_evidence_one_relation(self):
  desc='系统出现，随后系统再次出现。'
  rows=[self.record(0,'系统'),self.record(7,'系统')]
  a=stage_records(self.db,rows,{'7':desc},formal_path=Path(self.tmp.name)/'formal.sqlite3')
  b=stage_records(self.db,rows,{'7':desc},formal_path=Path(self.tmp.name)/'formal.sqlite3')
  self.assertEqual(a,{'concepts':1,'relations':1,'evidence':2});self.assertEqual(a,b)
 def test_invalid_evidence_rolls_back_data(self):
  import sqlite3
  with self.assertRaises(ValueError): stage_records(self.db,[self.record(0,'not here')],{'7':'系统。'},formal_path=Path(self.tmp.name)/'formal.sqlite3')
  c=sqlite3.connect(self.db);self.assertEqual(c.execute('select count(*) from recognized_feature_staging').fetchone()[0],0);c.close()
 def test_formal_database_path_is_rejected(self):
  with self.assertRaisesRegex(ValueError,'formal database'):
   stage_records(self.db,[],{},formal_path=self.db)

if __name__=='__main__':unittest.main()
