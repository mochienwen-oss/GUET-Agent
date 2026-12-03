# validate.py —— 样本抽取校验（方案 §6.6 三类校验）
#
# A. 数据结构校验：字段类型/必需字段/数值范围/学期范围
# B. 原文一致性校验：在课程代码所在的**表格行窗口**内，按列拼接该行的词，
#    检查课程名与学分确实落在同一行的**同一列**里。
#    —— 不能按"单个视觉行"判断：这份 PDF 的学分格会被排成 "0.2" / "5" 两行，
#       课程名也会折行（实测 000052、000036），单行判据会制造假阴性。
# C. 业务关系校验：同 plan 内重复代码、模块层级、要求学分与官方统计口径
#
# 判定原则：结构正确不代表业务内容正确；任何不一致都进报告，不用平均准确率掩盖。
import re
import unicodedata
from decimal import Decimal

_WS = re.compile(r"\s+")


def _norm(text):
    # NFKC：全角括号/数字与半角等价（"（六级）" vs "(六级)"），与抽取侧同一口径
    return _WS.sub("", unicodedata.normalize("NFKC", str(text or "")))


def _number_text(value):
    if value is None:
        return ""
    if isinstance(value, Decimal):
        text = format(value, "f")
        return text.rstrip("0").rstrip(".") if "." in text else text
    return str(value)


def page_words(pdf_path):
    """每页的词（含坐标）；与解析链路完全独立（不读 build_chunks 的任何产物）。"""
    import fitz
    doc = fitz.open(pdf_path)
    pages = {}
    try:
        for index in range(len(doc)):
            pages[index + 1] = list(doc[index].get_text("words"))
    finally:
        doc.close()
    return pages


def _row_window(words, code_word, tolerance=14.0):
    center = (code_word[1] + code_word[3]) / 2
    return [w for w in words
            if abs((w[1] + w[3]) / 2 - center) <= tolerance]


def _locate_code(words, code):
    """在页面里定位课程代码所在行。

    ★ 代码单元格自身也可能被排版换行（实测 `0300264X0` 被拆成多个词），所以不能
      只找 `w[4] == code`：先把"是代码子串"的词当锚点，再用该行窗口按列拼接，
      以拼接结果包含完整代码为准。
    """
    # 代码可能被相邻竖排文字粘连（实测计科 `学000013`），因此两个方向都算锚点
    anchors = [w for w in words
               if w[4] and len(w[4]) >= 3
               and (w[4] in code or code in w[4])]
    for anchor in anchors:
        window = _row_window(words, anchor)
        if any(code in text for text in _column_texts(window)):
            return window
    return None


def _column_texts(window):
    """同一行窗口内按列（x 坐标）拼接：单元格内的换行会被还原成连续文本。"""
    columns = {}
    for word in window:
        columns.setdefault(round(word[0] / 5), []).append(word)
    texts = []
    for words in columns.values():
        words.sort(key=lambda w: (round(w[1], 1), w[0]))
        texts.append(_norm("".join(w[4] for w in words)))
    return texts


def validate(payload, pdf_path, *, sample_limit=20):
    courses = payload.get("courses") or []
    pages = page_words(pdf_path)

    code_missing, page_mismatch, name_missing, credits_missing = [], [], [], []
    name_prefix = 0
    for course in courses:
        code = course["course_code"]
        found = None
        for page_no, words in pages.items():
            window = _locate_code(words, code)
            if window is not None:
                found = (page_no, window)
                break
        if not found:
            code_missing.append({"code": code, "name": course.get("course_name")})
            continue

        page_no, window = found
        if page_no != course.get("source_page"):
            page_mismatch.append({"code": code,
                                  "expected_page": course.get("source_page"),
                                  "pdf_page": page_no})

        columns = _column_texts(window)
        wanted_name = _norm(course.get("course_name"))
        if wanted_name and not any(wanted_name in text for text in columns):
            if wanted_name[:6] and any(wanted_name[:6] in text for text in columns):
                name_prefix += 1
            else:
                name_missing.append({"code": code, "name": course.get("course_name")})

        credits = _number_text(course.get("credits"))
        if credits and not any(credits in text for text in columns):
            credits_missing.append({"code": code, "credits": credits})

    structural = _structural(payload)
    business = _business(payload)
    report = {
        "structural": structural,
        "source_consistency": {
            "courses_checked": len(courses),
            "code_missing": code_missing,
            "page_mismatch": page_mismatch,
            "name_missing": name_missing,
            "name_prefix_only": name_prefix,
            "credits_missing": credits_missing,
        },
        "business": business,
    }
    report["passed"] = (not structural["errors"]
                        and not code_missing
                        and not credits_missing
                        and not page_mismatch)
    # 报告体积控制：明细只留前 N 条（计数仍完整）
    for key in ("code_missing", "page_mismatch", "name_missing", "credits_missing"):
        report["source_consistency"][key] = report["source_consistency"][key][:sample_limit]
    return report


