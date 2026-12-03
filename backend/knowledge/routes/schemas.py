from typing import Optional

from pydantic import BaseModel, Field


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
