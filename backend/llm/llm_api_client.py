"""One DeepSeek Chat Completions request and its streaming/non-streaming response."""
from copy import deepcopy
import json

import httpx

from llm.llm_api_config import PROVIDER


class ApiHttpError(RuntimeError):
    """非 200 响应；保留状态码以便区分“值得重试”和“重试也没用”。"""

    def __init__(self, message, status_code):
        super().__init__(message)
        self.status_code = status_code


class StructuredOutputUnsupported(ApiHttpError):
    """The gateway explicitly rejected the requested JSON Schema output format."""


class ModelResponseError(ValueError):
    """Transport failure with fixed diagnostic fields; never stores provider text."""
    def __init__(self, message, code, finish_reason='unknown'):
        super().__init__(message)
        self.code = code
        self.finish_reason = finish_reason


def build_request(connection, messages, *, max_output_tokens, parameters, tools=None,
                  tool_choice='auto', json_object=False, stream=False, json_schema=None):
    # Combine leading system messages without changing tool/result boundaries.
    end = 0
    while end < len(messages) and messages[end]['role'] == 'system':
        end += 1
    packed = ([dict(messages[0], content='\n\n'.join(m['content'] for m in messages[:end]))]
              + deepcopy(messages[end:]) if end > 1 else deepcopy(messages))
    # Old persisted assistant messages can contain private Responses replay data.
    for message in packed:
        message.pop('_response_items', None)
    body = {**deepcopy(parameters), 'model': connection.model, 'stream': stream,
            'messages': packed, 'max_tokens': max_output_tokens}
    if tools:
        body.update(tools=deepcopy(tools), tool_choice=tool_choice)
    if json_schema is not None:
        body['response_format'] = {'type': 'json_schema', 'json_schema': deepcopy(json_schema)}
    elif json_object:
        body['response_format'] = {'type': 'json_object'}
    return connection.base_url + '/chat/completions', body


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


def _result(data):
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
    if choice['message'].get('reasoning_content') is not None:
        message['reasoning_content'] = data['choices'][0]['message']['reasoning_content']
    if calls:
        message['tool_calls'] = [{'id': call['id'], 'type': 'function', 'function': {
            'name': call['name'], 'arguments': json.dumps(call['arguments'], ensure_ascii=False)}} for call in calls]
    finish_reason = choice.get('finish_reason')
    if finish_reason not in {'stop', 'tool_calls'}:
        finish_reason = 'unknown'
    return {'text': text, 'calls': calls, 'message': message, 'finish_reason': finish_reason,
            'model': data.get('model'), 'id': data.get('id'),
            'usage': _normalize_usage(data.get('usage'))}


def _timeout(connection, timeout_seconds):
    return httpx.Timeout(timeout_seconds, connect=connection.connect_timeout_seconds)


def _unsupported_schema(response):
    # Use only an explicit format rejection, never a generic 400 or a schema validation error.
    # The provider's body is not retained, logged, or added to the exception.
    try:
        error = response.json().get('error')
    except (AttributeError, ValueError):
        return False
    if not isinstance(error, dict):
        return False
    code = str(error.get('code') or '').lower()
    param = str(error.get('param') or '').lower()
    if code in {'unsupported_response_format', 'unsupported_json_schema'}:
        return True
    if param == 'response_format.type' and code in {'unsupported_value', 'unsupported_parameter'}:
        return True
    message = str(error.get('message') or '').lower()
    return any(phrase in message for phrase in (
        'does not support json_schema response format',
        'does not support the json_schema response format',
        'json_schema response format is not supported',
        'response_format.type json_schema is not supported',
    ))


def _http_ok(response, task, *, structured=False):
    if response.status_code != 200:
        # Provider error messages can echo credentials or prompt contents.
        failure = (StructuredOutputUnsupported
                   if structured and response.status_code == 400 and _unsupported_schema(response)
                   else ApiHttpError)
        raise failure('API调用失败：profile=%s task=%s HTTP=%s'
                           % (PROVIDER, task, response.status_code), response.status_code)


async def send_async(connection, url, body, key, *, task, timeout_seconds):
    async with httpx.AsyncClient(timeout=_timeout(connection, timeout_seconds)) as client:
        response = await client.post(url, json=body, headers={'Authorization': 'Bearer ' + key})
        _http_ok(response, task)
        return _result(response.json())


class _StreamResult:
    """Collect one native streamed response without discarding tool history."""
    def __init__(self):
        self.finished = False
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
        if raw == '[DONE]':
            return ''
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            raise ModelResponseError('API流事件格式无效', 'invalid_stream_event') from None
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
                        'choices': [{'message': message, 'finish_reason': self.finish_reason}]})


def _stream_once(client, url, body, headers, task, on_delta, on_tick, *, check_cancelled):
    collector = _StreamResult()
    emitted = False
    with client.stream('POST', url, json=body, headers=headers) as response:
        _http_ok(response, task)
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
    if on_tick is not None:
        on_tick(collector.progress())
    result = collector.finish()
    if not emitted and not result['calls'] and result['text']:
        on_delta(result['text'])
    return result


def send_sync(connection, url, body, key, *, task, timeout_seconds, on_delta, on_tick, check_cancelled):
    headers = {'Authorization': 'Bearer ' + key}
    with httpx.Client(timeout=_timeout(connection, timeout_seconds)) as client:
        if on_delta is not None:
            return _stream_once(client, url, body, headers, task, on_delta, on_tick, check_cancelled=check_cancelled)
        response = client.post(url, json=body, headers=headers)
        _http_ok(response, task, structured=body.get('response_format', {}).get('type') == 'json_schema')
        return _result(response.json())
