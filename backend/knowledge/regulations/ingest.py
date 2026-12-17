"""Strict, local-only regulation ingestion."""
from dataclasses import asdict
from datetime import date
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import unicodedata
from urllib.parse import urlsplit
from .contracts import ChildRecord, CorpusError, SectionRecord, Snapshot

MD = "-\u68c0\u7d22\u6b63\u6587.md"
META = "-\u6765\u6e90.json"
GATES = {"candidate_after_spot_check": "auto_cleaned",
         "candidate_after_visual_ocr_review": "ocr_visually_reviewed",
         "previously_verified_body": "reviewed_reference"}

def require(condition, message):
    if not condition:
        raise CorpusError(message)

def digest(content):
    return sha256(content).hexdigest()

def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)

CHILD_SCHEMA = 2

def snapshot(records, diagnostics=()):
    records, diagnostics = tuple(records), tuple(diagnostics)
    children = tuple(child for row in records for child in children_of(row))
    value = [CHILD_SCHEMA, [asdict(r) for r in records], diagnostics, [asdict(c) for c in children]]
    return Snapshot(digest(canonical(value).encode()), records, diagnostics, children)

def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        require(key not in obj, f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj

def key(text):
    return unicodedata.normalize("NFKC", text).casefold()

def safe_name(name):
    p = PurePosixPath(name)
    require(p.parts and not p.is_absolute() and p.as_posix() == name and all(
        part not in (".", "..") and not part.endswith((".", " ")) and
        not re.search(r'[\\:<>"|?*\x00-\x1f]', part) and
        not re.fullmatch(r"(?i:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])", part.split(".")[0])
        for part in p.parts), f"unsafe relative path {name!r}")
    return p

def safe_stat(path):
    s = path.lstat()
    require(not stat.S_ISLNK(s.st_mode) and not (getattr(s, "st_file_attributes", 0) & 0x400),
            f"symlink or reparse point rejected: {path}")
    return s

def read_regular(path):
    s = safe_stat(path)
    require(stat.S_ISREG(s.st_mode) and s.st_size <= 32*1024**2, f"not a bounded regular file: {path}")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(path, flags), "rb") as f:
        require(os.path.samestat(s, os.fstat(f.fileno())), f"input changed: {path}")
        raw = f.read(32*1024**2+1)
        after = os.fstat(f.fileno())
    require(len(raw) == s.st_size == after.st_size and s.st_mtime_ns == after.st_mtime_ns and
            os.path.samestat(s, safe_stat(path)), f"input changed: {path}")
    return raw

def check_pages(seq, total, empty=False):
    require(isinstance(seq, list) and (empty or seq) and
            all(type(i) is int and 1 <= i <= total for i in seq) and
            list(sorted(set(seq))) == seq, f"invalid PDF pages {seq!r}")
    return tuple(seq)

def iso_date(value):
    if value is not None:
        require(isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value), "invalid ISO date")
        date.fromisoformat(value)
    return value

def cells(line):
    row = line.strip()
    require(row.startswith("|") and row.endswith("|"), "unclosed pipe table row")
    result, current = [], ""
    for ch in row[1:]:
        if ch == "|":
            if (len(current) - len(current.rstrip("\\"))) % 2:
                current = current[:-1] + "|"
            else:
                result.append(current.strip())
                current = ""
        else:
            current += ch
    require(result and not current, "unclosed pipe table row")
    return result

def table_projections(lines, start):
    result, i = [], 0
    sep = re.compile(r":?-{3,}:?\Z")
    while i < len(lines):
        if not lines[i].lstrip().startswith("|"):
            require(not re.match(r"\s*<(?:table|tr|t[dh])\b", lines[i], re.I),
                    f"unsupported HTML table at line {start+i}")
            i += 1
            continue
        at = i
        while i < len(lines) and lines[i].lstrip().startswith("|"):
            i += 1
        try:
            block = [cells(line) for line in lines[at:i]]
            require(len(block) >= 3 and all(sep.fullmatch(c) for c in block[1]), "missing table separator/data")
            header = block[0]
            for row in block[2:]:
                require(len(row) == len(block[1]) == len(header), "inconsistent table widths")
                if any(row):
                    result.append(" | ".join(f"[{k}] {h}: {v}" if h else f"[{k}] {v}"
                                             for k,(h,v) in enumerate(zip(header,row),1)))
        except CorpusError as exc:
            raise CorpusError(f"table at Markdown line {start+at}: {exc}") from exc
    return tuple(result)

