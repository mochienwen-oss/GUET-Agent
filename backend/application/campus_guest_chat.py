"""Loopback guest composer with optional public-only cloud interpretation."""

from collections import deque
from dataclasses import dataclass
from time import monotonic
from hmac import compare_digest
import re

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from conversations import campus_router, public_campus
from core.errors import ApiError
from knowledge.regulations import desktop_turn

PATH = "/api/campus/guest-chat"
METHOD_PATH = ("POST", PATH)
STREAM_PATH = PATH + "/stream"
METHOD_PATHS = (METHOD_PATH, ("POST", STREAM_PATH))
MAX_BODY = 2048
HEADER = "X-GUET-Guest-Composer"
CLOUD_HEADER = "X-GUET-Guest-Cloud"


class GuestMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    message: str = Field(min_length=1, max_length=240)


@dataclass(frozen=True)
class GuestToolRejection:
    capability: str
    error: ApiError


def attempt_guest_capability(request, capability):
    from application.campus_extra import CAMPUS_EXTRA_TOOLS
    bindings={**dict.fromkeys(CAMPUS_EXTRA_TOOLS,"desktop_campus_extra"),"schedule":"desktop_chat_course","campus_alerts":"desktop_chat_alerts"}
    if not callable(getattr(request.app.state,bindings.get(capability,""),None)):
        return {"text":public_campus.NO_ACCOUNT_READ},None
    from security.auth import require_session_token
    try:
        require_session_token(request)
    except ApiError as error:
        # Preserve the actual authorization result without routing raw
        # question, request, cookies or any user context to the model.
        return {"text":error.message+"。"},GuestToolRejection(capability,error)
    # A guest endpoint never performs an account read, even if an unexpected
    # request object reached this point.
    raise ApiError(403,"access_denied")


def prepare_guest(question, request):
    from llm.dashscope_live import scan_approved_text

    try:
        scan_approved_text(question)
    except ApiError:
        return {"text": public_campus.POLICY},None
    decision=public_campus.gate(question,campus_router.plan(question))
    if decision.kind=="read":
        return attempt_guest_capability(request,decision.capability)
    if public_campus.needs_read_resolution(question,decision):
        # This endpoint has no identity-bound reader. Pass the precondition result, not a private question, to the model.
        named=campus_router.alert_scope(question)
        capability="campus_alerts" if named else "schedule"
        return attempt_guest_capability(request,capability)
    boundary=public_campus.guest_boundary(decision)
    if boundary is not None:
        return boundary,None
    return None,decision

def reply_to_guest(question,request):
    """Synchronous local-only entry."""
    answer,decision=prepare_guest(question,request)
    if answer is not None:return answer,decision
    turn=desktop_turn.PublicReply.lookup(decision.public_part or question)
    return turn.display(application=decision.application),question if not decision.public_part and decision.application is None else None

async def resolve_guest(question,request,*,admit_turn):
    from conversations.campus_agent import is_native,run_native
    from llm.dashscope_live import scan_native_text
    model=guest_adapter(request) if not await request.is_disconnected() else None
    if is_native(model):
        try:scan_native_text(question)
        except ApiError:return {"text":"为保护你的具体身份和凭据，本轮未发送信息。"},None,None
        if not admit_turn():return {"text":"游客查询较频繁，请稍后再试。"},None,None
        answer,_,_=await run_native(question,provider=model,request=request)
        # Match the existing desktop guest wire contract; internal tool traces
        # and artifact fields are not part of the guest-facing response.
        allowed=("text","regulation_cards","regulations_status","answer_highlights","source_conflict")
        return {key:answer[key] for key in allowed if key in answer},None,None
    if model is not None and (getattr(model,"_one_call",False) or getattr(model,"_sai_check",False)):
        # Explicit historical connection diagnostics only.
        turn=await desktop_turn.PublicReply.acquire(question,provider=model,run_sync=run_in_threadpool)
        return turn.display(),question,turn
    return {"text":"当前未登录。本轮没有可用或已授权的模型，未检索资料，也没有查询个人记录。"},None,None


