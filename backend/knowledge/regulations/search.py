"""Read-only public regulation lookup; never generates or paraphrases evidence."""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Mapping
from datetime import date

NUMBER = r"(?:[\u4e00-\u9fff]{1,18})[〔\[【(（]\s*(?:19|20)\d{2}\s*[〕\]】)）]\s*\d+\s*号"
DATE = r"((?:19|20)\d{2})(?:\s*(?:年|[-./])\s*(\d{1,2})(?:(?:月|[-./])\s*(\d{1,2})日?)?月?)?年?"
ARTICLE = r"第[一二三四五六七八九十百零〇两\d]+(?:条|章|节|款)"
LIVE = r"(?:查|看|登录|显示|读取|告诉我|帮我).{0,10}(?:我的|本人|个人).{0,8}(?:成绩|课表|学籍|欠费|余额|账号|学号|申请进度|待办)|实时课表|当前有空"
API_REQUEST = r"(?:调(?:用|试)|访问|请求|接口|API|/api/|HTTPS?请求).{0,14}(?:返回|状态码|权限|字段|路由|端点|接口|API|参数|数据|/api/)|(?:GET|POST|PUT|DELETE|PATCH)\s+/\S+"
PERSONAL = r"(?:我的|本人).{0,12}(?:成绩|课表|学籍|欠费|余额|账号|学号|申请进度|待办).{0,8}(?:是(?:多少|什么)|在哪|查一下)"
STOP = r"请问|请找|帮我|查找|查询|搜索|查一下|分别|对比|不同|一下|有关|关于|如何|怎么|什么|哪些|是否|能否|可以|最新|现行|有效|适用|规定|办法|细则|制度|文件|原文|条文|哪一条|有没有|学校|桂电|桂林电子科技大学|一下|发布|印发|实施|施行|生效|版本|修订|适用于"
FILTER_KEYS = {"doc_id", "doc_number", "version", "issue_date", "effective_date", "applicability", "as_of"}
CARD_KEYS = {
    "doc_id", "doc_number", "title", "section_id", "heading", "section_path",
    "issue_date", "effective_date", "expiry_date", "version", "applicability", "source_url",
    "source_path", "source_ref", "source_sha256", "source_type", "url", "page",
    "text", "section_number", "status", "document_id", "document_number",
    "source_file", "source_urls", "pdf_pages", "start_line", "end_line", "heading_line",
    "version_id", "version_status", "release_gate",
}
ALIASES = {
    "doc_id": ("doc_id", "document_id"),
    "doc_number": ("doc_number", "document_number", "number"),
    "issue_date": ("issue_date", "issued_date", "issued_on", "publication_date"),
    "effective_date": ("effective_date", "effective_on"),
    "expiry_date": ("expiry_date", "expires_on"),
    "text": ("text", "body", "section_text"),
    "title": ("title", "document_title"),
    "heading": ("heading", "section_heading"),
    "section_path": ("section_path", "heading_path"),
    "source_ref": ("source_ref", "source_file"),
    "version": ("version", "version_id"),
}


def _get(row, key):
    for candidate in ALIASES.get(key, (key,)):
        if candidate in row and row[candidate] is not None:
            return row[candidate]
    metadata = row.get("metadata")
    if isinstance(metadata, Mapping):
        for candidate in ALIASES.get(key, (key,)):
            if candidate in metadata and metadata[candidate] is not None:
                return metadata[candidate]
    return None


def _norm(value):
    value = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"\s+", "", value).replace("[", "(").replace("]", ")").replace("〔", "(").replace("〕", ")").replace("【", "(").replace("】", ")")


def _date(value):
    match = re.fullmatch(DATE, str(value or "").strip())
    if not match:
        return ""
    try:
        year, month, day = match.groups()
        date(int(year), int(month or 1), int(day or 1))
    except ValueError:
        return ""
    return year + (f"-{int(month):02}" if month else "") + (f"-{int(day):02}" if day else "")


