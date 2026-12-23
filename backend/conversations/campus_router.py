"""Local routing decisions for campus chat; no provider IO or authorizations."""
from dataclasses import dataclass
from datetime import date as calendar_date
import re
from secrets import choice

@dataclass(frozen=True)
class Plan:
    intent: str | None = None
    question: str = ""
    period: int | None = None
    time_band: str | None = None
    reply: str | None = None
    public_hint: str | None = None
    out_of_scope: bool = False
    stored_day: str | None = None
    alert_sources: tuple[str, ...] | None = None
    clarification_intent: str | None = None
    no_lookup: bool = False

_HINTS = {
    "exam_guidance": ("四六级", "四级", "六级", "英语等级考试"),
    "library_guidance": ("图书馆",),
    "campus_card_guidance": ("校园卡",),
    "academic_policy": ("学籍", "转专业", "奖学金"),
    "campus_service": ("校园服务",),
}
_CLARIFY = {
    "exam_guidance": "四六级你想了解哪一项：报名条件、报名时间，还是学校的成绩认定规定？",
    "library_guidance": "你想了解图书馆哪一项：开放时间、借阅，还是入馆规定？",
    "campus_card_guidance": "你想了解校园卡哪一项：办理、充值，还是挂失补办？",
    "academic_policy": "请告诉我要查的学校规定名称或具体条款。",
    "campus_service": "你想了解哪项校园服务？请告诉我具体业务名称。",
}
_PUBLIC_GUIDANCE = {
    "exam_guidance": "四六级：报名时间和条件请以学校当批次的教务通知为准。你想查报名还是成绩认定？",
    "library_guidance": "图书馆：开放时间看图书馆官网的开放时间或最新公告。有多个馆区时，请先确认校区。",
    "campus_card_guidance": "校园卡：办理、充值和挂失请在学校官方校园卡服务里确认。你想查哪一项？",
    "academic_policy": "校规需以学校公开的原文为准。请提供规定名称或关心的条款。",
    "campus_service": "请提供具体的校园服务名称，我可以帮你区分办理入口或需要查阅的公开规定。",
}
_DIRECT_GUIDANCE = {
    key: _PUBLIC_GUIDANCE["library_guidance"] for key in (
        "图书馆开放时间一般怎么确认",
        "怎么确认图书馆开放时间",
    )
}
_PAIR = {("校内" + noun + tail) if prefix else noun + tail: kind
         for kind, nouns in _HINTS.items() for noun in nouns
         for tail in ("使用指引", "服务指引", "业务咨询", "办理指南", "相关业务")
         for prefix in (True, False)}
_BARE = {noun: kind for kind, nouns in _HINTS.items() for noun in nouns}
_CANCEL = re.compile(r"^(?:我|请)?(?:先)?(?:别|不要|不用|不必|不再|先不|不想|不)(?:帮我)?(?:再)?(?:查|看|查询|查看|读|同步|刷新)")
_EXPLICIT_READ = re.compile(r"^(?:请|麻烦)?(?:帮我)?(?:查(?:看|询|一下)?|看(?:看|一下)?|读取|列出|显示|给我看看)")
_ALERT = re.compile(r"[待代]办|通知|公告")
_ALERT_OBJECT = r"(?:(?:我的|教学平台的?|教学|教务|校园|课程|学习平台的?)(?:通知|公告|[待代]办)|[待代]办|通知|公告|校园消息|校园信息)"
_ALERT_REQUEST = re.compile(rf"(?:(?:那(?:么)?)?(?:请|麻烦)?(?:帮我|给我)?(?:查(?:查|询|看|一下)?|看(?:看|一下)?|读取|列(?:出|一下)|显示|给我看看))?(?:一下)?(?:最新的?|未读(?:的)?|新的)?{_ALERT_OBJECT}(?:清单)?(?:和{_ALERT_OBJECT})?[呢吗？?！!。\s]*")
_SMALLTALK = re.compile(r"^(?:(?:你好|您好|嗨|哈喽|hi|hello)[！!，,\s]*$|(?:帮我|给我|给我们|能不能)?(?:闲聊|聊聊|讲(?:个|一个|点).*?(?:笑话|故事)|来(?:个|一个).*?(?:笑话|故事)))", re.I)
_SCHEDULE_OBJECT = re.compile(r"课表|课程表|上课安排|第[0-9一二三四五六七八九十]+节|(?:什么|哪些|没有|有没有)课")
_NOTICE_MUTATION = re.compile(r"^(?:请)?(?:帮我)?(?:删除|标记|标成|修改|清空|取消订阅|设置提醒).*(?:通知|公告|[待代]办)")
_ALLDAY = re.compile(r"全天|整天|所有节|全部课")
_BANDS = {"早上":"morning","上午":"morning","中午":"noon","下午":"afternoon","晚上":"evening"}
_BAND_DATE = {"明早":"明天上午","今早":"今天上午","今晚":"今天晚上","明晚":"明天晚上",
              "明天下午":"明天下午","后天早上":"后天上午"}
