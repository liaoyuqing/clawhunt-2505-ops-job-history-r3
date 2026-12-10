"""测试辅助：固定身份、种子数据与数据库读取。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select

from app.models.ops_job import (
    STATUS_CANCELLED,
    STATUS_DRAFTED,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_RUNNING,
    OpsJob,
)
from app.stubs.iam import (
    ORG_ALPHA,
    ORG_BETA,
    ROLE_EMPLOYEE,
    ROLE_OPS_SUPERVISOR,
    SITE_ALPHA,
    SITE_BETA,
    IamStub,
    Principal,
)

FIXED_NOW = datetime(2026, 12, 10, 2, 0, 0, tzinfo=timezone.utc)

OWN_DRAFT_ID = uuid.UUID("d0000000-0000-4000-8000-000000000101")
COLLEAGUE_DRAFT_ID = uuid.UUID("d0000000-0000-4000-8000-000000000102")

STAFF = Principal(
    user_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"),
    org_id=ORG_ALPHA,
    site_id=SITE_ALPHA,
    role=ROLE_EMPLOYEE,
    display_name="演示员工甲",
)
COLLEAGUE = Principal(
    user_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa3"),
    org_id=ORG_ALPHA,
    site_id=SITE_ALPHA,
    role=ROLE_EMPLOYEE,
    display_name="演示员工乙",
)
SUPERVISOR = Principal(
    user_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2"),
    org_id=ORG_ALPHA,
    site_id=SITE_ALPHA,
    role=ROLE_OPS_SUPERVISOR,
    display_name="演示主管甲",
)
STAFF_BETA = Principal(
    user_id=uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2"),
    org_id=ORG_BETA,
    site_id=SITE_BETA,
    role=ROLE_EMPLOYEE,
    display_name="演示员工丙",
)
SUPERVISOR_BETA = Principal(
    user_id=uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1"),
    org_id=ORG_BETA,
    site_id=SITE_BETA,
    role=ROLE_OPS_SUPERVISOR,
    display_name="演示主管乙",
)

TOKENS = {
    STAFF.user_id: "staff-alpha-token",
    COLLEAGUE.user_id: "staff-alpha-2-token",
    SUPERVISOR.user_id: "supervisor-alpha-token",
    STAFF_BETA.user_id: "staff-beta-token",
    SUPERVISOR_BETA.user_id: "supervisor-beta-token",
}


def build_test_iam() -> IamStub:
    return IamStub(
        {TOKENS[item.user_id]: item for item in (
            STAFF, COLLEAGUE, SUPERVISOR, STAFF_BETA, SUPERVISOR_BETA
        )},
        demo_enabled=True,
    )


def auth_header(principal: Principal) -> dict[str, str]:
    return {"X-Stub-Token": TOKENS[principal.user_id]}


class FakeClock:
    """可控时钟：固定起点，可推进。"""

    def __init__(self, now: datetime = FIXED_NOW) -> None:
        self._now = now

    def __call__(self) -> datetime:
        return self._now

    def advance(self, **kwargs: float) -> datetime:
        self._now = self._now + timedelta(**kwargs)
        return self._now


def make_job(
    *,
    user: Principal,
    function_code: str = "activity_plan",
    status: str = STATUS_QUEUED,
    title: str | None = None,
    snapshot: dict | None = None,
    draft_id: uuid.UUID | None = None,
    duration_ms: int | None = None,
    error_message: str | None = None,
    gateway_calls: int = 0,
    created_at: datetime = FIXED_NOW,
    deleted: bool = False,
    site_id: uuid.UUID | None = None,
) -> OpsJob:
    payload = dict(snapshot or {})
    if title is not None and not payload:
        key = "meeting_title" if function_code == "meeting_summary" else "activity_title"
        payload[key] = title
    return OpsJob(
        org_id=user.org_id,
        site_id=site_id or user.site_id,
        function_code=function_code,
        input_snapshot=payload,
        status=status,
        draft_id=draft_id,
        duration_ms=duration_ms,
        gateway_calls=gateway_calls,
        error_message=error_message,
        created_by=user.user_id,
        created_at=created_at,
        updated_at=created_at,
        deleted_at=created_at if deleted else None,
    )


@dataclass
class World:
    own_queued_id: uuid.UUID
    own_running_id: uuid.UUID
    own_drafted_id: uuid.UUID
    own_failed_id: uuid.UUID
    own_deleted_id: uuid.UUID
    colleague_queued_id: uuid.UUID
    colleague_drafted_id: uuid.UUID
    supervisor_job_id: uuid.UUID
    beta_job_id: uuid.UUID


def seed_world(session_factory: Any) -> World:
    own_queued = make_job(
        user=STAFF,
        title="秋季会员资源对接会方案",
        created_at=FIXED_NOW - timedelta(hours=1),
    )
    own_running = make_job(
        user=STAFF,
        function_code="copywriting",
        status=STATUS_RUNNING,
        title="会员权益介绍文案",
        created_at=FIXED_NOW - timedelta(hours=2),
    )
    own_drafted = make_job(
        user=STAFF,
        status=STATUS_DRAFTED,
        title="年度会员答谢活动方案",
        draft_id=OWN_DRAFT_ID,
        duration_ms=4200,
        created_at=FIXED_NOW - timedelta(hours=3),
    )
    own_failed = make_job(
        user=STAFF,
        function_code="meeting_summary",
        status=STATUS_FAILED,
        title="十月产业资源对接会",
        error_message="模型网关调用超时，请稍后重试",
        created_at=FIXED_NOW - timedelta(hours=4),
    )
    own_deleted = make_job(
        user=STAFF,
        title="已删除的历史任务",
        deleted=True,
        created_at=FIXED_NOW - timedelta(hours=5),
    )
    colleague_queued = make_job(
        user=COLLEAGUE,
        title="同事的会员活动方案",
        created_at=FIXED_NOW - timedelta(hours=6),
    )
    colleague_drafted = make_job(
        user=COLLEAGUE,
        status=STATUS_DRAFTED,
        title="同事的会后总结",
        function_code="meeting_summary",
        draft_id=COLLEAGUE_DRAFT_ID,
        duration_ms=5100,
        created_at=FIXED_NOW - timedelta(hours=7),
    )
    supervisor_job = make_job(
        user=SUPERVISOR,
        title="运营主管的活动排期方案",
        created_at=FIXED_NOW - timedelta(hours=8),
    )
    beta_job = make_job(
        user=STAFF_BETA,
        title="另一站点的会员方案",
        created_at=FIXED_NOW - timedelta(hours=9),
    )
    with session_factory() as session:
        session.add_all([
            own_queued,
            own_running,
            own_drafted,
            own_failed,
            own_deleted,
            colleague_queued,
            colleague_drafted,
            supervisor_job,
            beta_job,
        ])
        session.commit()
    return World(
        own_queued_id=own_queued.id,
        own_running_id=own_running.id,
        own_drafted_id=own_drafted.id,
        own_failed_id=own_failed.id,
        own_deleted_id=own_deleted.id,
        colleague_queued_id=colleague_queued.id,
        colleague_drafted_id=colleague_drafted.id,
        supervisor_job_id=supervisor_job.id,
        beta_job_id=beta_job.id,
    )


def seed_jobs(session_factory: Any, jobs: list[OpsJob]) -> list[uuid.UUID]:
    with session_factory() as session:
        session.add_all(jobs)
        session.commit()
    return [job.id for job in jobs]


def load_job(session_factory: Any, job_id: uuid.UUID) -> OpsJob | None:
    with session_factory() as session:
        return session.get(OpsJob, job_id)


def count_jobs(
    session_factory: Any,
    *,
    site_id: uuid.UUID | None = None,
    exclude_user_id: uuid.UUID | None = None,
) -> int:
    statement = select(func.count()).select_from(OpsJob).where(
        OpsJob.deleted_at.is_(None)
    )
    if site_id is not None:
        statement = statement.where(OpsJob.site_id == site_id)
    if exclude_user_id is not None:
        statement = statement.where(OpsJob.created_by != exclude_user_id)
    with session_factory() as session:
        return int(session.scalar(statement) or 0)


def item_titles(response_json: dict) -> list[str]:
    return [item["title"] for item in response_json["items"]]


__all__ = [
    "COLLEAGUE",
    "COLLEAGUE_DRAFT_ID",
    "FakeClock",
    "FIXED_NOW",
    "OWN_DRAFT_ID",
    "STAFF",
    "STAFF_BETA",
    "SUPERVISOR",
    "SUPERVISOR_BETA",
    "TOKENS",
    "World",
    "auth_header",
    "build_test_iam",
    "count_jobs",
    "item_titles",
    "load_job",
    "make_job",
    "seed_jobs",
    "seed_world",
]

