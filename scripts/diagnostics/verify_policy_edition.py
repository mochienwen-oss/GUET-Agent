"""Synthetic version semantics at the selected desktop public policy entry."""
import asyncio,json,os,sys,unittest
from pathlib import Path
from unittest.mock import AsyncMock,patch
from types import SimpleNamespace
os.environ["DATABASE_URL"]="sqlite:///:memory:"
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"))
from conversations.read_request import ReadStep
from knowledge.regulations import regulation_intent,desktop_turn,search,service
from knowledge.regulations import semantic_search as rewrite,claim_delivery as claims,dashscope_sai as sai
from llm import business_response as br

TITLE="合成学生学业指导办法"
FIRST="每次只能申请八门课程，书面申请交至学生事务办公室。"
SECOND="每次只能申请五门课程，书面申请交至学生事务办公室。"
def row(year,text):
    return {"doc_id":"guidance","version_id":year,"section_id":"section-"+year,"title":TITLE,
            "heading_path":[TITLE,"申请规则"],"text":text,"issue_date":year+"-01-01",
            "document_number":"校发〔"+year+"〕8号","rank_group":"primary"}
ROWS=[row("2020",FIRST),row("2024",SECOND)]
class Rank:
    def __init__(self):self.calls=[]
    def rank_parents(self,perspective,original,**kwargs):
        self.calls.append(perspective)
        return list(original)
def scope(question):
    return regulation_intent.PublicScope.from_action(question,ReadStep(action="select",
        goal_id=1,tool="public_policy",subject="public",span=question),allow_cloud=True)

