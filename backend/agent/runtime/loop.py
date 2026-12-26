"""One provider-native tool loop for chat and file-making tasks."""
import json
import logging
import time
from datetime import datetime, timezone
from uuid import uuid4

import httpx

from agent.core.request_control import check_cancelled
from agent.runtime import run_store
from agent.runtime.model_calls import ApiHttpError, ModelResponseError, complete_sync

logger = logging.getLogger('uvicorn.error')


def _diagnostic(error):
    """Only fixed codes and validated numeric metadata are safe to log."""
    codes = {'invalid_tool_arguments', 'invalid_tool_call', 'missing_tool_call_id',
             'response_incomplete', 'provider_refusal', 'output_truncated', 'content_filtered',
             'invalid_stream_event', 'provider_error', 'stream_interrupted'}
    if isinstance(error, ModelResponseError):
        code = error.code if error.code in codes else 'unexpected'
        reason = error.finish_reason if error.finish_reason in {'length', 'content_filter'} else 'unknown'
        return code, reason, '-'
    if isinstance(error, ApiHttpError):
        status = error.status_code if type(error.status_code) is int and 100 <= error.status_code <= 599 else '-'
        return 'http_error', 'unknown', status
    if isinstance(error, (httpx.TimeoutException, TimeoutError)):
        return 'timeout', 'unknown', '-'
    if isinstance(error, (httpx.NetworkError, httpx.RemoteProtocolError)):
        return 'network_error', 'unknown', '-'
    return 'unexpected', 'unknown', '-'