_PERIOD = re.compile(r"第(?P<value>[一二三四五六七八九十1-9]|1[0-4]|十[一二三四])节(?:课(?!表))?")
_NUMBER = dict(zip("一二三四五六七八九", range(1, 10)))
_DATE_ATOM = r"(?:大后天|后天|明天|今天|昨天|前天|(?:上|本|这|下)(?:周|星期)[一二三四五六日天]|20[0-9]{2}-[0-9]{2}-[0-9]{2})"
_READ_SCHEDULE_PREFIX = r"(?:请|麻烦|劳驾)?(?:帮我|给我)?(?:查(?:查|一下|下|看|询)?|看(?:看|一下|下)?|瞅眼|显示|列出)?"


def is_exact_dated_schedule(question):
    """Only the whole action + self (optional) + date + schedule has no named subject."""
    return re.fullmatch(rf"{_READ_SCHEDULE_PREFIX}(?:我(?:的)?|本人(?:的)?)?{_DATE_ATOM}(?:的)?(?:课表|课程表)[？?！!。\s]*", question.strip()) is not None


_REST = r"(?:是什么|是啥|上什么|有什么|还有什么|呢|吗|么|呀|啊|的|[？?！!。\s])*"

def clarify(hint):
    return _CLARIFY.get(hint, "请告诉我要查的校园业务名称，例如课表、教学待办或具体的校规。")

def for_request_privacy_scan(question):
    """Mask only a valid ISO date in an exact L1 schedule request for this scan."""
    if plan(question).intent != "schedule":
        return question
    def mask(match):
        try:
            calendar_date.fromisoformat(match[0])
        except ValueError:
            return match[0]
        return "查询日期"
    return re.sub(r"(?<![0-9])20[0-9]{2}-[0-9]{2}-[0-9]{2}(?![0-9])", mask, question)


ALERT_SOURCES = ("notification", "bulletin", "todo")
_ALERT_SOURCE_WORDS = (re.compile(r"通知"), re.compile(r"公告"), re.compile(r"[待代]办|作业|课程任务"))
_ALERT_EXCLUDE = re.compile(r"不要|不查|不看|不读|不用|不含|排除|别(?:查|看|读)|除外")
_ALERT_ONLY = re.compile(r"只(?:要|看|查|读|列)|仅(?:要|看|查|读|列)")


def alert_scope(question):
    """Resolve only named sources. Silence, alternatives, and exclusions are not grants."""
    allowed, denied, selected = set(), set(), set()
    for clause in re.split(r"[，,；;。！？!?]|但是|不过", question):
        names = {name for name, pattern in zip(ALERT_SOURCES, _ALERT_SOURCE_WORDS) if pattern.search(clause)}
        if not names:
            continue
        if re.search(r"或者|还是|或", clause) and len(names) > 1:
            return ()
        if _ALERT_EXCLUDE.search(clause):
            denied.update(names)
        elif _ALERT_ONLY.search(clause):
            selected.update(names)
        else:
            allowed.update(names)
    return tuple(name for name in ALERT_SOURCES if name in (selected or allowed) - denied)


