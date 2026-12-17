"""Guard and record model calls before delegating to the provider transport."""
import logging
import time

import httpx

from llm import llm_api_client as transport
from llm.llm_api_config import PROVIDER, PROTOCOL, get_api_config
from llm.llm_api_client import ApiHttpError, ModelResponseError, StructuredOutputUnsupported  # caller-facing errors

logger = logging.getLogger('uvicorn.error')

#: 供应商侧瞬时故障时才值得重发；业务错误（400/401/422）重发也不会变。
_RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
_RETRY_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
#: 只重试一次；间隔留出排队抖动恢复的时间。
_RETRY_DELAY_SECONDS = 1.2


def _transient(error):
    if isinstance(error, ApiHttpError):
        return error.status_code in _RETRY_STATUS
    return isinstance(error, _RETRY_ERRORS)


def _request_audit(trace, config, url, body, task):
    if trace is None:
        return
    row = {'provider': PROVIDER, 'protocol': PROTOCOL, 'model': body['model'],
           'url': url, 'task': task, 'config_sha256': config.fingerprint, 'request_fields': list(body),
           'generation': {k: v for k, v in body.items() if k not in {'messages', 'input', 'tools', 'text', 'response_format'}}}
    trace.setdefault('api_requests', []).append(row)


def _response_audit(trace, result, task):
    if trace is None:
        return
    row = {'provider': PROVIDER, 'task': task, 'model': result['model'], 'id': result['id'], 'usage': result['usage']}
    trace.setdefault('api_responses', []).append(row)


def _build_request(messages, *, task, output_reserve, **options):
    config = get_api_config()
    connection = config.deepseek
    limits = config.tasks[task]
    url, body = transport.build_request(
        connection, messages, max_output_tokens=min(limits.max_output_tokens, output_reserve),
        parameters={**connection.parameters, **limits.parameters}, **options)
    return config, url, body


async def complete(messages, *, task, purpose=None, tools=None, tool_choice='auto', json_object=False, trace=None):
    from agent.runtime import context_builder, run_store
    from agent.runtime import cost_budget
    from agent.core import request_control
    from application.desktop_full import current as local_profile
    if (profile := local_profile()) is not None:
        return profile.model_complete(messages, task=task, purpose=purpose)
    prepared = context_builder.check(messages, tools, task=task)
    config, url, body = _build_request(messages, task=task, output_reserve=prepared.output_reserve,
                                       tools=tools, tool_choice=tool_choice, json_object=json_object)
    key = config.deepseek.api_key()
    handle = run_store.current()
    reservation = cost_budget.reserve_call(
        purpose=purpose or task, estimated_input=prepared.estimated_input,
        max_output=prepared.output_reserve, user_id=getattr(handle, 'user_id', None),
        run_id=getattr(handle, 'run_id', None))
    if not reservation.allowed:
        raise cost_budget.BudgetExceeded('今日模型用量已达上限', reservation.__dict__)
    _request_audit(trace, config, url, body, task)
    started = time.monotonic()
    try:
        result = await transport.send_async(
            config.deepseek, url, body, key, task=task,
            timeout_seconds=request_control.remaining_seconds(config.deepseek.timeout_seconds))
    except BaseException as error:
        run_store.record_llm_call(
            task=task, purpose=purpose, attempt=1, status='failed',
            latency_ms=(time.monotonic() - started) * 1000,
            error_code=type(error).__name__,
            meta={'profile': PROVIDER, 'uncertain': True})
        raise
    run_store.record_llm_call(
        task=task, purpose=purpose, attempt=1, status='success',
        latency_ms=(time.monotonic() - started) * 1000, raw_usage=result.get('usage'),
        meta={'profile': PROVIDER, 'model': result.get('model')})
    cost_budget.settle_call(reservation, result.get('usage'))
    _response_audit(trace, result, task)
    return result


def complete_sync(messages, *, task, purpose=None, json_object=False, tools=None, tool_choice='auto',
                  on_delta=None, on_tick=None, json_schema=None):
    from agent.runtime import context_builder, run_store
    from agent.runtime import cost_budget
    from agent.core import request_control
    from application.desktop_full import current as local_profile
    if (profile := local_profile()) is not None:
        return profile.model_complete(messages, task=task, purpose=purpose, on_delta=on_delta)
    prepared = context_builder.check(messages, tools, task=task)
    config, url, body = _build_request(messages, task=task, output_reserve=prepared.output_reserve,
                                       tools=tools, tool_choice=tool_choice, json_object=json_object,
                                       stream=on_delta is not None, json_schema=json_schema)
    key = config.deepseek.api_key()
    # 增量一旦露出就记在闭包外，异常路径也能看到：重发会让前端重复显示。
    marks = {'emitted': False}

    def emit(text):
        marks['emitted'] = True
        on_delta(text)

    handle = run_store.current()
    for attempt in (1, 2):
        reservation = cost_budget.reserve_call(
            purpose=purpose or task, estimated_input=prepared.estimated_input,
            max_output=prepared.output_reserve, user_id=getattr(handle, 'user_id', None),
            run_id=getattr(handle, 'run_id', None))
        if not reservation.allowed:
            raise cost_budget.BudgetExceeded('模型用量预算不可用或已达上限', reservation.__dict__)
        started = time.monotonic()
        try:
            result = transport.send_sync(
                config.deepseek, url, body, key, task=task,
                timeout_seconds=request_control.remaining_seconds(config.deepseek.timeout_seconds),
                on_delta=emit if on_delta is not None else None, on_tick=on_tick,
                check_cancelled=request_control.check_cancelled)
            run_store.record_llm_call(
                task=task, purpose=purpose, attempt=attempt, status='success',
                latency_ms=(time.monotonic() - started) * 1000,
                raw_usage=result.get('usage'),
                meta={'profile': PROVIDER, 'model': result.get('model')})
            cost_budget.settle_call(reservation, result.get('usage'))
            return result
        except BaseException as error:
            # 超时/断流时供应商可能已经计费但没有 usage：保留 uncertain，不当作零消费。
            run_store.record_llm_call(
                task=task, purpose=purpose, attempt=attempt, status='failed',
                latency_ms=(time.monotonic() - started) * 1000,
                error_code=type(error).__name__,
                meta={'profile': PROVIDER, 'uncertain': True})
            if attempt == 2 or marks['emitted'] or not _transient(error):
                raise
            logger.warning('agent_api_retry task=%s attempt=%d kind=%s emitted=%s',
                           task, attempt, type(error).__name__, marks['emitted'])
            time.sleep(_RETRY_DELAY_SECONDS)
