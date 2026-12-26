# routers/chat.py —— 问答（SSE 流式）+ 会话管理
import json
import asyncio
import logging
import re
from contextlib import aclosing
from datetime import datetime

from fastapi import APIRouter, Depends, Request, Query
from fastapi.responses import StreamingResponse, Response
from sqlalchemy.orm import Session

from conversations import campus_context
from conversations.access import owned_conversation as _get_conv
from agent.runtime.tools import results as tool_results
from conversations import titles
from security.auth import require_auth
from core.config import settings
from database.db import ChatFile, Conversation, Document, Message, User, get_db
from core.errors import ApiError
from conversations.schemas import ChatBody, ConversationCreate, ConversationRename
from agent.core.request_control import ConversationLease, bounded_stream
from agent.core.request_control import check_cancelled, run_sync
from starlette.background import BackgroundTask
from artifacts import chat_files
from knowledge.catalog.document_availability import SourceUnavailable
from conversations.source_references import read_reference

router = APIRouter()


def _conversation_user(request: Request, user: User = Depends(require_auth)):
    """The portable profile permits only an existing authorized school user."""
    if getattr(request.app.state, 'desktop_full', None) is not None:
        if user.role!='user' or user.auth_source!='school':raise ApiError(403,'school_student_required')
        # Local conversation ownership is not authorization to read a school service.
        # Every personal service revalidates the school ticket at execution time.
    return user

logger = logging.getLogger(__name__)
DEFAULT_TITLES={"新对话","新建会话"}


def _conv_dict(c: Conversation) -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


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
                            title="新对话")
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
                     dashscope_probe=probe is not None, dashscope_live=live,
                     local_context_summarizer=(getattr(request.app.state, 'desktop_local_summarizer', None)
                                               if desktop is not None and not probe else None),
                     request=request if desktop is not None and not probe else None)
    except BaseException:
        if lease:
            lease.close()
        raise



