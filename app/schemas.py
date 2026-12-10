"""对外响应模型。字段与工单要求的列表字段一一对应。"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class JobItemOut(BaseModel):
    job_id: str = Field(description="任务 ID，用于取消接口")
    function_code: str = Field(description="辅助生成功能编码")
    title: str = Field(description="输入快照中的活动标题或会议标题")
    status: str = Field(description="queued / running / drafted / failed / cancelled")
    draft_id: str | None = Field(default=None, description="已入队草稿 ID")
    draft_status: str | None = Field(default=None, description="复核队列返回的草稿状态")
    created_at: str = Field(description="创建时间，UTC ISO 8601")
    duration_ms: int | None = Field(default=None, description="生成耗时（毫秒）")
    error_message: str | None = Field(default=None, description="中文错误提示或取消说明")


class JobListOut(BaseModel):
    items: list[JobItemOut]
    page: int
    page_size: int
    total: int
    has_next: bool
    scope: str = Field(description="本次查询实际使用的数据范围")
    role: str
    role_label: str


class JobCancelOut(BaseModel):
    job_id: str
    status: str
    cancelled_at: str
    message: str


class ErrorOut(BaseModel):
    code: str
    message: str
    details: dict[str, Any] | None = None


class HealthOut(BaseModel):
    status: str

