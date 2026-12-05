
import json
from pathlib import Path
from webapp.unified_categories import (
    MappingConfigurationError, categories_for_channel, load_mapping,
    resolve_subcategory, resolve_mapped_creation_scope, validate_mapping_sources_against_scope,
)
import pytest
pytestmark = [pytest.mark.local_snapshot, pytest.mark.local_mapping]

ROOT=Path(__file__).resolve().parents[1]
CONFIG=ROOT/'phase13_workspace/phase13_mapping/unified_subcategory_mapping_all_channels_v1.json'

def test_mapping_configuration_has_both_channels_and_unique_source_pairs():
    data=load_mapping(CONFIG)
    assert data['mapping_version']=='phase13-all-channel-v1'
    assert len(data['channels']['male']['groups'])==34
    assert len(data['channels']['female']['groups'])==38
    validate_mapping_sources_against_scope(data)

def test_category_lookup_keeps_female_categories_but_disables_creation():
    female=categories_for_channel('female',path=CONFIG)
    assert female['items'] and all(x['enabled_for_creation'] is False for x in female['items'])
    male=categories_for_channel('male',genre='玄幻奇幻',path=CONFIG)
    assert male['items'] and all(x['genre']=='玄幻奇幻' for x in male['items'])

def test_resolve_subcategory_returns_exact_original_identity_pairs():
    result=resolve_subcategory('male','玄幻奇幻','male_eastern_fantasy',path=CONFIG)
    assert result['source_categories']==[
        {'platform':'fanqie','original_category':'传统玄幻'},
        {'platform':'qidian','original_category':'玄幻'},
        {'platform':'qimao','original_category':'玄幻奇幻 / 东方玄幻'},
    ]

def test_duplicate_source_identity_across_ids_is_rejected(tmp_path):
    data=json.loads(CONFIG.read_text(encoding='utf-8'))
    first=data['channels']['male']['groups'][0]
    copy=json.loads(json.dumps(first)); copy['unified_subcategory_id']='different-id'
    data['channels']['male']['groups'].append(copy)
    file=tmp_path/'mapping.json'; file.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
    with pytest.raises(MappingConfigurationError,match='duplicate unified_subcategory_id|source identity maps'):
        load_mapping(file)

def test_missing_mapping_version_fails_closed(tmp_path):
    data=json.loads(CONFIG.read_text(encoding='utf-8')); data.pop('mapping_version')
    file=tmp_path/'mapping.json'; file.write_text(json.dumps(data),encoding='utf-8')
    with pytest.raises(MappingConfigurationError,match='mapping_version'):
        load_mapping(file)


def test_mapped_scope_is_exact_pair_union_and_unique_work_pk():
    from webapp.content_features import resolve_creation_work_scope
    mapped=resolve_mapped_creation_scope('male','玄幻奇幻','male_eastern_fantasy',path=CONFIG)
    pairs={(x['platform'],x['original_category']) for x in mapped['source_categories']}
    expected={int(x['work_pk']) for x in resolve_creation_work_scope('male',genre='玄幻奇幻')
              if x['feature_eligible'] and (x['platform'],x['original_category_value']) in pairs}
    got=[int(x['work_pk']) for x in mapped['works']]
    assert set(got)==expected
    assert len(got)==len(set(got))==mapped['sample_size']

def test_female_mapped_creation_scope_remains_closed():
    with pytest.raises(PermissionError,match='disabled'):
        resolve_mapped_creation_scope('female','古代','female_ancient_romance',path=CONFIG)

def test_category_query_route_exposes_both_channels_and_creation_flag():
    from fastapi.testclient import TestClient
    from webapp.app import app
    with TestClient(app) as client:
        male=client.get('/api/v1/writing/categories',params={'channel':'male'})
        female=client.get('/api/v1/writing/categories',params={'channel':'female'})
    assert male.status_code==200 and male.json()['items']
    assert female.status_code==200 and female.json()['items']
    assert isinstance(male.json()['unmapped_source_categories'],list)
    assert all(item['mapping_status']=='unmapped' and item['platform'] and item['original_category'] for item in male.json()['unmapped_source_categories'])
    assert all(item['enabled_for_creation'] for item in male.json()['items'])
    assert not any(item['enabled_for_creation'] for item in female.json()['items'])


