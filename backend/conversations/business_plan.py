"""Bounded read plans for authenticated campus chat. Never an authorization decision."""
from __future__ import annotations

import re
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, model_validator
from campus.course_parameters import CourseSelectionV1, course_arguments
from campus.parameter_contract import InvalidParameters, NeedsUser
from conversations import campus_router as router

class ReadArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    course: CourseSelectionV1 | None = None
    period: int | None = Field(default=None, ge=1, le=14)
    time_band: Literal["morning","noon","afternoon","evening"] | None = None
    sources: tuple[Literal["todo","notification","bulletin"], ...] = ()

class ReadTask(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    id: int = Field(ge=1,le=8)
    tool: Literal["schedule","campus_alerts"]
    arguments: ReadArgs
    depends_on: tuple[int,...] = ()
    when: Literal["complete","has_courses","no_courses"] = "complete"

    @model_validator(mode="after")
    def consistent(self):
        a=self.arguments
        if self.tool=="schedule" and (a.course is None or a.sources):
            raise ValueError("schedule arguments required")
        if self.tool=="campus_alerts" and (a.course is not None or a.period or a.time_band
                or not a.sources or len(set(a.sources))!=len(a.sources)):
            raise ValueError("named alert sources required")
        if len(set(self.depends_on))!=len(self.depends_on) or any(type(n) is not int or not 1<=n<self.id for n in self.depends_on):
            raise ValueError("invalid dependency")
        if self.when!="complete" and not self.depends_on:raise ValueError("condition needs observed result")
        return self

class ReadPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)
    tasks: tuple[ReadTask,...] = Field(max_length=8)
    @model_validator(mode="after")
    def ordered(self):
        for i,t in enumerate(self.tasks):
            if t.id!=i+1 or (t.when!="complete" and sum(self.tasks[n-1].tool=="schedule" for n in t.depends_on)!=1):
                raise ValueError("unbound task")
        return self

_SPLIT=re.compile(r"[，,；;。!?！？]+|(?:随后|然后|接着)|(?=再(?:帮我)?(?:查|看|读|列))|(?:并且|同时)(?=(?:帮我)?(?:查|看|读|列))")
_TRIM=re.compile(r"^(?:(?:那么|然后|随后|接着|另外|并且|同时|那就|我只想|我想|还要|也想|只想|先|再|也|就|才|只|仅|还|并|我)(?!(?:的|本人)))*")
_ACTION=re.compile(r"^(?:(?:请|麻烦|劳驾|帮我|给我|先|再|只|也|还|就|才|仅|想)*(?:查询|查看|读取|显示|列一下|列出|看看|看一下|查一下|查下|查|看|读|列)(?:一下)?)*")
_EXCLUDE=re.compile(r"^(?:(?:我说的|说的)?不是|(?:先|也|都|请)?(?:别|不用|不要|不必|不需|不想|无需|不)(?:再)?(?:查|看|读|打开|要)?)")
_TRAIL_NEG=re.compile(r"(?:也|都|先)?(?:不看|别看|别查|别打开|不用查|不查|先放一放|不用看)了?$")
_ALERT=re.compile(r"(?:(?:我(?:的)?|学校|校内|校园|教学平台的?|教学|课程|教务|最新的?|未读的?)*(?:通知|公告|[待代]办|作业))")
_LINK=re.compile(r"(?:和|及|以及|跟|与|、)")
_END=re.compile(r"(?:分别)?(?:有哪[些项]|有哪些|都有哪些|有什么|是什么|怎么样)?[呢吗呀啊]?$")
_CONDITION=re.compile(r"^(?:如果|若是|要是|假如|若)(.+?)(?:那就|就|才|的话)?$")
_COURSE_COND=re.compile(rf"^({router._DATE_ATOM})(?:的)?(?:(没|无|没有)课|有课)$")
_ALLOWED_COURSE=re.compile(rf"^(?:{router._DATE_ATOM}|本周|这周|下周|本星期|下星期|今日|明日|明儿)?(?:的)?(?:全天|整天|上午|下午|晚上|早上|中午|明早|今晚|第[一二三四五六七八九十0-9]+节)?(?:的)?(?:我的|本人)?(?:课表|课程表|上课安排|什么课|哪些课|有课|没课)$")

def _ref(part,card,today):
    bare=_END.sub("",part).strip()
    word=_ACTION.sub("",bare).removeprefix("我的")
    folded=word.replace("今日","今天").replace("明日","明天")
    refresh=folded.startswith(("刷新","同步","更新"))
    if refresh:folded=re.sub(r"^(?:刷新|同步|更新)(?:一下)?(?:我的)?","",folded)
    if _ALERT.fullmatch(folded):
        return "campus_alerts",ReadArgs(sources=router.alert_scope(folded))
    if _ALLOWED_COURSE.fullmatch(folded):
        candidate=router.plan("查询"+folded,card)
        if candidate.intent!="schedule":return None
        course=course_arguments(candidate.question or "查询"+folded,today=today)
        if refresh:course['refresh']=True
        return "schedule",ReadArgs(course=CourseSelectionV1.model_validate(course,strict=True),
                                   time_band=candidate.time_band,period=candidate.period)
    return None

