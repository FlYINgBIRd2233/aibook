import csv
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from fastapi import HTTPException

from webapp import tag_taxonomy_admin as api


class AuthorTagManagementTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp.name) / "author_tags.sqlite3"
        db = sqlite3.connect(self.db_path)
        db.executescript("""
        CREATE TABLE works(work_pk INTEGER PRIMARY KEY,platform TEXT,platform_work_id TEXT,title TEXT,gender TEXT,original_category TEXT,description TEXT);
        CREATE TABLE standard_feature_source_tags(
          source_tag_id INTEGER PRIMARY KEY, source_type TEXT NOT NULL, work_pk INTEGER NOT NULL, platform TEXT NOT NULL,
          raw_tag TEXT NOT NULL, ordinal INTEGER NOT NULL DEFAULT 0, source_field TEXT NOT NULL DEFAULT '',
          evidence_start INTEGER,evidence_end INTEGER,created_at TEXT NOT NULL,mapped_tier2_id TEXT,standard_concept_id TEXT,
          mapping_status TEXT NOT NULL DEFAULT 'unmapped',normalized_text TEXT,chinese_char_count INTEGER,other_char_count INTEGER,
          character_count INTEGER,character_type TEXT,candidate_level TEXT,review_status TEXT NOT NULL DEFAULT 'pending',
          original_block TEXT NOT NULL DEFAULT '',original_item TEXT NOT NULL DEFAULT '',block_start INTEGER,block_end INTEGER,
          detection_method TEXT NOT NULL DEFAULT '',detection_confidence TEXT NOT NULL DEFAULT '',review_description TEXT NOT NULL DEFAULT '',
          UNIQUE(source_type,work_pk,raw_tag,ordinal,source_field));
        CREATE TABLE standard_feature_tag_audit_log(audit_id INTEGER PRIMARY KEY,target_type TEXT,target_id TEXT,action TEXT,old_value TEXT,new_value TEXT,reviewer TEXT,created_at TEXT);
        CREATE TABLE standard_feature_tag_candidates(candidate_id TEXT PRIMARY KEY,level TEXT NOT NULL,name TEXT NOT NULL,description TEXT NOT NULL DEFAULT '',tier1_id TEXT,tier2_id TEXT,applicability_genres TEXT NOT NULL DEFAULT '[]',proposed_source TEXT NOT NULL,evidence_text TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'pending',promoted_id TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE standard_feature_tier1_categories(tier1_id TEXT PRIMARY KEY,name TEXT NOT NULL);
        CREATE TABLE standard_feature_tier2_categories(tier2_id TEXT PRIMARY KEY,tier1_id TEXT NOT NULL,name TEXT NOT NULL,source_version TEXT NOT NULL DEFAULT '',description TEXT NOT NULL DEFAULT '',created_at TEXT NOT NULL,review_status TEXT NOT NULL,updated_at TEXT NOT NULL);
        CREATE TABLE standard_feature_concepts(standard_concept_id TEXT PRIMARY KEY,source_dictionary TEXT NOT NULL,concept_name TEXT NOT NULL,document_scope TEXT NOT NULL DEFAULT '',dimension TEXT NOT NULL,subcategory TEXT NOT NULL DEFAULT '',original_keywords TEXT NOT NULL DEFAULT '',related_expressions_not_to_merge TEXT NOT NULL DEFAULT '',applicability_rule TEXT NOT NULL DEFAULT '',definition_field TEXT NOT NULL DEFAULT '',expanded_keywords TEXT NOT NULL DEFAULT '[]',table_number TEXT NOT NULL DEFAULT '',row_number TEXT NOT NULL DEFAULT '',dictionary_version TEXT NOT NULL,created_at TEXT NOT NULL,updated_at TEXT NOT NULL,tier2_id TEXT,description TEXT NOT NULL DEFAULT '',applicability_genres TEXT NOT NULL DEFAULT '[]',source_type TEXT NOT NULL DEFAULT 'dictionary',review_status TEXT NOT NULL DEFAULT 'approved');
        CREATE TABLE standard_feature_relations(relation_id INTEGER PRIMARY KEY,work_pk INTEGER NOT NULL,standard_concept_id TEXT NOT NULL);
        CREATE TABLE author_description_operation_candidates(
          candidate_id INTEGER PRIMARY KEY,work_pk INTEGER NOT NULL,gender TEXT NOT NULL DEFAULT 'unknown',platform TEXT NOT NULL DEFAULT '',
          record_kind TEXT NOT NULL,original_block TEXT NOT NULL,original_item TEXT NOT NULL,normalized_text TEXT NOT NULL,
          operation_type TEXT,classification_reason TEXT NOT NULL DEFAULT '',detection_confidence TEXT NOT NULL,detection_method TEXT NOT NULL DEFAULT '',
          review_status TEXT NOT NULL DEFAULT 'pending',start_position INTEGER NOT NULL,end_position INTEGER NOT NULL,tag_order INTEGER NOT NULL DEFAULT 0,
          created_at TEXT NOT NULL,updated_at TEXT NOT NULL,UNIQUE(work_pk,record_kind,start_position,end_position,original_item));
        INSERT INTO works VALUES(1,'qimao','m1','男频样本','男频','玄幻','PRIVATE SYNOPSIS MUST NOT EXPORT');
        INSERT INTO works VALUES(2,'jjwxc','f1','女频样本','女频','古言','PRIVATE SYNOPSIS MUST NOT EXPORT');
        INSERT INTO works VALUES(3,'other','u1','未知样本',NULL,'未知','PRIVATE SYNOPSIS MUST NOT EXPORT');
        INSERT INTO works VALUES(4,'jjwxc','f2','女频可提取样本','女频','现言','【女强】【重生】【权谋】故事正文。');
        INSERT INTO standard_feature_tier1_categories VALUES('dimension_1','核心设定');
        INSERT INTO standard_feature_tier2_categories VALUES('tier2_1','dimension_1','系统设定','test','', 'now','approved','now');
        INSERT INTO standard_feature_tag_candidates(candidate_id,level,name,description,tier2_id,applicability_genres,proposed_source,evidence_text,status,created_at,updated_at)
          VALUES('candidate_reversible','tier3','可撤回候选','测试候选','tier2_1','[]','human','隔离测试证据','pending','now','now');
        INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status,original_block,original_item,block_start,block_end,detection_method,detection_confidence)
          VALUES('author_self_tag',1,'qimao','【重生复仇】',1,'description','now','重生复仇',4,0,4,'chinese','priority','pending','【重生复仇】【杀伐果断】【权谋】','重生复仇',0,30,'bracket_sequence','high');
        INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status,original_block,original_item,block_start,block_end,detection_method,detection_confidence)
          VALUES('author_self_tag',2,'jjwxc','【女尊】',1,'description','now','女尊',2,0,2,'chinese','priority','pending','【女尊】【权谋】【成长】','女尊',0,20,'bracket_sequence','high');
        INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,chinese_char_count,other_char_count,character_count,character_type,candidate_level,review_status,original_block,original_item,block_start,block_end,detection_method,detection_confidence)
          VALUES('author_self_tag',3,'other','【未知】',1,'description','now','未知',2,0,2,'chinese','priority','pending','【未知】【标签】【样本】','未知',0,20,'bracket_sequence','medium');
        INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status)
          VALUES('platform_original_tag',1,'qimao','平台标签',1,'original_tags','now','平台标签','source_only');
        INSERT INTO author_description_operation_candidates VALUES(1,1,'男频','qimao','operation_info','【已签约】','已签约','已签约','contract_status','运营状态','high','rule','pending',0,6,0,'now','now');
        INSERT INTO author_description_operation_candidates VALUES(2,2,'女频','jjwxc','needs_review','【待确认】','待确认','待确认',NULL,'需复核','medium','rule','pending',0,6,0,'now','now');
        """)
        db.commit(); db.close()
        self.old_path = api.DB_PATH
        api.DB_PATH = str(self.db_path)

    def tearDown(self):
        api.DB_PATH = self.old_path
        self.tmp.cleanup()

    def test_gender_facets_filters_search_and_pagination(self):
        stats = api.author_source_tag_stats()
        self.assertEqual((stats['total'], stats['male'], stats['female'], stats['unknown_gender']), (3, 1, 1, 1))
        self.assertEqual(stats['unique_names'], 3)
        self.assertEqual(api.source_tags(gender='male')['total'], 1)
        self.assertEqual(api.source_tags(gender='female')['items'][0]['work_pk'], 2)
        self.assertEqual(api.source_tags(gender='unknown')['items'][0]['gender_group'], 'unknown')
        self.assertEqual(api.source_tags(platform='jjwxc')['total'], 1)
        self.assertEqual(api.source_tags(candidate_level='priority')['total'], 3)
        self.assertEqual(api.source_tags(review_status='pending')['total'], 3)
        self.assertEqual(api.source_tags(q='样本')['total'], 3)
        self.assertEqual(api.source_tags(q='3')['items'][0]['work_pk'], 3)
        self.assertEqual(len(api.source_tags(limit=1, offset=1)['items']), 1)
        self.assertEqual(api.source_tags()['platforms'], ['jjwxc', 'other', 'qimao'])

    def test_edit_preserves_original_author_text(self):
        result = api.edit_author_source_tag(1, api.SourceTagEdit(normalized_text='重生复仇者', review_description='用于人工理解'))
        self.assertEqual(result['normalized_text'], '重生复仇者')
        self.assertEqual(result['review_description'], '用于人工理解')
        self.assertEqual(result['raw_tag'], '【重生复仇】')
        self.assertEqual(result['original_block'], '【重生复仇】【杀伐果断】【权谋】')

    def test_single_and_bulk_review_are_per_record(self):
        self.assertEqual(api.review_source_tag(1, api.SourceTagReview(status='approved'))['review_status'], 'approved')
        result = api.review_author_source_tags_batch(api.SourceTagBulkReview(source_tag_ids=[2, 3], status='rejected'))
        self.assertEqual(result['updated'], 2)
        self.assertEqual(api.source_tags(gender='male')['items'][0]['review_status'], 'approved')
        self.assertEqual(api.source_tags(gender='female')['items'][0]['review_status'], 'rejected')
        with self.assertRaises(HTTPException):
            api.review_author_source_tags_batch(api.SourceTagBulkReview(source_tag_ids=[1, 999], status='approved'))

    def test_csv_and_excel_export_are_filtered_and_omit_synopsis(self):
        response = api.export_source_tags(gender='female', platform='jjwxc', candidate_level='priority', review_status='pending')
        self.assertEqual(response.status_code, 200)
        text = response.body.decode('utf-8-sig')
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['gender'], '女频')
        self.assertIn('original_block', rows[0])
        self.assertNotIn('PRIVATE SYNOPSIS', text)
        xlsx = api.export_source_tags_xlsx(gender='female')
        self.assertEqual(xlsx.status_code, 200)
        self.assertTrue(xlsx.body.startswith(b'PK'))
        self.assertNotIn(b'PRIVATE SYNOPSIS', xlsx.body)

    def test_managed_sources_statistics_and_operation_review(self):
        all_rows = api.managed_author_records()
        self.assertEqual(all_rows['total'], 5)
        self.assertEqual(api.managed_author_records(source='author_self_tag')['total'], 3)
        self.assertEqual(api.managed_author_records(source='operation_info', gender='male')['total'], 1)
        self.assertEqual(api.managed_author_records(source='needs_review', gender='female')['total'], 1)
        stats = api.managed_author_stats()
        self.assertEqual((stats['author_content_tags'], stats['author_operations'], stats['needs_review'], stats['pending']), (3, 1, 1, 5))
        op = api.edit_author_operation(1, api.AuthorOperationEdit(normalized_text='签约状态', review_description='仅保存在审核日志'))
        self.assertEqual(op['normalized_text'], '签约状态')
        self.assertEqual(api.review_author_operation(1, api.AuthorOperationReview(status='approved'))['review_status'], 'approved')
        self.assertEqual(api.review_author_operations_batch(api.AuthorOperationBulkReview(candidate_ids=[2], status='rejected'))['updated'], 1)
        review = api.managed_author_records(source='needs_review', gender='female')['items'][0]
        self.assertEqual((review['review_status'], review['original_block'], review['original_item']), ('rejected', '【待确认】', '待确认'))
        csv_response = api.export_managed_author_csv(source='all')
        xlsx_response = api.export_managed_author_xlsx(source='all')
        self.assertEqual(csv_response.status_code, 200)
        self.assertNotIn('PRIVATE SYNOPSIS', csv_response.body.decode('utf-8-sig'))
        self.assertTrue(xlsx_response.body.startswith(b'PK'))
        self.assertNotIn(b'PRIVATE SYNOPSIS', xlsx_response.body)

    def test_shared_extractor_accepts_female_work_without_concept_mapping(self):
        result = api.extract_author_tags(api.AuthorTagExtractionBatch(work_pks=[4]))
        self.assertEqual((result['works_processed'], result['new_records']), (1, 3))
        data = api.source_tags(gender='female', q='女频可提取样本')
        self.assertEqual(data['total'], 3)
        self.assertTrue(all(row['source_type'] == 'author_self_tag' and row['review_status'] == 'pending' for row in data['items']))
        self.assertTrue(all(row['standard_concept_id'] is None for row in data['items']))

    def test_approved_candidate_can_be_undone_and_reapproved_without_deleting_relations(self):
        approved = api.review_candidate('candidate_reversible', api.ReviewInput(status='approved'))
        self.assertEqual(approved['status'], 'approved')
        promoted = approved['promoted_id']
        db = sqlite3.connect(self.db_path)
        db.execute("INSERT INTO standard_feature_relations(work_pk,standard_concept_id) VALUES(1,?)", (promoted,))
        db.commit(); db.close()

        undone = api.review_candidate('candidate_reversible', api.ReviewInput(status='pending'))
        self.assertEqual(undone['status'], 'pending')
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT review_status FROM standard_feature_concepts WHERE standard_concept_id=?", (promoted,)).fetchone()[0], 'pending')
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_relations WHERE standard_concept_id=?", (promoted,)).fetchone()[0], 1)
        db.close()

        reapproved = api.review_candidate('candidate_reversible', api.ReviewInput(status='approved'))
        self.assertEqual(reapproved['promoted_id'], promoted)
        rejected = api.review_candidate('candidate_reversible', api.ReviewInput(status='rejected'))
        self.assertEqual(rejected['status'], 'rejected')
        resubmitted = api.review_candidate('candidate_reversible', api.ReviewInput(status='pending'))
        self.assertEqual(resubmitted['status'], 'pending')
        history = api.candidate_review_history('candidate_reversible')['items']
        self.assertEqual([entry['new_status'] for entry in history], ['approved', 'pending', 'approved', 'rejected', 'pending'])
        self.assertEqual(history[1]['action_type'], 'review_undone')
        self.assertEqual(history[4]['action_type'], 'review_undone')
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_concepts WHERE standard_concept_id=?", (promoted,)).fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_relations WHERE standard_concept_id=?", (promoted,)).fetchone()[0], 1)
        db.close()

    def test_author_tag_group_approval_creates_one_concept_and_cleans_only_that_group(self):
        db = sqlite3.connect(self.db_path)
        db.execute("INSERT INTO works VALUES(5,'qidian','m5','同名男频来源','男频','玄幻','不导出')")
        db.execute("INSERT INTO works VALUES(6,'jjwxc','f6','同名女频来源','女频','现言','不导出')")
        common = "INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status,original_block,original_item) VALUES(?,?,?,?,1,'description','now',?,'pending',?,?)"
        db.execute(common, ('author_self_tag', 5, 'qidian', '［重生复仇］', '  重生复仇　', '［重生复仇］', '重生复仇'))
        db.execute(common, ('author_self_tag', 6, 'jjwxc', '【重生复仇】', '重生复仇', '【重生复仇】【女强】【成长】', '重生复仇'))
        db.execute(common, ('author_self_tag', 5, 'qidian', '【其他标签】', '其他标签', '【其他标签】', '其他标签'))
        db.execute(common, ('platform_original_tag', 1, 'qimao', '重生复仇', '重生复仇', '重生复仇', '重生复仇'))
        db.commit(); db.close()

        result = api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name='重生复仇', gender='male', status='approved', tier2_id='tier2_1'))
        self.assertEqual((result['source_count'], result['work_count'], result['source_records_deleted'], result['work_relations_created']), (2, 2, 2, 0))

        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_concepts WHERE concept_name='重生复仇' AND tier2_id='tier2_1' AND review_status='approved'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_relations").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='author_self_tag' AND work_pk IN (1,5) AND normalized_text LIKE '%重生复仇%'").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='author_self_tag' AND work_pk=6").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='author_self_tag' AND normalized_text='其他标签'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='platform_original_tag' AND normalized_text='重生复仇'").fetchone()[0], 1)
        log = db.execute("SELECT old_value,new_value FROM standard_feature_tag_audit_log WHERE target_type='author_tag_group' AND action='approved_and_cleaned'").fetchone()
        self.assertIn('source_tag_id', log[0])
        self.assertEqual(__import__('json').loads(log[1])['source_records_deleted'], 2)
        self.assertEqual(db.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        db.close()

        with self.assertRaises(HTTPException) as repeat:
            api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name='重生复仇', gender='male', status='approved', tier2_id='tier2_1'))
        self.assertEqual(repeat.exception.status_code, 404)
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_concepts WHERE concept_name='重生复仇'").fetchone()[0], 1)
        db.close()

        # Undo/re-review only changes the formal tag; deleted work evidence is not fabricated.
        concept_id = result['standard_concept_id']
        undone = api.review_author_promoted_concept(concept_id, api.ReviewInput(status='pending'))
        self.assertEqual(undone['source_records_restored'], 0)
        self.assertEqual(api.source_tags(source_type='author_self_tag', gender='male', q='重生复仇')['total'], 0)

    def test_author_group_status_and_edit_are_per_name_and_gender(self):
        db = sqlite3.connect(self.db_path)
        db.execute("INSERT INTO works VALUES(5,'qidian','m5','第二本男频','男频','玄幻','不导出')")
        common = "INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status,original_block,original_item) VALUES('author_self_tag',?,?,?,1,'description','now',?,'pending',?,?)"
        db.execute(common, (1,'qimao','【大类标签】','大类标签','【大类标签】','大类标签'))
        db.execute(common, (5,'qidian','[大类标签]',' 大类标签 ','[大类标签]','大类标签'))
        db.commit(); db.close()
        result=api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name='大类标签',gender='male',status='rejected'))
        self.assertEqual(result['updated'],2)
        edited=api.edit_author_tag_group(api.AuthorTagGroupEdit(normalized_name='大类标签',gender='male',new_name='统一标签',review_description='人工统一名称'))
        self.assertEqual(edited['updated'],2)
        male=api.source_tags(source_type='author_self_tag',gender='male',q='统一标签')
        self.assertEqual(male['total'],2)
        self.assertTrue(all(row['review_status']=='rejected' and row['raw_tag'] in ('【大类标签】','[大类标签]') for row in male['items']))
        self.assertTrue(all(row['review_description']=='人工统一名称' for row in male['items']))

    def test_author_group_approval_refuses_female_and_invalid_tier_without_deleting_sources(self):
        female_rows = api.source_tags(source_type='author_self_tag', gender='female')['items']
        self.assertTrue(female_rows)
        with self.assertRaises(HTTPException) as female_error:
            api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name=female_rows[0]['normalized_text'], gender='female', status='approved', tier2_id='tier2_1'))
        self.assertEqual(female_error.exception.status_code, 409)
        with self.assertRaises(HTTPException):
            api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name='重生复仇', gender='male', status='approved', tier2_id='missing'))
        self.assertEqual(api.source_tags(source_type='author_self_tag', gender='female')['total'], len(female_rows))
        self.assertGreater(api.source_tags(source_type='author_self_tag', gender='male', q='重生复仇')['total'], 0)

    def test_author_group_does_not_change_existing_unapproved_concept_status(self):
        db = sqlite3.connect(self.db_path)
        db.execute("INSERT INTO standard_feature_concepts VALUES('concept_pending','test','重生复仇','','核心设定','系统设定','','','','','[]','','','test','now','now','tier2_1','','[]','dictionary','pending')")
        db.commit(); db.close()
        with self.assertRaises(HTTPException) as conflict:
            api.review_author_tag_group(api.AuthorTagGroupReview(normalized_name='重生复仇', gender='male', status='approved', tier2_id='tier2_1'))
        self.assertEqual(conflict.exception.status_code, 409)
        self.assertGreater(api.source_tags(source_type='author_self_tag', gender='male', q='重生复仇')['total'], 0)
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT review_status FROM standard_feature_concepts WHERE standard_concept_id='concept_pending'").fetchone()[0], 'pending')
        db.close()

    def test_platform_mapping_group_is_scoped_by_channel_and_source(self):
        db = sqlite3.connect(self.db_path)
        db.execute("INSERT INTO works VALUES(5,'qidian','m5','第二本男频','男频','玄幻','不导出')")
        db.execute("INSERT INTO works VALUES(6,'jjwxc','f6','同名女频','女频','现言','不导出')")
        db.execute("INSERT INTO works VALUES(7,'qimao','m7','第三本男频','男频','玄幻','不导出')")
        db.execute("INSERT INTO standard_feature_concepts VALUES('concept_approved','test','正式概念','','核心设定','系统设定','','','','','[]','','','test','now','now','tier2_1','','[]','dictionary','approved')")
        db.execute("INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status) VALUES('platform_original_tag',5,'qidian','平台名称','1','original_tags','now','平台名称','source_only')")
        db.execute("INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status) VALUES('platform_original_tag',7,'qimao','平台名称','1','original_tags','now','平台名称','source_only')")
        db.execute("INSERT INTO standard_feature_source_tags(source_type,work_pk,platform,raw_tag,ordinal,source_field,created_at,normalized_text,review_status) VALUES('platform_original_tag',6,'jjwxc','平台名称','1','original_tags','now','平台名称','source_only')")
        db.commit(); db.close()
        first = api.source_tags(source_type='platform_original_tag', gender='male', q='平台名称')['items'][0]
        result = api.map_source_tag_group(first['source_tag_id'], api.SourceTagGroupMapping(standard_concept_id='concept_approved'), 'male')
        self.assertEqual((result['updated'], result['gender']), (2, 'male'))
        db = sqlite3.connect(self.db_path)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='platform_original_tag' AND standard_concept_id='concept_approved'").fetchone()[0], 2)
        self.assertEqual(db.execute("SELECT COUNT(*) FROM standard_feature_source_tags WHERE source_type='author_self_tag' AND standard_concept_id='concept_approved'").fetchone()[0], 0)
        self.assertEqual(db.execute("SELECT standard_concept_id FROM standard_feature_source_tags WHERE work_pk=6 AND source_type='platform_original_tag'").fetchone()[0], None)
        db.close()

if __name__ == '__main__':
    unittest.main()
