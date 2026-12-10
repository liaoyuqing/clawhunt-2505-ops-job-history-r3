"""应用装配：外部依赖均可注入，便于测试与替换接口桩。"""
from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from fastapi import FastAPI
from sqlalchemy.engine import Engine

from .api.ops_jobs import router
from .config import Settings, load_settings
from .db import build_engine, build_session_factory
from .errors import install_error_handlers
from .models.ops_job import utcnow
from .schemas import HealthOut
from .services.job_worker import GenerationGatewayStub, JobWorker
from .stubs.iam import IamStub, build_demo_directory
from .stubs.review_queue import ReviewQueueStub


def create_app(
    settings: Settings | None = None,
    *,
    engine: Engine | None = None,
    iam: IamStub | None = None,
    review_queue: ReviewQueueStub | None = None,
    gateway: GenerationGatewayStub | None = None,
    clock: Callable[[], datetime] | None = None,
) -> FastAPI:
    """组装应用。生产环境只注入 settings 与 engine；其余用真实客户端替换。"""
    resolved_settings = settings or load_settings()
    resolved_engine = engine or build_engine(resolved_settings.database_url)
    resolved_iam = iam
    if resolved_iam is None:
        # fail-closed：只有显式打开演示身份且非生产环境才装配演示目录，否则一律 401。
        # 生产路径：create_app(iam=<真实 IAM>)；app.stubs.iam.build_production_iam() 会直接抛异常。
        demo_allowed = (
            resolved_settings.demo_auth
            and resolved_settings.app_env not in {"production", "prod"}
        )
        resolved_iam = build_demo_directory() if demo_allowed else IamStub()
    resolved_queue = review_queue or ReviewQueueStub(
        batch_limit=resolved_settings.review_batch_limit
    )
    resolved_gateway = gateway or GenerationGatewayStub()
    resolved_clock = clock or utcnow
    session_factory = build_session_factory(resolved_engine)

    app = FastAPI(
        title="会员空间平台 · 运营辅助生成历史接口",
        version="1.0.0",
        description=(
            "运营辅助生成任务的列表查询与取消。列表一次批量查询本页草稿状态；"
            "取消仅限本人 queued / running 任务，worker 在每次网关调用前检查取消标记；"
            "接口不提供任何发送能力。"
        ),
    )
    app.state.settings = resolved_settings
    app.state.engine = resolved_engine
    app.state.session_factory = session_factory
    app.state.iam = resolved_iam
    app.state.review_queue = resolved_queue
    app.state.gateway = resolved_gateway
    app.state.clock = resolved_clock
    app.state.worker = JobWorker(session_factory, resolved_gateway, clock=resolved_clock)
    install_error_handlers(app)
    app.include_router(router)

    @app.get("/healthz", response_model=HealthOut, tags=["ops"])
    def healthz() -> HealthOut:
        return HealthOut(status="ok")

    return app

