"""Local BGE cross-encoder ranking for the desktop public-material composer."""
from functools import lru_cache
import logging
import math
from pathlib import Path
from threading import RLock

log = logging.getLogger(__name__)
_LOCK = RLock()



from collections import OrderedDict
from contextvars import ContextVar
import hashlib

_PUBLIC_CACHE=ContextVar("verified_public_rerank_cache",default=None)
_SCORES=OrderedDict()
_REQUIRED=("config.json","model.safetensors","tokenizer.json","tokenizer_config.json")

def _digest(text):return hashlib.sha256(text.encode("utf-8")).digest()

@lru_cache(maxsize=4)
def _fingerprint(stats):
    dig=hashlib.sha256()
    for path,size,mtime,ino in stats:
        with path.open("rb") as stream:dig.update(hashlib.file_digest(stream,"sha256").digest())
        st=path.stat()
        if (st.st_size,st.st_mtime_ns,st.st_ino)!=(size,mtime,ino):raise ValueError("reranker changed")
    return dig.digest()

def _signature(root):
    stats=[]
    optional=('special_tokens_map.json','added_tokens.json','sentencepiece.bpe.model','spiece.model','tokenizer.model','vocab.json','merges.txt')
    for name in (*_REQUIRED,*(n for n in optional if (root/n).exists())):
        p=root/name
        if not p.is_file() or p.resolve(strict=True)!=p:raise ValueError("incomplete local reranker")
        s=p.stat();stats.append((p,s.st_size,s.st_mtime_ns,s.st_ino))
    return _fingerprint(tuple(stats))

def _public_cache_scope(question,cards):
    from . import dashscope_sai as sai
    from core.config import settings
    try:
        if not sai.eligible_question(question):return None
        canonical=sai._approved_sections(sai._key(settings.regulations_snapshot_path))
        if all(canonical.get((c["title"],tuple(c["heading_path"])))==c["text"] for c in cards):
            return sai.APPROVED_SNAPSHOT
    except (OSError,ValueError,TypeError,KeyError):pass
    return None

@lru_cache(maxsize=1)
def _load(root,signature=None):
    from transformers import AutoModelForSequenceClassification, AutoTokenizer

    # A directory containing only a remote model name is never accepted.
    required = ("config.json", "model.safetensors", "tokenizer.json", "tokenizer_config.json")
    for name in required:
        p = root / name
        if not p.is_file() or p.resolve(strict=True) != p:
            raise ValueError("incomplete local reranker")
    tokenizer = AutoTokenizer.from_pretrained(str(root), local_files_only=True, trust_remote_code=False)
    model = AutoModelForSequenceClassification.from_pretrained(
        str(root), local_files_only=True, trust_remote_code=False, use_safetensors=True).eval()
    if model.config.model_type != "xlm-roberta" or model.config.num_labels != 1:
        raise ValueError("invalid local reranker")
    return tokenizer, model


