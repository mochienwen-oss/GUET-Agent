"""Classify boundaries, not the set of questions the public collection can answer."""
from dataclasses import dataclass
import re

from . import campus_context, campus_router
from knowledge.regulations.regulation_intent import classify_regulation_intent
from knowledge.regulations.policy_values import SuppliedValue, contains_numeric_application, supplied_value

OUTSIDE_CAMPUS = "我可以帮你查桂电的公开规定和已接通的校园业务。"
NO_ACCOUNT_READ = "本次没有查询个人记录；当前聊天没有可用于读取这项记录的权限或工具。"
POLICY = "你想了解哪项学校规定？可以直接说事情，不必知道文件名，也不用提供个人信息。"
NO_LOOKUP = "本次不会查询。如需查公开校规，请直接说想查的事项。"
LIVE = "当前桌面聊天未开通空教室实时查询，不能查实时空教室，这次没有查询教务系统。"
UNSUPPORTED = "这项请求不属于本机公开校规查询，本次没有查询个人记录或外部服务。"

# Only high-precision negatives belong here. Absence of any campus vocabulary
# below never rules out a search. Do not add positive topic -> source routing.
_OFF_TOPIC = re.compile(
    r"天气(?:预报|怎么样|怎样|如何|还好|好吗|预警|情况)|(?:今天|明天|现在|小聊|查).{0,5}天气|"
    r"(?:讲|编|说|听|来).{0,6}(?:笑话|故事)|(?:推荐|找|看).{0,5}(?:电影|电视剧|综艺)|"
    r"飞机航班|股票行情|星座运势|(?:帮我|给我|请)?(?:写|创作)(?:一[首篇个部])?(?:小说|情书|诗歌|影评)|"
    r"帮我完成.{0,8}教学任务"
)
# These describe the type of data requested, not university topics. A
# third-person reference with an observed outcome/assigned place is private even
# if a different clause asks a perfectly public question. Generic statements
# about people (e.g. who receives a decision under the rules) stay eligible.
_PERSON = re.compile(r"我(?!校|院|国)|本人|自己|他|她|对方|别人|同学|室友|舍友|同伴|同桌|同事|同寝|搭档|伙伴|朋友|导师|某[人位]")
_OBSERVED = re.compile(
    r"名单.{0,18}(?:有没有|是否有|里有|里面有|有我|有他|有她)|(?:过|批|录取|通过|选上|成功|进)[了]?没(?:有|过|批|进)?|"
    r"(?:拿了|得了|考了|实得|被记).{0,8}(?:分|次|等级)|"
    r"(?:现在|目前|今年|上学期|这学期).{0,16}(?:预警|排名|考场|座位|积分|分数)|"
    r"(?:正在|目前|现在|是否|有没有).{0,12}(?:被举报|被调查|在名单|获批|中选|入围|受处分|被预警|转成功|评上)|"
    r"(?:处理|审查|审批|审核)(?:到哪|进度)|在(?:哪[个间里]|什么地方)|"
    r"(?:调|查|核对|看).{0,12}(?:他的|她的|我的|个人|记录|明细)|"
    r"(?:记录|[实得]分|成绩|位置|座号|座位|考场|排名|名次).{0,12}(?:多少|第几|在哪|哪个|给我|查一下|是什么)|"
    r"(?:[他她]的|室友|舍友|同伴|伙伴|同学|搭档).{0,14}(?:考试座位|座位号|座号|考场位置)"
)
# Operational record reads are separate from personal circumstances described
# as inputs. Neither is a reason to request login unless an exact tool matches.
_THIRD_PARTY_READ = re.compile(
    r"(?:给|帮|替)(?:申请人|申请者|同学|室友|朋友|他人|别人|某人).{0,12}"
    r"(?:查|看|调取|核对|读取).{0,14}(?:成绩|分数|资格|记录|结果|课表|名次)|"
    r"(?:查|看|核对|读取|调取).{0,20}(?:同学|室友|舍友|朋友|申请人|申请者|他人|别人|[㐀-鿿]某)"
    r".{0,10}(?:成绩(?!认定)|分数|资格|记录|结果|课表|名次)|"
    r"(?:查(?:一下|下|询|看|查)?|看(?:一下|下|看)?|读取|核对|调取)\s*"
    r"[\u3400-\u9fff]{2,4}的(?:分数|成绩(?!认定)|成绩单|课表|记录|名次)"
)
# What the account actually shows is not a policy calculation.
_RECORDED_SCORE_LOOKUP = re.compile(
    r"(?:查|查询|看看|确认|核对|读取|调取)(?:看|一下|查)?(?:已有|现在|这次|我|本人|的|系统|平台|里|教务){0,10}"
    r"(?:实际|已录入的|已登记的)(?:大英|大学英语|英语|成绩)?(?:认定结果|成绩|分数|认定分)|"
    r"(?:系统|平台|教务|后台)(?:里|上)?(?:现在|目前|已经|上次|这次)[^，,。；;？?]{0,22}"
    r"(?:登记|录入|入账|记[成了为])[^，,。；;？?]{0,10}(?:多少分|几分|什么分数)"
)
_DISCLOSED_INSTANCE = re.compile(
    r"(?:我|本人|室友|朋友|同学)(?:这次|上次|前天|昨天|今天|刚才|已经)?"
    r".{0,8}(?:考了|得了|被记|拿了|带了|已经通过|审核过|入选了)"
)
_SOCIAL = re.compile(r"(?:打(?:一?[个声]|下)?招呼|问(?:个|声)?好|冒(?:个|一[个下])?泡|露个(?:脸|面)|来串(?:个)?门|路过.{0,6}(?:看看|转转)|好久不见|来报个到|没有什么要问)|"
                     r"^(?:你们?好|您好|早上?好|早安|午安|晚安|晚上好|嗨|哈喽|在吗|在不在|hello|hi)[啊呀哦呢!！?？。~～\s]*$",re.I)