def run_turn(messages, *, task, tools, execute, max_steps, max_calls,
             on_progress=None, requests_left=None, on_tool_result=None, on_output=None, on_usage=None,
             prepare=None, complete_request=None, prefetch_read=None):
    complete_request = complete_request or complete_sync
    calls, results, usage = [], [], []
    for step in range(max_steps):
        check_cancelled()
        if requests_left is not None and step >= requests_left:
            break
        # 每次请求前都有机会整理历史（例如折叠旧工具结果）；不传则完全保持原样。
        if prepare is not None:
            prepare(step, messages)
        if on_progress:
            on_progress("request", None)
        request_started = time.monotonic()
        request_id = uuid4().hex[:12]
        logger.info('agent_api_start request_id=%s task=%s step=%d', request_id, task, step + 1)
        seen = {'first_delta': None, 'chars': 0}

        def mark():
            if seen['first_delta'] is None:
                seen['first_delta'] = time.monotonic() - request_started

        def delta(text):
            # 可见正文增量：直接交给上层显示。
            mark()
            seen['chars'] += len(text or '')
            on_output('delta', text)

        def tick(total):
            # 不含正文的进度（PPT 几乎全是工具参数）：只用于判断"还在不在动"。
            mark()
            seen['chars'] = max(seen['chars'], int(total or 0))
            on_output('progress', seen['chars'])

        try:
            streaming = {'on_delta': delta, 'on_tick': tick} if on_output else {}
            response = complete_request(messages, task=task, tools=tools,
                                     tool_choice="auto" if max_calls is None or len(calls) < max_calls else "none", **streaming)
        except BaseException as error:
            code, reason, http_status = _diagnostic(error)
            try:
                from llm.llm_api_config import get_api_config
                max_output = get_api_config().tasks[task].max_output_tokens
            except Exception:
                max_output = '-'
            logger.warning('agent_api_failed timestamp_utc=%s request_id=%s task=%s step=%d elapsed=%.2fs kind=%s error_code=%s finish_reason=%s http_status=%s max_output_tokens=%s first_delta=%s chars=%d',
                           datetime.now(timezone.utc).isoformat(timespec='seconds'), request_id, task, step + 1,
                           time.monotonic() - request_started, type(error).__name__, code, reason, http_status, max_output,
                           'n/a' if seen['first_delta'] is None else '%.2fs' % seen['first_delta'],
                           seen['chars'])
            raise
        reason = response.get('finish_reason')
        if reason not in {'completed', 'stop', 'tool_calls'}:
            reason = 'unknown'
        logger.info('agent_api_done request_id=%s task=%s step=%d elapsed=%.2fs calls=%d finish_reason=%s first_delta=%s chars=%d',
                    request_id, task, step + 1, time.monotonic() - request_started, len(response.get('calls') or []), reason,
                    'n/a' if seen['first_delta'] is None else '%.2fs' % seen['first_delta'],
                    seen['chars'])
        usage.append(response.get("usage"))
        messages.append(response["message"])
        if on_usage:
            on_usage(response.get('usage'))
        proposed = response.get("calls") or []
        text = response.get("text") or ""
        if proposed and on_output:
            # A tool-selection preface is not the final answer.
            on_output('replace', '')
        if not proposed:
            if not text.strip():
                raise ValueError("模型未返回文本或工具调用")
            if on_progress:
                on_progress("message", text)
            return {"text": text, "paused": False, "calls": calls,
                    "results": results, "usage": usage}
        # Only the owning adapter can attest that both already-selected calls
        # read independent resources. Never prefetch past a budget or early-stop hook.
        pending_read=None
        if (prefetch_read and len(proposed)==2 and not on_tool_result
                and (max_calls is None or len(calls)+2<=max_calls)):
            check_cancelled()
            pending_read=prefetch_read(proposed)
        for index, call in enumerate(proposed):
            started = pending_read[1] if index==1 and pending_read else time.monotonic()
            logger.info('agent_tool_start task=%s tool=%s', task, call['name'])
            try:
                check_cancelled()
                if max_calls is not None and len(calls) >= max_calls:
                    result = {"status": "error", "error": {
                        "code": "tool_budget", "detail": "本次执行额度已用完，该调用没有执行"}}
                else:
                    if on_progress:
                        on_progress('tool_start', {'name': call['name']})
                    result = (pending_read[0].result() if index==1 and pending_read else
                              execute(call["name"], call["arguments"]))
                if not isinstance(result, dict):
                    raise TypeError("工具必须返回结果对象")
                error = result.get('error') if isinstance(result.get('error'), dict) else {}
                run_store.record_tool_call(name=call['name'],
                                           status=result.get('status', 'success'),
                                           latency_ms=(time.monotonic() - started) * 1000,
                                           error_code=error.get('code'))
            except BaseException as error:
                if pending_read:
                    # Best effort for not-yet-started work. In-flight reads still
                    # observe the same turn's cancellation/deadline at the bridge.
                    pending_read[0].cancel()
                run_store.record_tool_call(name=call['name'], status='error',
                                           latency_ms=(time.monotonic() - started) * 1000,
                                           error_code='interrupted')
                logger.warning('agent_tool_failed task=%s tool=%s elapsed=%.2fs kind=%s',
                               task, call['name'], time.monotonic() - started, type(error).__name__)
                # Never resume an API history with unmatched calls, and never
                # silently replay a write whose completion is uncertain.
                for pending in proposed[index:]:
                    messages.append({"role": "tool", "tool_call_id": pending["id"],
                                     "content": json.dumps({"status": "error", "error": {
                                         "code": "interrupted", "detail": "执行中断；部分文件可能已写入，继续时先读取实际文件，不自动重放操作"}}, ensure_ascii=False)})
                if on_progress:
                    on_progress("interrupted", None)
                raise
            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": json.dumps(result, ensure_ascii=False)})
            log = {"name": call["name"], "args": call["arguments"],
                   "status": result.get("status", "success"),
                   "ms": int((time.monotonic() - started) * 1000),
                   "hits": len(result.get("sources") or [])}
            calls.append(log)
            results.append(result)
            logger.info('agent_tool_done task=%s tool=%s elapsed=%.2fs status=%s',
                        task, call['name'], time.monotonic() - started, log['status'])
            if on_progress:
                on_progress("tool", log)
            terminal_text = on_tool_result(call['name'], result) if on_tool_result else None
            if terminal_text is not None:
                # Close the provider's remaining call IDs without executing them.
                for pending in proposed[index + 1:]:
                    messages.append({"role": "tool", "tool_call_id": pending["id"],
                                     "content": json.dumps({"status": "error", "error": {
                                         "code": "turn_ended", "detail": "本轮已由后台结束，该调用未执行"}}, ensure_ascii=False)})
                return {"text": terminal_text, "paused": False, "terminal": True,
                        "calls": calls, "results": results, "usage": usage}
    return {"text": "", "paused": True, "calls": calls, "results": results, "usage": usage}
