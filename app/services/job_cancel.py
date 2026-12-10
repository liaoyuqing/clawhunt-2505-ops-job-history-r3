"""取消运营辅助生成任务：只允许 queued / running 的本人任务。"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models.ops_job import (
    CANCELLABLE_STATUSES,
    STATUS_CANCELLED,
    STATUS_LABELS,
    OpsJob,
    utcnow,
)
from ..stubs.iam import Principal


def _label(status: str) -> str:
    return STATUS_LABELS.get(status, status)


def cancel_job(
    session: Session,
    principal: Principal,
    job_id: uuid.UUID,
    *,
    clock: Callable[[], datetime] = utcnow,
) -> OpsJob:
    """置为 cancelled；已入队的草稿不受影响（本函数不触碰 draft_id）。"""
    job = session.get(OpsJob, job_id)
    if job is None or job.deleted_at is not None:
        raise ApiError(404, "JOB_NOT_FOUND", "任务不存在或已删除")
    if job.site_id != principal.site_id:
        raise ApiError(403, "CROSS_SITE_FORBIDDEN", "无权操作其他站点的任务")
    if job.created_by != principal.user_id:
        raise ApiError(403, "NOT_JOB_OWNER", "只能取消本人创建的任务")
    if job.status not in CANCELLABLE_STATUSES:
        raise ApiError(
            409,
            "JOB_NOT_CANCELLABLE",
            "任务当前状态为" + _label(job.status) + "，只有排队中或生成中的任务可以取消",
            details={"status": job.status},
        )
    now = clock()
    job.status = STATUS_CANCELLED
    job.cancel_requested_at = now
    job.error_code = "JOB_CANCELLED"
    job.error_message = "任务已取消，后台不会再调用模型网关"
    job.updated_at = now
    session.commit()
    session.refresh(job)
    return job