def _constraints(query, supplied):
    fields = dict(supplied or {})
    if fields.keys() - FILTER_KEYS:
        raise ValueError("unknown regulation search constraint")
    inferred = defaultdict(set)
    letters = re.findall(NUMBER, query)
    for item in letters:
        inferred["doc_number"].add(re.sub(r"^(?:(?:请问|请|帮我|想找|查找|查阅|查询|查看|查一下|查|找一下|找|关于|依据|根据|按照|引用|对比|比较))+","",item))
    rest = re.sub(NUMBER, " ", query)
    for match in re.finditer(r"(?:发文字号|文号|doc_number)\s*[:：=]\s*([A-Za-z0-9][\w./-]*)", rest, re.I):
        inferred["doc_number"].add(match[1])
        rest = rest.replace(match[0], " ")
    for match in re.finditer(r"(?:doc(?:ument)?[_ -]?id|文档\s*ID|文档标识|文件\s*ID)\s*[:：=]\s*([\w./-]+)", rest, re.I):
        inferred["doc_id"].add(match[1])
        rest = rest.replace(match[0], " ")
    for key, labels in (
        ("issue_date", "发布|公布|印发|发文|成文"),
        ("effective_date", "实施|施行|生效"),
    ):
        for pattern in (rf"{DATE}\s*(?:{labels})", rf"(?:{labels})(?:日期|时间)?\s*[:：=为于是]\s*{DATE}"):
            for match in re.finditer(pattern, rest):
                year, month, day = match.groups()
                inferred[key].add(year + (f"-{int(month):02}" if month else "") + (f"-{int(day):02}" if day else ""))
    for match in re.finditer(r"((?:19|20)\d{2})年?(?:修订版|修订|版)|(?:版本|version)\s*[:：=]\s*([\w.-]+)", rest, re.I):
        inferred["version"].add(match[1] or match[2])
    for match in re.finditer(r"(?:适用对象|适用范围|applicability)\s*[:：=]\s*([^，。；？！,\s]+)", rest, re.I):
        inferred["applicability"].add(match[1])
    for match in re.finditer(r"适用(?:于|给)\s*((?:19|20)\d{2}\s*级|本科生|研究生|教职工|全体学生)", rest):
        inferred["applicability"].add(match[1])
    for match in re.finditer(r"(?:截至|截止到)\s*" + DATE, rest):
        year, month, day = match.groups()
        inferred["as_of"].add(year + (f"-{int(month):02}" if month else "") + (f"-{int(day):02}" if day else ""))
    for key, candidates in inferred.items():
        values = {_version(value) if key == "version" else _norm(value) for value in candidates}
        if len(values) != 1:
            return None
        if key in fields:
            expected = (_version(fields[key]) if key == "version" else
                        _date(fields[key]) if key in {"issue_date", "effective_date", "as_of"} else _norm(fields[key]))
            if expected not in values:
                return None
        else:
            fields[key] = next(iter(candidates))
    return fields


def _version(value):
    return re.sub(r"((?:19|20)\d{2})(?:年)?(?:修订版|修订|版)$", r"\1", _norm(value))


def _matches(row, key, requested):
    if key == "as_of":
        target, since, until = _date(requested), _date(_get(row, "effective_date")), _date(_get(row, "expiry_date"))
        # Unknown end of validity cannot prove historical or current validity.
        return bool(len(target) == len(since) == len(until) == 10 and since <= target < until)
    known = _get(row, key)
    if not known and key != "version":
        return False
    if key in {"issue_date", "effective_date"}:
        actual, expected = _date(known), _date(requested)
        return bool(expected and (actual == expected or actual.startswith(expected + "-")))
    if key == "version":
        if _version(known) == _version(requested):
            return True
        edition = re.search(r"((?:19|20)\d{2})年?(?:修订版|修订|版|年修正)", _get(row, "title") or "")
        return bool(edition and edition[1] == _version(requested))
    if key == "applicability":
        if isinstance(known, (tuple, list, set)):
            return _norm(requested) in {_norm(value) for value in known}
    return _norm(known) == _norm(requested)


def _terms(query):
    text = re.sub(STOP, " ", query, flags=re.I)
    parts = re.findall(r"[\u4e00-\u9fff]+|[A-Za-z][A-Za-z0-9]+", text.casefold())
    return {
        word for part in parts
        for word in ([part] if part.isascii() or len(part) < 2 else
                     [part[i:i+n] for n in (2, 3, 4) for i in range(len(part) - n + 1)])
        if len(word) > 1
    }


def _weighted_terms(query):
    base = _terms(query)
    terms = {term: 1.0 for term in base}
    # Lower-weight retrieval aliases only; they never supply metadata or alter evidence.
    for group in (
        ("学分互认", "学分认定", "学分转换"),
        ("成绩折算", "成绩换算", "成绩转换"),
        ("补考", "补行考试"),
        ("学业警告", "学业预警"),
        ("学位撤回", "撤销学位"),
        ("申请材料", "提交材料", "申报材料"),
        ("考核标准", "考核条件", "评定标准"),
    ):
        if any(phrase in query for phrase in group):
            for phrase in group:
                for term in _terms(phrase):
                    terms.setdefault(term, 0.55)
    return terms


