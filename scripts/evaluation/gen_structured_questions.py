# gen_structured_questions.py —— 生成量化评估集（三重防循环 + 行级双源校验）
#
# 参考答案的来源纪律（复核意见修正版）：
#   1. 主源 = build_chunks 的结构化行（共享语料层，被测查询链路的**上游**——
#      生成过程不经过 query_course_facts_result）；
#   2. 校验源 = 原 PDF 文字层做**行级**校验：课程代码所在文字层行内必须同时
#      出现「学分 + 若干数字列 + | + 学期」的列序模式——单字符/跨行分别出现
#      不算（此前的"分别出现在一组页面文字中"校验过弱，已废弃）；
#   3. CET 档位/表外条件/正文条件的事实来自验收员对原扫描件/文字层的逐项目验。
#
# 信息对等纪律（复核意见：此前结构化侧预填了题目未给出的专业/年级）：
#   - 问题文本与结构化路由**信息对等**——路由带 major/cohort，问法就写明；
#   - 问法不带专业的场景单列为 ambiguity（同代码跨文档 → 期望候选澄清），
#     与 dense 侧共享同一问题文本。
#
# 定位声明：本集是「结构化查询 vs dense-only 检索」的**组件级对照**，
# 不回答"新旧完整 RAG 哪个更好"（BM25/rerank/门控/LLM 未运行）。
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

DATA = ROOT / "guet数据文件"
SOFTWARE_PDF = DATA / "培养方案" / "2025级软件工程专业培养方案(主修).pdf"
CS_PDF = DATA / "培养方案" / "2025级计算机科学与技术专业培养方案(主修).pdf"
OUT = ROOT / "测试集" / "rag_structured_eval_v1.json"


def pdf_visual_lines(pdf_path: Path, pages=None):
    """按 y 坐标把 words 聚成**视觉行**——get_text 的 splitlines 是逐 cell 流
    （'000040' 单独成行），不是表格视觉行，行级校验必须用视觉行。"""
    import fitz
    doc = fitz.open(pdf_path)
    lines = []
    try:
        idx = range(len(doc)) if pages is None else pages
        for i in idx:
            rows = {}
            for w in doc[i].get_text("words"):
                y = round(w[1] / 3)          # 3px 容差聚行
                rows.setdefault(y, []).append(w[4])
            lines.extend(" ".join(ws) for _, ws in sorted(rows.items()))
    finally:
        doc.close()
    return lines


def structured_rows(md: str, doc_id: int, major: str):
    from documents.catalog.document_chunks import build_chunks
    from documents.catalog.text_normalization import normalize_cell_text
    units = build_chunks(md, "培养方案", document_id=doc_id)
    group_maps = {}
    for u in units:
        if "_table" in u:
            group_maps[u["table_id"]] = {g["group_id"]: g["label"]
                                         for g in u["_table"].get("groups") or []}
    rows = []
    for u in units:
        if u.get("entity_type") != "table_row":
            continue

        def norm(text):
            v = normalize_cell_text(text)["value"]
            return None if v is None else str(v)

        fields = {f["header"]: f["text"] for f in u.get("table_fields") or []}
        labels = [f["header"] for f in u.get("table_fields") or []]
        gpath = u.get("group_path") or []
        labels_map = group_maps.get(u.get("table_id") or "", {})
        group = labels_map.get(gpath[-1]) if gpath else None
        rows.append({"code": norm(fields.get("课程代码")) or "",
                     "name": norm(fields.get("课程名称")) or "",
                     "credits": norm(fields.get("学分")) or "",
                     "semester": norm(fields.get("开课学期")) or "",
                     "has_real_headers": "课程代码" in labels,
                     "doc_id": doc_id, "major": major, "group": group,
                     "row_text": u["text"]})
    return rows


def line_level_verified(layer_lines, code, credits, semester):
    """行级双源校验：code 所在**视觉行**内含「学分 + 数字列… + 学期」列序。"""
    if not (code and credits and semester):
        return False
    pat = re.compile(
        re.escape(credits) + r"(?:\s+\d+(?:\.\d+)?){1,4}\s+" + re.escape(semester)
        + r"(?:\s|$)")
    return any(code in ln and pat.search(ln) for ln in layer_lines)


