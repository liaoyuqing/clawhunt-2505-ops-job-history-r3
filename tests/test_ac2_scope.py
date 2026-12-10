"""AC2：普通员工 scope=site 返回 403；运营主管 scope=site 只看本站点。"""
from __future__ import annotations

from sqlalchemy import select

from app.models.ops_job import OpsJob
from app.stubs.iam import SITE_ALPHA, SITE_BETA

from tests.support import (
    COLLEAGUE,
    STAFF,
    SUPERVISOR,
    SUPERVISOR_BETA,
    auth_header,
    count_jobs,
)

SITE_URL = "/api/ops/jobs?scope=site&page_size=50"


def _site_job_ids(session_factory, site_id) -> set[str]:
    with session_factory() as session:
        rows = session.scalars(
            select(OpsJob).where(
                OpsJob.site_id == site_id,
                OpsJob.deleted_at.is_(None),
            )
        ).all()
        return {str(row.id) for row in rows}


def test_staff_site_scope_forbidden_and_target_site_really_has_other_jobs(
    client, world, session_factory
) -> None:
    # 先证明不是空数据导致的假 403：本站点确有他人任务
    other_jobs = count_jobs(
        session_factory, site_id=SITE_ALPHA, exclude_user_id=STAFF.user_id
    )
    assert other_jobs >= 2

    response = client.get(SITE_URL, headers=auth_header(STAFF))

    assert response.status_code == 403
    body = response.json()
    assert body["code"] == "SITE_SCOPE_FORBIDDEN"
    assert "普通员工" in body["message"]
    assert "scope=mine" in body["message"]


def test_supervisor_site_scope_sees_whole_site_only(client, world, session_factory) -> None:
    expected = _site_job_ids(session_factory, SITE_ALPHA)
    response = client.get(SITE_URL, headers=auth_header(SUPERVISOR))

    assert response.status_code == 200
    body = response.json()
    found = {item["job_id"] for item in body["items"]}
    assert found == expected
    assert body["total"] == len(expected)
    assert body["scope"] == "site"
    assert body["role"] == "ops_supervisor"
    assert body["role_label"] == "运营主管"
    assert str(world.colleague_queued_id) in found
    assert str(world.colleague_drafted_id) in found
    assert str(world.beta_job_id) not in found
    assert str(world.own_deleted_id) not in found


def test_staff_mine_scope_excludes_other_people(client, world) -> None:
    response = client.get("/api/ops/jobs?scope=mine&page_size=50", headers=auth_header(STAFF))

    assert response.status_code == 200
    found = {item["job_id"] for item in response.json()["items"]}
    assert str(world.own_queued_id) in found
    assert str(world.own_drafted_id) in found
    assert str(world.colleague_queued_id) not in found
    assert str(world.colleague_drafted_id) not in found
    assert str(world.beta_job_id) not in found


def test_supervisor_mine_scope_still_own_only(client, world) -> None:
    response = client.get("/api/ops/jobs?scope=mine&page_size=50", headers=auth_header(SUPERVISOR))

    assert response.status_code == 200
    found = {item["job_id"] for item in response.json()["items"]}
    assert found == {str(world.supervisor_job_id)}


def test_cross_site_supervisor_cannot_see_alpha(client, world, session_factory) -> None:
    expected = _site_job_ids(session_factory, SITE_BETA)
    response = client.get(SITE_URL, headers=auth_header(SUPERVISOR_BETA))

    assert response.status_code == 200
    body = response.json()
    found = {item["job_id"] for item in body["items"]}
    assert found == expected == {str(world.beta_job_id)}
    assert str(world.own_queued_id) not in found
    assert str(world.colleague_queued_id) not in found

    # 普通员工也绝不能借 scope=site 越站
    forbidden = client.get(SITE_URL, headers=auth_header(COLLEAGUE))
    assert forbidden.status_code == 403

