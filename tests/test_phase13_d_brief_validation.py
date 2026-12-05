from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from webapp import app as api

def _valid_nested_body():
    return {'creation_context':{'channel':'male','genre':'Fantasy','unified_subcategory_id':'fantasy-a','display_name':'Eastern Fantasy','mapping_version':'mapping-v1','source_categories':[{'platform':'fanqie','original_category':'Fantasy'}],'strategy':'heat','target_length':500},'recommendation_snapshot':{'creation_context':{'strategy':'heat'}},'final_selection':{'platform_original_tags':[],'selected_features':[],'selected_dimensions':[]},'user_prompt':''}


def test_brief_authorization_validation_returns_safe_tag_field_error(monkeypatch):
    def reject(_payload):
        raise ValueError('platform_original_tags must contain at most 15 selections')
    monkeypatch.setattr(api.content_features,'create_brief',reject)
    with TestClient(api.app) as client:
        response=client.post('/api/v1/recommendations/brief',json=_valid_nested_body())
    assert response.status_code==422
    body=response.json()
    assert body['error_code']=='BRIEF_VALIDATION_FAILED'
    assert body['field_errors']==[{'field':'final_selection.platform_original_tags','code':'selection_limit','message':'一次最多选择15个小标签，请取消部分选择后重试。'}]
    assert 'Traceback' not in response.text


def test_brief_mapping_version_failure_is_attached_to_direction(monkeypatch):
    def reject(_payload):
        raise ValueError('mapping_version is missing or stale')
    monkeypatch.setattr(api.content_features,'create_brief',reject)
    payload=_valid_nested_body();payload['creation_context']['mapping_version']='old'
    with TestClient(api.app) as client:
        response=client.post('/api/v1/recommendations/brief',json=payload)
    assert response.status_code==422
    error=response.json()['field_errors'][0]
    assert error['field']=='creation_context.mapping_version'
    assert '分类配置已更新' in error['message']


def test_brief_pydantic_type_error_has_field_location():
    with TestClient(api.app) as client:
        response=client.post('/api/v1/recommendations/brief',json={'creation_context':'not-an-object'})
    assert response.status_code==422
    body=response.json()
    assert body['error_code']=='BRIEF_VALIDATION_FAILED'
    assert any(error['field']=='creation_context' for error in body['field_errors'])


def test_nested_brief_identifies_missing_direction_strategy_and_mapping_fields():
    with TestClient(api.app) as client:
        response=client.post('/api/v1/recommendations/brief',json={'creation_context':{'channel':'male','unified_subcategory_id':'fantasy-a'},'recommendation_snapshot':{},'final_selection':{'platform_original_tags':[],'selected_features':[]},'user_prompt':''})
    assert response.status_code==422
    fields={error['field'] for error in response.json()['field_errors']}
    assert {'creation_context.genre','creation_context.strategy','creation_context.mapping_version'}<=fields


def test_nested_brief_allows_empty_material_arrays_and_keeps_flat_client_compatibility(monkeypatch):
    monkeypatch.setattr(api.content_features,'create_brief',lambda payload:{'accepted':True,'payload':payload})
    modern={'creation_context':{'channel':'male','genre':'Fantasy','unified_subcategory_id':'fantasy-a','display_name':'Eastern Fantasy','mapping_version':'mapping-v1','source_categories':[{'platform':'fanqie','original_category':'Fantasy'}],'strategy':'heat','target_length':500},'recommendation_snapshot':{'creation_context':{'strategy':'heat'}},'final_selection':{'platform_original_tags':[],'selected_features':[],'selected_dimensions':[]},'user_prompt':''}
    with TestClient(api.app) as client:
        nested=client.post('/api/v1/recommendations/brief',json=modern)
        legacy=client.post('/api/v1/recommendations/brief',json={'channel':'male','genre':'Fantasy','original_category':'Fantasy','original_category_platform':'fanqie','strategy':'heat','target_length':500,'platform_original_tags':[],'selected_features':[]})
    assert nested.status_code==200 and nested.json()['accepted'] is True
    assert legacy.status_code==200 and legacy.json()['accepted'] is True


def test_brief_database_read_failure_is_retryable_service_error(monkeypatch):
    def unavailable(_payload):
        raise sqlite3.OperationalError('temporary read failure')
    monkeypatch.setattr(api.content_features,'create_brief',unavailable)
    with TestClient(api.app) as client:
        response=client.post('/api/v1/recommendations/brief',json=_valid_nested_body())
    assert response.status_code==503
    assert response.json()['error_code']=='BRIEF_SERVICE_UNAVAILABLE'
    assert response.json()['field_errors'][0]['field']=='service'
    assert 'temporary read failure' not in response.text
