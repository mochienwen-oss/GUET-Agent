"""Offline, real native provider transport contract (no network, no student data)."""
import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
import httpx
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL
from core.errors import ApiError


def event(delta=None,reason=None,*,usage=None,model=MODEL):
    return {"model":model,"id":"fixture","choices":[] if usage is not None else [
        {"index":0,"delta":delta or {},"finish_reason":reason}],"usage":usage}


def wire(*events,done=True):
    raw=b"".join(b"data: "+json.dumps(x,ensure_ascii=False).encode()+b"\n\n" for x in events)
    return raw+(b"data: [DONE]\n\n" if done else b"")


class Chunks(httpx.AsyncByteStream):
    def __init__(self,parts,check=None):self.parts=parts;self.check=check
    async def __aiter__(self):
        for i,part in enumerate(self.parts):
            if self.check:self.check(i)
            yield part


class NativeProviderStream(unittest.IsolatedAsyncioTestCase):
    def setup_model(self,parts,check=None):
        self.requests=[]
        def respond(req):
            self.requests.append(json.loads(req.content))
            return httpx.Response(200,headers={"content-type":"text/event-stream"},stream=Chunks(parts,check))
        return LiveModel("fixture-only",transport=httpx.MockTransport(respond))

    async def test_true_chunks_and_accounting(self):
        seen=[]
        first=wire(event({"role":"assistant","reasoning_content":"not-visible","content":"one"}),done=False)
        final=wire(event({"content":"two"}),event(reason="stop"),event(usage={"prompt_tokens":15,"completion_tokens":3,"total_tokens":18}))
        model=self.setup_model([first,final],lambda i:self.assertEqual(seen,["one"] if i else []))
        with patch("agent.runtime.cost_budget.reserve_call",return_value=SimpleNamespace(allowed=True)) as reserve, patch(
            "agent.runtime.cost_budget.settle_call") as settle, patch("agent.runtime.run_store.record_llm_call") as record:
            response=await model.complete_agent([{"role":"user","content":"test"}],on_delta=seen.append)
        self.assertEqual(seen,["one","two"])
        self.assertEqual(response["text"],"onetwo")
        self.assertNotIn("reasoning_content",response["message"])
        self.assertTrue(self.requests[0]["stream"])
        self.assertTrue(self.requests[0]["stream_options"]["include_usage"])
        self.assertEqual(reserve.call_args.kwargs["max_output"],4096)
        self.assertEqual(settle.call_args.args[1]["prompt_tokens"],15)
        self.assertEqual(record.call_args.kwargs["raw_usage"]["completion_tokens"],3)

    async def test_split_interleaved_tools(self):
        def fragment(i,**function):
            return {"index":i,"function":function}
        raw=wire(event({"tool_calls":[dict(fragment(1,name="be"),id="b"),dict(fragment(0,name="al"),id="a")]}),
                 event({"tool_calls":[fragment(0,name="pha",arguments='{"a":'),fragment(1,name="ta",arguments='{"b":')]}),
                 event({"tool_calls":[fragment(1,arguments="2}"),fragment(0,arguments="1}")]}),
                 event(reason="tool_calls"))
        model=self.setup_model([raw[:59],raw[59:184],raw[184:]])
        seen=[]
        result=await model.complete_agent([{"role":"user","content":"test"}],on_delta=seen.append)
        self.assertEqual(seen,[])
        self.assertEqual([(c["id"],c["name"],c["arguments"]) for c in result["calls"]],
                         [("a","alpha",{"a":1}),("b","beta",{"b":2})])

    async def test_incomplete_failures(self):
        fixtures=[
            wire(event({"content":"partial"}),done=False),
            wire(event({"content":"partial"},reason="length")),
            wire(event({"tool_calls":[{"index":0,"id":"x","function":{"name":"x","arguments":"{"}}]}),event(reason="tool_calls")),
            wire(event({"content":"wrong model"},model="wrong"),event(reason="stop")),
            wire(event({"tool_calls":[{"index":0,"id":"x","function":{"name":"x","arguments":"{}"}}]}),event(reason="stop")),
        ]
        for fixture in fixtures:
            with self.subTest(fixture=fixture):
                with patch("agent.runtime.cost_budget.settle_call") as settle:
                    with self.assertRaises(ApiError):
                        await self.setup_model([fixture]).complete_agent([{"role":"user","content":"test"}],on_delta=lambda _:None)
                    settle.assert_not_called()

    async def test_cancel_propagates(self):
        def callback(_):raise asyncio.CancelledError()
        model=self.setup_model([wire(event({"content":"one"}),event(reason="stop"))])
        with self.assertRaises(asyncio.CancelledError):
            await model.complete_agent([{"role":"user","content":"test"}],on_delta=callback)

    async def test_budget_blocks_before_transport(self):
        model=self.setup_model([])
        with patch("agent.runtime.cost_budget.reserve_call",return_value=SimpleNamespace(allowed=False)):
            with self.assertRaises(ApiError):
                await model.complete_agent([{"role":"user","content":"test"}],on_delta=lambda _:None)
        self.assertEqual(self.requests,[])

    async def test_rewrite_budget_and_billed_invalid_output(self):
        from agent.runtime import run_store,cost_budget
        from knowledge.regulations.semantic_search import generate,rewrite
        sent=[]
        def respond(req):
            sent.append(json.loads(req.content))
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls",
                "message":{"role":"assistant","tool_calls":[{"type":"function","function":{
                    "name":"rewrite_public_question","arguments":'{"first":"valid phrasing","second":1}'}}]}}],
                "usage":{"prompt_tokens":80,"completion_tokens":6}})
        model=LiveModel("fixture-only",transport=httpx.MockTransport(respond))
        handle=run_store.RunHandle("fixture","planning","campus_react",0,user_id=1)
        with run_store.bind(handle),patch.object(cost_budget,"reserve_call",return_value=SimpleNamespace(allowed=False)) as reserve,patch.object(run_store,"record_llm_call") as record:
            self.assertIsNone(await generate(model,"public regulation"))
            self.assertEqual(sent,[]);record.assert_not_called()
            self.assertEqual(reserve.call_args.kwargs["user_id"],1)
        with run_store.bind(handle),patch.object(cost_budget,"reserve_call",return_value=SimpleNamespace(allowed=True)),patch.object(cost_budget,"settle_call") as settle,patch.object(run_store,"record_llm_call") as record:
            self.assertIsNone(await generate(model,"public regulation"))
            self.assertEqual(len(sent),1)
            self.assertEqual(settle.call_args.args[1],{"prompt_tokens":80,"completion_tokens":6})
            self.assertEqual(record.call_args.kwargs["status"],"failed")
            self.assertEqual(record.call_args.kwargs["raw_usage"]["prompt_tokens"],80)

if __name__=="__main__":unittest.main()
