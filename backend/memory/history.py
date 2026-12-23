"""Token-budgeted conversation history and its persistent summary."""
import json
import logging
from functools import lru_cache
from math import ceil
from pathlib import Path
from threading import Lock

from core.config import settings
from agent.runtime import run_store
from memory.user_memory import _uri

logger = logging.getLogger(__name__)


_tokenizer_lock = Lock()


@lru_cache(maxsize=1)
def _tokenizer():
    from tokenizers import Tokenizer
    from core.paths import PROJECT_ROOT

    # Budget estimates use the same local BGE assets as desktop retrieval,
    # not the generation provider's tokenizer or reported billable usage.
    configured = settings.regulations_bge_model_path
    directory = Path(configured) if configured else Path(PROJECT_ROOT) / 'model' / 'embedding_m3'
    try:
        if not directory.is_absolute():
            raise ValueError("expected an absolute local model directory")
        return Tokenizer.from_file(str(directory / 'tokenizer.json'))
    except Exception as error:
        # The native loader reports file and parse failures as a bare Exception.
        if type(error) is not Exception and not isinstance(error, (OSError, ValueError)):
            raise
        logger.warning('conversation_tokenizer_unavailable; using conservative byte estimate')
        return None


def _tokens(text):
    # A cache miss can run concurrently; serialize loading and the fallback warning.
    with _tokenizer_lock:
        tokenizer = _tokenizer()
    multiplier = settings.memory_token_estimate_multiplier
    if tokenizer is not None:
        return int(len(tokenizer.encode(text, add_special_tokens=False).ids) * multiplier)

    # Count all UTF-8 bytes as a conservative proxy, without a second large buffer.
    size = sum(len(text[i:i + 4096].encode('utf-8', 'surrogatepass'))
               for i in range(0, len(text), 4096))
    return ceil(size * max(1.0, multiplier))


def check_request(messages, tools):
    from llm.llm_api_config import get_api_config
    api = get_api_config()
    size = _tokens(json.dumps({'messages': messages, 'tools': tools}, ensure_ascii=False))
    from agent.runtime.context_builder import planning_budget
    budget = planning_budget(api.deepseek)
    if size + api.tasks['planning'].max_output_tokens > budget:
        from core.errors import ApiError
        raise ApiError(400, '当前上下文或工具结果过长，无法安全发送；请缩小本次请求。')


def _namespace(user_id, conversation_id):
    return ('users', str(int(user_id)), 'conversations', str(int(conversation_id)))


def complete_turns(rows):
    """A failed/incomplete request is not a verified historical turn."""
    turns, pending = [], None
    for row in rows:
        if row["role"] == "user":
            pending = row
        elif row["role"] == "assistant" and pending is not None:
            turns.append((pending, row))
            pending = None
        else:
            pending = None
    return turns


def recent_turns(turns, budget):
    """Keep the newest contiguous suffix of whole turns within the budget."""
    keep = len(turns)
    for turn in reversed(turns):
        size = sum(_tokens(row["content"]) for row in turn)
        if size > budget:
            break
        budget -= size
        keep -= 1
    return turns[keep:]


def _flatten(turns):
    return [row for turn in turns for row in turn]


def history(messages, question, user_id, conversation_id, *, reserve_tokens=0, input_budget=None):
    from langgraph.store.postgres import PostgresStore
    from agent.runtime.model_calls import complete_sync

    namespace = _namespace(user_id, conversation_id)
    with PostgresStore.from_conn_string(_uri()) as store:
        item = store.get(namespace, 'summary')
        saved = item.value if item else {}
        summary = saved.get('text', '')
        covered_id = saved.get('covered_id', 0)
        turns = complete_turns(row for row in messages if row['id'] > covered_id)
        remaining = _flatten(turns)
        from agent.runtime.context_builder import planning_budget
        budget = max(0, planning_budget() - reserve_tokens)
        if input_budget is not None:
            budget = min(budget, max(0, input_budget))
        total = _tokens(summary) + _tokens(question) + sum(_tokens(row['content']) for row in remaining)
        if total > budget and remaining:
            recent = recent_turns(turns, max(0, budget // 2 - _tokens(question)))
            split = len(turns) - len(recent)
            if split:
                older = turns[:split]
                covered = covered_id
                try:
                    while older:
                        grouped, size = [], _tokens(summary)
                        for turn in older:
                            turn_size = sum(_tokens(row["content"]) for row in turn)
                            if size + turn_size > budget // 3:
                                break
                            grouped.append(turn)
                            size += turn_size
                        if not grouped:
                            raise ValueError('单轮历史消息过长，无法安全压缩上下文')
                        chunk = _flatten(grouped)
                        def _summarize():
                            return complete_sync([
                                {'role': 'system', 'content': '将较早对话压缩为简洁摘要，按需保留用户目标、最终确认的条件、重要背景、已获结果及其来源状态、文件或任务引用、未完成事项，以及影响执行的重要原话或纠正。新条件替代被纠正的旧条件；区分用户陈述、工具结果、失败和推测。不要虚构事实，不把摘要当作最新事实依据；不必强制输出固定格式。'},
                                {'role': 'user', 'content': json.dumps({'已有摘要': summary, '需要压缩的对话': [
                                    {'role': row['role'], 'content': row['content']} for row in chunk]}, ensure_ascii=False)},
                            ], task='planning')
                        response = run_store.call_in_run(
                            task='planning', purpose='summary', user_id=user_id,
                            conversation_id=conversation_id, fn=_summarize)
                        updated = response['text'].strip()
                        if not updated:
                            raise ValueError('会话摘要生成失败')
                        summary = updated
                        covered = chunk[-1]['id']
                        older = older[len(grouped):]
                    store.put(namespace, 'summary', {'text': summary, 'covered_id': covered})
                    remaining = _flatten(recent)
                except InterruptedError:
                    raise
                except Exception as error:
                    from agent.core.request_control import check_cancelled
                    check_cancelled()
                    # Keep the previous summary only if it fits and never write a partial one.
                    logger.warning('conversation_summary_failed kind=%s', type(error).__name__)
                    summary = saved.get('text', '')
                    question_size = _tokens(question)
                    if _tokens(summary) + question_size > budget:
                        summary = ''
                    remaining = _flatten(recent_turns(turns, max(0, budget - _tokens(summary) - question_size)))
    total = _tokens(summary) + _tokens(question) + sum(_tokens(row['content']) for row in remaining)
    if total > budget:
        from core.errors import ApiError
        raise ApiError(400, '当前上下文过长，无法安全发送；请缩小本次请求。')
    result = []
    if summary:
        result.append({'role': 'user', 'content': '以下是本会话较早对话的摘要，仅供理解上下文，可能不完整：\n' + summary})
    result.extend({'role': row['role'], 'content': row['content']} for row in remaining)
    return result


def covered_id(user_id, conversation_id):
    """已进入摘要的最大消息 ID；用于只读取未摘要部分，避免每轮全量载入。"""
    from langgraph.store.postgres import PostgresStore
    with PostgresStore.from_conn_string(_uri()) as store:
        item = store.get(_namespace(user_id, conversation_id), 'summary')
    value = item.value if item else {}
    try:
        return int(value.get('covered_id') or 0)
    except (TypeError, ValueError):
        return 0


def delete(user_id, conversation_id):
    from langgraph.store.postgres import PostgresStore
    with PostgresStore.from_conn_string(_uri()) as store:
        store.delete(_namespace(user_id, conversation_id), 'summary')
