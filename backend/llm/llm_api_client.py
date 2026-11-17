"""Responses/Chat Completions transport with one configured model for all tasks."""
from copy import deepcopy
import json
import logging
import time

import httpx

from llm.llm_api_config import get_api_config
from agent.runtime import run_store

logger = logging.getLogger('uvicorn.error')

#: 供应商侧瞬时故障时才值得重发；业务错误（400/401/422）重发也不会变。
_RETRY_STATUS = {408, 425, 429, 500, 502, 503, 504}
_RETRY_ERRORS = (httpx.TimeoutException, httpx.NetworkError, httpx.RemoteProtocolError)
#: 只重试一次；间隔留出排队抖动恢复的时间。
_RETRY_DELAY_SECONDS = 1.2


class ApiHttpError(RuntimeError):
    """非 200 响应；保留状态码以便区分“值得重试”和“重试也没用”。"""

    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class ModelResponseError(ValueError):
    """Transport failure with fixed diagnostic fields; never stores provider text."""
    def __init__(self, message, code, finish_reason='unknown'):
        super().__init__(message)
        self.code = code
        self.finish_reason = finish_reason


def _transient(error):
    if isinstance(error, ApiHttpError):
        return error.status_code in _RETRY_STATUS
    return isinstance(error, _RETRY_ERRORS)


def strict_schema(schema):
    result = deepcopy(schema)
    if 'properties' in result:
        required = result.get('required', [])
        result['properties'] = {k: strict_schema(v) if k in required else
            {'anyOf': [strict_schema(v), {'type': 'null'}]} for k, v in result['properties'].items()}
        result['required'] = list(result['properties'])
    if 'items' in result:
        result['items'] = strict_schema(result['items'])
    return result


def _response_input(messages):
    out = []
    for message in messages:
        if '_response_items' in message:
            out.extend(deepcopy(message['_response_items']))
            continue
        role = message['role']
        if role == 'tool':
            out.append({'type': 'function_call_output', 'call_id': message['tool_call_id'],
                        'output': message.get('content') or ''})
        elif role == 'assistant' and message.get('tool_calls'):
            if message.get('content'):
                out.append({'role': role, 'content': message['content']})
            for call in message['tool_calls']:
                function = call['function']
                arguments = function['arguments']
                out.append({'type': 'function_call', 'call_id': call['id'], 'name': function['name'],
                            'arguments': arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)})
        else:
            out.append(deepcopy(message))
    return out


def build_request(messages, *, task, tools=None, tool_choice='auto', schema=None, json_object=False, stream=False, max_output_tokens=None):
    config = get_api_config()
    profile = config.active
    limits = config.tasks[task]
    output_limit = limits.max_output_tokens if max_output_tokens is None else min(limits.max_output_tokens, max_output_tokens)
    body = {**deepcopy(profile.parameters), **deepcopy(limits.parameters), 'model': profile.model, 'stream': stream}
    if profile.protocol == 'responses':
        endpoint = '/responses'
        body.update(input=_response_input(messages), max_output_tokens=output_limit)
        if tools:
            body['tools'] = [{'type': 'function', 'strict': False, **deepcopy(tool['function'])} for tool in tools]
            body['tool_choice'] = ({'type': 'function', 'name': tool_choice['function']['name']}
                                   if isinstance(tool_choice, dict) else tool_choice)
        if schema is not None:
            body['text'] = {'format': ({'type': 'json_schema', 'name': 'structured_result', 'strict': True,
                                       'schema': strict_schema(schema)} if profile.structured_output == 'json_schema'
                                      else {'type': 'json_object'})}
        elif json_object:
            body['text'] = {'format': {'type': 'json_object'}}
    else:
        endpoint = '/chat/completions'
        # Combine only leading trusted instructions; preserve history/tool boundaries.
        end = 0
        while end < len(messages) and messages[end]['role'] == 'system':
            end += 1
        packed = ([dict(messages[0], content='\n\n'.join(m['content'] for m in messages[:end]))] + deepcopy(messages[end:])
                  if end > 1 else deepcopy(messages))
        body.update(messages=packed, **{profile.chat_max_tokens_field: output_limit})
        if tools:
            body.update(tools=deepcopy(tools), tool_choice=tool_choice)
        if schema is not None:
            body['response_format'] = ({'type': 'json_schema', 'json_schema': {'name': 'structured_result',
                'strict': True, 'schema': strict_schema(schema)}} if profile.structured_output == 'json_schema'
                else {'type': 'json_object'})
        elif json_object:
            body['response_format'] = {'type': 'json_object'}
    return config, profile.base_url + endpoint, body


