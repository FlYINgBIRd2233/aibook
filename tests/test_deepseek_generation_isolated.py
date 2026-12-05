from fastapi.testclient import TestClient

from webapp import app as api


def _options(*args,**kwargs):
    return {"sample_size":2,"dimensions":["relationship"],"features":[{"feature_key":"f_ok","feature_name":"server canonical feature","dimension":"relationship","evidence_text":"abstract relational clue","source_titles":"sample one,sample two"}],
            "original_tags":[{"name":"sweet","tag_id":"qidian:sweet","platform":"qidian","work_count":1},
                             {"name":"sweet","tag_id":"fanqie:sweet","platform":"fanqie","work_count":1}]}


def _body(target_length=800):
    return {"configuration":{"channel":"female","genre":"modern","original_category":"romance","strategy":"innovation","dimension":"relationship","target_length":target_length,"original_tags":["sweet"],"original_tag_sources":[{"platform":"qidian","tag":"sweet"}],"selected_dimensions":["relationship"],"features":[{"feature_key":"f_ok","name":"client forgery","dimension":"fake"}]},"user_requirements":"hopeful ending"}


def test_api_builds_server_authorized_prompt_configuration(monkeypatch):
    calls=[]
    monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
    monkeypatch.setattr(api.content_features,"writing_options",_options)
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    def run(action,**kwargs): calls.append((action,kwargs));return {"status":"complete","result":{"text":"x"*600,"model":"mock","usage":{"source":"estimated"}}}
    monkeypatch.setattr(api.ai_service,"run",run)
    with TestClient(api.app) as client:
        response=client.post("/api/v1/writing/generate",json=_body())
    assert response.status_code==200
    action,payload=calls[0]
    cfg=payload["configuration_data"]
    assert action=="generate_prose"
    assert (cfg["channel"],cfg["genre"],cfg["original_category"],cfg["strategy"])==("female","modern","romance","innovation")
    assert cfg["features"]==[{"feature_key":"f_ok","name":"server canonical feature","dimension":"relationship"}]
    assert cfg["selected_feature_context"][0]["evidence"]=="abstract relational clue"
    assert cfg["original_tags"]==["sweet"] and cfg["target_length"]==800
    assert cfg["original_tag_sources"]==[{"platform":"qidian","tag":"sweet"}]
    assert cfg["structured_brief"]["genre"]=="modern"
    assert cfg["structured_brief"]["original_tag_sources"]==[{"platform":"qidian","tag":"sweet"}]
    assert cfg["structured_brief"]["features"][0]["name"]=="server canonical feature"
    assert cfg["structured_brief"]["user_requirements"]=="hopeful ending"
    assert cfg["structured_brief"]["target_length"]==800
    assert cfg["user_requirements"]=="hopeful ending"
    assert len(cfg["structured_brief"]["features"])==1
    assert payload["user_requirements"]=="hopeful ending"
    assert response.json()["result"]["character_count"]==600
    from analysis.deepseek_provider import _prompt
    assert '"platform_original_tag_sources":[{"platform":"qidian","tag":"sweet"}]' in _prompt(cfg)[1]["content"]


def test_api_rejects_bad_scope_tags_length_and_short_output(monkeypatch):
    monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
    monkeypatch.setattr(api.content_features,"writing_options",_options)
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    monkeypatch.setattr(api.ai_service,"run",lambda *a,**k:{"status":"complete","result":{"text":"too short"}})
    with TestClient(api.app) as client:
        bad_length=client.post("/api/v1/writing/generate",json=_body(100))
        bad_tag_body=_body();bad_tag_body["configuration"]["original_tags"]=["not-in-scope"]
        bad_tag=client.post("/api/v1/writing/generate",json=bad_tag_body)
        bad_source_body=_body();bad_source_body["configuration"]["original_tag_sources"]=[{"platform":"other","tag":"sweet"}]
        bad_source=client.post("/api/v1/writing/generate",json=bad_source_body)
        short=client.post("/api/v1/writing/generate",json=_body())
    assert bad_length.status_code==422
    assert bad_tag.status_code==422
    assert bad_source.status_code==422
    assert short.status_code==502


def test_provider_failures_are_mapped_without_saving(monkeypatch):
    monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
    monkeypatch.setattr(api.content_features,"writing_options",_options)
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    saved=[]
    monkeypatch.setattr(api.content_features,"save_writing_work",lambda *a,**k:saved.append((a,k)))
    def fail(*a,**k):
        from analysis.deepseek_provider import ProviderError
        raise ProviderError("rate limited",http_status=429)
    monkeypatch.setattr(api.ai_service,"run",fail)
    with TestClient(api.app) as client:
        response=client.post("/api/v1/writing/generate",json=_body())
    assert response.status_code==429
    assert response.json()["error_code"]=="AI_RATE_LIMITED"
    assert response.json()["message"]
    assert saved==[]


def test_auth_and_server_errors_are_explained(monkeypatch):
    from analysis.deepseek_provider import ProviderError
    for error,status,code in ((ProviderError("auth",http_status=401),401,"AI_AUTH_FAILED"),
                              (ProviderError("server",http_status=500,retryable=True),503,"AI_PROVIDER_UNAVAILABLE"),
                              (ProviderError("balance",http_status=402),402,"AI_BALANCE_INSUFFICIENT"),
                              (ProviderError("model",http_status=400),400,"AI_MODEL_INVALID")):
        monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
        monkeypatch.setattr(api.content_features,"writing_options",_options)
        monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
        monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
        monkeypatch.setattr(api.ai_service,"run",lambda *a,_error=error,**k:(_ for _ in ()).throw(_error))
        with TestClient(api.app) as client:
            response=client.post("/api/v1/writing/generate",json=_body())
        assert response.status_code==status
        assert response.json()["error_code"]==code


def test_request_rate_limit_prevents_repeated_charged_submissions(monkeypatch):
    monkeypatch.setattr(api,"_WRITING_REQUESTS",{})
    monkeypatch.setattr(api.content_features,"writing_options",_options)
    monkeypatch.setattr(api,"deepseek_configuration",lambda:{"api_key":"mock-key"})
    monkeypatch.setattr(api,"register_deepseek_provider",lambda service:None)
    monkeypatch.setattr(api.ai_service,"run",lambda *a,**k:{"status":"complete","result":{"text":"x"*600}})
    with TestClient(api.app) as client:
        responses=[client.post("/api/v1/writing/generate",json=_body()) for _ in range(6)]
    assert [r.status_code for r in responses]==[200,200,200,200,200,429]

