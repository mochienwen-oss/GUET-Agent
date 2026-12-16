"""Explicit embedded profile of application.app; never selected by an HTTP request."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
from pathlib import Path
import re
from unittest.mock import patch

from core.errors import ApiError


VERSION = "guet-full-desktop-v1"
_CONVERSATION = re.compile(r"/api/conversations/[1-9][0-9]{0,14}(?:/messages)?$")
_preview = None


@dataclass(frozen=True)
class LocalDesktop:
    origin: str
    state_dir: Path
    synthetic: bool
    challenge_seconds: int = 120
    audit: bool = False
    dashscope_probe: object = field(default=None, repr=False)
    dashscope_live: object = field(default=None, repr=False)

    def record_request(self, method, path, status):
        print(json.dumps({'kind':'request', 'method':method, 'path':path, 'status':status}), flush=True)

    def health(self):
        return {"status": "ok", "service": VERSION,
                "mode": "synthetic-school" if self.synthetic else "real-school",
                "rag": False, "school_auth": True, "schedule": True,
                "model": self.synthetic or self.dashscope_live is not None,
                **({"dashscope_probe": True} if self.dashscope_probe else {}),
                **({"dashscope_live": True, "model_live": True, "model_provider": "dashscope"}
                   if self.dashscope_live is not None else {})}

    def allows(self, method, path):
        if (method, path) in {("POST", "/api/chat"), ("GET", "/api/desktop/health"),
                              ("GET", "/api/conversations"), ("POST", "/api/conversations")}:
            return True
        return bool(_CONVERSATION.fullmatch(path)) and (
            method == "GET" if path.endswith("/messages") else method in ("PATCH", "DELETE"))

    def scope(self, stack, *, synthetic_rooms):
        """Temporary school/task scope; never mutate the real school state."""
        from campus import classrooms, tasks
        stack.enter_context(patch.object(tasks, "ROOT", self.state_dir / "campus_tasks"))
        stack.enter_context(patch.object(tasks, "_index", {}))
        stack.enter_context(patch.object(tasks, "_index_ready", False))

        def school_fixture(query, _token):
            return {"date": query.date.isoformat(), **synthetic_rooms(query)}

        if self.synthetic:
            stack.enter_context(patch.object(classrooms, "query_free_classrooms", school_fixture))

    def model_complete(self, messages, *, task, purpose=None, on_delta=None):
        if not self.synthetic or self.dashscope_live is not None:
            raise ApiError(503, "campus_model_unavailable")
        from agent.core.request_control import check_cancelled
        from notifications.mail import BEIJING
        from time import sleep

        # All Agent/router/SQL code stays real; only this provider is synthetic.
        current = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        if self.dashscope_probe:
            from llm.dashscope_probe import QUESTION
            if task == "planning" and purpose in (None, "chat") and current == QUESTION:
                return self.dashscope_probe.complete(on_delta)
            if task != "title":
                raise ApiError(403, "dashscope_probe_fixed_question")
        if purpose == "classroom_slots":
            when = (datetime.now(BEIJING).date() + timedelta(days=1)).isoformat()
            text = json.dumps({"query": {"start_date": when, "units": ["1", "2", "3", "4"]}})
        elif purpose == "chat_intent":
            text = '{"intent":"conversation","question":""}'
        elif task == "title":
            text = "合成会话"
        else:
            text = "合成模型回复：" + str(current)[:160]
        check_cancelled()
        if on_delta:
            cut = max(1, len(text) // 2)
            on_delta(text[:cut])
            if current == "Synthetic cancellation probe":
                for _ in range(24):
                    sleep(.08)
                    check_cancelled()
            on_delta(text[cut:])
        return {"text": text, "calls": [], "usage": None,
                "message": {"role": "assistant", "content": text}}


def activate(origin, state_dir, *, synthetic, challenge_seconds=120, audit=False, dashscope_probe=None, dashscope_live=None):
    global _preview
    if _preview is not None or not re.fullmatch(r"https://127\.0\.0\.1:[1-9][0-9]{3,4}", origin):
        raise RuntimeError("desktop_profile_requires_fresh_loopback_process")
    state_dir = Path(state_dir).resolve(strict=True)
    if not state_dir.is_dir():
        raise RuntimeError("desktop_profile_requires_isolated_state")
    if dashscope_probe is not None and not synthetic:
        raise RuntimeError("dashscope_probe_requires_synthetic_school")
    if dashscope_probe is not None and dashscope_live is not None:
        raise RuntimeError("dashscope_modes_are_exclusive")
    _preview = LocalDesktop(origin, state_dir, synthetic, challenge_seconds, bool(audit and synthetic),
                            dashscope_probe=dashscope_probe, dashscope_live=dashscope_live)


def current():
    return _preview
