"""Live only with --live: one synthetic approved public summary, zero user records."""
import asyncio
import os
from pathlib import Path
import re
import sys

here=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(here/"backend"))
from core.config import settings
from llm.dashscope_connection import KEY_FILE,ENV_KEY,read_key
from llm.dashscope_live import LiveModel
from knowledge.regulations import public_history as ph
from knowledge.regulations import dashscope_sai as sai

asset=Path(sys.argv[1]).resolve(strict=True)
settings.regulations_snapshot_path=str(asset)
originals=ph._approved_originals()
question=sai.SAI_SMOKE_QUESTION
data=[]
for (title,headings), original in originals.items():
    if '教室使用管理办法' not in title:
        continue
    for sentence in re.split(r"(?<=[；。])|\n",original):
        sentence=sentence.strip()
        if not ('班会' in sentence and ('审批' in sentence or '申请' in sentence)):
            continue
        pair=ph.validate({"question":question,"final_answer":sentence,"title":title,"headings":list(headings)},originals)
        if pair:
            data.append((1,pair))
            break
    if data:
        break
if not data:
    raise SystemExit("No verified public synthetic Q/A in pinned corpus")

async def check():
    model=LiveModel(read_key(here/"deploy/llm-api.json",os.environ.get(ENV_KEY),KEY_FILE))
    snap=await model.compress_public_history(ph.PublicSnapshot((),0,0),data)
    if not snap or snap.round!=1 or snap.pairs!=tuple(p for _,p in data):
        raise SystemExit("Cloud summary rejected or unavailable")
    messages=ph.answer_messages("fixture", "fixture current question", snap)
    assert [m["role"] for m in messages]==["system","system","user","user"]
    assert messages[-1]["content"]=="fixture current question"
    print("DASHSCOPE_PUBLIC_SUMMARY_OK synthetic_public_only=true round=1 ordered_messages=4")
    if "--include-answer" in sys.argv:
        pair=snap.pairs[0]
        cards=[{"title":pair.title,"heading_path":list(pair.headings),"rank_group":"primary",
                "text": originals[(pair.title,pair.headings)]}]
        reply=await model.interpret_public(question,cards,public_snapshot=snap)
        if not isinstance(reply,sai.DirectAnswer) or not reply.spans:
            raise SystemExit("Cloud interpretation with public snapshot was not verified")
        print("DASHSCOPE_PUBLIC_ANSWER_WITH_SNAPSHOT_OK exact_citation=true")
if "--live" in sys.argv:
    asyncio.run(check())
else:
    print("DASHSCOPE_PUBLIC_FIXTURE_READY anonymous_public_only=true")
