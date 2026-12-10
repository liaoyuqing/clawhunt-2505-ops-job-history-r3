"""列表契约：字段、标题来源、草稿状态合并、分页与中文错误提示。"""
from __future__ import annotations

from datetime import timedelta

from app.models.ops_job import (
    STATUS_DRAFTED,
    STATUS_FAILED,
    STATUS_QUEUED,
    STATUS_RUNNING,
)
from app.services.job_history import TITLE_FALLBACK, extract_title

from tests.support import (
    COLLEAGUE,
    COLLEAGUE_DRAFT_ID,
    FIXED_NOW,
    OWN_DRAFT_ID,
    STAFF,
    SUPERVISOR,
    auth_header,
    item_titles,
    make_job,
    seed_jobs,
)

LIST_URL = "/api/ops/jobs"

ITEM_FIELDS = {
    "job_id",
    "function_code",
    "title",
    "status",
    "draft_id",
    "draft_status",
    "created_at",
    "duration_ms",
    "error_message",
}


def test_extract_title_prefers_activity_then_meeting() -> None:
    assert extract_title({"activity_title": "活动方案", "meeting_title": "会议"}) == "活动方案"
    assert extract_title({"meeting_title": "十月会议"}) == "十月会议"
    assert extract_title({"activity_title": "   "}) == TITLE_FALLBACK
    assert extract_title({}) == TITLE_FALLBACK
    assert extract_title(None) == TITLE_FALLBACK


def test_item_fields_and_values(client, world) -> None:
    response = client.get(LIST_URL, params={"scope": "mine", "page_size": 50}, headers=auth_header(STAFF))

    assert response.status_code == 200
    body = response.json()
    assert set(body) == {
        "items",
        "page",
        "page_size",
        "total",
        "has_next",
        "scope",
        "role",
        "role_label",
    }
    assert body["scope"] == "mine"
    assert body["role"] == "employee"
    assert body["role_label"] == "普通员工"
    assert body["page"] == 1
    assert body["page_size"] == 50
    assert body["total"] == 4
    for item in body["items"]:
        assert set(item) == ITEM_FIELDS

    by_id = {item["job_id"]: item for item in body["items"]}
    queued = by_id[str(world.own_queued_id)]
    assert queued["status"] == STATUS_QUEUED
    assert queued["title"] == "秋季会员资源对接会方案"
    assert queued["draft_id"] is None
    assert queued["draft_status"] is None
    assert queued["duration_ms"] is None
    assert queued["error_message"] is None
    assert queued["created_at"].endswith("Z")

    drafted = by_id[str(world.own_drafted_id)]
    assert drafted["status"] == STATUS_DRAFTED
    assert drafted["draft_id"] == str(OWN_DRAFT_ID)
    assert drafted["draft_status"] == "approved"
    assert drafted["duration_ms"] == 4200

    failed = by_id[str(world.own_failed_id)]
    assert failed["status"] == STATUS_FAILED
    assert failed["function_code"] == "meeting_summary"
    assert failed["title"] == "十月产业资源对接会"
    assert failed["error_message"] == "模型网关调用超时，请稍后重试"


def test_site_scope_merges_colleague_draft_status(client, world) -> None:
    response = client.get(
        LIST_URL, params={"scope": "site", "page_size": 50}, headers=auth_header(SUPERVISOR)
    )

    assert response.status_code == 200
    by_id = {item["job_id"]: item for item in response.json()["items"]}
    colleague = by_id[str(world.colleague_drafted_id)]
    assert colleague["draft_id"] == str(COLLEAGUE_DRAFT_ID)
    assert colleague["draft_status"] == "reviewing"
    assert colleague["title"] == "同事的会后总结"


def test_pagination_boundaries(client, session_factory) -> None:
    jobs = [
        make_job(
            user=STAFF,
            title="批量任务 " + str(index).zfill(2),
            created_at=FIXED_NOW + timedelta(minutes=index),
        )
        for index in range(55)
    ]
    seed_jobs(session_factory, jobs)

    first = client.get(
        LIST_URL, params={"page_size": 50, "page": 1}, headers=auth_header(STAFF)
    ).json()
    second = client.get(
        LIST_URL, params={"page_size": 50, "page": 2}, headers=auth_header(STAFF)
    ).json()
    third = client.get(
        LIST_URL, params={"page_size": 50, "page": 3}, headers=auth_header(STAFF)
    ).json()

    assert len(first["items"]) == 50
    assert first["total"] == 55 and first["has_next"] is True
    assert len(second["items"]) == 5
    assert second["has_next"] is False
    assert third["items"] == []
    assert third["total"] == 55 and third["has_next"] is False
    # 默认与边界：默认 20，最大 50
    default_page = client.get(LIST_URL, headers=auth_header(STAFF)).json()
    max_page = client.get(
        LIST_URL, params={"page_size": 50}, headers=auth_header(STAFF)
    )
    assert default_page["page_size"] == 20
    assert max_page.status_code == 200
    assert max_page.json()["page_size"] == 50


