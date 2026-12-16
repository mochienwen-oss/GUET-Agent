"""工具能力策略：模型只能请求，是否允许由后端判定。

四类副作用（与计划一致）：
- read_public：公开资料，无用户身份也可读；
- read_private：本人数据，必须有已验证的 RuntimeContext；
- create_artifact：在本会话目录产出文件；
- change_private：修改本人记忆等可恢复数据；
- external_commit：对外提交/预约，当前没有工具使用，预留审批令牌校验。

身份只认 RuntimeContext；参数里出现 user_id / conversation_id / session_token 一律拒绝，
避免模型通过参数冒充其他用户。
"""
from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from enum import Enum


class Effect(str, Enum):
    READ_PUBLIC = 'read_public'
    READ_PRIVATE = 'read_private'
    CREATE_ARTIFACT = 'create_artifact'
    CHANGE_PRIVATE = 'change_private'
    EXTERNAL_COMMIT = 'external_commit'


_PRIVATE = {Effect.READ_PRIVATE.value, Effect.CREATE_ARTIFACT.value, Effect.CHANGE_PRIVATE.value}
_IDENTITY_KEYS = {'user_id', 'conversation_id', 'session_token', 'cookies'}
_APPROVAL_FIELDS = {'token', 'user_id', 'tool', 'args_sha256', 'expires_at'}


@dataclass(frozen=True)
class ToolDecision:
    allowed: bool
    code: str
    reason: str
    effect: str

    def to_dict(self):
        return {'allowed': self.allowed, 'code': self.code,
                'reason': self.reason, 'effect': self.effect}


def _allow(effect):
    return ToolDecision(True, 'ok', '', effect)


def _deny(code, reason, effect=''):
    return ToolDecision(False, code, reason, effect)


def args_fingerprint(args) -> str:
    payload = json.dumps(args or {}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(payload.encode('utf-8')).hexdigest()


def _approval_ok(approval, *, tool, user_id, args):
    if not isinstance(approval, dict) or not _APPROVAL_FIELDS.issubset(approval):
        return False
    if approval.get('tool') != tool or int(approval.get('user_id', -1)) != int(user_id):
        return False
    if approval.get('args_sha256') != args_fingerprint(args):
        return False
    try:
        return int(approval.get('expires_at', 0)) > int(time.time())
    except (TypeError, ValueError):
        return False


def authorize_tool(spec, args, runtime_context=None, *, approval=None) -> ToolDecision:
    raw = getattr(spec, 'effect', '')
    effect = raw.value if isinstance(raw, Effect) else str(raw or '')
    if effect not in {item.value for item in Effect}:
        return _deny('unknown_effect', '工具未声明有效的能力类型', effect)
    for key in _IDENTITY_KEYS:
        if isinstance(args, dict) and key in args:
            return _deny('identity_in_args', '身份信息不能由模型参数传入', effect)
    user_id = getattr(runtime_context, 'user_id', None)
    if effect in _PRIVATE or effect == Effect.EXTERNAL_COMMIT.value:
        if user_id is None:
            return _deny('missing_context', '工具缺少已验证的用户上下文', effect)
    capability = getattr(spec, 'required_capability', None)
    if capability:
        granted = getattr(runtime_context, 'capabilities', ()) or ()
        if capability not in granted:
            return _deny('missing_capability', '当前会话没有该能力授权', effect)
    if effect == Effect.EXTERNAL_COMMIT.value:
        if not _approval_ok(approval, tool=getattr(spec, 'name', ''), user_id=user_id, args=args):
            return _deny('approval_required', '该操作需要用户确认后才能执行', effect)
    return _allow(effect)
