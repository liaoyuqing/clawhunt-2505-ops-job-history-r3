"""统一错误结构与异常处理：所有对外错误都带中文 message。"""
from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class ApiError(Exception):
    """可直接映射为 HTTP 响应的业务异常。"""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}
        self.headers = headers or {}

    def to_response(self) -> JSONResponse:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return JSONResponse(
            status_code=self.status_code, content=body, headers=self.headers
        )


def _safe_validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    """只回传字段路径与错误类型，不回显请求原文。"""
    items: list[dict[str, Any]] = []
    for err in exc.errors():
        location = [str(part) for part in err.get("loc", ())]
        items.append(
            {
                "loc": location,
                "type": str(err.get("type", "value_error")),
                "msg": str(err.get("msg", "invalid value")),
            }
        )
    return items


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error_handler(_request: Request, exc: ApiError) -> JSONResponse:
        return exc.to_response()

    @app.exception_handler(RequestValidationError)
    async def _validation_handler(
        _request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "code": "VALIDATION_ERROR",
                "message": "请求参数校验失败，请检查提交的字段格式",
                "details": {"errors": _safe_validation_details(exc)},
            },
        )