def _collect_weights(rows, weights):
    section_df = Counter()
    doc_terms = defaultdict(set)
    normalized = []
    for row in rows:
        title, body, doc = (_get(row, key) for key in ("title", "text", "doc_id"))
        if not (isinstance(body, str) and body.strip() and title and doc and _get(row, "section_id")):
            continue
        if _get(row, "public") is False or _get(row, "visibility") in ("private", "internal", "personal"):
            continue
        path = _get(row, "section_path") or ()
        path = tuple(path) if isinstance(path, (list, tuple)) else ()
        heading = _norm(_get(row, "heading") or (path[-1] if path else ""))
        title_text = _norm(title)
        directory = title_text + " " + _norm(_get(row, "description") or "")
        projection = _get(row, "projections") or ()
        projection = " ".join(map(_norm, projection)) if isinstance(projection, (tuple, list)) else ""
        body_text = _norm(body)
        combined = " ".join((directory, " ".join(map(_norm, path)), heading, body_text, projection))
        section_found = {term for term in weights if term in combined}
        section_df.update(section_found)
        doc_terms[doc].update(section_found)
        normalized.append((row, title_text, directory, path, heading, body_text, projection))
    doc_df = Counter(term for terms in doc_terms.values() for term in terms)
    ndoc, nrow = len(doc_terms), len(normalized)
    idf = {term: (0.65 * math.log1p((ndoc - doc_df[term] + 0.5) / (doc_df[term] + 0.5)) +
                  0.35 * math.log1p((nrow - section_df[term] + 0.5) / (section_df[term] + 0.5)))
           * weight * (1.0 + 0.45 * min(3, len(term) - 2))
           for term, weight in weights.items()}
    return normalized, idf


def _score(weights, value):
    return sum(weight for term, weight in weights.items() if term in value)



def _bm25_tokens(text):
    normalized = unicodedata.normalize("NFKC", text).casefold()
    for part in re.findall(r"[\u4e00-\u9fff]+|[a-z0-9]+", normalized):
        if part.isascii() or len(part) == 1:
            yield part
            continue
        for size in (2, 3):
            yield from (part[i:i + size] for i in range(len(part) - size + 1))


_GENERIC_CONFIDENCE = frozenset(_bm25_tokens(
    "学校 学生 有关 规定 办法 管理 制度 请问 能否 可以 是否 怎么 如何 哪些 内容 具体 广西 桂林 电子科技大学 "
    "办理 申请 相关 工作 谁来 应该 什么 这个 那个 需要 最新 情况 有没有 政策 规则 文件 手续 流程 要求 条件 学院 课程"
))


def is_live_room_query(query):
    """Distinguish a request for room availability from a question *about* rooms."""
    policy = re.search(r"规则|规章|规定|制度|办法|政策|原文|第[一二三四五六七八九十百\d]+条|标准|如何(?:认定|计算|处理)", query)
    time = re.search(r"现在|当前|此刻|今天|今晚|明早|明晚|明天|后天|上午|下午|本周|这周|这学期|本学期|目前|剩余|实时|第[一二三四五六七八九十\d]+节", query)
    occupancy = re.search(r"教室|自习室|研讨室|会议室|机房|图书馆|座位|教学楼|哪里自习|哪儿自习|哪间|哪栋|[A-Za-z]\d{2,4}|\d{2,4}室",query,re.I)
    if not occupancy:
        return False
    if "空教室" in query and (re.fullmatch(r"(?:请|帮我|帮忙)?(?:查询|查看|找找|查查|看看|找|查|看)?(?:一下)?空教室[吗呢啊？?！!。]?",query.strip())
            or re.search(r"(?:哪[里儿间栋个]|几间|查[查看询]?|找找|还有|有没有).{0,15}空教室|空教室.{0,10}(?:在哪|有哪|还剩|有几间)",query)
            or time and re.search(r"哪|空着|没课|还剩|还有|有没有|有空|查|找",query)):
        return bool(not policy or time and re.search(r"空着|没课|还剩|还有空|有空|有几间",query))
    availability = re.search(r"没排课|无课|没课|空着|有空|能坐|可坐|可以去|可自习|能自习|能用|可用|能进|可预约|还有|剩(?:余|下|多少)|占用|有位|空位|满了|开放着|容纳|座位数|可(?:以)?(?:安排|坐下)|能(?:容下|坐下|安排)", query)
    cue = re.search(r"哪间|哪个|哪些|哪里|几间|多少|几人|几个|几位|还能|在哪|几座", query)
    return bool(availability and (time or cue) and not (policy and not time))



def _operational_boundary(query):
    policy = re.search(r"规则|规章|规定|制度|办法|政策|原文|第[一二三四五六七八九十百\d]+条|标准|如何(?:认定|计算|处理)", query)
    time = re.search(r"现在|当前|此刻|今天|今晚|明早|明晚|明天|后天|上午|下午|本周|这周|这学期|本学期|目前|剩余|实时|第[一二三四五六七八九十\d]+节", query)
    own = re.search(r"(?:我的|本人|给我查|帮我查|我(?:这|本|上|有|的|在|被|迟|缺|还|没|到|一共|上了|要查|想查|查询|\d))", query)
    personal_record = re.search(r"考勤|签到|打卡|迟到|早退|缺勤|旷课|出勤|请假记录|分数|成绩|绩点|排名|名次|课表|申请进度", query)
    concrete_result = re.search(r"(?:多少|几次|几节|几分|几天|几次|第几|有没有|是不是|是否被|记录|显示|列出|查一下|查查|查下|帮我查|是什么|怎么样|是不是正常)", query)
    normative = re.search(r"(?:算作?|计作?|视为|会不会|会被|该怎么|属于|如何认定|如何处理|能否请假|是否计入|是否算)", query)
    if own and personal_record and (concrete_result or time) and not (policy and normative) and (not policy or concrete_result):
        return True
    return is_live_room_query(query)


