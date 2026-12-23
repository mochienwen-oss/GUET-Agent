"""One public policy answerer for both local desktop transports."""
from dataclasses import dataclass
import re

from .public_evidence import select

RELATED_PARENT_POOL = 8

_OLD = re.compile(r"旧版|老版|当时版本|最新版|现行版|(?:最新|最近一次)修订|当前有效|现行有效")
_VERSION = re.compile(r"(?:19|20)\d{2}\s*年?(?:修订)?版|[〔【(\[]\s*(?:19|20)\d{2}\s*[〕】)\]]\s*\d+号")


def answer_regulation_turn(question, *, with_attachment=False, related=True):
    from .service import query_regulations

    if with_attachment:
        return {"text":"本机只检索公开规章，不会读取附件。","regulation_cards":[],"regulations_status":"out_of_scope"}
    # The public index has edition identities, not an audited live register.
    # A later repeal cannot be ruled out by a historical enactment/repeal clause.
    current=re.search(r"(?:现在|当前|目前|如今|至今|仍(?:然)?|最近|现在还).{0,16}(?:有效|生效|执行|施行|适用|实施|废止|作废|取代)|"
                      r"(?:还(?:在|能|算|是)?|是否|有没有).{0,5}(?:有效|管用|生效|废止|作废|失效)|现行有效|当前效力",question)
    # “某年级是否适用此条” is an object/scope inquiry, not proof that the historical
    # document remains legally current. Do not pre-empt a verifiable transition clause.
    from .policy_coverage import _COHORT
    vague_scope=not _COHORT.search(question) and re.search(r"(?:还(?:在|能|算|是)?|是否|有没有).{0,5}适用",question)
    if current or vague_scope:
        return {"text":"这些是已收录的历史文本，没有经核实的现行效力记录，不能据此断定目前仍有效或已废止。",
                "regulation_cards":[],"regulations_status":"clarify","reason":"current_applicability_unverified"}
    if _OLD.search(question) and not _VERSION.search(question):
        year=re.search(r"(?:19|20)\d{2}",question)
        hint=(f"请补充要查的 {year[0]} 年版本的文件名或文号，不会用其他年份代替。"
              if year else "请提供要查版本的文号或年份。收录了文件不等于已核实它仍然有效。")
        return {"text":hint,
                "regulation_cards":[],"regulations_status":"clarify"}
    if not related:  # Frozen answer-selection experiments only; no desktop caller sets it.
        return select(question,query_regulations(question,limit=16))
    from .related import related_materials
    from .policy_coverage import compose_coverage, cover_reviewed_conflicts, general_coverage
    def lookup(q,preferred=None):
        raw=query_regulations(q,limit=RELATED_PARENT_POOL,related=True)
        return related_materials(q,raw,preferred=preferred) if preferred else related_materials(q,raw)
    base=compose_coverage(question,lookup(question),lookup)
    return cover_reviewed_conflicts(question,general_coverage(question,base,lookup),lookup)


def public_payload(result,question=None):
    """Allow only bounded public display fields and verifiable code-point offsets.

    This is a transport boundary, not a second answer selector or a guest-only
    rewrite. An incomplete card is never used as evidence for a different claim.
    """
    status=result["regulations_status"]
    if status not in {"ok","partial"}:
        return {"text":result["text"][:1000],"regulations_status":status,"regulation_cards":[]}
    output=[]
    for row in result.get("regulation_cards",[])[:3]:
        full=row["text"]
        if len(full)>4000:
            # Retain an actual contiguous window around the selected excerpt.
            match=next(((full.find(t),len(t)) for t in result["text"].splitlines() if len(t)>5 and t in full),None)
            offset=max(0,min(len(full)-4000,match[0]-120)) if match else 0
        else:
            offset=0
        body=full[offset:offset+4000]
        verified=[]
        for span in (row.get("highlights") or [])[:12]:
            if not isinstance(span,dict):
                continue
            a,b,part=(span.get(k) for k in ("start","end","text"))
            if (type(a) is int and type(b) is int and offset<=a<b<=offset+len(body)
                    and isinstance(part,str) and len(part)<=160 and full[a:b]==part
                    and (not verified or a-offset>=verified[-1]["end"])):
                verified.append(dict(start=a-offset,end=b-offset,text=part))
        card={"title":row["title"][:200],"text":body,"heading_path":
              [h[:200] for h in (row.get("heading_path") or [])[:8]],"highlights":verified}
        if row.get("rank_group") in {"primary","related"}:
            card["rank_group"]=row["rank_group"]
        output.append(card)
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

    @classmethod
    def lookup(cls, question, *, with_attachment=False):
        found = answer_regulation_turn(question, with_attachment=with_attachment)
        return cls(public_payload(found,question))

    def display(self, *, application=None, legacy_highlighter=None):
        """Preserve the original evidence for local history; render a separate view."""
        answer = self.evidence
        cards = answer.get("regulation_cards") or []
        if (legacy_highlighter is not None and answer.get("regulations_status") in {"ok", "partial"}
                and cards and not any("rank_group" in card for card in cards)):
            spans = legacy_highlighter(answer["text"], cards)
            if spans:
                answer = {**answer, "answer_highlights": spans}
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
