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
