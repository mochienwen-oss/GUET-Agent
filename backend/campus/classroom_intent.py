"""Conservative, side-effect-free gate for the classroom query workflow."""
import re
import unicodedata


_ROOM = r"(?:空闲教室|空教室|空(?:闲)?的教室|教室空位|教室(?:是否空闲|有没有空闲))"
_DAY = r"[一二三四五六日天1-7]"
_WEEK = rf"(?:本|这|下|上)?(?:周|星期){_DAY}(?:(?:、|,|和|及|至|到)(?:(?:周|星期))?{_DAY})*+"
_DATE = rf"(?:前天|昨天|今天|今日|明天|后天|大后天|{_WEEK}|(?:本|上|下|这)(?:周|星期)|[0-9]{{4}}[-年][0-9]{{1,2}}[-月][0-9]{{1,2}}[日号]?|[0-9]{{1,2}}月[0-9]{{1,2}}[日号])"
_UNIT = r"(?:第)?[0-9一二三四五六七八九十]+(?:(?:、|,|和|到|至|-)(?:第)?[0-9一二三四五六七八九十]+)*节"
_AREA = r"(?:花江|尧山|金鸡岭|北海)校区"
_PART = rf"(?:{_DATE}|{_UNIT}|上午|中午|下午|晚上|全天|{_AREA}|[A-Za-z0-9一二三四五六七八九十]+(?:教学楼|号楼)|[A-Za-z]?[0-9]{{2,5}}(?:教室|室)|教室类型(?:为|是)?[:：]?(?:普通|电教室|语音室|机房|实验室|专业实验室|基础实验室|实验场所|其他)|(?:至少)?[0-9]{{1,5}}(?:人|座))"
# Only fixed lexical fragments here: no resolving dates, loading data or calling tools.
_FILTER = rf"(?:{_PART}|从|到|至|的|在|只查|仅查|,|、|[-~—])*"
_PREFIX = r"(?:你好[,。!]*|请问|请|麻烦|能否|可以|能不能|可不可以|我想|我需要|帮我|给我|替我|你可以|一下)*"
_ACTION = r"(?:查询|查看|查一下|查一查|查查|查找|找一下|找一找|找|查|看看|看一下|看下)"
_NEGATED = re.compile(r"(?:不必|不用|不要|不需要|别|取消|停止|没必要|先不).{0,12}(?:查询|查|找|看)")
_NON_TASK = re.compile(
    r"[「」『』“”\"'`]|(?:翻译|改写|润色|造句|举例|举个例|示例|例子|复述|复盘|词语|术语|含义|"
    r"什么意思|是什么|是什么意思|指什么|什么叫|怎么说|怎么读|如何实现|代码|正则|sql|"
    r"如果|假如|假设|假若|要是|打比方|他说|她说|有人说|之前查过|已经查过|我查过|昨天查了|曾经|"
    r"不是让你查|只是说|只是提|转述|刚才说|刚才问|之前问)", re.I
)
_DIRECT = re.compile(rf"{_PREFIX}{_ACTION}(?:一下)?{_FILTER}{_ROOM}{_FILTER}(?:吗|呢|吧)?")
_AVAILABLE = re.compile(
    rf"{_PREFIX}{_FILTER}(?:有(?:没有|哪些|哪间)?|是否有|哪(?:些|间)(?:是)?)"
    rf"{_ROOM}{_FILTER}(?:吗|呢|吧)?"
)
_SHORT = re.compile(rf"{_FILTER}{_ROOM}{_FILTER}")
_FOLLOW = re.compile(
    rf"(?:(?:那就|请|帮我|再)?(?:改成|改为|换成|换到|改到|只查|仅查|继续查){_FILTER}|"
    rf"{_FILTER}|不限(?:楼栋|教学楼|教室(?:号)?|教室类型|类型|节次|时段|星期|周几|座位数|人数|容量)|"
    rf"取消(?:楼栋|教学楼|教室(?:号)?)限制)(?:呢|吧)?"
)


def classify_classroom_intent(text: str, *, has_owned_pending: bool = False) -> str:
    """Return none, query, follow_up, or clarify without interpreting any date."""
    if not isinstance(text, str) or not 0 < len(text) <= 400:
        return "none"
    raw = unicodedata.normalize("NFKC", text).strip()
    if not raw or _NON_TASK.search(raw) or _NEGATED.search(raw) or any(c in raw for c in "\n\r"):
        return "none"
    if re.search(r"(?:怎么|如何|在哪里)(?:查询|查找|查|找)|(?:查询|查找|查)过|(?:我|他|她)(?:刚|已|已经)?查了", raw):
        return "none"
    clean = re.sub(r"\s+", "", raw).rstrip("。.!?！？；;")
    if not clean:
        return "none"
    has_room = bool(re.search(_ROOM, clean))
    if has_room:
        if _DIRECT.fullmatch(clean) or _AVAILABLE.fullmatch(clean):
            return "query"
        if _SHORT.fullmatch(clean) and re.search(_PART, clean):
            return "query"
        # A recognizable request opener with unsupported or ambiguous modifiers
        # should get a clarification, not an execution or unsolicited date parsing.
        if re.match(rf"{_PREFIX}{_ACTION}", clean) or re.match(rf"{_PREFIX}{_FILTER}(?:有|有没有|是否有)", clean):
            return "clarify"
        return "clarify" if re.fullmatch(_ROOM, clean) else "none"
    if has_owned_pending is True and _FOLLOW.fullmatch(clean) and re.search(_PART + r"|不限|取消", clean):
        return "follow_up"
    return "none"