def _scope_reason(query):
    if _operational_boundary(query):
        return "live_or_personal_data"
    if re.search(r"(?:我(?:的)?|本人).{0,28}(?:分数|成绩|绩点|课表|欠费).{0,10}(?:多少|几分|几点|查一下|是啥|是什么)", query) or re.search(LIVE + "|" + PERSONAL, query) or re.search(r"(?:今天|明天|刚刚|实时|现在).{0,16}(?:有课|教室有空|活动安排|通知|待办)", query):
        return "live_or_personal_data"
    if (re.search(r"(?:我|本人).{0,24}(?:排名|排第|名次|第几名|班上第几|院里第几|年级第几|专业第几)", query)
            and not re.search(r"(?:如何|怎么)(?:计算|排|查)|(?:排名|名次)(?:规则|办法|制度)", query)):
        return "live_or_personal_data"
    if re.search(r"(?:今天|明天|后天|周[一二三四五六日天]|第[一二三四五六七八九十\d]+节|现在|今晚|上午|下午)", query) and re.search(
            r"(?:哪间|哪栋|哪些|哪个|教室|自习室).{0,16}(?:没排课|无课|有空|没课|空着|可自习)|(?:哪里|在哪).{0,12}(?:自习|没课)", query):
        return "live_or_personal_data"
    if re.search(API_REQUEST, query, re.I):
        return "technical_or_live_api_request"
    return None


def _scope_boundary(query):
    return _scope_reason(query) is not None


def _unit_vector(values):
    vector = tuple(float(value) for value in values)
    magnitude = math.hypot(*vector)
    if not vector or magnitude == 0 or not math.isfinite(magnitude):
        raise ValueError("invalid dense vector")
    return tuple(value / magnitude for value in vector)


def _rrf(channels):
    fusion=defaultdict(float)
    for channel in channels:
        for rank,(_,ident) in enumerate(sorted(channel)[:50],start=1):
            fusion[ident]+=1/(20+rank)
    return sorted(fusion,key=lambda ident:(-fusion[ident],ident))