def _calls(items):
    calls = []
    for item in items:
        function = item.get('function', item)
        arguments = function.get('arguments') or '{}'
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                raise ModelResponseError('API工具参数不是完整JSON对象', 'invalid_tool_arguments') from None
        if not isinstance(arguments, dict) or not function.get('name'):
            raise ModelResponseError('API工具调用格式无效', 'invalid_tool_call')
        call_id = item.get('call_id') or item.get('id')
        if not call_id:
            raise ModelResponseError('API工具调用缺少调用标识', 'missing_tool_call_id')
        calls.append({'id': call_id, 'name': function['name'], 'arguments': arguments})
    return calls


def _normalize_usage(usage):
    """统一用量口径：委托 llm.usage.normalize，缺失记 None，绝不填 0。"""
    from llm.usage import normalize
    u = normalize(usage)
    if u.status == 'unknown':
        return {'provider_keys': list(u.provider_keys)} if u.provider_keys else None
    return {'input_tokens': u.input_tokens, 'output_tokens': u.output_tokens,
            'total_tokens': u.total_tokens, 'cached_tokens': u.cached_tokens,
            'reasoning_tokens': u.reasoning_tokens}


def _result(data, protocol):
    if protocol == 'responses':
        if data.get('status') != 'completed':
            raise ModelResponseError('API响应未完整结束，未交付不完整内容', 'response_incomplete')
        items = data.get('output') or []
        if any(part.get('type') == 'refusal' for item in items for part in item.get('content', [])):
            raise ModelResponseError('API拒绝生成本轮内容', 'provider_refusal')
        text = data.get('output_text') or ''.join(part.get('text', '') for item in items
            if item.get('type') == 'message' for part in item.get('content', []) if part.get('type') == 'output_text')
        calls = _calls([item for item in items if item.get('type') == 'function_call'])
    else:
        choice = data['choices'][0]
        if choice.get('finish_reason') in {'length', 'content_filter'}:
            reason = choice['finish_reason']
            raise ModelResponseError('API响应被截断或过滤，未交付不完整内容',
                                     'output_truncated' if reason == 'length' else 'content_filtered', reason)
        message = choice['message']
        if message.get('refusal'):
            raise ModelResponseError('API拒绝生成本轮内容', 'provider_refusal')
        text, calls = message.get('content') or '', _calls(message.get('tool_calls') or [])
    message = {'role': 'assistant', 'content': text}
    if protocol == 'responses' and items:
        message['_response_items'] = deepcopy(items)
    elif protocol != 'responses' and data['choices'][0]['message'].get('reasoning_content') is not None:
        message['reasoning_content'] = data['choices'][0]['message']['reasoning_content']
    if calls:
        message['tool_calls'] = [{'id': call['id'], 'type': 'function', 'function': {
            'name': call['name'], 'arguments': json.dumps(call['arguments'], ensure_ascii=False)}} for call in calls]
    finish_reason = ('completed' if protocol == 'responses' else choice.get('finish_reason'))
    if finish_reason not in {'completed', 'stop', 'tool_calls'}:
        finish_reason = 'unknown'
    return {'text': text, 'calls': calls, 'message': message, 'finish_reason': finish_reason,
            'model': data.get('model'), 'id': data.get('id'),
            'usage': _normalize_usage(data.get('usage'))}


def _timeout(config):
    from agent.core.request_control import remaining_seconds
    profile = config.active
    return httpx.Timeout(remaining_seconds(profile.timeout_seconds), connect=profile.connect_timeout_seconds)


def _http_ok(response, config, task):
    if response.status_code != 200:
        # Provider error messages can echo credentials or prompt contents.
        raise ApiHttpError('API调用失败：profile=%s task=%s HTTP=%s'
                           % (config.active_profile, task, response.status_code), response.status_code)


