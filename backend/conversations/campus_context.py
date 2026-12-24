"""Local student-business context. Never an input to an external model."""
from hmac import compare_digest, digest
import re
from secrets import token_bytes

_KEY = token_bytes(32)
_KEY_NAME = "_campus_task_v1"
_DOMAINS = {
    "schedule": "schedule", "classroom": "classroom", "classroom_clarify": "classroom",
    "desktop_regulations": "policy", "knowledge": "policy", "campus_alerts": "alerts",
    "campus_email": "mail", "word": "document", "markdown": "document",
}
_LOCAL_ONLY = {
    "schedule": "当前聊天不能直接查个人课表，请打开侧边栏「课表」。",
    "classroom": "当前桌面聊天未启用空教室实时查询，本次没有查询教务系统。",
    "alerts": "请打开右上角铃铛查看校园通知和教学待办。这里没有替你读取或修改记录。",
    "mail": "当前聊天未发出邮件，请在校园助手的邮件功能中操作。",
    "document": "当前桌面聊天未生成或修改文件，请使用已开放的文件功能。",
}
_BUSINESS = re.compile(
    r"校园|桂电|教务|学生证|校园卡|图书馆|学校|学院|选课|学籍|办事|缴费|宿舍|校区|"
    r"报到|请假|奖学金|课程替换|保研|推免|补考|考试安排|成绩认定|学生手册|奖助学金"
)
_TUTORING = re.compile(
    r"(?:帮我|给我|请)?(?:做|解|讲)(?:这[道一]|一[道点]|几道)?(?:题|数学题|高数题)|"
    r"求(?:导数|极限|积分|这个方程的解)|解(?:这[个道])?(?:方程|不等式)|"
    r"帮我(?:写|做|完成)(?:这(?:份|次))?(?:作业|习题)"
)
_GREETING = re.compile(r"^(?:你好|您好|哈喽|hi|hello|你是谁|你能做什么|你能干什么)[\s。！!?？]*$", re.I)
_CHANGE_SUBJECT = re.compile(r"^(?:(?:先)?不(?:查|看|聊|管)(?:这个|这件事|了)?|换个话题|换一件事|切换到)")
_ABANDON_ONLY = re.compile(r"^(?:先)?(?:不查了|不看了|不聊了|算了|换个话题)[。！!?？\s]*$")
_SWITCH_PREFIX = re.compile(r"^.{1,24}?[，,；;]\s*")
_DATE_FOLLOWUP = re.compile(
    r"^(?:那(?:么)?|改(?:成|为)?|换(?:成|到)?|再查|看看|查)?\s*"
    r"(今天|明天|后天|大后天|昨天|(?:本|这|下|上)(?:周|星期)[一二三四五六日天]?|"
    r"\d{4}-\d{2}-\d{2})(?:呢|吧|的)?[。！!?？\s]*$"
)
_EDITION_FOLLOWUP = re.compile(r"^(?:那(?:么)?|改查|换成|查)?\s*(20[0-9]{2})\s*年?版(?:呢|吧)?[。！!?？\s]*$")
_POLICY_PRIVATE = re.compile(r"我的|本人|学号|成绩单|我.{0,6}(?:考了|得了|拿了|符合|够不够|能不能|可以|资格)|\d{2,3}\s*分")
_POLICY_QUESTION = re.compile(r"规定|制度|办法|标准|条件|流程|认定|手册|政策|补考|缓考|转专业|保研|推免")
PUBLIC_TASKS = "我是桂电校园助手，主要处理校规查询、课表、校园通知和教学待办等校务。你要办理哪项业务？"
UNSUPPORTED_TUTORING = "我只处理桂电校园业务，不提供解题或作业辅导。"
CLARIFY_SCOPE = "请说一下要查哪项校园业务，例如政策名称、课表日期，或通知和待办。"


def _scope(token, owner, conversation):
    if not token:
        return ""
    return digest(_KEY, f"{owner}:{conversation}:{token}".encode(), "sha256").hex()


def agent_record(token, owner, conversation, source_id, outcome, goals):
    """Persist verified goal records without inferring a second intent from the user text."""
    return {"scope": _scope(token, owner, conversation), "domain": "agent", "slots": {},
            "source": source_id, "status": outcome, "goals": list(goals.values())}


def card_record(intent, *, token, owner, conversation, source_id, outcome, question="", today=None, period=None, time_band=None, course_slots=None):
    """The only persisted data are bounded slots, status and source message ID."""
    if intent not in _DOMAINS or not token or type(source_id) is not int or source_id <= 0:
        return None
    domain = _DOMAINS[intent]
    slots = {}
    if domain == "schedule" and today is not None:
        from campus.course_parameters import course_arguments
        from campus.parameter_contract import InvalidParameters, NeedsUser
        try:
            parsed = course_arguments(question, today=today) if course_slots is None else course_slots
        except (InvalidParameters, NeedsUser, ValueError):
            parsed = {}
        slots.update({k: parsed[k] for k in ("start_date", "end_date") if k in parsed})
        if parsed.get("start_date"):
            if type(period) is int and 1 <= period <= 14:
                slots["period"] = period
            if time_band in {"morning", "noon", "afternoon", "evening"}:
                slots["time_band"] = time_band
    if domain == "policy":
        years = set(re.findall(r"(?<![0-9])(20[0-9]{2})\s*年?版", question))
        if len(years) == 1:
            slots["requested_edition"] = int(next(iter(years)))
    if today is not None:
        slots["anchored_day"] = today.isoformat()
    return {"scope": _scope(token, owner, conversation), "domain": domain, "source": source_id,
            "status": outcome, "slots": slots}


