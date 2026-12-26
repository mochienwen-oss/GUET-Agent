"""Deterministic title cleanup and natural clipping for the first completed conversation turn."""

import re

# 侧边栏可见约 15 个中文字，留一点余量
TITLE_MAX = 14


# ---------------------------------------------------------------- 清洗规则
# 开场寒暄：不携带主题信息，却占着标题最贵的位置。**长词排前面**，否则短词先匹配掉。
_RE_LEAD = re.compile(
    r"^(?:我就是想问问|我就是想问下|我就是想问|想请教一下|麻烦问一下|麻烦问下|麻烦问问|"
    r"我想问一下|我想问下|我想问问|想问一下|想问下|问一下|问下|问个问题|"
    r"想问问(?:学长|学姐|老师|同学)?|"      # 「想问问学长，…」——把人称也一起剥掉
    r"请问一下|请问|请教一下|请教|想请教|我想知道|想知道|我有个问题|有个问题|好奇问一下)"
    r"[，,、：:\s]*"
)
# 口语修饰：「咱们学校的 X」→「X」。限定在「…学校」形态，避免误伤「桂林电子科技大学」。
_RE_SCHOOL = re.compile(r"(?:咱们|咱|我们|贵|本)?学校(?:的)?")
# 句末语气词与标点（模型输出里实测漏出过「哈～」）
_RE_TAIL = re.compile(r"(?:哈|呀|啊|呢|吗|吧|哦|嘛|嗯|啦|咯|哟|嘞|滴|～|~)+$")
_RE_PUNCT = re.compile(r"[？?。.！!，,、；;：:…~～\s]+$")
# 引号/书名号/方括号外壳
_RE_WRAP = re.compile(r'^[\s"\'“”‘’「」『』《》〈〉【】\[\]`]+|[\s"\'“”‘’「」『』`]+$')


def _strip_ends(t: str) -> str:
    """反复去掉尾部的**标点**与**语气词**，直到稳定。

    ⚠️ 顺序有讲究、且必须循环 —— 实测踩过：
      「专升本学制是几年呀？」末尾是 `？`，先跑语气词正则**匹配不上**（`呀` 不在末尾），
      等标点被删掉、`呀` 露出来了，就没人再去删它了。
      写成一前一后两次 sub 的话，线上标题会长成「…是几年呀」这种没洗干净的形态
      （444 题回放里有 10 条）。
    """
    prev = None
    while prev != t:
        prev = t
        t = _RE_PUNCT.sub("", t)
        t = _RE_TAIL.sub("", t)
    return t.strip()

# 在自然停顿处回退，避免切出半句话。
# ★ 把「。！？」也列为断点：不然 `学科学术委员会的届期是几年？可以连任吗` 会截成
#   「…是几年？」（末尾吊一个问号），从问号**前**断开才是干净的话题短语。
_BREAK_CHARS = "，,、；;：:。.！!？? 的和与及"


def _clip(t: str, n: int = TITLE_MAX) -> str:
    """截到 n 字：**优先在自然停顿处回退**，退不了才硬切。

    为什么不能直接 `t[:n]`：实测切出来是「…CET4要考到多少分才能」这种半句
    —— 标题读起来像被截断的句子，而不是一个话题。
    """
    if len(t) <= n:
        return _strip_ends(t)
    # ★ 回退**最多 3 字**，不是能退多远退多远 —— 退太远会切掉半个短语。
    #   实测反例：`进站做博士后对年龄和获博士学位年限有什么要求`，若一路退到
    #   「和」会得到 9 字的「进站做博士后对年龄」——比硬切的 14 字丢的信息更多。
    #   而 `师资博士后和项目博士后的在站工作期限一样吗` 退 3 字到「师资博士后和项目
    #   博士后」，正是一个完整的话题短语，这种就该收。
    for i in range(n, max(n - 4, 3), -1):
        if t[i - 1] in _BREAK_CHARS:
            return _strip_ends(t[: i - 1])
    return _strip_ends(t[:n])


def tidy(text: str) -> str:
    """规则清洗：去开场白 → 去口语修饰 → 去句末语气词与标点。**不截断**。"""
    t = (text or "").strip().replace("\n", " ")
    t = _RE_LEAD.sub("", t)
    t = _RE_SCHOOL.sub("", t)
    t = _RE_WRAP.sub("", t)
    t = _strip_ends(t)
    return re.sub(r"^[，,、。.；;：:\s]+", "", t).strip()


def placeholder_title(question: str) -> str:
    """建会话时的**占位标题**：清洗后按自然停顿截到 `TITLE_MAX`。

    当前会话创建时直接使用此标题。
    空输入返回空串，由调用方决定默认值。
    """
    t = tidy(question)
    if not t:
        return _clip(question.strip()) if (question or "").strip() else ""
    return _clip(t)