def _request_audit(trace, config, url, body, task):
    if trace is None:
        return
    row = {'provider': config.active_profile, 'protocol': config.active.protocol, 'model': body['model'],
           'url': url, 'task': task, 'config_sha256': config.fingerprint, 'request_fields': list(body),
           'generation': {k: v for k, v in body.items() if k not in {'messages', 'input', 'tools', 'text', 'response_format'}}}
    trace.setdefault('api_requests', []).append(row)


def _response_audit(trace, config, result, task):
    if trace is None:
        return
    row = {'provider': config.active_profile, 'task': task, 'model': result['model'], 'id': result['id'], 'usage': result['usage']}
    trace.setdefault('api_responses', []).append(row)


async def complete(messages, *, task, purpose=None, tools=None, tool_choice='auto', schema=None, json_object=False, trace=None):
    from agent.runtime import context_builder, run_store
    from llm import cost_budget
    prepared = context_builder.check(messages, tools, task=task)
    config, url, body = build_request(messages, task=task, tools=tools, tool_choice=tool_choice,
                                      schema=schema, json_object=json_object, max_output_tokens=prepared.output_reserve)
    key = config.active.api_key()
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
        async with httpx.AsyncClient(timeout=_timeout(config)) as client:
            response = await client.post(url, json=body, headers={'Authorization': 'Bearer ' + key})
            _http_ok(response, config, task)
            result = _result(response.json(), config.active.protocol)
    except BaseException as error:
        run_store.record_llm_call(
            task=task, purpose=purpose, attempt=1, status='failed',
            latency_ms=(time.monotonic() - started) * 1000,
            error_code=type(error).__name__,
            meta={'profile': config.active_profile, 'uncertain': True})
        raise
    run_store.record_llm_call(
        task=task, purpose=purpose, attempt=1, status='success',
        latency_ms=(time.monotonic() - started) * 1000, raw_usage=result.get('usage'),
        meta={'profile': config.active_profile, 'model': result.get('model')})
    cost_budget.settle_call(reservation, result.get('usage'))
    _response_audit(trace, config, result, task)
    return result


class _StreamResult:
    """Collect one native streamed response without discarding tool history."""
    def __init__(self, protocol):
        self.protocol = protocol
        self.finished = False
        self.result = None
        self.calls = {}
        self.text = []
        self.reasoning = []
        self.refusal = []
        self.model = self.id = self.usage = None
        self.finish_reason = None

    def progress(self):
        """已生成的字符总量（正文 + 工具参数 + 思考）。

        PPT 的响应几乎全是 tool_calls，只看正文会误判成"什么都没收到"，
        所以进度必须把参数分片也计进来。
        """
        return (sum(len(part) for part in self.text)
                + sum(len(row['arguments']) for row in self.calls.values())
                + sum(len(part) for part in self.reasoning))

    def feed(self, raw):
        if raw == '[DONE]' and self.protocol == 'chat_completions':
            return ''
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            raise ModelResponseError('API流事件格式无效', 'invalid_stream_event') from None
        if self.protocol == 'responses':
            kind = event.get('type')
            if kind == 'response.output_text.delta':
                return event.get('delta') or ''
            if kind == 'response.completed':
                self.result = _result(event['response'], 'responses')
                self.finished = True
            elif kind in {'error', 'response.failed', 'response.incomplete'}:
                raise ModelResponseError('API流未完整结束：' + kind,
                                         'response_incomplete' if kind == 'response.incomplete' else 'provider_error')
            return ''
        if event.get('error'):
            raise ModelResponseError('API流返回错误', 'provider_error')
        self.model = event.get('model') or self.model
        self.id = event.get('id') or self.id
        self.usage = event.get('usage') or self.usage
        text = ''
        for choice in event.get('choices') or []:
            if choice.get('index', 0) != 0:
                continue
            reason = choice.get('finish_reason')
            if reason in {'length', 'content_filter'}:
                raise ModelResponseError('API流被截断或过滤',
                                         'output_truncated' if reason == 'length' else 'content_filtered', reason)
            if reason in {'stop', 'tool_calls'}:
                self.finished, self.finish_reason = True, reason
            delta = choice.get('delta') or {}
            content = delta.get('content') or ''
            self.text.append(content)
            text += content
            if delta.get('reasoning_content') is not None:
                self.reasoning.append(delta['reasoning_content'])
            if delta.get('refusal'):
                self.refusal.append(delta['refusal'])
            for item in delta.get('tool_calls') or []:
                slot = self.calls.setdefault(item['index'], {'id': '', 'name': '', 'arguments': ''})
                if item.get('id'):
                    slot['id'] = item['id']
                function = item.get('function') or {}
                slot['name'] += function.get('name') or ''
                slot['arguments'] += function.get('arguments') or ''
        return text

    def finish(self):
        if not self.finished:
            raise ModelResponseError('API流在终止事件前断开', 'stream_interrupted')
        if self.protocol == 'responses':
            return self.result
        message = {'role': 'assistant', 'content': ''.join(self.text)}
        if self.reasoning:
            message['reasoning_content'] = ''.join(self.reasoning)
        if self.refusal:
            message['refusal'] = ''.join(self.refusal)
        if self.calls:
            message['tool_calls'] = [{'id': row['id'], 'type': 'function', 'function': {
                'name': row['name'], 'arguments': row['arguments']}}
                for _, row in sorted(self.calls.items())]
        return _result({'id': self.id, 'model': self.model, 'usage': self.usage,
                        'choices': [{'message': message, 'finish_reason': self.finish_reason}]}, 'chat_completions')