def active_card(answer_metadata, *, token, owner, conversation, source_id):
    """Caller has authenticated ownership and supplies only the immediate finished turn."""
    card = answer_metadata.get(_KEY_NAME) if isinstance(answer_metadata, dict) else None
    if not isinstance(card, dict) or not token or card.get("source") != source_id:
        return None
    seal = card.get("scope")
    if not isinstance(seal, str) or not compare_digest(seal, _scope(token, owner, conversation)):
        return None
    return card if (card.get('domain')=='agent' or card.get('domain') in _DOMAINS.values()) and isinstance(card.get('slots'),dict) else None


def add_record(answer, card):
    if isinstance(answer, dict) and card is not None:
        return {**answer, _KEY_NAME: card}
    return answer


def public_answer(answer):
    if not isinstance(answer, dict):
        return answer
    return {k: v for k, v in answer.items() if k not in {_KEY_NAME, "_classroom_task_id"}}


def query_after_switch(question):
    """Only separate an explicit topic-change prefix for local business classification."""
    if _CHANGE_SUBJECT.match(question):
        return _SWITCH_PREFIX.sub("", question, count=1)
    return question


def schedule_followup(card, question):
    match = _DATE_FOLLOWUP.fullmatch(question.strip())
    if not card or card["domain"] != "schedule" or not match:
        return None
    return "查询" + match[1] + "课表"


def policy_edition_followup(card, question):
    match = _EDITION_FOLLOWUP.fullmatch(question.strip())
    if not card or card["domain"] != "policy" or not match:
        return None
    return f"请补充要查的校规名称或事项，本次按你指定的 {match[1]} 年版查找，不用其他年份替代。"


def vague_business_followup(question, card):
    if not card:
        return False
    return bool(re.fullmatch(r"(?:那|然后|这个|那个|继续|刚才那个|换一个)(?:呢|吧|怎么办)?[。！？?!\s]*", question.strip()))


def is_tutoring(question):
    return bool(_TUTORING.search(question))


def desktop_reply(question, intent):
    """None permits current-message-only ordinary campus guidance, never history."""
    if _GREETING.fullmatch(question) or _ABANDON_ONLY.fullmatch(question):
        return PUBLIC_TASKS
    if is_tutoring(question):
        return UNSUPPORTED_TUTORING
    if intent in _DOMAINS:
        domain = _DOMAINS[intent]
        if domain in _LOCAL_ONLY:
            return _LOCAL_ONLY[domain]
        if domain == "policy":
            return "请说明要查的校规或政策；正式规定以校方公开原文为准。"
    if _POLICY_PRIVATE.search(question) or not _BUSINESS.search(question):
        return CLARIFY_SCOPE
    return None


def is_portal_read(question):
    """Bridge common bell wording without turning changes/sends into reads."""
    text = question.strip()
    if re.search(r"删除|取消|发送|修改|标.*已读|不要|不查|如何|怎么|能不能配置", text):
        return False
    return bool(re.fullmatch(r"(?:请|帮我|给我|我想|先|再|看一下|看下|查看|查一下|查下|查|看|看一看|看下我的|我的|最近|最新|今天|有|没有|是否|还有|没完成的|没做的|\s)*"
                             r"(?:校园信息|校园消息|教学代办|教学待办|校园通知)(?:和|与|及|、|\s|校园信息|校园消息|教学代办|教学待办|校园通知|有吗|呢|有哪些|。|！|？|!|\?)*", text))


def private_policy_mix(question):
    other_person_scores = re.search(r"(?:申请人|申请者|同学|室友|学生)[^，,。；;]{0,18}(?:分数|成绩|排名|学号)", question)
    return bool((_POLICY_PRIVATE.search(question) or other_person_scores) and _POLICY_QUESTION.search(question))


def is_ambiguous_campus(question):
    """Business ambiguity may ask for a field but never dispatch a capability."""
    return bool(re.fullmatch(r"(?:\u67e5|\u600e\u4e48\u67e5|\u5e2e\u6211\u67e5)?(?:\u5b66\u6821\u89c4\u5b9a|\u6821\u89c4|\u6821\u56ed\u4e1a\u52a1|\u6559\u52a1\u4e1a\u52a1|\u6821\u56ed\u670d\u52a1)[?\uff1f\u3002\s]*", question.strip()))
