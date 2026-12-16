"""Input schema for school-regulation retrieval."""
from pydantic import BaseModel, Field, field_validator


_MAX_KEYWORDS = 12
_MAX_KEYWORD_CHARS = 32


class SearchRegulationsArgs(BaseModel):
    query: str = Field(
        description="用于语义检索的非空问题。保留用户给出的专业、年级、课程代码等限定；校验时去掉首尾空白。",
        json_schema_extra={"minLength": 1},
    )
    keywords: list[str] = Field(
        default_factory=list,
        description=(
            "用于关键词检索（BM25）的词组，可省略或传 null（按空列表处理）。"
            "逐项去掉首尾空白、忽略空项并保序去重；"
            f"清洗后最多 {_MAX_KEYWORDS} 个不同词，每词最多 {_MAX_KEYWORD_CHARS} 个字符。"
        ),
    )

    @field_validator("query")
    @classmethod
    def reject_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("不能为空")
        return value

    @field_validator("keywords", mode="before", json_schema_input_type=list[str] | None)
    @classmethod
    def normalize_keywords(cls, value):
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("必须是字符串数组")
        out = []
        seen = set()
        for item in value:
            if not isinstance(item, str):
                raise ValueError("每个关键词必须是字符串")
            item = item.strip()
            if not item or item in seen:
                continue
            if len(item) > _MAX_KEYWORD_CHARS:
                raise ValueError("单个关键词不能超过 32 个字符")
            seen.add(item)
            out.append(item)
        if len(out) > _MAX_KEYWORDS:
            raise ValueError(f"关键词不能超过 {_MAX_KEYWORDS} 个")
        return out


# ★ v7 冻结快照：只用于复现旧四工具训练列。运行时从阶段 6 起使用下方 PARAMETERS。
TRAINING_PARAMETERS = {
    "type": "object",
    "properties": {
        "query": {"type": "string", "description": "检索用的问句或关键词"},
    },
    "required": ["query"],
}


# The exported runtime schema and ToolSpec use the same validation model.
PARAMETERS = SearchRegulationsArgs.model_json_schema()