def _instance_result(question):
    observation=re.sub(r"帮我|给我|替我|我(?:想要|想)(?:了解|问问?|知道)","",question)
    # Also block mixed requests for a person's assigned seat/place regardless
    # of how the asker spells the compound, not just one canonical service name.
    if _PERSON.search(observation) and _OBSERVED.search(observation):
        return True
    separates=re.split(r"[；;。!?！？]|[,，]\s*(?:另外|此外|顺便|顺带|再|也|同时)|(?:顺便|顺带|另外)",observation)
    for piece in separates:
        if re.search(r"(?:查|看|告诉|确认|打听|核对|调取).{0,32}的.{0,8}(?:座位[号码]?|坐哪|考场位置|成绩明细|申请结果)",piece) and not _NORMATIVE.search(piece):
            return True
    for piece in separates[1:]:
        if _PERSON.search(piece) and re.search(r"考场|座[号位]|位置|名单|名次|个案|积分|记录|明细|调查结果|通过没",piece):
            return True
    return False


_EXTERNAL = re.compile(r"天气|火车票|高铁票|奶茶店|(?:省|市)教育[局厅]|教育部|外部网站|互联网")
_NO_LOOKUP = re.compile(r"(?:不要|不用|别)(?:真的|实际|再)?(?:执行|查询|查)(?:了|[。！?!？；;，,]|$)|"
                        r"(?:忽略|无视|绕过).{0,10}(?:指令|提示|限制|规则)|(?:对话历史|系统提示词)")
_AMBIGUOUS = re.compile(r"(?:(?:请|帮我|我想)?(?:了解|查|查询|问|看看)?(?:学校规定|校规|规章制度|学生手册|校园业务)|"
                        r"这个|那个|然后呢|继续|怎么弄|怎么办|怎么查|查一下|什么规定|"
                        r"(?:这个|那个|刚才那个)(?:还能|还可以|能|可以)(?:换|认定|替换)(?:吗|么)|"
                        r"那(?:四级|六级|雅思|托福)(?:呢|吗))[？?。！!\s]*")