def _chat(body,user,db,lease,*,dashscope_probe=False,
          dashscope_live=None,request=None,local_context_summarizer=None):
    """One owned conversation and native tool loop, never a task classifier."""
    from types import SimpleNamespace
    from conversations import desktop_context as ctx
    from conversations.campus_agent import is_native,native_events,request_bridge,safe_history_text,tool_schemas
    from llm.campus_prompt import REACT_PREFIX
    from llm.dashscope_live import scan_native_text
    from conversations.answer_stream import answer_chunks,answer_highlights
    from database.db import SessionLocal
    from time import time

    conv=_get_conv(db,user,body.conversation_id)
    cid,owner=conv.id,user.id
    identity=(user.username,user.name)
    viewer=SimpleNamespace(id=owner,role=user.role,auth_source=user.auth_source)
    question=(body.message or "").strip()
    file_ids=body.attachments or []
    replacement_id=prompt_id=None
    interrupted_meta={};completed_meta={};completed_files=[]
    if body.retry_message_id is not None:
        recent=db.query(Message).filter(Message.conversation_id==cid).order_by(Message.id.desc()).limit(2).all()
        if not recent or recent[0].id!=body.retry_message_id:raise ApiError(409,"会话已更新，请重新打开后再试")
        latest=recent[0]
        prompt=recent[1] if latest.role=="assistant" and len(recent)==2 else latest
        if prompt.role!="user":raise ApiError(409,"找不到原始提问")
        replacement_id=latest.id if latest.role=="assistant" else None
        prompt_id=prompt.id;question=prompt.content.strip()
        interrupted_meta=prompt.answer_json or {}
        if replacement_id is not None:
            completed_meta=latest.answer_json or {}
            completed_files=latest.files or []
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
    title_at_start,revision_at_start=conv.title,conv.updated_at
    db.close()
    seal=ctx.scope(owner,cid)
    authorization=ctx.observation_scope(request,viewer,cid)
    def frame(payload):
        return "data: "+json.dumps(payload,ensure_ascii=False,separators=(",",":"))+"\n\n"
    def current_school():
        if request is None:return False
        try:request.app.state.desktop_school_token(request,viewer);return True
        except (ApiError,AttributeError):return False
    def prepare_context(schemas,loop):
        with SessionLocal() as session:
            records=session.query(Message.id,Message.role,Message.content,Message.answer_json).join(
                Conversation,Conversation.id==Message.conversation_id).filter(
                    Message.conversation_id==cid,Conversation.user_id==owner,Message.id<prompt_id
                ).order_by(Message.id).all()
        rows=ctx.owned_history(
            ({"id":r.id,"role":r.role,"content":safe_history_text(r.content,identity),"meta":r.answer_json}
             for r in records),seal)
        def summary_bridge(aw):
            from agent.runtime import run_store
            return run_store.call_in_run(task="planning",purpose="context_summary",user_id=owner,
                conversation_id=cid,fn=lambda:request_bridge(loop,aw))
        summarizer=local_context_summarizer or (ctx.provider_summarizer(dashscope_live,summary_bridge,
            sanitize=lambda v:safe_history_text(v,identity)))
        return ctx.prepare(rows,question,seal,local_summarizer=summarizer,
            tool_pairs=ctx.provider_pairs(rows,seal,authorization if current_school() else None),now=int(time()),schemas=schemas,prefix=REACT_PREFIX)
    async def generate():
        yield frame({"user_message_id":prompt_id})
        window=None;tool_groups=[]
        if native:
            schemas=tool_schemas(request,viewer,tuple(file_ids),body.retry_message_id is not None)
            window=await run_sync(prepare_context,schemas,asyncio.get_running_loop())
            if window.used>ctx.MAX_TOKENS:raise ApiError(422,"campus_context_budget")
            history=window.local_messages[len(REACT_PREFIX):-1]
            yield frame(window.event("estimated"))
            received=[];product=None;provisional=""
            recovered=[];observed_at={}
            from conversations.campus_agent import WRITES
            recovered_ids=set()
            for meta,is_completed in ((interrupted_meta,False),(completed_meta,True)):
                # Both records originate from this exact original prompt/answer.
                # Durable generated files survive observation expiry; ordinary
                # personal results still require a current grant and freshness.
                for group in meta.get(ctx.TOOLS_KEY,[]):
                    if not isinstance(group,dict) or not isinstance(group.get("at"),int):continue
                    msgs=group.get("messages",[])
                    if not msgs:continue
                    pair=ctx.scoped_pair(ctx.ToolPair(prompt_id,msgs[0],tuple(msgs[1:]),1),
                        authorization_valid=bool(authorization and meta.get(ctx.AUTH_KEY)==authorization))
                    if not pair:continue
                    matched=[]
                    for call,obs in zip(pair.call["tool_calls"],pair.results):
                        if call["id"] in recovered_ids:continue
                        value=json.loads(obs["content"])
                        durable=(call.get("function",{}).get("name") in WRITES and
                                 isinstance(value.get("file"),dict) and value.get("status")=="success")
                        if not durable and (is_completed or group["at"]+600<int(time())):continue
                        recovered_ids.add(call["id"]);matched.append((call,obs))
                    if matched:
                        assistant={**pair.call,"tool_calls":[call for call,_ in matched],
                                   **({"content":None} if len(matched)!=len(pair.results) else {})}
                        recovered.extend([assistant,*(obs for _,obs in matched)])
                        observed_at[id(assistant)]=group["at"]

            def receipt_groups(messages):
                # Snapshot only completed call/result pairs, including partial batches.
                # Never claim success for the remaining unexecuted calls.
                retained=[];i=0
                while i<len(messages):
                    assistant=messages[i];i+=1
                    calls=assistant.get("tool_calls") or []
                    if not calls:continue
                    pairs=messages[i:i+len(calls)]
                    matched=[]
                    for call,obs in zip(calls,pairs):
                        if obs.get("role")!="tool" or obs.get("tool_call_id")!=call.get("id"):break
                        matched.append(dict(obs))
                    if matched:
                        group=[{**assistant,"tool_calls":calls[:len(matched)]},*matched]
                        # Preserve actual first observation time even after retry/recovery.
                        at=observed_at.setdefault(id(assistant),int(time()))
                        retained.extend(ctx.record_provider_groups(group,observed_at=at))
                    i+=len(matched)
                return retained
            def save_receipts(messages):
                received[:]=receipt_groups(messages)
            try:
                async with aclosing(native_events(question,provider=dashscope_live,request=request,viewer=viewer,
                    owner_identity=identity,conversation_id=cid,previous=history,attachments=tuple(file_ids),
                    retry=body.retry_message_id is not None,on_receipt=save_receipts,recovered=recovered,authorization=authorization)) as events:
                    async for kind,payload in events:
                        if kind=="delta":
                            provisional+=payload
                            yield frame({"content":payload})
                        elif kind=="replace":
                            provisional=payload
                            yield frame({"replace":payload})
                        elif kind=="result":product,round_messages,_=payload
            finally:
                if product is None and received:
                    # Keep the confirmed observations under this account+conversation,
                    # even after disconnection. Retry disables writes, never invents a final.
                    with SessionLocal() as session:
                        row=session.get(Message,prompt_id)
                        if row and row.conversation_id==cid:
                            row.answer_json={**(row.answer_json or {}),ctx.TOOLS_KEY:received,ctx.SESSION_KEY:seal,ctx.AUTH_KEY:authorization}
                            session.commit()
            if provisional!=product["text"]:yield frame({"replace":product["text"]})
            tool_groups=receipt_groups(round_messages)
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
        if completed_files:
            # Older persisted answers may carry a confirmed file without a native
            # call pair. Keep only reverified server-owned references; never
            # synthesize a tool call or re-execute a write on regeneration.
            from application.campus_artifacts import verified_result
            merged={f["file_id"]:f for f in product.get("files",())}
            with SessionLocal() as session:
                for f in completed_files:
                    if not isinstance(f,dict) or f.get("file_id") in merged:continue
                    try:ref=verified_result(session,viewer,cid,f.get("file_id",""))
                    except ApiError:continue
                    merged[ref["file_id"]]=ref
            product["files"]=list(merged.values())
        answer={"status":"answer","contexts":[],**product}
        if not native:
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
            if interrupted_meta:
                original=session.get(Message,prompt_id)
                if original is not None:original.answer_json=None
            saved.content=product["text"]
            meta={**answer,ctx.SESSION_KEY:seal,ctx.AUTH_KEY:authorization}
            if tool_groups:meta[ctx.TOOLS_KEY]=tool_groups
            if window and window.checkpoint:meta[ctx.SNAPSHOT_KEY]=window.checkpoint
            saved.answer_json=meta;saved.files=product.get("files") or None;saved.retrieved_docs=[]
            conversation=session.query(Conversation).filter(Conversation.id==cid,Conversation.user_id==owner).first()
            if conversation is None:raise ApiError(404,"会话不存在")
            # First successful answer only; a concurrent manual rename changes
            # the title/revision and wins this atomic conditional update.
            prior=session.query(Message.id).filter(Message.conversation_id==cid,Message.role=="assistant")
            if replacement_id:prior=prior.filter(Message.id!=replacement_id)
            if (title_at_start in DEFAULT_TITLES and not prior.first()
                    and (native or dashscope_probe or dashscope_live is not None)):
                auto=titles.placeholder_title(question)
                if auto:
                    session.query(Conversation).filter(Conversation.id==cid,Conversation.user_id==owner,
                        Conversation.title==title_at_start,Conversation.updated_at==revision_at_start).update(
                        {Conversation.title:auto},synchronize_session=False)
                    session.expire(conversation)
            conversation.updated_at=datetime.utcnow()
            session.flush();message_id=saved.id;conversation_info=_conv_dict(conversation);session.commit()
        yield frame({"replace":product["text"],"answer":answer})
        yield frame({"message_id":message_id,"retrieved_docs":[],"conversation":conversation_info})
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