def local_scores(question, passages):
    from core.config import settings
    from agent.core.request_control import check_cancelled

    bundled = Path(settings.regulations_bge_model_path).parent / "rerank-m3"
    explicit=getattr(settings,"regulations_rerank_model_path","")
    path=(Path(explicit) if explicit else bundled if bundled.is_absolute() and bundled.is_dir()
          else Path(settings.rerank_model))
    if not path.is_absolute():
        raise ValueError("local reranker not configured")
    root = path.resolve(strict=True)
    import torch

    # Acquire in short intervals so a queued request can observe cancellation.
    while not _LOCK.acquire(timeout=0.1):check_cancelled()
    try:
        check_cancelled()
        signature=_signature(root)
        public=_PUBLIC_CACHE.get()
        key=('published-table-view-1',public,signature,_digest(question),tuple(_digest(x) for x in passages)) if public else None
        if key is not None and key in _SCORES:
            _SCORES.move_to_end(key)
            return list(_SCORES[key])
        tokenizer,model=_load(root,signature)
        # Bucket by actual token count, tokenize only once, scatter scores back to the original
        # order; length changes padding cost, not which complete original the user sees.
        from .rank_input import projected
        model_passages=projected(question,passages) if public else passages
        enc=tokenizer([question]*len(passages),model_passages,padding=False,truncation=False)
        lengths=[len(v) for v in enc["input_ids"]]
        if any(n>8192 for n in lengths):raise ValueError("reranker token limit")
        indices=sorted(range(len(passages)),key=lengths.__getitem__)
        logits=[0.0]*len(passages)
        with torch.inference_mode():
            for i in range(0,len(indices),4):
                check_cancelled()
                group=indices[i:i+4]
                inputs=tokenizer.pad([{k:v[j] for k,v in enc.items()} for j in group],return_tensors="pt")
                for j,s in zip(group,model(**inputs).logits.flatten().tolist()):logits[j]=s
        check_cancelled()
        if key is not None and all(math.isfinite(v) for v in logits):
            _SCORES[key]=tuple(logits)
            if len(_SCORES)>128:_SCORES.popitem(last=False)
        return logits
    finally:_LOCK.release()


def related_materials(question, result, *, preferred=None):
    status = result["status"]
    if status != "ok" or not result["cards"]:
        from .service import answer_status_text

        status = status if status != "ok" else "not_found"
        return {"text":answer_status_text(status),"regulations_status":status,"regulation_cards":[]}

    cards, passages, seen = [], [], set()
    for row in result["cards"]:
        ident = row["doc_id"],row["section_id"]
        if ident in seen:
            continue
        seen.add(ident)
        title = row["title"]
        path = list(row.get("heading_path") or row.get("section_path") or ())
        cards.append({"title":title,"text":row["text"],"heading_path":path,
                      "highlights":row.get("highlights") or []})
        passages.append("\n".join([title,*[h for h in path if h != title],row["text"]]))
    try:
        handle=_PUBLIC_CACHE.set(_public_cache_scope(question,cards))
        try:scores = local_scores(question,passages)
        finally:_PUBLIC_CACHE.reset(handle)
        if len(scores) != len(cards) or not all(math.isfinite(s) for s in scores):
            raise ValueError("bad reranker output")
    except (InterruptedError,TimeoutError):
        raise
    except (ValueError,OSError,RuntimeError,ImportError) as exc:
        log.warning("public_material_rerank_unavailable kind=%s",type(exc).__name__)
        return {"text":"本地重排暂不可用，未返回未重排的资料。",
                "regulations_status":"unavailable","regulation_cards":[]}
    order=sorted(range(len(cards)),key=lambda i:-scores[i])
    if preferred:
        # Only links already seen in this K8 pool are eligible; nearest alternatives
        # still follow cross-encoder rank and no fourth card can be displayed.
        order=sorted(order,key=lambda i:(cards[i]['title'],tuple(cards[i]['heading_path'])) not in preferred)
    ranking=order[:3]
    from .public_interpretation import sai_interpretation
    from agent.core.request_control import check_cancelled

    ranked = [{**cards[i],"rank_group":"primary" if scores[i]==scores[ranking[0]] else "related"}
              for i in ranking]
    if any(len(card["text"]) > 4000 for card in ranked):
        # Do not silently clip a supposedly complete new ranked parent.
        return {"text":"原文超过桌面传输上限，本次未返回不完整条款。",
                "regulations_status":"unavailable","regulation_cards":[]}
    # Ranked cards are rendered inline by the desktop, not duplicated as a
    # title-only text stream. The text channel carries only SAI interpretation.
    check_cancelled()
    interpretation = sai_interpretation(question,ranked)
    check_cancelled()
    return {"text":interpretation,
            "regulations_status":"partial" if result.get("reason")=="partial_source_subsections" else "ok",
            "regulation_cards":ranked}
