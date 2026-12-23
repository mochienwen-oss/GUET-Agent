"""Apply a supplied number to a validated public table, strictly on this machine."""

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
import re
from unicodedata import normalize


# Lexical families from the student policy worksheet, not document/title routing.
# Ask what the number becomes, rather than treating a stated input ("折算60")
# as proof that the student wants a conversion.
_SCORE_TRANSFORM = r"认定|认[成作为]|换[算成作为]|折[算合成]|抵[成作为]|转换|转成|替换|算成"
_SCORE_AMOUNT = r"多少(?:分数|分)?|几分|什么(?:分数|成绩)"
_SCORE_OBJECT = r"(?:大英|大学英语|英语(?:课|成绩)|课程成绩|绩点|分数|成绩)"
_EXPLICIT_SCORE_GOAL = re.compile(
    rf"(?:{_SCORE_TRANSFORM})[^，,；;。！？!?]{{0,20}}?(?:{_SCORE_AMOUNT})|"
    rf"(?:换|认|抵){_SCORE_OBJECT}[^，,；;。！？!?]{{0,10}}?(?:算|计|是)?(?:{_SCORE_AMOUNT})|"
    r"(?:多少|几)分[^，,；;。！？!?]{0,4}(?:认定|换算|折算)|等于多少"
)
_IMPLICIT_SCORE_GOAL = re.compile(
    r"换算|折算|折合|能否.{0,6}(?:认定|申请)|(?:可以|能)(?:申请)?认定吗"
)
_ELIGIBILITY_GOAL = re.compile(
    r"(?:够不够|达不达标|(?:能不能|能否|能|可以|可)(?:申请|参加)?(?:补考|缓考|免修|转专业|报名)|"
    r"(?:够|符合|达到|满足)(?:不够)?(?:.{0,12})(?:资格|条件|门槛|要求)|"
    r"(?:有|没有)(?:.{0,10})(?:补考|缓考|报名)(?:的)?资格)[吗么呢啊？?。！!\s]*$"
)


def _conversion_goal(text):
    if _EXPLICIT_SCORE_GOAL.search(text):
        return True
    return bool(_IMPLICIT_SCORE_GOAL.search(text) and not _ELIGIBILITY_GOAL.search(text))
_VALUE = re.compile(r"(?<![A-Za-z0-9./-])[0-9]{1,4}(?:\.[0-9]{1,3})?(?![A-Za-z0-9./%\-])")
_READ = re.compile(
    r"(?:查(?:一下|查|看|询)?|拉取|调取|核对|读取|打听|列出|找一下|查询).{0,16}"
    r"(?:我的|我本人|别人的|他的|她的|同学的|室友的|朋友的|教务系统|成绩单|数据库|记录|后台)|"
    r"(?:系统|教务|平台|后台|记录|明细|个人).{0,12}(?:显示|查到|有没有|出了没|多少|结果)|"
    r"(?:实际|已有|当前|目前).{0,10}(?:录入|记为|登记|登记成|入账|记上)|"
    r"(?:顺便|顺带|同时|另外|然后|再帮我|并且).{0,6}(?:查|看|读|查找|调取|核对)"
)
_OWN_WORDS = re.compile(r"(?:我|本人)(?:的|这次|之前|上次|刚刚|现在)?(?:考了|得了|拿了|拿到|是|有)?")
_CHECK = re.compile(r"(?:我|本人|自己)(?:实际|原来|之前|上次|现在)")
_UNRELIABLE = "这几条原文没有可用于这项换算的明确规则，暂不能给出可靠结果。"


@dataclass(frozen=True)
class SuppliedValue:
    question: str
    redacted: str
    value: Decimal


def contains_numeric_application(question):
    text=normalize("NFKC",question)
    return bool(_conversion_goal(text) and _VALUE.search(text))


def supplied_value(question):
    """Separate an explicitly supplied scalar from a request to fetch a record.

    The selector is about the shape of an application question (not its subject).
    The numeric value may be retained in this local object only.
    """
    text = normalize("NFKC", question)
    if not _conversion_goal(text) or _READ.search(text):
        return None
    # An exam label such as CET 4 is not a score. Labels are owned by
    # the table interpreter; this shape check simply avoids label digits.
    label_digits=[m.span(1) for m in re.finditer(r"(?i)(?:[a-z]{2,10})\s+(\d)(?!\d)",text)]
    matches=[m for m in _VALUE.finditer(text) if m.span() not in label_digits]
    if len(matches) != 1:
        return None
    match = matches[0]
    value = Decimal(match[0])
    redacted = text[:match.start()] + "给定数值" + text[match.end():]
    # Remove only utterance markers, not the name of the exam or requested policy.
    redacted = _OWN_WORDS.sub("", redacted)
    redacted = _CHECK.sub("", redacted).strip()
    if len(redacted) < 5:
        return None
    return SuppliedValue(text, redacted, value)


