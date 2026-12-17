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

from agent.orchestration import chat_skills, model_tasks
from agent.orchestration import graph as agent_graph
from campus.classroom_dialog import ClassroomTurn, remember_pending, take_pending
from campus.classroom_intent import classify_classroom_intent
from agent.runtime import context_builder, cost_budget
from agent.runtime.tools import results as tool_results
from knowledge.answer.replies import RETRIEVAL_REPLIES
from conversations import conversation_context_store as context_store
from conversations import titles
from security.auth import require_auth
from core.config import settings
from database.db import Conversation, Document, Message, User, get_db
from core.errors import ApiError
from presentations.tool import StateCorrupt
from presentations.rendering.delivery import TaskCorrupt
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
        request.app.state.desktop_school_token(request, user)
    return user

logger = logging.getLogger(__name__)


def _conv_dict(c: Conversation) -> dict:
    return {
        "id": c.id,
        "title": c.title,
        "updated_at": c.updated_at.isoformat() if c.updated_at else None,
    }


def _get_conv(db: Session, user: User, conversation_id: int) -> Conversation:
    c = (db.query(Conversation)
         .filter(Conversation.id == conversation_id, Conversation.user_id == user.id)
         .first())
    if not c:
        raise ApiError(404, "会话不存在")
    return c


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
        if not desktop.synthetic and live is None:
            raise ApiError(503, 'campus_model_unavailable')
        if body.attachments or body.skill or len(body.message) > 400:
            raise ApiError(422, 'invalid_request')
    probe = desktop.dashscope_probe if desktop is not None else None
    direct = live is not None and desktop.dashscope_direct_send
    if not direct and "intentional_desktop_send" in body.model_fields_set:
        raise ApiError(422, "direct_desktop_send_not_enabled")
    if live is not None:
        from llm.dashscope_live import scan_approved_text
        if direct:
            if body.intentional_desktop_send is not True:
                raise ApiError(403, "intentional_desktop_send_required")
            if "outbound_consent" in body.model_fields_set:
                raise ApiError(422, "invalid_direct_desktop_send")
        elif body.outbound_consent is not True:
            raise ApiError(403, '请确认只将本条问题发送给阿里云百炼。')
        if body.retry_message_id is not None or body.model_extra:
            raise ApiError(422, '请提交一条新的独立问题。')
        # Before storing anything or starting SSE, so blocked pasted data stays in the draft.
        scan_approved_text(body.message, identity=(user.username, user.name))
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
                     dashscope_live=live, synthetic_school=bool(desktop and desktop.synthetic))
    except BaseException:
        if lease:
            lease.close()
        raise