def _post_once(client, url, body, key, config, task):
    response = client.post(url, json=body, headers={'Authorization': 'Bearer ' + key})
    _http_ok(response, config, task)
    return _result(response.json(), config.active.protocol), False


def _stream_once(client, url, body, key, config, task, on_delta, on_tick=None):
    from agent.core.request_control import check_cancelled
    collector = _StreamResult(config.active.protocol)
    emitted = False
    with client.stream('POST', url, json=body, headers={'Authorization': 'Bearer ' + key}) as response:
        _http_ok(response, config, task)
        for line in response.iter_lines():
            check_cancelled()
            if not line.startswith('data:') or not line[5:].strip():
                continue
            text = collector.feed(line[5:].strip())
            if on_tick is not None:
                on_tick(collector.progress())
            if text:
                emitted = True
                on_delta(text)
            if collector.finished and config.active.protocol == 'responses':
                break
    if on_tick is not None:
        on_tick(collector.progress())
    result = collector.finish()
    if not emitted and not result['calls'] and result['text']:
        on_delta(result['text'])
        emitted = True
    return result, emitted


def complete_sync(messages, *, task, purpose=None, json_object=False, tools=None, tool_choice='auto',
                  on_delta=None, on_tick=None):
    from agent.runtime import context_builder, run_store
    from llm import cost_budget
    prepared = context_builder.check(messages, tools, task=task)
    config, url, body = build_request(messages, task=task, json_object=json_object,
                                      tools=tools, tool_choice=tool_choice, stream=on_delta is not None,
                                      max_output_tokens=prepared.output_reserve)
    key = config.active.api_key()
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
            with httpx.Client(timeout=_timeout(config)) as client:
                if on_delta is not None:
                    result, _ = _stream_once(client, url, body, key, config, task, emit, on_tick)
                else:
                    result, _ = _post_once(client, url, body, key, config, task)
            run_store.record_llm_call(
                task=task, purpose=purpose, attempt=attempt, status='success',
                latency_ms=(time.monotonic() - started) * 1000,
                raw_usage=result.get('usage'),
                meta={'profile': config.active_profile, 'model': result.get('model')})
            cost_budget.settle_call(reservation, result.get('usage'))
            return result
        except BaseException as error:
            # 超时/断流时供应商可能已经计费但没有 usage：保留 uncertain，不当作零消费。
            run_store.record_llm_call(
                task=task, purpose=purpose, attempt=attempt, status='failed',
                latency_ms=(time.monotonic() - started) * 1000,
                error_code=type(error).__name__,
                meta={'profile': config.active_profile, 'uncertain': True})
            if attempt == 2 or marks['emitted'] or not _transient(error):
                raise
            logger.warning('agent_api_retry task=%s attempt=%d kind=%s emitted=%s',
                           task, attempt, type(error).__name__, marks['emitted'])
            time.sleep(_RETRY_DELAY_SECONDS)
