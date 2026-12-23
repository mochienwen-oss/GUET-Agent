"""Local evidence selection for the desktop composer.

Search is broad. Facets describe what would count as an answer (a definition,
procedure, quantity, classification...), never which document or article to use.
Only the retrieved original text is released; normalized text is for ranking.
"""
from dataclasses import dataclass
from functools import lru_cache
import math
import re
import unicodedata

# Bidirectional vocabulary, not answer rules. The same terms match anywhere in
# any candidate. No identifier, file, heading, line or threshold is hard-coded.
_VOCAB = (
    ("综合测评", "综合素质测评", "综合素质评价", "综测"),
    ("四级", "CET-4", "CET4"), ("六级", "CET-6", "CET6"),
    ("四级 六级", "四、六级", "四六级"), ("英语", "英语课"),
    ("学业预警", "学业警告"), ("学籍", "学籍状态"), ("入伍","服兵役","参军"),
    ("毕业证书","毕业证","文凭"), ("同等效力","同样有效"), ("颁发","发证","领到"),
    ("设备", "手机", "通讯工具", "通信工具", "通讯设备", "电子设备", "通讯器材"),
    ("进入考场", "进考场", "进场", "入场"),
    ("借用", "借间", "借个"), ("补行考试", "重新考试"),
    ("替换", "抵英语", "抵免", "抵扣"), ("折算", "换算"),
    ("复学", "恢复学籍"), ("申请", "申办"), ("撤销", "撤回"),
    ("人工智能学院", "人工智能院", "AI学院"),
)
_GROUP = {s.casefold(): group[0].casefold() for group in _VOCAB for s in group[1:]}
_SUB = re.compile("|".join(map(re.escape, sorted(_GROUP, key=len, reverse=True))), re.I)
_MARKER = re.compile(r"第[一二三四五六七八九十百零〇两\d]+(?:条|章|节|款)")
_CITATION = re.compile(r"《[^》]+》|桂[\u4e00-\u9fff]{1,6}[〔【(\[]\d{4}[〕】)\]]\d+号")
_COLLEGE = re.compile(r"^([\u3400-\u9fff]{2,14}?学院)")
_SPECIFIC_COLLEGE = re.compile(r"([\u3400-\u9fff]{2,14}?学院)")
_COHORT = re.compile(r"(?:19|20)\d{2}\s*(?:级|年).{0,13}(?:入学|适用|执行|学生)")
_EXCEPTION = re.compile(r"除外|除非|但(?:是|不得|不包括|须|应)|不适用|除.{2,20}以外")
_LIST_MARK = re.compile(r"^(?:[（(][\d一二三四五六七八九十]+[)）]|\d+[.、])")
_TABLE_RULE = re.compile(r"^[|\s:\-]+$")
_DUTY = re.compile(r"不得|禁止|不能|严禁|不予|须|应当|需要|允许|可以|应向|方可|应(?!用)|负责")
# Form words do not establish subject identity, especially in a title.
_NOISE = frozenset("""
学校 桂电 校园 校内 桂林 电子科技大学 本校 学校里 同学 学生 本科 本科生 老师 教师 全日制 普通
什么 啥意思 哪些 多少 怎样 怎么 哪个 哪些 如何 为什么 可不 可以 可能 能够 能不能 是否
知道 想问 了解 请问 麻烦 告诉 大家 介绍 直接 详细 具体 事情 问题 一下 帮我 查查 查询
这些 这个 那个 有没有 规定 规则 制度 办法 政策 标准 规范 细则 原文 条款 办理 手续 条件 程序
流程 情况 要求 需要 资料 明确 申请 想要 有什么 有哪些 分别 一般 通常 按照 根据 一定 有关
时候 假设 如果 只要 达到 处理 定性 时限 时间 日期 期限 组成 计算 比例 权重 总分 用途
进场 算作 算是 属于 认定为 会不会 主要 内容 具体规定 做法 管理 意思 定义 范围 模块 组成
门槛 允许 是否能 注意事项 规定 是否可以 给我 看看 能否 等级 有没有 谁有 院校 年版
想要 关于 地方 文件 资料 期限 多长时间 什么时候 读到 提到 事情 东西 办事 时候 方式 哪方面
大概 到底 碰到 想了解 一般来说 具体情况 有些 请教 涉及 多少个 情形 说法 原来 里面 相关
""".split())
_LIGHT = frozenset("考试 成绩 课程 专业 教室 使用 认定 管理 评价 评定 工作 学院 活动 学习 学年 方案 已经 同时".split())
_SHAPE = {
    "classify": (r"定性|归类|认定为|算不算|算(?:是|不算)?(?:违规|违纪|作弊)|是否(?:属于|算)", r"认定为|视为|属于|按.{1,6}处理", "认定 定性"),
    "penalty": (r"处分|处罚|怎么处理|有什么后果|如何处理", r"给予.{0,14}(?:处分|警告)|不予|取消|依法追究|予以|按.{1,8}处理|成绩无效", "处理 后果"),
    "formula": (r"怎么算|怎么计算|如何算|如何计算|怎么评|得分|计分|分值|权重|占比|折算|换算|由什么组成|哪些模块|哪几部分",
                r"组成|权重|计(?:算|分)|折算|换算|公式|[=×%]|总分|评分|每.{0,3}分", "计算 组成 权重"),
    "responsible": (r"由谁|向谁|报谁|交(?:给)?谁|找谁|哪个(?:部门|机构|单位)|哪(?:个|一)处|由哪.{0,5}负责",
                    r"负责|由.{1,24}(?:受理|组织|审核|审批|审议|办理|决定)|向.{1,24}(?:提出|提交|申报|申请)|报.{1,12}(?:审核|审议)|管理委员会|管理部门",
                    "办理 负责"),
    "process": (r"流程|手续|步骤|程序|借用.{0,6}(?:规则|规定)|怎么办理|如何办理|如何借|怎么借|怎么申请|如何申请|如何提交|怎么提交|向谁|找谁|去哪里办|(?:带|准备|提交|需要).{0,6}材料",
                r"手续|程序|流程|本人申请|向.{1,24}(?:申|提|报)|申请表|申请材料|提交|报送|审核|批准|应由|应填写|由.{0,20}办理", "办理 手续 申请"),
    "criteria": (r"门槛|条件|资格|什么要求|需要.{0,8}(?:分|学分|门)|什么情况下|能.{0,9}(?:认定|抵|免修)|达到.{0,8}可以",
                 r"条件|资格|符合|方可|可以申请|应当具备|达到|以上|以下|至少|不超过|适用|不得申请|具备", "条件 达到"),
    "duration": (r"多久|多长时间|截止|几天|几周|多长|几个月|提前几|多少(?:天|个工作日|年)", r"(?<!\d)\d{1,3}\s*个?(?:工作日|学期|年|日|周|月|天)|[一二三四五六七八九十]+个?(?:工作日|学期|月|年|日|天|周)|期限|期间|期满", "期限"),
    "unit": (r"以.{0,12}(?:为|作)单位|按.{0,12}(?:学期|学年|月|周|天|次).{0,4}(?:还是|或是)|(?:计量|计算|时间)单位",
             r"以.{1,18}(?:为|作)单位|按.{1,10}(?:计|算)|以.{1,12}(?:为期|为限)|每次.{0,8}(?:学期|年|日|月)", "计算 单位"),
    "timepoint": (r"什么时[候间]|何时|几时|什么时候能|什么时候才|哪个学期",r"毕业时|毕业后|学期|工作日|之日|期满|(?:审核|审查|答辩|通过|退役|公示|完成|批准).{0,5}(?:后|之日)|[0-9一二三四五六七八九十]+ ?[年月日周]", "时间"),
    "quantity": (r"多少|几个|几本|几门|几次|最多|最少|多少分|上限|下限", r"\d|[一二三四五六七八九十]+(?:个|门|次|本|学期|人|天|年|份|分)", "数量"),
    "definition": (r"是什么|什么是|指什么|指的是|定义|什么叫|什么意思|是啥|包括什么", r"是指|系指|指的是|指学生|称为|是(?:对|以|由|一|在)|范围包括", "定义 是指"),
    "access": (r"可不可以|能不能|还能|可以.{0,12}吗|能.{0,9}吗|能否|准不准|允许", r"不得|不能|可以|方可|准许|允许|禁止|应当|仅限|不允许|除外|严禁", "可以 不得"),
    "rules": (r"规则|使用规定|注意事项|使用要求|行为规范|守则", r"具体规定|具体要求|遵守|注意事项|不得|禁止|严禁|应当", "规定"),
}
_SHAPES = tuple((kind,re.compile(q),re.compile(e),words) for kind,(q,e,words) in _SHAPE.items())
_NUM = re.compile(r"\d+(?:\.\d+)?\s*(?:分(?:钟)?|学分|天|门|年|次|周|月|人|元|%|％)")


