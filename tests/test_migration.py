"""迁移：表结构由 alembic 0001 创建，PG 16 / SQLite 均适用。"""
from __future__ import annotations

from sqlalchemy import inspect, text

from app.db import build_engine

EXPECTED_COLUMNS = {
    "id",
    "org_id",
    "site_id",
    "function_code",
    "input_snapshot",
    "status",
    "draft_id",
    "duration_ms",
    "gateway_calls",
    "error_code",
    "error_message",
    "created_by",
    "created_at",
    "updated_at",
    "started_at",
    "finished_at",
    "cancel_requested_at",
    "deleted_at",
}

EXPECTED_INDEXES = {
    "ix_ops_jobs_site_created",
    "ix_ops_jobs_site_user_created",
    "ix_ops_jobs_site_status",
}


def test_alembic_created_ops_jobs(database_url: str) -> None:
    engine = build_engine(database_url)
    inspector = inspect(engine)
    assert "ops_jobs" in inspector.get_table_names()
    columns = {column["name"] for column in inspector.get_columns("ops_jobs")}
    assert columns == EXPECTED_COLUMNS
    indexes = {item["name"] for item in inspector.get_indexes("ops_jobs")}
    assert EXPECTED_INDEXES <= indexes
    with engine.connect() as connection:
        version = connection.execute(text("select version_num from alembic_version")).scalar()
    assert version == "0001_ops_job"
    engine.dispose()

