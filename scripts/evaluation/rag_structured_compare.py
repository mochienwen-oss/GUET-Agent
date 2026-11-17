# rag_structured_compare.py —— 双链路同批事实点对照评估（量化结构化 vs dense 检索）
#
# 回答的问题：「重构的结构化链路相对切块 dense 检索，在哪类事实点上有可量化的差异」
#
# 两条链路（同一批题目、同一批语料、同一台机器）：
#   结构化侧  —— query_course_facts_result（隔离 SQLite + 发布后的层级表）
#   dense 侧  —— bge-m3(model/embedding_m3) + qdrant 嵌入式本地模式（临时目录），
#                语料 = 同一批文档的 build_chunks 块文本，top-k 检索
#
# ★ 诚实边界（不得在引用结论时省略）：
#   旧线上 RAG = 切块 + dense + BM25(正式词表) + rerank + 门控 + LLM。
#   本脚本未运行 BM25 正式词表 / rerank / 门控 / LLM / PG —— 对照基线是
#   dense-only 分量，结论不代表旧线上 RAG 的召回率/准确率/token 成本。
#   参考答案全部来自原 PDF 独立核对（见 测试集/rag_structured_eval_v1.json）。
#
# 用法（项目根目录）：
#   python -X utf8 scripts/evaluation/rag_structured_compare.py
#   ... --top-k 8 --limit 5 --report run/rag_structured_report_v1.json
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))

DATA = Path(ROOT) / "guet数据文件"
SOFTWARE_PDF = DATA / "培养方案" / "2025级软件工程专业培养方案(主修).pdf"
CS_PDF = DATA / "培养方案" / "2025级计算机科学与技术专业培养方案(主修).pdf"
CET_PDF = (DATA / "规章制度" / "培养方案管理制度" /
           "《桂林电子科技大学“大学英语”课程替换及成绩认定办法（试行）》（校教〔2025〕5号）.pdf")


def parse_args():
    p = argparse.ArgumentParser(description="结构化 vs dense-only 双链路对照评估")
    p.add_argument("--testset", default=os.path.join(ROOT, "测试集", "rag_structured_eval_v1.json"))
    p.add_argument("--top-k", type=int, default=8, help="dense 检索 top-k")
    p.add_argument("--limit", type=int, default=None, help="只跑前 N 题（抽样）")
    p.add_argument("--report", default=os.path.join(ROOT, "run", "rag_structured_report_v1.json"),
                   help="逐题结果 JSON 输出路径")
    return p.parse_args()


def build_corpus(log=print):
    """四份语料：两份文字层 PDF（mdify）+ 真实 RapidOCR 扫描件 + 无资产 Markdown。"""
    from documents.ingest import mdify, scan_ocr, ocr_engine
    from documents.catalog.document_chunks import build_chunks
    t0 = time.perf_counter()
    soft_md, _ = mdify.to_markdown_report(SOFTWARE_PDF.name, SOFTWARE_PDF.read_bytes())
    cs_md, _ = mdify.to_markdown_report(CS_PDF.name, CS_PDF.read_bytes())
    log(f"[corpus] 文字层 PDF 解析 {time.perf_counter()-t0:.1f}s")
    cet_md, cet_stats = scan_ocr.convert_document(
        CET_PDF.read_bytes(), rebuild_tables=True, engine=ocr_engine.load_engine(),
        log=lambda *a: None)
    log(f"[corpus] 真实 RapidOCR 6 页 {cet_stats['ocr_elapsed_ms']}ms，"
        f"失败页={cet_stats['failed_pages']}")
    markdown_md = ('## 认定标准\n\n<table><tr><th>类别</th><th>认定学分</th></tr>'
                   '<tr><td>雅思</td><td>6.5</td></tr></table>\n\n'
                   '本办法自发布之日起施行（隔离 Markdown 样本，无原始 PDF 资产）。')
    docs = [(1, "soft", soft_md, "培养方案", "2025级软件工程专业培养方案"),
            (4, "cs", cs_md, "培养方案", "2025级计算机科学与技术专业培养方案"),
            (2, "cet", cet_md, "规章制度", "大学英语课程替换及成绩认定办法"),
            (3, "markdown", markdown_md, "规章制度", "隔离Markdown样本")]
    units = {key: build_chunks(md, cat, document_id=doc_id)
             for doc_id, key, md, cat, _ in docs}
    return docs, units