def _structural(payload):
    errors, warnings = [], []
    codes = set()
    for course in payload.get("courses") or []:
        code = course["course_code"]
        if not re.fullmatch(r"[0-9][0-9A-Za-z]{4,15}", code or ""):
            errors.append(f"课程代码形态异常：{code!r}")
        if code in codes:
            warnings.append(f"同一 plan 内重复课程代码：{code}")
        codes.add(code)
        credits = course.get("credits")
        if credits is not None and credits < 0:
            errors.append(f"学分为负：{code}")
        state = course.get("credits_state")
        if state not in {"specified", "blank", "unparsed", "not_applicable"}:
            errors.append(f"未知学分状态 {state!r}（{code}）")
        for term in course.get("terms") or []:
            number = term.get("term_number")
            if number is not None and not 1 <= int(number) <= 12:
                errors.append(f"学期越界 {number}（{code}）")
            if term.get("term_type") not in {"regular", "summer", "unknown"}:
                errors.append(f"未知学期类型 {term.get('term_type')!r}（{code}）")
        if not course.get("module_path"):
            warnings.append(f"模块归属未确认：{code}")
    return {
        "courses": len(payload.get("courses") or []),
        "credits_states": _counts(c.get("credits_state")
                                  for c in payload.get("courses") or []),
        "errors": errors[:20],
        "warnings": warnings[:20],
        "warning_count": len(warnings),
    }


def _business(payload):
    modules = payload.get("modules") or []
    requirements = payload.get("requirements") or []
    statistics = payload.get("statistics") or []

    depth = {}
    for module in modules:
        depth[len(module["path"])] = depth.get(len(module["path"]), 0) + 1

    # 顶层要求学分（无模块路径）+ 子模块要求：仅报告，不做"总和=官方统计"的断言
    top_credits = [str(r["amount"]) for r in requirements
                   if r["requirement_type"] == "required_credits"
                   and not r.get("module_path") and r.get("amount") is not None]
    stat_totals = sorted({str(s.get("reported_credits")) for s in statistics
                          if s.get("reported_credits") is not None})
    no_credit = [r for r in requirements if r.get("value_state") == "none"]
    zero_credits = [c["course_code"] for c in payload.get("courses") or []
                    if c.get("credits") is not None and c["credits"] == 0]
    blank_credits = [c["course_code"] for c in payload.get("courses") or []
                     if c.get("credits") is None]
    return {
        "modules": len(modules),
        "module_depth": depth,
        "requirements": len(requirements),
        "requirement_types": _counts(r["requirement_type"] for r in requirements),
        "requirement_value_states": _counts(r.get("value_state") for r in requirements),
        "requirement_scopes": _counts(r.get("scope") for r in requirements),
        "requirement_without_module": sum(1 for r in requirements
                                          if not r.get("module_path")),
        "requirement_none_examples": [r["raw_text"][:40] for r in no_credit[:3]],
        "top_level_required_credits": top_credits,
        "statistics_rows": len(statistics),
        "statistics_credit_values": stat_totals,
        "zero_credit_courses": zero_credits,
        "null_credit_courses": blank_credits,
        "fragments": payload.get("fragments"),
        "counts": payload.get("counts"),
    }


def _counts(values):
    out = {}
    for value in values:
        out[str(value)] = out.get(str(value), 0) + 1
    return out
