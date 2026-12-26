# -*- coding: utf-8 -*-
"""表格工具的参数模型。"""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationInfo, field_validator


_REQUIRED_BY_OPERATION = {
    "group_stats": {
        "group_by": ({"minItems": 1}, "至少一列分组"),
        "values": ({"minItems": 1}, "要统计的数值列"),
    },
    "weighted": {"weights": ({"minProperties": 1}, "列名与权重")},
    "duplicates": {"id_column": ({"type": "string", "minLength": 1}, "用于查重的列")},
}


def _operation_conditions():
    return [
        {
            "if": {"required": ["operation"], "properties": {"operation": {"const": operation}}},
            "then": {
                "required": list(fields),
                "properties": {name: rule[0] for name, rule in fields.items()},
            },
        }
        for operation, fields in _REQUIRED_BY_OPERATION.items()
    ]


_SHEET_DESCRIPTION = "Excel 工作表的完整名称；省略或传 null 时使用第一张表。CSV 无需指定。"


class DescribeArgs(BaseModel):
    file_id: str = Field(description="会话内文件的标识，不得根据文件名猜测")
    sheet: str | None = Field(default=None, description=_SHEET_DESCRIPTION)


class ComputeArgs(BaseModel):
    model_config = ConfigDict(json_schema_extra={"allOf": _operation_conditions()})

    file_id: str = Field(description="要处理的会话内文件标识")
    operation: Literal["group_stats", "weighted", "missing", "duplicates"] = Field(
        description="group_stats 需 group_by 和 values；weighted 需 weights；"
                    "duplicates 需 id_column；missing 无需额外参数。",
    )
    sheet: str | None = Field(default=None, description=_SHEET_DESCRIPTION)
    group_by: list[str] = Field(default_factory=list, validate_default=True,
                                description="分组用的列名；group_stats 至少填一列。")
    values: list[str] = Field(default_factory=list, validate_default=True,
                              description="要统计的数值列名；group_stats 至少填一列。")
    weights: dict[str, float] = Field(default_factory=dict, validate_default=True,
                                      description="weighted 必填：{列名: 权重}，权重之和需为 1（容差 1e-6）。")
    id_column: str | None = Field(default=None, validate_default=True,
                                  description="duplicates 必填：用于查重的列名，例如学号。")

    @field_validator("group_by", "values", "weights", "id_column")
    @classmethod
    def require_operation_field(cls, value, info: ValidationInfo):
        operation = info.data.get("operation")
        requirement = _REQUIRED_BY_OPERATION.get(operation, {}).get(info.field_name)
        if requirement is not None and not value:
            raise ValueError(f"{operation} 需要 {info.field_name}（{requirement[1]}）")
        return value


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Describe(Strict):
    sheet: str | None = Field(default=None, max_length=64, description=_SHEET_DESCRIPTION)


class Compute(ComputeArgs):
    model_config = ConfigDict(extra='forbid', strict=True, allow_inf_nan=False)
    file_id: str = Field(default='', pattern=r'^(?:[0-9a-f]{32})?$')
    sheet: str | None = Field(default=None, max_length=64, description=_SHEET_DESCRIPTION)
    group_by: list[str] = Field(default_factory=list, max_length=8, validate_default=True,
        description=ComputeArgs.model_fields['group_by'].description)
    values: list[str] = Field(default_factory=list, max_length=16, validate_default=True,
        description=ComputeArgs.model_fields['values'].description)
    weights: dict[str,float] = Field(default_factory=dict, max_length=16, validate_default=True,
        description=ComputeArgs.model_fields['weights'].description)

    @field_validator('weights')
    @classmethod
    def unit_weight_total(cls, value, info: ValidationInfo):
        if info.data.get('operation') == 'weighted' and abs(sum(value.values()) - 1.0) > 1e-6:
            raise ValueError('加权计算的权重之和需为 1（容差 1e-6）')
        return value


class TableDescribe(Describe):
    file_id: str = Field(pattern=r'^[0-9a-f]{32}$', description='当前会话已上传附件的文件标识，不使用文件名或本机路径。')


class TableCompute(Compute):
    file_id: str = Field(pattern=r'^[0-9a-f]{32}$', description='当前会话已上传附件的文件标识，不使用文件名或本机路径。')