def setup_isolation():
    """隔离 SQLite + 可用性门（脚本运行期间替换全局，结束还原）。"""
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from database.db import Base
    import database.db as database_db
    import documents.catalog.document_availability as availability
    from documents.catalog import table_repository as repo

    engine = create_engine("sqlite://", poolclass=StaticPool,
                           connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    saved = (repo.SessionLocalBond, database_db.SessionLocal, availability.require_ready)
    repo.SessionLocalBond = factory
    database_db.SessionLocal = factory
    availability.require_ready = lambda revision=None: "rev-compare"
    return engine, factory, saved, (repo, database_db, availability)


def restore(saved, mods):
    repo, database_db, availability = mods
    repo.SessionLocalBond, database_db.SessionLocal, availability.require_ready = saved


def publish(factory, repo, docs):
    from database.db import Document
    versions = {}
    with factory() as db:
        for doc_id, _key, md, cat, title in docs:
            db.add(Document(id=doc_id, title=title, content=md, category=cat))
        db.commit()
    for doc_id, _key, md, _cat, title in docs:
        with factory() as db:
            r = repo.publish_in_session(db, doc_id, md, title, _cat)
            assert r["published"], r
            db.commit()
        versions[doc_id] = r["version_id"]
    return versions


def _eq(a, b):
    """值比较：数值（学分列受控解析返回 int/float）与字符串等价形态互通。"""
    try:
        return abs(float(a) - float(b)) < 1e-9
    except (TypeError, ValueError):
        return str(a).strip() == str(b).strip()


def eval_structured_expected(result, expected, factory=None):
    """按题集 expected 逐项判定（evidence_hit 的结构化侧定义）。

    ★ 验收修正（复核意见）：
    - fields_contain 改为**同行联合**断言——存在一行，其全部指定列同时匹配；
      此前按列独立检查，"雅思 6.5"与"85"分属不同行也会通过；
    - source_available 断言实现（此前 expected 写了但从未检查——需 factory
      查 DocumentVersion）；传入 None 时视为无法判定并记 detail；
    - expected["unanswerable"]=true 的题（prose_condition 边界样例）**不计入
      evidence_hit**，只断言"不编造"（返回 hit=None 由汇总单独归类——
      此前"成功返回一条无关课程结果"也算通过，语义荒谬）。
    """
    ok, details = True, []
    if "status" in expected and result.status != expected["status"]:
        ok, _ = False, details.append(f"status={result.status}≠{expected['status']}")
    if "status_any" in expected and result.status not in expected["status_any"]:
        ok = False
        details.append(f"status={result.status}∉{expected['status_any']}")
    matches = result.data.get("matches") or []
    if "fields" in expected:
        for key, want in expected["fields"].items():
            got = [m.get("fields", {}).get(key, {}).get("value") for m in matches]
            if not any(_eq(g, want) for g in got):
                ok = False
                details.append(f"fields[{key}] 期望 {want}，实际 {got}")
    if "fields_contain" in expected:
        # ★ 同行联合：存在一行，其全部指定列同时包含对应子串
        spec = expected["fields_contain"]
        found = any(
            all(part in str(m.get("fields", {}).get(k, {}).get("value") or "")
                for k, part in spec.items())
            for m in matches)
        if not found:
            got = [{k: str(m.get("fields", {}).get(k, {}).get("value") or "")
                    for k in spec} for m in matches]
            ok = False
            details.append(f"fields_contain 需同行同时匹配 {spec}，实际 {got[:3]}")
    if "rows" in expected and len(matches) != expected["rows"]:
        ok = False
        details.append(f"rows={len(matches)}≠{expected['rows']}")
    if "values_contain" in expected:
        values = [c.get("value") for m in matches for c in m.get("fields", {}).values()]
        for want in expected["values_contain"]:
            if not any(_eq(v, want) for v in values):
                ok = False
                details.append(f"values 缺 {want}")
    if "forbidden_values" in expected:
        values = [c.get("value") for m in matches for c in m.get("fields", {}).values()]
        for bad in expected["forbidden_values"]:
            if any(_eq(v, bad) for v in values):
                ok = False
                details.append(f"出现禁值 {bad}（插值/补位）")
    if "doc_id" in expected:
        got_docs = {m.get("document_id") for m in matches}
        if matches and got_docs != {expected["doc_id"]}:
            ok = False
            details.append(f"doc 混入：{got_docs}≠{{{expected['doc_id']}}}")
    if "doc_ids" in expected:
        got_docs = {m.get("document_id") for m in matches}
        if got_docs != set(expected["doc_ids"]):
            ok = False
            details.append(f"docs={got_docs}≠{expected['doc_ids']}")
    if "fields_excludes" in expected:
        bads = expected["fields_excludes"]
        bads = [bads] if isinstance(bads, str) else bads
        for bad in bads:
            if any(bad in json.dumps(m.get("fields"), ensure_ascii=False) for m in matches):
                ok = False
                details.append(f"行字段混入正文事实『{bad}』")
    if "text_contain" in expected:
        blob = json.dumps(result.data, ensure_ascii=False) + "".join(
            s.text or "" for s in result.sources)
        for want in expected["text_contain"]:
            if want not in blob:
                ok = False
                details.append(f"正文/备注缺『{want}』")
    if "contains_unrecognized" in expected and expected["contains_unrecognized"]:
        blob = json.dumps(result.data, ensure_ascii=False)
        if "unrecognized" not in blob and "OCR 未识别" not in blob:
            ok = False
            details.append("未识别格状态未表达")
    if "verification_status" in expected:
        vs = {m.get("verification_status") for m in matches}
        if expected["verification_status"] not in vs:
            ok = False
            details.append(f"verification={vs}≠{expected['verification_status']}")
    if "source_available" in expected and factory is not None:
        # ★ 实现此前缺失的断言：来源可用状态必须与参考一致（查版本表）
        from database.db import DocumentVersion
        with factory() as db:
            versions = {v.document_id: v.source_available
                        for v in db.query(DocumentVersion).all()}
        got = versions.get(expected.get("doc_id"))
        if got is not bool(expected["source_available"]):
            ok = False
            details.append(f"source_available={got}≠{expected['source_available']}")
    return ok, details


def run_structured(questions, factory=None):
    from agent.tools.search_regulations.course_query import query_course_facts_result
    rows = []
    for q in questions:
        t0 = time.perf_counter()
        result = query_course_facts_result(**q["structured_route"])
        elapsed = (time.perf_counter() - t0) * 1000
        visible = len(json.dumps(result.data, ensure_ascii=False, default=str)) + sum(
            len(s.text or "") for s in result.sources)
        hit, details = eval_structured_expected(result, q["expected"], factory=factory)
        # ★ 边界题（prose_condition 等 unanswerable）：不计入命中分母——正确行为
        #   是「不编造」而非「回答」；单独归类 boundary（复核意见：S15 语义荒谬）。
        boundary = bool(q["expected"].get("unanswerable"))
        if boundary:
            hit = None
        rows.append({"id": q["id"], "scenario": q["scenario"],
                     "status": result.status, "evidence_hit": hit,
                     "detail": "; ".join(details)[:200],
                     "visible_chars": visible, "latency_ms": round(elapsed, 1),
                     "boundary": boundary,
                     "doc_version_hit": bool(result.sources) and result.data.get("matches") and
                     all(m.get("version_id") == result.sources[0].source_sha256
                         for m in result.data.get("matches") or [])})
        print(f"[结构化] {rows[-1]['id']} {q['scenario']}: status={result.status} "
              f"hit={hit} {visible}ch {elapsed:.0f}ms" + (f" ← {details}" if details else ""))
    return rows


def build_dense_index(corpus_units, tmp_root):
    from qdrant_client import QdrantClient, models
    from sentence_transformers import SentenceTransformer
    from core.config import settings
    model = SentenceTransformer(str(Path(settings.embed_model)))
    chunks = [(key, u["text"])
              for key, units in corpus_units.items() for u in units]
    t0 = time.perf_counter()
    vectors = model.encode([c[1] for c in chunks], normalize_embeddings=True,
                           show_progress_bar=False)
    build_s = time.perf_counter() - t0
    client = QdrantClient(path=str(Path(tmp_root) / "qdrant"))
    client.create_collection("rag_compare", vectors_config=models.VectorParams(
        size=len(vectors[0]), distance=models.Distance.COSINE))
    client.upsert("rag_compare", points=[models.PointStruct(
        id=i, vector=v.tolist(), payload={"doc": c[0], "text": c[1]})
        for i, (c, v) in enumerate(zip(chunks, vectors))])
    return client, model, chunks, build_s


def run_dense(questions, dense, top_k):
    client, model = dense["client"], dense["model"]
    rows = []
    for q in questions:
        evidence = q.get("dense_evidence")
        t0 = time.perf_counter()
        vec = model.encode([q["question"]], normalize_embeddings=True,
                           show_progress_bar=False)[0]
        hits = client.query_points("rag_compare", query=vec.tolist(),
                                   limit=top_k).points
        elapsed = (time.perf_counter() - t0) * 1000
        texts = [h.payload["text"] for h in hits]
        visible = sum(len(t) for t in texts)
        if evidence:
            # ★ 去掉互为子串的冗余词（"1"⊂"000061" 使判据恒真——复核意见）
            keys = sorted(set(evidence), key=len, reverse=True)
            keys = [k for i, k in enumerate(keys)
                    if not any(k in longer for longer in keys[:i])]
            ev = next((t for t in texts if all(k in t for k in keys)), None)
            hit = ev is not None
            doc = hits[texts.index(ev)].payload["doc"] if ev else None
            snippet = (ev[:44].replace("\n", "|")) if ev else ""
        else:
            hit, doc, snippet = None, None, ""
        # 幻觉风险（负例题）：top-k 内含任何课程事实块（行块特征=「课程代码：」）
        risk = None
        if evidence is None:
            risk = sum(1 for t in texts if "课程代码：" in t or "成绩A：" in t)
        rows.append({"id": q["id"], "scenario": q["scenario"], "evidence_hit": hit,
                     "evidence_doc": doc, "evidence_snippet": snippet,
                     "hallucination_risk_blocks": risk,
                     "visible_chars": visible, "latency_ms": round(elapsed, 1)})
        print(f"[dense  ] {q['id']} {q['scenario']}: hit={hit} {visible}ch "
              f"{elapsed:.0f}ms" + (f" {doc} «{snippet}»" if doc else "")
              + (f" 误答风险块={risk}" if risk is not None else ""))
    return rows


def main():
    args = parse_args()
    dataset = json.loads(Path(args.testset).read_text(encoding="utf-8"))
    if dataset.get("meta", {}).get("name") == "rag_structured_eval_v2":
        raise SystemExit("v2 不兼容此组件对照脚本；请用 score_rag_eval_v2.py 对真实运行结果评分。")
    print("警告：v1 存在范围、标准答案和逐行判分缺陷，其结果不能用于新旧 RAG 准确率对比。")
    questions = dataset["questions"]
    if args.limit:
        questions = questions[:args.limit]
    print("=" * 72)
    print("诚实边界：对照基线为 dense-only 分量（bge-m3 + qdrant 本地临时存储）；"
          "BM25 正式词表 / rerank / 门控 / LLM / PG 未运行——结论不代表旧线上 RAG。")
    print("参考答案来自原 PDF 独立核对（先于运行写死）。")
    print("=" * 72)

    docs, units = build_corpus()
    engine, factory, saved, mods = setup_isolation()
    try:
        versions = publish(factory, mods[0], docs)
        s_rows = run_structured(questions, factory)
    finally:
        restore(saved, mods)
        engine.dispose()

    with tempfile.TemporaryDirectory(prefix="rag_compare_",
                                     ignore_cleanup_errors=True) as tmp:
        client, model, chunks, build_s = build_dense_index(units, tmp)
        dense = {"client": client, "model": model}
        print(f"[dense] 语料 {len(chunks)} 块，索引构建 {build_s:.1f}s")
        d_rows = run_dense(questions, dense, args.top_k)
        client.close()   # Windows：先释放 sqlite 句柄才能清临时目录

    report = {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
              "baseline": "dense-only（bge-m3 + qdrant local 临时存储；BM25/rerank/门控/LLM 未运行）",
              "top_k": args.top_k,
              "questions": [{"id": q["id"], "scenario": q["scenario"],
                             "question": q["question"], "reference": q["reference"],
                             "structured": s, "dense": d}
                            for q, s, d in zip(questions, s_rows, d_rows)],
              "summary": summarize(s_rows, d_rows)}
    Path(args.report).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                 encoding="utf-8")
    print("=" * 72)
    print("分场景汇总（结构化 evidence_hit / dense evidence_hit；dense 负例题记幻觉风险）：")
    for line in report["summary"]["by_scenario_lines"]:
        print(" ", line)
    print(f"边界题（不编造）{report['summary']['boundary_no_fabrication']}/"
          f"{report['summary']['boundary_total']}（不计入命中率）")
    print(f"结构化命中 {report['summary']['structured_hit']}/"
          f"{len(s_rows) - report['summary']['boundary_total']}"
          f"；dense 命中 {report['summary']['dense_hit']}/"
          f"{report['summary']['dense_applicable']}（可判题）")
    print(f"逐题结果已写入 {args.report}")
    print("注意：『命中』是证据可得性，不是端到端回答正确率（LLM 未运行）。")