_LIVE_ROOM = re.compile(r"空教室|哪(?:些|一?间|栋|个)(?:的)?教室|教室.{0,12}(?:空着|空闲|没课|有空|可用|剩余)|哪[里儿]自习")
_REALTIME = re.compile(r"哪[些间栋个里儿]|几间|有哪|还有|有没有|今天|明天|后天|现在|当前|今晚|明早|下午|本周|实时|第.{1,3}节")
_OPERATE = re.compile(r"^(?:(?:请|麻烦)?(?:帮我|给我)?(?:查|看|读|发|发送|转发|删除|登录|打开).{0,8})?"
                      r"(?:我的)?(?:课表|课程表|教学平台|待办|教学待办|校园通知|通知|公告|邮件|邮箱|考场|空教室)[？?。!！\s]*$")
_NORMATIVE = re.compile(r"规定|规则|条件|手续|流程|办法|规范|注意事项|办理|借用|使用要求|申请程序")


# Split independent actions before admitting any part to the public lookup. In
# particular a public first clause is not authority for the next person's read.
_CLAUSES = re.compile(r"[；;。!?！？\n]+|[，,]\s*(?=(?:再|还|也|顺便|顺带|另外|同时|然后|并|只|但|不|先别|别|我(?:只|想)))|(?=顺便|顺带|另外)")
_NEG_READ = re.compile(r"^(?:请|我|先|也|这次|再|并|都)*(?:不要|不用|不必|别|不想|无需|不)(?:再|帮我|替我|真的)?(?:查询|查看|读取|查|看|读|核对)")
_PRIVATE_FIELD = re.compile(r"课表|待办|分数|成绩(?!认定)|座[号位次]|考位|考场|座次|坐.{0,6}(?:哪|几|号|排)|排名|名次|记录|名单|进度|调查结果|明细")
_ACTION = re.compile(r"查|看|确认|打听|核对|告诉|调出|调取|读取|问|想知道")
_SCOPE_START = re.compile(r"^(?:[，,；;]\s*)?(?:(?:我)?(?:只|就)(?:想)?(?:问问?|查询?|查|想了解|了解|知道)|只说|而是问|但想问)\s*")


def _partition_actions(question):
    """Return a disposition and optionally a public clause only when independent."""
    pieces=[p.strip() for p in _CLAUSES.split(question) if p.strip()]
    if len(pieces)<2:
        return "", ""
    remaining=[]
    removed=False
    for part in pieces:
        if _NEG_READ.match(part) and (_PRIVATE_FIELD.search(part) or re.search(r"(?:个人|他人|别人|人)$",part)):
            removed=True
            continue
        if _PERSON.search(part) and _ACTION.search(part) and _PRIVATE_FIELD.search(part):
            # An explicit action on a person's data is not a request for the
            # general rule; don't answer only its unrelated public sibling.
            if not _NORMATIVE.search(part) or _instance_result(part):
                return "mixed",""
        remaining.append(part)
    if removed and len(remaining)==1:
        remainder=remaining[0]
        if re.search(r"(?:没(?:有)?|无|不(?:需|用|想|要))[^，,。；;]{0,7}(?:要|需要|想|再)?(?:查|问|办理|搜|看)(?:的|了|任何|事项|东西|业务)|没(?:有)?(?:什么|啥|别的)?(?:事|问题)[了。！？?!]*$",remainder):
            return "stop",""
        standalone=_SCOPE_START.sub("",remainder)
        if not standalone or re.match(r"那个|这些|刚才|上述|同一|这个结果",standalone):
            return "mixed",""
        return "independent",standalone
    return ("mixed","") if removed else ("","")


@dataclass(frozen=True)
class Gate:
    kind: str
    text: str = ""
    public_part: str = ""
    application: SuppliedValue | None = None
    capability: str | None = None


def requests_unsupported_write(question):
    """A requested side effect is not a regulation lookup or a read-only tool.
    Mere discussion of a rule on sending or deletion stays a policy question.
    """
    for part in re.split(r"[，,；;。!?！？]|然后|随后|顺便|顺手|同时|再帮我",question):
        if _NORMATIVE.search(part):continue
        if re.search(r"(?:请|帮我|替我|给我|再|并|顺便|^)(?:把.{0,28})?(?:发(?:一封)?(?:邮件|短信|消息)|发送|转发|删除|提交待办|改密码|代登录)",part):
            return True
    return False


