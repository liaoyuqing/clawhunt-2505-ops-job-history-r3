"""AC3：取消 running 任务后 worker 不再发起后续网关调用。"""
from __future__ import annotations

import uuid

from app.models.ops_job import (
    STATUS_CANCELLED,
    STATUS_DRAFTED,
    STATUS_QUEUED,
    STATUS_RUNNING,
)
from app.services.job_worker import GenerationGatewayStub, JobWorker

from tests.support import FIXED_NOW, STAFF, auth_header, load_job, make_job, seed_jobs


def _new_job(session_factory, *, status: str = STATUS_RUNNING) -> uuid.UUID:
    job = make_job(
        user=STAFF,
        status=status,
        title="会员活动长文生成任务",
        created_at=FIXED_NOW,
    )
    seed_jobs(session_factory, [job])
    return job.id


def test_cancel_running_job_stops_further_gateway_calls(
    client,
    worker: JobWorker,
    gateway: GenerationGatewayStub,
    session_factory,
) -> None:
    job_id = _new_job(session_factory)
    gateway.reset()

    # 前两次推进真实调用网关
    assert worker.step(job_id) is True
    assert worker.step(job_id) is True
    assert gateway.calls == 2
    assert load_job(session_factory, job_id).gateway_calls == 2

    response = client.post(
        "/api/ops/jobs/" + str(job_id) + "/cancel",
        headers=auth_header(STAFF),
    )
    assert response.status_code == 200
    assert response.json()["status"] == STATUS_CANCELLED

    cancelled = load_job(session_factory, job_id)
    assert cancelled.status == STATUS_CANCELLED
    assert cancelled.cancel_requested_at is not None
    calls_at_cancel = gateway.calls

    # AC3 硬断言：取消后继续驱动 worker，网关调用次数不再增长
    for _ in range(4):
        assert worker.step(job_id) is False
    assert gateway.calls == calls_at_cancel == 2
    assert load_job(session_factory, job_id).gateway_calls == 2

    # 也不允许把已取消任务补写成已入队草稿
    assert worker.complete(job_id, uuid.uuid4()) is False
    assert load_job(session_factory, job_id).status == STATUS_CANCELLED


def test_without_cancel_gateway_calls_keep_growing(
    worker: JobWorker, gateway: GenerationGatewayStub, session_factory
) -> None:
    job_id = _new_job(session_factory)
    gateway.reset()

    for expected in range(1, 6):
        assert worker.step(job_id) is True
        assert gateway.calls == expected

    # 对照：不取消时调用次数继续增长，说明上一条断言不是常量
    assert gateway.calls == 5
    assert gateway.calls > 2
    job = load_job(session_factory, job_id)
    assert job.status == STATUS_RUNNING
    assert job.gateway_calls == 5


def test_cancel_before_first_call_prevents_any_gateway_call(
    client, worker: JobWorker, gateway: GenerationGatewayStub, session_factory
) -> None:
    job_id = _new_job(session_factory, status=STATUS_QUEUED)
    gateway.reset()

    response = client.post(
        "/api/ops/jobs/" + str(job_id) + "/cancel",
        headers=auth_header(STAFF),
    )
    assert response.status_code == 200

    assert worker.step(job_id) is False
    assert gateway.calls == 0
    assert load_job(session_factory, job_id).gateway_calls == 0


def test_completed_job_cannot_be_driven_or_cancelled(
    client, worker: JobWorker, gateway: GenerationGatewayStub, session_factory
) -> None:
    job_id = _new_job(session_factory)
    gateway.reset()
    assert worker.step(job_id) is True
    draft_id = uuid.uuid4()
    assert worker.complete(job_id, draft_id) is True
    assert load_job(session_factory, job_id).status == STATUS_DRAFTED

    calls_after_complete = gateway.calls
    assert worker.step(job_id) is False
    assert gateway.calls == calls_after_complete

    response = client.post(
        "/api/ops/jobs/" + str(job_id) + "/cancel",
        headers=auth_header(STAFF),
    )
    assert response.status_code == 409
    assert load_job(session_factory, job_id).draft_id == draft_id



def test_cancel_during_in_flight_call_stops_subsequent_steps(
    client,
    worker: JobWorker,
    gateway: GenerationGatewayStub,
    session_factory,
) -> None:
    """竞态边界：在途调用允许完成，取消提交后下一次 step 必须在网关之前被拒。"""
    job_id = _new_job(session_factory)
    gateway.reset()
    original = gateway.generate

    def cancel_after_generate(target_id, step, prompt):
        segment = original(target_id, step, prompt)
        response = client.post(
            "/api/ops/jobs/" + str(target_id) + "/cancel",
            headers=auth_header(STAFF),
        )
        assert response.status_code == 200
        return segment

    gateway.generate = cancel_after_generate
    try:
        # 网关调用进行中取消：本次调用已完成，允许返回 True
        assert worker.step(job_id) is True
        assert gateway.calls == 1
        assert load_job(session_factory, job_id).status == STATUS_CANCELLED
        # 取消已提交：原子认领 0 行，不再发起任何网关调用
        assert worker.step(job_id) is False
        assert gateway.calls == 1
    finally:
        gateway.generate = original