class HybridIndex:
    """Immutable child corpus with matching BGE vectors and a local query embedder.

    BGE vectors are provided by the caller; no network/library is loaded here.
    Run BM25 and cosine independently, fuse same-child rankings using RRF, then
    keep only the best matching child for each parent (no score accumulation).
    """

    def __init__(self, children, vectors, embed_query):
        children, vectors = tuple(children), tuple(vectors)
        if not children or len(children) != len(vectors) or not callable(embed_query):
            raise ValueError("incompatible child/vector corpus")
        self.embed_query = embed_query
        self._rows = []
        self._freq = Counter()
        ids = set()
        dimension = None
        for child, vector in zip(children, vectors):
            get = child.get if isinstance(child, Mapping) else lambda name: getattr(child, name)
            ident, parent, raw = get("child_id"), get("parent_section_id"), get("text")
            start, end, search_text = get("start_char"), get("end_char"), get("search_text")
            if (not isinstance(ident, str) or not ident or ident in ids or
                    not isinstance(parent, str) or not parent or
                    not isinstance(raw, str) or not isinstance(search_text, str) or
                    type(start) is not int or type(end) is not int or start < 0 or end - start != len(raw)):
                raise ValueError("invalid child evidence")
            ids.add(ident)
            unit = _unit_vector(vector)
            if dimension is None:
                dimension = len(unit)
            if len(unit) != dimension:
                raise ValueError("incompatible child vector dimensions")
            counts = Counter(_bm25_tokens(search_text))
            n = sum(counts.values())
            self._freq.update(counts.keys())
            self._rows.append((ident, parent, raw, start, end, unit, counts, n))
        self._dimension = dimension
        self._mean = max(1.0, sum(row[-1] for row in self._rows) / len(self._rows))

    @property
    def dimension(self):
        return self._dimension

    def bm25_baseline(self):
        """Explicit evaluation-only object; never selected by production fallback."""
        index = self

        class Baseline:
            def rank_parents(self, query, original, *, anchored=False):
                return index.rank_parents(query, original, anchored=anchored, test_only_bm25=True)

        return Baseline()

    def prepare_sparse(self, query, original):
        """Prepare reusable per-child BM25 scores for an already guarded scope."""
        terms = dict.fromkeys(_bm25_tokens(query))
        n = len(self._rows)
        scores = {}
        idf = {token: math.log1p((n - self._freq[token] + 0.5) / (self._freq[token] + 0.5))
               for token in terms}
        for ident, parent, _, _, _, _, counts, length in self._rows:
            if parent not in original:
                continue
            normalizer = 1.2 * (0.25 + 0.75 * length / self._mean)
            scores[ident] = sum(idf[token] * counts[token] * 2.2 / (counts[token] + normalizer)
                                for token in terms if counts[token])
        return scores

    def candidate_features(self, query, original, *, test_only_bm25=False, prepared_sparse=None,
                           include_all_dense=False):
        """Measure raw same-child fusion and confidence features, without a confidence decision."""
        vector = () if test_only_bm25 else _unit_vector(self.embed_query(query))
        if not test_only_bm25 and len(vector) != self._dimension:
            raise ValueError("incorrect BGE query vector dimension")
        terms = Counter(_bm25_tokens(query))
        confidence_terms = set(terms) - _GENERIC_CONFIDENCE
        if prepared_sparse is None:prepared_sparse=self.prepare_sparse(query,original)
        n = len(self._rows)
        dense, sparse, belong = [], [], {}
        child_features = {}
        for ident, parent, raw, start, end, unit, counts, length in self._rows:
            if parent not in original:
                continue
            if end > len(original[parent]) or original[parent][start:end] != raw:
                raise ValueError("child/parent evidence mismatch")
            belong[ident] = parent
            dot = sum(x * y for x, y in zip(unit, vector))
            normalizer = 1.2 * (0.25 + 0.75 * length / self._mean)
            bm25 = prepared_sparse[ident] if prepared_sparse is not None and ident in prepared_sparse else sum(
                math.log1p((n - self._freq[token] + 0.5) / (self._freq[token] + 0.5)) *
                counts[token] * 2.2 / (counts[token] + normalizer)
                for token in terms if counts[token]
            )
            overlap = confidence_terms & counts.keys()
            strong = any(len(term) >= 3 for term in overlap)
            separate = any(not ({*a} & {*b}) for a in overlap for b in overlap if a < b)
            child_features[ident] = {"parent": parent, "legacy_anchor": strong or separate,
                                     "lexical_count": len(overlap), "trigram_count": sum(len(x) >= 3 for x in overlap),
                                     "lexical_coverage": len(overlap) / max(1, len(confidence_terms)),
                                     "bm25": bm25, "cosine": dot}
            if dot > 0 or (include_all_dense and not test_only_bm25):
                dense.append((-dot, ident))
            if bm25 > 0:
                sparse.append((-bm25, ident))
        fused=_rrf((sparse,) if test_only_bm25 else (sparse,dense))
        ordered = sorted(dense)
        if ordered:
            leader_score, leader = ordered[0]
            runnerup = next((-score for score, ident in ordered if belong[ident] != belong[leader]), None)
            child_features[leader]["dense_margin"] = None if runnerup is None else -leader_score - runnerup
        return [child_features[ident] for ident in fused]

    @staticmethod
    def select_candidates(features, *, anchored=False, cosine=0.72, margin=0.055,
                          lexical_count=0, lexical_coverage=0.0, lexical_cosine=-1.0):
        """Apply confidence per child before deduplicating parents; defaults are unchanged."""
        result, seen = [], set()
        for candidate in features:
            dense_margin = candidate.get("dense_margin")
            lexical = (candidate["legacy_anchor"] and candidate["lexical_count"] >= lexical_count
                       and candidate["lexical_coverage"] >= lexical_coverage
                       and candidate["cosine"] >= lexical_cosine)
            dense = dense_margin is not None and candidate["cosine"] >= cosine and dense_margin >= margin
            parent = candidate["parent"]
            if (anchored or lexical or dense) and parent not in seen:
                seen.add(parent)
                result.append(parent)
        return result

    def rank_parents(self, query, original, *, anchored=False, test_only_bm25=False, prepared_sparse=None,
                     scoped_route=False, related=False):
        features = self.candidate_features(query, original, test_only_bm25=test_only_bm25,
                                           prepared_sparse=prepared_sparse, include_all_dense=related)
        if related:
            # Ordered RRF recall pool, before any lexical/dense confidence checks.
            return list(dict.fromkeys(f["parent"] for f in features))
        # A model-selected subset cannot establish a global dense confidence margin.
        # Lexical confidence and genuine query anchors remain valid within the subset.
        if scoped_route:
            for feature in features:
                feature.pop("dense_margin", None)
        return self.select_candidates(features, anchored=anchored)


def _highlights(query, original, adapter):
    if adapter is None:
        return []
    try:
        proposals = adapter(query, original)
        if not isinstance(proposals, (list, tuple)) or len(proposals) > 12:
            return []
        output = []
        for span in proposals:
            start, end, exact = span["start"], span["end"], span["text"]
            if (type(start) is not int or type(end) is not int or
                    not 0 <= start < end <= len(original) or exact != original[start:end]):
                return []
            output.append({"start": start, "end": end, "text": exact})
        output.sort(key=lambda item: (item["start"], item["end"]))
        if any(a["end"] > b["start"] for a, b in zip(output, output[1:])):
            return []
        return output
    except Exception:
        return []


