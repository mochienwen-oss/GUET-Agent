# citations.py —— 来源标题清洗与路径显示（纯函数，不依赖 LLM / DB / 网络）
#
# 消费方：conversations/source_references.py（[S1] 引用渲染）、
# search_regulations 的 linked_context / indexing / gate_signals / coverage。
# 答案收尾的「资料来源」注入旧链（build_source_block/finalize_answer/check_citations）
# 已随 answer.py 废弃删除；现行引用机制是 graph.py 的 tag_sources [S1]。

import re

# ---------------------------------------------------------------- 来源名的「简短真名」
#
# 语料文件名带着公文外壳（文号--关于印发《X》的通知），直接展示会嵌套书名号。
# 剥壳只改用户可见标题，内部 Source.title、索引与语料一律不动。
_RE_WRAP_TITLE = re.compile(r"《([^》]+)》")
_RE_DOCNO_PREFIX = re.compile(r"^[^《]*?〔\d{4}〕\s*\d+\s*号\s*[-—–]{1,2}\s*")
MIN_TITLE = 6

# 文件扩展名。**两个语料在来源标题上的口径本来不一致**：规章类文件名不带后缀，
# 而培养方案类工具的 `Source.title` 直接取 `plan_db` 的 `file` 字段
# （`2025级交通工程专业培养方案(主修).md`）—— 后缀于是漏进了用户可见的来源行。
# `.md` 是**内部文件形态**，不是文件真名的一部分，所以在**唯一的标题清洗入口**剥掉。
#
# ★ 只改「用户可见的标题」。内部 `Source.title`、evidence ID（`identity()` 用的是
#   原始 title）、binding、catalog、索引与语料**一律不动** —— 剥的时机在这里，
#   不在数据层。
_RE_FILE_EXT = re.compile(r"\.(?:md|markdown)\s*$", re.IGNORECASE)


def _strip_file_ext(text: str) -> str:
    """剥掉末尾的 `.md` / `.markdown`（大小写不敏感）。剥完为空就当没剥。"""
    return _RE_FILE_EXT.sub("", text).strip() or text


def short_title(src: str) -> str:
    """文档名 → **简短真名**：去掉公文外壳、文号与文件扩展名。

    规则（按实测形态）：
      ① 含《》→ 取**第一个**《》里的内容（4 种外壳里有 3 种都靠这条解决）；
      ② 不含《》但形如 `文号--正文` → 去掉 `文号--` 前缀；
      ③ 其余原样保留（培养方案、章程这类文件名本来就是真名）。
    剥完太短（< 6 字）就当没剥成，原样返回 —— 宁可留着外壳，不可剥成一个残名。
      ④ 最后剥掉末尾的 `.md` / `.markdown` —— 覆盖**普通文件名**与**《标题.md》**两种形态
         （后者由 ① 取出内容后再剥）。这一步在长度门**之后**：扩展名不是「残名」问题。
    """
    s = (src or "").strip()
    m = _RE_WRAP_TITLE.search(s)
    if m and len(m.group(1).strip()) >= MIN_TITLE:
        return _strip_file_ext(m.group(1).strip())
    t = _RE_DOCNO_PREFIX.sub("", s).strip()
    return _strip_file_ext(t if len(t) >= MIN_TITLE else s)


# 路径元素的长度上限。**超过就不是标题，是一整段** —— 实测标题路径元素
# 中位 9 字 / p95 22 字，而最长到 **584 字**（解析层的标题识别把整段当成了标题，
# 语料里实测 94 处）。留着它有两个坏处：用户可见的来源行变成一长串正文；
# 块头被撑长。**只影响显示与块头**，块正文照旧（信息不丢）。
MAX_PATH_CHARS = 40


def clean_path(heading_path, source: str = "") -> list[str]:
    """标题路径 → **能当定位用的那几段**：去掉与文档名重复的、去掉整段式的、去重。

    与 `short_title` 同样是「单一来源」——来源行渲染与索引块头共用这一个，
    不许各写一套。

    实测要处理的两类脏值：
      · 路径元素就是 md 首行的**通知标题** → 与来源名重复，用户会看到两遍；
      · 路径元素是**整段正文**（标题识别误判）。本函数只是**不在显示层放大它**。
    """
    st = short_title(source) if source else ""
    # ⚠️ 容忍**字符串**形态：`heading_path` 的规范形态是列表（Qdrant payload 里就是），
    #    但中间产物可能存成 `" / "` 拼好的字符串 —— 直接 `for e in "第八章…"` 会**逐字符**拆，
    #    块头变成「第 / 八 / 章 / …」（实测踩过，块头被撑到 5960 字）。在这里一次挡掉，
    #    调用方就不必各写一遍 isinstance。
    if isinstance(heading_path, str):
        heading_path = [p.strip() for p in heading_path.split(" / ") if p.strip()]
    out: list[str] = []
    for e in (heading_path or []):
        e = str(e).strip()
        if not e or len(e) > MAX_PATH_CHARS:
            continue
        if st and (e == st or st in e or short_title(e) == st):
            continue                      # 与文档名重复，不显示第二遍
        if e not in out:
            out.append(e)
    return out


# Markdown 标题行 —— 与入库切分器 `indexing._split_headings` **同一形态**
# （`^(#{1,6})\s+\S`），所以「块里有几个标题」的问法与索引侧一致。
_RE_MD_HEADING = re.compile(r"^#{1,6}\s+\S", re.M)


def display_heading_path(heading_path, snippet: str = ""):
    """证据块的**来源行定位**：块里若含**多个** Markdown 条文标题，就不显示条文路径。

    为什么要有这一条（实测，2026-10-17）：`heading_path` 记的是**块的起点**标题，
    而一个块常常横跨好几条（切分器按标题切、短节再合并，实测一份 1856 字的教室
    使用管理办法被切成含「第三条…第六条」的块）。块起点是「第三条 教室使用的原则」，
    回答用的却是「第四条 借用教室需办理的手续」—— 于是来源行指着**错误的条号**。
    这种错误比「不显示条号」**更坏**：它看上去像一条精确的定位。

    ★ 判据只用**证据块自己保存的文本**——
      不解析 observation、不重建索引、**不用关键词相似度猜条号**。
    ★ 只有一个标题（或压根没有标题）时**原样返回**：那种情况下块起点就是正确归属。
    ★ 返回原值（可能是 `str`）也不做类型转换 —— `clean_path` 已经容忍字符串形态。
    """
    if len(_RE_MD_HEADING.findall(snippet or "")) > 1:
        return []
    return heading_path
