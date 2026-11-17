# audit_bypass_check.py —— 普通 RAG 审核旁路实证（无 LLM，只读隔离库）
#
# 验证目标（Phase 4 收口后真实库复验）：未经审核（pending）的规则，不会因为
# 存在于规则向量索引（curriculum_rules collection）中，就被普通 RAG 链路
# 当作已核实证据使用。
#
# 检查项：
#   A. 前提确认：pending 规则点确实在规则索引里（payload 带 review_status）；
#      主 collection 与规则 collection 的点数（隔离现状）。
#   B. 完整 search_regulations_result（普通检索 + 融合 + 附加）在
#      "pending 规则强匹配问题"下的全部产出：blocks/sources/meta 逐项检查。
#   C. registry 信封 + terminal_retrieval_reply：模型实际收到什么、循环是否会终止。
#   D. search_rules 闸门直查：verified_only=True 下 pending 只计数不返回。
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
TEST_DB = "guet_curriculum_test"
PG_URL_FILE = ROOT / ".env"


def _isolated_url() -> str:
    for line in PG_URL_FILE.read_text(encoding="utf-8").splitlines():
        if line.startswith("DATABASE_URL="):
            return line.split("=", 1)[1].strip().rsplit("/", 1)[0] + "/" + TEST_DB
    raise RuntimeError("DATABASE_URL 未配置")


def main() -> int:
    os.environ["DATABASE_URL"] = _isolated_url()
    sys.path.insert(0, str(BACKEND))
    os.chdir(BACKEND)

    from core.config import settings

    print("== 环境 ==")
    print("DATABASE_URL ->", settings.database_url.rsplit("/", 1)[-1])
    print("主 collection ->", settings.qdrant_collection)

    # ---------- A. 索引前提 ----------
    print("\n== A. 规则索引前提 ==")
    from database.db import SessionLocal
    from agent.tools.search_regulations.scripts.index_ops.postgres_index import PostgresIndex

    session = SessionLocal()
    try:
        index = PostgresIndex(session.get_bind())
        rule_points, _ = index.scroll("curriculum_rules", limit=100)
        print(f"curriculum_rules collection 点数: {len(rule_points)}")
        for point in rule_points:
            payload = point.payload or {}
            print(f"  rule_id={payload.get('rule_id')} plan_id={payload.get('plan_id')} "
                  f"review_status={payload.get('review_status')} kind={payload.get('kind')}")
        try:
            main_points, _ = index.scroll(settings.qdrant_collection, limit=100)
            print(f"主 collection({settings.qdrant_collection}) 点数: {len(main_points)}")
        except Exception as exc:
            print(f"主 collection 不存在/不可滚动: {type(exc).__name__}: {str(exc)[:120]}")
    finally:
        session.close()

    # ---------- B. 完整检索链（pending 规则强匹配问题） ----------
    print("\n== B. search_regulations_result 全链（问题点名计科 + CET-4 规则意图） ==")
    from agent.tools.search_regulations.tool import search_regulations_result

    questions = [
        "计算机科学与技术专业，四级没过的话英语要怎么修？",
        "大学英语四级 CET-4 通过后 英语课程怎么修？",
    ]
    for question in questions:
        result = search_regulations_result(question, source_question=question)
        print(f"\n问题: {question}")
        print(f"  ToolResult.status = {result.status}")
        blocks = result.data.get("blocks") or []
        print(f"  blocks 共 {len(blocks)} 条:")
        for block in blocks:
            keys = {k: block.get(k) for k in
                    ("kind", "verification", "rule_id", "title", "review_flags") if block.get(k) is not None}
            print(f"    - {keys}")
        print(f"  sources 共 {len(result.sources)} 条:")
        for source in result.sources:
            text = (source.text or "").replace("\n", " ")[:60]
            print(f"    - block_type={source.block_type!r} title={source.title!r} text={text!r}")
        meta = result.meta or {}
        interesting = {k: v for k, v in meta.items()
                       if k.startswith("curriculum") or k == "scoped_retrievals"}
        print(f"  meta（curriculum 相关）: {json.dumps(interesting, ensure_ascii=False)[:400]}")

        # 断言：任何 block_type=curriculum_rule 的来源都必须是 verified 语义
        for source in result.sources:
            if source.block_type == "curriculum_rule":
                matched = [b for b in blocks if b.get("kind") == "curriculum_rule"]
                assert matched, "规则来源必须带 verified 规则块"
                assert all(b.get("verification") == "verified" for b in matched), \
                    "curriculum_rule 块只允许 verified"
        print("  ✓ 旁路断言通过：规则语义来源全部 verified")

    # ---------- C. registry 信封 + 循环终止行为 ----------
    print("\n== C. registry 信封与 terminal_retrieval_reply ==")
    from agent.runtime.registry import call
    from agent.runtime.retrieval_reply import terminal_retrieval_reply

    question = questions[0]
    envelope = call("search_regulations", {"query": question}, source_question=question)
    print(f"  信封 status = {envelope['status']}")
    print(f"  信封 blocks kinds = {[b.get('kind') for b in (envelope.get('data') or {}).get('blocks') or []]}")
    terminal = terminal_retrieval_reply("search_regulations", envelope)
    print(f"  terminal_retrieval_reply 返回 = {terminal!r}")
    if terminal is not None:
        print("  ⚠️ 循环会以此固定话术终止——模型不会基于规则块组织回答")

    # ---------- D. search_rules 闸门直查 ----------
    print("\n== D. search_rules verified_only 闸门（计科 plan_id=2） ==")
    from documents.curriculum.rule_index import search_rules

    session = SessionLocal()
    try:
        strict = search_rules(session, "四级 没过 英语 修读", plan_id=2, top_k=5)
        print(f"  verified_only=True: items={len(strict['items'])} pending_hits={strict['pending_hits']} "
              f"completeness={json.dumps(strict.get('completeness'), ensure_ascii=False)}")
        assert strict["items"] == [], "pending 规则不得作为条目返回"
        loose = search_rules(session, "四级 没过 英语 修读", plan_id=2, top_k=5,
                             verified_only=False)
        print(f"  verified_only=False（仅测试/诊断路径）: items={len(loose['items'])} "
              f"statuses={[i['review_status'] for i in loose['items']]}")
    finally:
        session.close()

    print("\n== 预检完成 ==")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
