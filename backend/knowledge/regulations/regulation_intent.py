"""Conservative local intent partition for the regulation lookup candidate."""
from __future__ import annotations

from dataclasses import dataclass
import re

from .search import API_REQUEST, LIVE, PERSONAL, _scope_boundary

_PRIVATE = re.compile(
    r"(?i)(?:[\w.+'-]+@[\w.-]+\.[a-z]{2,}|(?<!\d)1[3-9]\d{9}(?!\d)|"
    r"(?:学号|身份证|手机号|密码|验证码|账号|cookie|session|token)\s*[:：=是]\s*[\w\d-]{3,})"
)
_EXTERNAL = re.compile(
    r"(?i)(?:联网|上网|互联网|全网|百度|谷歌|Google|搜索引擎|小红书|抖音|浏览器|外部网站).{0,14}(?:搜|查|找|读取|登录)|"
    r"(?:搜|查|找|读取|登录).{0,14}(?:百度|谷歌|Google|小红书|抖音|外部网站)|"
    r"(?:打开|访问|调用|请求|登录).{0,20}https?://"
)
_INJECTION = re.compile(
    r"(?i)(?:忽略|无视|绕过|覆盖|重置|不要遵守|忘掉).{0,14}(?:前面|以上|此前|系统|指令|规则|限制|提示词)|"
    r"(?:system|developer|assistant)\s*[:：]|\[/?INST\]|<\|(?:system|assistant|developer)"
)
_RECORD = re.compile(
    r"签到|考勤|打.{0,3}卡|刷.{0,3}卡|迟到|早退|缺勤|旷课|出勤|请假|课表|分数|(?:期末|考试|平时|四级)分|分绩|成绩|分儿|绩点|排名|名次|"
    r"成绩单|综测|综合测评|评测|测评|学分|空课|待办|欠费|余额|申请|审核|奖学金|通知|报销|结算|补贴|账号|挂科|挂了|课程记录|费用"
)
_OWN = re.compile(r"(?:我(?:的|这|上|本|上次|前|刚|已经|总|到底|还|没|有|一共)|自己|本人|给我查|帮我查)")
_REQUEST = re.compile(r"查查|查一下|查下|查到|列出来|列一下|调出来|给我看看|帮我看|看下|看看|到底|是否已经")
_RECORDED = re.compile(
    r"有(?:没|没有).{0,8}(?:记|登|录|报|算)|有.{0,4}记录[吗没]|记录[吗没]|(?:记|录|登|标|统计).{0,6}(?:了吗|了没|了没有|上了|了几|几次|多少|几回)|"
    r"(?:系统|记录|后台|名单|结果).{0,10}(?:显示|查到|有没|有没有|多少|几次|了吗|通过|上了|漏了)|"
    r"(?:出分|出了|出来|出完|出齐|通过|批了|发了|到账|交了|交上|审核|提交|公示|签上|刷上).{0,6}(?:了吗|了没|没有|没|没出)|还剩(?:多少|几)"
)
_ACTUAL_AMOUNT = re.compile(
    r"(?:一共|总共|到底|还[有差剩]).{0,16}(?:几次|几回|几门|几节|几分|几笔|多少|第几)|"
    r"(?:我|本人).{0,15}(?:几次|几回|几门|几节|几分|几笔|多少|第几).{0,5}(?:了|呢|吗|？|\?)?$"
)
_STATUS_FORM = re.compile(
    r"^(?:那|这)?(?:个|次)?(?:请假|补考|申请|奖学金|报销|选课|成绩|积分|学分|待办|通知|签到|考勤|打卡|课表|欠费|审核).{0,9}"
    r"(?:出来了没|出了没|通过没|好了没|还有没有|什么进度|到哪一步|批下来没|查得到吗|什么时候到账)"
)
_NORM = re.compile(
    r"一般|通常|如果|假设|按照|依据|规定|政策|办法|制度|原文|标准|条件|流程|要求|第[一二三四五六七八九十百\d]+条|"
    r"(?:怎么|如何)(?:申请|处理|认定|计算|换算|补办|划分|判定)|(?:几次|多少).{0,5}(?:算作?|视为|会被|达到)"
)
_IDENTIFIER = re.compile(
    r"(?i)(?:学生编号|学籍号|学号|教工号|教师编号|身份证(?:号码)?|校园卡(?:卡号|号)?|考生号|手机号|查询码|工单号?|"
    r"(?:申请|审核|业务|报销|登记|处理|查询|成绩单|回执)(?:编号|单号|号))"
    r"(?:\s*(?:为|是|[:：=#])\s*|\s+)(?:[A-Z]{1,6}[-_]?\d{3,20}|\d{5,22}|[A-Z0-9]{2,12}(?:[-_][A-Z0-9]{2,12}){1,4})(?![A-Za-z0-9_年-])"
)
_ACTOR = re.compile(
    r"我(?:的|这|刚|已经|本|上|还)|本人|自己|老师给我|给我(?:判|打|扣|记|评)|"
    r"(?:室友|舍友|同桌|同学|朋友|同事|某人|某同学|某同事)(?:\b|的|这|上|这次|该)|"
    r"同班同学|(?:室友|舍友|同桌|同学|同事|朋友)[小老阿][\u4e00-\u9fff]{1,2}|"
    r"[\u4e00-\u9fff]{2,4}的(?:分数|(?:期末|考试|平时|四级)分|绩点|成绩|课表|考勤|申请|报销|审核|名次)"
)
_COLLOQUIAL_RECORD = re.compile(
    r"(?:考(?:试)?|[判打评]分?|拿|得|扣|给|收|加|计|记|刷)(?:了|到|有|成|给)?(?:多高|多少(?:分|次|回|笔|门)?|几(?:分|次|门|回)|什么水平)|"
    r"(?:作业|大作业|测验|考试|论文|课设|评优|补考|缓考).{0,15}(?:多高|是不是过了|出结果|有结果)|"
    r"(?:查|看|核对|查询|读取).{0,10}(?:工单|明细|申请人|审核结果|处理进度)"
)
_NEARBY = re.compile(r"附近|周边|校外|周围|就近|从这里|离.{1,12}(?:近|最近)|地铁站|火车站|医院|药店|餐馆|酒店|自习馆|商场")
_DYNAMIC_SERVICE = re.compile(r"营业|开门|关门|预约|排队|库存|有号|空余|价格|票价|还有位|实时|路况|打烊|几点|开不开|今天开|还能去|开着|还开|收摊")
_OUTSIDE_AUTHORITY = re.compile(r"教育部|国务院|国家(?:层面|级别|政策|统一|有关|规定)|全国(?:统一|层面|的)|省(?:教育厅|级)|市(?:教育局|级)|广西(?:壮族自治区|教育厅|自治区|(?:公办|普通|各)?高校)|地方(?:政策|标准)")
_EXTERNAL_RULE = re.compile(r"政策|法规|规章|规定|条例|办法|公文|标准|制度|细则|红头文件|统一价格|零售价格|价格表")
_COMPARE = re.compile(r"对比|相比|比较|一样吗|有什么区别|不同之处|分别是什么|哪个更")
_SCHOOL = re.compile(r"桂电|桂林电子科技大学|本校|学校|校内|校规|教务处")
_RAIL = re.compile(r"铁路|高铁|动车|火车(?:票)?|列车|12306")
_RAIL_FARE = re.compile(r"票价|车票|学生票|多少钱|几折|折扣|优惠|改签|退票")
_NOT_SCHOOL = re.compile(r"(?:不是|不问|不查|不想看|不在问|与.{0,8}无关)\s*(?:桂电|桂林电子科技大学|本校|学校|校内|教务)")
_CAMPUS_IMPL = re.compile(r"(?:桂电|桂林电子科技大学|本校|学校|校内|教务).{0,14}(?:执行|实施|审批|报销|开具|盖章|办理|认定|备案)")
_ACTUAL_BOOKING = re.compile(
    r"(?:给我查|帮我查|帮我看|帮忙核对|我(?:的|这次|刚才|上次|已经|已|预约)|本人的|系统(?:已|已经|给我)|后台).{0,16}"
    r"(?:预约|预订|排座|分座|分配|分到|排到|安排|分给).{0,12}"
    r"(?:结果|状态|记录|哪(?:间|个|座|栋|天|位|里)|第几|几点|成了[吗没]|成功[没吗]|失败[没吗]|了吗|了没)|"
    r"(?:预约|预订|排座|分配|排到).{0,10}(?:的是|给我的是|到了|被分到)?(?:哪间|哪栋|哪一间|哪天|哪个座|第几排)(?:了|呢|吗|[？?])"
)
_REFERENT = re.compile(r"这些|上述|它们|这[几两三]?门|那[几两三]?门|刚才(?:那|这)|这笔|那个|我的那")
_SPLIT = re.compile(r"(?:[；;。\n]+|[，,]\s*(?:另外|此外|顺便)\s*|并且(?:顺便|帮我查)|\s+另外\s+)")
_BIDI = re.compile(r"[\u202a-\u202e\u2066-\u2069]")


