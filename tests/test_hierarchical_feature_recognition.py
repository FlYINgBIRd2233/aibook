import csv, json, sqlite3, tempfile, unittest
from pathlib import Path
from analysis import hierarchical_feature_recognition as hr
from webapp import tag_taxonomy_admin as tag_api
from scripts.database.migration.migrate_author_self_tag_detector_v3 import migrate as migrate_detector_v3
from scripts.database.migration.migrate_author_operation_candidates_v1 import migrate as migrate_operation_candidates

class HierarchicalRecognitionTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
  self.dict={"concepts":[],"by_id":{},"by_dictionary":{},"by_keyword":{}}
  source='urban.docx'
  rows=[
   {"standard_concept_id":"p1","source_file":source,"document_scope":"fixture","dimension":"主角人设","subcategory":"身份","standard_concept_name":"穿越者","original_keywords":"穿越者、穿越","related_expressions_not_to_merge":"","applicability_rule":"fixture"},
   {"standard_concept_id":"s1","source_file":source,"document_scope":"fixture","dimension":"核心设定","subcategory":"设定","standard_concept_name":"系统面板","original_keywords":"系统、面板","related_expressions_not_to_merge":"","applicability_rule":"fixture"},
   {"standard_concept_id":"r1","source_file":source,"document_scope":"fixture","dimension":"人物关系","subcategory":"关系","standard_concept_name":"师徒关系","original_keywords":"师徒、师父","related_expressions_not_to_merge":"","applicability_rule":"fixture"},
  ]
  self.dict={"concepts":rows,"by_id":{x['standard_concept_id']:x for x in rows},"by_dictionary":{source:rows},"by_keyword":{}}
  self.scope=self.root/'scope.csv'
  with self.scope.open('w',encoding='utf-8',newline='') as f:
   w=csv.DictWriter(f,fieldnames=['source_file','channel','unified_genre','original_category_aliases','mapping_status','mapping_basis']);w.writeheader();w.writerow({'source_file':source,'channel':'male','unified_genre':'都市','original_category_aliases':'都市','mapping_status':'confirmed','mapping_basis':'fixture'})
 def tearDown(self): self.tmp.cleanup()
 def test_requires_three_short_groups_and_supported_delimiters(self):
  expected=['玄幻','系统','无敌','杀伐果断']
  self.assertEqual([x['tag'] for x in hr._concept_tags('玄幻·系统·无敌·杀伐果断。正文')],expected)
  self.assertEqual([x['tag'] for x in hr._concept_tags('【穿越】【重生】【复仇】【权谋】正文')],['穿越','重生','复仇','权谋'])
  self.assertEqual([x['tag'] for x in hr._concept_tags('都市，异能，爽文，单女主')],['都市','异能','爽文','单女主'])
  self.assertEqual([x['tag'] for x in hr._concept_tags('都市|异能/爽文｜单女主')],['都市','异能','爽文','单女主'])
  self.assertEqual([x['tag'] for x in hr._concept_tags('【穿越】、[重生]、［复仇］、权谋')],['穿越','重生','复仇','权谋'])
  self.assertEqual([x['tag'] for x in hr._concept_tags('【系统Flow2】【武道】【无敌】')],['系统Flow2','武道','无敌'])
  self.assertEqual([x['tag'] for x in hr._concept_tags('【穿越】 【重生】 【复仇】')],['穿越','重生','复仇'])
  self.assertEqual(hr._concept_tags('【大女主】'),[])
  self.assertEqual(hr._concept_tags('重生·复仇'),[])
 def test_prose_dialogue_and_previous_trial_false_positive_regressions(self):
  self.assertEqual(hr._concept_tags('测试角色甲后来取得胜利，测试角色乙负责协助。'),[])
  self.assertEqual(hr._concept_tags('合成主角获得合成道具，随后开始一段虚构冒险。'),[])
  self.assertEqual(hr._concept_tags('这是用于自动化验证的普通合成句子。'),[])
  self.assertEqual(hr._concept_tags('虚构角色在测试场景中遇到新的挑战。'),[])
  self.assertEqual(hr._concept_tags('合成世界在测试时间点开始发生变化。'),[])
  self.assertEqual(hr._concept_tags('作者有话说：新书上架，求支持！'),[])
  self.assertEqual(hr._concept_tags('系统提示：正在绑定，任务开始。'),[])
  self.assertEqual(hr._concept_tags('新书上线，欢迎阅读，求收藏。'),[])
  self.assertEqual(hr._concept_tags('“测试角色甲：这是一段普通对话。”'),[])
  self.assertEqual(hr._concept_tags('“合成角色乙：本句只用于验证识别边界。”'),[])
  self.assertEqual(hr._concept_tags('普通故事开头。随后【重生】【复仇】【逆袭】'),[])
  # Earlier 50-work preview regressions: title promotion, prose, and dialogue.
  self.assertEqual(hr._concept_tags('虚构网剧《合成剧目甲》由合成团队制作。'),[])
  self.assertEqual(hr._concept_tags('【合成短剧《合成剧目乙》】【剧情提示】【阅读说明】【合成提示】'),[])
  self.assertEqual([x['tag'] for x in hr._concept_tags('【合成类型甲】【合成设定乙】【合成标签丙】【合成规则丁】测试正文')],['合成类型甲','合成设定乙','合成标签丙','合成规则丁'])
  self.assertEqual(hr._concept_tags('测试角色甲经历了一段虚构的困难时期。'),[])
  self.assertEqual(hr._concept_tags('“测试角色甲：这是普通对话。” “测试角色乙：收到。”'),[])
 def test_candidate_levels_apply_after_valid_block_and_preserve_source_order(self):
  tags=hr._concept_tags('【杀伐果断】【重生复仇】【神级签到系统机制保障】【诸天万界神级签到系统持久机制设定】正文从这里开始。')
  self.assertEqual([x['tag'] for x in tags],['杀伐果断','重生复仇','神级签到系统机制保障','诸天万界神级签到系统持久机制设定'])
  self.assertEqual([x['chinese_char_count'] for x in tags],[4,4,10,16])
  self.assertEqual([x['candidate_level'] for x in tags],['priority','priority','extended','long_text'])
  mixed=hr._concept_tags('【系统Flow2】【武道】【无敌】')
  self.assertEqual((mixed[0]['chinese_char_count'],mixed[0]['character_type'],mixed[0]['candidate_level']),(2,'mixed','priority'))
  self.assertEqual(tags[0]['original_text'],'【杀伐果断】')
 def test_block_detection_is_separate_from_item_splitting_and_keeps_provenance(self):
  cases=[
   ('【标签A、标签B、标签C】正文',['标签A','标签B','标签C'],'bracket_internal_split','high'),
   ('【标签A+标签B+标签C】正文',['标签A','标签B','标签C'],'bracket_internal_split','high'),
   ('【标签A/标签B/标签C】正文',['标签A','标签B','标签C'],'bracket_internal_split','high'),
   ('【标签A】+[标签B]+［标签C］正文',['标签A','标签B','标签C'],'mixed_bracket_and_symbol','high'),
   ('标签A·标签B·标签C。正文',['标签A','标签B','标签C'],'unbracketed_delimited_list','medium'),
   ('【全能法爷：控场+辅助+输出】正文',['全能法爷','控场','辅助','输出'],'bracket_internal_split','high'),
  ]
  for source,expected,method,confidence in cases:
   with self.subTest(source=source):
    block=hr._detect_author_tag_blocks(source)[0]
    self.assertEqual([x['tag'] for x in hr._concept_tags(source)],expected)
    self.assertEqual(source[block['block_start']:block['block_end']],block['original_block'])
    self.assertNotIn('正文',block['original_block'])
    self.assertEqual(block['detection_method'],method)
    self.assertEqual(block['confidence'],confidence)
    self.assertTrue(all(x['original_block']==block['original_block'] for x in block['items']))
    self.assertEqual([x['tag_order'] for x in block['items']],list(range(1,len(expected)+1)))
 def test_one_or_two_explicit_items_are_low_confidence_only(self):
  for source in ('【大女主】','重生·复仇','【重生】【复仇】','【重生、复仇】'):
   with self.subTest(source=source):
    self.assertEqual(hr._concept_tags(source),[])
    blocks=hr._detect_author_tag_blocks(source)
    self.assertTrue(blocks)
    self.assertEqual(blocks[0]['confidence'],'low')
    self.assertFalse(blocks[0]['eligible'])
  sentence='【主角意外获得系统】【从此开启逆袭人生】【王者归来】'
  self.assertEqual(hr._concept_tags(sentence),[])
  self.assertEqual(hr._detect_author_tag_blocks(sentence)[0]['confidence'],'low')
 def test_structured_detection_metadata_is_saved_by_api_in_temp_db_only(self):
  db_path=self.root/'tag_metadata.sqlite3'
  db=sqlite3.connect(db_path)
  db.executescript("""
   CREATE TABLE works(work_pk INTEGER PRIMARY KEY,gender TEXT,platform TEXT,description TEXT);
   CREATE TABLE standard_feature_source_tags(
    source_tag_id INTEGER PRIMARY KEY,source_type TEXT,work_pk INTEGER,platform TEXT,raw_tag TEXT,ordinal INTEGER,
    source_field TEXT,evidence_start INTEGER,evidence_end INTEGER,created_at TEXT,normalized_text TEXT,
    chinese_char_count INTEGER,other_char_count INTEGER,character_count INTEGER,character_type TEXT,
    candidate_level TEXT,review_status TEXT,original_block TEXT,original_item TEXT,block_start INTEGER,block_end INTEGER,
    detection_method TEXT,detection_confidence TEXT,
    UNIQUE(source_type,work_pk,raw_tag,ordinal,source_field));
   INSERT INTO works VALUES(100,'male','fixture','【传统玄幻】【杀伐果断】【热血】正文开始。');
  """)
  db.commit();db.close()
  migrate_operation_candidates(db_path)
  old_path=tag_api.DB_PATH;tag_api.DB_PATH=str(db_path)
  try:
   result=tag_api.extract_author_tags(tag_api.AuthorTagExtractionBatch(work_pks=[100]))
  finally:tag_api.DB_PATH=old_path
  self.assertEqual((result['tags_extracted'],result['new_records']), (3,3))
  db=sqlite3.connect(db_path)
  rows=db.execute('SELECT raw_tag,normalized_text,ordinal,review_status,original_block,detection_method,detection_confidence FROM standard_feature_source_tags ORDER BY ordinal').fetchall();db.close()
  self.assertEqual([x[1] for x in rows],['传统玄幻','杀伐果断','热血'])
  self.assertTrue(all(x[0] and x[4]=='【传统玄幻】【杀伐果断】【热血】' and x[5]=='bracket_sequence' and x[6]=='high' and x[3]=='pending' for x in rows))
 def test_author_operation_candidates_persist_separately_in_temp_db(self):
  db_path=self.root/'operation_storage.sqlite3';db=sqlite3.connect(db_path)
  db.executescript("""
   CREATE TABLE works(work_pk INTEGER PRIMARY KEY,gender TEXT,platform TEXT,description TEXT,title TEXT,platform_work_id TEXT,original_category TEXT);
   CREATE TABLE standard_feature_source_tags(
    source_tag_id INTEGER PRIMARY KEY,source_type TEXT,work_pk INTEGER,platform TEXT,raw_tag TEXT,ordinal INTEGER,
    source_field TEXT,evidence_start INTEGER,evidence_end INTEGER,created_at TEXT,normalized_text TEXT,
    chinese_char_count INTEGER,other_char_count INTEGER,character_count INTEGER,character_type TEXT,
    candidate_level TEXT,review_status TEXT,original_block TEXT,original_item TEXT,block_start INTEGER,block_end INTEGER,
    detection_method TEXT,detection_confidence TEXT,
    UNIQUE(source_type,work_pk,raw_tag,ordinal,source_field));
   CREATE TABLE standard_feature_tag_audit_log(target_type TEXT,target_id TEXT,action TEXT,old_value TEXT,new_value TEXT,reviewer TEXT,created_at TEXT);
   INSERT INTO works VALUES(101,'female','fixture','【刚开分】【大女主】【重生复仇】【已签约】【追妻火葬场】正文','Fixture Book','F-101','女频');
  """);db.commit();db.close();migrate_operation_candidates(db_path)
  old_path=tag_api.DB_PATH;tag_api.DB_PATH=str(db_path)
  try: result=tag_api.extract_author_tags(tag_api.AuthorTagExtractionBatch(work_pks=[101]))
  finally: tag_api.DB_PATH=old_path
  db=sqlite3.connect(db_path)
  content=db.execute("SELECT normalized_text,review_status FROM standard_feature_source_tags WHERE source_type='author_self_tag' ORDER BY ordinal").fetchall()
  operations=db.execute("SELECT normalized_text,record_kind,operation_type,review_status FROM author_description_operation_candidates ORDER BY start_position").fetchall();db.close()
  self.assertEqual([x[0] for x in content],['大女主','重生复仇','追妻火葬场'])
  self.assertEqual([x[0] for x in operations],['刚开分','已签约'])
  self.assertTrue(all(x[1]=='pending' for x in content) and all(x[3]=='pending' for x in operations))
  self.assertEqual(result['operation_infos_saved'],2)
  old_path=tag_api.DB_PATH;tag_api.DB_PATH=str(db_path)
  try:
   queried=tag_api.author_operation_records(gender='female',record_kind='operation_info',review_status='pending')
   op_stats=tag_api.author_operation_stats(gender='female',record_kind='operation_info')
   content_stats=tag_api.author_source_tag_stats(gender='female')
   candidate_db=sqlite3.connect(db_path);candidate_id=candidate_db.execute('SELECT candidate_id FROM author_description_operation_candidates ORDER BY candidate_id LIMIT 1').fetchone()[0];candidate_db.close()
   review=tag_api.review_author_operation(candidate_id,tag_api.AuthorOperationReview(status='approved'))
  finally:tag_api.DB_PATH=old_path
  self.assertEqual(queried['total'],2)
  self.assertEqual(op_stats['total'],2)
  self.assertEqual(content_stats['total'],3)
  self.assertEqual(review['review_status'],'approved')
 def test_author_operation_routing_mixed_order_uncertainty_and_prose_boundaries(self):
  cases=[
   ('【大女主】【重生复仇】【追妻火葬场】正文',['大女主','重生复仇','追妻火葬场'],[],[]),
   ('【无系统】【杀伐果断】【传统玄幻】正文',['无系统','杀伐果断','传统玄幻'],[],[]),
   ('穿越+架空+空间+医毒。正文',['穿越','架空','空间','医毒'],[],[]),
   ('【刚开分】正文',[],['刚开分'],[]),
   ('【已签约】【实体书已出】正文',[],['已签约','实体书已出'],[]),
   ('【刚开分】【大女主】【重生复仇】【已签约】【追妻火葬场】正文',
    ['大女主','重生复仇','追妻火葬场'],['刚开分','已签约'],[]),
   ('【大女主】【重生复仇】【追妻火葬场】每日上午九点更新。',
    ['大女主','重生复仇','追妻火葬场'],['每日上午九点更新'],[]),
   ('每日上午九点更新。【大女主】【重生复仇】【追妻火葬场】',
    ['大女主','重生复仇','追妻火葬场'],['每日上午九点更新'],[]),
   ('三年后王者归来，任你权势滔天。',[],[],[]),
   ('作者公告：本周末停更一天。',[],['作者公告：本周末停更一天'],[]),
   ('求票，求收藏。',[],['求票','求收藏'],[]),
   ('每日更新，日更万字。',[],['每日更新','日更万字'],[]),
   ('【已签约】【已出版】',[],['已签约','已出版'],[]),
   ('【刚开分】【评分已开】',[],['刚开分','评分已开'],[]),
   ('【签约作者的重生复仇故事】',[],[],['签约作者的重生复仇故事']),
   ('【已签约】【空间经营】【更新流】',[],['已签约'],['空间经营','更新流']),
   ('“求收藏”的主角获得系统，从此开始冒险。',[],[],[]),
   ('人物对白：“我已签约这本书了。”',[],[],[]),
   ('【活动公告】【日更万字】【求五星好评】',[],['活动公告','日更万字','求五星好评'],[]),
   ('普通剧情开头。随后【大女主】【重生复仇】【追妻火葬场】',[],[],[]),
  ]
  for source,expected_content,expected_ops,expected_review in cases:
   with self.subTest(source=source):
    routed=hr.classify_author_preface(source)
    self.assertEqual([x['normalized_text'] for x in routed['content_tags']],expected_content)
    self.assertEqual([x['normalized_text'] for x in routed['operation_infos']],expected_ops)
    self.assertEqual([x['normalized_text'] for x in routed['uncertain_candidates']],expected_review)
  mixed=hr.classify_author_preface('【刚开分】【大女主】【重生复仇】【已签约】【追妻火葬场】')
  self.assertEqual(sorted(x['tag_order'] for x in mixed['content_tags']+mixed['operation_infos']),[1,2,3,4,5])
  self.assertEqual([x['original_block'] for x in mixed['content_tags']+mixed['operation_infos']],['【刚开分】【大女主】【重生复仇】【已签约】【追妻火葬场】']*5)
  self.assertEqual(hr._concept_tags('【刚开分】【大女主】【重生复仇】【已签约】【追妻火葬场】'),mixed['content_tags'])
 def test_operation_candidate_migration_is_additive_idempotent_and_rollback_safe(self):
  db_path=self.root/'operation_migration.sqlite3';db=sqlite3.connect(db_path)
  db.executescript('CREATE TABLE works(work_pk INTEGER PRIMARY KEY); INSERT INTO works VALUES(1); CREATE TABLE standard_feature_concepts(id INTEGER); CREATE TABLE standard_feature_relations(id INTEGER);')
  db.commit();db.close()
  first=migrate_operation_candidates(db_path);second=migrate_operation_candidates(db_path)
  self.assertTrue(first['created']);self.assertTrue(second['already_existed']);self.assertEqual(first['integrity_check'],'ok')
  db=sqlite3.connect(db_path);db.execute("INSERT INTO author_description_operation_candidates(work_pk,gender,platform,record_kind,original_block,original_item,normalized_text,operation_type,classification_reason,detection_confidence,detection_method,start_position,end_position,tag_order,created_at,updated_at) VALUES(1,'男频','fixture','operation_info','【已签约】','已签约','已签约','contract_status','明确状态','high','fixture',0,6,1,'now','now')");db.commit();db.close()
  result=__import__('scripts.database.migration.migrate_author_operation_candidates_v1',fromlist=['rollback']).rollback(db_path)
  self.assertTrue(result['table_removed']);self.assertEqual(result['records_removed'],1);self.assertEqual(result['integrity_check'],'ok')
 def test_metadata_migration_is_additive_and_idempotent_on_temp_db(self):
  db_path=self.root/'migration.sqlite3';db=sqlite3.connect(db_path)
  db.execute('CREATE TABLE standard_feature_source_tags(source_tag_id INTEGER PRIMARY KEY,source_type TEXT NOT NULL)')
  db.executemany('INSERT INTO standard_feature_source_tags(source_type) VALUES(?)',[('author_self_tag',),('platform_original_tag',)])
  db.commit();db.close()
  self.assertEqual(migrate_detector_v3(db_path),{'author_self_tag':1,'platform_original_tag':1,'columns_added':6})
  self.assertEqual(migrate_detector_v3(db_path),{'author_self_tag':1,'platform_original_tag':1,'columns_added':0})
  db=sqlite3.connect(db_path);columns={r[1] for r in db.execute('PRAGMA table_info(standard_feature_source_tags)')};count=db.execute('SELECT COUNT(*) FROM standard_feature_source_tags').fetchone()[0];db.close()
  self.assertTrue({'original_block','original_item','block_start','block_end','detection_method','detection_confidence'}.issubset(columns))
  self.assertEqual(count,2)
 def test_previous_failed_50_trial_prefixes_are_regressions(self):
  cases=[
   ('虚构网剧《合成剧目己》由合成团队制作。',[]),
   ('【传统玄幻】【杀伐果断】【热血】【剑修】【微群像】秦云意外开启太古封神殿。',['传统玄幻','杀伐果断','热血','剑修','微群像']),
   ('【传统玄幻】【背景逆天】【剑修】【无系统】亿万年前，鸿蒙时代，混沌初开。',['传统玄幻','背景逆天','剑修','无系统']),
   ('合成角色失去能力后发现了一个虚构空间。',[]),
   ('合成历三年冬，虚构阵营之间发生了一次冲突。',[]),
   ('测试角色甲经历多次循环后获得一件合成道具。',[]),
   ('虚构角色在合成场景中遇到新的测试挑战。',[]),
   ('这是仅用于测试的普通合成文本。',[]),
   ('【合成提示甲】【合成类型乙】【合成角色丙】【合成标签丁】虚构正文。',['合成提示甲','合成类型乙','合成角色丙','合成标签丁']),
   ('【合成短剧《合成作品戊》】【剧情提示】【阅读说明】【合成提示】合成正文。',[]),
   ('“美女，你搞错了，我不是你约的人。”',[]),
   ('测试角色乙在合成情节中遇到困难并寻找解决办法。',[]),
  ]
  for source,expected in cases:
   with self.subTest(source=source):
    self.assertEqual([x['tag'] for x in hr._concept_tags(source)],expected)
 def test_synthetic_regression_fixture(self):
  fixture=Path(__file__).parent/'fixtures'/'author_tag_detection_synthetic_cases.json'
  cases=json.loads(fixture.read_text(encoding='utf-8'))
  self.assertEqual(len(cases),10)
  for case in cases:
   with self.subTest(fixture_id=case['fixture_id']):
    self.assertEqual([x['tag'] for x in hr._concept_tags(case['description_excerpt'])],case['expected_tags'])
 def test_author_tag_exact_mapping_and_unmatched_retained(self):
  result=hr.recognize_work(work={'work_pk':1,'channel':'male','genre':'都市','original_category':'都市','description':'【穿越】【神秘血脉】【高武】主角后来遇见师父。'},scope_map_path=self.scope,dictionary=self.dict)
  self.assertEqual([x['standard_concept_id'] for x in result['recognition_sources']['author_tags']],['p1'])
  self.assertEqual(result['unmatched_author_tags'][0]['tag'],'神秘血脉')
  self.assertIn('主角人设',result['dimension_results']); self.assertEqual(result['dimension_results']['主角人设'][0]['evidence_text'],'穿越')
  feat=result['dimension_results']['主角人设'][0]
  self.assertEqual(feat['auto_quality_status'],'auto_accepted')
  record=hr.to_import_records(result,dictionary=self.dict)[0]
  self.assertEqual(record['standard_concept_id'],'p1');self.assertEqual(record['applicable_dictionary_sources'],['urban.docx'])
  self.assertEqual(record['auto_quality_status'],'auto_accepted');self.assertTrue(record['auto_quality_reason'])
 def test_no_author_tags_uses_local_dimension_matching_and_keeps_empty_dimensions(self):
  result=hr.recognize_work(work={'work_pk':2,'channel':'male','genre':'都市','original_category':'都市','description':'主角穿越到了这里，并获得系统面板。'},scope_map_path=self.scope,dictionary=self.dict)
  self.assertGreaterEqual(len(result['recognition_sources']['local_dictionary']),2)
  self.assertEqual(result['dimension_status']['人物关系'],'unmatched')
 def test_fallback_only_for_clue_dimensions_and_never_overwrites_local(self):
  calls=[]
  def mock(messages):
   payload=json.loads(messages[1]['content']); calls.append(payload)
   self.assertEqual(payload['missing_dimensions'],['核心设定'])
   return {'dimension_results':[
    {'dimension':'核心设定','concepts':[]},
    {'dimension':'主角人设','concepts':[{'standard_concept_id':'p1','evidence_text':'穿越','reason':'malicious overwrite'}]}]}
  result=hr.recognize_work(work={'work_pk':3,'channel':'male','genre':'都市','original_category':'都市','description':'【穿越】【未知特色】【高武】主角获得系统面板。'},scope_map_path=self.scope,dictionary=self.dict,fallback_provider=mock)
  self.assertEqual(len(calls),1); self.assertEqual(result['dimension_status']['主角人设'],'matched')
  self.assertEqual(len(result['dimension_results']['主角人设']),1)
  self.assertEqual(result['fallback_rejected'][0]['reason'],'dimension not requested or invalid block')
 def test_no_clear_clue_means_no_mock_call_and_empty_dimensions_are_valid(self):
  calls=[]
  result=hr.recognize_work(work={'work_pk':4,'channel':'male','genre':'都市','original_category':'都市','description':'很短。'},scope_map_path=self.scope,dictionary=self.dict,fallback_provider=lambda m:calls.append(m))
  self.assertEqual(calls,[]); self.assertGreater(len(result['insufficient_information_dimensions']),0)
 def test_fallback_rejects_invalid_id_wrong_dimension_and_missing_evidence(self):
  allowed=self.dict['concepts']
  payload={'dimension_results':[{'dimension':'核心设定','concepts':[
   {'standard_concept_id':'bad','evidence_text':'系统','reason':'x'},
   {'standard_concept_id':'p1','evidence_text':'穿越','reason':'x'},
   {'standard_concept_id':'s1','evidence_text':'不存在','reason':'x'},
   {'standard_concept_id':'s1','evidence_text':'系统','reason':'valid'}]}]}
  ok,rejected=hr.validate_fallback(payload,description='系统出现。',missing_dimensions=['核心设定'],allowed_concepts=allowed)
  self.assertEqual([x['standard_concept_id'] for x in ok],['s1']);self.assertEqual(len(rejected),3)

 def test_fallback_valid_evidence_is_uncertain_and_has_import_fields(self):
  def mock(messages):
   payload=json.loads(messages[1]['content'])
   blocks=[]
   for d in payload['missing_dimensions']:
    concepts=[{'standard_concept_id':'s1','evidence_text':'系统面板','reason':'explicit clue'}] if d=='核心设定' else []
    blocks.append({'dimension':d,'concepts':concepts})
   return {'dimension_results':blocks}
  result=hr.recognize_work(work={'work_pk':5,'channel':'male','genre':'都市','original_category':'都市','description':'【穿越】【未知特色】【高武】主角获得系统面板。'},scope_map_path=self.scope,dictionary=self.dict,fallback_provider=mock)
  self.assertEqual([x['standard_concept_id'] for x in result['dimension_results']['主角人设']],['p1'])
  feature=result['dimension_results']['核心设定'][0]
  self.assertEqual(feature['standard_concept_id'],'s1');self.assertEqual(feature['auto_quality_status'],'auto_uncertain')
  self.assertEqual(feature['evidence_text'],'系统面板')
  records=hr.to_import_records(result,dictionary=self.dict)
  self.assertEqual(next(x for x in records if x['standard_concept_id']=='s1')['auto_quality_status'],'auto_uncertain')

if __name__=='__main__': unittest.main()
