"""可驱动的生成 worker：每次调用模型网关前都重新读取取消标记。"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import datetime, timezone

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

    def step(self, job_id: uuid.UUID, prompt: str = "会员空间运营辅助生成") -> bool:
        """推进一次生成。返回 True 表示本次确实调用了网关。"""
        with self.session_factory() as session:
            job = session.get(OpsJob, job_id)
            if job is None or job.deleted_at is not None:
                return False
            if job.status not in (STATUS_QUEUED, STATUS_RUNNING):
                return False
            if job.cancel_requested_at is not None:
                return False
            if job.status == STATUS_QUEUED:
                job.status = STATUS_RUNNING
                job.started_at = self.clock()
                session.commit()

        # 取消标记在网关调用之前再读一次（新会话，能看到接口已提交的取消）
        with self.session_factory() as session:
            fresh = session.get(OpsJob, job_id)
            if fresh is None:
                return False
            if fresh.status == STATUS_CANCELLED or fresh.cancel_requested_at is not None:
                return False
            step_index = int(fresh.gateway_calls) + 1

        segment = self.gateway.generate(job_id, step_index, prompt)

        with self.session_factory() as session:
            row = session.get(OpsJob, job_id)
            if row is None:
                return False
            row.gateway_calls = int(row.gateway_calls) + 1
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

