"""FastAPI 依赖：会话与当前操作人。"""
from __future__ import annotations

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy.orm import Session

from .errors import ApiError
from .stubs.iam import Principal

TOKEN_HEADER = "X-Stub-Token"


def get_session(request: Request) -> Iterator[Session]:
    """每个请求一个会话，请求结束即关闭（未提交事务自动回滚）。"""
    factory = request.app.state.session_factory
    session: Session = factory()
    try:
        yield session
    finally:
        session.close()


def get_principal(request: Request) -> Principal:
    """由 S2-IAM 桩把请求头解析为操作人；对接点见 README。"""
    token = request.headers.get(TOKEN_HEADER)
    if not token:
        raise ApiError(401, "UNAUTHENTICATED", "缺少身份令牌，请先登录后再访问")
    iam = request.app.state.iam
    return iam.resolve(token)

