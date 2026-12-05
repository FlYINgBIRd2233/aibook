import json
import os
import urllib.error
import unittest
from unittest.mock import patch

from analysis import deepseek_provider as provider


class _Response:
    def __init__(self, value): self.value=value
    def __enter__(self): return self
    def __exit__(self,*args): return False
    def read(self): return json.dumps(self.value,ensure_ascii=False).encode()


class DeepSeekProviderTests(unittest.TestCase):
    def _config(self, **extra):
        return {"channel":"female","genre":"modern","original_category":"romance","strategy":"innovation",
                "original_tags":["sweet"],"selected_dimensions":["relationship"],
                "features":[{"feature_key":"f1","name":"friendship","dimension":"relationship"}],
                "selected_feature_context":[{"name":"friendship","dimension":"relationship","evidence":"support evidence","source_titles":["work-a"]}],
                "target_length":800,**extra}

    def test_structured_prompt_maps_fields_and_omits_platform(self):
        prompt=provider._prompt(self._config(),"quiet but hopeful ending")
        joined="\n".join(x["content"] for x in prompt)
        for value in ("female","modern","romance","innovation","sweet","relationship","friendship","support evidence","work-a","quiet but hopeful ending","800"):
            self.assertIn(value,joined)
        self.assertIn("opening_hook",joined)
        self.assertNotIn("target_platform",joined)
        self.assertNotIn("publish_platform",joined)

    def test_single_call_bounded_tokens_usage_and_length(self):
        response={"model":"deepseek-chat","choices":[{"message":{"content":"x"*650}}],
                  "usage":{"prompt_tokens":20,"completion_tokens":500,"total_tokens":520}}
        captured={}
        def opener(req,timeout):
            captured["request"]=req;captured["timeout"]=timeout
            return _Response(response)
        with patch.dict(os.environ,{"NOVELSCOPE_AI_API_KEY":"unit-test-only","NOVELSCOPE_AI_BASE_URL":"https://api.deepseek.com","NOVELSCOPE_AI_MODEL":"deepseek-chat"}):
            result=provider.generate_prose(self._config(),opener=opener,clock=lambda:1.0)
        body=json.loads(captured["request"].data)
        self.assertEqual(body["max_tokens"],2160)
        self.assertEqual(captured["timeout"],75)
        self.assertEqual(result["usage"]["source"],"provider")
        self.assertEqual(result["usage"]["total_tokens"],520)
        self.assertEqual(result["character_count"],650)
        self.assertEqual(result["elapsed_ms"],0)

    def test_missing_usage_is_clearly_estimated(self):
        response={"choices":[{"message":{"content":"x"*600}}]}
        with patch.dict(os.environ,{"NOVELSCOPE_AI_API_KEY":"test","NOVELSCOPE_AI_BASE_URL":"https://api.deepseek.com"}):
            result=provider.generate_prose(self._config(),opener=lambda *a,**k:_Response(response))
        self.assertEqual(result["usage"]["source"],"estimated")
        self.assertGreater(result["usage"]["total_tokens"],0)

    def test_http_errors_do_not_retry_or_expose_provider_body(self):
        for code, expected in ((400,400),(401,401),(402,402),(403,403),(404,404),(429,429),(500,500)):
            calls=[]
            def opener(*args,**kwargs):
                calls.append(1)
                raise urllib.error.HTTPError("url",code,"problem",{},None)
            with patch.dict(os.environ,{"NOVELSCOPE_AI_API_KEY":"test","NOVELSCOPE_AI_BASE_URL":"https://api.deepseek.com"}):
                with self.assertRaises(provider.ProviderError) as caught:
                    provider.generate_prose(self._config(),opener=opener)
            self.assertEqual(caught.exception.http_status,expected)
            self.assertEqual(len(calls),1)
            self.assertNotIn("test",str(caught.exception))
            if code == 402: self.assertIn("余额",str(caught.exception))
            if code == 400: self.assertIn("模型",str(caught.exception))

    def test_empty_malformed_and_too_short_content_rejected(self):
        for response in ({"choices":[{"message":{"content":" "}}]}, {"choices":[]}, {"choices":[{"message":{"content":"x"*100}}]}):
            with patch.dict(os.environ,{"NOVELSCOPE_AI_API_KEY":"test","NOVELSCOPE_AI_BASE_URL":"https://api.deepseek.com"}):
                with self.assertRaises(provider.ProviderError):
                    provider.generate_prose(self._config(),opener=lambda *a,**k:_Response(response))

    def test_network_failure_is_not_retried(self):
        calls=[]
        def opener(*args,**kwargs): calls.append(1);raise TimeoutError()
        with patch.dict(os.environ,{"NOVELSCOPE_AI_API_KEY":"test","NOVELSCOPE_AI_BASE_URL":"https://api.deepseek.com"}):
            with self.assertRaises(provider.ProviderError) as caught:
                provider.generate_prose(self._config(),opener=opener)
        self.assertTrue(caught.exception.retryable)
        self.assertEqual(calls,[1])


if __name__ == "__main__": unittest.main()