def test_mapped_options_recomputes_real_cross_platform_scope_and_strategy():
    from webapp.content_features import writing_options
    result=writing_options('male','玄幻奇幻',strategy='heat',unified_subcategory_id='male_eastern_fantasy',mapping_version='phase13-all-channel-v1')
    assert result['sample_size']==143
    assert result['unified_subcategory_id']=='male_eastern_fantasy'
    assert result['mapping_version']=='phase13-all-channel-v1'
    assert len(result['source_categories'])==3
    assert result['recommendation_snapshot']['sample_metadata']['sample_size']==143
    sr=result['strategy_recommendations']
    assert sr['ranked_unique_work_count']>0
    assert sr['tag_recommendations'] and sr['feature_recommendations']
    assert all(tag['platform'] for tag in sr['tag_recommendations'])
    assert all(feature['feature_namespace']=='standard' and feature['feature_id'] for feature in sr['feature_recommendations'])

def test_mapped_scope_recomputes_all_four_strategy_rank_sources():
    from webapp.content_features import STRATEGY_RANK_CATEGORIES, writing_options
    for strategy, expected_categories in STRATEGY_RANK_CATEGORIES.items():
        result=writing_options('male','\u7384\u5e7b\u5947\u5e7b',strategy=strategy,unified_subcategory_id='male_eastern_fantasy',mapping_version='phase13-all-channel-v1')
        assert result['sample_size']==143
        recommendation=result['strategy_recommendations']
        assert recommendation['rank_categories']==list(expected_categories)
        assert all(x['feature_namespace']=='standard' for x in recommendation['feature_recommendations'])
        if recommendation['status']=='available':
            assert recommendation['tag_recommendations'] and recommendation['feature_recommendations']

def test_mapped_options_rejects_stale_version_and_female_creation():
    from webapp.content_features import writing_options
    with pytest.raises(ValueError,match='stale'):
        writing_options('male','\u7384\u5e7b\u5947\u5e7b',strategy='heat',unified_subcategory_id='male_eastern_fantasy',mapping_version='old-version')
    with pytest.raises(PermissionError,match='disabled'):
        writing_options('female','\u53e4\u4ee3',strategy='heat',unified_subcategory_id='female_ancient_romance',mapping_version='phase13-all-channel-v1')


