"""Startup identity checks for the approved deployed profile (no rebuilding)."""
import logging
from pathlib import Path

from core.config import settings


def local_sanity():
    """本地/开发态的轻量一致性警告（不拒绝启动）。

    部署态由 verify_runtime 硬校验；本地此前完全跳过身份检查，
    词表/清单漂移无任何提示。这里只警告，避免空库重建期被误拦。
    """
    log = logging.getLogger("uvicorn.error")
    try:
        vocab_path = Path(settings.bm25_vocab_path)
        if not vocab_path.is_file():
            log.warning("身份提示：BM25 词表不存在（%s）——检索稀疏通道不可用", vocab_path)
        else:
            from agent.tools.search_regulations.scripts.index_ops import bm25
            vocab = bm25.load_vocab()
            if not vocab or not vocab.get("terms"):
                log.warning("身份提示：BM25 词表为空——稀疏检索失效，请重建词表")
        active = Path(settings.active_documents_path)
        if not active.is_file():
            log.warning("身份提示：活动文档清单不存在（%s）", active)
    except Exception as exc:
        log.warning("身份提示：本地一致性检查未完成：%s", exc)


def verify_runtime():
    from llm.llm_api_config import get_api_config
    get_api_config().active.api_key()  # Validate credentials without a paid probe or /models dependency.
