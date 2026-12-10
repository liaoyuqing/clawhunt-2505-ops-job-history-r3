"""AC1：一页 50 条任务只向复核队列发起 1 次批量查询。"""
from __future__ import annotations

import uuid
from datetime import timedelta

from app.models.ops_job import STATUS_DRAFTED, STATUS_RUNNING
from app.stubs.review_queue import ReviewQueueStub

from tests.support import FIXED_NOW, STAFF, auth_header, make_job, seed_jobs

PAGE_URL = "/api/ops/jobs?scope=mine&page_size=50"


def _seed_drafts(session_factory, queue: ReviewQueueStub, count: int) -> list[uuid.UUID]:
    jobs = []
    draft_ids = []
    for index in range(count):
        draft_id = uuid.uuid4()
        queue.set_status(str(draft_id), "approved" if index % 2 == 0 else "reviewing")
        jobs.append(
            make_job(
                user=STAFF,
                status=STATUS_DRAFTED,
                title="活动方案 " + str(index).zfill(2),
                draft_id=draft_id,
                created_at=FIXED_NOW + timedelta(seconds=index),
            )
        )
        draft_ids.append(draft_id)
    seed_jobs(session_factory, jobs)
    return draft_ids


def test_one_page_50_jobs_uses_exactly_one_batch_call(
    client, session_factory, review_queue: ReviewQueueStub
) -> None:
    _seed_drafts(session_factory, review_queue, 50)
    review_queue.reset_counters()

    response = client.get(PAGE_URL, headers=auth_header(STAFF))

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 50
    assert body["page_size"] == 50
    assert body["total"] == 50
    # AC1 硬断言：50 条任务只发 1 次批量查询，且没有任何逐条查询
    assert review_queue.batch_calls == 1
    assert review_queue.batch_sizes == [50]
    assert review_queue.single_calls == 0
    # 同一断言的对照：逐条实现会是 50 次，这里明确排除
    assert review_queue.batch_calls != 50
    assert response.headers["X-Draft-Query-Mode"] == "batch"
    assert response.headers["X-Draft-Query-Calls"] == "1"
    assert {item["draft_status"] for item in body["items"]} == {"approved", "reviewing"}


def test_ac1_assertion_turns_red_under_per_item_implementation(
    client, session_factory, review_queue: ReviewQueueStub, monkeypatch
) -> None:
    """把批量函数临时换成逐条实现，调用计数从 1 变 50，证明上一条断言非空转。"""
    _seed_drafts(session_factory, review_queue, 50)
    review_queue.reset_counters()
    original = ReviewQueueStub.batch_get_draft_status

    def per_item(self, draft_ids):
        merged = {}
        for draft_id in draft_ids:
            merged.update(original(self, [draft_id]))
        return merged

    monkeypatch.setattr(ReviewQueueStub, "batch_get_draft_status", per_item)
    response = client.get(PAGE_URL, headers=auth_header(STAFF))

    assert response.status_code == 200
    assert len(response.json()["items"]) == 50
    assert review_queue.batch_calls == 50
    assert review_queue.batch_calls != 1
    assert review_queue.batch_sizes == [1] * 50
    assert {item["draft_status"] for item in response.json()["items"]} == {
        "approved",
        "reviewing",
    }


def test_second_page_still_one_call_per_page(
    client, session_factory, review_queue: ReviewQueueStub
) -> None:
    _seed_drafts(session_factory, review_queue, 51)
    review_queue.reset_counters()

    first = client.get(PAGE_URL, headers=auth_header(STAFF))
    second = client.get(PAGE_URL + "&page=2", headers=auth_header(STAFF))

    assert first.status_code == 200 and second.status_code == 200
    assert len(first.json()["items"]) == 50
    assert len(second.json()["items"]) == 1
    assert second.json()["has_next"] is False
    assert review_queue.batch_calls == 2
    assert review_queue.batch_sizes == [50, 1]


def test_page_without_drafts_makes_no_queue_call(
    client, session_factory, review_queue: ReviewQueueStub
) -> None:
    seed_jobs(
        session_factory,
        [
            make_job(
                user=STAFF,
                status=STATUS_RUNNING,
                title="无草稿任务 " + str(index),
                created_at=FIXED_NOW + timedelta(seconds=index),
            )
            for index in range(3)
        ],
    )
    review_queue.reset_counters()

    response = client.get(PAGE_URL, headers=auth_header(STAFF))

    assert response.status_code == 200
    assert [item["draft_status"] for item in response.json()["items"]] == [
        None,
        None,
        None,
    ]
    assert review_queue.batch_calls == 0
    assert review_queue.single_calls == 0
    assert response.headers["X-Draft-Query-Calls"] == "0"

