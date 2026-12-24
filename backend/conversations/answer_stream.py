"""Exact streaming boundaries and source-backed emphasis."""
import re

_BREAK = frozenset("\u3002\uff01\uff1f\uff1b\n")
_KEY = re.compile(r"A[\u00d7x][0-9.]+|[0-9]+\s*\u2264\s*A\s*<\s*[0-9]+|A[\u2265\u2264]\s*[0-9]+|[0-9]+(?:\.[0-9]+)?\s*(?:\u5206\u949f|\u5b66\u5206|\u5206|\u5468|\u5929|\u95e8|\u5e74)(?:\u53ca\u4ee5\u4e0a|\u53ca\u4ee5\u4e0b)?|\u9ec4\u8272\u9884\u8b66|\u6a59\u8272\u9884\u8b66|\u7ea2\u8272\u9884\u8b66|\u9000\u5b66\u9884\u8b66|\u7559\u6821\u5bdf\u770b|\u53ef\u7533\u8bf7\u8ba4\u5b9a|\u63d0\u524d\u4e00\u4e2a\u5de5\u4f5c\u65e5|\u6559\u52a1\u5904\u6559\u52a1\u79d1|\u6821\u56e2\u59d4|\u8ba4\u5b9a\u4e3a\u8003\u8bd5\u4f5c\u5f0a|\u89c4\u5b9a\u5141\u8bb8\u4f7f\u7528\u7684\u8bbe\u5907\u9664\u5916|\u521b\u65b0\u521b\u4e1a\u5b9e\u8df5|\u521b\u65b0\u521b\u4e1a\u62d3\u5c55")

