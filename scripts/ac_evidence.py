"""AC1–AC4 可核对的实测脚本：独立于 pytest，直接打印断言值。

用法（仓库根目录）：
    python scripts/ac_evidence.py
"""
from __future__ import annotations

import sys
import tempfile
import uuid
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings
from app.db import Base, build_engine, build_session_factory
from app.main import create_app
from app.models.ops_job import STATUS_DRAFTED, STATUS_QUEUED, STATUS_RUNNING
from app.services.job_worker import GenerationGatewayStub
from app.stubs.review_queue import ReviewQueueStub

from tests.support import (
    COLLEAGUE,
    COLLEAGUE_DRAFT_ID,
    FIXED_NOW,
    OWN_DRAFT_ID,
    STAFF,
    SUPERVISOR,
    SUPERVISOR_BETA,
    FakeClock,
    auth_header,
    build_test_iam,
    load_job,
    make_job,
    seed_jobs,
    seed_world,
)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="ac-evidence-"))
    url = "sqlite+pysqlite:///" + (tmp / "ops_jobs.sqlite3").as_posix()
    engine = build_engine(url)
    Base.metadata.create_all(engine)
    factory = build_session_factory(engine)
    review_queue = ReviewQueueStub({
        str(OWN_DRAFT_ID): "approved",
        str(COLLEAGUE_DRAFT_ID): "reviewing",
    })
    gateway = GenerationGatewayStub()
    clock = FakeClock()
    settings = Settings(
        database_url=url,
        page_size_default=20,
        page_size_max=50,
        review_batch_limit=100,
    )
    app = create_app(
        settings,
        engine=engine,
        iam=build_test_iam(),
        review_queue=review_queue,
        gateway=gateway,
        clock=clock,
    )
    world = seed_world(factory)

    # 50 条本人已入队草稿，供 AC1 使用
    draft_ids = []
    for index in range(50):
        draft_id = uuid.uuid4()
        review_queue.set_status(str(draft_id), "approved" if index % 2 == 0 else "reviewing")
        draft_ids.append(draft_id)
    seed_jobs(factory, [
        make_job(
            user=STAFF,
            status=STATUS_DRAFTED,
            title="活动方案 " + str(index).zfill(2),
            draft_id=draft_ids[index],
            duration_ms=4200,
            created_at=FIXED_NOW + timedelta(seconds=index),
        )
        for index in range(50)
    ])

    with TestClient(app) as client:
        review_queue.reset_counters()
        response = client.get("/api/ops/jobs?scope=mine&page_size=50", headers=auth_header(STAFF))
        body = response.json()
        print("AC1 status", response.status_code, "items", len(body["items"]))
        print("AC1 batch_calls", review_queue.batch_calls, "batch_sizes", review_queue.batch_sizes, "single_calls", review_queue.single_calls)
        print("AC1 header", response.headers["X-Draft-Query-Mode"], response.headers["X-Draft-Query-Calls"])
        assert review_queue.batch_calls == 1 and review_queue.batch_calls != 50

        from app.stubs.review_queue import ReviewQueueStub as QueueClass
        original = QueueClass.batch_get_draft_status

        def per_item(self, ids):
            merged = {}
            for item in ids:
                merged.update(original(self, [item]))
            return merged

        QueueClass.batch_get_draft_status = per_item
        try:
            review_queue.reset_counters()
            negative = client.get("/api/ops/jobs?scope=mine&page_size=50", headers=auth_header(STAFF))
            print("AC1_NEGATIVE status", negative.status_code, "batch_calls", review_queue.batch_calls, "batch_sizes", review_queue.batch_sizes)
            assert review_queue.batch_calls == 50 and review_queue.batch_calls != 1
        finally:
            QueueClass.batch_get_draft_status = original

        with factory() as session:
            from sqlalchemy import func, select
            from app.models.ops_job import OpsJob
            from app.stubs.iam import SITE_ALPHA
            others = session.scalar(
                select(func.count()).select_from(OpsJob).where(
                    OpsJob.site_id == SITE_ALPHA,
                    OpsJob.created_by != STAFF.user_id,
                    OpsJob.deleted_at.is_(None),
                )
            )
        print("AC2 other_jobs_in_site", int(others or 0))
        staff_site = client.get("/api/ops/jobs?scope=site", headers=auth_header(STAFF))
        print("AC2 staff_site status", staff_site.status_code, "code", staff_site.json()["code"])
        print("AC2 staff_site message", staff_site.json()["message"])
        assert staff_site.status_code == 403 and staff_site.json()["code"] == "SITE_SCOPE_FORBIDDEN"

        supervisor_site = client.get("/api/ops/jobs?scope=site&page_size=50", headers=auth_header(SUPERVISOR))
        print("AC2 supervisor_site status", supervisor_site.status_code, "total", supervisor_site.json()["total"])
        assert supervisor_site.status_code == 200
        assert all(str(item["job_id"]) != str(world.beta_job_id) for item in supervisor_site.json()["items"])

        beta_view = client.get("/api/ops/jobs?scope=site", headers=auth_header(SUPERVISOR_BETA))
        beta_ids = {item["job_id"] for item in beta_view.json()["items"]}
        print("AC2 beta_site status", beta_view.status_code, "contains_own_beta", str(world.beta_job_id) in beta_ids, "contains_alpha", str(world.own_queued_id) in beta_ids)
        assert beta_view.status_code == 200 and beta_ids == {str(world.beta_job_id)}

        running = make_job(user=STAFF, status=STATUS_RUNNING, title="取消验证任务", created_at=FIXED_NOW)
        seed_jobs(factory, [running])
        worker = app.state.worker
        gateway.reset()
        assert worker.step(running.id) is True
        assert worker.step(running.id) is True
        before_cancel = gateway.calls
        cancel = client.post("/api/ops/jobs/" + str(running.id) + "/cancel", headers=auth_header(STAFF))
        after_cancel = gateway.calls
        for _ in range(4):
            assert worker.step(running.id) is False
        print("AC3 status", cancel.status_code, "calls_before", before_cancel, "calls_after_cancel", after_cancel, "calls_after_4_steps", gateway.calls)
        assert cancel.status_code == 200 and before_cancel == 2 and gateway.calls == after_cancel == 2

        control = make_job(user=STAFF, status=STATUS_QUEUED, title="不取消对照任务", created_at=FIXED_NOW)
        seed_jobs(factory, [control])
        gateway.reset()
        growth = []
        for _ in range(5):
            assert worker.step(control.id) is True
            growth.append(gateway.calls)
        print("AC3_CONTROL calls_growth", growth)
        assert growth == [1, 2, 3, 4, 5]

        other = client.post("/api/ops/jobs/" + str(world.colleague_queued_id) + "/cancel", headers=auth_header(STAFF))
        print("AC4 other status", other.status_code, "code", other.json()["code"], "message", other.json()["message"])
        assert other.status_code == 403 and other.json()["code"] == "NOT_JOB_OWNER"
        assert load_job(factory, world.colleague_queued_id).status == STATUS_QUEUED

        drafted = client.post("/api/ops/jobs/" + str(world.own_drafted_id) + "/cancel", headers=auth_header(STAFF))
        print("AC4 drafted status", drafted.status_code, "code", drafted.json()["code"], "message", drafted.json()["message"])
        assert drafted.status_code == 409 and drafted.json()["code"] == "JOB_NOT_CANCELLABLE"
        assert load_job(factory, world.own_drafted_id).draft_id == OWN_DRAFT_ID

        cross = client.post("/api/ops/jobs/" + str(world.beta_job_id) + "/cancel", headers=auth_header(SUPERVISOR))
        print("AC4 cross_site status", cross.status_code, "code", cross.json()["code"])
        assert cross.status_code == 403 and cross.json()["code"] == "CROSS_SITE_FORBIDDEN"

    # 演示身份 fail-closed：默认关闭 / 生产环境即使打开也拒绝，本地显式打开才可用
    for label, demo_auth, app_env, expect in (
        ("DEMO default", False, "local", 401),
        ("DEMO production", True, "production", 401),
        ("DEMO local-enabled", True, "local", 200),
    ):
        probe = create_app(
            Settings(database_url=url, demo_auth=demo_auth, app_env=app_env),
            engine=engine,
        )
        with TestClient(probe) as probe_client:
            probe_response = probe_client.get(
                "/api/ops/jobs", headers={"X-Stub-Token": "demo-staff"}
            )
        probe_code = probe_response.json().get("code", "-")
        print(label, "status", probe_response.status_code, "code", probe_code)
        assert probe_response.status_code == expect

    print("RESULT: ALL EVIDENCE CHECKS PASSED")
    engine.dispose()


if __name__ == "__main__":
    main()
