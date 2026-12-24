# routers/chat.py —— 问答（SSE 流式）+ 会话管理
import json
import asyncio
import logging
import re
from contextlib import aclosing
from datetime import datetime

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from conversations import campus_context
from conversations.access import owned_conversation as _get_conv
from agent.runtime.tools import results as tool_results
from conversations import titles
from security.auth import require_auth
from core.config import settings
from database.db import Conversation, Document, Message, User, get_db
from core.errors import ApiError
from conversations.schemas import ChatBody, ConversationCreate, ConversationRename
from agent.core.request_control import ConversationLease, bounded_stream
from agent.core.request_control import check_cancelled, run_sync
from starlette.background import BackgroundTask
from artifacts import chat_files
from knowledge.catalog.document_availability import SourceUnavailable
from conversations.source_references import prepare_references, read_reference

router = APIRouter()


def _conversation_user(request: Request, user: User = Depends(require_auth)):
    """The portable profile permits only an existing authorized school user."""
    if getattr(request.app.state, 'desktop_full', None) is not None:
        if user.role!='user' or user.auth_source!='school':raise ApiError(403,'school_student_required')
        # Local conversation ownership is not authorization to read a school service.
        # Every personal service revalidates the school ticket at execution time.
    return user

logger = logging.getLogger(__name__)


def _conv_dict(c: Conversation) -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


async def _auto_title(conversation_id: int, question: str, placeholder: str,
                      enabled: bool) -> str:
    """首答定稿后，让模型给会话起一个短标题并落库；没做成则返回空串。"""
    if not enabled or not titles.needs_model(question):
        return ""
    from database.db import SessionLocal
    s = SessionLocal()
    try:
        cur = s.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not cur or cur.title != placeholder:
            return ""
        new_title = await model_tasks.generate_title(question, user_id=cur.user_id, conversation_id=conversation_id)
        if not new_title:
            return ""
        cur.title = new_title
        check_cancelled()
        s.commit()
        return new_title
    except Exception:
        return ""
    finally:
        s.close()


