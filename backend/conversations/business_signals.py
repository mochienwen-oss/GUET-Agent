"""Bounded planner input. The provider sees an inventory and speech cues, not a pre-made plan."""
from dataclasses import dataclass
import re
from conversations.business_plan import ReadPlan, ReadTask, _ref, _COURSE_COND
from campus.parameter_contract import InvalidParameters, NeedsUser

_SPLIT = re.compile(r"([，,；;。！？!?]+|紧接着|接下来|随后|然后|接着|同时|另外|顺手|还有|以及|并且|(?=再(?:看|查|翻|瞄|读|过|帮)))")
_PRE = re.compile(r"^(?:(?:再|先|也|只|就|才|请把|我只想|我想|劳烦|烦请|麻烦|请|帮忙|帮我把|帮我|把|给我|替我|顺便))*")
_VERB = re.compile(r"^(?:瞧一瞧|看一眼|瞄一眼|瞅一眼|瞧瞧|瞅瞅|翻一翻|翻翻|过一下|过一遍|梳理一下|核对一下|浏览一下|过目一下|看看|查看|查询|查一下|列出|查|看|读)?")
_POST = re.compile(r"(?:过一遍|过一下|瞧一瞧|瞧瞧|瞄一眼|看一眼|列出来|梳理一下)$")
_NEG = re.compile(r"^(?:暂时)?(?:跳过|略过|不要|不用|别|不必|不需要)(?:再)?")
_THEN = {'随后','然后','接着','紧接着','接下来','再'}
_INDEPENDENT = {'同时','并且','还有','以及','另外','顺手'}

@dataclass(frozen=True)
class Mention:
    ref:int
    tool:str
    bound:object
    speech:str
    join:str
    prior:int|None
    condition:int|None

@dataclass(frozen=True)
class Menu:
    mentions:tuple

    def payload(self):
        return {'inventory':[{'argument_ref':r.ref,'tool':r.tool,'scope_complete':True,
                              'sources':list(r.bound.sources)} for r in self.mentions],
                'utterance':[{'join':r.join,'speech':r.speech,'ref':r.ref} for r in self.mentions]}

    def bind(self,output):
        if not output or output.choice!='use_read_plan':return None
        mentions={r.ref:r for r in self.mentions}
        allowed={r.ref for r in self.mentions if r.speech!='exclude'}
        chosen=[s.argument_ref for s in output.tasks]
        if not chosen or set(chosen)!=allowed or len(chosen)!=len(allowed):return None
        positions={ref:i+1 for i,ref in enumerate(chosen)}
        tasks=[]
        try:
            for n,s in enumerate(output.tasks,1):
                r=mentions[s.argument_ref]
                if s.id!=n or s.tool!=r.tool:return None
                cue=mentions[r.condition].speech if r.condition is not None else 'request'
                when={'if_has_courses':'has_courses','if_no_courses':'no_courses'}.get(cue,'complete')
                required={positions[v] for v in (r.prior,r.condition) if v is not None}
                if s.when!=when or set(s.depends_on)!=required or len(s.depends_on)!=len(required):return None
                tasks.append(ReadTask(id=s.id,tool=s.tool,arguments=r.bound,depends_on=tuple(s.depends_on),when=s.when))
            return ReadPlan(tasks=tuple(tasks))
        except ValueError:return None

def build_menu(question,card,today):
    if not isinstance(question,str) or today is None or not 1<=len(question)<=400:return None
    mentions=[];last=None;guard=None;join='start';identities=set()
    try:
        for part in _SPLIT.split(question.strip()):
            p=part.strip()
            if not p:continue
            if _SPLIT.fullmatch(p):
                if p in _THEN:join='then'
                elif p in _INDEPENDENT:join='independent'
                continue
            if p.startswith('再') and mentions:join='then'
            bare=_PRE.sub('',p);clause=re.fullmatch(r'(?:如果|若是|要是|假如|若)(.+?)(?:的话)?',bare)
            cue='request'
            if clause:
                rule=_COURSE_COND.fullmatch(clause[1])
                if not rule or guard is not None:return None
                target=rule[1]+'的课表';cue='if_no_courses' if rule[2] else 'if_has_courses'
            else:
                neg=_NEG.match(bare)
                if neg:bare=bare[neg.end():];cue='exclude'
                target=_POST.sub('',_VERB.sub('',_PRE.sub('',bare))).strip()
            obj=_ref(target,card,today)
            if not obj or len(mentions)>=8:
                # An unfinished compound request must not fall through to public lookup.
                return Menu(()) if mentions else None
            tool,args=obj;key=(tool,args.model_dump_json())
            if key in identities:return None
            identities.add(key);ref=len(mentions)+1
            prior=last if join=='then' and cue!='exclude' else None
            mentions.append(Mention(ref,tool,args,cue,join,prior,guard if cue=='request' else None))
            if cue.startswith('if_'):guard=ref;last=ref
            elif cue=='request':guard=None;last=ref
            join='and'
    except (ValueError,KeyError,InvalidParameters,NeedsUser):return None
    if guard is not None or not any(r.speech=='request' for r in mentions):return None
    return Menu(tuple(mentions))
