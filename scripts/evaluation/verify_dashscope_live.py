"""Offline tests of the guarded transport. No network and no actual key."""
import asyncio
from contextlib import aclosing
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
import httpx
from core.errors import ApiError
from llm.dashscope_connection import BASE_URL, MODEL, read_key
from llm.dashscope_live import CHECK_QUESTION, LiveModel, local_reply, scan_approved_text

KEY = "fake-local-protocol-sample"
QUESTION = "请解释为什么天空呈蓝色。"


def frame(event):
    return b"data: " + json.dumps(event, ensure_ascii=False).encode() + b"\r\n\r\n"


def delta(text, *, model=MODEL, reason=None, extra=None):
    return frame({"model": model, "choices": [{
        "index": 0, "delta": {"content": text, **(extra or {})}, "finish_reason": reason
    }]})


def complete():
    return (delta("因为"), delta("光会散射。"), delta(None, reason="stop"),
            frame({"model": MODEL, "choices": [],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}}),
            b"data: [DONE]\n\n")


class Stream(httpx.AsyncByteStream):
    def __init__(self, parts):
        self.parts, self.closed = parts, False

    async def __aiter__(self):
        for part in self.parts:
            yield part[:11]
            yield part[11:]

    async def aclose(self):
        self.closed = True


class Guard(unittest.TestCase):
    def test_obvious_private_data(self):
        for text in ("手机号：188 1234 5678", "my password is foo", "令牌 sk-synthetic-123456",
                     "张三的学号 2026123456", "我的邮箱 foo@example.invalid",
                     "OTP １２３４５６", "访问 D:\\Private\\notice.txt", "（我的）姓名是甲",
                     "账号 foobar", "我住在新兴区新达路 9 号", "\u200b你好"):
            with self.subTest(text=text), self.assertRaises(ApiError):
                scan_approved_text(text)
        with self.assertRaises(ApiError):
            scan_approved_text("请给 Alice 一句诗", identity=('student-X','Alice'))
        self.assertEqual(scan_approved_text(QUESTION), QUESTION)

    def test_local_campus_refusal_and_standalone(self):
        for message, intent in (("空教室在哪？","classroom"), ("桂电桂林校区在哪？",None),
                                ("what is my schedule", None), ("帮我看课表", "conversation"),
                                ("给我生成一个PPT", "ppt"), ("再说刚才的", None)):
            self.assertIsNotNone(local_reply(message, intent))
        self.assertIsNotNone(local_reply("那明天呢？", None, "desktop_local"))
        self.assertIsNone(local_reply(QUESTION, None))

    def test_approved_provider_config(self):
        config = Path(__file__).resolve().parents[2] / "deploy/llm-api.json"
        self.assertEqual(read_key(config, KEY), KEY)
        with self.assertRaises(RuntimeError):
            read_key(config, "fake broken\nheader")


class Transport(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests, self.records = [], []

    def model(self, parts=complete(), *, status=200, one_call=False):
        stream = Stream(parts)

        async def handler(request):
            self.requests.append(request)
            return httpx.Response(status, headers={
                "content-type": "text/event-stream",
                "location": "https://example.invalid",
            }, stream=stream)

        return LiveModel(KEY, transport=httpx.MockTransport(handler), observe=self.records.append,
                         one_call=one_call), stream

    async def test_current_only_exact_fields_and_two_turns(self):
        model, _ = self.model()
        self.assertEqual("".join([d async for d in model.stream(QUESTION)]),"因为光会散射。")
        self.assertEqual("".join([d async for d in model.stream("给我一个关于星星的比喻。")]),"因为光会散射。")
        self.assertEqual(len(self.requests), 2)
        for request, q in zip(self.requests,(QUESTION,"给我一个关于星星的比喻。")):
            self.assertEqual(str(request.url), BASE_URL + "/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer " + KEY)
            data=json.loads(request.content)
            self.assertEqual(set(data), {"model","messages","max_tokens","temperature","stream","stream_options"})
            self.assertEqual(data["messages"],[{"role":"user","content":q}])
        self.assertEqual(self.records[0]["usage"]["total_tokens"], 30)

    async def test_provider_api_never_retries_or_follows_redirect(self):
        for result in (307, 400, 401, 429, 500):
            model, _ = self.model(status=result)
            before = len(self.requests)
            with self.assertRaises(ApiError):
                _ = [part async for part in model.stream(QUESTION)]
            self.assertEqual(before+1, len(self.requests))

    async def test_reject_untrusted_tool_and_wrong_model(self):
        for parts in ((delta("", extra={"tool_calls": [{"id":"forged"}]}),),
                      (delta("wrong", model="other"),),
                      (delta("truncated"),)):
            model,stream = self.model(parts)
            with self.assertRaises(ApiError):
                _ = [part async for part in model.stream(QUESTION)]
            self.assertTrue(stream.closed)

    async def test_cancellation_closes_stream(self):
        model, stream = self.model()
        async with aclosing(model.stream(QUESTION)) as reply:
            self.assertEqual(await anext(reply), "因为")
        self.assertTrue(stream.closed)
        self.assertEqual(self.records[0]["outcome"],"cancelled")

    async def test_check_restricts_to_one_reserved_question(self):
        model,_ = self.model(one_call=True)
        with self.assertRaises(ApiError):
            _ = [part async for part in model.stream(QUESTION)]
        self.assertEqual(len(self.requests),0)
        _ = [part async for part in model.stream(CHECK_QUESTION)]
        for _ in range(2):
            with self.assertRaises(ApiError):
                _ = [part async for part in model.stream(CHECK_QUESTION)]
        self.assertEqual(len(self.requests),1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
