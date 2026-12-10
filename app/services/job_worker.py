"""可驱动的生成 worker：每次调用模型网关前都重新读取取消标记。"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone

from sqlalchemy import func, update
from sqlalchemy.orm import Session, sessionmaker

from ..models.ops_job import (
    STATUS_CANCELLED,
    STATUS_DRAFTED,
    STATUS_QUEUED,
    STATUS_RUNNING,
    OpsJob,
    utcnow,
)


class GenerationGatewayStub:
    """S5-GW 模型网关接口桩：记录调用次数，供 AC3 断言。"""

    name = "model_gateway"

    def __init__(self) -> None:
        self.calls = 0
        self.call_log: list[dict] = []

    def generate(self, job_id: uuid.UUID, step: int, prompt: str) -> str:
        self.calls += 1
        self.call_log.append({"job_id": str(job_id), "step": step})
        return "生成片段-" + str(step)

    def reset(self) -> None:
        self.calls = 0
        self.call_log = []


class JobWorker:
    """一步一次网关调用。取消标记在每次调用之前检查，取消后本步直接返回 False。"""

    def __init__(
        self,
        session_factory: sessionmaker[Session],
        gateway: GenerationGatewayStub,
        *,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self.session_factory = session_factory
        self.gateway = gateway
        self.clock = clock

    def _load(self, job_id: uuid.UUID) -> OpsJob | None:
        with self.session_factory() as session:
            return session.get(OpsJob, job_id)

    def is_cancel_requested(self, job_id: uuid.UUID) -> bool:
        job = self._load(job_id)
        if job is None:
            return True
        return job.status == STATUS_CANCELLED or job.cancel_requested_at is not None

    def _claim_step(self, job_id: uuid.UUID) -> int | None:
        """原子认领一步：取消与认领在行级互斥，谁能提交谁赢。

        一条 UPDATE ... RETURNING 同时完成三件事：确认任务仍可执行、把状态转为
        running、把 gateway_calls 加一。条件不满足时返回 0 行，调用方据此跳过网关。
        """
        now = self.clock()
        statement = (
            update(OpsJob)
            .where(
                OpsJob.id == job_id,
                OpsJob.deleted_at.is_(None),
                OpsJob.status.in_((STATUS_QUEUED, STATUS_RUNNING)),
                OpsJob.cancel_requested_at.is_(None),
            )
            .values(
                status=STATUS_RUNNING,
                gateway_calls=OpsJob.gateway_calls + 1,
                started_at=func.coalesce(OpsJob.started_at, now),
                updated_at=now,
            )
            .returning(OpsJob.gateway_calls)
        )
        with self.session_factory() as session:
            row = session.execute(statement).first()
            session.commit()
        return None if row is None else int(row[0])

    def step(self, job_id: uuid.UUID, prompt: str = "会员空间运营辅助生成") -> bool:
        """先原子认领一步再调用网关；认领失败（已取消/已结束）则不发起任何调用。"""
        step_index = self._claim_step(job_id)
        if step_index is None:
            return False

        segment = self.gateway.generate(job_id, step_index, prompt)

        with self.session_factory() as session:
            row = session.get(OpsJob, job_id)
            if row is None:
                return False
            row.updated_at = self.clock()
            session.commit()
        return segment is not None

    def run(self, job_id: uuid.UUID, steps: int) -> int:
        completed = 0
        for _ in range(steps):
            if not self.step(job_id):
                break
            completed += 1
        return completed

    def complete(
        self,
        job_id: uuid.UUID,
        draft_id: uuid.UUID,
        *,
        duration_ms: int = 4200,
    ) -> bool:
        """生成结束后进入 drafted；已取消的任务不会被改写。"""
        with self.session_factory() as session:
            job = session.get(OpsJob, job_id)
            if job is None or job.status == STATUS_CANCELLED:
                return False
            now = self.clock()
            job.status = STATUS_DRAFTED
            job.draft_id = draft_id
            job.duration_ms = duration_ms
            job.finished_at = now
            job.updated_at = now
            session.commit()
        return True