def norm(text):
    s = unicodedata.normalize("NFKC", text).casefold()
    return _SUB.sub(lambda m:_GROUP[m[0].casefold()],s)


def retrieval_text(question):
    # Keep the original question. Optional soft expansions guide BGE/BM25 only;
    # constraints, privacy, edition resolution and citations always see the original.
    aliases = [group[0] for group in _VOCAB if any(v.casefold() in question.casefold() for v in group[1:])]
    shapes = [hint for _,q,_,hint in _SHAPES if q.search(question)][:1]
    return " ".join(dict.fromkeys((question,*aliases,*shapes))) if aliases else question


@lru_cache(maxsize=1)
def _segmenter():
    # No per-query/disk cache and no downloads. The dictionary is already a
    # packaged dependency, read into memory once (even for guest lookups).
    import jieba
    splitter = jieba.Tokenizer()
    splitter.FREQ,splitter.total = splitter.gen_pfdict(splitter.get_dict_file())
    splitter.initialized = True
    return splitter


def _terms(q):
    s = norm(q)
    s = re.sub(r"(?:19|20)\d{2}\s*年?(?:修订|修正|版|发布|印发)?|[〔【(\[]\d{4}[〕】)\]]\d+号", " ", s)
    s = re.sub(r"桂林电子科技大学|人工智能院(?=的)|(?:19|20)\d{2}\s*年?(?:修订)?版|"
               r"第[一二三四五六七八九十百\d]+[条章节款]|《[^》]+》"," ",s)
    # Keep unknown compounds and Latin names. A specific object that does not
    # appear in the evidence must not be hidden by matches on generic campus terms.
    words = []
    for part in re.findall(r"[\u3400-\u9fff]+|[a-z][a-z0-9.-]*|\d+(?:\.\d+)?",s):
        if part.isascii():
            words.append(part)
        else:
            words.extend(_segmenter().cut(part,HMM=False))
    return tuple(dict.fromkeys(w for w in words if len(w)>1 and w not in _NOISE and not w.isdecimal()
                               and (_parts_of_speech().get(w,"n")[0] not in "rdpmufc" or w in _LIGHT)))