@router.post("/chat")
def chat(body: ChatBody, request: Request, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    desktop = getattr(request.app.state, 'desktop_full', None)
    live = desktop.dashscope_live if desktop is not None else None
    if desktop is not None:
        if body.skill or len(body.attachments or [])>5 or len(body.message)>400:
            raise ApiError(422, 'invalid_request')
    probe = desktop.dashscope_probe if desktop is not None else None
    direct = desktop is not None and desktop.dashscope_direct_send
    if not direct and "intentional_desktop_send" in body.model_fields_set:
        raise ApiError(422, "direct_desktop_send_not_enabled")
    if live is not None and not direct and body.outbound_consent is not True and not desktop.synthetic:
        live=None # No consent: the local user session and explicit UI services remain usable.
    if live is not None:
        from llm.dashscope_live import scan_approved_text
        if direct:
            if body.intentional_desktop_send is not True:
                raise ApiError(403, "intentional_desktop_send_required")
            if "outbound_consent" in body.model_fields_set:
                raise ApiError(422, "invalid_direct_desktop_send")
        elif body.outbound_consent is not True:
            raise ApiError(403, '请确认只将本条问题发送给阿里云百炼。')
        if body.model_extra or (body.retry_message_id is not None and (getattr(live,'_one_call',False) or getattr(live,'_sai_check',False))):
            raise ApiError(422, '请提交一条新的独立问题。')
        # Before storing anything or starting SSE, so blocked pasted data stays in the draft.
        scan_text = re.sub(r"(?<!\d)20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])(?!\d)","日期",body.message) if not desktop.synthetic else None
        if body.retry_message_id is None:
            from conversations.campus_agent import is_native
            if is_native(live):
                from llm.dashscope_live import scan_native_text
                scan_native_text(body.message,identity=(user.username,user.name))
            else:scan_approved_text(body.message, identity=(user.username,user.name), local_numeric_scan=scan_text)
    if probe:
        from llm.dashscope_probe import FIXTURE, QUESTION
        if user.username != FIXTURE or body.message != QUESTION or body.retry_message_id is not None:
            raise ApiError(422, 'dashscope_probe_fixed_question')
    if body.retry_message_id is not None and not body.conversation_id:
        raise ApiError(400, "重新生成需要指定会话")
    if body.retry_message_id is None and not (body.message or "").strip():
        raise ApiError(400, "请输入问题")
    if not body.conversation_id:
        conv = Conversation(user_id=user.id,
                            title=titles.placeholder_title(body.message.strip()) or "新对话")
        db.add(conv)
        db.commit()
        db.refresh(conv)
        body = body.model_copy(update={"conversation_id": conv.id})
    _get_conv(db, user, body.conversation_id)
    lease = ConversationLease(body.conversation_id)
    try:
        if probe:
            probe.reserve()
        # 鉴权中间件会写入学校会话令牌；单元测试直接调用时按无会话处理。
        return _chat(body, user, db, lease,
                     session_token=getattr(request.state, 'sai_session_token', ''),
                     desktop_local=desktop is not None, dashscope_probe=probe is not None,
                     dashscope_live=live, synthetic_school=bool(desktop and desktop.synthetic),
                     local_context_summarizer=(getattr(request.app.state, 'desktop_local_summarizer', None)
                                               if desktop is not None and not probe else None),
                     desktop_services=(
                         getattr(request.app.state, 'desktop_chat_course', None),
                         getattr(request.app.state, 'desktop_chat_alerts', None), request,
                     ) if desktop is not None and not probe else None)
    except BaseException:
        if lease:
            lease.close()
        raise



def _chat(body,user,db,lease,*,session_token='',desktop_local=False,dashscope_probe=False,
          dashscope_live=None,synthetic_school=False,desktop_services=None,local_context_summarizer=None):
    """One owned conversation and native tool loop, never a task classifier."""
    from types import SimpleNamespace
    from conversations import desktop_context as ctx
    from conversations.campus_agent import is_native,run_native,safe_history_text,tool_schemas
    from llm.campus_prompt import REACT_PREFIX
    from llm.dashscope_live import scan_native_text
    from conversations.answer_stream import answer_chunks,answer_highlights
    from database.db import SessionLocal
    from time import time

    conv=_get_conv(db,user,body.conversation_id)
    cid,owner=conv.id,user.id
    identity=(user.username,user.name)
    viewer=SimpleNamespace(id=owner,role=user.role,auth_source=user.auth_source)
    request=desktop_services[2] if desktop_services else None
    question=(body.message or "").strip()
    file_ids=body.attachments or []
    replacement_id=prompt_id=None
    if body.retry_message_id is not None:
        recent=db.query(Message).filter(Message.conversation_id==cid).order_by(Message.id.desc()).limit(2).all()
        if not recent or recent[0].id!=body.retry_message_id:raise ApiError(409,"会话已更新，请重新打开后再试")
        latest=recent[0]
        prompt=recent[1] if latest.role=="assistant" and len(recent)==2 else latest
        if prompt.role!="user":raise ApiError(409,"找不到原始提问")
        replacement_id=latest.id if latest.role=="assistant" else None
        prompt_id=prompt.id;question=prompt.content.strip()
        file_ids=[ref["file_id"] for ref in prompt.files or []]
    if not question:raise ApiError(400,"请输入问题")
    native=is_native(dashscope_live) and request is not None
    if native:scan_native_text(question,identity=identity)
    refs=[]
    for file_id in file_ids:
        try:row=chat_files.get(db,file_id,user_id=owner,conversation_id=cid)
        except chat_files.FileNotAvailable as e:raise ApiError(400,str(e)) from None
        refs.append(chat_files.public(row))
    if prompt_id is None:
        row=Message(conversation_id=cid,role="user",content=question,files=refs or None)
        db.add(row);conv.updated_at=datetime.utcnow();db.flush();prompt_id=row.id;db.commit()
    db.close()
    seal=ctx.scope(owner,cid,session_token)
    def frame(payload):
        return "data: "+json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n\n"
    def current_school():
        if request is None:return False
        try:request.app.state.desktop_school_token(request,viewer);return True
        except (ApiError,AttributeError):return False
    def prepare_context(schemas):
        authorized=current_school()
        with SessionLocal() as session:
            records=session.query(Message.id,Message.role,Message.content,Message.answer_json).join(
                Conversation,Conversation.id==Message.conversation_id).filter(
                    Message.conversation_id==cid,Conversation.user_id==owner,Message.id<prompt_id
                ).order_by(Message.id).all()
            from application.campus_memory import list_values
            prefs=list_values(session,owner) if getattr(request.app.state,"campus_memory_enabled",False) and authorized else {}
        rows=ctx.signed_history(
            ({"id":r.id,"role":r.role,"content":safe_history_text(r.content,identity),"meta":r.answer_json}
             for r in records),seal) if authorized else []
        return ctx.prepare(rows,question,seal,local_summarizer=local_context_summarizer,
            tool_pairs=ctx.provider_pairs(rows,seal),now=int(time()),schemas=schemas,preferences=prefs,prefix=REACT_PREFIX)
    async def generate():
        yield frame({"user_message_id":prompt_id})
        window=None;tool_groups=[]
        if native:
            schemas=tool_schemas(request,viewer,tuple(file_ids),body.retry_message_id is not None)
            window=await run_sync(prepare_context,schemas)
            if window.used>ctx.MAX_TOKENS:raise ApiError(422,"campus_context_budget")
            history=window.local_messages[len(REACT_PREFIX):-1] if current_school() else []
            product,round_messages,_=await run_native(question,provider=dashscope_live,request=request,viewer=viewer,
                owner_identity=identity,conversation_id=cid,previous=history,attachments=tuple(file_ids),
                retry=body.retry_message_id is not None)
            tool_groups=ctx.record_provider_groups(round_messages,observed_at=int(time()))
            yield frame(window.event("estimated"))
        elif dashscope_live is not None and (getattr(dashscope_live,"_one_call",False) or getattr(dashscope_live,"_sai_check",False)):
            # Explicit connection diagnostics only, not a fallback workflow.
            if getattr(dashscope_live,"_sai_check",False):
                from knowledge.regulations.desktop_turn import PublicReply
                turn=await PublicReply.acquire(question,provider=dashscope_live,run_sync=run_sync)
                product=await turn.interpret(question,dashscope_live.interpret_public)
            else:
                parts=[]
                async for part in dashscope_live.stream(question):parts.append(part)
                product={"text":"".join(parts)}
        elif dashscope_probe:
            from application.desktop_full import current
            reply=await run_sync(current().model_complete,[{"role":"user","content":question}],task="planning",purpose="chat")
            product={"text":reply.get("text") or "模型验证未完成。"}
        else:
            product={"text":"本轮没有可用或已授权的模型，未查询校园数据。"}
            if not current_school():product["text"]+=" 当前校园登录态不可用；查看本人业务前，请重新登录。"
        answer={"status":"answer","contexts":[],**product}
        for part in answer_chunks(product["text"]):yield frame({"content":part})
        for file in product.get("files") or []:yield frame({"file":file})
        cards=product.get("regulation_cards") or []
        if cards:
            yield frame({k:product[k] for k in ("regulation_cards","regulations_status","source_conflict") if k in product})
            highlights=answer_highlights(product["text"],cards)
            if highlights:answer["answer_highlights"]=highlights
        if product.get("calls"):yield frame({"calls":product["calls"]})
        check_cancelled()
        with SessionLocal() as session:
            if replacement_id:
                saved=session.get(Message,replacement_id)
                if saved is None or saved.conversation_id!=cid:raise ApiError(409,"原回答已不存在，请重新打开会话")
            else:saved=Message(conversation_id=cid,role="assistant");session.add(saved)
            saved.content=product["text"]
            meta={**answer,ctx.SESSION_KEY:seal}
            if tool_groups:meta[ctx.TOOLS_KEY]=tool_groups
            if window and window.checkpoint:meta[ctx.SNAPSHOT_KEY]=window.checkpoint
            saved.answer_json=meta;saved.files=product.get("files") or None;saved.retrieved_docs=[]
            conversation=session.query(Conversation).filter(Conversation.id==cid,Conversation.user_id==owner).first()
            if conversation is None:raise ApiError(404,"会话不存在")
            conversation.updated_at=datetime.utcnow()
            session.flush();message_id=saved.id;session.commit()
        yield frame({"replace":product["text"],"answer":answer})
        yield frame({"message_id":message_id,"retrieved_docs":[]})
        yield "data: [DONE]\n\n"
    async def controlled_generate():
        try:
            async with aclosing(bounded_stream(generate(),settings.agent_request_timeout_seconds)) as stream:
                async for event in stream:yield event
        except (asyncio.CancelledError,GeneratorExit,InterruptedError):raise
        except ApiError as error:
            yield frame({"error":error.message});yield "data: [DONE]\n\n"
        except (TimeoutError,asyncio.TimeoutError):
            yield frame({"error":"本轮查询超时，未完成。"});yield "data: [DONE]\n\n"
        except Exception as error:
            logger.warning("campus_turn_failed kind=%s",type(error).__name__)
            yield frame({"error":"校园模型服务未完成本轮请求，请稍后重试。"});yield "data: [DONE]\n\n"
        finally:lease.close()
    return StreamingResponse(controlled_generate(),media_type="text/event-stream",
        background=BackgroundTask(lease.close),headers={"Cache-Control":"no-cache","Connection":"keep-alive","X-Accel-Buffering":"no"})

@router.get("/conversations")
def list_conversations(user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    convs = (db.query(Conversation)
             .filter(Conversation.user_id == user.id)
             .order_by(Conversation.updated_at.desc())
             .all())
    return [_conv_dict(c) for c in convs]


@router.post("/conversations")
def create_conversation(body: ConversationCreate, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    conv = Conversation(user_id=user.id,
                        title=titles.placeholder_title(body.title or "") or "新对话")
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return _conv_dict(conv)


@router.get("/conversations/{conversation_id}/messages")
def get_messages(conversation_id: int, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    _get_conv(db, user, conversation_id)
    msgs = (db.query(Message)
            .filter(Message.conversation_id == conversation_id)
            .order_by(Message.id.asc())
            .all())
    return [
        {"id": m.id, "role": m.role, "content": m.content,
         **{key: m.answer_json[key] for key in ('skill', 'campus_result', 'regulation_cards', 'regulations_status', 'answer_highlights')
            if m.answer_json and key in m.answer_json
            and (key != 'skill' or m.answer_json[key] in {"classroom","schedule","knowledge","word","markdown"})},
         "retrieved_docs": m.retrieved_docs,
         "answer": campus_context.public_answer({
             key: value for key, value in m.answer_json.items() if key not in {"_desktop_context_v1","_desktop_turn_scope_v1","_desktop_native_tools_v1",
                                 "_desktop_public_pair_v1","_desktop_public_summary_v1","_desktop_previous_public_for_planning_v1"}
         } if isinstance(m.answer_json, dict) else m.answer_json),
         "files": m.files or [],
         "created_at": m.created_at.isoformat() if m.created_at else None}
        for m in msgs
    ]


@router.get("/conversations/{conversation_id}/messages/{message_id}/sources/{citation_id}")
def message_source(conversation_id: int, message_id: int, citation_id: str,
                   full: bool = False, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    _get_conv(db, user, conversation_id)
    message = db.query(Message).filter(Message.id == message_id,
                                      Message.conversation_id == conversation_id,
                                      Message.role == 'assistant').first()
    if not message:
        raise ApiError(404, '回答不存在')
    reference = next((row for row in message.retrieved_docs or []
                      if row.get('citation_id') == citation_id), None)
    if reference is None:
        raise ApiError(404, '该回答没有保存这条引用')
    doc_id = str(reference.get('doc_id') or '')
    document = db.query(Document).filter(Document.id == int(doc_id)).first() if doc_id.isdigit() else None
    try:
        return read_reference(reference, document, full=full)
    except SourceUnavailable:
        raise ApiError(409, '读取期间资料发生更新，请稍后重新打开') from None


@router.patch("/conversations/{conversation_id}")
def rename_conversation(conversation_id: int, body: ConversationRename, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    conv = _get_conv(db, user, conversation_id)
    conv.title = (body.title or "").strip() or "新对话"
    db.commit()
    return _conv_dict(conv)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, request: Request, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    conv = _get_conv(db, user, conversation_id)
    lease = ConversationLease(conversation_id)
    try:
        desktop_local = getattr(request.app.state, 'desktop_full', None) is not None
        if settings.database_url and not desktop_local:
            from memory.history import delete as delete_summary
            delete_summary(user.id, conversation_id)
        db.delete(conv)  # messages / chat_files 由外键 CASCADE 连带删除
        db.commit()
        if not desktop_local:
            chat_files.drop_conversation_folder(conversation_id)  # Only this conversation's artifacts.
            tool_results.drop_conversation(conversation_id, user.id)
    finally:
        lease.close()
    return {"ok": True}