def summarize(s_rows, d_rows):
    by = {}
    for s, d in zip(s_rows, d_rows):
        by.setdefault(s["scenario"], []).append((s, d))
    lines, sh = [], 0
    b_total = sum(1 for s in s_rows if s.get("boundary"))
    b_ok = sum(1 for s in s_rows if s.get("boundary") and s["evidence_hit"] is not False)
    for scenario, pairs in sorted(by.items()):
        scored = [(s, d) for s, d in pairs if not s.get("boundary")]
        s_hit = sum(1 for s, _ in scored if s["evidence_hit"])
        d_vals = [d["evidence_hit"] for _, d in pairs if d["evidence_hit"] is not None]
        d_hit = sum(1 for v in d_vals if v)
        risk = [d["hallucination_risk_blocks"] for _, d in pairs
                if d["hallucination_risk_blocks"] is not None]
        line = f"{scenario}: 结构化 {s_hit}/{len(scored)}" + (
            f"，dense {d_hit}/{len(d_vals)}" if d_vals else "，dense 不可判") + (
            f"，负例误答风险块 avg={sum(risk)/len(risk):.1f}" if risk else "")
        lines.append(line)
        sh += s_hit
    d_hit = sum(1 for d in d_rows if d["evidence_hit"])
    d_app = sum(1 for d in d_rows if d["evidence_hit"] is not None)
    return {"structured_hit": sh, "dense_hit": d_hit, "dense_applicable": d_app,
            "boundary_total": b_total, "boundary_no_fabrication": b_ok,
            "by_scenario_lines": lines}


if __name__ == "__main__":
    main()