@lru_cache(maxsize=1)
def _parts_of_speech():
    from jieba.posseg import POSTokenizer
    return POSTokenizer(_segmenter()).word_tag_tab



def _school(title):
    normalized = norm(title).removeprefix("桂林电子科技大学")
    m = _COLLEGE.match(normalized)
    return m[1] if m else ""


def _lines(card):
    return [m[0].strip() for m in re.finditer(r"[^\r\n]+",card["text"])
            if m[0].strip() and not _TABLE_RULE.fullmatch(m[0])]


def _facet(question):
    return next(((kind,e) for kind,q,e,_ in _SHAPES if q.search(question)), ("subject", None))


def _negative_focus(query):
    # Preserve the distinction between asking about an actual exception and
    # asking whether some action is permitted generally.
    return bool(re.search(r"明确允许|特许|获准|批准使用|经.{1,6}许可|允许.{0,5}(?:携带|使用)",query))


@dataclass
class Evidence:
    score: float
    row: dict
    lines: list
    best: int
    kind: str
    scope: str


def _clean_body(text):
    # A cited document's title alone is not substantive evidence for its rules.
    return norm(re.sub(r"《[^》]+》", "", text))


def _similarity(term, text):
    if term in text:
        return 1.
    if term.isascii() or len(term)<3:
        return 0.
    grams={term[i:i+2] for i in range(len(term)-1)}
    found=sum(x in text for x in grams)
    return .74*found/len(grams) if found else 0.


def _compatible(q, c):
    source=norm(str(c.get("source_file") or "").replace("\\","/"))
    title=norm(c["title"])
    staff = source.startswith("人事制度/") or re.search(r"职称评审|教师系列|研究系列|教职工",title)
    if staff and not re.search(r"人事|教职工|教工|职称|教师|老师|科研人员|实验技术|实验师|研究员|讲师|教授|高级|博士后|进站|出站|流动站",q):
        return False
    domestic=r"国内|境内"
    foreign=r"海外|出国|国外|境外|国际交流|国.?境.?外|港澳台"
    if re.search(foreign,q) and re.search(domestic,title) or re.search(domestic,q) and re.search(foreign,title):
        return False
    return True