# Desktop JSON transport budget; allow one complete, verified evidence-heavy
# message to exceed a page, never truncate its source cards or attachments.
HISTORY_PAGE_BYTES=450_000
HISTORY_SINGLE_BYTES=768*1024
HISTORY_FIELDS=('skill','campus_result','regulation_cards','regulations_status','answer_highlights')
HISTORY_PRIVATE={"_desktop_context_v1","_desktop_turn_scope_v1","_desktop_observation_scope_v1","_desktop_native_tools_v1",
                 "_desktop_public_pair_v1","_desktop_public_summary_v1","_desktop_previous_public_for_planning_v1"}


def _message_dict(m, *, paginated=False):
    meta=m.answer_json if isinstance(m.answer_json,dict) else {}
    row={"id":m.id,"role":m.role,"content":m.content,
         **{key:meta[key] for key in HISTORY_FIELDS if key in meta
            and (key!='skill' or meta[key] in {"classroom","schedule","knowledge","word","markdown"})},
         "retrieved_docs":m.retrieved_docs, "files":m.files or [],
         "created_at":m.created_at.isoformat() if m.created_at else None}
    if not paginated:
        row["answer"]=campus_context.public_answer({k:v for k,v in meta.items() if k not in HISTORY_PRIVATE}) if isinstance(m.answer_json,dict) else m.answer_json
    # The desktop consumes the canonical top-level content/cards/attachments.
    # Do not transmit the same evidence twice, or include internal model call args.
    return row