def test_filters_status_function_code_and_time_range(client, world) -> None:
    drafted = client.get(
        LIST_URL,
        params={"status": STATUS_DRAFTED},
        headers=auth_header(STAFF),
    ).json()
    assert [item["job_id"] for item in drafted["items"]] == [str(world.own_drafted_id)]

    meetings = client.get(
        LIST_URL,
        params={"function_code": "meeting_summary"},
        headers=auth_header(STAFF),
    ).json()
    assert [item["job_id"] for item in meetings["items"]] == [str(world.own_failed_id)]

    start = (FIXED_NOW - timedelta(hours=2, minutes=30)).isoformat()
    end = (FIXED_NOW - timedelta(minutes=90)).isoformat()
    ranged = client.get(
        LIST_URL,
        params={"from": start, "to": end},
        headers=auth_header(STAFF),
    ).json()
    assert {item["job_id"] for item in ranged["items"]} == {str(world.own_running_id)}

    exact = client.get(
        LIST_URL,
        params={"from": (FIXED_NOW - timedelta(hours=1)).isoformat(), "to": (FIXED_NOW - timedelta(hours=1)).isoformat()},
        headers=auth_header(STAFF),
    ).json()
    assert [item["job_id"] for item in exact["items"]] == [str(world.own_queued_id)]


def test_ordering_is_newest_first(client, session_factory) -> None:
    jobs = [
        make_job(
            user=STAFF,
            title="时间任务 " + str(index),
            created_at=FIXED_NOW - timedelta(hours=index),
        )
        for index in range(3)
    ]
    seed_jobs(session_factory, jobs)

    body = client.get(
        LIST_URL, params={"page_size": 50}, headers=auth_header(STAFF)
    ).json()

    assert item_titles(body) == ["时间任务 0", "时间任务 1", "时间任务 2"]


def test_deleted_jobs_are_hidden(client, world) -> None:
    body = client.get(
        LIST_URL, params={"page_size": 50}, headers=auth_header(STAFF)
    ).json()
    assert str(world.own_deleted_id) not in {item["job_id"] for item in body["items"]}
    assert body["total"] == 4


def test_page_size_over_50_returns_chinese_422(client) -> None:
    response = client.get(
        LIST_URL, params={"page_size": 51}, headers=auth_header(STAFF)
    )

    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "PAGE_SIZE_TOO_LARGE"
    assert "50" in body["message"]
    assert "page_size" in body["message"]


def test_invalid_parameters_return_chinese_422(client) -> None:
    cases = [
        ({"page_size": 0}, "INVALID_PAGE_SIZE"),
        ({"page": 0}, "INVALID_PAGE"),
        ({"status": "unknown"}, "INVALID_STATUS"),
        ({"scope": "all"}, "INVALID_SCOPE"),
        ({"from": "not-a-time"}, "INVALID_TIME_RANGE"),
        ({"from": "2026-12-10T00:00:00Z", "to": "2026-12-01T00:00:00Z"}, "INVALID_TIME_RANGE"),
    ]
    for params, expected_code in cases:
        response = client.get(LIST_URL, params=params, headers=auth_header(STAFF))
        assert response.status_code == 422, params
        assert response.json()["code"] == expected_code, params
        assert any("\u4e00" <= char <= "\u9fff" for char in response.json()["message"]), params


def test_identity_required_for_list(client) -> None:
    missing = client.get(LIST_URL)
    invalid = client.get(LIST_URL, headers={"X-Stub-Token": "not-a-real-token"})

    assert missing.status_code == 401
    assert missing.json()["code"] == "UNAUTHENTICATED"
    assert "登录" in missing.json()["message"]
    assert invalid.status_code == 401


def test_only_two_ops_routes_and_no_send_capability(client) -> None:
    routes = [
        route
        for route in client.app.routes
        if getattr(route, "path", "").startswith("/api/ops/jobs")
    ]
    assert len(routes) == 2
    methods = {tuple(sorted(route.methods)) for route in routes}
    assert methods == {("GET",), ("POST",)}
    assert all("send" not in route.path for route in routes)

