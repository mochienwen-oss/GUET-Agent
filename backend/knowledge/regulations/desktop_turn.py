"""One public policy answerer for both local desktop transports."""
from dataclasses import dataclass

from .regulation_intent import PublicScope
from .public_evidence import select
from .policy_coverage import public_identity,incomplete_identity,unresolved_source

RELATED_PARENT_POOL = 8

def answer_regulation_turn(question, *, with_attachment=False, related=True, subquestions=(),selection=None):
    from .service import query_regulations

    if with_attachment:
        return {"text":"本机只检索公开规章，不会读取附件。","regulation_cards":[],"regulations_status":"out_of_scope"}
    if selection is not None and (not isinstance(selection,PublicScope) or not selection.permits(question)):
        return {"text":"本轮没有绑定这项公开查询。","regulation_cards":[],"regulations_status":"out_of_scope"}
    if selection is not None:
        from .service import selected_regulations
        from .related import related_materials
        raw=selected_regulations(question,selection,limit=RELATED_PARENT_POOL,ranking_queries=tuple(subquestions))
        return related_materials(question,raw,selection=selection)
    if not related:  # Frozen answer-selection experiments only; no desktop caller sets it.
        return select(question,query_regulations(question,limit=16))
    from .related import related_materials
    # All three channels use the original admission, edition and scope constraints.
    # Only the embedding / lexical ranking input varies. Parents are never truncated.
    options={"ranking_queries":tuple(subquestions)} if subquestions else {}
    return related_materials(question,query_regulations(question,limit=RELATED_PARENT_POOL,related=True,**options))


def public_payload(result,question=None):
    """Allow only bounded public display fields and verifiable code-point offsets.

    This is a transport boundary, not a second answer selector or a guest-only
    rewrite. An incomplete card is never used as evidence for a different claim.
    """
    status=result["regulations_status"]
    if status not in {"ok","partial"}:
        return {"text":result["text"][:1000],"regulations_status":status,"regulation_cards":[]}
    output=[]
    oversized=False
    for row in result.get("regulation_cards",[])[:8]:
        if incomplete_identity(row):return unresolved_source()
        body=row["text"]
        if len(body)>4000:
            oversized=True
            continue
        verified=[]
        for span in (row.get("highlights") or [])[:12]:
            if not isinstance(span,dict):
                continue
            a,b,part=(span.get(k) for k in ("start","end","text"))
            if (type(a) is int and type(b) is int and 0<=a<b<=len(body)
                    and isinstance(part,str) and len(part)<=160 and body[a:b]==part
                    and (not verified or a>=verified[-1]["end"])):
                verified.append(dict(start=a,end=b,text=part))
        card={**public_identity(row),"title":row["title"][:200],"text":body,"heading_path":
              [h[:200] for h in (row.get("heading_path") or [])[:8]],"highlights":verified}
        if row.get("rank_group") in {"primary","related"}:
            card["rank_group"]=row["rank_group"]
        output.append(card)
    if oversized:
        if not output:
            return {"text":"原文超过传输上限，不能提供完整条款。","regulations_status":"unavailable","regulation_cards":[]}
        result={**result,"text":"部分原文无法完整传输。"+result["text"]};status="partial"
    if not output:
        return {"text":"暂未找到相关原文。","regulations_status":"not_found","regulation_cards":[]}
    payload={"text":result["text"][:1000],"regulations_status":status,"regulation_cards":output}
    from .contextual import source_notes
    return source_notes(payload,question)


