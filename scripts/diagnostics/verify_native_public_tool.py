"""Native ReAct uses approved complete sources, never an inner answer state machine."""
import os,sys,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace
os.environ["DATABASE_URL"]="sqlite:///:memory:"
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from knowledge.regulations import search,service,desktop_turn,dashscope_sai
from knowledge.regulations.semantic_search import Questions
TITLE="合成教学规定"
BODY="测试🌊：书面申请必须完整填写办理事项。"
Q="书面申请应填些什么？"
ROWS=[dict(doc_id="sample-policy",version_id="a",section_id="first",title=TITLE,
           heading_path=[TITLE,"申请"],text=BODY,issue_date="2024-01-01",
           document_number="校发〔2024〕5号")]
class Rank:
    def __init__(self):self.questions=[]
    def rank_parents(self,perspective,original,**kw):
        self.questions.append(perspective);return list(original)
async def immediate(fn):return fn()
class NativeTool(unittest.IsolatedAsyncioTestCase):
    def fixtures(self,rank,registry=None):
        from contextlib import ExitStack
        stack=ExitStack();self.addCleanup(stack.close)
        stack.enter_context(patch.object(service,"_retrieve_regulations",side_effect=lambda q,**kw:search._search_approved_sections(q,ROWS,hybrid=rank,**kw)))
        stack.enter_context(patch("knowledge.regulations.related.local_scores",side_effect=lambda q,p:[.9]*len(p)))
        stack.enter_context(patch("knowledge.regulations.public_interpretation.sai_interpretation",side_effect=AssertionError("no nested text generation")))
        self.assertFalse(hasattr(desktop_turn.PublicScope,"from_action"),"legacy ReadStep binder must stay retired")
        stack.enter_context(patch("knowledge.regulations.contextual.source_notes",side_effect=lambda result,q:result))
        stack.enter_context(patch.object(dashscope_sai,"_key",return_value="synthetic-snapshot"))
        stack.enter_context(patch.object(dashscope_sai,"_approved_sections",return_value=dashscope_sai.ApprovedSources(ROWS if registry is None else registry)))
    async def test_raw_public_tool_results_keep_complete_source_and_two_rewrites(self):
        rank=Rank();self.fixtures(rank)
        alternatives=Questions(first="书面材料填写内容",second="书面申请受理所需资料")
        provider=SimpleNamespace(rewrite_public=AsyncMock(return_value=alternatives),interpret_public=AsyncMock(side_effect=AssertionError("native model owns response")))
        result=await desktop_turn.retrieve_public_tool(Q,provider=provider,run_sync=immediate,identity=("书面申请",))
        obs=result["observation"];display=result["display"]
        self.assertEqual(rank.questions,[Q,alternatives.first,alternatives.second])
        provider.rewrite_public.assert_awaited_once_with(Q);provider.interpret_public.assert_not_called()
        self.assertEqual(obs["status"],"ok");self.assertFalse(obs["current_register_verified"])
        self.assertEqual(obs["sources"][0]["original"],BODY)
        self.assertEqual(obs["sources"][0]["edition_metadata"]["issue_date"],"2024-01-01")
        self.assertEqual(display["regulation_cards"][0]["text"],BODY)
        self.assertNotIn("goals",obs);self.assertNotIn("claims",obs)
    async def test_optional_keywords_are_sparse_only_not_extra_channels(self):
        class SparseRank(Rank):
            def __init__(self):super().__init__();self.sparse=[]
            def prepare_sparse(self,text,original):self.sparse.append(text);return {"fixture":1}
            def rank_parents(self,q,original,**kw):
                if kw.get("prepared_sparse")!={"fixture":1}:raise AssertionError("missing sparse weights")
                return super().rank_parents(q,original,**kw)
        rank=SparseRank();self.fixtures(rank)
        p=SimpleNamespace(rewrite_public=AsyncMock(return_value=Questions(first="书面材料填写内容",second="申请受理资料")))
        result=await desktop_turn.retrieve_public_tool(Q,provider=p,run_sync=immediate,keywords=["办理事项"])
        self.assertEqual(rank.questions,[Q,"书面材料填写内容","申请受理资料"])
        self.assertEqual(rank.sparse,[q+" 办理事项" for q in rank.questions])
        self.assertEqual(result["observation"]["sources"][0]["original"],BODY)
    async def test_bad_rewrite_falls_back_to_unchanged_original(self):
        rank=Rank();self.fixtures(rank)
        provider=SimpleNamespace(rewrite_public=AsyncMock(side_effect=RuntimeError("model unavailable")))
        result=await desktop_turn.retrieve_public_tool(Q,provider=provider,run_sync=immediate)
        self.assertEqual(rank.questions,[Q]);self.assertEqual(result["observation"]["rewrite_state"],"fallback")
        self.assertEqual(result["observation"]["sources"][0]["original"],BODY)
    async def test_bad_source_is_not_sent_or_displayed_as_verified(self):
        rank=Rank();self.fixtures(rank,[{**ROWS[0],"text":"different source"}])
        result=await desktop_turn.retrieve_public_tool(Q,provider=None,run_sync=immediate)
        self.assertEqual(result["observation"]["status"],"unavailable")
        self.assertEqual(result["observation"]["sources"],[])
        self.assertEqual(result["display"]["regulation_cards"],[])
    async def test_unverified_highlight_is_removed_with_original_unchanged(self):
        self.fixtures(Rank())
        row={**ROWS[0],"rank_group":"primary",
             "highlights":[{"start":2,"end":3,"text":"🌊"},{"start":0,"end":1,"text":"伪"}]}
        def fake(*args,**kw):
            from knowledge.regulations.desktop_turn import PublicReply,public_payload
            return PublicReply(public_payload({"regulations_status":"ok","regulation_cards":[row],"text":""},Q))
        with patch.object(desktop_turn.PublicReply,"lookup",side_effect=fake):
            result=await desktop_turn.retrieve_public_tool(Q,provider=None,run_sync=immediate)
        card=result["display"]["regulation_cards"][0]
        self.assertEqual(card["text"],BODY)
        self.assertEqual(card["highlights"],[{"start":2,"end":3,"text":"🌊"}])
    async def test_native_tool_accepts_policy_labels_and_dates_in_actual_rewrite_protocol(self):
        import json,httpx
        from llm.dashscope_live import LiveModel
        from llm.dashscope_connection import MODEL
        self.fixtures(rank:=Rank())
        query="学号编制规则在2025-01-15有何要求？"
        replies={"first":"学号编码管理规定","second":"2025-01-15学生编码要求"}
        calls=[]
        def mock(req):
            data=json.loads(req.content)
            name=data["tool_choice"]["function"]["name"]
            calls.append(name);self.assertEqual(name,"rewrite_public_question")
            self.assertEqual(json.loads(data["messages"][-1]["content"]),{"question":query})
            message={"role":"assistant","tool_calls":[{"id":"fixture","type":"function","function":{"name":name,"arguments":json.dumps(replies,ensure_ascii=False)}}]}
            return httpx.Response(200,json={"model":MODEL,"choices":[{"message":message,"finish_reason":"tool_calls"}]})
        model=LiveModel("offline-fixture",transport=httpx.MockTransport(mock))
        result=await desktop_turn.retrieve_public_tool(query,provider=model,run_sync=immediate)
        self.assertEqual(calls,["rewrite_public_question"])
        self.assertEqual(rank.questions,[query,*replies.values()])
        self.assertEqual(result["observation"]["status"],"ok")
    async def test_secret_bearing_query_does_not_run_public_rewrite_or_retrieval(self):
        rank=Rank();self.fixtures(rank);provider=SimpleNamespace(rewrite_public=AsyncMock())
        result=await desktop_turn.retrieve_public_tool("查询 user@example.invalid 的政策",provider=provider,run_sync=immediate)
        self.assertEqual(rank.questions,[]);provider.rewrite_public.assert_not_called()
        self.assertEqual(result["observation"]["status"],"out_of_scope")
        self.assertEqual(result["observation"]["sources"],[])
if __name__=="__main__":unittest.main(verbosity=2)