# Python Unicode code-point offsets are zero-based and end-exclusive.
# All generated offsets refer to the canonical parent text, never to PDF bytes.
CHILD_MAX_CHARS = 480
CHILD_OVERLAP_CHARS = 72

def _prose_offsets(text, begin, limit):
    while begin < limit:
        while begin < limit and text[begin].isspace():
            begin += 1
        if begin == limit:
            break
        end = min(begin + CHILD_MAX_CHARS, limit)
        if end < limit:
            tail = text[max(begin + CHILD_MAX_CHARS // 2, end - 160):end]
            boundaries = list(re.finditer(r"[\u3002\uff01\uff1f\uff1b!?;\n]", tail))
            if boundaries:
                end = end - len(tail) + boundaries[-1].end()
        trimmed = end
        while trimmed > begin and text[trimmed-1].isspace():
            trimmed -= 1
        if trimmed > begin:
            yield begin, trimmed
        if end >= limit:
            break
        begin = max(begin + 1, end - CHILD_OVERLAP_CHARS)

def children_of(row):
    text = row.text
    all_lines = text.split("\n")
    spans, offset = [], 0
    for line in all_lines:
        spans.append((offset,offset+len(line)))
        offset += len(line)+1

    def child(start,end,kind,projected=None):
        value = text[start:end]
        unique = f"{row.section_id}:{kind}:{start}:{end}:{digest(value.encode())}"
        return ChildRecord("child_"+digest(unique.encode()),row.section_id,value,start,end,kind,
                           value if projected is None else projected)

    prose = 0
    i = 0
    while i < len(all_lines):
        if not all_lines[i].lstrip().startswith("|"):
            i += 1
            continue
        first = i
        for start,end in _prose_offsets(text,prose,spans[first][0]):
            yield child(start,end,"prose")
        while i < len(all_lines) and all_lines[i].lstrip().startswith("|"):
            i += 1
        projections = iter(table_projections(all_lines[first:i],row.start_line+first))
        for j in range(first+2,i):
            if not any(cells(all_lines[j])):
                continue
            # A label with a blank/merged position is never inherited across rows.
            projected = next(projections)
            start,end = spans[j]
            yield child(start,end,"table_row",projected)
        prose = spans[i-1][1] + 1
    for start,end in _prose_offsets(text,prose,len(text)):
        yield child(start,end,"prose")


def project(raw, meta, seen):
    title, source, sha = meta["title"], meta["source_file"], meta["pdf_sha256"]
    require(isinstance(title, str) and title and title.strip() == title and "\n" not in title, "invalid title")
    require(safe_name(source).suffix == ".pdf", "source_file is not a relative PDF")
    require(isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha), "invalid PDF hash")
    require(meta["markdown_sha256"] == digest(raw), "Markdown SHA-256 mismatch")
    gate, status = meta["release_gate"], meta["version_status"]
    require(gate in GATES and meta["status"] == GATES[gate], "conflicting candidate gate/status")
    require(status == "unverified", "normative applicability not independently verified")
    require(meta["duplicate_of"] is None, "duplicate_of not supported in the clean corpus")
    number = meta["document_number"]
    require(number is None or isinstance(number, str) and number and number.strip() == number and "\n" not in number,
            "invalid document number")
    for k,v in (("hash",sha), ("source",key(source)), ("number",key(number) if number else None)):
        if v:
            require(v not in seen[k], f"duplicate or conflicting {k}: {v}")
            seen[k].add(v)
    total, modes = meta["total_pages"], meta["page_modes"]
    require(type(total) is int and total > 0 and isinstance(modes, dict) and
            all(k in {"text","ocr","blank"} and type(v) is int and v>0 for k,v in modes.items()) and
            sum(modes.values()) == total, "inconsistent PDF page modes/count")
    require(not check_pages(meta["review_pages"],total,True), "unresolved OCR review pages")
    if gate == "candidate_after_visual_ocr_review" or ("ocr" in modes and gate != "previously_verified_body"):
        require(check_pages(meta["ocr_verification"]["visually_checked_pdf_pages"],total) == tuple(range(1,total+1)),
                "OCR visual review does not cover all PDF pages")
    if gate == "previously_verified_body":
        require(isinstance(meta.get("body_verification"), str) and meta["body_verification"].strip(),
                "missing prior body verification")
    urls = meta["source_urls"]
    require(isinstance(urls, list), "invalid source_urls")
    for value in urls:
        require(isinstance(value,str) and not any(c.isspace() for c in value), "invalid source URL")
        u = urlsplit(value)
        require(u.scheme in {"https", "http"} and u.hostname and u.username is None and u.password is None,
                "invalid source URL scheme or authority")
    issue, effective = iso_date(meta["issue_date"]), iso_date(meta["effective_date"])
    doc_id, version_id = "reg_"+digest(key(title).encode())[:24], "pdf_"+sha
    lines = raw.decode("utf-8").split("\n")
    lines = [line.removesuffix("\r") for line in lines]
    require(lines[0] == "# "+title, "source and Markdown title differ")
    headings, ancestry, stack = {}, {}, []
    for no,line in enumerate(lines,1):
        match = re.fullmatch(r"(#{1,6}) +(\S.*?)\s*",line)
        if match:
            level = len(match[1])
            while stack and stack[-1][0]>=level:
                stack.pop()
            ancestry[no] = tuple(ancestor for _,_,ancestor in stack)
            stack.append((level,match[2],no))
            headings[no] = tuple(label for _,label,_ in stack)
    order = list(headings)
    ends = dict(zip(order,order[1:]+[len(lines)+1]))
    records, visited, chunks = [], set(), set()
    previous = 0
    for sec in meta["sections"]:
        n, path, chunk = sec["markdown_heading_line"],sec["heading_path"],sec["chunk_id"]
        require(type(n) is int and n>previous and n in headings and list(headings[n]) == path,
                f"section heading/path/order mismatch at Markdown line {n!r}")
        require(isinstance(chunk,str) and re.fullmatch(r"[A-Za-z0-9_-]+",chunk) and chunk not in chunks,
                f"invalid or duplicate chunk_id {chunk!r}")
        previous = n
        visited.add(n)
        chunks.add(chunk)
        pages = check_pages(sec["pdf_pages"],total)
        body_lines = [i for i in range(n+1,ends[n]) if lines[i-1].strip()]
        bounds = [body_lines[0],body_lines[-1]] if body_lines else None
        claimed = sec["markdown_body_lines"]
        require(claimed == bounds and (bounds is None or all(type(x) is int for x in claimed)),
                f"section {chunk} body span mismatch, expected {bounds!r}")
        if bounds:
            start,end = bounds
            body = lines[start-1:end]
            records.append(SectionRecord(doc_id,version_id,f"{version_id}:{chunk}",title,source,
                urls[0] if urls else None,issue,effective,status,"unverified",tuple(path),"\n".join(body),
                start,end,pages,table_projections(body,start),number,sha,gate,n,tuple(urls)))
    structural = {ancestor for n in visited for ancestor in ancestry[n]}
    for n in set(order)-visited:
        require(n in structural and not any(x.strip() for x in lines[n:ends[n]-1]), f"unmapped Markdown heading/body line {n}")
    require(records, "document has no evidence")
    return records

def read_corpus(root: Path) -> Snapshot:
    root = Path(root).absolute()
    pairs, paths = {}, set()
    def visit(directory):
        for item in sorted(directory.iterdir()):
            rel = item.relative_to(root).as_posix()
            safe_name(rel)
            k = key(rel)
            require(k not in paths, f"case or Unicode path collision: {rel}")
            paths.add(k)
            st = safe_stat(item)
            if stat.S_ISDIR(st.st_mode):
                visit(item)
                continue
            suffix = next((s for s in (MD,META) if rel.endswith(s)),None)
            require(suffix and stat.S_ISREG(st.st_mode),f"unexpected corpus entry: {rel}")
            pairs.setdefault(rel[:-len(suffix)],{})[suffix] = item
    try:
        for parent in reversed(root.parents):
            safe_stat(parent)
        require(stat.S_ISDIR(safe_stat(root).st_mode), f"not a directory: {root}")
        visit(root)
        require(pairs, "empty corpus")
        records, seen = [], {"hash":set(),"source":set(),"number":set()}
        for stem,pair in sorted(pairs.items()):
            require(set(pair) == {MD,META}, f"orphan corpus entry: {stem}")
            try:
                m = json.loads(read_regular(pair[META]).decode("utf-8"),object_pairs_hook=unique_object)
                records.extend(project(read_regular(pair[MD]),m,seen))
            except (ValueError,TypeError,KeyError,AttributeError,OSError) as exc:
                raise CorpusError(f"{stem}: {exc}") from exc
        versions = {}
        for row in records:
            versions.setdefault(row.doc_id,set()).add(row.version_id)
        return snapshot(records,(f"{d}: multiple unverified revisions; no normative default" for d,v in sorted(versions.items()) if len(v)>1))
    except OSError as exc:
        raise CorpusError(str(exc)) from exc