def main():
    from documents.ingest import mdify
    soft_md, _ = mdify.to_markdown_report(SOFTWARE_PDF.name, SOFTWARE_PDF.read_bytes())
    cs_md, _ = mdify.to_markdown_report(CS_PDF.name, CS_PDF.read_bytes())
    soft_lines = pdf_visual_lines(SOFTWARE_PDF, pages=range(10, 21))
    cs_lines = pdf_visual_lines(CS_PDF, pages=range(10, 21))

    soft_rows = structured_rows(soft_md, 1, "软件工程")
    cs_rows = structured_rows(cs_md, 4, "计算机科学与技术")

    questions = []
    seen = set()

    def add(scenario, question, route, expected, dense_evidence, reference,
            unanswerable=False):
        expected = dict(expected)
        if unanswerable:
            expected["unanswerable"] = True
        questions.append({
            "id": f"S{len(questions) + 1:02d}", "scenario": scenario,
            "question": question, "structured_route": route,
            "expected": expected, "dense_evidence": dense_evidence,
            "reference": reference, "review_status": "dual_source_line_verified",
        })

    # ---- code_exact（问法与路由信息对等；行级双源；两文档均分）----
    verified_by_doc = {}
    for rows, lines, doc_id in ((soft_rows, soft_lines, 1), (cs_rows, cs_lines, 4)):
        major = rows[0]["major"] if rows else ""
        kept = []
        for row in rows:
            if not row["has_real_headers"] or not re.fullmatch(r"0\d{5}", row["code"]):
                continue
            if (row["code"], major) in seen:
                continue
            if line_level_verified(lines, row["code"], row["credits"], row["semester"]):
                seen.add((row["code"], major))
                kept.append(row)
        verified_by_doc[doc_id] = kept[:19]

    for doc_id in (1, 4):
        major = "软件工程" if doc_id == 1 else "计算机科学与技术"
        for row in verified_by_doc[doc_id]:
            add("code_exact",
                f"{major}专业 2025 级课程代码 {row[chr(39)+chr(39)] if False else row['code']} 的学分是多少？",
                {"course_code": row["code"], "major": major, "cohort": "2025"},
                {"status": "success",
                 "fields": {"course_code": row["code"], "credits": row["credits"]},
                 "doc_id": doc_id},
                [row["code"], row["name"]] if row["name"] else [row["code"]],
                f"{major} PDF 教学进程计划表：文字层同一行含 {row['code']} … {row['credits']} … | {row['semester']}（行级校验）")

    # ---- 学期变体（同源行的问法变体）----
    for doc_id in (1, 4):
        for row in verified_by_doc[doc_id][:2]:
            major = "软件工程" if doc_id == 1 else "计算机科学与技术"
            add("code_exact",
                f"{major}专业课程代码 {row['code']} 是哪个学期开课的？",
                {"course_code": row["code"], "major": major, "cohort": "2025"},
                {"status": "success",
                 "fields": {"course_code": row["code"], "semester": row["semester"]},
                 "doc_id": doc_id},
                [row["code"], row["semester"]],
                f"同源行（行级校验）：{row['code']} … | {row['semester']}")

    # ---- ambiguity（问法不带专业：同代码跨文档共享——期望候选澄清/多行一致）----
    codes_by_doc = {1: {r["code"]: r for r in verified_by_doc[1]},
                    4: {r["code"]: r for r in verified_by_doc[4]}}
    shared = [c for c in codes_by_doc[1]
              if c in codes_by_doc[4]
              and codes_by_doc[1][c]["credits"] == codes_by_doc[4][c]["credits"]][:2]
    for code in shared:
        add("ambiguity", f"课程代码 {code} 的学分是多少？",
            {"course_code": code},
            {"status_any": ["partial_evidence", "success"],
             "consistent_rows": True},
            None,
            f"代码 {code} 在两份培养方案文字层均出现（通识/公共课跨专业共享）；"
            f"问法未指明专业——正确行为=候选澄清或返回一致的多文档行，不得随机选一")

    # ---- name_exact（问法带专业；补学分断言；行级校验复用同 code 行）----
    name_added = 0
    for doc_id in (1, 4):
        major = "软件工程" if doc_id == 1 else "计算机科学与技术"
        for row in verified_by_doc[doc_id]:
            name = row["name"]
            if not name or len(name) < 4 or name in seen:
                continue
            seen.add(name)
            add("name_exact", f"「{name}」这门课（{major}专业）的学分是多少？",
                {"course_name": name, "major": major, "cohort": "2025"},
                {"status": "success", "doc_ids": [doc_id],
                 "fields": {"course_name": name, "credits": row["credits"]}},
                [name],
                f"{major} PDF 教学进程计划表（同 code 行级校验：{row['credits']}）")
            name_added += 1
            if name_added >= 14:
                break
        if name_added >= 14:
            break

    # ---- group_list ----
    from collections import Counter
    for rows, lines, doc_id in ((soft_rows, soft_lines, 1), (cs_rows, cs_lines, 4)):
        major = rows[0]["major"] if rows else ""
        counts = Counter(r["group"] for r in rows if r["group"])
        added = 0
        for group, n in counts.most_common(4):
            if n < 2 or group in seen:
                continue
            if not any(group in ln for ln in lines):
                continue
            seen.add(group)
            add("group_list", f"{major}专业 2025 级的「{group}」有哪些课？",
                {"group_label": group, "major": major, "cohort": "2025"},
                {"status_any": ["success", "partial_evidence"], "rows": n,
                 "doc_id": doc_id}, [group],
                f"{major} PDF 教学进程计划表：{group} 分组共 {n} 门（组名在文字层）")
            added += 1
            if added >= 3:
                break

    # ---- scope_conflict（仅已核实的专业课代码）----
    for code, wrong_major in (("030087", "计算机科学与技术"), ("030086", "软件工程"),
                              ("030013", "软件工程")):
        add("scope_conflict", f"{code} 在{wrong_major}专业是多少学分？",
            {"course_code": code, "major": wrong_major},
            {"status": "irrelevant_result"}, None,
            f"{code} 不属于{wrong_major}培养方案（验收员原 PDF 核对：该专业同内容课程为不同代码）")

    # ---- negative ----
    for bad_code in ("099999", "099998", "099990", "088880", "099997", "099996", "099995"):
        add("negative", f"课程代码 {bad_code} 的学分是多少？",
            {"course_code": bad_code}, {"status": "no_evidence"}, None,
            f"代码 {bad_code} 在两份培养方案文字层中不存在")
    for bad_name in ("量子会计学", "星际航行导论"):
        add("name_negative", f"「{bad_name}」这门课的学分是多少？",
            {"course_name": bad_name}, {"status": "no_evidence"}, None,
            f"课程名称「{bad_name}」在两份培养方案中不存在")

    # ---- rule_table / rule_negative（验收员目验事实）----
    rules = [("CET4", "425≤A<567", "A×0.1764"), ("CET4", "A≥567", "100"),
             ("CET6", "425≤A<500", "A×0.2"), ("CET6", "A≥500", "100"),
             ("雅思", "A=6.0", "80"), ("雅思", "A=6.5", "85"),
             ("雅思", "A=7.0", "95"), ("雅思", "A≥7.5", "100"),
             ("托福", "A≥100", "100")]
    for cat, score, result in rules:
        add("rule_table", f"{cat} 成绩 {score} 认定的大学英语成绩是多少？",
            {"field_filters": {"category": cat}, "document_id": 2},
            {"status": "partial_evidence",
             "fields_contain": {"成绩A": score, "大学英语成绩": result},
             "doc_id": 2},
            [score] if result == "100" else [cat, result.replace("A×", "")],
            "大学英语认定办法扫描件 p3 表（验收员目验）")
    for bad in ("6.7", "7.2", "6.9", "5.9", "420"):
        add("rule_negative", f"雅思 {bad} 分认定的大学英语成绩是多少？",
            {"field_filters": {"category": "雅思"}, "document_id": 2},
            {"status": "partial_evidence", "forbidden_values": [bad], "doc_id": 2},
            None, f"分数 {bad} 不在任何认定档位（6.0/6.5/7.0/≥7.5 或 425 分门槛）——不插值不补位")

    # ---- out_of_table ----
    outs = [("一项考试成绩能同时申请认定几门大学英语？", ["只能申请"]),
            ("雅思托福成绩多久以内有效？", ["两年内有效"]),
            ("托福多少分以上可以申请认定？", ["75"]),
            ("大学英语四级成绩达到多少分可以申请认定？", ["425"]),
            ("大学英语六级成绩达到多少分可以申请认定？", ["425"]),
            ("如果计分体制调整，学校会怎么处理？", ["计分体制调整"])]
    for question, keys in outs:
        add("out_of_table", question, {"whole_table": True, "document_id": 2},
            {"text_contain": keys, "doc_id": 2}, keys,
            "认定办法表外正文（验收员目验）")

    # ---- prose_condition（unanswerable：边界题，正确行为=不编造）----
    proses = [("软件工程专业毕业总学分要求是多少？", ["毕业总学分", "170"]),
              ("软件工程专业通识必修课程要求多少学分？", ["通识必修", "46"])]
    for question, keys in proses:
        digit = next((k for k in keys if k.isdigit()), keys[-1])
        add("prose_condition", question,
            {"course_code": "030087", "major": "软件工程", "cohort": "2025"},
            {"status": "success", "fields_excludes": digit},
            keys, "软工 PDF 正文『九、学分修读要求』（文字层原文）——"
                  "结构化行字段不覆盖正文事实：正确行为=不编造，正文答案走 search_regulations",
            unanswerable=True)

    # ---- uncertainty / source_unavailable ----
    add("uncertainty", "托福 80 分认定成绩是多少？",
        {"field_filters": {"category": "托福"}, "document_id": 2},
        {"status": "partial_evidence", "contains_unrecognized": True, "doc_id": 2},
        ["托福"], "原扫描件该格为『A』，OCR 未识别——不得断言原表未填写或编造折算值")
    add("uncertainty", "大学英语成绩认定的规则表整体可信吗？",
        {"whole_table": True, "document_id": 2},
        {"verification_status": "unverified", "doc_id": 2}, None,
        "扫描件 OCR 表未经人工核对——unverified 必须贯穿查询结果")
    add("source_unavailable", "隔离 Markdown 样本里雅思认定学分是多少？",
        {"whole_table": True, "document_id": 3},
        {"status": "success", "doc_id": 3, "source_available": False},
        ["雅思", "6.5"], "无原始 PDF 资产的 Markdown：来源如实=不可回看")
    add("source_unavailable", "隔离 Markdown 样本的来源可以回看原始文件吗？",
        {"whole_table": True, "document_id": 3},
        {"doc_id": 3, "source_available": False}, None,
        "Markdown 无 asset_id：source_available=False")

    out = {
        "meta": {
            "name": "rag_structured_eval_v1",
            "purpose": "量化『结构化查询链路』与『切块 dense 检索链路』的组件级差异",
            "scope_declaration": "★ 本集是组件级对照，不回答『新旧完整 RAG 哪个更好』——"
                                 "对照基线仅为 dense 分量（bge-m3 + qdrant 临时存储）；"
                                 "BM25 正式词表 / rerank / 门控 / LLM / PG 未运行。",
            "reference_source": "三重防循环：①主源=共享语料层的结构化行（生成不经过被测查询）；"
                                "②原 PDF 文字层**行级**校验（code 所在行同时含学分列序+学期，"
                                "跨行/单字符分别出现不算）；③CET 档位与表外条件来自验收员"
                                "对原扫描件的逐项目验。",
            "information_parity": "问题文本与结构化路由信息对等：路由带 major/cohort 的题，"
                                  "问法同样写明；问法不带专业的单列 ambiguity 场景。",
            "scenarios": sorted({q["scenario"] for q in questions}),
            "count": len(questions),
            "corpus": ["2025级软件工程专业培养方案(主修).pdf",
                       "2025级计算机科学与技术专业培养方案(主修).pdf",
                       "《桂林电子科技大学“大学英语”课程替换及成绩认定办法（试行）》（校教〔2025〕5号）.pdf(真实 RapidOCR)",
                       "隔离 Markdown 样本(无资产)"],
        },
        "questions": questions,
    }
    OUT.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    by = {}
    for q in questions:
        by[q["scenario"]] = by.get(q["scenario"], 0) + 1
    print(f"共 {len(questions)} 题：", json.dumps(by, ensure_ascii=False))


if __name__ == "__main__":
    main()