def _chat(body, user, db, lease, *, session_token='', desktop_local=False, dashscope_probe=False,
          dashscope_live=None, synthetic_school=False):
    conv = _get_conv(db, user, body.conversation_id)
    conversation_id, owner_id = conv.id, user.id
    school_account = user.role == 'user' and user.auth_source == 'school'
    file_ids = body.attachments or []
    user_message_id = replacement_id = None
    selected_skill = body.skill
    retry_intent = None
    question = (body.message or "").strip()
    if body.retry_message_id is not None:
        messages = (db.query(Message).filter(Message.conversation_id == conversation_id)
                    .order_by(Message.id.desc()).limit(2).all())
        if not messages or messages[0].id != body.retry_message_id:
            raise ApiError(409, "会话已更新，请重新打开后再试")
        latest = messages[0]
        if latest.role == "assistant":
            replacement_id = latest.id
            prompt = messages[1] if len(messages) == 2 else None
        else:
            prompt = latest
        if prompt is None or prompt.role != "user":
            raise ApiError(409, "找不到原始提问")
        user_message_id = prompt.id
        question = prompt.content.strip()
        file_ids = [ref["file_id"] for ref in (prompt.files or [])]
        retry_intent = (prompt.answer_json or {}).get('intent') or (prompt.answer_json or {}).get('skill') or (
            (latest.answer_json or {}).get('skill') if replacement_id else None)

    if not question:
        raise ApiError(400, "请输入问题")
    prior = db.query(Message).filter(Message.conversation_id == conversation_id)
    if user_message_id is not None:
        prior = prior.filter(Message.id < user_message_id)
    recent = prior.order_by(Message.id.desc()).limit(6).all()
    route_history = [{"role": item.role, "content": item.content} for item in reversed(recent)]
    previous_prompt = next((item for item in recent if item.role == 'user'), None)
    previous_meta = (previous_prompt.answer_json or {}) if previous_prompt else {}
    previous_intent = previous_meta.get('intent') or previous_meta.get('skill')
    previous_answer = next((item for item in recent
                            if item.role == 'assistant' and previous_prompt and item.id > previous_prompt.id), None)
    has_table = bool(file_ids) or any(
        ref.get('filename', '').lower().endswith(('.xlsx', '.csv'))
        for item in recent for ref in (item.files or []))

    # This is the only entry to classroom date binding: after authentication and ownership,
    # before the generic agent, date detector, and any campus model/campus-handler call.
    may_query_classroom = school_account and bool(session_token) and (not desktop_local or
        (synthetic_school and dashscope_live is None and not dashscope_probe))
    pending = (take_pending(session_token, owner_id, conversation_id, recent[0].id if recent else None)
               if may_query_classroom and body.retry_message_id is None else None)
    classroom_kind = classify_classroom_intent(question, has_owned_pending=pending is not None)
    classroom = None
    if body.retry_message_id is not None and (classroom_kind != "none" or
                                             retry_intent in {"classroom", "classroom_clarify", "classroom_document"}):
        raise ApiError(409, "classroom_send_new_request")

    direct_intent = chat_skills.match_intent(question, has_table=has_table)
    # A quoted/negated/meta mention must not fall through to the old substring rule.
    if direct_intent == "classroom":
        direct_intent = "conversation"
    # A previous completed classroom search never authorizes interpreting a bare date.
    follow_up = None if direct_intent or previous_intent in {"classroom", "classroom_clarify", "classroom_document"} else (
        chat_skills.follow_up_intent(question, previous_intent))
    format_reply = chat_skills.requested_format(question) if previous_intent == 'clarify' else None
    intent = 'conversation' if dashscope_probe else (retry_intent or direct_intent or format_reply or follow_up or
                                                   (selected_skill if selected_skill != "classroom" else None))
    doc_tail = (re.fullmatch(r"(?is)(.+?)(?:[,\uff0c;\uff1b]\s*(?:\u7136\u540e|\u518d)?\s*|"
                             r"(?:\u7136\u540e|\u518d)\s*)(?:\u628a\u7ed3\u679c)?"
                             r"\s*(?:\u751f\u6210|\u505a\u6210|\u5bfc\u51fa|\u6574\u7406\u6210)\s*"
                             r"(?:Word|docx|Markdown|\.md)\s*(?:\u6587\u4ef6|\u6587\u6863)?[.\u3002!?\uff01\uff1f]?",
                             question)
                if direct_intent in {"word", "markdown"} and not desktop_local else None)
    doc_query = doc_tail[1].strip() if doc_tail else None
    document_classroom = doc_query is not None and classify_classroom_intent(doc_query) == "query"
    if document_classroom:
        if body.retry_message_id is not None:
            raise ApiError(409, "classroom_send_new_request")
        safe_question = doc_query
    else:
        safe_question = question
        if not dashscope_probe:
            if classroom_kind in {"query", "follow_up"}:
                intent = "classroom"
            elif classroom_kind == "clarify":
                intent = "classroom_clarify"
    if may_query_classroom and (document_classroom or classroom_kind in {"query", "follow_up"}) and not file_ids:
        from agent.orchestration.campus_parameter_flow import campus_today
        def require_same_school():
            from database.db import SessionLocal
            from security.auth import _get_user
            from security import school_auth
            try:
                with SessionLocal() as session:
                    current = _get_user(session, session_token)
                    if (current.id != owner_id or current.role != 'user' or current.auth_source != 'school'
                            or (not synthetic_school and (school_auth.session_username(session_token) != current.username
                                                          or not school_auth.has_session(session_token)))):
                        raise ApiError(401, "school_session_required")
                    _get_conv(session, current, conversation_id)
            except ApiError:
                raise ApiError(428, "school_session_required") from None

        classroom = ClassroomTurn(safe_question, campus_today(),
                                  pending if classroom_kind == "follow_up" else None, require_same_school)

    classroom_clarification = "\u4f60\u662f\u8981\u67e5\u8be2\u7a7a\u6559\u5ba4\u5417\uff1f\u8bf7\u660e\u786e\u67e5\u8be2\u65e5\u671f\u548c\u8282\u6b21\uff0c\u4ee5\u53ca\u9700\u8981\u7684\u7b5b\u9009\u6761\u4ef6\u3002"
    live_refusal = None
    if dashscope_live is not None:
        from llm.dashscope_live import local_reply
        live_refusal = (classroom_clarification if intent == "classroom_clarify"
                        else local_reply(question, intent, previous_intent))
    if intent == 'test_email' and body.retry_message_id is not None:
        raise ApiError(409, "重新生成不会再次发送测试邮件，请发送一条新的测试指令")
    if intent == 'campus_email' and body.retry_message_id is not None:
        raise ApiError(409, "重新生成不会再次发送校园邮件，请发送一条新的指令")
    task_request = f'{previous_prompt.content}\n生成格式：{question}' if format_reply == 'ppt' else question
    campus_parameter_turn = intent in {"classroom", "classroom_clarify", "schedule"} or classroom is not None
    search_query = None
    if intent == 'knowledge' and follow_up == 'knowledge':
        search_query = chat_skills.update_search_query(
            previous_meta.get('search_query') or previous_prompt.content, question)
    previous_file_id = None
    if intent in chat_skills.DOCUMENT_INTENTS:
        if chat_skills.refers_to_previous_file(question):
            previous_file_id = next((
                ref['file_id'] for item in recent if item.role == 'assistant' for ref in (item.files or [])
                if ref.get('filename', '').lower().endswith(('.docx', '.md'))
            ), None)
        elif follow_up in chat_skills.DOCUMENT_INTENTS and previous_answer:
            suffix = '.docx' if previous_intent == 'word' else '.md'
            previous_file_id = next((ref['file_id'] for ref in previous_answer.files or []
                                     if ref.get('filename', '').lower().endswith(suffix)), None)
    task_message = (db.query(Message).filter(
        Message.conversation_id == conversation_id,
        Message.answer_json['ppt_task_id'].as_string().is_not(None))
        .order_by(Message.id.desc()).first())
    ppt_task_id = (task_message.answer_json or {}).get('ppt_task_id') if task_message else None
    # 仅当会话标题仍是本问句的占位标题时，首答后才让模型改写标题。
    placeholder = titles.placeholder_title(question) or "新对话"

    # 附件先验归属：只把确实属于本会话、本用户的文件交给模型。
    attachments, attachment_refs = [], []
    for file_id in file_ids:
        try:
            row = chat_files.get(db, file_id, user_id=owner_id, conversation_id=conversation_id)
        except chat_files.FileNotAvailable as error:
            raise ApiError(400, str(error))
        attachments.append(row.id)
        attachment_refs.append(chat_files.public(row))

    from database.db import MemoryControl
    persistent_memory = bool(settings.database_url and not desktop_local and not campus_parameter_turn)
    control = db.get(MemoryControl, 1) if persistent_memory else None
    after_id = control.cutoff_message_id if control else 0
    if persistent_memory:
        try:
            from memory.history import covered_id
            # 已进入摘要的消息不再载入，避免每轮全量读取后再过滤。
            after_id = max(after_id, covered_id(owner_id, conversation_id))
        except Exception:
            pass
    history = [] if campus_parameter_turn else context_store.recent_history(
        db, conversation_id, after_id=after_id, before_id=user_message_id)
    if persistent_memory:
        from memory.history import history as prepare_history, _tokens
        from agent.orchestration.tools.catalog import schemas
        from llm.llm_api_config import get_api_config
        from agent.orchestration.model_tasks import SYSTEM_PROMPT
        # Reserve room for trusted instructions, schemas, recalled memory and the response.
        reserve = (_tokens(SYSTEM_PROMPT) + _tokens(json.dumps(schemas(include_server_only=False), ensure_ascii=False))
                   + settings.memory_recall_token_budget + get_api_config().tasks['planning'].max_output_tokens)
        history = prepare_history(history, question, owner_id, conversation_id, reserve_tokens=reserve)
    else:
        history = [{'role': row['role'], 'content': row['content']} for row in history]
    contexts = []

    if user_message_id is None:
        user_message = Message(conversation_id=conversation_id, role="user", content=question,
                               files=attachment_refs or None)
        db.add(user_message)
        if dashscope_live is not None and not recent and conv.title in {"新建会话", "新对话"}:
            conv.title = titles.placeholder_title(question) or conv.title
        conv.updated_at = datetime.utcnow()
        db.flush()
        user_message_id = user_message.id
        db.commit()
    db.close()

    async def generate():
        full = ""            # 模型已产出的全部文本
        emitted = 0          # 已发给前端的长度
        failed = False
        cancelled = False
        agent_calls: list = []
        agent_done = False
        agent_answer = None
        terminal_reply = False
        memory_eligible = False
        result_files: list = []
        current_intent = intent
        current_ppt = None
        campus_result = None
        pending_reply = None

        async def _delta_source():
            nonlocal agent_done, agent_answer, terminal_reply, memory_eligible, current_intent, current_ppt
            nonlocal campus_result, pending_reply
            if desktop_local and settings.regulations_snapshot_path:
                from knowledge.regulations.desktop_turn import answer_regulation_turn, should_check_regulations

                if should_check_regulations(question, current_intent, previous_intent):
                    current_intent = "desktop_regulations"
                    from database.db import SessionLocal
                    with SessionLocal() as session:
                        prompt = session.get(Message, user_message_id)
                        prompt.answer_json = {"intent": current_intent}
                        session.commit()
                    local = await run_sync(lambda: answer_regulation_turn(
                        question, with_attachment=bool(attachment_refs)))
                    agent_done = terminal_reply = True
                    agent_answer = {"status": "answer", "contexts": [], **local}
                    yield ("delta", local["text"])
                    yield ("regulation_cards", {k: v for k, v in local.items() if k != "text"})
                    return
            if dashscope_live is not None:
                # Never call the context-rich Agent workflow or intent/title models in this profile.
                # The existing route still owns auth, leases, SSE and persistent conversation state.
                current_intent = 'desktop_local' if live_refusal else 'live_conversation'
                yield ('skill', {'skill': None})
                from database.db import SessionLocal
                with SessionLocal() as session:
                    prompt = session.get(Message, user_message_id)
                    prompt.answer_json = {'intent': current_intent}
                    session.commit()
                parts = []
                if live_refusal:
                    parts.append(live_refusal)
                    yield ('delta', live_refusal)
                else:
                    async with aclosing(dashscope_live.stream(question)) as reply:
                        async for part in reply:
                            parts.append(part)
                            yield ('delta', part)
                terminal_reply = agent_done = True
                agent_answer = {'status': 'answer', 'text': ''.join(parts), 'contexts': []}
                return
            clarifying_question = ''
            if current_intent is None:
                current_intent, clarifying_question = await run_sync(
                    chat_skills.infer_intent, question, route_history, previous_intent)
            if current_intent == "classroom" and classroom is None and intent != "classroom":
                current_intent = "conversation"  # do not let any model classifier open the local gate.
            if desktop_local and current_intent not in {'conversation', 'classroom', 'classroom_clarify', 'schedule', 'clarify'}:
                text = '本机联调只开放普通对话、空教室和本人课表查询。知识检索、邮件及其他工具未启用。'
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': text, 'contexts': []}
                yield ('delta', text)
                return
            visible_skill = current_intent if current_intent in chat_skills.VISIBLE_SKILLS else None
            yield ('skill', {'skill': visible_skill})
            from database.db import SessionLocal
            with SessionLocal() as session:
                prompt = session.get(Message, user_message_id)
                prompt.answer_json = {key: val for key, val in (prompt.answer_json or {}).items()
                                      if key not in {'intent', 'skill', 'search_query'}}
                prompt.answer_json = {**prompt.answer_json,
                                      'intent': current_intent,
                                      **({'skill': visible_skill} if visible_skill else {}),
                                      **({'search_query': search_query} if search_query else {})}
                session.commit()
            if current_intent == 'classroom_clarify':
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': classroom_clarification, 'contexts': []}
                yield ('delta', classroom_clarification)
                return
            if current_intent == 'test_email':
                from notifications.service import send_test_email

                await run_sync(send_test_email, owner_id)
                text = '测试邮件已提交给 QQ 邮箱，收件地址是你已验证的邮箱。邮件包含校园通知、待办和考试三类示例，请查看收件箱。'
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': text, 'contexts': []}
                yield ('delta', text)
                return
            if current_intent == 'campus_email':
                from notifications.mail import SOURCE_LABELS
                from notifications.service import request_campus_email

                sources = chat_skills.campus_email_sources(question)
                if not sources:
                    text = ('你希望邮件包含哪一类？我可以发送教学平台的最新通知、未完成待办或本学期接下来的考试。'
                            '请重新说清类别，例如「把近期的考试安排发到我的邮箱」。')
                else:
                    result = await run_sync(request_campus_email, owner_id, session_token, sources)
                    text = ('校园邮件已加入发送队列，收件地址是你已验证的邮箱。'
                            '请到「个人中心 → 邮件发送」查看状态。' if result['id']
                            else '本次没有邮件加入发送队列。')
                    available = '、'.join(SOURCE_LABELS[source] for source, status in result['sources'].items()
                                         if status == 'ok')
                    if available and not result['id']:
                        text += f'没有找到可发送的{available}。'
                    for status, message in (('needs_login', '请重新登录后再试'),
                                            ('failed', '请稍后重试')):
                        names = '、'.join(SOURCE_LABELS[source] for source, value in result['sources'].items()
                                         if value == status)
                        if names:
                            text += f'{names}暂未同步，{message}。'
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': text, 'contexts': []}
                yield ('delta', text)
                return
            if current_intent == 'clarify':
                if not clarifying_question:
                    _, clarifying_question = await run_sync(
                        chat_skills.infer_intent, question, route_history, previous_intent)
                clarifying_question = clarifying_question or '你希望我在聊天里直接给出内容，还是生成文件？'
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': clarifying_question, 'contexts': []}
                yield ('delta', clarifying_question)
                return
            if current_intent == 'ppt':
                from presentations.execution import background, workflow
                from presentations.rendering import delivery
                state = None
                if ppt_task_id:
                    try:
                        state = await run_sync(delivery.owned_state, ppt_task_id, owner_id)
                    except ApiError as error:
                        if error.status_code != 404:
                            raise
                if state is None:
                    state = await run_sync(workflow.create_chat, task_request, owner_id, conversation_id)
                if state.get('conversation_id') != conversation_id:
                    raise ApiError(404, 'PPT 任务不属于当前会话')
                task_id = state['task_id']
                with SessionLocal() as session:
                    prompt = session.get(Message, user_message_id)
                    prompt.answer_json = {'intent': 'ppt', 'skill': 'ppt', 'ppt_task_id': task_id}
                    session.commit()
                if body.retry_message_id is None or state.get('pending_chat_message') == task_request:
                    state = background.start(workflow.message, task_id, owner_id, state['revision'],
                                             task_request, state.get('selected_slide_id'))
                current_ppt = task_id
                yield ('ppt', {'ppt_task': {'task_id': task_id, 'stage': state['stage'],
                                            'renderer': state['renderer']}})
                text = '已在当前会话打开 PPT。可以在右侧查看制作进度和预览。'
                if background.running(task_id):
                    text = '已提交 PPT 制作。可以在右侧查看进度，并确认大纲或预览页面。'
                agent_done = terminal_reply = True
                agent_answer = {'status': 'answer', 'text': text, 'contexts': []}
                yield ('delta', text)
                return
            selected_campus = current_intent in {'classroom', 'schedule'} or campus_parameter_turn
            # The embedded route validated its real/fixture school session before creating the turn.
            authorized_school = False
            if selected_campus and school_account and session_token:
                if desktop_local:
                    authorized_school = True
                else:
                    from security.school_auth import has_session
                    authorized_school = await run_sync(has_session, session_token)
            async for ev, payload in agent_graph.run_stream(
                    history, question, conversation_id=conversation_id,
                    owner_id=owner_id, user_message_id=user_message_id, attachments=tuple(attachments),
                    attachment_refs=tuple(attachment_refs), session_token=session_token, intent=current_intent,
                    search_query=search_query, previous_file_id=previous_file_id,
                    classroom=classroom, school_authorized=authorized_school,
                    memory_enabled=persistent_memory and not selected_campus):
                if ev == "delta":
                    yield ("delta", payload)
                elif ev == 'replace':
                    yield ('replace', payload)
                elif ev == 'file':
                    # 表格结果：独立事件，不是答案正文，也不能触发"完成"。
                    result_files.append(payload.get("file") or {})
                    yield ('file', payload)
                elif ev == 'campus_action':
                    # 校园服务任务：只表示"该打开学校页面了"，不代表已查到结果。
                    yield ('campus_action', payload)
                elif ev == 'campus_result':
                    campus_result = payload['campus_result']
                    yield ('campus_result', payload)
                else:
                    agent_done = True
                    agent_answer = payload.get("answer")
                    pending_reply = payload.get("classroom_pending")
                    terminal_reply = bool(payload.get('terminal'))
                    memory_eligible = bool(payload.get('memory_eligible'))
                    contexts.extend(agent_answer["contexts"] if agent_answer else payload["contexts"])
                    agent_calls.extend(payload["calls"])
                    logger.info("[chat] agent calls=%s ctx=%d",
                                [call.get('name') for call in payload['calls']], len(payload["contexts"]))


        try:
            yield f"data: {json.dumps({'user_message_id': user_message_id})}\n\n"
            async for kind, val in _delta_source():
                if kind == 'replace':
                    full = val
                    emitted = len(full)
                    yield f"data: {json.dumps({'replace': full}, ensure_ascii=False)}\n\n"
                    continue
                if kind in ('ppt', 'skill', 'file', 'campus_action', 'campus_result', 'regulation_cards'):
                    yield f"data: {json.dumps(val, ensure_ascii=False)}\n\n"
                    continue
                delta = val
                full += delta
                cut = len(full)
                if cut > emitted:
                    yield f"data: {json.dumps({'content': full[emitted:cut]}, ensure_ascii=False)}\n\n"
                    emitted = cut
        except (asyncio.CancelledError, GeneratorExit):
            failed = cancelled = True
            raise
        except (StateCorrupt, TaskCorrupt):
            failed = True
            yield f"data: {json.dumps({'ppt_error': {'stage': 'resume', 'error': 'state_corrupt', 'recoverable': True}}, ensure_ascii=False)}\n\n"
        except ApiError as exc:
            failed = True
            yield f"data: {json.dumps({'error': exc.message}, ensure_ascii=False)}\n\n"
        except (context_builder.ContextBudgetError, cost_budget.BudgetExceeded) as exc:
            failed = True
            yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"
        except (TimeoutError, asyncio.TimeoutError):
            failed = True
            yield f"data: {json.dumps({'error': RETRIEVAL_REPLIES['error']}, ensure_ascii=False)}\n\n"
        except SourceUnavailable:
            failed = True
            yield f"data: {json.dumps({'error': RETRIEVAL_REPLIES['error']}, ensure_ascii=False)}\n\n"
        except Exception:
            failed = True
            yield f"data: {json.dumps({'error': '模型服务不可用，请稍后重试'}, ensure_ascii=False)}\n\n"
        finally:
            if agent_answer is not None and agent_done and not failed:
                finalized = agent_answer["text"]
            else:
                finalized = full
            if agent_calls and not cancelled:
                yield f"data: {json.dumps({'calls': agent_calls}, ensure_ascii=False)}\n\n"
            if finalized and not failed:
                delivery = {"replace": finalized}
                if agent_answer is not None:
                    delivery["answer"] = agent_answer
                yield f"data: {json.dumps(delivery, ensure_ascii=False)}\n\n"
            if finalized and not failed and agent_done:
                check_cancelled()
                from database.db import SessionLocal
                s = SessionLocal()
                try:
                    if replacement_id is None:
                        saved = Message(conversation_id=conversation_id, role="assistant")
                        s.add(saved)
                    else:
                        saved = s.get(Message, replacement_id)
                        if saved is None:
                            raise ApiError(409, "原回答已不存在，请重新打开会话")
                    saved.content = finalized
                    saved.answer_json = ({**(agent_answer or {}),
                                          **({'skill': current_intent} if current_intent in chat_skills.VISIBLE_SKILLS else {}),
                                          **({'ppt_task_id': current_ppt} if current_ppt else {}),
                                          **({'campus_result': campus_result} if campus_result else {})}
                                         if agent_answer else None)
                    saved.retrieved_docs = prepare_references(contexts, finalized, s)
                    saved.files = result_files or None
                    s.flush()
                    c = s.query(Conversation).filter(Conversation.id == conversation_id).first()
                    if c:
                        c.updated_at = datetime.utcnow()
                    check_cancelled()
                    if replacement_id is None and persistent_memory and not any(
                            call.get('name') == 'forget_memories' and call.get('status') == 'success'
                            for call in agent_calls):
                        from memory.user_memory import enqueue
                        enqueue(s, user_id=owner_id, conversation_id=conversation_id,
                                user_message_id=user_message_id, assistant_message_id=saved.id,
                                completed=memory_eligible)
                    saved_event = {'message_id': saved.id, 'retrieved_docs': saved.retrieved_docs}
                    s.commit()
                    if pending_reply is not None and classroom is not None:
                        remember_pending(session_token, owner_id, conversation_id, saved_event["message_id"], pending_reply)
                finally:
                    s.close()
                yield f"data: {json.dumps(saved_event, ensure_ascii=False)}\n\n"
            new_title = await _auto_title(conversation_id, question, placeholder,
                                          enabled=dashscope_live is None and replacement_id is None and bool(finalized)
                                          and not failed and agent_done and not terminal_reply)
            if new_title:
                yield f"data: {json.dumps({'title': new_title}, ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"

    async def controlled_generate():
        try:
            async with aclosing(bounded_stream(generate(), settings.agent_request_timeout_seconds)) as stream:
                async for event in stream:
                    yield event
        except (TimeoutError, asyncio.TimeoutError):
            yield f"data: {json.dumps({'error': RETRIEVAL_REPLIES['error']}, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        finally:
            lease.close()

    return StreamingResponse(
        controlled_generate(),
        media_type="text/event-stream",
        background=BackgroundTask(lease.close),
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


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
         **{key: m.answer_json[key] for key in ('skill', 'ppt_task_id', 'campus_result', 'regulation_cards', 'regulations_status')
            if m.answer_json and key in m.answer_json
            and (key != 'skill' or m.answer_json[key] in chat_skills.VISIBLE_SKILLS)},
         "retrieved_docs": m.retrieved_docs,
         "answer": ({key: value for key, value in m.answer_json.items() if key != '_classroom_task_id'}
                    if m.answer_json else m.answer_json),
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
