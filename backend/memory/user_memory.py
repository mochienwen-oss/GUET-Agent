"""User-scoped memory and durable background extraction."""
import json
import logging
import re
import uuid
from datetime import datetime, timedelta

from sqlalchemy.engine import make_url
from core.config import settings
from memory import policy as memory_policy
from agent.runtime import run_store

logger = logging.getLogger(__name__)


def _uri():
    url = make_url(settings.database_url)
    if url.get_backend_name() != 'postgresql':
        raise RuntimeError('长期记忆需要 PostgreSQL')
    return url.set(drivername='postgresql').render_as_string(hide_password=False)


def _namespace(user_id):
    return ('users', str(int(user_id)), 'memory_v2')


def _index():
    from langchain_core.embeddings import Embeddings

    class LocalEmbeddings(Embeddings):
        def embed_documents(self, texts):
            from knowledge.retrieval.index_ops.indexing import _get_encoder
            return _get_encoder().encode(texts, normalize_embeddings=True).tolist()

        def embed_query(self, text):
            return self.embed_documents([text])[0]

    return {'dims': 1024, 'embed': LocalEmbeddings(), 'fields': ['text']}


def setup():
    from langgraph.store.postgres import PostgresStore
    with PostgresStore.from_conn_string(_uri(), index=_index()) as store:
        store.setup()
    migrate_legacy()


def migrate_legacy():
    """给没有 status 的旧条目补 `legacy` 标记，不改文本、不重建索引。"""
    import psycopg
    try:
        with psycopg.connect(_uri(), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE store SET value = value || '{\"status\":\"legacy\",\"legacy\":true}'::jsonb "
                    "WHERE prefix LIKE 'users.%.memory_v2' AND NOT (value ? 'status')")
                return cur.rowcount or 0
    except Exception as error:  # pragma: no cover - 依赖真实数据库
        logger.warning('memory_legacy_migration_failed kind=%s', type(error).__name__)
        return 0


def _items(store, user_id):
    result, offset = [], 0
    while True:
        page = store.search(_namespace(user_id), limit=100, offset=offset)
        result.extend(page)
        if len(page) < 100:
            return result
        offset += len(page)


def list_memories(*, runtime_context, offset=0, limit=50):
    from langgraph.store.postgres import PostgresStore
    limit = max(1, min(100, int(limit or 50)))
    with PostgresStore.from_conn_string(_uri()) as store:
        items = store.search(_namespace(runtime_context.user_id), limit=limit + 1, offset=max(0, offset))
    records = []
    for item in items[:limit]:
        value = item.value or {}
        records.append({
            'id': item.key,
            'text': value.get('text', ''),
            'kind': value.get('kind') or 'reference',
            'status': value.get('status') or 'active',
            'valid_until': value.get('valid_until'),
            'source_message_ids': list(value.get('source_message_ids') or []),
            'observed_at': value.get('observed_at'),
            'updated_at': value.get('updated_at') or value.get('created_at'),
        })
    return {'status': 'success', 'memories': records,
            'has_more': len(items) > limit, 'next_offset': max(0, offset) + limit}


def forget_memories(*, runtime_context, ids=None, all_memories=False):
    import psycopg
    from langgraph.store.postgres import PostgresStore
    user_id = runtime_context.user_id
    if not all_memories and not ids:
        return {'status': 'error', 'error': {'code': 'missing_ids', 'detail': '请先确定需要删除的记忆'}}
    with psycopg.connect(_uri(), autocommit=False) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute('INSERT INTO memory_owners(user_id, revision, epoch, maintenance_due) VALUES (%s,0,0,%s) ON CONFLICT(user_id) DO NOTHING', (user_id, datetime.utcnow() + timedelta(days=30)))
                cur.execute('SELECT epoch FROM memory_owners WHERE user_id=%s FOR UPDATE', (user_id,))
                cur.fetchone()
                store = PostgresStore(conn)
                namespace = _namespace(user_id)
                keys = [item.key for item in _items(store, user_id)] if all_memories else list(dict.fromkeys(ids))
                existing = [key for key in keys if store.get(namespace, key)]
                if not all_memories and len(existing) != len(keys):
                    return {'status': 'error', 'error': {'code': 'not_found', 'detail': '部分记忆不存在，请重新查看'}}
                cur.execute('UPDATE memory_owners SET epoch=epoch+1, revision=revision+1 WHERE user_id=%s', (user_id,))
                cur.execute("UPDATE memory_jobs SET status='cancelled', updated_at=%s WHERE user_id=%s AND status IN ('pending','processing','failed')", (datetime.utcnow(), user_id))
                cur.execute('DELETE FROM memory_conversation_progress WHERE user_id=%s', (user_id,))
                for key in existing:
                    store.delete(namespace, key)
    return {'status': 'success', 'deleted': len(existing),
            'detail': '已删除长期记忆，原始聊天和会话摘要仍可能包含这些内容。'}


