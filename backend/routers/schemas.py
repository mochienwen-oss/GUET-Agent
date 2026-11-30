# schemas.py —— Pydantic 请求/响应模型
from typing import Literal, Optional

from pydantic import BaseModel, Field


# ---- auth ----
class LoginBody(BaseModel):
    username: str
    password: str


class ProfileBody(BaseModel):
    name: str = Field(min_length=1, max_length=64)


class SchoolChallengeBody(BaseModel):
    username: str = Field(min_length=1, max_length=64)


class SchoolLoginBody(LoginBody):
    challenge_id: str = Field(min_length=1, max_length=100)
    captcha: str = Field(default='', max_length=40)
    reauth_code: str = Field(default='', max_length=40)


class SchoolReauthCodeBody(SchoolChallengeBody):
    challenge_id: str = Field(min_length=1, max_length=100)


# ---- chat ----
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


# ---- admin ----
class DocumentCreate(BaseModel):
    title: str
    source_filename: str = Field(default='', max_length=500)
    source_type: Optional[str] = "txt"
    category: Optional[str] = ""
    content: str
    # 解析接口返回的服务器资产标识（原始 PDF 已由服务器保存）；不透明字符串，
    # 不是文件路径。入库成功后绑定到最终文档版本（规格 4.B）。
    asset_id: Optional[str] = None
    # ★ 解析期页级问题（阶段一问题 2）：前端透传 parse 返回的状态摘要
    #   {failed_pages, empty_pages, layout_degraded}，随最终版本保存 ——
    #   保存后查询仍可表达，不是上传时的一次性提示。
    parse_issues: Optional[dict] = None


class DocumentUpdate(BaseModel):
    category: str


class SourceMetadataBody(BaseModel):
    published_year: Optional[int] = Field(default=None, ge=1000, le=9999)
    audience: str = Field(default='', max_length=300)
    coverage: str = Field(default='', max_length=400)
    basis: str = Field(default='', max_length=500)


class CategoryRename(BaseModel):
    """分类文件夹重命名：把 old_name 分类下的所有文档改到 new_name。"""
    old_name: str
    new_name: str


class RetrievalTest(BaseModel):
    # 检索参数冻结为标定常量（retrieve_frozen 单一入口），调试台只传查询。
    query: str
