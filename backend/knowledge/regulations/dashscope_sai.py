"""Authorized cloud interpretation of exact originals from the frozen public release."""
import asyncio
from dataclasses import dataclass
from contextlib import closing
from unicodedata import category, normalize
from functools import lru_cache
from hashlib import file_digest
import json
from pathlib import Path
import re
import sqlite3

import httpx

from llm.dashscope_connection import BASE_URL, MODEL

APPROVED_SNAPSHOT = "4837dffdfe13de0179636a259ab3146b78a64fdf412066c2ba3bebd4b74725c2"
SAI_SMOKE_QUESTION = "学生借教室开班会，该找哪个部门审批？"
SAI_SMOKE_MISSING = "学生借教室开班会，校团委收到申请后一般要几个工作日办完审批？"
UNAVAILABLE = "这次没能核实答案。可以打开原文核对。"
INSUFFICIENT = "这些公开原文没有明确回答这个问题，不能据此推断。"
THROTTLED = "公开解读请求较多，请稍后再试。以上原文仍可查看。"
# Polite first-person wording is okay; actual records and personal cases stay local.
_CAMPUS = re.compile(r"桂电|桂林电子科技大学|本校|学校|校园|校规|教务处")
_CONCRETE = re.compile(
    r"(?:我|本人|他|她|室友|舍友|朋友|同桌|同学|家长)的.{0,14}(?:课表|成绩|绩点|考勤|排名|学籍|通知|待办|"
    r"资料|明细|记录|号码|账号|电话|邮箱|申请|审核|个人|位置|座位|密码)|"
    r"(?:我|本人|他|她)(?:这次|上次|刚才|目前|已经|昨天|这一轮).{0,15}(?:拿到|考了|结果|通过|已批|课表|分数|记录)|"
    r"(?:我的?|他(?:的)?|她(?:的)?)(?:室友|舍友|同桌|朋友|同学)|"
    r"(?:学生名单|个人档案|个案|姓名:|姓名：|昵称:|昵称：)|"
    r"(?:室友|舍友|同学|朋友)[小老阿][\u3400-\u9fff]{1,3}|[\u3400-\u9fff]{1,3}某(?:同学|老师)?|"
    r"(?:挂科|没通过|被扣分|获批|办理完成)了|\b[A-Z][a-z]+\s+[A-Z][a-z]+\b"
)
# Outbound text is the whole question, not just the topic recognized by routing.
# Check every requested clause for a live read or a particular case. This gate
# never requests login or decides whether local policy calculations can run.
_EGRESS_CLAUSES = re.compile(r"[，,；;。！？!?\n]+|(?:顺便|顺带|另外|此外|同时|然后|并且|以及)")
_CASE_STATE = re.compile(r"进度|状态|办理结果|审批结果|申请结果|办到|到哪(?:一?步|个环节)|"
                         r"(?:批|办|审|受理|通过)(?:下来|好了|了没|过没)|(?:轮到|排到)(?:我|本人|自己)")
_READ_CASE = re.compile(r"查|看|核对|调取|读取|确认|告诉|替我|帮我")
_PERSONAL_RECORD = re.compile(r"课表|课程表|上课安排|上什么课|待办|通知|座位号|账号|成绩单")

def _requests_record(question,*,selected=False):
    from conversations.campus_router import plan
    from conversations.public_campus import _PERSON, _NORMATIVE, _OPERATE, requests_unsupported_write
    if requests_unsupported_write(question):return True
    # An operationally dated schedule is not public evidence, even inside a compound request.
    for part in re.split(r"[，,；;。！？!?]|以及|同时|顺便|顺带|和",question):
        if re.search(r"今天|明天|后天|这周|下周|今晚|明早",part) and re.search(r"课表|课程表|上课安排|课程安排",part) and not _NORMATIVE.search(part):return True

    for clause in filter(None, (p.strip() for p in _EGRESS_CLAUSES.split(question))):
        # A polite request (e.g. “告诉我公示期”) does not make a rule personal.
        subject = re.sub(r"告诉我|帮我|请问|我(?:想|要)(?:了解|问|知道)", "", clause)
        owner = _PERSON.search(subject)
        # Reuse the account-operation boundary on independent clauses; never use
        # failure to match a topic as evidence that the public clause is ineligible.
        if selected and _OPERATE.fullmatch(clause) and not _NORMATIVE.search(clause):return True
        if not selected and plan(clause).intent in {"schedule", "campus_alerts"}:
            return True
        if (owner and _PERSONAL_RECORD.search(clause)
                or _CASE_STATE.search(clause) and (owner or _READ_CASE.search(clause))):
            return True
    return False