_P_DECIMAL = r"(?:0|[1-9]\d{0,3})(?:\.\d{1,4})?"
_IN_RANGE = re.compile(rf"({_P_DECIMAL})≤A<({_P_DECIMAL})")
_MINIMUM = re.compile(rf"A≥({_P_DECIMAL})")
_EQUALS = re.compile(rf"A=({_P_DECIMAL})")
_MULTIPLY = re.compile(rf"A×({_P_DECIMAL})")
_LITERAL = re.compile(_P_DECIMAL)
_RULE_ROW = re.compile(r"^\|\s*([^|]{1,12}?)\s*\|\s*([^|]{1,24}?)\s*\|\s*([^|]{1,24}?)\s*\|$")
_EXAM_HEADERS = ("类别","成绩 A","大学英语成绩")
_EXAM_NAMES = (
    ("CET4", re.compile(r"(?i)(?<![a-z])cet[\s-]*4(?!\d)|(?:英语)?四级")),
    ("CET6", re.compile(r"(?i)(?<![a-z])cet[\s-]*6(?!\d)|(?:英语)?六级")),
    ("托福", re.compile(r"(?i)\btoefl\b|托福")),
    ("雅思", re.compile(r"(?i)\bielts\b|雅思")),
)
_OTHER_TARGET = re.compile(r"奖学金|评优|综测|综合测评|保研|推免|转专业|学业预警")
_EXAM_GOAL = re.compile(r"大学英语|大英|(?:英语|课程|成绩).{0,6}(?:认定|换算|折算)|(?:换算|折算).{0,5}(?:英语|成绩)|认定标准")
_EXAM_COMBINED = re.compile(r"四六级|四、六级")
_ROUND = "折算后四舍五入取整"


def _condition(text, value):
    if (m := _IN_RANGE.fullmatch(text)) is not None:
        return Decimal(m[1]) <= value < Decimal(m[2])
    if (m := _MINIMUM.fullmatch(text)) is not None:
        return value >= Decimal(m[1])
    if (m := _EQUALS.fullmatch(text)) is not None:
        return value == Decimal(m[1])
    raise ValueError("unregistered condition syntax")


def _formula(text, value):
    if text == "A":
        return value
    if (m := _MULTIPLY.fullmatch(text)) is not None:
        return value * Decimal(m[1])
    if _LITERAL.fullmatch(text):
        return Decimal(text)
    raise ValueError("unregistered formula syntax")


def _table(original):
    if _ROUND not in original:
        return ()
    i = next((m.end() for m in re.finditer(r"(?m)^\|[^\n]+\|$", original)
              if tuple(x.strip() for x in m[0][1:-1].split("|")) == _EXAM_HEADERS), None)
    if i is None:
        return ()
    rows = []
    for m in re.finditer(r"(?m)^\|[^\n]+\|$",original[i:]):
        if original[i+(rows[-1][4]-i if rows else 0):i+m.start()].count("\n") > (1 if rows else 2):
            break
        row = _RULE_ROW.fullmatch(m[0])
        if not row or row[1] not in dict(_EXAM_NAMES):
            if rows or not re.fullmatch(r"\|[\s|:-]+\|",m[0]):
                raise ValueError("unrecognized row in public table")
            continue
        _condition(row[2],Decimal(0))
        _formula(row[3],Decimal(0))
        rows.append((row[1],row[2],row[3],i+m.start(),i+m.end(),m[0]))
    return tuple(rows)


def _display(number):
    return f"{number:f}".rstrip("0").rstrip(".") if "." in f"{number:f}" else f"{number:f}"


def _english_application(case, rows):
    if _OTHER_TARGET.search(case.question) and not _EXAM_GOAL.search(case.question):
        return None
    labels = tuple(label for label,rx in _EXAM_NAMES if rx.search(case.question))
    if _EXAM_COMBINED.search(case.question):
        labels=tuple(dict.fromkeys(("CET4","CET6")+labels))
    if not labels:
        if _EXAM_GOAL.search(case.question) and "英语" in case.question:
            return "要按四级、六级、托福还是雅思换算？同一个分数适用的公式不同。", []
        return None
    if len(labels)>2:
        return "请说明是要按哪一种考试的成绩来换算。", []
    answers, cites = [], []
    for label in labels:
        candidates=[row for row in rows if row[0]==label]
        picked=[row for row in candidates if _condition(row[1],case.value)]
        if len(picked)!=1:
            if not picked and candidates:
                answers.append(f"{label}：给定分数不在该表列出的认定区间内。")
                n=candidates[0]
                cites.append((n[3],n[4],n[5]))
                continue
            raise ValueError("ambiguous rule match")
        _,condition,formula,start,end,quote=picked[0]
        raw=_formula(formula,case.value)
        if not 0<=raw<=100:
            raise ValueError("grade out of range")
        final=raw.quantize(Decimal("1"),rounding=ROUND_HALF_UP)
        inputs=_display(case.value)
        calculation=(f"{inputs}×{formula[2:]}={_display(raw)}" if formula.startswith("A×")
                     else f"按原表折算为 {_display(raw)}")
        answers.append(f"{label}：{calculation}，按原文四舍五入取整为 {final} 分。")
        cites.append((start,end,quote))
    return "\n".join(answers)+"\n这是按你给出的分值计算，不是教务系统的实际认定结果。", cites


def render_application(case, local):
    """Use the full matched parent from the same public snapshot already used for SAI.

    Application values never get passed to a model, templated SQL, or an
    interpreter with an unrestricted expression grammar.
    """
    from core.config import settings
    from .dashscope_sai import _approved_sections, _key
    try:
        cards=local.get("regulation_cards") or []
        if not cards:
            return local
        approved=_approved_sections(_key(settings.regulations_snapshot_path))
        for i,card in enumerate(cards):
            original=card["text"]
            if original!=approved.get((card["title"],tuple(card["heading_path"]))):
                continue
            rows=_table(original)
            if not rows:
                continue
            application=_english_application(case,rows)
            if application is None:
                continue
            answer, highlights=application
            output=[{**r,"highlights":[]} for r in cards]
            output[i]["highlights"]=[{"start":start,"end":end,"text":quote}
                                    for start,end,quote in sorted(highlights)]
            return {**local,"text":answer,"regulation_cards":output}
    except (ArithmeticError,KeyError,TypeError,ValueError,OSError):
        pass
    return {**local,"text":_UNRELIABLE}