class VersionSemantics(unittest.IsolatedAsyncioTestCase):
    async def test_selected_question_gets_original_and_two_perspectives(self):
        for question in ("旧版学业指导办法中申请交哪里？","学业指导办法到现在还有效吗？",
                         "学业指导办法2024年的文件怎么申请？"):
            with self.subTest(question=question):
                selected=scope(question);self.assertIsNotNone(selected)
                rank=Rank();provider=SimpleNamespace(rewrite_public=AsyncMock(return_value=rewrite.Questions(
                    first="学业指导办法申请规定",second="学业指导办法发布与办理依据")))
                async def immediate(fn):return fn()
                def retrieve(q,**kw):
                    return search._search_approved_sections(q,ROWS,hybrid=rank,**kw)
                with patch.object(service,"_retrieve_regulations",side_effect=retrieve) as lookup,patch(
                 "knowledge.regulations.related.local_scores",side_effect=lambda q,p:[.8]*len(p)),patch(
                 "knowledge.regulations.contextual.source_notes",side_effect=lambda result,q:result):
                    answer=await desktop_turn.PublicReply.acquire(question,selection=selected,provider=provider,run_sync=immediate)
                self.assertEqual(lookup.call_count,1)
                self.assertEqual(rank.calls,[question,"学业指导办法申请规定","学业指导办法发布与办理依据"])
                self.assertEqual(answer.evidence["regulations_status"],"ok")
                self.assertEqual({c["version_id"] for c in answer.evidence["regulation_cards"]},{"2020","2024"})
                self.assertEqual({c["text"] for c in answer.evidence["regulation_cards"]},{FIRST,SECOND})
    def test_dates_and_applicability_in_a_question_are_not_edition_selectors(self):
        for q in ("学业指导办法2025年施行以后申请要交哪里？",
                  "学业指导办法适用于2025级学生吗？"):
            with self.subTest(q=q):
                selected=scope(q);self.assertIsNotNone(selected);rank=Rank()
                result=search._search_approved_sections(q,ROWS,related=True,selection=selected,hybrid=rank)
                self.assertEqual(result["status"],"ok")
                self.assertEqual({v["version_id"] for v in result["cards"]},{"2020","2024"})
    def test_exact_identified_edition_can_still_filter(self):
        q="《合成学生学业指导办法》2024版怎么申请？"
        result=search._search_approved_sections(q,ROWS,related=True,selection=scope(q),hybrid=Rank())
        self.assertEqual(result["status"],"ok")
        self.assertTrue(result["cards"])
        self.assertEqual({v["version_id"] for v in result["cards"]},{"2024"})
    async def test_current_register_required_cannot_suppress_independent_text(self):
        q="这份办法仍然有效吗；申请交给谁？"
        parts=q.split("；")
        data={"goals":[{"id":1,"span":parts[0],"status":"supported","version_basis":"current_register"},
                       {"id":2,"span":parts[1],"status":"supported","version_basis":"as_written"}],
              "claims":[{"goal_id":1,"evidence_id":1,"text":"这份办法仍然有效。","quote":FIRST},
                        {"goal_id":2,"evidence_id":1,"text":"书面申请交至学生事务办公室。","quote":FIRST}]}
        with patch.object(br,"_call",AsyncMock(return_value=claims.Review(verdicts=[claims.Judgment(claim=2,supported=True)]))):
            got=await claims.finish(None,claims.prepare(json.dumps(data),q,ROWS),q,ROWS)
        self.assertIn("当前效力登记",got.text);self.assertNotIn("这份办法仍然有效。",got.text)
        self.assertIn("书面申请交至学生事务办公室。",got.text);self.assertEqual({g[0] for g in got.claims},{2})
        result=sai.apply_answer({"text":"","regulations_status":"ok","regulation_cards":ROWS},got)
        self.assertEqual(result["regulations_status"],"partial")
        self.assertEqual([r["text"] for r in result["regulation_cards"]],[FIRST,SECOND])
    async def test_second_reviewer_can_identify_current_register_requirement(self):
        q="可以继续按此文件施行吗？"
        data={"goals":[{"id":1,"span":q,"status":"supported"}],
              "claims":[{"goal_id":1,"evidence_id":1,"text":"可以继续按此文件施行。","quote":FIRST}]}
        review=claims.Review.model_validate({"verdicts":[{"claim":1,"supported":True,"version_basis":"current_register"}]})
        with patch.object(br,"_call",AsyncMock(return_value=review)):
            got=await claims.finish(None,claims.prepare(json.dumps(data),q,ROWS),q,ROWS)
        self.assertIn("当前效力登记",got.text);self.assertFalse(got.claims)
    async def test_published_edition_date_is_a_catalog_fact_not_current_effect(self):
        q="2024版的印发日期是什么？"
        registry=sai.ApprovedSources(ROWS)
        data={"goals":[{"id":1,"span":q,"status":"supported","version_basis":"identified_edition"}],
              "claims":[{"goal_id":1,"evidence_id":2,"text":"该版本的收录发布日期为2024年1月1日。","quote":SECOND}]}
        with patch.object(sai,"_key",return_value="fixture"),patch.object(sai,"_approved_sections",return_value=registry),patch.object(br,"_call",AsyncMock(return_value=claims.Review(verdicts=[claims.Judgment(claim=1,supported=True,version_basis="identified_edition")]))):
            got=await claims.finish(None,claims.prepare(json.dumps(data),q,ROWS),q,ROWS)
            self.assertIn("2024年1月1日",got.text);self.assertFalse(got.current_status_unverified)
            data["claims"][0]["text"]="该版本的收录发布日期为2030年2月3日。"
            forged=await claims.finish(None,claims.prepare(json.dumps(data),q,ROWS),q,ROWS)
            self.assertFalse(forged.spans)
        self.assertNotIn("仍有效",got.text)
    def test_version_metadata_is_from_approved_identity_not_returned_card(self):
        q="学业指导办法2024版的办理要求？";selected=scope(q)
        registry=sai.ApprovedSources(ROWS)
        forged={**ROWS[1],"document_number":"伪造文号","issue_date":"2030-01-01","current":True}
        with patch.object(sai,"_key",return_value="fixture"),patch.object(sai,"_approved_sections",return_value=registry):
            data=json.loads(sai.verified_payload(q,[forged],selection=selected))
        edition=data["sources"][0]["edition_metadata"]
        self.assertEqual(edition["document_number"],ROWS[1]["document_number"])
        self.assertEqual(edition["issue_date"],"2024-01-01")
        self.assertNotIn("current",edition)

