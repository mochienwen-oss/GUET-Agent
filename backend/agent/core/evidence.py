# -*- coding: utf-8 -*-
"""证据身份哈希（来源去重与定位的单一口径）。"""
import hashlib
import json


def text_hash(text: str) -> str:
    return hashlib.sha1((text or "").strip().encode("utf-8")).hexdigest()[:16]


def chunk_id_of(document_id, chunk_idx) -> str | None:
    if document_id is None or chunk_idx is None:
        return None
    return "%s:%s" % (document_id, chunk_idx)


def args_hash(args: dict) -> str:
    raw = json.dumps(args or {}, sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:12]


def identity(source) -> str:
    """身份优先级：chunk_id → text_hash → title + line + heading_path。"""
    if source.chunk_id:
        return "c:" + source.chunk_id
    if (source.text or "").strip():
        return "t:" + (source.text_hash or text_hash(source.text))
    return "l:%s|%s|%s" % (source.title, source.line,
                            "/".join(source.heading_path or []))
