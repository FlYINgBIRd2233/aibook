from __future__ import annotations

import hashlib
import sqlite3
import pytest

from fastapi.testclient import TestClient

from webapp import app as api
from webapp import content_features, unified_categories

pytestmark = pytest.mark.local_mapping


def _formal_db_hash():
    digest=hashlib.sha256()
    with content_features.cd.DB_PATH.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            digest.update(chunk)
    return digest.hexdigest()


def test_channel_category_queries_are_config_only_read_operations(monkeypatch):
    before=_formal_db_hash()
    def fail_if_scope_is_touched(*args,**kwargs):
        raise AssertionError('normal category selection must not query SQLite Scope')
    monkeypatch.setattr(content_features,'resolve_creation_work_scope',fail_if_scope_is_touched)
    with TestClient(api.app) as client:
        male=client.get('/api/v1/writing/categories',params={'channel':'male'})
        female=client.get('/api/v1/writing/categories',params={'channel':'female'})
    assert male.status_code==200 and len(male.json()['items'])==34
    assert len(male.json()['genres'])==12
    assert female.status_code==200 and len(female.json()['items'])==38
    assert len(female.json()['genres'])>0
    assert all(item['enabled_for_creation'] is False for item in female.json()['items'])
    assert male.json()['unmapped_source_categories']==[]
    assert female.json()['unmapped_source_categories']==[]
    assert _formal_db_hash()==before


def test_optional_unmapped_scope_read_failure_returns_category_503_with_traceback(monkeypatch,caplog,tmp_path):
    isolated_db=tmp_path/'missing-schema.sqlite3'
    sqlite3.connect(isolated_db).close()
    monkeypatch.setattr(content_features.cd,'DB_PATH',isolated_db)
    with TestClient(api.app) as client:
        response=client.get('/api/v1/writing/categories',params={'channel':'male','include_unmapped':'true'})
    assert response.status_code==503
    assert '分类配置' in response.json()['detail']
    assert '数据写入失败' not in response.json()['detail']
    assert 'Traceback (most recent call last)' in caplog.text
    assert 'no such table' in caplog.text
    assert 'resolve_creation_work_scope' in caplog.text
    assert 'categories_for_channel' in caplog.text


def test_missing_mapping_file_returns_retryable_503_without_stopping_api(monkeypatch):
    real_loader=unified_categories.load_mapping
    attempts={'count':0}
    def missing_then_restored(*args,**kwargs):
        attempts['count']+=1
        if attempts['count']==2:
            raise unified_categories.MappingConfigurationError('mapping file missing')
        return real_loader(*args,**kwargs)
    monkeypatch.setattr(unified_categories,'load_mapping',missing_then_restored)
    with TestClient(api.app) as client:
        unavailable=client.get('/api/v1/writing/categories',params={'channel':'male'})
        restored=client.get('/api/v1/writing/categories',params={'channel':'male'})
    assert unavailable.status_code==503
    assert '分类配置' in unavailable.json()['detail']
    assert restored.status_code==200
    assert restored.json()['items']