def _relevant(store, user_id, query):
    namespace = _namespace(user_id)
    if not query or not store.search(namespace, limit=1):
        return []
    return store.search(namespace, query=query, limit=settings.memory_recall_limit)


def read(user_id, query=''):
    from langgraph.store.postgres import PostgresStore
    from memory.history import _tokens
    with PostgresStore.from_conn_string(_uri(), index=_index()) as store:
        items = _relevant(store, user_id, query)
    today = datetime.utcnow().date().isoformat()
    lines, used = [], 0
    for item in items:
        value = item.value or {}
        text = str(value.get('text') or '').strip()
        status = str(value.get('status') or 'active')
        # 冲突条目在用户确认前不作为事实注入；过期条目不再注入。
        if status in {'disputed', 'expired', 'deleted'}:
            continue
        valid_until = str(value.get('valid_until') or '')
        if valid_until and valid_until < today:
            continue
        size = _tokens(text)
        if text and used + size <= settings.memory_recall_token_budget:
            lines.append('- ' + text)
            used += size
    return '\n'.join(lines)


def enqueue(db, *, user_id, conversation_id, user_message_id, assistant_message_id, completed=True):
    """Buffer complete turns, creating one extraction job for each full batch."""
    from database.db import MemoryControl, MemoryConversationProgress, MemoryJob, MemoryOwner
    from sqlalchemy.dialects.postgresql import insert
    db.execute(insert(MemoryOwner).values(user_id=user_id, epoch=0, revision=0,
                                         maintenance_due=datetime.utcnow() + timedelta(days=30))
               .on_conflict_do_nothing(index_elements=['user_id']))
    owner = db.query(MemoryOwner).filter_by(user_id=user_id).with_for_update().one()
    control = db.get(MemoryControl, 1)
    if control is None:
        raise RuntimeError('新记忆系统尚未初始化')
    db.execute(insert(MemoryConversationProgress).values(
        conversation_id=conversation_id, user_id=user_id, epoch=owner.epoch,
        generation=control.generation, pending_message_ids=[], processed_assistant_id=0
    ).on_conflict_do_nothing(index_elements=['conversation_id']))
    progress = db.query(MemoryConversationProgress).filter_by(
        conversation_id=conversation_id, user_id=user_id).with_for_update().one()
    if progress.epoch != owner.epoch or progress.generation != control.generation:
        progress.epoch, progress.generation = owner.epoch, control.generation
        progress.pending_message_ids, progress.processed_assistant_id = [], 0
    pairs = list(progress.pending_message_ids or [])
    pairs.append([int(user_message_id), int(assistant_message_id), bool(completed)])
    interval = max(1, int(settings.memory_extract_interval))
    completed_count = sum(1 for pair in pairs if len(pair) < 3 or pair[2])
    if completed_count < interval:
        progress.pending_message_ids = pairs
        return
    progress.pending_message_ids = []
    # Failed batches remain available and are retried before later batches.
    db.query(MemoryJob).filter_by(user_id=user_id, conversation_id=conversation_id,
                                  status='failed', epoch=owner.epoch,
                                  generation=control.generation).update(
        {MemoryJob.status: 'pending', MemoryJob.attempts: 0, MemoryJob.next_attempt_at: None},
        synchronize_session=False)
    db.add(MemoryJob(user_id=user_id, conversation_id=conversation_id,
                     user_message_id=user_message_id, assistant_message_id=assistant_message_id,
                     batch_message_ids=pairs, epoch=owner.epoch, generation=control.generation))


