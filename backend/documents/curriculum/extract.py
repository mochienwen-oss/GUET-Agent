# extract.py —— 培养方案结构化投影（方案 §6.1–§6.6 / Phase 1）
#
# 输入：既有解析与分块产物（Markdown + build_chunks 的 units），
# 输出：可直接写入 curriculum_* 业务表的 payload。
#
# 设计约束（逐条对应方案要求）：
#   * 不重新解析 PDF、不调用 LLM、不猜测专业/年级；
#   * 行分类优先依据布局与结构（语义表头 + 合并单元格 + 备注行），不按具体表格写死；
#   * 跨页模块归属只在片段延续**已确认**时继承，并标 review_status=pending +
#     evidence；未确认 → module 留空 + issue，不编造模块名；
#   * 课程代码保持字符串、学分用 Decimal、课程性质与是否必修独立；
#   * 要求学分与课程学分严格分离，`要求学分:无` → value_state=none；
#   * 官方统计表的数字原样保存，不自行求和。
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import re

from documents.curriculum.fragments import (
    collect_fragments, confirm_sequences, normalize_label, page_index, page_at,
)

_TITLE_RE = re.compile(r"(\d{4})\s*级\s*([^\s（）()]{2,30}?)\s*(?:专业)?\s*(?:[（(][^（）()]{1,20}[）)])?\s*培养方案")
# 课程代码是 TEXT，形态不唯一：实测既有 6 位数字（000014），也有
# 带字母的 9 位形态（0300264X0）——不能用"6 位数字"把真课程判成非课程。
_COURSE_CODE_RE = re.compile(r"^[0-9][0-9A-Za-z]{4,15}$")
_REQ_CREDITS_RE = re.compile(r"要求学分\s*[:：]\s*(无|\d+(?:\.\d+)?)")
_REQ_SUBMODULES_RE = re.compile(r"要求子模块数\s*[:：]\s*(\d+)")
_PSEUDO_PREFIX = ("要求学分", "要求子模块")
_SEMESTER_NUM_RE = re.compile(r"(?<!\d)(\d{1,2})(?!\d)")
_WEEKS_RE = re.compile(r"(\d+(?:\.\d+)?)\s*周")
_STAT_HEADERS = {
    "学时数": "reported_hours",
    "学时比例": "hours_percentage",
    "学分数": "reported_credits",
    "学分比例": "credits_percentage",
}


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _cell_value(row, header_id):
    if not header_id:
        return None
    cell = (row.get("cells") or {}).get(header_id)
    if not isinstance(cell, dict):
        return None
    value = cell.get("value")
    if value is None:
        return None
    return str(value)


def _decimal(raw):
    """数值化：返回 (Decimal|None, state)。state 区分 明确值 / 空白 / 无法解析。"""
    if raw is None:
        return None, "blank"
    text = normalize_label(raw)
    if not text:
        return None, "blank"
    if text in {"无", "/", "-", "—", "不适用"}:
        return None, "not_applicable"
    if not re.fullmatch(r"-?\d+(?:\.\d+)?", text):
        return None, "unparsed"
    try:
        return Decimal(text), "specified"
    except InvalidOperation:
        return None, "unparsed"


def _decimal_or_none(value):
    if value in (None, ""):
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _block_open_at_end(table, label, last_row_number):
    """上一片段的模块块是否延续到页末。

    只有"真合并单元格"（进 groups 的 group）且 row_end 覆盖最后一行，才算块在页末
    仍然打开；单行模块标记（rowspan=1，不进 groups）不构成续页合并单元格。
    """
    if not last_row_number:
        return False
    for group in table.get("groups") or []:
        if normalize_label(group.get("label")) != normalize_label(label):
            continue
        if (group.get("row_end") or 0) >= last_row_number:
            return True
    return False


def _required_flag(raw):
    """是否必修：只做字面映射，不由课程性质推导。"""
    text = normalize_label(raw)
    if not text:
        return None
    if text in {"必修", "必选"}:
        return True
    if text in {"选修", "限选", "任选", "专业任选", "专业限选"}:
        return False
    return None