def guest_adapter(request):
    desktop=getattr(request.app.state,"desktop_full",None)
    expected=getattr(desktop,"guest_cloud_token","")
    supplied=request.headers.get(CLOUD_HEADER,"")
    if (not expected or not request.client or request.client.host not in {"127.0.0.1","::1"}
            or not re.fullmatch(r"[a-f0-9]{64}",supplied) or not compare_digest(expected,supplied)):
        return None
    model=getattr(desktop,"dashscope_live",None)
    return model if callable(getattr(model,"interpret_public",None)) else None


async def maybe_interpret(request,question,answer,turn=None):
    if isinstance(question,GuestToolRejection):
        model=guest_adapter(request)
        explain=getattr(model,"explain_guest_rejection",None)
        if callable(explain) and not await request.is_disconnected():
            clarification=await explain(question.capability,question.error)
            if clarification:
                return {"text":clarification}
        return answer
    turn = turn or desktop_turn.PublicReply(answer)
    if question is None or not turn.has_ranked_evidence:
        return answer
    model=guest_adapter(request)
    if model is None or await request.is_disconnected():
        return answer
    # This capability has no dialogue, session, or history argument.
    return await turn.interpret(question, lambda query, cards: model.interpret_public(query, cards, guest=True))


def register(app):
    import asyncio
    import json

    from starlette.background import BackgroundTask
    from starlette.responses import StreamingResponse
    from conversations.answer_stream import answer_chunks, answer_highlights

    lease = None
    planning_turns = deque()

    def admit_turn():
        # Charge once per guest turn; independent from the public-interpretation quota.
        now = monotonic()
        while planning_turns and now - planning_turns[0] >= 60:
            planning_turns.popleft()
        if len(planning_turns) >= 8 or (planning_turns and now - planning_turns[-1] < 2):
            return False
        planning_turns.append(now)
        return True

    def validate(request, body):
        if (request.headers.get(HEADER) != "v1" or request.headers.get("authorization")
                or request.headers.get("cookie")):
            raise ApiError(403, "access_denied")
        if not body.message.strip():
            raise ApiError(422, "invalid_request")

    def reserve():
        nonlocal lease
        if lease is not None:
            raise ApiError(429, "rate_limited")
        lease = object()
        return lease

    def release(ticket):
        nonlocal lease
        if lease is ticket:
            lease = None

    @app.post(PATH)
    async def guest_chat(request: Request, body: GuestMessage):
        validate(request, body)
        ticket = reserve()
        try:
            answer,question,turn = await resolve_guest(body.message.strip(),request,admit_turn=admit_turn)
            return await maybe_interpret(request,question,answer,turn)
        finally:
            release(ticket)

    @app.post(STREAM_PATH)
    async def guest_chat_stream(request: Request, body: GuestMessage):
        validate(request, body)
        ticket = reserve()

        def frame(payload):
            return "data: " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n\n"

        async def release_on_exit():
            release(ticket)

        async def output():
            try:
                yield frame({"status": "\u6b63\u5728\u5904\u7406\u672c\u673a\u6821\u56ed\u67e5\u8be2\u2026"})
                try:
                    answer,question,turn = await resolve_guest(body.message.strip(),request,admit_turn=admit_turn)
                except Exception:
                    # Never log raw questions, exception details, or upstream payloads.
                    answer = {"text": "\u672c\u6b21\u672a\u80fd\u5b8c\u6210\u672c\u673a\u67e5\u8be2\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002"}
                    question=None
                if await request.is_disconnected():
                    return
                if question is not None and guest_adapter(request):
                    if answer.get("regulation_cards"):
                        yield frame({"status": "正在核对原文能否回答你的问题…"})
                    answer = await maybe_interpret(request,question,answer,turn)
                if await request.is_disconnected():
                    return
                for delta in answer_chunks(answer["text"]):
                    if await request.is_disconnected():return
                    yield frame({"delta": delta})
                    # Deliver verified text in server batches; no renderer typewriter.
                    await asyncio.sleep(0.025)
                if await request.is_disconnected():return
                cards = answer.get("regulation_cards") or []
                highlights = (answer_highlights(answer["text"], cards) if not any(
                    "rank_group" in c for c in cards) else [])
                if highlights:
                    answer = {**answer, "answer_highlights": highlights}
                yield frame({"result": answer})
                yield "data: [DONE]\n\n"
            finally:
                release(ticket)

        return StreamingResponse(output(), media_type="text/event-stream", background=BackgroundTask(release_on_exit),
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
