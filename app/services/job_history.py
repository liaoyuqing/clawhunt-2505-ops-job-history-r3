"""任务历史查询：多条件过滤、数据范围校验与草稿状态的一次批量合并。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..errors import ApiError
from ..models.ops_job import JOB_STATUSES, OpsJob
from ..stubs.iam import Principal
from ..stubs.review_queue import DRAFT_STATUS_UNKNOWN, ReviewQueueStub

SCOPE_MINE = "mine"
SCOPE_SITE = "site"
SCOPES = (SCOPE_MINE, SCOPE_SITE)
TITLE_FALLBACK = "未命名任务"
TITLE_KEYS = ("activity_title", "meeting_title")


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def extract_title(input_snapshot: object) -> str:
    """从输入快照取活动标题或会议标题；两者都缺失时才用兜底文案。"""
    if not isinstance(input_snapshot, dict):
        return TITLE_FALLBACK
    for key in TITLE_KEYS:
        value = input_snapshot.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:255]
    return TITLE_FALLBACK


def parse_time(raw: str | None, field_name: str) -> datetime | None:
    if raw is None:
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ApiError(
            422,
            "INVALID_TIME_RANGE",
            field_name + " 需为 ISO 8601 时间，例如 2026-12-01T00:00:00Z",
        ) from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


@dataclass(frozen=True)
class JobQuery:
    function_code: str | None
    status: str | None
    scope: str
    start: datetime | None
    end: datetime | None
    page: int
    page_size: int


def build_query(
    *,
    function_code: str | None,
    status: str | None,
    scope: str | None,
    start: str | None,
    end: str | None,
    page: int,
    page_size: int,
    max_page_size: int,
) -> JobQuery:
    """参数校验：非法值统一 422 + 中文提示，不做静默纠正。"""
    resolved_scope = (scope or SCOPE_MINE).strip().lower()
    if resolved_scope not in SCOPES:
        raise ApiError(422, "INVALID_SCOPE", "scope 仅支持 mine 或 site")
    resolved_status = (status or "").strip().lower() or None
    if resolved_status is not None and resolved_status not in JOB_STATUSES:
        raise ApiError(
            422,
            "INVALID_STATUS",
            "status 取值无效，可选值为 " + "、".join(JOB_STATUSES),
        )
    resolved_function = (function_code or "").strip() or None
    if resolved_function is not None and len(resolved_function) > 64:
        raise ApiError(422, "INVALID_FUNCTION_CODE", "function_code 不能超过 64 个字符")
    if page < 1:
        raise ApiError(422, "INVALID_PAGE", "page 必须从 1 开始")
    if page_size < 1:
        raise ApiError(422, "INVALID_PAGE_SIZE", "page_size 必须大于 0")
    if page_size > max_page_size:
        raise ApiError(
            422,
            "PAGE_SIZE_TOO_LARGE",
            "page_size 不能超过 " + str(max_page_size),
        )
    start_at = parse_time(start, "from")
    end_at = parse_time(end, "to")
    if start_at is not None and end_at is not None and start_at > end_at:
        raise ApiError(422, "INVALID_TIME_RANGE", "from 不能晚于 to")
    return JobQuery(
        function_code=resolved_function,
        status=resolved_status,
        scope=resolved_scope,
        start=start_at,
        end=end_at,
        page=page,
        page_size=page_size,
    )


def resolve_scope(principal: Principal, scope: str) -> str:
    """普通员工只能看本人；运营主管才能按站点看本 site 全部。"""
    if scope == SCOPE_SITE and not principal.is_ops_supervisor:
        raise ApiError(
            403,
            "SITE_SCOPE_FORBIDDEN",
            "普通员工只能查看本人任务（scope=mine），仅运营主管可按站点查看",
        )
    return scope


@dataclass(frozen=True)
class JobPage:
    items: list[dict]
    total: int
    page: int
    page_size: int
    has_next: bool
    scope: str
    draft_calls: int


def merge_draft_statuses(
    review_queue: ReviewQueueStub, draft_ids: list[uuid.UUID | None]
) -> tuple[dict[str, str], int]:
    """把本页草稿状态合并成一次批量查询；没有草稿时不发起调用。"""
    unique = list(dict.fromkeys(str(item) for item in draft_ids if item is not None))
    if not unique:
        return {}, 0
    mapping = review_queue.batch_get_draft_status(unique)
    return {str(key): value for key, value in mapping.items()}, 1


def serialize_job(job: OpsJob, draft_status: dict[str, str]) -> dict:
    draft_id = str(job.draft_id) if job.draft_id is not None else None
    if draft_id is None:
        resolved_draft_status = None
    else:
        resolved_draft_status = draft_status.get(draft_id, DRAFT_STATUS_UNKNOWN)
    return {
        "job_id": str(job.id),
        "function_code": job.function_code,
        "title": extract_title(job.input_snapshot),
        "status": job.status,
        "draft_id": draft_id,
        "draft_status": resolved_draft_status,
        "created_at": _iso(job.created_at),
        "duration_ms": job.duration_ms,
        "error_message": job.error_message,
    }


def list_job_page(
    session: Session,
    principal: Principal,
    query: JobQuery,
    review_queue: ReviewQueueStub,
) -> JobPage:
    scope = resolve_scope(principal, query.scope)
    conditions = [
        OpsJob.site_id == principal.site_id,
        OpsJob.deleted_at.is_(None),
    ]
    if scope == SCOPE_MINE:
        conditions.append(OpsJob.created_by == principal.user_id)
    if query.function_code is not None:
        conditions.append(OpsJob.function_code == query.function_code)
    if query.status is not None:
        conditions.append(OpsJob.status == query.status)
    if query.start is not None:
        conditions.append(OpsJob.created_at >= query.start)
    if query.end is not None:
        conditions.append(OpsJob.created_at <= query.end)

    total = int(
        session.scalar(
            select(func.count()).select_from(OpsJob).where(*conditions)
        )
        or 0
    )
    rows = session.scalars(
        select(OpsJob)
        .where(*conditions)
        .order_by(OpsJob.created_at.desc(), OpsJob.id.desc())
        .offset((query.page - 1) * query.page_size)
        .limit(query.page_size)
    ).all()
    draft_map, draft_calls = merge_draft_statuses(
        review_queue, [row.draft_id for row in rows]
    )
    items = [serialize_job(row, draft_map) for row in rows]
    return JobPage(
        items=items,
        total=total,
        page=query.page,
        page_size=query.page_size,
        has_next=query.page * query.page_size < total,
        scope=scope,
        draft_calls=draft_calls,
    )

