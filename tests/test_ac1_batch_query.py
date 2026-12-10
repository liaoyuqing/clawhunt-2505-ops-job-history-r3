"""AC1：一页 50 条任务只向复核队列发起 1 次批量查询。"""
from __future__ import annotations

import uuid
from collections import Counter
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


def _capture_batch_ids(monkeypatch, queue: ReviewQueueStub) -> list[list[str]]:
    sent: list[list[str]] = []
    original = queue.batch_get_draft_status

    def capture(draft_ids):
        ids = [str(item) for item in draft_ids]
        sent.append(ids)
        return original(ids)

    monkeypatch.setattr(queue, "batch_get_draft_status", capture)
    return sent


def test_batch_query_covers_every_distinct_draft_on_page(
    client, session_factory, review_queue: ReviewQueueStub, monkeypatch
) -> None:
    """异构页：30 条各自不同 + 10 条共用 1 个 + 5 条无草稿 + 5 条未知 id。"""
    known: dict[str, str] = {}
    jobs = []
    offset = 0

    def add_job(draft_id, status_name=None):
        nonlocal offset
        if status_name is not None:
            review_queue.set_status(str(draft_id), status_name)
            known[str(draft_id)] = status_name
        jobs.append(
            make_job(
                user=STAFF,
                status=STATUS_DRAFTED if draft_id else STATUS_RUNNING,
                title="异构任务 " + str(offset).zfill(2),
                draft_id=draft_id,
                created_at=FIXED_NOW + timedelta(seconds=offset),
            )
        )
        offset += 1

    for _ in range(30):
        add_job(uuid.uuid4(), "approved")
    shared = uuid.uuid4()
    for _ in range(10):
        add_job(shared, "reviewing")
    for _ in range(5):
        add_job(None)
    unknown = [uuid.uuid4() for _ in range(5)]
    for item in unknown:
        add_job(item)

    seed_jobs(session_factory, jobs)
    review_queue.reset_counters()
    sent = _capture_batch_ids(monkeypatch, review_queue)

    response = client.get(PAGE_URL, headers=auth_header(STAFF))

    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 50 and body["total"] == 50
    assert review_queue.batch_calls == 1
    # 30 个独立 + 1 个共用 + 5 个未知 = 36 个不同 id；None 不参与
    assert review_queue.batch_sizes == [36]
    assert review_queue.single_calls == 0
    requested = sent[0]
    assert len(requested) == 36 and len(set(requested)) == 36
    assert str(shared) in requested
    assert all(str(item) in requested for item in unknown)
    assert None not in requested and "None" not in requested

    # 逐条核对：没有任何一条因为去重而丢状态
    counts = Counter()
    for item in body["items"]:
        if item["draft_id"] is None:
            assert item["draft_status"] is None
            counts["none"] += 1
        elif item["draft_id"] in known:
            assert item["draft_status"] == known[item["draft_id"]]
            counts["known"] += 1
        else:
            assert item["draft_status"] == "unknown"
            counts["unknown"] += 1
    assert counts == {"known": 40, "none": 5, "unknown": 5}


def test_batch_query_sends_all_fifty_when_ids_distinct(
    client, session_factory, review_queue: ReviewQueueStub, monkeypatch
) -> None:
    draft_ids = _seed_drafts(session_factory, review_queue, 50)
    review_queue.reset_counters()
    sent = _capture_batch_ids(monkeypatch, review_queue)

    response = client.get(PAGE_URL, headers=auth_header(STAFF))

    assert response.status_code == 200
    assert review_queue.batch_calls == 1
    assert review_queue.batch_sizes == [50]
    assert len(set(sent[0])) == 50
    assert set(sent[0]) == {str(item) for item in draft_ids}
    assert all(item["draft_status"] is not None for item in response.json()["items"])

