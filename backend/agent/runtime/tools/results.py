"""大工具结果外置与按页回读。

为什么不直接截断：截断后的结果无法再取得原文，模型只能猜。这里把完整结果写到
会话归属目录，返回一个带 `result_ref` 的占位；需要细节时由 `read_tool_result`
按字符分页读回。归属校验只看 RuntimeContext，不接受模型传入的用户/会话 ID。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from core.paths import BACKEND_ROOT

ROOT = BACKEND_ROOT / 'data' / 'tool_results'
#: 超过这个字符数才外置。普通检索结果远小于此值，不会被截断。
DEFAULT_THRESHOLD = 20000
#: 外置结果保留时长；超期在下次外置时清理，避免磁盘随会话寿命无界增长。
TTL_SECONDS = 7 * 86400
#: 占位里保留的预览长度，足以让模型判断是否需要回读。
PREVIEW_CHARS = 2000
#: 外置后信封 sources 保留的正文摘录长度（citation 链与展示用；完整版可回读）。
_SOURCE_EXCERPT_CHARS = 600
_REF = re.compile(r'^[0-9a-f]{32}$')


def _directory(user_id, conversation_id) -> Path:
    path = ROOT / str(int(user_id)) / str(int(conversation_id))
    path.mkdir(parents=True, exist_ok=True)
    return path


def _purge_expired(directory: Path) -> None:
    cutoff = time.time() - TTL_SECONDS
    try:
        for item in directory.iterdir():
            if item.suffix == '.json' and item.stat().st_mtime < cutoff:
                item.unlink(missing_ok=True)
    except OSError:
        pass


def externalize(result, *, user_id, conversation_id, tool='', threshold=None, observation_scope=None):
    """把过大的工具结果写入磁盘并换成占位（任务 D：按**整条消息**计费）。

    此前只对 ``data`` 计长，``sources``（含证据正文）永不参与 —— 大结果可以
    绕过 20k 机制直接挤爆预算，或外置后正文仍在 sources 里等于没省。
    现在：data + sources 合计超限时整体外置；占位信封保留 status 与
    **摘录版 sources**（citation_id 链与引用展示不受影响），完整正文经
    ``read_tool_result`` 回读。
    """
    if not isinstance(result, dict) or 'data' not in result:
        return result
    if user_id is None or conversation_id is None:
        return result
    try:
        text = json.dumps({'data': result.get('data'),
                           'sources': result.get('sources')}, ensure_ascii=False)
    except (TypeError, ValueError):
        return result
    limit = DEFAULT_THRESHOLD if threshold is None else threshold
    if len(text) <= limit:
        return result

    ref = os.urandom(16).hex()
    envelope = {'user_id': int(user_id), 'conversation_id': int(conversation_id),
                'created_at': int(time.time()), 'tool': tool, 'text': text}
    if observation_scope is not None:envelope['observation_scope']=observation_scope
    directory = _directory(user_id, conversation_id)
    _purge_expired(directory)
    target = directory / (ref + '.json')
    tmp = directory / (ref + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as handle:
        json.dump(envelope, handle, ensure_ascii=False)
    os.replace(tmp, target)

    placeholder = {'result_ref': ref, 'truncated': True, 'chars': len(text),
                   'preview': text[:PREVIEW_CHARS],
                   'hint': '完整结果（含证据正文）已外置；需要更多细节时调用 '
                           'read_tool_result(ref, offset, limit)'}
    copied = dict(result)
    copied['data'] = placeholder
    # 摘录版 sources：保留 citation 链与完整性状态，正文截断 —— 完整版在外置文件里。
    excerpt_sources = []
    for source in result.get('sources') or []:
        trimmed = dict(source)
        body = str(source.get('text') or '')
        if len(body) > _SOURCE_EXCERPT_CHARS:
            trimmed['text'] = body[:_SOURCE_EXCERPT_CHARS] + '…（已外置，read_tool_result 可回读全文）'
            trimmed['text_truncated'] = True
        excerpt_sources.append(trimmed)
    copied['sources'] = excerpt_sources
    return copied


def read(runtime_context, ref, offset=0, limit=4000, *, restricted_tools=()):
    """按字符分页读取；跨用户/跨会话一律按不存在处理。"""
    ref = (ref or '').strip()
    if not _REF.match(ref):
        return {'status': 'error', 'error': {'code': 'invalid_args', 'detail': '结果标识无效'}}
    user_id = getattr(runtime_context, 'user_id', None)
    conversation_id = getattr(runtime_context, 'conversation_id', None)
    if user_id is None or conversation_id is None:
        return {'status': 'error', 'error': {'code': 'invalid_args', 'detail': '缺少会话归属'}}
    path = ROOT / str(int(user_id)) / str(int(conversation_id)) / (ref + '.json')
    if not path.exists():
        return {'status': 'error', 'error': {'code': 'not_found', 'detail': '结果不存在或已过期'}}
    try:
        envelope = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'status': 'error', 'error': {'code': 'not_found', 'detail': '结果不存在或已过期'}}
    if (envelope.get('user_id') != int(user_id)
            or envelope.get('conversation_id') != int(conversation_id)):
        return {'status': 'error', 'error': {'code': 'not_found', 'detail': '结果不存在或已过期'}}

    # Scoped campus reads require their original live authorization and
    # the existing ten-minute observation freshness; old unlabelled private
    # blobs remain stored but cannot be reintroduced as current data.
    if envelope.get('tool') in restricted_tools or envelope.get('observation_scope'):
        from time import time
        grant=getattr(runtime_context,'observation_scope',None)
        if (not grant or grant!=envelope.get('observation_scope')
                or not isinstance(envelope.get('created_at'),int)
                or time()>=envelope['created_at']+600):
            return {'status':'error','error':{'code':'observation_expired','detail':'校园查询授权或结果已过期，请重新查询。'}}
    text = str(envelope.get('text') or '')
    offset = max(0, int(offset or 0))
    limit = min(8000, max(200, int(limit or 4000)))
    chunk = text[offset:offset + limit]
    next_offset = offset + len(chunk)
    return {'status': 'success', 'data': {
        'ref': ref, 'text': chunk, 'offset': offset, 'next_offset': next_offset,
        'total_chars': len(text), 'truncated': next_offset < len(text)}}


def drop_conversation(conversation_id, user_id=None) -> bool:
    """Delete only the authenticated owner's committed conversation result folder."""
    if user_id is None:return False
    try:
        root=ROOT.resolve()
        folder=root/str(int(user_id))/str(int(conversation_id))
        if folder.resolve()!=folder or folder.is_symlink():return False
        if not folder.exists():return True
        if not folder.is_dir():return False
        complete=True
        for item in folder.iterdir():
            if item.is_symlink() or item.resolve().parent!=folder or not item.is_file():
                complete=False;continue
            try:item.unlink(missing_ok=True)
            except OSError:
                time.sleep(.05)
                try:
                    if folder.resolve()!=folder or item.is_symlink() or item.resolve().parent!=folder:
                        complete=False;continue
                    item.unlink(missing_ok=True)
                except OSError:complete=False
        if complete:folder.rmdir()
        return complete
    except (OSError,ValueError,RuntimeError):return False
