# -*- coding: utf-8 -*-
# apply_human_review.py —— 把人工复核裁定应用到培养方案库。
#
# 用法：
#   python scripts/documents/apply_human_review.py <db_url> <review.json> [--dry-run] [--plan-id N]
#   db_url 例：sqlite:///run/multimodal/_verify/verify.db
#              postgresql+psycopg://user:pass@host/dbname
#
# 裁定类型（decisions[].type，缺省 course_module）：
#   course_module    课程模块归属：course_code -> module（按名称解析 id）
#   rule_verify      规则确认：rule_type -> review_status='verified'
#   requirement_scope 要求行定界：raw_text -> scope + review_status='verified'
#
# 设计口径：
#   - 裁定 JSON 只存名称/类型/依据（不存库内 id），跨库可重放；
#   - 每条裁定命中数必须与预期完全一致，否则整单事务回滚；
#   - course_module/requirement_scope 记录 review_reason（可审计）；
#     curriculum_rules 无 review_reason 列，只更新 review_status。
import argparse
import json
import sys
from pathlib import Path

from sqlalchemy import create_engine, text

REVIEWED_TAG = "人工复核"


class _Abort(Exception):
    """用于触发 engine.begin() 事务回滚，而不是干净退出提交。"""


def main() -> int:
    parser = argparse.ArgumentParser(description="应用人工复核裁定到培养方案库")
    parser.add_argument("db_url", help="SQLAlchemy 数据库 URL")
    parser.add_argument("review_json", help="裁定清单 JSON 路径")
    parser.add_argument("--dry-run", action="store_true", help="只打印将执行的变更")
    parser.add_argument("--plan-id", type=int, default=None,
                        help="目标 plan_id；缺省时要求库中只有一个 plan（防跨方案误伤）")
    args = parser.parse_args()

    review = json.loads(Path(args.review_json).read_text(encoding="utf-8"))
    decisions = review.get("decisions") or []
    if not decisions:
        print("裁定清单为空，无事可做")
        return 0
    reviewed_at = str(review.get("reviewed_at", ""))[:10]

    engine = create_engine(args.db_url)
    try:
        with engine.begin() as con:
            if args.plan_id is not None:
                plan_id = args.plan_id
            else:
                plans = [row[0] for row in con.execute(
                    text("SELECT DISTINCT plan_id FROM plan_courses"))]
                if len(plans) != 1:
                    print(f"库中有 {len(plans)} 个 plan（{plans}），请用 --plan-id 指定，拒绝盲应用")
                    raise _Abort()
                plan_id = plans[0]
            print(f"目标 plan_id={plan_id}，裁定 {len(decisions)} 条")

            for item in decisions:
                kind = item.get("type", "course_module")

                if kind == "course_module":
                    code = item["course_code"]
                    module_name = item["module"]
                    hits = [tuple(row) for row in con.execute(
                        text("SELECT id, name FROM curriculum_modules "
                             "WHERE plan_id=:p AND name=:n"),
                        {"p": plan_id, "n": module_name})]
                    if len(hits) != 1:
                        print(f"[{code}] 模块「{module_name}」命中 {len(hits)} 个（预期 1），整单中止")
                        raise _Abort()
                    module_id = hits[0][0]
                    reason = f"{REVIEWED_TAG}（{reviewed_at}）：{item.get('rationale', '')}"
                    if args.dry_run:
                        print(f"[dry-run] {code} -> {module_name}(id={module_id})")
                        continue
                    result = con.execute(
                        text("UPDATE plan_courses SET module_id=:mid, review_status='verified', "
                             "verification_source='human_review', review_reason=:reason "
                             "WHERE plan_id=:p AND course_code=:code"),
                        {"mid": module_id, "reason": reason, "p": plan_id, "code": code})
                    if result.rowcount != 1:
                        print(f"[{code}] 更新 {result.rowcount} 行（预期 1），整单回滚")
                        raise _Abort()
                    print(f"{code} -> {module_name}(id={module_id}) ✓")
                    continue

                if kind == "rule_verify":
                    rule_type = item["rule_type"]
                    hits = [tuple(row) for row in con.execute(
                        text("SELECT id, rule_type FROM curriculum_rules "
                             "WHERE plan_id=:p AND rule_type=:rt"),
                        {"p": plan_id, "rt": rule_type})]
                    if len(hits) != 1:
                        print(f"[rule] rule_type「{rule_type}」命中 {len(hits)} 个（预期 1），整单中止")
                        raise _Abort()
                    if args.dry_run:
                        print(f"[dry-run] rule {rule_type}(id={hits[0][0]}) -> verified")
                        continue
                    result = con.execute(
                        text("UPDATE curriculum_rules SET review_status='verified' "
                             "WHERE plan_id=:p AND rule_type=:rt"),
                        {"p": plan_id, "rt": rule_type})
                    if result.rowcount != 1:
                        print(f"[rule] {rule_type} 更新 {result.rowcount} 行（预期 1），整单回滚")
                        raise _Abort()
                    print(f"rule {rule_type}(id={hits[0][0]}) -> verified ✓")
                    continue

                if kind == "requirement_scope":
                    raw_text = item["raw_text"]
                    scope = item["scope"]
                    expect = int(item.get("expect_rows", 1))
                    reason = f"{REVIEWED_TAG}（{reviewed_at}）：{item.get('note', '')}"
                    if args.dry_run:
                        print(f"[dry-run] requirement「{raw_text}」-> scope={scope}（预期 {expect} 行）")
                        continue
                    result = con.execute(
                        text("UPDATE module_requirements SET scope=:scope, "
                             "review_status='verified', review_reason=:reason "
                             "WHERE plan_id=:p AND raw_text=:raw"),
                        {"scope": scope, "reason": reason, "p": plan_id, "raw": raw_text})
                    if result.rowcount != expect:
                        print(f"[requirement]「{raw_text}」更新 {result.rowcount} 行（预期 {expect}），整单回滚")
                        raise _Abort()
                    print(f"requirement「{raw_text}」-> scope={scope}（{result.rowcount} 行）✓")
                    continue

                print(f"未知裁定类型 {kind}，整单中止")
                raise _Abort()
    except _Abort:
        return 2
    print("完成：全部裁定已应用（单事务）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