def test_mapped_options_brief_generate_save_read_round_trip_isolated(tmp_path, monkeypatch):
    import sqlite3
    from fastapi.testclient import TestClient
    from webapp import app as api
    from webapp import classification_data as cd
    from webapp import content_features as cf

    source=sqlite3.connect(f'file:{cd.DB_PATH.as_posix()}?mode=ro',uri=True)
    isolated=tmp_path/'phase13-mapped-flow.sqlite3'
    target=sqlite3.connect(isolated)
    try: source.backup(target)
    finally: target.close(); source.close()
    monkeypatch.setattr(cd,'DB_PATH',isolated)
    monkeypatch.setattr(cf.cd,'DB_PATH',isolated)
    monkeypatch.setattr(api,'_WRITING_REQUESTS',{})
    monkeypatch.setattr(api,'deepseek_configuration',lambda:{'api_key':'test-key'})
    monkeypatch.setattr(api,'register_deepseek_provider',lambda service:None)
    calls=[]
    monkeypatch.setattr(api.ai_service,'run',lambda action,**kwargs: calls.append((action,kwargs)) or {'status':'complete','result':{'text':'x'*400,'model':'isolated-mock'}})
    version='phase13-all-channel-v1'
    with TestClient(api.app) as client:
        options_response=client.post('/api/v1/writing/options',json={'channel':'male','genre':'\u7384\u5e7b\u5947\u5e7b','unified_subcategory_id':'male_eastern_fantasy','mapping_version':version,'strategy':'heat'})
        assert options_response.status_code==200,options_response.text
        options=options_response.json()
        invalid_scope=client.post('/api/v1/writing/options',json={'channel':'male','genre':'\u7384\u5e7b\u5947\u5e7b','unified_subcategory_id':'does-not-exist','mapping_version':version,'strategy':'heat'})
        assert invalid_scope.status_code==422
        feature=next(x for x in options['features'] if x['feature_namespace']=='standard')
        selection={'platform_original_tags':[{'platform':options['original_tags'][0]['platform'],'tag':options['original_tags'][0]['name']}],
                   'selected_features':[{'feature_namespace':'standard','feature_id':feature['feature_id'],'dimension':feature['dimension']}],
                   'selected_dimensions':[feature['dimension']]}
        context={'channel':'male','genre':'\u7384\u5e7b\u5947\u5e7b','original_category':'','original_category_platform':'',
                 'unified_subcategory_id':'male_eastern_fantasy','display_name':options['display_name'],
                 'mapping_version':version,'source_categories':options['source_categories'],'strategy':'heat','target_length':300,
                 'selected_dimensions':[feature['dimension']],'test_mode':False}
        brief_response=client.post('/api/v1/recommendations/brief',json={'creation_context':context,'recommendation_snapshot':options['recommendation_snapshot'],'final_selection':selection,'user_prompt':'Keep the lead character\'s agency.'})
        assert brief_response.status_code==200,brief_response.text
        brief=brief_response.json()
        assert brief['creation_context']['unified_subcategory_id']==context['unified_subcategory_id']
        assert brief['creation_context']['mapping_version']==version
        assert brief['creation_context']['source_categories']==options['source_categories']
        stale=dict(context,mapping_version='old-mapping')
        assert client.post('/api/v1/recommendations/brief',json={'creation_context':stale,'final_selection':selection}).status_code==422
        unauthorized={'platform_original_tags':selection['platform_original_tags'],'selected_features':[{'feature_namespace':'standard','feature_id':'not-authorized'}]}
        assert client.post('/api/v1/recommendations/brief',json={'creation_context':context,'final_selection':unauthorized}).status_code==422
        stale_generate={**brief['creation_context'],'mapping_version':'old-mapping'}
        assert client.post('/api/v1/writing/generate',json={'creation_context':stale_generate,'recommendation_snapshot':brief['recommendation_snapshot'],'final_selection':brief['final_selection'],'user_prompt':brief['user_prompt']}).status_code==422
        generated_response=client.post('/api/v1/writing/generate',json={'creation_context':brief['creation_context'],'recommendation_snapshot':brief['recommendation_snapshot'],'final_selection':brief['final_selection'],'user_prompt':brief['user_prompt']})
        assert generated_response.status_code==200,generated_response.text
        generated=generated_response.json()
        config=generated['configuration']
        assert config['structured_brief']['final_selection']==brief['final_selection']
        assert config['structured_brief']['source_categories']==options['source_categories']
        assert calls[0][1]['configuration_data']['structured_brief']['final_selection']==brief['final_selection']
        save_config={**config,'creation_context':brief['creation_context'],'recommendation_snapshot':brief['recommendation_snapshot'],'final_selection':brief['final_selection']}
        save_response=client.post('/api/v1/writing/works',json={'title':options['display_name'],'body':generated['result']['text'],'channel':'male','genre':context['genre'],'strategy':'heat','configuration':save_config,'model_name':'isolated-mock'})
        assert save_response.status_code==200,save_response.text
        work_id=save_response.json()['work_id']
        read_response=client.get(f'/api/v1/writing/works/{work_id}')
        assert read_response.status_code==200
        saved=read_response.json()['configuration']
        assert saved['final_selection']==brief['final_selection']
        assert saved['creation_context']['unified_subcategory_id']==context['unified_subcategory_id']
        assert saved['creation_context']['source_categories']==options['source_categories']