def eligible_question(question,*,selected=False):
    from conversations.public_campus import (_instance_result,_THIRD_PARTY_READ,_RECORDED_SCORE_LOOKUP,
                                              _DISCLOSED_INSTANCE,_NO_LOOKUP)
    from conversations.campus_router import for_request_privacy_scan
    from llm.dashscope_live import _PRIOR, scan_approved_text
    from core.errors import ApiError
    from .policy_values import contains_numeric_application

    if (not isinstance(question,str) or _CONCRETE.search(question) or _PRIOR.search(question)
            or contains_numeric_application(question) or _requests_record(question,selected=selected)):
        return False
    if (_THIRD_PARTY_READ.search(question) or _RECORDED_SCORE_LOOKUP.search(question)
            or _DISCLOSED_INSTANCE.search(question) or _instance_result(question) or _NO_LOOKUP.search(question)):
        return False
    try:
        scan_approved_text(question,local_numeric_scan=None if selected else for_request_privacy_scan(question))
    except ApiError:
        return False
    return True


def _has_public_connection(question,sources):
    from .public_evidence import _terms, norm

    if _CAMPUS.search(question):
        return True
    nq=norm(question)
    structural=norm("\n".join(s["title"]+" "+" ".join(s["headings"]) for s in sources))
    body=norm("\n".join(s["original"] for s in sources))
    terms=[t for t in _terms(nq) if len(t)>=2]
    if any(t in structural for t in terms):
        return True
    if any(f"《{norm(s['title'])}》" in nq for s in sources):
        return True
    return sum(t in body for t in terms)>=2


def _key(path):
    p=Path(path)
    if not p.is_absolute() or p.resolve(strict=True)!=p or not p.is_file():
        raise ValueError("non-release snapshot path")
    st=p.stat()
    return p,st.st_size,st.st_mtime_ns,st.st_ino


@lru_cache(maxsize=1)
def _approved_sections(signature):
    path=signature[0]
    with path.open("rb") as file:
        if file_digest(file,"sha256").hexdigest()!=APPROVED_SNAPSHOT:
            raise ValueError("public release snapshot fingerprint mismatch")
    with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
        data=[json.loads(row[0]) for row in db.execute("SELECT payload FROM evidence")]
    if _key(path)!=signature:
        raise ValueError("public release snapshot changed")
    return ApprovedSources(data)


SOURCE_ID = ("doc_id","version_id","section_id")


class ApprovedSources(dict):
    """Version-aware registry; legacy title/path reads only resolve when unique."""
    def __init__(self,rows):
        super().__init__();self.by_id={};self.unique_ids={};self.editions={};ambiguous=set()
        for row in rows:
            key=row["title"],tuple(row["heading_path"])
            identity=tuple(row[k] for k in SOURCE_ID)
            if identity in self.by_id:raise ValueError("duplicate published source identity")
            self.by_id[identity]=(key,row["text"])
            # These are catalog declarations of a published edition, never a
            # certificate that it is currently in force or supersedes all others.
            self.editions[identity]={field:row[field] for field in
                ("document_number","issue_date","effective_date")
                if isinstance(row.get(field),str) and _short_plain(row[field],80)}
            if key in self:ambiguous.add(key)
            else:self[key]=row["text"];self.unique_ids[key]=identity
        for key in ambiguous:del self[key],self.unique_ids[key]


def _source_key(card,originals):
    key=card["title"],tuple(card["heading_path"]);body=card["text"]
    if any(k in card for k in SOURCE_ID):
        identity=tuple(card.get(k) for k in SOURCE_ID)
        if not all(isinstance(v,str) and v and len(v)<=256 for v in identity):
            return None
        return identity if getattr(originals,"by_id",{}).get(identity)==(key,body) else None
    return getattr(originals,"unique_ids",{}).get(key,key) if originals.get(key)==body else None


def edition_metadata(card,originals=None):
    """A card cannot acquire a release date or document number by modifying its display fields."""
    from core.config import settings
    try:
        if originals is None:originals=_approved_sections(_key(settings.regulations_snapshot_path))
        return dict(getattr(originals,"editions",{}).get(_source_key(card,originals),{}))
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):return {}


def verified_source(card):
    """Cache and answer egress use the same immutable snapshot identity check."""
    from core.config import settings
    try:return bool(_source_key(card,_approved_sections(_key(settings.regulations_snapshot_path))))
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):return False


