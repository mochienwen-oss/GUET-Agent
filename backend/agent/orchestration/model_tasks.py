"""Shared instructions and small text tasks for the configured API model."""
from pathlib import Path
import re

from core.config import settings
from conversations import titles
from agent.runtime import run_store

SYSTEM_PROMPT = Path(settings.system_prompt_path).read_text(encoding="utf-8").strip()


async def generate_title(question, *, user_id=None, conversation_id=None):
    from agent.runtime.model_calls import complete
    try:
        result = await run_store.call_in_run_async(
            task='title', purpose='title', user_id=user_id, conversation_id=conversation_id,
            fn=lambda: complete([
                {"role": "system", "content": "为用户请求写一个不超过12字的会话标题，只返回标题。"},
                {"role": "user", "content": question}], task="title", purpose='title'))
        text = result["text"]
        return "" if re.search(r"</?think>|[{}\n]", text, re.I) else titles.clean_model_title(text)
    except Exception:
        return ""