def parse_semester(raw):
    """学期标准化：`3、4` → 两条；`暑期` → summer；`8周` → 周数而非学期。"""
    text = normalize_label(raw)
    if not text:
        return []
    weeks = _WEEKS_RE.search(text)
    # 纯"周数"表示（8周 / 16 周）：是时长，不是学期号——不得当成第 8 学期
    if weeks and re.fullmatch(r"\d+(?:\.\d+)?\s*周", text):
        return [{"term_number": None, "term_type": "unknown",
                 "duration_weeks": weeks.group(1)}]
    numbers = [int(n) for n in _SEMESTER_NUM_RE.findall(text) if 1 <= int(n) <= 12]
    if "暑" in text or "夏" in text:
        if numbers:
            return [{"term_number": n, "term_type": "summer",
                     "duration_weeks": weeks.group(1) if weeks else None}
                    for n in numbers]
        return [{"term_number": None, "term_type": "summer",
                 "duration_weeks": weeks.group(1) if weeks else None}]
    if numbers:
        return [{"term_number": n, "term_type": "regular",
                 "duration_weeks": weeks.group(1) if weeks else None}
                for n in numbers]
    return [{"term_number": None, "term_type": "unknown",
             "duration_weeks": weeks.group(1) if weeks else None}]


def _group_maps(table):
    labels = {g["group_id"]: normalize_label(g.get("label"))
              for g in table.get("groups") or []}
    parents = {g["group_id"]: g.get("parent_group_id")
               for g in table.get("groups") or []}
    ranges = {g["group_id"]: (g.get("row_start"), g.get("row_end"))
              for g in table.get("groups") or []}
    return labels, parents, ranges


def _ancestor_path(group_id, labels, parents):
    """分组 ID → 祖先链标签（父在前）。"""
    out, seen = [], set()
    while group_id and group_id not in seen:
        seen.add(group_id)
        out.append(labels.get(group_id, ""))
        group_id = parents.get(group_id)
    return tuple(reversed([label for label in out if label]))


def _row_path(row, labels):
    """行分组路径：按列从左到右，去掉连续重复与空标签。"""
    path = []
    for group_id in row.get("group_path") or []:
        label = labels.get(group_id, "")
        if label and (not path or path[-1] != label):
            path.append(label)
    return tuple(path)


def _semantic_headers(table):
    return {h.get("semantic_key"): h.get("header_id")
            for h in table.get("headers") or [] if h.get("semantic_key")}


def _plan_identity(title, units, markdown):
    """培养方案身份：标题 + 封面页双源；不一致则记录冲突，不猜。"""
    match = _TITLE_RE.search(normalize_label(title))
    if not match:
        return None
    admission_year, major = int(match.group(1)), match.group(2)
    head = "\n".join((u.get("text") or "") for u in units[:3])[:1200]
    flat = re.sub(r"\s+", " ", normalize_label(head))
    level = next((name for name in ("专升本", "本科", "专科", "硕士", "博士")
                  if name in flat), None)
    total_match = re.search(r"(\d+(?:\.\d+)?)\s*学分", flat)
    cover_has_major = major in flat
    cover_line = next((line for line in re.split(r"[|\n]", head)
                       if level and level in line), "")
    return {
        "major_name": major,
        "admission_year": admission_year,
        "education_level": level or "unknown",
        "plan_total_credits": total_match.group(1) if total_match else None,
        "identity_evidence": {
            "title": title,
            "title_match": {"admission_year": admission_year, "major_name": major},
            "cover_line": normalize_label(cover_line)[:120],
            "cover_has_major": cover_has_major,
            "cover_total_credits": total_match.group(1) if total_match else None,
            "education_level_source": "cover" if level else "missing",
            "conflict": bool(level and not cover_has_major),
        },
    }


def _register_module(modules, path, *, table_id=None, page=None,
                     row_start=None, row_end=None, inheritance="cell",
                     evidence=None, review_status="pending"):
    """按路径注册模块（含祖先），返回最深节点 key。"""
    if not path:
        return None
    for depth in range(1, len(path) + 1):
        key = tuple(path[:depth])
        if key not in modules:
            modules[key] = {
                "path": list(key),
                "name": key[-1],
                "parent_path": list(key[:-1]),
                "table_id": table_id,
                "row_start": row_start if depth == len(path) else None,
                "row_end": row_end if depth == len(path) else None,
                "source_page": page,
                "inheritance": inheritance,
                "evidence": evidence or {},
                "review_status": review_status,
            }
    return tuple(path)