def answer_chunks(text, size=24):
    """Yield exact nonempty chunks; prefer sentence boundaries."""
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        for position in range(start + max(4, size // 3), end):
            if text[position] in _BREAK:
                end = position + 1
                break
        yield text[start:end]
        start = end

def answer_highlights(text, cards, limit=12):
    """Offsets are Unicode code points and all values originate in supplied evidence."""
    sources, spans = [], []
    for card in (cards or [])[:5]:
        if not isinstance(card, dict) or not isinstance(card.get("text"), str):
            continue
        body = card["text"]
        sources.append(body)
        for span in card.get("highlights") or []:
            if not isinstance(span, dict):
                continue
            part, a, b = span.get("text"), span.get("start"), span.get("end")
            if (isinstance(part, str) and 2 <= len(part) <= 160 and type(a) is int and type(b) is int
                    and 0 <= a < b <= len(body) and body[a:b] == part):
                pos = text.find(part)
                if pos >= 0:
                    spans.append((pos, pos + len(part), part))
    for match in _KEY.finditer(text):
        if any(match[0] in body for body in sources):
            spans.append((match.start(), match.end(), match[0]))
    result, end = [], 0
    for start, stop, part in sorted(set(spans), key=lambda row: (row[0], -row[1])):
        if start >= end and len(result) < limit:
            result.append({"start": start, "end": stop, "text": part})
            end = stop
    return result


def _source_sentences(body):
    """Choose original, addressable clauses; never normalize span offsets."""
    for match in re.finditer(r"[^\r\n。！？；!?;]+[。！？；!?;]?",body):
        start,end=match.span()
        while start<end and body[start].isspace():start+=1
        while end>start and body[end-1].isspace():end-=1
        while start<end:
            stop=min(end,start+160)
            if stop<end:
                # A long legal sentence can be divided at its own punctuation
                # for the existing 160-codepoint display contract.
                boundary=max((i+1 for i in range(start+1,stop) if body[i] in "，、,：:"),default=stop)
                stop=boundary
            if body[start:stop].strip():yield start,stop
            start=stop

def _visual_support(piece,statement,occupied):
    """Exact shared fragments in one actual answer statement, excluding used text."""
    matches=[]
    for run in re.finditer(r"[\u3400-\u9fff\U00020000-\U0002fa1f]+|[a-z0-9]+(?:\.[0-9]+)?",piece):
        word=run.group()
        if re.fullmatch(r"[\u3400-\u9fff\U00020000-\U0002fa1f]+",word):
            for i in range(len(word)-1):
                # Extend a real contiguous shared phrase, never join dislocated
                # bigrams into an invented longer match.
                for occurrence in re.finditer("(?="+re.escape(word[i:i+2])+")",statement):
                    a=occurrence.start();n=2
                    if occupied.intersection((a,a+1)):continue
                    while i+n<len(word) and a+n<len(statement) and a+n not in occupied and word[i+n]==statement[a+n]:
                        n+=1
                    matches.append((n,run.start()+i,a,word[i:i+n]))
        elif len(word)>=2:
            for occurrence in re.finditer(r"(?<![a-z0-9.])"+re.escape(word)+r"(?![a-z0-9.])",statement):
                a,b=occurrence.span()
                if not occupied.intersection(range(a,b)):
                    matches.append((len(word),run.start(),a,word))
    source,answer,seen=set(),set(),set()
    for n,s,a,word in sorted(matches,key=lambda v:(-v[0],v[1],v[2])):
        sr=set(range(s,s+n));ar=set(range(a,a+n))
        if word in seen or source&sr or answer&ar:continue
        source.update(sr);answer.update(ar);seen.add(word)
    groups=tuple(seen)
    total=sum(map(len,groups))
    largest=max(map(len,groups),default=0)
    topics=[g for g in groups if re.search(r"[a-z\u3400-\u9fff\U00020000-\U0002fa1f]",g)]
    formula=any(re.search(r"\d+\.\d{3,}",g) for g in groups) and bool(topics)
    # Preserve prior multi-fragment qualification, now on actual answer
    # phrases only. A short single quoted part can support most of a short
    # original sentence; isolated common topic fragments cannot.
    substantial=largest>=4 and largest*2>=sum(ch.isalnum() for ch in piece)
    if topics and (largest>=6 or formula or
            (len(groups)>=2 and largest>=4 and total>=7) or
            (len(groups)>=3 and total>=8 and len(topics)>=2) or
            (len(groups)==1 and substantial)):
        return (total,largest,sum(len(g)**2 for g in groups)),answer,groups
    return None


def source_highlights(question,answer,cards):
    """Display only: one specific answer phrase need not light every matching card."""
    from unicodedata import normalize
    from knowledge.regulations.dashscope_sai import verified_source
    from knowledge.regulations.search import _highlights
    q=normalize("NFKC",question).casefold()
    pool=[];spans=[[] for _ in cards]
    for i,card in enumerate(cards):
        if not verified_source(card):continue
        body=card["text"]
        spans[i]=[h for h in _highlights(q,body,lambda *_:card.get("highlights") or []) if len(h["text"])<=160]
        for start,end in _source_sentences(body):
            piece=body[start:end]
            pool.append((i,start,end,piece,normalize("NFKC",piece).casefold()))
    distinct={row[-1] for row in pool}
    for start,end in _source_sentences(answer):
        statement=normalize("NFKC",answer[start:end]).casefold()
        occupied=set();used=set()
        while True:
            candidates=[]
            for n,(i,s,e,piece,norm) in enumerate(pool):
                if n in used:continue
                support=_visual_support(norm,statement,occupied)
                if not support:continue
                score,covered,groups=support
                # One repeated topic in different original sentences is not
                # sufficient to tell which sentence backs the actual response.
                if len(groups)==1 and sum(groups[0] in other for other in distinct)>1:continue
                candidates.append((score,cards[i].get("rank_group")=="primary",-i,-s,n,covered))
            if not candidates:break
            _,_,_,_,n,covered=max(candidates,key=lambda value:value[:5])
            i,s,e,piece,_=pool[n];used.add(n)
            occupied.update(covered)
            if len(spans[i])<12 and not any(h["text"]==piece or h["start"]<e and s<h["end"] for h in spans[i]):
                spans[i].append({"start":s,"end":e,"text":piece})
    return [{**card,"highlights":_highlights(q,card["text"],lambda *_:sorted(spans[i],key=lambda h:h["start"]))}
            for i,card in enumerate(cards)]
