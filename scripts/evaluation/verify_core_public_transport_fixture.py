"""Offline two-phase policy delivery with an actual approved public source; no accounts, writes or network."""
import asyncio,json,os,re,sqlite3,sys
from pathlib import Path
from unittest.mock import patch
import httpx
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"backend"));os.environ["DATABASE_URL"]="sqlite:///:memory:"
from core.config import settings
from knowledge.regulations import dashscope_sai as sai
from llm.dashscope_live import LiveModel
from llm.dashscope_connection import MODEL

async def run(snapshot):
    with sqlite3.connect(snapshot.as_uri()+"?mode=ro&immutable=1",uri=True) as db:
        doc=next(r for raw, in db.execute("SELECT payload FROM evidence") if
                 (r:=json.loads(raw))["title"].endswith("教室使用管理办法") and r["heading_path"][-1]=="第四条")
    quote=next(x.strip() for x in re.split(r"(?<=。)",doc["text"]) if "班会" in x and "校团委" in x)
    row={k:doc[k] for k in ("doc_id","version_id","section_id","title","heading_path","text")}
    row["rank_group"]="primary";q=sai.SAI_SMOKE_QUESTION
    for outage in [False,True]:
        names=[]
        def mock(req):
            b=json.loads(req.content)
            if "tools" in b:
                name=b["tools"][0]["function"]["name"];names.append(name)
                if outage:return httpx.Response(503)
                f={"name":name,"arguments":'{"verdicts":[{"claim":1,"supported":true}]}'}
                return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"tool_calls","message":{"role":"assistant","tool_calls":[{"id":"r1","type":"function","function":f}]}}]})
            names.append("draft")
            evidence=json.loads(b["messages"][-1]["content"])["sources"][0]
            assert evidence["section_id"]==doc["section_id"] and evidence["original"]==doc["text"]
            draft={"goals":[dict(id=1,span=q,status="supported")],"claims":[dict(goal_id=1,evidence_id=1,text="向校团委申请。",quote=quote)]}
            return httpx.Response(200,json={"model":MODEL,"choices":[{"finish_reason":"stop","message":{"content":json.dumps(draft)}}]})
        with patch.object(settings,"regulations_snapshot_path",str(snapshot)):
            result=await LiveModel("synthetic-fixture-only",transport=httpx.MockTransport(mock)).interpret_public(q,[row],guest=True)
        assert names==["draft","check_goal_support"] and isinstance(result,sai.DirectAnswer)
        if outage:assert "核证服务暂不可用" in result.text and not result.spans
        else:assert "校团委" in result.text and result.spans[0][-1]==quote
    print("PASS immutable release source and source ID, mock accepted and HTTP 503 verifier, guest transport")
if __name__=="__main__":
    asyncio.run(run(Path(sys.argv[1]).resolve(strict=True)))
