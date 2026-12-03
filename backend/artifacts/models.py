from datetime import datetime

from sqlalchemy import Column, DateTime, ForeignKey, Integer, String

from database.base import Base


class ChatFile(Base):
    """会话内文件：用户上传的表格，或工具生成的表格结果。

    只存元数据；实体文件落在 `data/chat_files/<conversation_id>/` 下，
    所有读取/下载都必须经 `artifacts.chat_files` 校验归属，禁止拿路径直接当下载地址。
    """

    __tablename__ = "chat_files"

    id = Column(String(32), primary_key=True)
    # 删除会话时让数据库连带删除文件记录：否则外键会挡住会话删除（实测踩过）。
    conversation_id = Column(Integer, ForeignKey("conversations.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    user_id = Column(Integer, nullable=False, index=True)
    role = Column(String(16), nullable=False)  # upload / result
    filename = Column(String(255), nullable=False)
    path = Column(String(512), nullable=False)
    size = Column(Integer, nullable=False, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)