def verified_payload(question,cards,*,selection=None):
    from core.config import settings

    from .regulation_intent import PublicScope
    if selection is not None and (not isinstance(selection,PublicScope) or not selection.permits(question,cloud=True)):
        return None
    if (not(selection is not None and selection.authorized_current) and not eligible_question(question,selected=selection is not None)) or not 1<=len(cards)<=8:
        return None
    try:
        originals=_approved_sections(_key(settings.regulations_snapshot_path))
        sources=[]
        seen=set()
        seen_related=False
        for n,c in enumerate(cards,1):
            k=_source_key(c,originals)
            group=c["rank_group"]
            if (not k or k in seen or len(c["text"])>4000
                    or group not in {"primary","related"} or (n==1 and group!="primary")
                    or (seen_related and group=="primary")):
                return None
            seen.add(k)
            seen_related=seen_related or group=="related"
            # Only the locally assigned display group and exact public source
            # identity/body cross the boundary; no scores, paths, URLs, or user data.
            edition=edition_metadata(c,originals)
            sources.append({"source":n,"rank_group":group,"title":c["title"],
                            "headings":c["heading_path"],"original":c["text"],
                            **{field:c[field] for field in SOURCE_ID if field in c},
                            **({"edition_metadata":edition} if edition else {})})
        if selection is None and not _has_public_connection(question,sources):
            return None
        packet={"question":question,"sources":sources}
        if selection is not None and selection.previous_clause:
            packet["prior_public_subject"]=selection.previous_clause
        payload=json.dumps(packet,ensure_ascii=False)
        return payload if len(payload.encode("utf8"))<=32000 else None
    except (ValueError,TypeError,KeyError,OSError,sqlite3.Error):
        return None


@dataclass(frozen=True)
class DirectAnswer:
    text: str
    spans: tuple
    claims: tuple = ()
    goals: tuple = ()
    statements: tuple = ()
    current_status_unverified: bool = False


def _short_plain(value,limit):
    return (isinstance(value,str) and value==value.strip() and 0<len(value)<=limit
            and not any(category(c).startswith("C") for c in value)
            and not re.search(r"https?://|<[^>]+>|原文依据|相关条款|SAI 解读",value,re.I))


def project_answer(raw, question, cards):
    from .public_evidence import _parts_of_speech, _terms, norm

    if not isinstance(raw,str) or len(raw)>2500:
        raise ValueError("invalid structured answer")
    data=json.loads(raw)
    if isinstance(data,dict) and set(data)=={"status","missing"} and data["status"]=="insufficient":
        missing=data["missing"]
        if not _short_plain(missing,90) or len(missing)<4 or missing not in question:
            raise ValueError("missing detail is not present in the question")
        return DirectAnswer("原文没有明确说明："+missing.rstrip("？?。")+"。",()),"insufficient"
    if not isinstance(data,dict) or set(data)!={"status","answer","citations"} or data["status"]!="answered":
        raise ValueError("invalid structured answer shape")
    answer,citations=data["answer"],data["citations"]
    if not _short_plain(answer,160) or not isinstance(citations,list) or not 1<=len(citations)<=3:
        raise ValueError("invalid answer or evidence count")
    spans,quotes=[],[]
    for c in citations:
        if not isinstance(c,dict) or set(c)!={"source","quote"}:
            raise ValueError("invalid exact citation")
        n,q=c["source"],c["quote"]
        if type(n) is not int or not 1<=n<=len(cards) or not isinstance(q,str) or not 8<=len(q)<=160 or q!=q.strip():
            raise ValueError("invalid evidence source or span")
        original=cards[n-1]["text"]
        i=original.find(q)
        if i<0 or original.find(q,i+1)>=0:
            raise ValueError("unverified or ambiguous citation")
        end=i+len(q)
        if any(k==n-1 and i<stop and end>start for k,start,stop,_ in spans):
            raise ValueError("overlapping citations")
        spans.append((n-1,i,end,q))
        quotes.append(q)
    from .verified_claims import support,format_answer
    claims=support(question,answer,cards,spans)
    # Historical single-response projection; end-user generated claims take the
    # provenance and entailment path in claim_delivery, not this fixture reader.
    return DirectAnswer(format_answer(question,answer,"\n".join(quotes)),tuple(spans),claims),"ok"