def _history_packet(rows, conversation, more):
    return {"messages":list(reversed(rows)),"has_more":more,
            "next_before_id":rows[-1]["id"] if rows and more else None,
            "conversation":_conv_dict(conversation)}


def _history_bytes(payload):
    return json.dumps(payload,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf-8")


@router.get("/conversations/{conversation_id}/messages")
def get_messages(conversation_id: int, user: User = Depends(_conversation_user), db: Session = Depends(get_db),
                 limit:int|None=Query(default=None,ge=1,le=100), before_id:int|None=Query(default=None,ge=1,le=999999999999999)):
    conversation=_get_conv(db,user,conversation_id)
    query=db.query(Message).filter(Message.conversation_id==conversation_id)
    if limit is None and before_id is None:
        # Legacy direct callers remain compatible; desktop always requests a bounded page.
        return [_message_dict(m) for m in query.order_by(Message.id.asc())]
    if before_id is not None:query=query.filter(Message.id<before_id)
    limit=limit or 50
    candidates=query.order_by(Message.id.desc()).limit(limit+1).all()
    rows=[]
    for m in candidates[:limit]:
        item=_message_dict(m,paginated=True)
        trial=rows+[item]
        encoded=_history_bytes(_history_packet(trial,conversation,len(candidates)>len(trial)))
        if len(encoded)>HISTORY_PAGE_BYTES:
            if rows:break
            if len(encoded)>HISTORY_SINGLE_BYTES:raise ApiError(413,"history_message_too_large")
            rows.append(item)
            break
        rows.append(item)
    payload=_history_bytes(_history_packet(rows,conversation,len(candidates)>len(rows)))
    return Response(content=payload,media_type="application/json")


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
    conv.updated_at=datetime.utcnow()
    db.commit()
    return _conv_dict(conv)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, request: Request, user: User = Depends(_conversation_user), db: Session = Depends(get_db)):
    conv = _get_conv(db, user, conversation_id)
    lease = ConversationLease(conversation_id)
    try:
        desktop_local = getattr(request.app.state, 'desktop_full', None) is not None
        # Explicit scoped metadata removal also works on databases without FK cascade.
        db.query(ChatFile).filter(ChatFile.conversation_id==conversation_id,ChatFile.user_id==user.id).delete(synchronize_session=False)
        db.delete(conv)
        db.commit()
        # Only a committed, authenticated deletion permits these exact scopes.
        try:files_clean=chat_files.drop_conversation_folder(conversation_id)
        except (OSError,RuntimeError):files_clean=False
        try:results_clean=tool_results.drop_conversation(conversation_id,user.id)
        except (OSError,RuntimeError):results_clean=False
        summary_clean=True
        if settings.database_url and not desktop_local:
            from memory.history import delete as delete_summary
            try:delete_summary(user.id,conversation_id)
            except (OSError,RuntimeError):summary_clean=False
        cleanup=bool(files_clean and results_clean and summary_clean)
        if not cleanup:logger.warning("conversation_disk_cleanup_incomplete conversation_id=%d",conversation_id)
    finally:lease.close()
    return {"ok":True,"cleanup_complete":cleanup,**({} if cleanup else {"warning":"conversation_deleted_disk_cleanup_incomplete"})}
