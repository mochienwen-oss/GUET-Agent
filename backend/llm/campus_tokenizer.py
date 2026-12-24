"""Count content with the tokenizer of the pinned DashScope model, never a retriever.
Offline/portable: optional public tokenizer only; no model weight/API key or implicit download.
Wire wrappers and reserved output are still estimates, not provider billing.
"""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
from llm.dashscope_connection import MODEL

PINNED_MODEL = "deepseek-v4.1-flash-1017"
# deepseek-ai/DeepSeek-V4.1-Flash-1017, commit 1bae0e1088993b9b82de08f59de5be5a34e42170
SIZE = 6367257
# File also matched official Git blob ID 6a15814dd25c934028034531da744c689f87ff21.
DIGEST = "c90dfa01249db1be4245780a052ede752e1361c612ac6d08e2bdada7d599476b"

@lru_cache(maxsize=1)
def tokenizer():
    if MODEL != PINNED_MODEL:
        return None
    from core.config import settings
    from core.paths import PROJECT_ROOT
    roots = [Path(PROJECT_ROOT) / 'model']
    if settings.regulations_bge_model_path:
        roots.append(Path(settings.regulations_bge_model_path).parent)
    for root in roots:
        file = root / (PINNED_MODEL+'-tokenizer') / 'tokenizer.json'
        try:
            if file.stat().st_size != SIZE:
                continue
            data = file.read_bytes()
            if sha256(data).hexdigest() != DIGEST:
                continue
            from tokenizers import Tokenizer
            return Tokenizer.from_buffer(data)
        except (OSError, ValueError, ImportError):
            continue
    return None

def count(text):
    model_tokenizer = tokenizer()
    if model_tokenizer is not None:
        return len(model_tokenizer.encode(text,add_special_tokens=False).ids)
    return len(text.encode('utf-8','surrogatepass'))

def provenance():
    loaded = tokenizer() is not None
    return {'count_source':'model_tokenizer_estimate' if loaded else 'utf8_conservative_estimate',
            'count_exact':False,'tokenizer_verified':loaded,'count_model':MODEL}
