from typing import Literal, Optional

from pydantic import BaseModel, Field


class ChatBody(BaseModel):
    message: str
    conversation_id: Optional[int] = None
    skill: Literal["ppt", "classroom"] | None = None
    retry_message_id: int | None = Field(default=None, gt=0)
    # 本轮附带的会话文件（上传的表格），由后端再次校验归属后才交给模型。
    attachments: list[str] = Field(default_factory=list, max_length=5)


class ConversationCreate(BaseModel):
    title: Optional[str] = None


class ConversationRename(BaseModel):
    title: str
