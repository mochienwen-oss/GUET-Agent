"""Ephemeral, owner/session/conversation-bound classroom clarification."""
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import date
from hashlib import sha256
from hmac import new as hmac_new
from secrets import token_bytes
from threading import Lock
from time import monotonic
from typing import Callable
import json


@dataclass(frozen=True)
class ClassroomTurn:
    """Only the authenticated HTTP route creates this local capability."""
    question: str = field(repr=False)
    today: date
    pending_filters: str | None = field(default=None, repr=False)
    recheck_school: Callable | None = field(default=None, repr=False)


# A clarification is not a permanent capability or delegated school access.
_TTL = 600
_MAX_PENDING = 256
_KEY = token_bytes(32)
_pending = OrderedDict()
_lock = Lock()


def _scope(token, owner_id, conversation_id):
    if not token:
        return None
    payload = f"{owner_id}:{conversation_id}:{token}".encode("ascii")
    return hmac_new(_KEY, payload, sha256).digest()


def _expire(now):
    while _pending and next(iter(_pending.values()))[0] <= now:
        _pending.popitem(last=False)


def take_pending(token, owner_id, conversation_id, newest_message_id):
    """Consume only an immediately preceding unanswered request from this login."""
    key = _scope(token, owner_id, conversation_id)
    if key is None:
        return None
    with _lock:
        _expire(monotonic())
        row = _pending.pop(key, None)
    if row and row[1] == newest_message_id:
        return row[2]
    return None


def remember_pending(token, owner_id, conversation_id, reply_id, parsed_filters):
    """Store validated search filters only; never retain or reparse an old prompt."""
    key = _scope(token, owner_id, conversation_id)
    if key is None or type(reply_id) is not int or not isinstance(parsed_filters, dict):
        return
    wire = json.dumps(parsed_filters, ensure_ascii=True, separators=(",", ":"))
    if len(wire) > 2048:
        return
    with _lock:
        now = monotonic()
        _expire(now)
        _pending.pop(key, None)
        _pending[key] = (now + _TTL, reply_id, wire)
        while len(_pending) > _MAX_PENDING:
            _pending.popitem(last=False)
