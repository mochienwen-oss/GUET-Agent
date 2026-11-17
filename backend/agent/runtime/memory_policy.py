"""记忆变更的程序化校验：模型只能提议，能否写入由这里决定。

关键约束（对应计划 6.2）：
- 每条变更必须带自己的来源消息 ID，且必须落在本批允许的消息里；
  不再把整批消息 ID 挂到每一条变更上。
- 只有用户明确陈述才能形成个人事实；本模块只接受已由上游筛过的用户轮次来源。
- 类型限定在 profile / preference / ongoing_goal / reference。
- 认证信息一律拒绝；宁可少记，不可记错。
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

ALLOWED_KINDS = {'profile', 'preference', 'ongoing_goal', 'reference'}
MAX_TEXT = 1000
_SENSITIVE = re.compile(
    r"密码|验证码|密钥|令牌|口令|(?i:\bpassword\b|\bpasswd\b|\bapi[_-]?key\b|"
    r"\baccess[_-]?token\b|\bcookie\b|\bauthorization\b|sk-[a-z0-9_-]{10,})")
_DIGITS = re.compile(r'\d+')


@dataclass(frozen=True)
class AcceptedPatch:
    action: str
    id: str | None
    text: str | None
    kind: str
    source_message_ids: tuple[int, ...]
    valid_until: str | None = None


@dataclass(frozen=True)
class RejectedPatch:
    action: str
    reason: str


def normalize_text(text) -> str:
    """比较用归一化：去空白、全半角与标点差异，不改变写入原文。"""
    value = str(text or '').strip().lower()
    value = value.replace('，', ',').replace('。', '.').replace('；', ';').replace('：', ':')
    return re.sub(r'\s+', ' ', value)


def _sources(value):
    if not isinstance(value, (list, tuple)):
        return ()
    out = []
    for item in value:
        if isinstance(item, bool):
            continue
        try:
            out.append(int(item))
        except (TypeError, ValueError):
            continue
    return tuple(dict.fromkeys(out))


def _valid_until(value):
    """只接受 YYYY-MM-DD；空值表示长期有效。"""
    if value in (None, ''):
        return None
    text = str(value).strip()
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return ''


def conflict_of(new_text, kind, existing) -> str | None:
    """同一类型下，仅数字/年份不同而其余一致，视为冲突（不覆盖）。"""
    target = normalize_text(new_text)
    if not target:
        return None
    target_shape = _DIGITS.sub('#', target)
    for key, value in existing or ():
        if str(value.get('kind') or '') != str(kind or ''):
            continue
        other = normalize_text(value.get('text'))
        if not other or other == target:
            continue
        if _DIGITS.sub('#', other) == target_shape:
            return str(key)
    return None


def same_text(existing, text, kind=None) -> str | None:
    target = normalize_text(text)
    for key, value in existing or ():
        if kind is not None and str(value.get('kind') or '') != str(kind):
            continue
        if normalize_text(value.get('text')) == target:
            return str(key)
    return None


def validate_memory_patch(changes, *, allowed_sources, existing_ids=None):
    """返回 (accepted, rejected)。任何一条不合格都不影响其他条。"""
    allowed = {int(item) for item in (allowed_sources or ())}
    existing = {str(item) for item in existing_ids} if existing_ids is not None else None
    accepted, rejected = [], []
    for change in changes or ():
        if not isinstance(change, dict):
            rejected.append(RejectedPatch('unknown', 'invalid_patch'))
            continue
        action = str(change.get('action') or '').strip()
        if action not in {'add', 'update', 'delete'}:
            rejected.append(RejectedPatch(action or 'unknown', 'invalid_action'))
            continue
        text = str(change.get('text') or '').strip()
        if len(text) > MAX_TEXT:
            rejected.append(RejectedPatch(action, 'text_too_long'))
            continue
        if text and _SENSITIVE.search(text):
            rejected.append(RejectedPatch(action, 'sensitive'))
            continue
        kind = str(change.get('kind') or 'reference').strip()
        if kind not in ALLOWED_KINDS:
            rejected.append(RejectedPatch(action, 'invalid_kind'))
            continue
        valid_until = _valid_until(change.get('valid_until'))
        if valid_until == '':
            rejected.append(RejectedPatch(action, 'invalid_valid_until'))
            continue
        sources = _sources(change.get('source_message_ids'))
        if action in {'add', 'update'}:
            if not text:
                rejected.append(RejectedPatch(action, 'missing_text'))
                continue
            if not sources:
                rejected.append(RejectedPatch(action, 'missing_source'))
                continue
        if sources and not set(sources).issubset(allowed):
            rejected.append(RejectedPatch(action, 'source_not_allowed'))
            continue
        key = str(change.get('id') or '').strip() or None
        if action in {'update', 'delete'}:
            if not key:
                rejected.append(RejectedPatch(action, 'missing_id'))
                continue
            if existing is not None and key not in existing:
                rejected.append(RejectedPatch(action, 'unknown_id'))
                continue
        accepted.append(AcceptedPatch(action=action, id=key, text=text or None,
                                      kind=kind, source_message_ids=sources,
                                      valid_until=valid_until))
    return accepted, rejected