class GuestEntry(unittest.TestCase):
    def test_model_selected_public_entry_keeps_cards_and_partial_observation(self):
        import httpx
        from llm.dashscope_live import LiveModel
        from llm.dashscope_connection import MODEL
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"evaluation"))
        from verify_campus_guest_chat import ORIGIN,HEAD,build,TestClient,guest
        question="学业指导办法如今有效吗？申请书交哪里？"
        parts=question.split("？")
        nonce="af"*32;app=build();calls=[];rank=Rank()
        def response(req):
            body=json.loads(req.content);packet=json.loads(body["messages"][-1]["content"])
            tool=body.get("tool_choice",{}).get("function",{}).get("name","draft")
            calls.append(tool)
            if tool=="choose_campus_step":
                if not packet["state"]:
                    v=ReadStep(action="select",goal_id=1,tool="public_policy",subject="public",span=question).model_dump()
                else:
                    self.assertEqual(packet["state"][0]["status"],"partial")
                    v=ReadStep(action="finish").model_dump()
            elif tool=="rewrite_public_question":
                self.assertEqual(packet["question"],question);v={"first":"学业指导办法发布与施行情况","second":"学业指导书面申请办理部门"}
            elif tool=="draft":
                self.assertEqual({s["version_id"] for s in packet["sources"]},{"2020","2024"})
                self.assertTrue(all("edition_metadata" in s for s in packet["sources"]))
                v={"goals":[{"id":1,"span":parts[0],"status":"supported","version_basis":"current_register"},
                            {"id":2,"span":parts[1],"status":"supported","version_basis":"as_written"}],
                   "claims":[{"goal_id":1,"evidence_id":1,"text":"该办法仍有效。","quote":FIRST},
                             {"goal_id":2,"evidence_id":1,"text":"书面申请交至学生事务办公室。","quote":FIRST}]}
                return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps(v,ensure_ascii=False)}}]})
            else:
                self.assertEqual(tool,"check_goal_support")
                v={"verdicts":[{"claim":2,"supported":True,"version_basis":"as_written"}]}
            call={"id":"synthetic","type":"function","function":{"name":tool,"arguments":json.dumps(v,ensure_ascii=False)}}
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[call]}}]})
        def retrieve(q,**kw):return search._search_approved_sections(q,ROWS,hybrid=rank,**kw)
        app.state.desktop_full=SimpleNamespace(guest_cloud_token=nonce,dashscope_live=LiveModel("not-a-real-key",transport=httpx.MockTransport(response)))
        with TestClient(app,base_url=ORIGIN,client=("127.0.0.1",22333)) as cli,patch.object(service,"_retrieve_regulations",side_effect=retrieve),patch("knowledge.regulations.related.local_scores",side_effect=lambda q,p:[.8]*len(p)),patch("knowledge.regulations.contextual.source_notes",side_effect=lambda result,q:result),patch.object(sai,"_approved_sections",return_value=sai.ApprovedSources(ROWS)),patch.object(sai,"_key",return_value="fixture"):
            received=cli.post(guest.PATH,headers={**HEAD,guest.CLOUD_HEADER:nonce},json={"message":question})
        self.assertEqual(received.status_code,200,received.text)
        out=received.json()
        self.assertEqual(calls,["choose_campus_step","rewrite_public_question","draft","check_goal_support","choose_campus_step"])
        self.assertEqual(out["regulations_status"],"partial")
        self.assertIn("当前效力登记",out["text"]);self.assertIn("学生事务办公室",out["text"])
        self.assertNotIn("该办法仍有效。",out["text"]);self.assertEqual(len(out["regulation_cards"]),2)

if __name__=="__main__":unittest.main(verbosity=2)