_TOOL = [{'type': 'function', 'function': {
    'name': 'update_memories',
    'description': '根据用户自己的陈述增删改跨会话记忆；无需要时不调用。不得保存密码、验证码、令牌等认证信息。',
    'parameters': {'type': 'object', 'properties': {
        'changes': {'type': 'array', 'items': {'type': 'object', 'properties': {
            'action': {'type': 'string', 'enum': ['add', 'update', 'delete']},
            'id': {'type': 'string', 'description': '修改或删除时填写现有记忆 ID'},
            'text': {'type': 'string', 'description': '新增或修改后的记忆'},
            'kind': {'type': 'string', 'enum': ['profile', 'preference', 'ongoing_goal', 'reference'],
                     'description': '记忆类型；不确定时用 reference'},
            'valid_until': {'type': 'string',
                            'description': '可选，YYYY-MM-DD；仅当信息本身有明确失效日期时填写（如本学期课表），否则留空'},
            'source_message_ids': {'type': 'array', 'items': {'type': 'integer'},
                                   'description': '该条记忆依据的用户消息 ID，取自本批对话的“消息ID”；每条变更必须各自给出'},
        }, 'required': ['action']}}}, 'required': ['changes']}}}]


def _claim():
    from sqlalchemy import or_, exists, and_
    from sqlalchemy.orm import aliased
    from database.db import SessionLocal, MemoryJob
    now = datetime.utcnow()
    with SessionLocal() as db:
        earlier = aliased(MemoryJob)
        row = (db.query(MemoryJob).filter(
            or_(and_(MemoryJob.status == 'pending', or_(MemoryJob.next_attempt_at.is_(None), MemoryJob.next_attempt_at <= now)),
                and_(MemoryJob.status == 'processing', MemoryJob.lease_until < now)),
            ~exists().where(and_(earlier.user_id == MemoryJob.user_id, earlier.id < MemoryJob.id,
                                 or_(earlier.status.in_(['pending', 'processing']),
                                     and_(earlier.status == 'failed',
                                          earlier.conversation_id == MemoryJob.conversation_id)))))
            .order_by(MemoryJob.id).with_for_update(skip_locked=True).first())
        if not row:
            db.commit()
            return None
        row.status = 'processing'
        row.attempts += 1
        row.lease_token = uuid.uuid4().hex
        row.lease_until = now + timedelta(seconds=settings.memory_job_lease_seconds)
        result = (row.id, row.lease_token)
        db.commit()
        return result


_SENSITIVE = re.compile(r"密码|验证码|密钥|令牌|口令|(?i:\bpassword\b|\bpasswd\b|\bapi[_-]?key\b|\baccess[_-]?token\b|\bcookie\b|\bauthorization\b|sk-[a-z0-9_-]{10,})")

_SENSITIVE_RETRY = re.compile(r'重试|再试|错误|不正确|有误|(?i:try again|incorrect|invalid)')


def _memory_safe(text):
    """Exclude messages that appear to contain authentication data."""
    text = str(text or '')
    return '[包含可能的认证信息，已排除]' if _SENSITIVE.search(text) else text


