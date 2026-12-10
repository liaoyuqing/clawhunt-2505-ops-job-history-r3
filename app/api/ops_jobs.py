"""运营辅助生成历史接口：列表查询与取消。不提供任何发送能力。"""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy.orm import Session

from ..deps import get_principal, get_session
from ..errors import ApiError
from ..models.ops_job import STATUS_CANCELLED, utcnow
from ..schemas import ErrorOut, JobCancelOut, JobItemOut, JobListOut
from ..services.job_cancel import cancel_job
from ..services.job_history import SCOPE_MINE, build_query, list_job_page
from ..stubs.iam import Principal

router = APIRouter(prefix="/api/ops/jobs", tags=["ops-jobs"])

ERROR_RESPONSES = {
    401: {"model": ErrorOut, "description": "身份令牌缺失或失效"},
    403: {"model": ErrorOut, "description": "越权：他人任务、跨站点或普通员工请求站点范围"},
    404: {"model": ErrorOut, "description": "任务不存在"},
    409: {"model": ErrorOut, "description": "任务当前状态不可取消"},
    422: {"model": ErrorOut, "description": "参数校验失败"},
}


@router.get(
    "",
    response_model=JobListOut,
    summary="查询运营辅助生成任务历史",
    responses=ERROR_RESPONSES,
)
def query_jobs(
    request: Request,
    response: Response,
    function_code: str | None = Query(default=None, description="功能编码精确匹配"),
    status: str | None = Query(default=None, description="任务状态精确匹配"),
    scope: str = Query(default=SCOPE_MINE, description="mine 本人 / site 本站点（仅运营主管）"),
    from_: str | None = Query(default=None, alias="from", description="创建时间下界，ISO 8601"),
    to_: str | None = Query(default=None, alias="to", description="创建时间上界，ISO 8601"),
    page: int = Query(default=1, description="页码，从 1 开始"),
    page_size: int | None = Query(default=None, description="每页条数，最大 50"),
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> JobListOut:
    """一页任务只向复核队列发起一次批量草稿状态查询。"""
    settings = request.app.state.settings
    query = build_query(
        function_code=function_code,
        status=status,
        scope=scope,
        start=from_,
        end=to_,
        page=page,
        page_size=page_size if page_size is not None else settings.page_size_default,
        max_page_size=settings.page_size_max,
    )
    page_result = list_job_page(
        session, principal, query, request.app.state.review_queue
    )
    response.headers["X-Draft-Query-Mode"] = "batch"
    response.headers["X-Draft-Query-Calls"] = str(page_result.draft_calls)
    return JobListOut(
        items=[JobItemOut(**item) for item in page_result.items],
        page=page_result.page,
        page_size=page_result.page_size,
        total=page_result.total,
        has_next=page_result.has_next,
        scope=page_result.scope,
        role=principal.role,
        role_label=principal.role_label,
    )


@router.post(
    "/{job_id}/cancel",
    response_model=JobCancelOut,
    summary="取消本人排队中或生成中的任务",
    responses=ERROR_RESPONSES,
)
def cancel_job_endpoint(
    job_id: uuid.UUID,
    request: Request,
    session: Session = Depends(get_session),
    principal: Principal = Depends(get_principal),
) -> JobCancelOut:
    """仅 queued / running 的本人任务可取消；已入队草稿保持原状。"""
    job = cancel_job(
        session, principal, job_id, clock=request.app.state.clock
    )
    cancelled_at = job.cancel_requested_at or utcnow()
    return JobCancelOut(
        job_id=str(job.id),
        status=job.status,
        cancelled_at=cancelled_at.isoformat().replace("+00:00", "Z"),
        message="任务已取消",
    )

