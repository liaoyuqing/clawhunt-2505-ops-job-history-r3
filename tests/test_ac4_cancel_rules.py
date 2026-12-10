"""AC4：取消他人任务 403；取消已 drafted 任务 409；两种都要有用例。"""
from __future__ import annotations

import uuid

from app.models.ops_job import (
    STATUS_CANCELLED,
    STATUS_DRAFTED,
    STATUS_QUEUED,
    STATUS_RUNNING,
)

from tests.support import (
    COLLEAGUE,
    FIXED_NOW,
    STAFF,
    SUPERVISOR,
    STAFF_BETA,
    auth_header,
    load_job,
    make_job,
    seed_jobs,
)


def _post_cancel(client, job_id, principal):
    return client.post(
        "/api/ops/jobs/" + str(job_id) + "/cancel",
        headers=auth_header(principal),
    )


def test_cancel_other_persons_job_forbidden_and_unchanged(
    client, world, session_factory
) -> None:
    response = _post_cancel(client, world.colleague_queued_id, STAFF)

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "NOT_JOB_OWNER"
    assert "本人" in body["message"]
    job = load_job(session_factory, world.colleague_queued_id)
    assert job.status == STATUS_QUEUED
    assert job.cancel_requested_at is None


def test_supervisor_cannot_cancel_other_persons_job_either(
    client, world, session_factory
) -> None:
    response = _post_cancel(client, world.colleague_queued_id, SUPERVISOR)

    assert response.status_code == 403
    assert response.json()["code"] == "NOT_JOB_OWNER"
    assert load_job(session_factory, world.colleague_queued_id).status == STATUS_QUEUED


def test_cancel_other_person_running_job_returns_403_not_409(
    client, session_factory
) -> None:
    # 同站点、可取消状态（running）但归属他人的任务：归属检查先于状态检查，必须是 403。
    colleague_running = make_job(
        user=COLLEAGUE,
        status=STATUS_RUNNING,
        title="同事正在生成的任务",
        created_at=FIXED_NOW,
    )
    seed_jobs(session_factory, [colleague_running])

    response = _post_cancel(client, colleague_running.id, STAFF)

    assert response.status_code == 403
    assert response.status_code != 409
    body = response.json()
    assert body["code"] == "NOT_JOB_OWNER"
    job = load_job(session_factory, colleague_running.id)
    assert job.status == STATUS_RUNNING
    assert job.cancel_requested_at is None


def test_cancel_drafted_job_conflicts_and_keeps_draft(
    client, world, session_factory
) -> None:
    response = _post_cancel(client, world.own_drafted_id, STAFF)

    assert response.status_code == 409
    body = response.json()
    assert body["code"] == "JOB_NOT_CANCELLABLE"
    assert "已入队草稿" in body["message"]
    assert body["details"]["status"] == STATUS_DRAFTED
    job = load_job(session_factory, world.own_drafted_id)
    assert job.status == STATUS_DRAFTED
    assert job.draft_id is not None
    assert job.cancel_requested_at is None


def test_cancel_own_queued_job_succeeds(client, world, session_factory) -> None:
    response = _post_cancel(client, world.own_queued_id, STAFF)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"job_id", "status", "cancelled_at", "message"}
    assert body["job_id"] == str(world.own_queued_id)
    assert body["status"] == STATUS_CANCELLED
    assert body["message"] == "任务已取消"
    job = load_job(session_factory, world.own_queued_id)
    assert job.status == STATUS_CANCELLED
    assert job.cancel_requested_at is not None


def test_cancel_own_running_job_succeeds(client, world, session_factory) -> None:
    response = _post_cancel(client, world.own_running_id, STAFF)

    assert response.status_code == 200
    assert load_job(session_factory, world.own_running_id).status == STATUS_CANCELLED


def test_cancel_twice_second_time_conflicts(client, world, session_factory) -> None:
    first = _post_cancel(client, world.own_queued_id, STAFF)
    second = _post_cancel(client, world.own_queued_id, STAFF)

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["code"] == "JOB_NOT_CANCELLABLE"
    assert load_job(session_factory, world.own_queued_id).status == STATUS_CANCELLED


def test_cancel_failed_job_conflicts(client, world) -> None:
    response = _post_cancel(client, world.own_failed_id, STAFF)

    assert response.status_code == 409
    assert "生成失败" in response.json()["message"]


def test_cancel_missing_or_deleted_job_not_found(client, world) -> None:
    missing = _post_cancel(client, uuid.uuid4(), STAFF)
    deleted = _post_cancel(client, world.own_deleted_id, STAFF)

    assert missing.status_code == 404
    assert missing.json()["code"] == "JOB_NOT_FOUND"
    assert deleted.status_code == 404


def test_cancel_cross_site_job_forbidden(client, session_factory) -> None:
    # 构造一条站点属于 Beta、创建人却指向 Alpha 员工的脏数据，验证站点校验先于归属校验
    foreign = make_job(
        user=STAFF,
        site_id=STAFF_BETA.site_id,
        title="跨站点伪造任务",
        created_at=FIXED_NOW,
    )
    seed_jobs(session_factory, [foreign])

    response = _post_cancel(client, foreign.id, STAFF)

    assert response.status_code == 403
    assert response.json()["code"] == "CROSS_SITE_FORBIDDEN"
    assert load_job(session_factory, foreign.id).status == STATUS_QUEUED


def test_cancel_requires_identity(client, world) -> None:
    response = client.post("/api/ops/jobs/" + str(world.own_queued_id) + "/cancel")

    assert response.status_code == 401
    assert "登录" in response.json()["message"]

