"""Real native ASGI speaker and approved synthetic source; no provider or school network."""
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parent))
from verify_native_react_http import NativeHTTP,FixtureLease,calls
from application.campus_guest_chat import PATH,STREAM_PATH,HEADER,CLOUD_HEADER
from verify_native_public_tool import Rank
from knowledge.regulations import service,search,dashscope_sai
from conversations import routes

Q="考试分数不满意，多久能复查？"
ANSWER="成绩刚公布的话，14天以内可以书面申请复核。"
BODY="\U0001f331教学说明。\n对考核成绩存在异议的学生，须在成绩公布后十四日内提交书面复核申请。实验报告由任课教师归档。"
RELATED="对住宿区域卫生有特殊要求，餐具请放回指定区域。"
ROWS=[dict(doc_id="fixture",version_id="edition",section_id="first",title="合成教学手册",heading_path=["合成教学手册","第一小节"],text=BODY),
      dict(doc_id="fixture",version_id="edition",section_id="second",title="合成教学手册",heading_path=["合成教学手册","第二小节"],text=RELATED)]

def model(body):
    choice=body.get("tool_choice")
    if isinstance(choice,dict):
        assert choice["function"]["name"]=="rewrite_public_question"
        return calls("rewrite","rewrite_public_question",{"first":"考核成绩复核期限","second":"成绩异议书面申请期限"})
    observed=[m for m in body["messages"] if m.get("role")=="tool"]
    if observed:
        source=json.loads(observed[-1]["content"])["sources"]
        assert source[0]["original"]==BODY
        return {"role":"assistant","content":ANSWER}
    return calls("policy","search_regulations",{"query":Q})

def frames(text):
    return [json.loads(line[6:]) for line in text.splitlines() if line.startswith("data: {")]

class HighlightHTTP(NativeHTTP):
    def session(self):
        c,seen=self.setup_model(model)
        rank=Rank()
        for target,kw in (
            ("knowledge.regulations.service._retrieve_regulations",dict(side_effect=lambda q,**kwargs:search._search_approved_sections(q,ROWS,hybrid=rank,**kwargs))),
            ("knowledge.regulations.related.local_scores",dict(side_effect=lambda q,p:[.9-.1*i for i in range(len(p))])),
            ("knowledge.regulations.contextual.source_notes",dict(side_effect=lambda result,q:result)),
            ("knowledge.regulations.dashscope_sai._key",dict(return_value="synthetic-snapshot")),
            ("knowledge.regulations.dashscope_sai._approved_sections",dict(return_value=dashscope_sai.ApprovedSources(ROWS)))):
            p=patch(target,**kw);p.start();self.addCleanup(p.stop)
        return c,seen,rank
    def check_card(self,packet,seen,rank):
        self.assertEqual(packet["text"],ANSWER)
        self.assertNotIn("calls",packet) if "status" not in packet else None
        self.assertEqual([card["section_id"] for card in packet["regulation_cards"]],["first","second"])
        a,b=packet["regulation_cards"]
        self.assertEqual(a["text"],BODY);self.assertEqual(b["text"],RELATED)
        self.assertEqual(b["highlights"],[])
        marked=a["highlights"]
        self.assertEqual(len(marked),1)
        self.assertEqual(marked[0]["start"],BODY.index("对考核"))
        self.assertEqual(BODY[marked[0]["start"]:marked[0]["end"]],marked[0]["text"])
        self.assertEqual(len(seen),3) # chooser, existing rewrite, final; no new model stage.
        self.assertEqual(len(rank.questions),3)
    def test_actual_guest_json(self):
        c,seen,rank=self.session()
        response=c.post(PATH,json={"message":Q},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(set(response.json()),{"text","regulation_cards","regulations_status"})
        self.check_card(response.json(),seen,rank)
    def test_actual_guest_sse(self):
        c,seen,rank=self.session()
        response=c.post(STREAM_PATH,json={"message":Q},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        self.assertEqual(response.status_code,200,response.text)
        packets=frames(response.text)
        self.assertEqual("".join(v["delta"] for v in packets if "delta" in v),ANSWER)
        result=next(v["result"] for v in packets if "result" in v)
        self.assertEqual(set(result),{"text","regulation_cards","regulations_status"})
        self.check_card(result,seen,rank)
        self.assertIn("data: [DONE]",response.text)
    def test_actual_signed_sse_and_saved_history(self):
        c,seen,rank=self.session();h=self.login(c)
        with patch.object(routes,"ConversationLease",FixtureLease):
            response=c.post("/api/chat",json={"message":Q,"outbound_consent":True},headers=h)
        self.assertEqual(response.status_code,200,response.text)
        packets=frames(response.text)
        self.assertEqual("".join(v["content"] for v in packets if "content" in v),ANSWER)
        delivery=next(v["answer"] for v in packets if "answer" in v)
        self.check_card(delivery,seen,rank)
        cid=c.get("/api/conversations").json()[0]["id"]
        stored=c.get(f"/api/conversations/{cid}/messages").json()[-1]
        self.assertEqual(stored["content"],ANSWER)
        self.assertEqual(stored["regulation_cards"],delivery["regulation_cards"])

if __name__=="__main__" and "--fixture" in sys.argv:
    case=HighlightHTTP("test_actual_guest_json")
    try:
        c,seen,rank=case.session()
        r=c.post(PATH,json={"message":Q},headers={HEADER:"v1",CLOUD_HEADER:"a"*64})
        case.assertEqual(r.status_code,200,r.text)
        case.check_card(r.json(),seen,rank)
        print(json.dumps(r.json(),ensure_ascii=True))
    finally:case.doCleanups()
elif __name__=="__main__":
    suite=unittest.TestSuite(HighlightHTTP(n) for n in ("test_actual_guest_json","test_actual_guest_sse","test_actual_signed_sse_and_saved_history"))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