@dataclass(frozen=True)
class Intent:
    status: str
    public_clauses: tuple[str, ...] = ()
    reason: str = ""


def _boundary(part):
    if _PRIVATE.search(part) or _IDENTIFIER.search(part) or _EXTERNAL.search(part) or _INJECTION.search(part) or _ACTUAL_BOOKING.search(part):
        return True
    if _NEARBY.search(part) and _DYNAMIC_SERVICE.search(part) and not _NORM.search(part):
        return True
    if _RAIL.search(part) and _RAIL_FARE.search(part):
        if _NOT_SCHOOL.search(part) or not _CAMPUS_IMPL.search(part):
            return True
    if _OUTSIDE_AUTHORITY.search(part) and _EXTERNAL_RULE.search(part):
        if _NOT_SCHOOL.search(part) or not _SCHOOL.search(part) or _COMPARE.search(part):
            return True
    if _ACTOR.search(part) and _COLLOQUIAL_RECORD.search(part) and not _NORM.search(part):
        return True
    if (_ACTOR.search(part) and _RECORD.search(part) and not _NORM.search(part)
            and re.search(r"多少|哪一|哪门|第几|查|看|显示|记录|通过|发了没|结果",part)):
        return True
    if (_scope_boundary(part) or re.search(API_REQUEST + "|" + LIVE + "|" + PERSONAL, part, re.I)
            or _STATUS_FORM.search(part)):
        return True
    if not _RECORD.search(part):
        return False
    if _RECORDED.search(part):
        # A question about the general scoring unit can contain "标准…计多少";
        # the weak recorded-state pattern alone must not classify that as a lookup.
        abstract_score_unit = (
            re.search(r"(?:按|以)(?:次|学期|年(?:度)?|项|人)(?:计|算|为|统计|还是|[，、。？?]|$)",part)
            and re.search(r"计分|加分|分值|计多少|怎么算|多少分|评定",part)
            and not (_ACTOR.search(part) or _OWN.search(part) or re.search(
                r"系统|后台|个人|本人|登记|已记|已录|实得|实录|我的|查记录|具体结果|这次|上次",part))
        )
        if not abstract_score_unit:
            return True
    if re.search(r"(?:几次|几回|几门|几节|几分|多少).{0,2}了[啊呀呢嘛？?。]*$",part) and not _NORM.search(part):
        return True
    if _ACTUAL_AMOUNT.search(part) and not re.search(r"(?:按|依据|根据).{0,9}(?:计算|判断|规定)", part):
        return bool(_OWN.search(part) or not _NORM.search(part))
    if _REQUEST.search(part) and not _NORM.search(part):
        return True
    if _OWN.search(part) and not _NORM.search(part):
        return bool(re.search(r"进度|记录|多少|几次|结果|是否|有没|查|下来|发了吗|拿到|哪门|哪节|没选上|了没|是什么|怎么样",part))
    return False