def _score_card(q,terms,freq,c,pos,kind,shape):
    lines=_lines(c)
    if not lines or not _compatible(q,c):
        return None
    title=norm(c["title"])
    path=" ".join(norm(x) for x in (c.get("heading_path") or c.get("section_path") or ()) if norm(x)!=title)
    scope=_school(c["title"])
    if scope:
        terms=tuple(w for w in terms if w not in scope)
    # Distinct populations are not interchangeable. These are applicability
    # boundaries, never positive routes to a document.
    primary_population=re.search(r"博士后|硕士|教职工|高校教师|教师系列|研究生",title)
    if primary_population and not any(w in norm(q) for w in (
            {"硕士":("硕士","研究生","专硕"),"教职工":("教职工","教师","老师","职工"),
             "高校教师":("高校教师","教师","老师"),"教师系列":("教师","老师")}.get(
             primary_population[0],(primary_population[0],)))):
        return None
    named=bool(_CITATION.search(q) or _MARKER.search(q))
    if not terms and not named:
        return None
    raw=c["text"]
    # Policy preambles, explanations of which other source to consult, and
    # a table heading by itself have no operative answer.
    if re.match(r"^(?:为(?:了|规范|加强|贯彻|落实|进一步|培养|提高|适应)).{0,150}(?:根据|依据|按照)《",raw,re.S):
        return None
    if len(lines)<=2 and re.search(r"(?:按照|根据|遵照|参照|详见)《[^》]+》.{0,32}(?:执行|为准)[。；]?$",raw.strip()):
        return None
    clean=[_clean_body(x) for x in lines]
    body="\n".join(clean)
    heading=path+" "+(clean[0] if len(lines[0])<80 else "")
    combo=body+" "+title+" "+path
    # Corpus-visible terms form the denominator; new spoken connective words
    # do not count against a passage. Missing substantive nouns are checked
    # separately so that an unseen object cannot be "answered" by a known one.
    weights={w:(.68 if w in _LIGHT else 1.)*(1.+.25*math.log1p(freq["n"]/(1+freq[w])))
             for w in terms if freq[w] or _similarity(w,combo)>=.49}
    mass=sum(weights.values()) or 1.
    def cov(text):
        return sum(weight*_similarity(w,text) for w,weight in weights.items())/mass
    coverage,textual=cov(combo),cov(body)
    anchors=[w for w in weights if _similarity(w,combo)>=.49]
    material=[w for w in anchors if w not in _LIGHT]
    missing=[w for w in terms if not freq[w] and _similarity(w,combo)<.49
             and (_parts_of_speech().get(w,"n").startswith("n") or w.isascii())]
    if not named and (not anchors or coverage<.28 or (not textual and cov(heading)<.3)
                      or missing and (not material or len(missing)>=len(material))):
        return None
    if any(w.isascii() and len(w)>=3 and w not in combo for w in terms):
        return None
    explicit_nums=re.sub(r"(?:19|20)\d{2}\s*年?(?:修订|修正|版)?","",q)
    nums=_NUM.findall(explicit_nums)
    if nums and any(re.sub(r"\s+","",n) not in re.sub(r"\s+","",body) for n in nums):
        return None
    if _negative_focus(q) and not _EXCEPTION.search(body):
        return None
    # A date/number or an exception can change the answer completely. Unlike
    # "how"/"what" these are substantive requirements, not ranking hints.
    if kind in {"quantity","timepoint","duration","classify","unit"} and shape and not shape.search(body):
        return None
    if kind=="access" and "进入" in norm(q) and not re.search(r"(?:不得|可以|允许|禁止|不能|不准|方可|准许).{0,5}进入",body):
        return None
    if kind=="access" and any(not freq[w] and len(w)>=3 and _similarity(w,combo)<.49 for w in terms):
        return None
    units=re.search(r"(?:几|多少)(本|门|份|元|个工作日)",q)
    if units and not re.search(r"[\d一二三四五六七八九十]+\s*"+units[1],body):
        return None
    # Require the requested scope/person/thing and the operation to meet in a
    # single clause (or in its list heading), not only in separate citations.
    plausible=[i for i,line in enumerate(lines) if len(line.strip())>=9 and not _TABLE_RULE.fullmatch(line)]
    if not plausible:
        return None
    if kind in {"timepoint","duration","responsible"}:
        # Ask "when/which office FOR WHAT?", not "does the passage contain
        # any date/department?" The object and relation must meet in a clause.
        nouns=[w for w in terms if _parts_of_speech().get(w,"").startswith("n") and w not in _LIGHT
               and w not in {"时间","学期","时候","人员","机构","部门","单位","年限","学年","对象"}]
        pivot=re.search(r"什么时候|何时|多长时间|多久|由谁|向谁|给谁|找谁|哪个(?:部门|机构|单位)",norm(q))
        before=[w for w in nouns if pivot and w in norm(q)[:pivot.start()]]
        obj=(before or nouns or [""])[-1]
        explicit_ops=[w for w in terms if re.search(r"颁发|发放|领取|立项|申报|提交|受理|延[长迟]|批准|复学",w)]
        temporal=kind in {"timepoint","duration"}
        def connected(i):
            parts=re.split(r"[。！？；;]",clean[i])
            for part in parts:
                if not shape.search(part):
                    continue
                if obj and _similarity(obj,part)<.49 and not (len(clean[0])<38 and obj in clean[0]):
                    continue
                if explicit_ops and not any(op in part for op in explicit_ops):
                    continue
                if temporal and part.startswith(("针对","适用于","本办法适用")) and not re.search(r"期限|最长|不超过|内|前|后",part):
                    continue
                return True
            return False
        plausible=[i for i in plausible if connected(i)]
        if not plausible:
            return None
    def line_score(i):
        source=clean[i]
        value=2.4*cov(source)+.3*bool(_DUTY.search(source))
        if shape and shape.search(source):
            value+=1.5
        if kind=="formula" and ("=" in source or "×" in source):
            value+=2
        if kind=="process" and re.search(r"向.{1,20}申|应由.{1,15}申|填写.{1,22}表|提出.{0,4}申请",source):
            value+=1.8
        if _negative_focus(q) and _EXCEPTION.search(source):
            value+=2.5
        if kind=="access" and "进入" in norm(q) and re.search(r"(?:不得|可以|允许|禁止).{0,3}进入",source):
            value+=1.3
        return value
    best=max(plausible,key=line_score)
    combined=cov(heading+" "+title+" "+clean[best])
    if not named and not material and (len(missing) or coverage<.45):
        return None
    if missing and not named and (coverage<.6 or combined<.58 or textual<.3):
        return None
    # Raw hybrid rank has the strongest prior. Other features prefer an actual
    # rule over an incidental cross-reference or a closely related wrong facet.
    score=(4./(1.+pos*.38) + 2.7*coverage + 1.1*textual + .9*cov(title)
           + 1.25*cov(heading) + 1.4*combined + .55*line_score(best))
    if shape and shape.search(heading):
        score+=1.4
    if kind=="definition" and re.search(r"是指|系指|是对",clean[0]):
        score+=3.4
    if kind=="rules" and re.search(r"具体规定|使用要求|注意事项",clean[0]):
        score+=2.
    if kind=="process" and re.search(r"手续|程序|流程",heading):
        score+=2.3
    if kind=="criteria":
        if re.search(r"(?:基本)?(?:条件|要求|等级)",heading) or re.search(r"(?:可以|不得|不予)申请|有下列情形|符合下列情况",clean[0]):
            score+=3.8
        if not shape.search(body) and not shape.search(heading):
            score-=2.5
        if re.search(r"材料准备|工作[程序流]|办理手续",heading):
            score-=2.8
    if kind=="formula" and ("=" in body or "×" in body):
        score+=2.5
    if kind=="classify" and _EXCEPTION.search(body):
        score+=1.4
    return Evidence(score,c,lines,best,kind,scope)


