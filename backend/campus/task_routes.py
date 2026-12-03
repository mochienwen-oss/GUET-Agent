"""Campus service task endpoints."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from campus import tasks as campus_tasks
from conversations.access import owned_conversation
from conversations.models import Message
from core.errors import ApiError
from database.db import get_db
from security.auth import require_auth
from security.models import User

router = APIRouter()


@router.get("/campus/tasks/{task_id}")
def campus_task(task_id: str, user: User = Depends(require_auth)):
    try:
        record = campus_tasks.load(task_id, user_id=user.id)
    except campus_tasks.TaskNotAvailable as error:
        raise ApiError(404, str(error))
    return {"task": campus_tasks.public(record)}


@router.get('/conversations/{conversation_id}/campus-task')
def conversation_campus_task(conversation_id: int, user: User = Depends(require_auth),
                             db: Session = Depends(get_db)):
    owned_conversation(db, user, conversation_id)
    record = campus_tasks.latest(user_id=user.id, conversation_id=conversation_id)
    return {'task': campus_tasks.public(record) if record else None}


@router.post('/campus/tasks/{task_id}/decision')
def campus_decision(task_id: str, body: dict, user: User = Depends(require_auth)):
    try:
        record = campus_tasks.load(task_id, user_id=user.id)
    except campus_tasks.TaskNotAvailable as error:
        raise ApiError(404, str(error))
    snapshot, history = body.get('snapshot'), body.get('history', [])
    if not isinstance(snapshot, dict) or not isinstance(history, list):
        raise ApiError(400, '页面观察数据无效')
    from campus.decision import decide
    try:
        return {'decision': decide(record, snapshot, history)}
    except Exception:
        raise ApiError(503, '模型暂时无法处理学校页面，请稍后继续')


@router.post("/campus/tasks/{task_id}/status")
def campus_task_status(task_id: str, body: dict, user: User = Depends(require_auth)):
    try:
        record = campus_tasks.update_status(task_id, user_id=user.id,
                                            status=str(body.get("status") or ""),
                                            detail=str(body.get("detail") or ""))
    except campus_tasks.TaskNotAvailable as error:
        raise ApiError(404, str(error))
    except ValueError as error:
        raise ApiError(400, str(error))
    return {"task": campus_tasks.public(record)}


@router.post("/campus/tasks/{task_id}/result")
def campus_task_result(task_id: str, body: dict, user: User = Depends(require_auth),
                       db: Session = Depends(get_db)):
    date = str(body.get("date") or "")
    units = body.get("units")
    summary = body.get("summary")
    query = body.get("query") or {}
    if not isinstance(units, list) or not isinstance(summary, dict) or not isinstance(query, dict):
        raise ApiError(400, "查询结果数据无效")
    try:
        # 只有「同一天 + 相同结果」才视为重复回传（客户端并发重入
        # 会重复 POST）；接着问新条件（日期变了）要插入新的结果消息。
        old = campus_tasks.load(task_id, user_id=user.id)
        if query and query != old.get('query'):
            raise ApiError(409, '查询条件已更新，请重新查询')
        old_result = old.get("result") or {}
        duplicate = (old_result.get("date") == date
                     and old_result.get("summary") == summary
                     and old_result.get("query", {}) == query)
        record = campus_tasks.save_result(task_id, user_id=user.id,
                                          date=date, units=units, summary=summary, query=query)
    except campus_tasks.TaskNotAvailable as error:
        raise ApiError(404, str(error))
    except ValueError as error:
        raise ApiError(409, str(error))
    if not duplicate:
        # 把查询结果作为一条 assistant 消息写入对话流，前端按时间顺序展示、刷新后仍在。
        conversation_id = int(record["conversation_id"])
        owned_conversation(db, user, conversation_id)
        total = int((summary or {}).get("total", 0))
        content = "已查到 %d 间空闲教室（%s）" % (total, date)
        db.add(Message(conversation_id=conversation_id, role="assistant",
                       content=content,
                       answer_json={"kind": "campus_result", "date": date,
                                    "units": [str(u) for u in units],
                                    "query": query, "summary": summary}))
        db.commit()
    return {"task": campus_tasks.public(record)}
