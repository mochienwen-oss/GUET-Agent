# preview_chunks.py —— 打印文档的分块结构，供人工校验（**不碰向量库、不加载模型**）
#
# `vector._build_index_units` 是纯函数：只做文本切分，不连 Qdrant、不加载 embedding。
# 所以这个工具可以直接跑，不需要起任何服务——正好用来验「切分效果」。
#
# 用法（在项目根目录执行）：
#   python scripts/diagnostics/preview_chunks.py <md 文件>                 # 概览：父子块数量 + 每块长度
#   python scripts/diagnostics/preview_chunks.py <md 文件> --full          # 打印每块内容（会很长）
#   python scripts/diagnostics/preview_chunks.py <目录>                    # 批量概览
#
# 人工校验时重点看：
#   ① 块边界是否落在句子或行边界上
#   ② 有没有只剩标点的块

import argparse
import collections
import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "backend"))
# 不设 EMBED_MODEL：本工具只读配置、不加载 embedding，模型由 backend/config.py 决定。
# （原先这里 setdefault 成 bge-large-zh-v1.5，换模型后会**覆盖** config 的新默认值——

from agent.tools.search_regulations import tool as vector  # noqa: E402


def report(path: str, args):
    text = open(path, encoding="utf-8", errors="ignore").read()
    units = vector.build_index_units(text)
    chunks = [u["text"] for u in units]
    from core.config import settings

    print(f"\n{'=' * 92}")
    print(f"{os.path.relpath(path, ROOT)}")
    print(f"  {len(text):,} 字　→　{len(chunks)} 个块")

    junk = [s for s in chunks if vector.is_meaningless(s)]
    print(f"  零信息块 {len(junk)}" + ("　✅" if not junk else "　⚠️"))

    lens = sorted(len(s) for s in chunks)
    if lens:
        lo, hi = settings.chunk_min_len, settings.chunk_max_len
        inband = sum(1 for n in lens if lo <= n <= hi)
        rest = [len(s) for s in chunks if not vector.is_complete_article(s)]
        inband2 = sum(1 for n in rest if lo <= n <= hi)
        print(f"  块长 min/中位/max = {lens[0]}/{lens[len(lens) // 2]}/{lens[-1]}"
              f"　│　带内 {inband}/{len(lens)} = {inband / len(lens):.0%}"
              + (f"　│　排除完整条款后 {inband2}/{len(rest)} = {inband2 / len(rest):.0%}"
                 if rest else "　│　（全部是豁免块）"))

    # ★ 结构感知切片的三项验收（都是「不达标就说明切分退化」的信号）
    art = sum(1 for s in chunks if vector.is_complete_article(s))
    pathd = sum(1 for u in units if u["heading_path"])
    types = collections.Counter(u["block_type"] for u in units)
    print(f"  完整条款块 {art}　│　带 heading_path {pathd}/{len(units)}"
          f"　│　block_type {dict(types)}")

    limit = len(chunks) if args.full else min(12, len(chunks))
    for i, s in enumerate(chunks[:limit], 1):
        head = s.replace("\n", " ⏎ ")
        print(f"    [{i:>3}] 正文 {len(s):>5} 字  {head[:88]}")
    if len(chunks) > limit:
        print(f"    … 还有 {len(chunks) - limit} 块（--full 看全部）")


def main():
    p = argparse.ArgumentParser(description="打印分块结构供人工校验（不碰向量库）")
    p.add_argument("path", help="md 文件或目录")
    p.add_argument("--full", action="store_true", help="打印全部块（默认每份只列 12 块）")
    args = p.parse_args()

    target = args.path if os.path.isabs(args.path) else os.path.join(ROOT, args.path)
    if os.path.isfile(target):
        report(target, args)
        return

    files = []
    for dp, _d, ns in os.walk(target):
        files.extend(os.path.join(dp, n) for n in sorted(ns) if n.lower().endswith(".md"))
    if not files:
        print(f"❌ {target} 下没有 md 文件")
        return
    print(f"共 {len(files)} 个 md")
    for f in files:
        report(f, args)


if __name__ == "__main__":
    main()