def extract(markdown: str, units, *, document_id: int, version_id: str,
            title: str, category: str = ""):
    """主入口：返回 payload；不是培养方案（无「YYYY级X专业培养方案」标题）返回 None。"""
    identity = _plan_identity(title, units, markdown)
    if not identity:
        return None

    marks = page_index(markdown)
    fragments = confirm_sequences(collect_fragments(units, markdown), units)

    modules = {}
    courses, statistics, rules = [], [], []
    fragment_report = []

    #: 上一个课程片段末尾的模块块：{"path", "open", "last_row", "table_id"}
    #: 只有"真合并单元格 + 块延续到页末"才允许跨页继承；单行模块标记不构成续页。
    last_block = None
    unresolved_rows = 0
    pseudo_rows = 0
    unknown_code_rows = 0
    duplicate_course_rows = 0
    last_course_row: int | None = None   # 本片段最近发射课程行的行号（同码子行合并用）
    seen_course_keys: set[tuple[str, str]] = set()
    inherited_verified = 0
    inherited_pending = 0

    for fragment in fragments:
        table = fragment["table"]
        headers = _semantic_headers(table)
        labels, parents, ranges = _group_maps(table)
        page = fragment["page"]
        kind = fragment["kind"]
        fragment_report.append({
            "table_id": fragment["table_id"],
            "kind": kind,
            "page": page,
            "rows": len(table.get("rows") or []),
            "continuation": fragment.get("continuation"),
            "evidence": fragment.get("evidence"),
            "section": fragment["section"],
        })

        if kind == "statistics":
            statistics.extend(_extract_statistics(table, headers, labels, page))
            continue
        if kind != "course":
            continue

        # 新链（同章节第一张表）不得继承上一章节/上一张表的模块
        if fragment.get("continuation") == "start":
            last_block = None

        inherited = None
        if fragment.get("continuation") == "confirmed" and last_block:
            inherited = last_block

        context_path = tuple(inherited["path"]) if inherited else None
        fragment_course_start = len(courses)   # 只在本片段的课程里找"末尾模块"
        candidates = []                        # [(course_index, inferred_path, row_number)]
        rows = sorted(table.get("rows") or [], key=lambda r: r.get("row_order") or 0)
        # 首条说明行 = 上一模块在本页的收尾线：候选行若在其后，说明已进入下一个
        # （标签尚未竖排出现的）模块块，绝不能把上一模块跨说明行继承下来。
        # 说明行本身已整行丢弃，这里只用它的行号做边界。
        first_note_row = min(table.get("note_rows") or [], default=None)
        for row in rows:
            code_raw = _cell_value(row, headers.get("course_code"))
            name_raw = _cell_value(row, headers.get("course_name"))
            code = normalize_label(code_raw)
            name = normalize_label(name_raw)

            if code.startswith(_PSEUDO_PREFIX) or name.startswith(_PSEUDO_PREFIX):
                pseudo_rows += 1
                continue
            if not code:
                # 模块标题行 / 空行：不是课程事实，模块由分组结构表达
                continue
            if not _COURSE_CODE_RE.match(code):
                unknown_code_rows += 1
                continue
            if (code, name) in seen_course_keys:
                # 微行距 PDF（每门课占 2 个物理子行）的 rowspan 延续子行会
                # 重复发射同一门课；码+名称全计划唯一，只保留首行。
                duplicate_course_rows += 1
                continue
            seen_course_keys.add((code, name))

            cell_path = _row_path(row, labels)
            module_cell = normalize_label(_cell_value(row, headers.get("module")))
            issues = []
            verification_source = "none"
            review_reason = None

            if cell_path:
                path = cell_path
                context_path = path
                verification_source = "explicit_group"
            elif module_cell:
                # 单行模块标记（rowspan=1 不进 groups）：模块名真实存在，按本行成立
                path = (module_cell,)
                context_path = path
                verification_source = "module_cell"
            elif context_path:
                # 跨页候选：先不落归属，等本片段所有行的类别信息齐了再判定
                path = ()
                candidates.append((len(courses), tuple(context_path),
                                   row.get("row_number")))
            else:
                path = ()
                unresolved_rows += 1
                verification_source = "none"
                review_reason = ("模块归属未确认：本行无分组路径、模块单元格为空，"
                                 "且片段延续未确认——不自造模块")
                issues.append(review_reason)

            if path:
                _register_module(
                    modules, path, table_id=fragment["table_id"], page=page,
                    row_start=row.get("row_number"), row_end=row.get("row_number"),
                    inheritance="cell" if verification_source != "none" else "pending",
                    evidence={"module_cell": module_cell or None,
                              "group_path": list(cell_path),
                              "fragment_continuation": fragment.get("continuation")},
                    review_status="verified" if verification_source != "none" else "pending")

            credits, credits_state = _decimal(_cell_value(row, headers.get("credits")))
            total_hours, _ = _decimal(_cell_value(row, headers.get("hours_total")))
            theory_hours, _ = _decimal(_cell_value(row, headers.get("hours_theory")))
            lab_hours, _ = _decimal(_cell_value(row, headers.get("hours_lab")))
            practice_hours, _ = _decimal(_cell_value(row, headers.get("hours_practice")))
            semester_raw = normalize_label(_cell_value(row, headers.get("semester")))
            required_raw = normalize_label(_cell_value(row, headers.get("required")))
            nature = normalize_label(_cell_value(row, headers.get("nature"))) or None
            category_value = normalize_label(_cell_value(row, headers.get("category"))) or None

            if credits_state != "specified":
                issues.append(f"学分状态={credits_state}")

            review_status = "verified" if verification_source != "none" else "pending"
            if credits_state != "specified":
                review_status = "pending"
                review_reason = (review_reason + "；" if review_reason else "") + \
                    f"学分状态={credits_state}，不能作为确定学分使用"

            entry = {
                "course_code": code,
                "course_name": name,
                "course_category": category_value,
                "course_nature": nature,
                "required_raw": required_raw or None,
                "is_required": _required_flag(required_raw),
                "credits": credits,
                "credits_state": credits_state,
                "total_hours": total_hours,
                "theory_hours": theory_hours,
                "experiment_hours": lab_hours,
                "practice_hours": practice_hours,
                "semester_raw": semester_raw or None,
                "offering_department": normalize_label(
                    _cell_value(row, headers.get("department"))) or None,
                "module_path": list(path),
                "table_id": fragment["table_id"],
                "row_id": row.get("row_id"),
                "source_page": page,
                "raw_cells": {
                    "module": module_cell or None,
                    "course_category": category_value,
                    "course_nature": nature,
                    "required": required_raw or None,
                    "credits": normalize_label(_cell_value(row, headers.get("credits"))),
                    "semester": semester_raw or None,
                },
                "review_status": review_status,
                "verification_source": verification_source,
                "review_reason": review_reason,
                "issues": issues,
                "terms": parse_semester(semester_raw),
            }

            # ---- 微行距 PDF 同码子行合并 ----
            # 一门课占 2-4 个物理子行时，代码/名称/类别单元格被格线竖切成碎片，
            # 相邻子行各持半截（名称「写作与沟通2(批判性思」+「维)」、类别
            # 「通识必」+「修」）。同码且行距 ≤3 的相邻子行=同一门课的碎片：
            # 文本字段"不同则拼接"（相同说明是 rowspan 整格复制，保单份），
            # 数值字段取首个非空。合并只认本片段内的前一行，不跨片段/跨页。
            if (courses and len(courses) > fragment_course_start
                    and courses[-1]["course_code"] == code
                    and last_course_row is not None
                    and row.get("row_number") is not None
                    and row["row_number"] - last_course_row <= 3):
                prev_c = courses[-1]
                for key in ("course_name", "course_category", "course_nature"):
                    pv, nv = prev_c.get(key), entry.get(key)
                    if pv and nv and pv != nv:
                        prev_c[key] = pv + nv
                if not prev_c.get("required_raw") and entry.get("required_raw"):
                    prev_c["required_raw"] = entry["required_raw"]
                    prev_c["is_required"] = entry["is_required"]
                if not prev_c.get("semester_raw") and entry.get("semester_raw"):
                    prev_c["semester_raw"] = entry["semester_raw"]
                    prev_c["terms"] = entry["terms"]
                if prev_c.get("credits") is None and entry.get("credits") is not None:
                    prev_c["credits"] = entry["credits"]
                    prev_c["credits_state"] = entry["credits_state"]
                for hkey in ("total_hours", "theory_hours", "experiment_hours",
                             "practice_hours"):
                    if prev_c.get(hkey) is None and entry.get(hkey) is not None:
                        prev_c[hkey] = entry[hkey]
                if not prev_c.get("offering_department") and entry.get("offering_department"):
                    prev_c["offering_department"] = entry["offering_department"]
                duplicate_course_rows += 1
            else:
                courses.append(entry)
            last_course_row = row.get("row_number")

        # ---- 跨页候选判定（证据优先，判不了就留空）----
        fragment_courses = courses[fragment_course_start:]
        categories = {c["course_category"] for c in fragment_courses
                      if c.get("course_category")}
        for index, inferred, cand_row in candidates:
            if index >= len(courses):
                # 该候选行是同码碎片子行，已合并进前一课程行，无需单独判定
                continue
            course = courses[index]
            deepest = inferred[-1] if inferred else ""
            category = course.get("course_category")
            closed_by_note = (first_note_row is not None and cand_row is not None
                              and cand_row > first_note_row)
            if category and category == deepest:
                accepted, source = True, "category_match"
            # 候选行在本页首条备注之后 → 上一模块已随备注收尾（备注即块界），
            # 备注下方"标签还没竖排出现"的行属于下一个模块，不跨备注继承。
            # 类别闸两种放行：①片段类别同质（原口径）；②候选类别 = 上一块
            # 末行课程类别（微行距碎片版面：同一块跨页延续，类别碎片一致）。
            elif (not closed_by_note and inherited and inherited.get("open")
                  and (len(categories) <= 1
                       or (category and inherited.get("category")
                           and category == inherited["category"]))):
                accepted, source = True, "continued_merged_cell"
            else:
                accepted, source = False, "none"

            if accepted:
                course["module_path"] = list(inferred)
                course["review_status"] = ("verified" if course["credits_state"] == "specified"
                                           else "pending")
                course["verification_source"] = source
                course["review_reason"] = (
                    f"跨页归属依据={source}；上一片段末行={(inherited or {}).get('last_row')}"
                    f"，模块块延续到页末={(inherited or {}).get('open')}")
                _register_module(
                    modules, inferred, table_id=fragment["table_id"], page=page,
                    row_start=None, row_end=None, inheritance="inherited_across_page",
                    evidence={"inferred_path": list(inferred), "source": source,
                              "previous_table_id": (inherited or {}).get("table_id"),
                              "previous_last_row": (inherited or {}).get("last_row")},
                    review_status="verified")
                inherited_verified += 1
            else:
                if closed_by_note:
                    reason = ("候选行位于本片段首条备注行之后：上一模块已随备注收尾，"
                              "不跨备注继承模块")
                elif inherited and not inherited.get("open"):
                    reason = "上一片段末尾模块为单行标记（rowspan=1），不覆盖续页行"
                elif category and len(categories) > 1:
                    prev_cat = (inherited or {}).get("category")
                    extra = (f"，且与上一模块末行类别「{prev_cat}」不同"
                             if prev_cat else "")
                    reason = (f"课程类别「{category}」与本片段其他行不一致{extra}，"
                              f"继承模块「{deepest}」不能确定")
                else:
                    reason = "无可用的续页证据（片段未确认延续或上一片段无模块）"
                course["module_path"] = []
                course["review_status"] = "pending"
                course["verification_source"] = "none"
                course["review_reason"] = (f"跨页归属未确认：{reason}；"
                                           f"当前推断={' / '.join(inferred) or '无'}")
                course["issues"].append("模块归属未确认：跨页证据不足")
                inherited_pending += 1
                unresolved_rows += 1

        # ---- 记录本片段末尾的模块块状态（供下一片段判断能否继承）----
        local_path = None
        local_category = None
        for course in reversed(fragment_courses):
            if course["module_path"]:
                local_path = tuple(course["module_path"])
                local_category = course.get("course_category") or None
                break
        if local_path:
            last_row = max((r.get("row_number") or 0) for r in rows) if rows else None
            last_block = {
                "path": local_path,
                "open": _block_open_at_end(table, local_path[-1], last_row),
                "last_row": last_row,
                "table_id": fragment["table_id"],
                # ★ 末块最后一门课的类别：微行距版面把「通识必修」竖切成
                #   「通识必」等碎片，跨页候选行与上一块末行课程**同类别**
                #   = 同一块延续的证据（片段内类别混杂不再一票否决）。
                "category": local_category,
            }
        elif fragment.get("continuation") == "unconfirmed":
            last_block = None


    # 规则也可能写在表外正文（同节 text 块），按"含 CET-4 说明"识别，原文必留
    rules.extend(_extract_prose_rules(units, marks, document_id=document_id,
                                      version_id=version_id))
    # 同一方案内规则去重：按 rule_type 分组、原文长度降序保留"非子串"者，
    #   完整原文存活，同文重复全部折叠。
    rules = _dedupe_rules(rules)

    return {
        "plan": {
            **identity,
            "document_id": document_id,
            "version_id": version_id,
            "plan_version": version_id,
            "source_page": 1,
            "review_status": "pending",
        },
        "modules": list(modules.values()),
        "courses": courses,
        "statistics": statistics,
        "rules": rules,
        "fragments": fragment_report,
        "counts": {
            "courses": len(courses),
            "modules": len(modules),
            "statistics": len(statistics),
            "rules": len(rules),
            "pseudo_requirement_rows": pseudo_rows,
            "unknown_code_rows": unknown_code_rows,
            "duplicate_course_rows": duplicate_course_rows,
            "unresolved_module_courses": unresolved_rows,
            "inherited_verified": inherited_verified,
            "inherited_pending": inherited_pending,
            "verified_courses": sum(1 for c in courses
                                    if c["review_status"] == "verified"),
            "pending_courses": sum(1 for c in courses
                                   if c["review_status"] != "verified"),
        },
        "generated_at": _now(),
    }