def compile_reads(question,card,today):
    if not isinstance(question,str) or not 0<len(question)<=400 or today is None:return None
    # No substring recognition: every nonconnector character must belong to an
    # explicit permitted object. A name, public-policy clause, write, quote or
    # unresolved condition falls back to the existing conservative entry gate.
    question=re.sub(r"(?<=课)(?:的话)?(?:就|才)(?=(?:帮我)?(?:查|看|读|列))","，",question)
    parts=[p.strip() for p in _SPLIT.split(question.strip()) if p.strip()]
    if not parts or len(parts)>8:return None
    pending="complete"; tasks=[]
    try:
        for p in parts:
            p=_TRIM.sub("",p)
            condition=_CONDITION.fullmatch(p)
            if condition:
                clause=_COURSE_COND.fullmatch(condition[1])
                if not clause or pending!="complete":return None
                ref=_ref(clause[1]+"的课表",card,today)
                if not ref:return None
                tasks.append((*ref,pending));pending="no_courses" if clause[2] else "has_courses"
                continue
            neg=_EXCLUDE.match(p) or _TRAIL_NEG.search(p)
            if neg:p=p[:neg.start()]+p[neg.end():]
            p=_END.sub("",p)
            items=_LINK.split(p)
            if not items or any(not x for x in items):return None
            for item in items:
                ref=_ref(item.strip(),card,today)
                if not ref:return None
                tool,a=ref
                if neg:
                    # A negation cancels earlier occurrences of this object/scope, not a different
                    # day or an affirmative correction appearing in a later clause.
                    scoped=bool(re.search(router._DATE_ATOM,item) or a.period or a.time_band)
                    remaining=[]
                    for earlier,old,condition in tasks:
                        if earlier!=tool:remaining.append((earlier,old,condition));continue
                        if tool=="campus_alerts":
                            keep=tuple(s for s in old.sources if s not in a.sources)
                            if keep:remaining.append((earlier,ReadArgs(sources=keep),condition))
                        elif scoped and (old.course,old.period,old.time_band)!=(a.course,a.period,a.time_band):
                            remaining.append((earlier,old,condition))
                    tasks=remaining
                    continue
                # Adjacent sources read with one typed call, preserving named order.
                if tool=="campus_alerts" and tasks and tasks[-1][0]==tool and len(items)>1 and pending=="complete":
                    prev=tasks[-1]
                    tasks[-1]=(tool,ReadArgs(sources=tuple(dict.fromkeys((*prev[1].sources,*a.sources)))),prev[2])
                else:tasks.append((tool,a,pending))
                pending="complete"
        if pending!="complete":return None
        keep=[]
        for t,a,cond in tasks:
            keep.append(ReadTask(id=len(keep)+1,tool=t,arguments=a,depends_on=(len(keep),) if keep else (),when=cond))
        return ReadPlan(tasks=tuple(keep))
    except (ValueError,InvalidParameters,NeedsUser):
        return None

class MixedRead(BaseModel):
    model_config=ConfigDict(extra="forbid",frozen=True,strict=True)
    before:ReadPlan
    public_question:str=Field(min_length=4,max_length=280)
    after:ReadPlan

def partition_public_read(question,card,today):
    # Only two independently complete requests may cross service boundaries.
    # Unknown/free text, multiple policy topics, or references to a preceding
    # personal result never enter public generation. Neither tool sees the whole sentence.
    if len(question)>400:return None
    parts=[p.strip() for p in re.split(r"[；;。！？!?]|[，,]\s*(?=再|然后|接着|同时|另外|还要|顺便)",question) if p.strip()]
    if not 2<=len(parts)<=4:return None
    from knowledge.regulations import dashscope_sai as sai
    from conversations import public_campus
    flags=[]
    for p in parts:
        bare=re.sub(r"^(?:请|先|再|然后|接着|同时|另外|还要|顺便|想问|问下|问问|问一下|问)+","",p)
        own=compile_reads(p,card,today)
        if own is not None and own.tasks:flags.append(('read',p));continue
        if not bare or re.search(r"这(?:个|项|门|条)(?:结果|记录|课程)|根据(?:我的|刚查)|刚才|上述|以上|前一项",bare):return None
        gate=public_campus.gate(bare,router.plan(bare))
        if gate.kind!='lookup' or gate.public_part or gate.application is not None or not sai.eligible_question(bare):return None
        flags.append(('policy',bare))
    pol=[i for i,(k,_) in enumerate(flags) if k=='policy']
    if len(pol)!=1 or len(flags)<2:return None
    i=pol[0];empty=ReadPlan(tasks=())
    before=compile_reads('，'.join(p for _,p in flags[:i]),card,today) if i else empty
    after=compile_reads('，'.join(p for _,p in flags[i+1:]),card,today) if i+1<len(parts) else empty
    if before is None or after is None:return None
    return MixedRead(before=before,public_question=flags[i][1],after=after)

def assisted_candidate(question,card,today):
    from conversations.business_signals import build_menu
    return build_menu(question,card,today)

def run_reads(plan,course,alerts):
    from agent.core.request_control import check_cancelled
    from conversations.campus_read import local_business_read
    items=[];observations={}
    for task in plan.tasks:
        check_cancelled()
        guard=next((n for n in task.depends_on if plan.tasks[n-1].tool=="schedule"),None)
        previous=observations.get(guard)
        if task.when!="complete" and (previous is None or previous!=(task.when=="has_courses")):
            reason=("前一项未能确认有无课程，未执行这项查询。" if previous is None else "前一项目所需条件不成立，未执行这项查询。")
            items.append((task.tool,reason,"skipped"));continue
        a=task.arguments;ex={}
        text,status=local_business_read(task.tool,"",course,alerts,
            arguments=a.course.model_dump(exclude_none=True) if a.course is not None else None,
            period=a.period,time_band=a.time_band,alert_sources=a.sources,observed=ex)
        observations[task.id]=ex.get("has_courses")
        items.append((task.tool,text,status))
    return tuple(items)
