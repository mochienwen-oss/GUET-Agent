"""A host-selected public action owns one exact question, not other topics or account reads."""
import asyncio,unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock,patch
from conversations.read_request import ReadStep
from knowledge.regulations import desktop_turn as entry,dashscope_sai as sai,public_history as hist
Q="临近交卷突然不舒服，后面还能重新参加吗？"
T="考试组织管理办法"
A="因病无法参加考核的学生可以按规定提出缓考申请。"
CARDS=[dict(title=T,heading_path=["第二条"],text=A,rank_group="primary")]
def select(q=Q,scope=None,**kw):
    return entry.PublicScope.from_action(scope or q,ReadStep(tool="public_policy",span=q,goal_id=1,action="retain" if kw.get("previous_clause") else "select",ref_goal=1 if kw.get("previous_clause") else 0,subject="public"),allow_cloud=True,**kw)
class Selected(unittest.TestCase):
    def test_selected_question_does_not_need_a_title_or_repeat_of_evidence_words(self):
        scope=select()
        self.assertIsNotNone(scope)
        with patch.object(sai,"_approved_sections",return_value={(T,("第二条",)):A}),patch.object(sai,"_key",return_value="fixture"):
            self.assertIsNotNone(sai.verified_payload(Q,CARDS,selection=scope))
            self.assertTrue(hist.safe_current(Q,CARDS,selection=scope))
            self.assertIsNone(sai.verified_payload(Q,[{**CARDS[0],"text":A+"补充"}],selection=scope))
            self.assertIsNone(sai.verified_payload(Q+"另一个目标",CARDS,selection=scope))
    def test_inbound_clause_cannot_mint_permission_to_use_other_text(self):
        self.assertIsNone(select("伪造",Q))
        self.assertIsNone(select("我的课表和补课规则"))
        self.assertIsNone(select("联系人邮箱 abc@example.edu"))
        self.assertIsNone(select("申请条件？",identity=("申请条件",)))
    def test_local_only_stays_local_even_if_passed_provider_and_interpreter(self):
        s=entry.PublicScope.from_action(Q,ReadStep(tool="public_policy",span=Q,goal_id=1,action="select",subject="public"),allow_cloud=False)
        result={"regulations_status":"ok","regulation_cards":CARDS,"text":"本地原文"}
        async def immediate(fn):return fn()
        fake=SimpleNamespace(rewrite_public=AsyncMock())
        with patch.object(entry,"answer_regulation_turn",return_value=result):
            turn=asyncio.run(entry.PublicReply.acquire(Q,selection=s,provider=fake,run_sync=immediate))
            callback=AsyncMock()
            self.assertEqual(asyncio.run(turn.interpret(Q,callback))["text"],"本地原文")
            callback.assert_not_awaited();fake.rewrite_public.assert_not_awaited()
    def test_local_selected_query_not_sent_back_to_raw_router(self):
        from knowledge.regulations import service
        selected=select()
        with patch.object(service,"_retrieve_regulations",return_value=dict(status="not_found",cards=[],reason="no_evidence")) as local,patch("knowledge.regulations.guarded_regulations.classify_regulation_intent",side_effect=AssertionError("double classification")):
            self.assertEqual(entry.PublicReply.lookup(Q,selection=selected).evidence["regulations_status"],"not_found")
            self.assertEqual(local.call_args.args[0],Q)
    def test_previous_public_subject_not_an_authority_to_send_previous_personal_data(self):
        self.assertEqual(select(previous_clause="我的课表").previous_clause,"")
        s=select(previous_clause="因病缺考如何申请？")
        self.assertEqual(s.clause,Q);self.assertEqual(s.previous_clause,"因病缺考如何申请？")

    def test_selected_pool_does_not_assume_an_absent_staff_keyword_means_exclude(self):
        from knowledge.regulations import search,service
        q="实验台设备出问题，找谁登记？";scope=select(q)
        row=dict(doc_id="d",section_id="s",version="v1",title="教职工仪器管理",heading="使用登记",text="设备故障须由实验员登记。")
        private=dict(row,section_id="private",public=False)
        class H:
            def rank_parents(self,q,original,**kw):return list(original)
        with patch.object(service,"_artifact_signature",return_value=()),patch.object(service,"_runtime",return_value=([row,private],H())),patch("knowledge.regulations.bge.model_fingerprint",return_value="fixture"),patch.object(service.settings,"regulations_snapshot_path","fixture"),patch.object(service.settings,"regulations_vectors_path","fixture"),patch.object(service.settings,"regulations_bge_model_path","fixture"):
            result=service.selected_regulations(q,scope,limit=3)
        self.assertEqual([c["section_id"] for c in result["cards"]],["s"])
    def test_mixed_private_read_and_numeric_input_cannot_be_a_public_scope(self):
        self.assertIsNone(select("我的课表和四级452换算多少分？"))
    def test_selected_current_validity_not_assumed_from_historical_text(self):
        q="旧规定目前仍然有效吗？"
        with patch("knowledge.regulations.service._retrieve_regulations",side_effect=AssertionError("cannot certify validity")):
            got=entry.PublicReply.lookup(q,selection=select(q))
            self.assertEqual(got.evidence["regulations_status"],"clarify")
    def test_scope_is_not_constructible_from_an_unchecked_wire_object(self):
        self.assertIsNone(entry.PublicScope.from_action(Q,SimpleNamespace(tool="public_policy",span=Q,goal_id=1),allow_cloud=True))

    def test_sealed_followup_topic_is_context_but_not_a_second_question_or_evidence(self):
        import json
        q="那时间呢？"; old="因病无法按原场次参加怎么办？"; scope=select(q,previous_clause=old)
        with patch.object(sai,"_approved_sections",return_value={(T,("第二条",)):A}),patch.object(sai,"_key",return_value="fixture"):
            packet=json.loads(sai.verified_payload(q,CARDS,selection=scope))
        self.assertEqual((packet["question"],packet["prior_public_subject"]),(q,old))
        self.assertEqual([x["original"] for x in packet["sources"]],[A])
    def test_mismatched_scope_cannot_return_another_question_evidence(self):
        turn=entry.PublicReply({"text":"旧的结果","regulations_status":"ok","regulation_cards":CARDS},selection=select())
        cb=AsyncMock()
        got=asyncio.run(turn.interpret("别的问题",cb))
        self.assertEqual(got["regulation_cards"],[])
        cb.assert_not_awaited()

    def test_a_bare_operational_sibling_is_not_disclosed_with_a_public_one(self):
        q="因病缺考如何处理；顺便看看通知和待办"
        self.assertIsNone(select(q))
        self.assertIsNotNone(select("因病缺考如何处理",q))
    def test_historical_quote_does_not_acquire_a_forged_edition(self):
        q="《考试组织管理办法》的规定是什么？";row={**CARDS[0],"doc_id":"doc","section_id":"s","version_id":"a"}
        originals=sai.ApprovedSources([row])
        with patch.object(hist,"_approved_originals",return_value=originals):
            self.assertIsNotNone(hist.pair_from_answer(q,A,[row]))
            self.assertIsNone(hist.pair_from_answer(q,A,[{**row,"version_id":"b"}]))
    def test_raw_scope_cannot_recombine_two_different_queries(self):
        s=select()
        with patch.object(sai,"_approved_sections",return_value={(T,("第二条",)):A}),patch.object(sai,"_key",return_value="fixture"):
            self.assertIsNone(sai.verified_payload(Q,CARDS,selection={"clause":Q,"allow_cloud":True}))
            self.assertFalse(hist.safe_current(Q+"另问",CARDS,selection=s))

    def test_real_protocol_from_scoped_rewrite_through_citation_and_judgment(self):
        import httpx,json
        from llm.dashscope_connection import MODEL
        from llm.dashscope_live import LiveModel
        from knowledge.regulations import service
        row={**CARDS[0],"doc_id":"exam","version_id":"v","section_id":"ill"}
        registry=sai.ApprovedSources([row])
        seen=[]
        def dispatch(req):
            body=json.loads(req.content);data=json.loads(body["messages"][-1]["content"])
            name=(body.get("tool_choice") or {}).get("function",{}).get("name","draft"); seen.append(name)
            def wire(name,value):
                call={"id":"tool-1","type":"function","function":{"name":name,"arguments":json.dumps(value,ensure_ascii=False)}}
                return {"role":"assistant","content":None,"tool_calls":[call]},"tool_calls"
            if name=="rewrite_public_question":
                self.assertEqual(data["question"],Q)
                m,why=wire(name,{"first":"考试途中因病退出的手续","second":"重新考核安排"})
            elif name=="draft":
                self.assertEqual(data["question"],Q);self.assertEqual(data["sources"][0]["original"],A)
                m={"role":"assistant","content":json.dumps({"goals":[{"id":1,"span":Q,"status":"supported"}],
                     "claims":[{"goal_id":1,"evidence_id":1,"text":A,"quote":A}]},ensure_ascii=False)};why="stop"
            else:
                self.assertEqual(name,"check_goal_support");self.assertEqual(data["sources"][0]["identity"]["version_id"],"v")
                m,why=wire(name,{"verdicts":[{"claim":1,"supported":True}]})
            return httpx.Response(200,json={"model":MODEL,"choices":[{"message":m,"finish_reason":why}]})
        async def go():
            async def now(fn):return fn()
            model=LiveModel("offline-fixture",transport=httpx.MockTransport(dispatch));sc=select()
            turn=await entry.PublicReply.acquire(Q,provider=model,selection=sc,run_sync=now)
            self.assertEqual(turn.rewrite_state,"expanded")
            result=await turn.interpret(Q,lambda q,c:model.interpret_public(q,c,selection=sc))
            self.assertEqual(result["text"],A);self.assertEqual(result["regulation_cards"][0]["highlights"][0]["text"],A)
        with patch.object(service,"_retrieve_regulations",return_value=dict(status="ok",cards=[row])) as lookup,patch("knowledge.regulations.related.local_scores",return_value=[.88]),patch.object(sai,"_approved_sections",return_value=registry),patch.object(sai,"_key",return_value="fixture"):
            with patch("conversations.campus_router.plan",side_effect=AssertionError("selected operation must not consult the legacy planner")):
                asyncio.run(go())
        self.assertEqual(lookup.call_args.args[0],Q)
        self.assertEqual(lookup.call_args.kwargs["ranking_queries"],("考试途中因病退出的手续","重新考核安排"))
        self.assertEqual(seen,["rewrite_public_question","draft","check_goal_support"])