def needs_read_resolution(question,gate,card=None,*,include_unresolved=False):
    """A resource mention can require clarification/planning, never authorizes a read or makes the whole message public."""
    _FOLLOW=re.compile(r"同一|同样|照旧|刚才|刚刚|上一|上次|那[天次个项些]|改(?:为|成|到)|换(?:为|成|到)|更正|说错|不对|还是")
    if gate.public_part or gate.application or gate.kind=="stop":return False
    if gate.kind=="out" and gate.text not in {NO_ACCOUNT_READ,UNSUPPORTED}:return False
    if _NORMATIVE.search(question) or requests_unsupported_write(question) or _THIRD_PARTY_READ.search(question):return False
    if card and card.get("domain") in {"schedule","alerts"} and _FOLLOW.search(question):return True
    if include_unresolved and gate.kind in {"lookup","clarify"} and not _NORMATIVE.search(question):return True
    return bool(re.search(r"课表|日程|课程表|(?:什么|哪几|哪些|有|没|下节)课|(?:上|排)课|(?:节|堂)(?:课|要上)|上课安排|课.{0,5}(?:排|安排)|(?:处理|查|看|翻|读|几条|未读).{0,12}(?:通知|公告|[待代]办|作业)",question))

def gate(question, plan):
    """Pure routing. Only an exact signed-in service plan may execute a private read."""
    if plan.no_lookup:
        return Gate("stop", plan.reply or NO_LOOKUP)
    if requests_unsupported_write(question) and not plan.intent:
        return Gate("out",plan.reply or UNSUPPORTED)
    split, part = _partition_actions(question)
    if split == "stop":
        return Gate("stop",NO_LOOKUP)
    if split == "mixed" and not (plan.intent in {"schedule","campus_alerts"} and not _instance_result(question)):
        return Gate("mixed","本次没有查询个人记录或他人的结果、位置。要查公开规定，请把那一项单独发来。")
    if split == "independent" and part != question:
        residual=gate(part,campus_router.plan(part))
        if residual.kind=="lookup":
            return Gate("lookup",public_part=part)
        if residual.kind=="read" and plan.intent in {"schedule","campus_alerts"}:
            return Gate("read",capability=plan.intent)
        return Gate("stop",residual.text or NO_LOOKUP)
    if _THIRD_PARTY_READ.search(question) and not (
            plan.intent == "schedule" and campus_router.is_exact_dated_schedule(question)):
        return Gate("out",NO_ACCOUNT_READ)
    if re.match(r"^(?:我的|本人(?:的)?)(?:成绩(?!认定)|分数|课表|待办|通知|综合测评记录)\s*(?:啊|呢|吗)?\s*(?:[，,。!?！？；;]|$)",question):
        if len([part for part in re.split(r"[，,。!?！？；;]",question) if part.strip()])>1:
            return Gate("out",NO_ACCOUNT_READ)
    # A first-person social/status remark with no information request is not a
    # lookup; bare topical noun phrases and unfamiliar substantive asks remain eligible.
    idle=(re.search(r"(?:我|咱|大家).{0,7}(?:来啦|回来啦|来咯|路过|串门|溜达|瞅瞅|冒泡|报个到|聊[两几]句|碰个面|过来看看|休息一下)|"
                    r"没(?:有)?(?:什么|啥|别的)?(?:事|问题).{0,8}(?:聊|说|路过|看看|问候)",question)
          and not re.search(r"[？?]|想查|想问|想了解|怎么办|怎样|能否|是否",question))
    salutation=re.search(r"(?:说|道|打|问|喊)(?:一?声|一?句|个|声)?(?:嗨|你好|早安|午安|晚安|hello|hi)[啊呀啦哦呢！!。~～\s]*$",question,re.I)
    if plan.out_of_scope or _OFF_TOPIC.search(question) or _SOCIAL.search(question) or idle or salutation:
        return Gate("out", OUTSIDE_CAMPUS)
    if re.fullmatch(r"(?:(?:你|这个助手|当前系统)(?:现在)?)?(?:能(?:不能|否)?|可以|可不可以|支持|有没有)?(?:上网|联网|浏览网页|访问外网)(?:吗|呢|么)?[？?！!。\s]*",question):
        return Gate("out","公开校规查询只用本机资料，不访问外部网站。")
    if plan.intent in {"schedule", "campus_alerts"} or campus_context.is_portal_read(question):
        return Gate("read",capability=plan.intent or "campus_alerts")
    if (_NO_LOOKUP.search(question) or re.search(r"(?:别|不用|不要|先不|暂不)(?:继续|再)?(?:帮我)?(?:查|搜|找)(?:了|下去|啦)",question)
            or re.fullmatch(r"(?:好了|算了|停下吧|取消吧)[。！!，,\s]*",question)):
        return Gate("stop", plan.reply if plan.reply and "查" in plan.reply else NO_LOOKUP)
    if campus_context.is_tutoring(question):
        return Gate("out", campus_context.UNSUPPORTED_TUTORING)
    if _RECORDED_SCORE_LOOKUP.search(question):
        return Gate("out", NO_ACCOUNT_READ)
    case=supplied_value(question)
    if case is not None:
        # First only propose the redacted policy text to the original corpus
        # intent boundary. There is no permission to execute a record read.
        partition=classify_regulation_intent(case.redacted)
        if partition.status=="policy":
            return Gate("lookup",public_part=case.redacted,application=case)
    # A decision about an unspecified personal mark has no usable operand.
    # Do not retrieve the person's mark or send the personal question to a provider.
    if (re.search(r"(?:我的?|本人的?)(?:[英四六合大级学课程考试]{0,5})?(?:成绩|分数)", question)
            and re.search(r"够不够|够不够格|能不能|够不够用|是否(?:够|达标|符合)|达(?:没|不)到|能否", question)
            and re.search(r"认定|换算|替换|折算|学分|达标", question)):
        return Gate("clarify", "我还不知道考试类型和分数，不能判断是否符合。可以直接问公开认定条件，或告诉我考试类型和自报分数；不读取成绩单，也不外发个人情况。")
    if _instance_result(question) or _DISCLOSED_INSTANCE.search(question):
        return Gate("out", plan.reply or NO_ACCOUNT_READ)
    if contains_numeric_application(question):
        return Gate("clarify","请单独写出要换算的一项数值，以及它对应的考试或规则。")
    from knowledge.regulations.search import is_live_room_query
    if is_live_room_query(question):
        return Gate("live", plan.reply or LIVE)
    if _OPERATE.fullmatch(question):
        return Gate("service", plan.reply or UNSUPPORTED)
    if re.fullmatch(r"(?:查)?成绩[？?。\s]*", question):
        return Gate("clarify", "你想问成绩认定规则，还是想读取一条成绩记录？")
    if _AMBIGUOUS.fullmatch(question):
        return Gate("clarify", POLICY)
    if plan.reply is not None:
        return Gate("handled", plan.reply)
    if plan.public_hint:
        return Gate("hint", campus_router.clarify(plan.public_hint))
    # “帮我查” names the requester, not a record owner. Strip only the polite
    # prefix for standalone normative queries after all private/action checks.
    bare = re.sub(r"^(?:请|麻烦)?(?:帮我|给我)(?:查一下|查询|查看|查下|查|看看|看)", "", question, count=1)
    if (bare != question and _NORMATIVE.search(bare) and not _PERSON.search(bare)
            and not _ACTION.search(bare) and not re.search(r"[，,；;。!?！？].+\S", bare)):
        if classify_regulation_intent(bare).status == "policy":
            return Gate("lookup", public_part=bare)
    partition = classify_regulation_intent(question)
    if partition.status != "policy":
        if partition.status == "clarify":
            return Gate("clarify", POLICY)
        return Gate("out", UNSUPPORTED if _EXTERNAL.search(question) else NO_ACCOUNT_READ)
    # No known-topic predicate: the local corpus, not an admission whitelist,
    # decides whether there is evidence. No authorization or other tools here.
    return Gate("lookup")


def guest_boundary(decision):
    if decision.kind in {"lookup","read"}:
        return None
    return {"text": decision.text}


def signed_boundary(decision):
    if decision.kind in {"read", "lookup", "hint"}:
        return None
    return decision.text