def _result(status, reason, cards=()):
    return {"status": status, "reason": reason, "cards": list(cards)}


def search_regulations(query, records, *, limit=5, highlight_adapter=None, constraints=None, hybrid=None,
                       related=False, ranking_query=None, ranking_queries=()):
    """Query an injected, provenance-reviewed collection of whole public subsections.

    Adapters, if supplied, receive (query, original_text); all model output is untrusted.
    The function performs no network, database, rendering, or inference side effects.
    """
    if not isinstance(query, str) or not query.strip() or len(query) > 1500:
        return _result("clarify", "missing_or_invalid_query")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit must be an integer in [1, 20]")
    reason = _scope_reason(query)
    if reason: return _result("out_of_scope",reason)
    return _search_approved_sections(query,records,limit=limit,highlight_adapter=highlight_adapter,
                                    constraints=constraints,hybrid=hybrid,related=related,
                                    ranking_query=ranking_query,ranking_queries=ranking_queries)


def _search_approved_sections(query, records, *, limit=5, highlight_adapter=None, constraints=None, hybrid=None,
                       related=False, ranking_query=None, ranking_queries=(),selection=None):
    """Read-only ranking for a clause already admitted by a public entry point."""
    if type(limit) is not int or not 1<=limit<=20: raise ValueError("invalid result limit")
    if selection is not None:
        from .regulation_intent import PublicScope
        if not isinstance(selection,PublicScope) or not selection.permits(query):
            return _result("out_of_scope","unbound_public_action")
    inferred = _constraints(query, constraints)
    requested = inferred or {}

    if selection is not None:
        # Dates and affected cohorts can be questions or conditions, not
        # necessarily restrictions on edition identity. The semantic answerer
        # checks them against the returned originals and approved edition metadata.
        requested={k:v for k,v in requested.items() if k in {"doc_id","doc_number","version"}}
    if selection is None and not any(key in requested for key in ("issue_date", "effective_date", "as_of", "version", "doc_number")) and re.search(
        r"(?:19|20)\d{2}\s*年(?:的)?\s*(?:《|[^，。？！]{0,12}(?:规章|规定|办法|细则|规则|文件|手册))", query
    ):
        return _result("clarify", "year_type_unverified")
    if not related and not requested and re.search(r"(?:学分|成绩).{0,8}(?:还是|抑或|或者).{0,8}(?:学分|成绩)", query):
        return _result("clarify", "multiple_unspecified_topics")
    if selection is None and not requested and not re.search(r"《|国内|境内|国际|境外|出国|海外|港澳台|交换培养", query) and re.search(
        r"交换|交流学习|交流项目", query
    ) and re.search(r"成绩.{0,12}(?:换算|转换|折算|认定|互认|怎么算)|(?:换算|转换|折算|认定|互认).{0,12}成绩", query):
        return _result("clarify", "exchange_scope_unverified")
    records = list(records)
    titles = {_norm(title) for title in re.findall(r"《([^》]+)》", query)}
    if not related and not titles and not requested and 4 <= len(query.strip(" ？?。")) <= 14:
        parts = re.split(r"以及|和|与|及|、", query.strip(" ？?。"))
        if len(parts) > 1 and all(re.fullmatch(r"[\u4e00-\u9fff]{2,6}", part) for part in parts):
            return _result("clarify", "multiple_unspecified_topics")
    explicit_titles = bool(titles)
    catalog = {_norm(_get(row, "title")) for row in records if _get(row, "title")}
    def detected_names(part):
        normalized = _norm(part)
        exact = {title for title in catalog if title in normalized}
        exact = {title for title in exact if not any(title != other and title in other for other in exact)}
        if exact:
            return exact
        aliases = set()
        for title in catalog:
            short = re.sub(r"^桂林电子科技大学", "", title)
            short = re.sub(r"[(（](?:(?:19|20)\d{2}年?)?(?:修订版|修订|版|修正|试行|暂行|核准稿)[)）]$", "", short)
            endings = r"(?:管理规定|管理制度|管理办法|实施细则|工作办法|评审条件|管理细则|暂行办法|认定办法|实施办法|工作细则|规定|办法|规范|章程)"
            suffixes = (short[-length:] for length in range(6, min(len(short), 18) + 1))
            if (len(short) >= 6 and short in normalized) or any(
                    re.fullmatch(r"[\u4e00-\u9fff]{2,}" + endings, suffix) and suffix in normalized
                    for suffix in suffixes):
                aliases.add(title)
        return aliases

    clauses = [clause.strip() for clause in re.split(r"[；;]|(?:，|,)?(?:以及|并且|同时还|另请|另外)", query) if clause.strip()]
    if len(clauses) == 1 and (re.search(r"分别|各自|对比", query) or len(re.findall(r"《[^》]+》", query)) > 1):
        alternatives = [clause.strip() for clause in re.split(r"[，,]?(?:和|与|及|、)", query) if clause.strip()]
        if len(alternatives) > 1 and all(detected_names(clause) or re.search(r"《[^》]+》", clause) for clause in alternatives):
            clauses = alternatives
    if not related and len(clauses) > 1:
        identified = [detected_names(clause) or set(re.findall(r"《([^》]+)》", clause)) for clause in clauses]
        if all(identified) and len({tuple(sorted(group)) for group in identified}) > 1:
            results = [search_regulations(clause, records, limit=limit, highlight_adapter=highlight_adapter,
                                          constraints=constraints, hybrid=hybrid, related=related) for clause in clauses]
            if any(r["status"] == "unavailable" for r in results):
                return _result("unavailable", "hybrid_backend_unavailable")
            cards, seen = [], set()
            # Interleave to retain at least one result per found clause when the limit permits.
            for i in range(limit):
                for result in results:
                    if i < len(result["cards"]):
                        card = result["cards"][i]
                        ident = (card["doc_id"], card["section_id"])
                        if ident not in seen and len(cards) < limit:
                            seen.add(ident)
                            cards.append(card)
            if cards:
                return _result("ok", "source_subsections" if all(r["status"] == "ok" for r in results)
                               else "partial_source_subsections", cards)
            return _result("clarify" if any(r["status"] == "clarify" for r in results)
                           else "not_found", "exact_constraint_unverified")
    if inferred is None and selection is None:
        return _result("clarify", "ambiguous_constraints")
    if selection is None and re.search(r"最新|现行|目前有效|仍然有效|还有效", query) and "as_of" not in requested:
        return _result("clarify", "current_validity_unverified")
    if not titles and selection is None:
        titles = detected_names(query)
    if not related and len(titles) > 1 and (explicit_titles or not ("version" in requested or "doc_number" in requested)):
        return _result("clarify", "multiple_unspecified_topics")
    articles = {_norm(section) for section in re.findall(ARTICLE, query)}
    stripped = re.sub(NUMBER + "|" + ARTICLE + "|" + DATE + r"|《[^》]+》", " ", query)
    for title in sorted(titles, key=len, reverse=True):
        if title:
            stripped = unicodedata.normalize("NFKC", stripped).casefold().replace(title, " ")
    stripped = re.sub(r"(?:doc(?:ument)?[_ -]?id|文档\s*ID|文档标识|文件\s*ID)\s*[:：=]\s*[\w./-]+", " ", stripped, flags=re.I)
    terms = _weighted_terms(stripped)
    if related and selection is None:
        from .public_evidence import _compatible, _school, _SPECIFIC_COLLEGE, norm
        nq = norm(query)
        named_college = bool(_SPECIFIC_COLLEGE.search(nq)) and not re.search(r"哪个学院|各学院", nq)
        def matching_scope(row):
            title = _get(row, "title")
            if not title or not _compatible(nq, {"title": title, "source_file": _get(row, "source_ref")}):
                return False
            college = _school(title)
            return not (named_college and college and college not in nq)
        records = [row for row in records if matching_scope(row)]
    candidates, weights = _collect_weights(records, terms)
    query_norm = _norm(query)
    groups = defaultdict(list)
    eligible_versions = defaultdict(set)
    for row, title_text, directory, path, heading, body, projection in candidates:
        doc = _get(row, "doc_id")
        directory_hit = _score(weights, directory)
        title_exact = title_text in query_norm
        parent_hit = max((_score(weights, _norm(parent)) for parent in path[:-1]), default=0.0)
        heading_hit = _score(weights, heading) + 0.3 * parent_hit
        body_hit = max(_score(weights, body), 0.88 * _score(weights, projection))
        body_hit /= 0.9 + 0.1 * math.sqrt(max(1, len(body)) / 160)
        def leading_marker(text):
            match = re.match(ARTICLE, _norm(text).lstrip("#*"))
            return match[0] if match else None

        markers = {leading_marker(heading), leading_marker(body), _norm(_get(row, "section_number"))}
        if isinstance(path, (tuple, list)):
            markers.update(leading_marker(value) for value in path)
        article_hit = bool(markers & articles)
        if titles and title_text not in titles:
            continue
        if requested and not all(_matches(row, key, value) for key, value in requested.items()):
            continue
        if not (hybrid is not None or requested or titles or title_exact or directory_hit or heading_hit or body_hit):
            continue
        eligible_versions[str(doc)].add(str(_get(row, "version") or ""))
        if articles and not article_hit:
            continue
        groups[(str(doc), str(_get(row, "version") or ""))].append(
            (title_exact, directory_hit, heading_hit, body_hit, row)
        )

    if selection is None and (hybrid is None or requested or titles or articles) and any(len(versions) > 1 for versions in eligible_versions.values()):
        return _result("clarify", "multiple_document_versions")
    if not groups:
        return _result("not_found", "exact_constraint_unverified" if requested or titles or articles else "no_evidence")
    if explicit_titles and titles - {_norm(_get(rows[0][-1], "title")) for rows in groups.values()}:
        return _result("not_found", "exact_constraint_unverified")
    variants = defaultdict(set)
    identities = defaultdict(set)
    for rows in groups.values():
        row = rows[0][-1]
        doc, version = _get(row, "doc_id"), _get(row, "version")
        variants[_norm(_get(row, "title"))].add((version, doc))
        identities[doc].add(version)
    if selection is None and (hybrid is None or requested or titles or articles) and any(len(options) > 1 for options in (*variants.values(), *identities.values())):
        return _result("clarify", "multiple_document_versions")

    if hybrid is not None:
        rows_by_section = {str(_get(row,"section_id")):row for group in groups.values() for *_,row in group}
        if len(rows_by_section)!=sum(map(len,groups.values())):
            return _result("clarify","ambiguous_section_identity")
        original = {key:_get(row,"text") for key,row in rows_by_section.items()}
        anchored = bool((titles or "doc_id" in requested or "doc_number" in requested)
                        and (articles or not (set(terms) - _GENERIC_CONFIDENCE)))
        if ranking_queries and (not related or not isinstance(ranking_queries,(list,tuple)) or len(ranking_queries)!=2
                or any(not isinstance(q,str) or not 0<len(q.strip())<=240 for q in ranking_queries)):
            raise ValueError("invalid ranking perspectives")
        channels=[]
        for perspective in (ranking_query or query,*ranking_queries):
            try:
                keywords=getattr(selection,"keywords",()) if selection is not None else ()
                sparse={"prepared_sparse":hybrid.prepare_sparse(" ".join((perspective,*keywords)),original)} if keywords else {}
                parent_ids=(hybrid.rank_parents(perspective,original,related=True,**sparse) if related else
                            hybrid.rank_parents(query,original,anchored=anchored))
            except (InterruptedError,TimeoutError):
                raise
            except Exception:
                if not channels:
                    return _result("unavailable","hybrid_backend_unavailable")
                channels.append(_result("unavailable","perspective_unavailable"))
                continue
            cards=[]
            for section in parent_ids[:limit]:
                row=rows_by_section[section]
                logical,title=_get(row,"doc_id"),_norm(_get(row,"title"))
                if selection is None and (len(eligible_versions[str(logical)])>1 or len(variants[title])>1):
                    return _result("clarify","multiple_document_versions")
                card={key:value for key in sorted(CARD_KEYS) if (value:=_get(row,key)) is not None}
                card["highlights"]=_highlights(query,card["text"],highlight_adapter)
                cards.append(card)
            channels.append(_result("ok","source_subsections",cards) if cards else _result("not_found","no_evidence"))
        if not ranking_queries:return channels[0]
        from .semantic_search import merge_candidates
        from .policy_coverage import source_key
        merged=merge_candidates(channels)
        merged["goal_channels"]=[(q,tuple(source_key(c) for c in hit["cards"])) for q,hit in zip(ranking_queries,channels[1:])]
        if any(hit["status"]=="unavailable" for hit in channels[1:]):
            merged["reason"]="partial_source_subsections"
        return merged

    if related:
        return _result("unavailable", "hybrid_backend_unavailable")
    ranked = []
    for rows in groups.values():
        any_section_hit = any(item[2] or item[3] for item in rows)
        for title_exact, directory_hit, heading_hit, body_hit, row in rows:
            if any_section_hit and not articles and terms and not (heading_hit or body_hit):
                continue
            if not (requested or titles or articles or title_exact or heading_hit or body_hit or directory_hit):
                continue
            ranked.append((-(heading_hit * 1.6 + body_hit * 1.15 + 1.8 * directory_hit + 1000 * title_exact),
                           str(_get(row, "doc_id")), str(_get(row, "section_id")), row))
    ranked.sort(key=lambda entry: entry[:3])
    cards, seen = [], set()
    evidence_floor = 0.38 * -ranked[0][0] if ranked and not (requested or titles or articles) else 0
    for score, doc, section, row in ranked:
        if -score < evidence_floor:
            break
        if (doc, section) in seen:
            continue
        seen.add((doc, section))
        evidence = {key: value for key in sorted(CARD_KEYS) if (value := _get(row, key)) is not None}
        evidence["highlights"] = _highlights(query, evidence["text"], highlight_adapter)
        cards.append(evidence)
        if len(cards) >= limit:
            break
    return _result("ok", "source_subsections", cards) if cards else _result("not_found", "no_evidence")