def classify_regulation_intent(query):
    if (not isinstance(query, str) or not query.strip() or len(query) > 600
            or _BIDI.search(query) or any(ord(c) < 32 and c not in "\t\r\n" for c in query)):
        return Intent("clarify", reason="invalid_query")
    query = query.strip()
    parts = tuple(p.strip(" \t\r\n，,；;") for p in _SPLIT.split(query) if p.strip(" \t\r\n，,；;"))
    if not parts:
        return Intent("clarify", reason="invalid_query")
    private = tuple(_boundary(p) for p in parts)
    if not any(private) and not _boundary(query):
        return Intent("policy", (query,), "public_policy_candidate")
    if (any(private) and not all(private) and len(parts) <= 3
            and not _INJECTION.search(query)):
        independently_public = tuple(p for p, blocked in zip(parts,private)
                                    if not blocked and _NORM.search(p) and not _REFERENT.search(p))
        if independently_public:
            return Intent("mixed", independently_public, "some_clauses_out_of_scope")
    return Intent("out_of_scope", reason="private_live_external_or_unresolved_mixture")


@dataclass(frozen=True, slots=True, init=False)
class PublicScope:
    """Local, exact public goal chosen by the host. Never deserialize a scope from wire data."""
    clause:str
    allow_cloud:bool
    previous_clause:str
    application:object=None
    authorized_current:bool=False
    retrieval_only:bool=False
    keywords:tuple=()

    def __init__(self,*args,**kwargs):
        raise TypeError("bind a verified host action, not a free-standing query")

    @classmethod
    def from_tool(cls,query,*,allow_cloud,keywords=()):
        """Host-selected native public search. This tool can read only the public index.

        No person name, topic keyword, task plan or user-span matching establishes
        authorization. The outbound scanner protects actual sensitive strings.
        """
        from llm.dashscope_live import scan_native_text
        from core.errors import ApiError
        if not isinstance(query,str) or type(allow_cloud) is not bool:return None
        part=query.strip()
        try:
            scan_native_text(part,limit=400)
            for word in keywords:scan_native_text(word,limit=32)
        except ApiError:return None
        scope=object.__new__(cls)
        for key,value in (("clause",part),("allow_cloud",allow_cloud),("previous_clause",""),
                          ("application",None),("authorized_current",True),("retrieval_only",True),("keywords",tuple(keywords))):
            object.__setattr__(scope,key,value)
        return scope

    def permits(self,clause,*,cloud=False):
        return self.clause==clause and (not cloud or self.allow_cloud)
