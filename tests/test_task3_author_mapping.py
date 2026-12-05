import unittest
from analysis.author_tag_semantic_mapper import validate

class AuthorMappingTests(unittest.TestCase):
 def setUp(self):
  self.concepts=[{'standard_concept_id':'a1','standard_concept_name':'同名概念','dimension':'核心设定','source_file':'a.docx'},
                {'standard_concept_id':'b1','standard_concept_name':'同名概念','dimension':'核心冲突','source_file':'b.docx'}]
  self.tags=[{'tag':'系统流','evidence_text':'系统流','evidence_start':4,'evidence_end':7}]
 def test_ids_are_scoped_and_confirmed_requires_single_candidate(self):
  payload={'mappings':[{'tag':'系统流','status':'confirmed','candidates':[{'standard_concept_id':'a1','reason':'明确指向核心设定'}]}]}
  rows,bad=validate(payload,self.tags,[self.concepts[0]],'a.docx')
  self.assertEqual(rows[0]['status'],'confirmed');self.assertEqual(rows[0]['candidates'][0]['dimension'],'核心设定');self.assertEqual(bad,[])
 def test_ambiguous_candidates_stay_pending_and_duplicates_are_not_merged(self):
  payload={'mappings':[{'tag':'系统流','status':'confirmed','candidates':[{'standard_concept_id':'a1','reason':'a'},{'standard_concept_id':'b1','reason':'b'}]}]}
  rows,_=validate(payload,self.tags,self.concepts,'a.docx')
  self.assertEqual(rows[0]['status'],'pending_review');self.assertEqual({x['standard_concept_id'] for x in rows[0]['candidates']},{'a1','b1'})
 def test_invalid_id_is_removed_and_tag_retained_unmatched(self):
  payload={'mappings':[{'tag':'系统流','status':'confirmed','candidates':[{'standard_concept_id':'bad','reason':'invented'}]}]}
  rows,_=validate(payload,self.tags,[self.concepts[0]],'a.docx')
  self.assertEqual(rows[0]['status'],'unmatched');self.assertEqual(rows[0]['candidates'],[])

if __name__=='__main__':unittest.main()