def apply_answer(local, interpretation,question=None):
    if isinstance(interpretation,DirectAnswer) and interpretation.current_status_unverified:
        # Retrieval succeeded, but the requested legal-status claim could not
        # be certified. Keep cards and do not mark this outcome verified.
        local={**local,"regulations_status":"partial"}
        if local.get("source_conflict"):
            local["text"]+="\n当前效力登记也未核实。"
    if local.get("source_conflict"):
        # The reviewed conflict cannot be adjudicated by a model. A second requested
        # fact may still be shown when it is an exact extract from a separately
        # cited, non-conflicting original passage.
        if not isinstance(interpretation,DirectAnswer) or not question:return local
        from .conflict_subject import matches,_RULES
        goals=interpretation.goals
        if len(goals)<2:return local
        disputed={i for i,span in goals if any(matches(code,span) for code in _RULES)}
        if not disputed:return local  # An unlocalized conflict is never a scalar answer.
        cards=[{**v,"highlights":list(v.get("highlights") or [])} for v in local.get("regulation_cards",())]
        extra=[]
        for goal,text,(n,a,b,quote) in interpretation.statements:
            if goal in disputed or not 0<=n<len(cards) or cards[n]["text"][a:b]!=quote:continue
            if any(h["start"]<b and a<h["end"] for h in cards[n]["highlights"]):continue
            if text not in extra:extra.append(text)
            cards[n]["highlights"].append({"start":a,"end":b,"text":quote})
        if not extra:return local
        for c in cards:c["highlights"]=sorted(c["highlights"],key=lambda h:(h["start"],h["end"]))[:12]
        return {**local,"text":local["text"]+"\n"+" ".join(extra),"regulation_cards":cards}
    if not isinstance(interpretation,DirectAnswer):
        return {**local,"text":interpretation or "暂未生成解读。可以打开原文核对。"}
    cards=[{**card,"highlights":list(card.get("highlights") or [])} for card in local.get("regulation_cards",[])]
    replaced=set()
    for n,start,end,quote in sorted(interpretation.spans):
        if n>=len(cards) or cards[n]["text"][start:end]!=quote:
            return {**local,"text":UNAVAILABLE}
        if n not in replaced:cards[n]["highlights"]=[];replaced.add(n)
        cards[n]["highlights"].append({"start":start,"end":end,"text":quote})
    return {**local,"text":interpretation.text,"regulation_cards":cards}


async def request(payload,cards,*,key,tls,transport=None,observe=None,public_snapshot=None):
    status,found_model,usage,finish,result=None,None,None,None,"unavailable"
    try:
        async with asyncio.timeout(12):
            transport=transport or httpx.AsyncHTTPTransport(verify=tls,trust_env=False,retries=0)
            timeout=httpx.Timeout(connect=5,read=9,write=5,pool=3)
            async with httpx.AsyncClient(transport=transport,timeout=timeout,
                                         follow_redirects=False,trust_env=False) as client:
                from .public_history import answer_messages
                from .claim_delivery import PROMPT
                body={"model":MODEL,"messages":answer_messages(PROMPT,payload,public_snapshot),"max_tokens":1400,
                      "temperature":0,"stream":False,"enable_thinking":False,"response_format":{"type":"json_object"}}
                async with client.stream("POST",BASE_URL+"/chat/completions",json=body,headers={
                        "Authorization":"Bearer "+key,"Accept":"application/json","Accept-Encoding":"identity"}) as r:
                    status=r.status_code
                    if status!=200 or r.headers.get("content-type","").partition(";")[0].strip().lower()!="application/json":
                        return UNAVAILABLE
                    data=bytearray()
                    async for part in r.aiter_bytes():
                        data.extend(part)
                        if len(data)>48000:
                            return UNAVAILABLE
            raw=json.loads(data)
            if raw.get("model")!=MODEL:
                return UNAVAILABLE
            found_model=MODEL
            names=("prompt_tokens","completion_tokens","total_tokens")
            info=raw.get("usage")
            if isinstance(info,dict) and all(type(info.get(k)) is int and 0<=info[k]<=100000 for k in names):
                usage={k:info[k] for k in names}
            choices=raw["choices"]
            finish=choices[0].get("finish_reason") if len(choices)==1 else None
            if finish!="stop":
                result="incomplete"
                return UNAVAILABLE
            msg=choices[0]["message"]
            if msg.get("tool_calls") or msg.get("function_call"):
                return UNAVAILABLE
            try:
                from .claim_delivery import prepare
                answer=prepare(msg["content"],json.loads(payload)["question"],cards);result="claims_prepared"
            except (ValueError,TypeError,KeyError):
                result="invalid_citation"
                return UNAVAILABLE
            return answer
    except (httpx.HTTPError,TimeoutError,ValueError,KeyError,TypeError,AttributeError):
        return UNAVAILABLE
    finally:
        if observe is not None:
            observe({"kind":"sai_public_check","outcome":result,"http_status":status,
                     "returned_model":found_model,"usage":usage,"source_count":len(cards),
                     "finish":finish if finish in ("stop","length","content_filter") else None})
