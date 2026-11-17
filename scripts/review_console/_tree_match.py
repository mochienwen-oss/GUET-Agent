# -*- coding: utf-8 -*-
"""模块标签与「十一」canonical 路径的匹配规则（审核台与对账脚本共用）。

为什么单独抽出来：审核台要在树上标注「这个模块应为几级」，对账脚本要产出
create/move/rename 动作，两处**必须用同一套判定**，否则前端提示和后端动作会
互相打脸。这里只做纯函数，不碰数据库。
"""
from __future__ import annotations

import difflib

#: 碎片修复的搜索半径：目标标签与现有名之间允许差几个字。
MAX_LABEL_DELTA = 4
#: 太短的标签不参与修复（「试」「程」一改就可能改错）。
MIN_REPAIR_CHARS = 2
#: OCR 错字的相似度门槛与领先幅度。
FUZZY_MIN_RATIO = 0.85
FUZZY_MARGIN = 0.02
FUZZY_MIN_CHARS = 4


def label_repair(name: str, vocab: set[str]) -> str | None:
    """碎片名 → 完整标签；要求唯一命中。

    三种碎片形态：切在尾部（修课程 ← 通识必修课程）、切在头部
    （大学生体质测 ← 大学生体质测试）、缺中间字。只要求前后缀包含。
    """
    if len(name) < MIN_REPAIR_CHARS:
        return None
    hits = set()
    for label in vocab:
        if label == name or abs(len(label) - len(name)) > MAX_LABEL_DELTA:
            continue
        if label.endswith(name) or label.startswith(name) or name.endswith(label):
            hits.add(label)
    return hits.pop() if len(hits) == 1 else None


def fuzzy_label(name: str, vocab: set[str]) -> str | None:
    """OCR 错字/空格差异：要求相似度达标且明显领先第二名，不做同义改写。"""
    if len(name) < FUZZY_MIN_CHARS:
        return None
    scored = sorted(((difflib.SequenceMatcher(None, name, v).ratio(), v)
                     for v in vocab if v != name), reverse=True)[:2]
    if not scored or scored[0][0] < FUZZY_MIN_RATIO:
        return None
    if len(scored) > 1 and scored[1][0] >= scored[0][0] - FUZZY_MARGIN:
        return None
    return scored[0][1]


def suggest_label(name: str, vocab: set[str]) -> str | None:
    """匹不上时给人工一条可点的建议（仅提示）。"""
    hits = {label for label in vocab if label != name and label.endswith(name)}
    return hits.pop() if len(hits) == 1 else None


def build_index(targets: list[tuple]) -> dict:
    """canonical 路径列表 → 查询索引。"""
    by_leaf: dict[str, list[tuple]] = {}
    for path in targets:
        by_leaf.setdefault(path[-1], []).append(path)
    return {"targets": targets, "set": set(targets), "by_leaf": by_leaf,
            "vocab": {label for path in targets for label in path}}


def match_path(module_path, module_name: str, index: dict):
    """现有模块 → (目标路径, 判定方式, 需要的改名)；匹不上返回 (None, None, None)。

    判定方式：exact / leaf / repair / fuzzy。宁缺勿错：每一步都要求唯一命中。
    """
    pm = tuple(module_path or [])
    if not pm:
        return None, None, None
    if pm in index["set"]:
        return pm, "exact", None
    leaf = pm[-1]
    hits = index["by_leaf"].get(leaf, [])
    if len(hits) == 1:
        return hits[0], "leaf", None
    for how, fixed in (("repair", label_repair(leaf, index["vocab"])),
                       ("fuzzy", fuzzy_label(leaf, index["vocab"]))):
        if not fixed:
            continue
        hits = index["by_leaf"].get(fixed, [])
        if len(hits) == 1:
            return hits[0], how, (fixed if fixed != module_name else None)
    return None, None, None