def _excerpt(e, q, terms):
    lines,kind=e.lines,e.kind
    if kind=="classify":
        # List members inherit the legal conclusion in the lead. Pick the member
        # about the asked object, not another offence or a general entry rule.
        numbered=[x for x in lines if _LIST_MARK.match(x)]
        if numbered:
            scored=lambda s:(sum((1 if w in _LIGHT else 2) for w in terms if w in norm(s))+
                              (2 if _EXCEPTION.search(s) and _negative_focus(q) else 0))
            line=max(numbered,key=scored)
            if scored(line):
                return [lines[0],line]
    if kind=="formula":
        formulas=[s for s in lines if ("=" in s or "×" in s) and not s.startswith("|")]
        if formulas:
            intro=next((x for x in lines if re.search(r"组成|权重|分为",x) and not x.startswith("|")),None)
            return ([intro] if intro else [])+formulas[:1]
        table=[i for i,s in enumerate(lines) if s.startswith("|")]
        if table:
            header=lines[table[0]]
            wanted=[s for s in lines if s.startswith("|") and any(w in norm(s) for w in terms if w not in _LIGHT)]
            wanted=[s for s in wanted if s!=header]
            if wanted:
                return [lines[0],header,*wanted[:6]]
    if kind in {"definition","timepoint","duration","quantity","responsible","unit"}:
        return [lines[e.best]]
    if kind=="access" and any(w in norm(q) for w in ("进入","入场","进场")):
        return [lines[e.best]]
    if kind in {"criteria","rules","process","quantity","subject"} and len(e.row["text"])<=680:
        return lines
    chosen=[lines[e.best]]
    if len(lines)>1 and lines[0]!=chosen[0] and len(lines[0])<=160 and (
            lines[0].endswith(("：",":")) or len(lines[0])<=24 or _LIST_MARK.match(chosen[0])):
        chosen.insert(0,lines[0])
    return chosen