@dataclass(frozen=True)
class PublicReply:
    """Published evidence for one public lookup, without transport or identity.

    Session state, consent, and cancellation belong to the calling adapter.
    Only a caller that has authorized this turn may supply an interpreter.
    """
    evidence: dict
    rewrite_state: str = "local"
    selection: PublicScope | None = None

    @classmethod
    def lookup(cls, question, *, with_attachment=False, subquestions=(),selection=None):
        options={}
        if subquestions:options["subquestions"]=subquestions
        if selection is not None:options["selection"]=selection
        found=answer_regulation_turn(question,with_attachment=with_attachment,**options)
        return cls(public_payload(found,question),selection=selection)

    @classmethod
    async def acquire(cls,question,*,provider,run_sync,with_attachment=False,selection=None):
        from .semantic_search import rewrite
        options={"selection":selection} if selection is not None else {}
        variants,state=await rewrite(question,None if with_attachment else provider,**options)
        result=await run_sync(lambda: cls.lookup(question,with_attachment=with_attachment,**options,
                                                **({"subquestions":variants} if variants else {})))
        return cls(result.evidence,state,selection)

    def display(self, *, application=None, legacy_highlighter=None):
        """Preserve the original evidence for local history; render a separate view."""
        answer = self.evidence
        cards = answer.get("regulation_cards") or []
        if (legacy_highlighter is not None and answer.get("regulations_status") in {"ok", "partial"}
                and cards and not any("rank_group" in card for card in cards)):
            spans = legacy_highlighter(answer["text"], cards)
            if spans:
                answer = {**answer, "answer_highlights": spans}
        if self.selection is not None:application=self.selection.application
        if application is not None:
            from .policy_values import render_application
            return render_application(application, answer)
        return answer

    @property
    def has_ranked_evidence(self):
        cards = self.evidence.get("regulation_cards") or []
        return bool(cards) and all(card.get("rank_group") in {"primary", "related"} for card in cards)

    async def interpret(self, question, authorized_interpreter):
        """Offer only ranked display cards; keep cancellation distinct from provider failure."""
        if self.selection is not None:
            if not isinstance(self.selection,PublicScope) or not self.selection.permits(question):
                return {"text":"本轮没有绑定这项公开查询。","regulation_cards":[],"regulations_status":"out_of_scope"}
            if not self.selection.allow_cloud:return self.display()
        if not self.has_ranked_evidence:
            return self.evidence
        from .dashscope_sai import UNAVAILABLE, apply_answer
        try:
            interpretation = await authorized_interpreter(question, self.evidence["regulation_cards"])
        except InterruptedError:
            raise
        except Exception:
            interpretation = UNAVAILABLE
        return apply_answer(self.evidence, interpretation,question=question)


async def retrieve_public_tool(query,*,provider,run_sync,allow_cloud=True,identity=(),keywords=()):
    """Return observed source facts, not a nested generated answer.

    The native tool invocation selects the query. The approved immutable public
    snapshot, not the caller's account identity or a model opinion, owns sources.
    The outer agent receives the full observation and retains the original cards.
    """
    from .dashscope_sai import edition_metadata,verified_source
    from .policy_coverage import source_key
    scope=PublicScope.from_tool(query,allow_cloud=allow_cloud,keywords=keywords)
    def result(display,sources=(),rewrite_state="local"):
        return {"observation":{"status":display["regulations_status"],"sources":list(sources),
                               "current_register_verified":False,"source_conflict":bool(display.get("source_conflict")),
                               "rewrite_state":rewrite_state,"detail":display["text"]},
                "display":display}
    if scope is None:
        return result({"text":"公共检索参数无法安全处理。","regulations_status":"out_of_scope","regulation_cards":[]})
    turn=await PublicReply.acquire(scope.clause,provider=provider if allow_cloud else None,run_sync=run_sync,selection=scope)
    display=dict(turn.evidence);cards=[];sources=[];used=set();unverified=False
    for card in display["regulation_cards"]:
        ident=source_key(card)
        if not public_identity(card) or not verified_source(card):
            unverified=True;continue
        if ident in used:continue
        used.add(ident);cards.append(card)
        sources.append({**public_identity(card),"title":card["title"],"heading_path":list(card["heading_path"]),
                        "original":card["text"],"rank_group":card.get("rank_group"),
                        "edition_metadata":edition_metadata(card)})
    display["regulation_cards"]=cards
    if unverified:
        display["regulations_status"]="partial" if cards else "unavailable"
        display["text"]+="\n部分原文未通过批准的来源身份核验。" if cards else "\n本轮没有通过来源身份核验的原文。"
    return result(display,sources,turn.rewrite_state)
