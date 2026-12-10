"""运营辅助生成任务模型。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Index, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DRAFTED = "drafted"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

JOB_STATUSES = (
    STATUS_QUEUED,
    STATUS_RUNNING,
    STATUS_DRAFTED,
    STATUS_FAILED,
    STATUS_CANCELLED,
)
CANCELLABLE_STATUSES = (STATUS_QUEUED, STATUS_RUNNING)

STATUS_LABELS = {
    STATUS_QUEUED: "排队中",
    STATUS_RUNNING: "生成中",
    STATUS_DRAFTED: "已入队草稿",
    STATUS_FAILED: "生成失败",
    STATUS_CANCELLED: "已取消",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class OpsJob(Base):
    """一次运营辅助生成任务（方案 / 文案 / 会后总结）。

    input_snapshot 保存创建时的输入快照：活动类任务写 activity_title，
    会后总结写 meeting_title，列表的 title 直接从这里取，不再二次查询来源表。
    """

    __tablename__ = "ops_jobs"
    __table_args__ = (
        CheckConstraint(
            "status in ('queued', 'running', 'drafted', 'failed', 'cancelled')",
            name="ck_ops_jobs_status",
        ),
        Index("ix_ops_jobs_site_created", "site_id", "created_at"),
        Index("ix_ops_jobs_site_user_created", "site_id", "created_by", "created_at"),
        Index("ix_ops_jobs_site_status", "site_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    site_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    function_code: Mapped[str] = mapped_column(String(64), nullable=False)
    input_snapshot: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default=STATUS_QUEUED)
    draft_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    gateway_calls: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