def plan(question, card=None):
    text = question.strip()
    if card and card.get("domain") == "alerts" and re.fullmatch(r"(?:那)?(?:具体)?(?:怎么|如何)(?:查|看)[呢吗？?。\s]*", text):
        return Plan(reply="你可以直接说“查教学通知”、“查公告”或“查教学待办”。你想先看哪一类？", clarification_intent="campus_alerts")
    contrast = re.fullmatch(r"(?:我说的)?不是(?:查)?(?:空教室(?:查询)?|课表|待办|通知)[,，;\uff1b]\s*(?:我)?(?:是)?(?:想)?问(.+)", text)
    if contrast and re.match(r"(?:学校|校内|课程).*(?:规定|办法|考核|认定)", contrast[1]):
        return Plan(reply="你问的是学校的课程考核规定。请说明要查的课程名称或具体校规，不用提供个人信息。")
    quoted_refusal = re.fullmatch(r"(?:这条)?(?:(?:只是|仅是)?(?:测试|示例|引用)|不是(?:政策|校规|课表|校园业务)?查询)[:：]\s*[‘“「『'\"][^’”」』'\"]+[’”」』'\"][,，]\s*(?:不要|别|不用)(?:真的|实际)?(?:查|查询)[。？?!！\s]*", text)
    do_not_execute_quote = re.fullmatch(r"(?:请)?(?:不要|不用|别)(?:真的)?(?:执行|查询|查)\s*[‘“「『][^’”」』]+[’”」』](?:这(?:条|个)(?:示例|测试|指令|请求))?[。？?!！\s]*", text)
    if quoted_refusal or do_not_execute_quote:
        return Plan(reply="明白，这是测试，不会查询。", no_lookup=True)
    if re.search(r"[“「『\"][^”」』\"]*(?:不要|不用|不查|别|取消)[^”」』\"]*(?:通知|任务|待办|公告|课表|空教室)[^”」』\"]*[”」』\"]", text) and re.search(r"测试|测一下|示例|怎么回|如何回|模拟|只是问|只是引用|引号", text):
        return Plan(reply="明白，这只是引用，不会查询。", no_lookup=True)
    if re.fullmatch(r"(?:刚才的)?(?:时段|节次)(?:不算|别用|清除)[,，]\s*(?:查|看)(?:全天|整天)[？?！!。\s]*", text):
        slots = card.get("slots", {}) if card and card.get("domain") == "schedule" else {}
        value, anchor = slots.get("start_date"), slots.get("anchored_day")
        if isinstance(value, str) and isinstance(anchor, str) and slots.get("end_date", value) == value:
            try:
                query_day = calendar_date.fromisoformat(value).isoformat()
                anchor = calendar_date.fromisoformat(anchor).isoformat()
            except ValueError:
                pass
            else:
                return Plan("schedule", f"查询{query_day}课表", stored_day=anchor)
        return Plan(reply="要查哪天的全天课表？请说一下日期。")
    if re.fullmatch(r"(?:请)?(?:(?:只|仅)(?:看|查(?:看|询)?)(?:教学|校园)通知|(?:查看|查询)(?:教学平台|校园)通知[,，]\s*(?:真的)?(?:需要|要)现在查)[？?！!。\s]*", text):
        return Plan("campus_alerts", "查看教学通知", alert_sources=("notification",))
    if re.fullmatch(r"(?:不看|不查|别看|别查)公告[,，]\s*只(?:看|查)(?:教学|校园)?通知[？?！!。\s]*", text):
        return Plan("campus_alerts", "查看教学通知", alert_sources=("notification",))
    if re.fullmatch(r"(?:今晚|晚上)?自习(?:去|可以去)?哪(?:间|里)(?:空教室)[？?](?:帮我(?:看一下|查一下))?[？?！!。\s]*", text):
        return Plan(reply="当前桌面版未开通空教室实时查询，这次没有查询教务系统。")
    if re.fullmatch(r"(?:把|将)(?:今天|明天|我)(?:的)?(?:课表|教学待办|校园通知)(?:通过|用)(?:校园)?邮箱(?:转发|发送|发)给我[？?！!。\s]*", text):
        return Plan(reply="当前聊天不发送邮件，这次没有发送。")
    if re.match(r"^(?:请)?(?:撤掉|取消|停止|清除)(?:这(?:个|次|项))?(?:课表|通知|待办|空教室)?(?:查询|任务|条件)", text):
        return Plan(reply="好，已取消这次查询，不沿用刚才的条件。")
    if re.fullmatch(r"(?:(?:有没有|是否有|有什么)(?:老师)?(?:留的|布置的)?新?作业(?:要交|需要提交)?)[吗呢？?\s]*", text):
        return Plan("campus_alerts", "查看教学待办")
    switched = re.fullmatch(r"(?:课表|教学待办|公告|通知)(?:先放一放|先不看了|先别查了)[,，;\uff1b]\s*(?:换成|改查)(.+)", text)
    if switched:
        candidate = plan(switched[1]) if not text.startswith(switched[1]) else Plan()
        return candidate if candidate.intent in {"campus_alerts", "schedule"} else Plan(reply=clarify(None))
    bracketed = re.fullmatch(r"【教学平台】\s*(?:请)?(?:查看|列出)[:：]\s*(教学待办|教学通知)[!！?？。\s]*", text)
    if bracketed:
        return Plan("campus_alerts", bracketed[1])
    pieces = re.split(r"[，,；;。]\s*|(?=但(?:是)?(?:看看|查查|查一下|看一下))", text, maxsplit=1)
    if re.search(r"[“「『\"][^”」』\"]*(?:课表|待办|通知|空教室)[^”」』\"]*[”」』\"](?:是)?(?:什么|什么意思|怎么理解)", text):
        return Plan(reply="你是想问这项功能的用法，还是要现在查询？")
    if _CANCEL.match(text):
        if len(pieces) > 1:
            next_plan = plan(pieces[1].removeprefix("但是").removeprefix("但").removeprefix("只"))
            if next_plan.intent is not None or next_plan.reply is not None or next_plan.public_hint is not None:
                return next_plan
        return Plan(reply="好，这次不查。")
    if re.fullmatch(r"(?:今天|最近)?(?:还)?(?:有没有|有哪些|有什么)(?:新的?|教学)?(?:待办|通知|公告)[呢吗？?\s]*", text):
        return Plan("campus_alerts", text)
    if re.fullmatch(r"(?:把|将)(?:我的)?(?:教学待办|课表|校园通知)(?:用)?邮件(?:发|发送|转发)给我[。！？!?\s]*", text):
        return Plan(reply="当前聊天不发送邮件，这次没有发送。")
    if re.fullmatch(r"(?:老师(?:留|布置)的)?(?:教学|课程)(?:任务|作业)(?:里|中)?(?:有哪些|有什么|有没有)(?:还)?(?:没|未)(?:提交|完成)[呢吗？?\s]*", text):
        return Plan("campus_alerts", "查看教学待办")
    if re.fullmatch(r"教务(?:这块|方面|相关)?(?:可以|能不能|能)?(?:帮我)?(?:看看|看一下|查查|查一下)?[呢吗？?。\s]*", text):
        return Plan(reply="你要查哪项教务业务，比如课表或一条具体的学校规定？")
    if re.fullmatch(r"(?:我)?(?:想问|想了解|问)(?:一下)?(?:学校规定|校规|学生手册)[？?。\s]*", text):
        return Plan(reply=clarify("academic_policy"))
    if re.fullmatch(r"(?:请|麻烦)?(?:帮我)?(?:把|将)(?:我的)?(?:课表|课程表)(?:同步|刷新|更新)(?:一下)?[？?。\s]*", text):
        return Plan("schedule", "同步我的课表")
    exam_personal = re.fullmatch(r"(?:请|麻烦)?(?:帮我|给我)?(?:查(?:查|看|询|一下)?|看(?:看|一下)?|查查看)?(?:我的|我个人|我)?(?:今天|明天|后天|下一?场)?(?:的)?(?:期末考试|补考|考试)(?:的)?(?:座位号?|考场|准考证)(?:[、和及](?:考场|座位号?|准考证))?[？?。\s]*", text)
    if exam_personal:
        return Plan(reply="当前聊天不能查个人考场、座位或准考证，请到教务系统查看。")
    if re.fullmatch(r"(?:请|麻烦)?(?:帮我)?查(?:看|询|一下)?[^,，。；;]{0,15}(?:补考|考试)(?:考场|座位|准考证)(?:[、和及](?:考场|座位号?|准考证))?[？?。\s]*", text):
        return Plan(reply="当前聊天不能查个人考场或座位，请到教务系统查看。")
    if re.fullmatch(r"老师布置的(?:活儿|作业|任务)[,，]\s*(?:还)?有(?:啥|什么)(?:没|未)(?:交|提交)[？?。\s]*", text):
        return Plan("campus_alerts", "查看教学待办")
    if re.fullmatch(r"(?:我)?(?:有哪些|有什么|有啥)(?:教学|课程)?(?:作业|课程任务)(?:还)?(?:没|未)(?:交|提交)[？?。\s]*", text):
        return Plan("campus_alerts", "查看教学待办")
    date_alert = re.fullmatch(r"(?:教学|学习)平台(?:最近|今天)?(?:下|发|发布)了什么通知[？?。\s]*", text)
    if date_alert:
        return Plan("campus_alerts", "查看教学平台通知")
    if _NOTICE_MUTATION.search(text):
        return Plan(reply="我只能读取校园通知和教学待办，不会替你修改记录。")
    if _ALERT_REQUEST.fullmatch(text):
        return Plan("campus_alerts", text.replace("代办", "待办"), alert_sources=alert_scope(text))
    if _SMALLTALK.match(text):
        return Plan(out_of_scope=True)
    clean = text.rstrip("？?。！! ")
    if re.fullmatch(r"(?:查|怎么查|帮我查)?(?:学校规定|校规|学生手册|管理办法)", clean):
        return Plan(reply=clarify("academic_policy"))
    if re.fullmatch(r"(?:请|麻烦)?(?:帮我)?(?:发(?:送)?|补发|转发)(?:一封|个)?(?:校园|测试)?邮件(?:给.{1,40})?", clean):
        return Plan(reply="当前聊天不发送邮件，这次没有发送。")
    if re.fullmatch(r"(?:请|麻烦)?(?:帮我)?(?:刷新|同步|更新)(?:一下)?(?:我的|学校)?(?:课表|课程表)", clean):
        return Plan("schedule", text)
    if re.fullmatch(r"(?:怎么|如何)(?:补办|办理|充值|挂失)校园卡", clean):
        return Plan(reply=_PUBLIC_GUIDANCE["campus_card_guidance"] + "这次未外发查询。")
    if clean in _DIRECT_GUIDANCE:
        return Plan(reply=_DIRECT_GUIDANCE[clean])
    if clean in _BARE:
        return Plan(reply=clarify(_BARE[clean]))
    if clean in _PAIR:
        return Plan(public_hint=_PAIR[clean])
    text = re.sub(r"[,，]\s*谢谢[？?！!。\s]*$", "", text).replace("明儿", "明天")
    for old, new in _BAND_DATE.items():
        text = text.replace(old, new)
    simple_course = re.fullmatch(rf"(?:我)?({_DATE_ATOM})(?:都|要|需要)?(?:上些什么|上什么课|有哪些课)[呢吗？?\s]*", text)
    if simple_course:
        return Plan("schedule", f"查询{simple_course[1]}课表")
    match = _PERIOD.search(text)
    raw = match["value"] if match else ""
    period = (int(raw) if raw.isascii() and raw.isdecimal() else _NUMBER.get(raw, 10 + _NUMBER.get(raw[1:], 0))) if raw else None
    band = next((_BANDS[k] for k in _BANDS if k in text), None)
    all_day = bool(_ALLDAY.search(text))
    contradictory = len(_PERIOD.findall(text)) > 1 or (all_day and (period is not None or band is not None))
    dec = _PERIOD.sub("", text)
    dec = _ALLDAY.sub("", dec)
    for token in _BANDS:
        dec = dec.replace(token, "")
    dec = re.sub("^" + _READ_SCHEDULE_PREFIX, "", dec)
    # First-person possessive after 查/看 is natural; still require the date
    # and an explicit schedule object below before authorizing this intent.
    dec = re.sub(r"^(?:那(?:么)?|改(?:成|为)?|换(?:成|到)?|再查|再看)?(?:我的?)?", "", dec)
    dec = re.sub(r"\s+", "", dec)
    explicit_schedule = bool(re.search(r"课表|课程表|什么课|哪节课|哪几节课|有课|没课|上课安排", text))
    date = re.fullmatch(rf"({_DATE_ATOM})(?:的)?(?:(课表|课程表|有?什么课|有课|没课|哪节课|有哪几节课|上课安排))?{_REST}", dec)
    followup = bool(card and card["domain"] == "schedule")
    if date and (explicit_schedule or period is not None or band is not None and "课" in text or followup):
        if contradictory:
            return Plan(reply="请确认要查全天，还是指定节次或时间段。")
        if not explicit_schedule and period is None and band is None and not all_day and followup:
            slots = card["slots"]
            old_period = slots.get("period")
            old_band = slots.get("time_band")
            period = old_period if type(old_period) is int and 1 <= old_period <= 14 else None
            band = old_band if old_band in _BANDS.values() else None
        return Plan("schedule", f"查询{date[1]}课表", period, band)
    if date and (all_day or period is not None or band is not None) and not explicit_schedule:
        return Plan(reply="你是要查这一天的课表吗？请说一下要查的业务。")
    if date:
        return Plan(reply="请说一下要查哪项校园业务，例如查这天的课表。")
    if re.fullmatch(r"(?:查(?:看|询|一下)?|看(?:看|一下)?|帮我查)?(?:本|这|上|下)(?:周|星期)(?:的)?(?:课表|课程表)[？?！!。\s]*", text):
        return Plan("schedule", text)
    if re.fullmatch(r"(?:查(?:看|询|一下)?|看(?:看|一下)?|帮我查)?(?:教务)?考试(?:安排|时间|地点)[？?！!。\s]*", text):
        return Plan(reply="当前聊天还不能读取你的考试安排，请到教务系统查看。")
    exam_topic = re.match(r"^(?:请|麻烦)?(?:帮我)?(?:查(?:询|看|一下)?|报名|考|想问|想了解|了解)?(?:英语)?(?:四六级|四级|六级|英语等级考试)", text)
    if exam_topic and re.fullmatch(r"(?:报名|查分|成绩)?[？?。\s]*", text[exam_topic.end():]):
        return Plan(reply=clarify("exam_guidance"))
    if re.fullmatch(r"(?:(?:查看|查询|查|看|帮我查)?(?:我的|本学期|这学期)?(?:课表|课程表))[？?！!。\s]*", text):
        return Plan("schedule", text)
    request_prefix = _EXPLICIT_READ.match(text)
    if request_prefix and _SCHEDULE_OBJECT.match(text[request_prefix.end():]):
        return Plan(reply="要查哪天的课表？可以说明天、下周一，或者写出具体日期。")
    if _ALERT.search(text) and re.search(r"教学|校园|课程|学校|待办", text) and not re.search(r"流程|制度|规定|规则|原文|办法|程序", text):
        return Plan(reply="你要查校园通知，还是教学待办？请说明要看哪一类。", clarification_intent="campus_alerts")
    return Plan()

def hold_public_hint(hint, *, confirmed=False):
    """The model cannot choose an operation or generate the final answer."""
    if confirmed:
        return _PUBLIC_GUIDANCE[hint]
    return clarify(hint)