def _classify_scope(module_path, amount, plan_total, groups, position, fragment_credits):
    """要求作用范围：有显式模块证据优先；其次总学分；再次整表；否则 unknown。"""
    if module_path:
        return "module", "verified", "备注带模块分组/行内分组/文本点名模块"
    if amount is not None and plan_total is not None and amount == plan_total:
        return "plan", "verified", (
            f"数值 {amount} 等于封面总学分 {plan_total}；{position}")
    if not groups:
        return "table", "pending", (
            f"整张表没有模块单元格，要求只能界定到表；{position}")
    return "unknown", "pending", (
        f"{position}；数值 {amount if amount is not None else '—'} 与本片段课程学分合计 "
        f"{fragment_credits} 不相等，原表未给出作用范围")


def _extract_statistics(table, headers, labels, page):
    """官方统计：按列名映射数字，原样保存；行标签来自分组路径。"""
    out = []
    label_by_header = {h.get("header_id"): normalize_label(h.get("label"))
                       for h in table.get("headers") or []}
    for row in table.get("rows") or []:
        values = {}
        for header_id, label in label_by_header.items():
            target = next((key for prefix, key in _STAT_HEADERS.items()
                           if label.startswith(prefix)), None)
            if not target:
                continue
            amount, state = _decimal(_cell_value(row, header_id))
            values[target] = amount if state == "specified" else None
        if not values:
            continue
        path = list(_row_path(row, labels))
        out.append({
            "category_path": path,
            "course_nature": normalize_label(_cell_value(row, headers.get("nature"))) or None,
            "reported_hours": values.get("reported_hours"),
            "hours_percentage": values.get("hours_percentage"),
            "reported_credits": values.get("reported_credits"),
            "credits_percentage": values.get("credits_percentage"),
            "table_id": table.get("table_id"),
            "row_id": row.get("row_id"),
            "source_page": page,
            "review_status": "pending",
        })
    return out