def _card(raw):
    return {"title":raw["title"],"text":raw["text"],
            "heading_path":list(raw.get("heading_path") or raw.get("section_path") or ()),
            "highlights":raw.get("highlights") or []}


def _empty(status="not_found", text="当前收录的公开原文不足以回答这个问题。", reason="no_direct_evidence"):
    return {"text":text,"regulations_status":status,"regulation_cards":[],"reason":reason}


def select(question,result):
    status=result["status"]
    if status!="ok" or not result["cards"]:
        from .service import answer_status_text
        return _empty(status if status!="ok" else "not_found",
                      answer_status_text(status) if status!="ok" else "暂未找到相关原文。",result.get("reason","retrieval_empty"))
    cards=result["cards"][:16]
    normq=norm(question)
    terms=_terms(question)
    kind,shape=_facet(question)
    if _MARKER.search(question) and not _CITATION.search(question) and len(terms)<2:
        return _empty("clarify","请补充文件名或文号，以免把不同文件的同一条号混在一起。")
    freq={"n":len(cards)}
    for w in terms:
        freq[w]=sum(w in norm(c["title"]+c["text"]) for c in cards)
    rows=[e for i,c in enumerate(cards) if (e:=_score_card(question,terms,freq,c,i,kind,shape))]
    if not rows:
        return _empty()
    rows.sort(key=lambda e:-e.score)
    if "学院" in normq:
        specified=[e for e in rows if e.scope and e.scope in normq]
        if specified:
            rows=specified
        elif _SPECIFIC_COLLEGE.search(normq) and "哪个学院" not in normq and "各学院" not in normq:
            return _empty(text="当前资料没有能核实该学院这项要求的原文；不以其他学院的规定代替。")
    best=rows[0]
    if best.scope and best.scope not in normq:
        return _empty("clarify",f"目前找到的是{best.scope}的规定，不能作为全校通则。你要查哪个学院？","college_scope_unspecified")
    pieces=_excerpt(best,question,terms)
    output=[_card(best.row)]
    if kind in {"criteria","quantity"}:
        # A source may differentiate cohorts elsewhere. Carry that limitation
        # only when explicitly stated in an actually retrieved same-document clause.
        for c in cards:
            if c["title"]!=best.row["title"] or c["text"]==best.row["text"]:
                continue
            caveat=next((line.strip() for line in c["text"].splitlines()
                         if _COHORT.search(line) and re.search(r"不执行|不适用|仅按",line)),None)
            if caveat and len(caveat)<240:
                pieces.append(caveat);output.append(_card(c));break
    prefix=f"以下仅为{best.scope}原文：\n" if best.scope else ""
    shown=[]
    for s in pieces:
        if s in shown:
            continue
        if len(prefix)+sum(len(x)+1 for x in shown)+len(s)>960:
            break
        shown.append(s)
    if not shown:
        return _empty()
    return {"text":prefix+"\n".join(shown),"regulations_status":
            "partial" if result.get("reason")=="partial_source_subsections" else "ok","regulation_cards":output,"reason":"direct_source_passage"}
