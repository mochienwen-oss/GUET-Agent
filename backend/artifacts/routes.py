# -*- coding: utf-8 -*-
"""会话文件上传、下载和回答导出。

权限原则：所有入口都先按 `user.id` 校验会话或文件归属，命中不了就 404，
不透露"存在但不属于你"这种信息。
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import FileResponse, Response
from sqlalchemy.orm import Session

from core.errors import ApiError
from conversations.access import owned_conversation
from database.db import Conversation, Message, User, get_db
from artifacts import chat_export, chat_files
from security.auth import require_auth
from security.uploads import read_limited, validate_office_archive

router = APIRouter()


def _owned_message(db: Session, conversation: Conversation, message_id: int) -> Message:
    row = (db.query(Message)
           .filter(Message.id == message_id, Message.conversation_id == conversation.id)
           .first())
    if not row:
        raise ApiError(404, "消息不存在")
    return row


@router.post("/conversations/{conversation_id}/files")
async def upload_file(conversation_id: int, file: UploadFile = File(...),
                      user: User = Depends(require_auth), db: Session = Depends(get_db)):
    owned_conversation(db, user, conversation_id)
    data = await read_limited(file, chat_files.MAX_UPLOAD_BYTES)
    validate_office_archive(file.filename or '', data)
    try:
        row = chat_files.save_bytes(db, user_id=user.id, conversation_id=conversation_id,
                                    filename=file.filename or "上传文件", data=data)
    except chat_files.UnsupportedSheet as error:
        raise ApiError(400, str(error))
    return {"file": chat_files.public(row)}


@router.get("/files/{file_id}/download")
def download_file(file_id: str, user: User = Depends(require_auth),
                  db: Session = Depends(get_db)):
    try:
        row = chat_files.get(db, file_id, user_id=user.id)
    except chat_files.FileNotAvailable as error:
        raise ApiError(404, str(error))
    suffix = row.filename.lower().rsplit('.', 1)[-1]
    media = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
             "csv": "text/csv", "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
             "md": "text/markdown; charset=utf-8"}
    return FileResponse(row.path, filename=row.filename, media_type=media.get(suffix, "application/octet-stream"))


@router.get("/conversations/{conversation_id}/messages/{message_id}/export")
def export_message(conversation_id: int, message_id: int, format: str = "docx",
                   user: User = Depends(require_auth), db: Session = Depends(get_db)):
    if format not in {"docx", "md"}:
        raise ApiError(400, "只支持 docx 或 md")
    conversation = owned_conversation(db, user, conversation_id)
    message = _owned_message(db, conversation, message_id)
    if message.role != "assistant" or not (message.content or "").strip():
        raise ApiError(400, "这条消息还没有可导出的回答")

    if format == "md":
        payload = chat_export.markdown_bytes(message.content)
        media = "text/markdown; charset=utf-8"
    else:
        try:
            payload = chat_export.docx_bytes(message.content, title=conversation.title,
                                             sources=_cited_sources(message))
        except Exception as error:  # 转换失败只影响本次导出，原消息不动
            raise ApiError(500, "导出失败：%s" % str(error)[:120])
        media = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    filename = chat_export.filename_for(message.id, format, conversation.title)
    return Response(content=payload, media_type=media, headers={
        "Content-Disposition": "attachment; filename*=UTF-8''%s" % _quote(filename)})


def _quote(name: str) -> str:
    from urllib.parse import quote
    return quote(name, safe="")


def _cited_sources(message: Message) -> list[dict]:
    """只取该条消息里真实被引用的来源，不补造。"""
    from conversations.source_references import cited_ids
    answer = message.answer_json if isinstance(message.answer_json, dict) else {}
    contexts = answer.get("contexts") or []
    cited = cited_ids(message.content or "")
    if not cited:
        return []
    picked = []
    for item in contexts:
        if str(item.get("citation_id") or "") not in cited:
            continue
        picked.append({"title": item.get("title") or item.get("source"),
                       "url": item.get("url") or ""})
    return picked