def _dedupe_rules(rules: list) -> list:
    """同一 (rule_type) 内按原文去重：保留最长的非子串原文（同文/行切片折叠）。

    同文规则可能在多个正文块重复出现。归一化（NFKC + 断行合并）后做子串
    测试，避免全半角/换行变体漏网。
    """
    kept: list = []
    for rule in sorted(rules, key=lambda r: -(len(r.get("raw_text") or ""))):
        text = normalize_label(rule.get("raw_text") or "")
        same_type = [k for k in kept if k.get("rule_type") == rule.get("rule_type")]
        if text and any(text in normalize_label(k.get("raw_text") or "")
                        for k in same_type):
            continue
        kept.append(rule)
    kept.sort(key=lambda r: ((r.get("source_page") or 0), str(r.get("note_id"))))
    return kept



def _extract_prose_rules(units, marks, *, document_id, version_id):
    """表外正文里的规则原文（同一识别口径：含 CET-4 / 四级 说明）。"""
    out = []
    for unit in units:
        if unit.get("entity_type") != "text":
            continue
        text = (unit.get("text") or "").strip()
        if not text or ("CET-4" not in text and "四级" not in text):
            continue
        if len(text) < 20:
            continue
        span = unit.get("source_span") or [0, 0]
        out.append({
            "rule_type": "cet4_course_recognition",
            "title": "大学英语四级（CET-4）修读说明（正文）",
            "raw_text": text,
            "structured_rule": None,
            "referenced_policy": _quoted_policy(text),
            "module_path": [],
            "table_id": None,
            "note_id": unit.get("chunk_id"),
            "source_page": page_at(marks, int(span[0])),
            "document_id": document_id,
            "version_id": version_id,
            "review_status": "pending",
        })
    return out


def _quoted_policy(text):
    """只保存原文里明确引用的政策文件名，不猜测外部文件内容。"""
    match = re.search(r"《([^》]{4,60})》", text or "")
    return match.group(1) if match else None
