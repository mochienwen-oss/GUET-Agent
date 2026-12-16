"""Guardrails for the one-shot probe. All HTTP is intercepted locally."""
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from core import platform_boot  # noqa: F401
import httpx
from core.errors import ApiError
from llm import dashscope_probe as adapter


class ProbeTests(unittest.TestCase):
    def exercise(self, reply):
        calls, emitted = [], []
        output = io.StringIO()
        one = adapter.Probe("unit-test-placeholder-not-a-real-key")

        def receive(request):
            calls.append((request.url, json.loads(request.content)))
            self.assertEqual(request.method,"POST")
            self.assertEqual(request.url.host,"dashscope.aliyuncs.com")
            self.assertEqual(request.url.scheme,"https")
            self.assertEqual(request.headers.get("Authorization"),"Bearer unit-test-placeholder-not-a-real-key")
            return reply(request)
        client=httpx.Client

        def owned_client(*args, **kwargs):
            self.assertIs(kwargs["trust_env"], False)
            self.assertIs(kwargs["follow_redirects"], False)
            return client(*args, **kwargs)
        with patch.object(adapter.httpx,"HTTPTransport",return_value=httpx.MockTransport(receive)) as transport,             patch.object(adapter.httpx,"Client",side_effect=owned_client), redirect_stdout(output):
            with self.assertRaises(ApiError):
                one.complete(emitted.append)
            one.reserve()
            error = None
            try:
                result = one.complete(emitted.append)
            except ApiError as exc:
                error = exc.message
                result = None
            self.assertEqual(transport.call_args.kwargs["retries"],0)
            with self.assertRaises(ApiError):
                one.reserve()
            with self.assertRaises(ApiError):
                one.complete(emitted.append)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0][0].path,"/compatible-mode/v1/chat/completions")
        self.assertEqual(calls[0][1],{"model":adapter.MODEL,"messages":[{"role":"user","content":adapter.QUESTION}],
            "temperature":0,"max_tokens":64,"stream":True,"stream_options":{"include_usage":True}})
        self.assertNotIn("placeholder",output.getvalue())
        self.assertNotIn("arbitrary",output.getvalue())
        audit=json.loads(output.getvalue())
        return result,error,audit,emitted

    def test_stream_parsed_with_usage_and_fixed_body(self):
        ending={"model":adapter.MODEL,"choices":[],"usage":{"prompt_tokens":6,"completion_tokens":2,"total_tokens":8}}
        records=[{"choices":[{"index":0,"delta":{"content":"连接"}}]},
                 {"choices":[{"index":0,"delta":{"content":"成功"},"finish_reason":"stop"}]},ending]
        text="".join("data: "+json.dumps(row,ensure_ascii=False)+"\n\n" for row in records)+"data: [DONE]\n\n"
        result,error,audit,emitted=self.exercise(lambda _:httpx.Response(200,headers={"content-type":"text/event-stream"},text=text))
        self.assertIsNone(error)
        self.assertEqual(result["text"],"连接成功")
        self.assertEqual(emitted,["连接","成功"])
        self.assertEqual(audit["usage"]["total_tokens"],8)
        self.assertEqual(audit["outcome"],"ok")

    def test_http_error_not_logged_and_not_retried(self):
        result,error,audit,emitted=self.exercise(lambda _:httpx.Response(401,text="arbitrary secret echo"))
        self.assertIsNone(result)
        self.assertEqual(error,"dashscope_probe_provider_rejected")
        self.assertEqual(audit["http_status"],401)
        self.assertEqual(emitted,[])

    def test_unexpected_content_never_forwarded(self):
        data={"choices":[{"index":0,"delta":{"content":"arbitrary unexpected reply"},"finish_reason":"stop"}]}
        _,error,audit,emitted=self.exercise(lambda _:httpx.Response(200,headers={"content-type":"text/event-stream"},
                text="data: "+json.dumps(data)+"\n\ndata: [DONE]\n\n"))
        self.assertEqual(error,"dashscope_probe_invalid_response")
        self.assertEqual(audit["outcome"],"protocol_error")
        self.assertEqual(emitted,[])

    def test_untrusted_configuration_fails_before_secret(self):
        with TemporaryDirectory() as tmp:
            config=Path(tmp)/"provider.json"
            config.write_text(json.dumps({"deepseek":{"base_url":"https://example.invalid","model":adapter.MODEL,
                                                     "api_key_env":adapter.ENV_KEY}}),encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError,"dashscope_untrusted_config"):
                adapter.from_config(config,None,None)


if __name__=="__main__":
    unittest.main()