def _process(job_id, token):
    from database.db import SessionLocal, MemoryControl, MemoryJob, Message, Conversation
    from langgraph.store.postgres import PostgresStore
    from agent.runtime.model_calls import complete_sync
    from llm.llm_api_config import get_api_config
    from memory.history import _tokens
    with SessionLocal() as db:
        job = db.get(MemoryJob, job_id)
        if not job or job.lease_token != token:
            return
        user_id = job.user_id
        cursor = int(job.batch_cursor or 0)
        control = db.get(MemoryControl, 1)
        owned = db.query(Conversation.id).filter_by(id=job.conversation_id, user_id=user_id).first()
        if not control or not owned:
            raise ValueError('记忆任务的会话或清理边界无效')
        pairs = job.batch_message_ids or [[job.user_message_id, job.assistant_message_id]]
        ids = [int(i) for pair in pairs for i in pair[:2]]
        rows = db.query(Message).filter(Message.conversation_id == job.conversation_id,
            Message.id.in_(ids), Message.id > control.cutoff_message_id).all()
        by_id = {row.id: row for row in rows}
        previous = (db.query(Message).filter(
            Message.conversation_id == job.conversation_id,
            Message.id > control.cutoff_message_id, Message.id < min(ids))
            .order_by(Message.id.desc()).yield_per(32))
        prior, used = [], 0
        for row in previous:
            size = _tokens(row.content)
            if used + size > 4096:
                break
            prior.append(row)
            used += size
        context, previous_sensitive, hide_reply = [], False, False
        for row in reversed(prior):
            if row.role == 'user':
                marked = bool(_SENSITIVE.search(row.content or ''))
                hide_reply = marked or previous_sensitive
                context.append({'role': row.role, 'content':
                                '[包含可能的认证信息，已排除]' if hide_reply else _memory_safe(row.content)})
                previous_sensitive = marked
            else:
                assistant_marked = bool(_SENSITIVE.search(row.content or ''))
                context.append({'role': row.role, 'content':
                                '[与认证信息相关的回复，已排除]' if hide_reply else _memory_safe(row.content)})
                previous_sensitive = (previous_sensitive or assistant_marked or
                                      (hide_reply and bool(_SENSITIVE_RETRY.search(row.content or ''))))
        turns, turn_sources = [], []
        for pair in pairs:
            user_row, assistant_row = by_id.get(int(pair[0])), by_id.get(int(pair[1]))
            if not user_row or not assistant_row or user_row.role != 'user' or assistant_row.role != 'assistant':
                raise ValueError('记忆批次包含缺失或不完整的对话')
            marked = bool(_SENSITIVE.search(user_row.content or ''))
            user_text = _memory_safe(user_row.content)
            assistant_text = _memory_safe(assistant_row.content)
            if marked or previous_sensitive:
                user_text = '[包含可能的认证信息，已排除]'
                assistant_text = '[与认证信息相关的回复，已排除]'
            previous_sensitive = (marked or bool(_SENSITIVE.search(assistant_row.content or '')) or
                                  (previous_sensitive and bool(_SENSITIVE_RETRY.search(assistant_row.content or ''))))
            # Segments are deterministic so the persisted cursor remains valid after retry.
            size = 2048
            count = max(1, (len(user_text) + size - 1) // size,
                        (len(assistant_text) + size - 1) // size)
            for pos in range(count):
                start, end = pos * size, (pos + 1) * size
                turn = {'消息ID': int(user_row.id), '用户': user_text[start:end],
                        '助手': assistant_text[start:end]}
                if count > 1:
                    turn['片段'] = '%s/%s' % (pos + 1, count)
                    turn['用户片段前后文'] = user_text[max(0, start - 256):start] + user_text[end:end + 256]
                turns.append(turn)
                turn_sources.append(int(user_row.id))
    if cursor >= len(turns):
        raise ValueError('记忆批次进度无效')
    # Limit retrieval input independently of the total batch size.
    query = '\n'.join(turn['用户'] for turn in turns[cursor:cursor + 20])[:2048]
    with PostgresStore.from_conn_string(_uri(), index=_index()) as store:
        relevant = _relevant(store, user_id, query)
        existing, used = [], 0
        for item in relevant:
            text = str(item.value.get('text', '')).strip()
            size = _tokens(text)
            if text and not _SENSITIVE.search(text) and used + size <= settings.memory_recall_token_budget:
                existing.append({'id': item.key, 'text': text})
                used += size
    instruction = {'role': 'system', 'content': '仅依据本批对话中用户本人明确表达，判断值得跨会话保留的信息；助手回答、片段前后文和此前上下文只用于理解指代，不得据此单独推断用户事实。关注稳定偏好、明确反馈、持续任务及有用资料引用；不值得保留时不调用工具。合并或更新相关已有记忆，遵循用户纠正和遗忘要求。不得保存密码、验证码、密钥、Cookie或会话令牌。'}
    from agent.runtime.context_builder import planning_budget
    api = get_api_config()
    budget = planning_budget(api.deepseek) - api.tasks['planning'].max_output_tokens
    selected = []
    for turn in turns[cursor:cursor + 20]:
        candidate = selected + [turn]
        payload = {'现有记忆': existing, '此前上下文': context, '本批完整对话': candidate}
        msgs = [instruction, {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}]
        if _tokens(json.dumps({'messages': msgs, 'tools': _TOOL}, ensure_ascii=False)) > budget:
            break
        selected = candidate
    if not selected:
        raise ValueError('记忆提取上下文超过模型预算')
    payload = {'现有记忆': existing, '此前上下文': context, '本批完整对话': selected}
    result = run_store.call_in_run(
        task='planning', purpose='memory_extract', user_id=user_id,
        conversation_id=job.conversation_id,
        fn=lambda: complete_sync([instruction,
            {'role': 'user', 'content': json.dumps(payload, ensure_ascii=False)}],
            task='planning', tools=_TOOL, purpose='memory_extract'))
    allowed = {item['id'] for item in existing}
    changes = []
    for call in result.get('calls') or []:
        if call.get('name') == 'update_memories':
            changes.extend(call.get('arguments', {}).get('changes') or [])
    changes = [change for change in changes if isinstance(change, dict) and
               (change.get('action') == 'add' or change.get('id') in allowed)]
    next_cursor = cursor + len(selected)
    _apply(job_id, token, changes, next_cursor=next_cursor, finished=next_cursor == len(turns),
           source_ids=list(dict.fromkeys(turn_sources[cursor:next_cursor])))


def _apply(job_id, token, changes, *, next_cursor, finished, source_ids):
    import psycopg
    from langgraph.store.postgres import PostgresStore
    now = datetime.utcnow()
    with psycopg.connect(_uri(), autocommit=False) as conn:
        with conn.transaction():
            with conn.cursor() as cur:
                cur.execute('SELECT user_id, epoch, generation, user_message_id, conversation_id, assistant_message_id, batch_message_ids FROM memory_jobs WHERE id=%s AND status=%s AND lease_token=%s', (job_id, 'processing', token))
                job = cur.fetchone()
                if not job:
                    return
                user_id, epoch, generation, source_message_id, conversation_id, assistant_message_id, batch_ids = job
                cur.execute('SELECT epoch FROM memory_owners WHERE user_id=%s FOR UPDATE', (user_id,))
                owner = cur.fetchone()
                cur.execute('SELECT id FROM memory_jobs WHERE id=%s AND status=%s AND lease_token=%s FOR UPDATE', (job_id, 'processing', token))
                if not cur.fetchone():
                    return
                cur.execute('SELECT generation FROM memory_control WHERE id=1')
                control = cur.fetchone()
                if not owner or owner[0] != epoch or not control or control[0] != generation:
                    cur.execute("UPDATE memory_jobs SET status='cancelled', updated_at=%s WHERE id=%s", (now, job_id))
                    return
                store = PostgresStore(conn, index=_index())
                namespace = _namespace(user_id)
                changed = False
                accepted, rejected = memory_policy.validate_memory_patch(
                    changes, allowed_sources={int(item) for item in source_ids})
                if rejected:
                    logger.info('memory_patch_rejected count=%d reasons=%s', len(rejected),
                                ','.join(sorted({item.reason for item in rejected})))
                existing = [(item.key, item.value) for item in _items(store, user_id)]
                for patch in accepted:
                    if patch.action == 'add':
                        duplicate = memory_policy.same_text(existing, patch.text, patch.kind)
                        if duplicate:
                            # 同一事实不重复存储；来源合并，便于审计与遗忘。
                            old = store.get(namespace, duplicate).value
                            merged = sorted(set(old.get('source_message_ids') or ())
                                            | set(patch.source_message_ids))
                            store.put(namespace, duplicate, {
                                **old, 'source_message_ids': merged,
                                'merged_at': now.isoformat()})
                            changed = True
                            continue
                        conflict = memory_policy.conflict_of(patch.text, patch.kind, existing)
                        status = 'active'
                        if conflict:
                            # 同一类型的同一句话只差数字/年份：保留原文，双方标 disputed。
                            old = store.get(namespace, conflict).value
                            store.put(namespace, conflict, {
                                **old, 'status': 'disputed', 'disputed_at': now.isoformat(),
                                'valid_until': old.get('valid_until')})
                            status = 'disputed'
                        key = uuid.uuid4().hex
                        entry = {'text': patch.text, 'kind': patch.kind,
                                 'source_message_ids': list(patch.source_message_ids),
                                 'status': status, 'observed_at': now.isoformat(),
                                 'created_at': now.isoformat()}
                        if patch.valid_until:
                            entry['valid_until'] = patch.valid_until
                        store.put(namespace, key, entry)
                        existing.append((key, entry))
                        changed = True
                    elif patch.id and (existing_item := store.get(namespace, patch.id)):
                        if patch.action == 'delete':
                            store.delete(namespace, patch.id)
                            changed = True
                        else:
                            old = existing_item.value
                            # 用户明确纠正即视为权威：旧值保留为 previous_text，不静默丢弃。
                            entry = {
                                **old, 'text': patch.text, 'kind': patch.kind,
                                'source_message_ids': list(patch.source_message_ids),
                                'status': 'active', 'observed_at': now.isoformat(),
                                'updated_at': now.isoformat(),
                                'previous_text': old.get('text')}
                            if patch.valid_until:
                                entry['valid_until'] = patch.valid_until
                            else:
                                entry.pop('valid_until', None)
                            store.put(namespace, patch.id, entry)
                            changed = True
                cur.execute("UPDATE memory_jobs SET status=%s, batch_cursor=%s, attempts=0, next_attempt_at=NULL, lease_token=NULL, lease_until=NULL, updated_at=%s WHERE id=%s", ('done' if finished else 'pending', next_cursor, now, job_id))
                if batch_ids and finished:
                    cur.execute('UPDATE memory_conversation_progress SET processed_assistant_id=GREATEST(processed_assistant_id, %s) WHERE user_id=%s AND conversation_id=%s AND epoch=%s AND generation=%s', (assistant_message_id, user_id, conversation_id, epoch, generation))
                if changed:
                    cur.execute('UPDATE memory_owners SET revision=revision+1 WHERE user_id=%s', (user_id,))


def work_once():
    from database.db import SessionLocal, MemoryJob
    from agent.runtime import cost_budget
    claimed = _claim()
    if not claimed:
        return False
    job_id, token = claimed
    try:
        _process(job_id, token)
    except cost_budget.BudgetExceeded:
        # 预算耗尽不是任务失败：保留批次，延后重试，不消耗重试次数。
        logger.info('memory_job_deferred_budget job=%s', job_id)
        with SessionLocal() as db:
            job = db.query(MemoryJob).filter_by(id=job_id, lease_token=token).with_for_update().first()
            if job:
                job.status = 'pending'
                job.attempts = max(0, job.attempts - 1)
                job.next_attempt_at = datetime.utcnow() + timedelta(minutes=30)
                job.error_code = 'budget_exceeded'
                job.lease_token = None
                job.lease_until = None
                db.commit()
    except Exception as error:
        logger.warning('memory_job_failed job=%s kind=%s', job_id, type(error).__name__)
        with SessionLocal() as db:
            job = db.query(MemoryJob).filter_by(id=job_id, lease_token=token).with_for_update().first()
            if job:
                job.status = 'failed' if job.attempts >= settings.memory_job_max_attempts else 'pending'
                job.next_attempt_at = datetime.utcnow() + timedelta(seconds=min(300, 2 ** job.attempts * 5))
                job.error_code = type(error).__name__[:64]
                job.lease_token = None
                job.lease_until = None
                db.commit()
    return True


def _deterministic_cleanup(store, namespace, rows, now):
    """Dream 第一步：只做可判定的处理——过期删除、完全相同条目合并来源。"""
    expired = merged = 0
    seen, kept = {}, []
    for key, raw in rows:
        value = dict(raw or {})
        text = str(value.get('text') or '').strip()
        valid_until = str(value.get('valid_until') or '')
        if valid_until and valid_until < now.date().isoformat():
            store.delete(namespace, key)
            expired += 1
            continue
        if not text:
            continue
        signature = (str(value.get('kind') or ''), memory_policy.normalize_text(text))
        if signature in seen:
            kept_key, previous = seen[signature]
            sources = sorted(set(previous.get('source_message_ids') or ())
                             | set(value.get('source_message_ids') or ()))
            updated = {**previous, 'source_message_ids': sources,
                       'merged_at': now.isoformat()}
            store.put(namespace, kept_key, updated)
            seen[signature] = (kept_key, updated)
            store.delete(namespace, key)
            merged += 1
        else:
            seen[signature] = (key, value)
            kept.append((key, value))
    return kept, {'expired': expired, 'merged': merged}


def maintain_once():
    """Dream：确定性合并完全相同的记忆并清理过期记忆。"""
    import psycopg
    from langgraph.store.postgres import PostgresStore
    now, token = datetime.utcnow(), uuid.uuid4().hex
    with psycopg.connect(_uri()) as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT user_id, epoch, revision, COALESCE(maintenance_cursor, '') "
                "FROM memory_owners WHERE maintenance_due <= %s "
                "AND (maintenance_lease_until IS NULL OR maintenance_lease_until < %s) "
                "ORDER BY maintenance_due LIMIT 1 FOR UPDATE SKIP LOCKED", (now, now))
            owner = cur.fetchone()
            if not owner:
                return False
            user_id, epoch, revision, cursor = owner
            cur.execute('UPDATE memory_owners SET maintenance_lease=%s, maintenance_lease_until=%s WHERE user_id=%s',
                        (token, now + timedelta(seconds=settings.memory_job_lease_seconds), user_id))
        conn.commit()

    def release(due):
        with psycopg.connect(_uri(), autocommit=True) as conn:
            with conn.cursor() as cur:
                cur.execute('UPDATE memory_owners SET maintenance_due=%s, maintenance_lease=NULL, '
                            'maintenance_lease_until=NULL WHERE user_id=%s AND maintenance_lease=%s',
                            (due, user_id, token))

    try:
        with psycopg.connect(_uri()) as conn:
            with conn.cursor() as cur:
                cur.execute('SELECT key, value FROM store WHERE prefix=%s AND key>%s ORDER BY key LIMIT 500',
                            ('.'.join(_namespace(user_id)), cursor))
                rows = cur.fetchall()
        with psycopg.connect(_uri(), autocommit=False) as conn:
            with conn.transaction():
                with conn.cursor() as cur:
                    cur.execute('SELECT epoch, revision, maintenance_lease FROM memory_owners WHERE user_id=%s FOR UPDATE', (user_id,))
                    current = cur.fetchone()
                    if not current or current[2] != token:
                        return True
                    if current[:2] != (epoch, revision):
                        cur.execute('UPDATE memory_owners SET maintenance_due=%s, maintenance_lease=NULL, maintenance_lease_until=NULL WHERE user_id=%s',
                                    (datetime.utcnow() + timedelta(minutes=1), user_id))
                        return True
                    store = PostgresStore(conn, index=_index())
                    _, stats = _deterministic_cleanup(store, _namespace(user_id), rows, now)
                    changed = bool(stats['expired'] or stats['merged'])
                    next_cursor = rows[-1][0] if len(rows) >= 500 else None
                    due = now + timedelta(days=30) if not (rows and len(rows) >= 500) else now + timedelta(days=1)
                    cur.execute('UPDATE memory_owners SET revision=revision+%s, maintenance_cursor=%s, maintenance_due=%s, maintenance_lease=NULL, maintenance_lease_until=NULL WHERE user_id=%s',
                                (int(changed), next_cursor, due, user_id))
        if changed:
            logger.info('memory_dream_deterministic user=%s expired=%d merged=%d',
                        user_id, stats['expired'], stats['merged'])
    except Exception as error:
        logger.warning('memory_maintenance_failed user=%s kind=%s detail=%s',
                       user_id, type(error).__name__, str(error)[:200])
        release(datetime.utcnow() + timedelta(days=1))
    return True

