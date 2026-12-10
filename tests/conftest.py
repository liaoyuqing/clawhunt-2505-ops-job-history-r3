"""pytest 夹具：默认 SQLite 文件库，设置 DATABASE_URL 时对 PostgreSQL 16 实跑。

建表统一由 alembic 迁移链完成，不用 create_all，保证迁移本身就是被测对象。
"""
from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.engine import Engine

from app.config import Settings
from app.db import Base, build_engine, build_session_factory
from app.main import create_app
from app.services.job_worker import GenerationGatewayStub, JobWorker
from app.stubs.review_queue import ReviewQueueStub

from tests.support import (
    COLLEAGUE_DRAFT_ID,
    OWN_DRAFT_ID,
    FakeClock,
    World,
    build_test_iam,
    seed_world,
)

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def database_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    raw = os.environ.get("DATABASE_URL", "").strip()
    if raw:
        url = raw
    else:
        path = tmp_path_factory.mktemp("db") / "ops_jobs.sqlite3"
        url = "sqlite+pysqlite:///" + path.as_posix()
    completed = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=str(ROOT),
        env=dict(os.environ, DATABASE_URL=url),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if completed.returncode != 0:
        pytest.exit(
            "alembic upgrade head 失败：\n" + completed.stdout + "\n" + completed.stderr,
            returncode=2,
        )
    return url


@pytest.fixture(scope="session")
def engine(database_url: str) -> Iterator[Engine]:
    ready = build_engine(database_url)
    yield ready
    ready.dispose()


@pytest.fixture(autouse=True)
def clean_database(engine: Engine) -> Iterator[None]:
    """每个用例前清空业务表，用例之间互不依赖。"""
    with engine.begin() as connection:
        for table in reversed(Base.metadata.sorted_tables):
            connection.execute(table.delete())
    yield


@pytest.fixture
def settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        page_size_default=20,
        page_size_max=50,
        review_batch_limit=100,
    )


@pytest.fixture
def session_factory(engine: Engine):
    return build_session_factory(engine)


@pytest.fixture
def iam():
    return build_test_iam()


@pytest.fixture
def review_queue() -> ReviewQueueStub:
    return ReviewQueueStub(
        {
            str(OWN_DRAFT_ID): "approved",
            str(COLLEAGUE_DRAFT_ID): "reviewing",
        }
    )


@pytest.fixture
def gateway() -> GenerationGatewayStub:
    return GenerationGatewayStub()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def app(settings: Settings, engine: Engine, iam, review_queue, gateway, clock: FakeClock):
    return create_app(
        settings,
        engine=engine,
        iam=iam,
        review_queue=review_queue,
        gateway=gateway,
        clock=clock,
    )


@pytest.fixture
def client(app, clean_database) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def worker(app) -> JobWorker:
    return app.state.worker


@pytest.fixture
def world(session_factory, clean_database) -> World:
    return seed_world(session_factory)

