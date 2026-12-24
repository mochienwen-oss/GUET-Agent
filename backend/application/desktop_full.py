"""Explicit embedded profile of application.app; never selected by an HTTP request."""
from dataclasses import dataclass, field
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
    dashscope_direct_send: bool = False
    guest_cloud_token: str = field(default="",repr=False)

    def record_request(self, method, path, status):
        print(json.dumps({'kind':'request', 'method':method, 'path':path, 'status':status}), flush=True)

    def health(self):
        from core.config import settings

        return {"status": "ok", "service": VERSION,
                "mode": "synthetic-school" if self.synthetic else "real-school",
                "rag": bool(settings.regulations_snapshot_path), "school_auth": True, "schedule": True,
                "model": self.synthetic or self.dashscope_live is not None,
                **({"dashscope_probe": True} if self.dashscope_probe else {}),
                **({"dashscope_live": True, "model_live": True, "model_provider": "dashscope"}
                   if self.dashscope_live is not None else {}),
                **({"dashscope_direct_send": True} if self.dashscope_direct_send else {})}

    def allows(self, method, path):
        from application.campus_artifacts import allows as allows_artifact
        if allows_artifact(method,path):return True
        from application.campus_memory import ROUTES
        if (method, path) in ROUTES:
            return True
        if (method, path) in {("POST", "/api/chat"), ("GET", "/api/desktop/health"),
                              ("GET", "/api/conversations"), ("POST", "/api/conversations")}:
            return True
        return bool(_CONVERSATION.fullmatch(path)) and (
            method == "GET" if path.endswith("/messages") else method in ("PATCH", "DELETE"))

    def scope(self, stack, *, synthetic_rooms, synthetic_table):
        """Temporary school/task scope; never mutate the real school state."""
        from campus import classrooms, schedule, tasks
        stack.enter_context(patch.object(tasks, "ROOT", self.state_dir / "campus_tasks"))
        stack.enter_context(patch.object(tasks, "_index", {}))
        stack.enter_context(patch.object(tasks, "_index_ready", False))

        def audit_handler(name):
            if self.audit:
                print(json.dumps({"kind": "campus_parameter_handler", "tool": name}), flush=True)

        def school_fixture(query, token):
            audit_handler("classroom")
            if not token or query.building == "G教学楼":
                raise ApiError(428, "学校登录已失效，请重新登录。")
            if query.building == "E教学楼":
                raise ApiError(502, "教务系统查询失败，请稍后再查。")
            result = {"date": query.date.isoformat(), "end_date": (query.end_date or query.date).isoformat(),
                      "weekdays": [str(n) for n in query.weekdays], **synthetic_rooms(query)}
            if query.building == "F教学楼":
                result["summary"] = {"total": 0, "buildings": []}
            return result

        def course_fixture(_user, token, term=None, **_options):
            audit_handler("course")
            if not token:
                raise ApiError(428, "学校登录已失效，请重新登录。")
            return synthetic_table(term)

        if self.synthetic:
            stack.enter_context(patch.object(classrooms, "query_free_classrooms", school_fixture))
            stack.enter_context(patch.object(schedule, "load_course_table", lambda _owner: None))
            stack.enter_context(patch.object(schedule, "synchronize_course_table", course_fixture))

    def model_complete(self, messages, *, task, purpose=None, on_delta=None):
        if not self.synthetic or self.dashscope_live is not None:
            raise ApiError(503, "campus_model_unavailable")
        from agent.core.request_control import check_cancelled
        from time import sleep

        # All Agent/router/SQL code stays real; only this provider is synthetic.
        if self.audit:
            print('{"kind":"desktop_model_call"}', flush=True)
        current = next((m["content"] for m in reversed(messages) if m["role"] == "user"), "")
        if self.dashscope_probe:
            from llm.dashscope_probe import QUESTION
            if task == "planning" and purpose in (None, "chat") and current == QUESTION:
                return self.dashscope_probe.complete(on_delta)
            if task != "title":
                raise ApiError(403, "dashscope_probe_fixed_question")
        if purpose == "classroom_slots":
            raise ApiError(503, "use_the_guarded_classroom_slots_contract")
        if purpose == "chat_intent":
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


def activate(origin, state_dir, *, synthetic, challenge_seconds=120, audit=False, dashscope_probe=None, dashscope_live=None,
             dashscope_direct_send=False, guest_cloud_token=""):
    global _preview
    if _preview is not None or not re.fullmatch(r"https://127\.0\.0\.1:[1-9][0-9]{3,4}", origin):
        raise RuntimeError("desktop_profile_requires_fresh_loopback_process")
    state_dir = Path(state_dir).resolve(strict=True)
    if not state_dir.is_dir():
        raise RuntimeError("desktop_profile_requires_isolated_state")
    if dashscope_probe is not None and not synthetic:
        raise RuntimeError("dashscope_probe_requires_synthetic_school")
    if dashscope_direct_send and dashscope_live is None:
        raise RuntimeError('dashscope_direct_send_requires_live')
    if dashscope_probe is not None and dashscope_live is not None:
        raise RuntimeError("dashscope_modes_are_exclusive")
    _preview = LocalDesktop(origin, state_dir, synthetic, challenge_seconds, bool(audit and synthetic),
                            dashscope_probe=dashscope_probe, dashscope_live=dashscope_live,
                            dashscope_direct_send=dashscope_direct_send,guest_cloud_token=guest_cloud_token)


def current():
    return _preview
