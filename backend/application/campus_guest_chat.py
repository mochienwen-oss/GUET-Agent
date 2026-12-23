"""Loopback guest composer with optional public-only cloud interpretation."""

from dataclasses import dataclass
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
    bindings={"schedule":"desktop_chat_course","campus_alerts":"desktop_chat_alerts"}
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


def reply_to_guest(question, request):
    from llm.dashscope_live import scan_approved_text

    try:
        scan_approved_text(question)
    except ApiError:
        return {"text": public_campus.POLICY},None
    decision=public_campus.gate(question,campus_router.plan(question))
    if decision.kind=="read":
        return attempt_guest_capability(request,decision.capability)
    boundary=public_campus.guest_boundary(decision)
    if boundary is not None:
        return boundary,None
    turn = desktop_turn.PublicReply.lookup(decision.public_part or question)
    local = turn.display(application=decision.application)
    if decision.application is not None:
        return local,None
    # A mixed request with a removed/negated record clause is never submitted
    # in its original form, even if the independent public part had results.
    return local,question if not decision.public_part else None


def guest_adapter(request):
    desktop=getattr(request.app.state,"desktop_full",None)
    expected=getattr(desktop,"guest_cloud_token","")
    supplied=request.headers.get(CLOUD_HEADER,"")
    if (not expected or not request.client or request.client.host not in {"127.0.0.1","::1"}
            or not re.fullmatch(r"[a-f0-9]{64}",supplied) or not compare_digest(expected,supplied)):
        return None
    model=getattr(desktop,"dashscope_live",None)
    return model if callable(getattr(model,"interpret_public",None)) else None


async def maybe_interpret(request,question,answer):
    if isinstance(question,GuestToolRejection):
        model=guest_adapter(request)
        explain=getattr(model,"explain_guest_rejection",None)
        if callable(explain) and not await request.is_disconnected():
            clarification=await explain(question.capability,question.error)
            if clarification:
                return {"text":clarification}
        return answer
    turn = desktop_turn.PublicReply(answer)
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
            answer,question = await run_in_threadpool(reply_to_guest, body.message.strip(), request)
            return await maybe_interpret(request,question,answer)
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
                    answer,question = await run_in_threadpool(reply_to_guest, body.message.strip(), request)
                except Exception:
                    # Never log raw questions, exception details, or upstream payloads.
                    answer = {"text": "\u672c\u6b21\u672a\u80fd\u5b8c\u6210\u672c\u673a\u67e5\u8be2\uff0c\u8bf7\u7a0d\u540e\u91cd\u8bd5\u3002"}
                    question=None
                if await request.is_disconnected():
                    return
                if question is not None and guest_adapter(request):
                    if answer.get("regulation_cards"):
                        yield frame({"status": "正在核对原文能否回答你的问题…"})
                    answer = await maybe_interpret(request,question,answer)
                if await request.is_disconnected():
                    return
                for delta in answer_chunks(answer["text"]):
                    yield frame({"delta": delta})
                    # Deliver verified text in server batches; no renderer typewriter.
                    await asyncio.sleep(0.025)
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
