"""创建 ops_jobs 表（PostgreSQL 16 兼容）。

Revision ID: 0001_ops_job
Revises:
Create Date: 2026-12-10
"""
from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0001_ops_job"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "ops_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=False),
        sa.Column("function_code", sa.String(length=64), nullable=False),
        sa.Column("input_snapshot", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("draft_id", sa.Uuid(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("gateway_calls", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(length=40), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancel_requested_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status in ('queued', 'running', 'drafted', 'failed', 'cancelled')",
            name="ck_ops_jobs_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ops_jobs_site_created", "ops_jobs", ["site_id", "created_at"]
    )
    op.create_index(
        "ix_ops_jobs_site_user_created",
        "ops_jobs",
        ["site_id", "created_by", "created_at"],
    )
    op.create_index("ix_ops_jobs_site_status", "ops_jobs", ["site_id", "status"])


def downgrade() -> None:
    op.drop_index("ix_ops_jobs_site_status", table_name="ops_jobs")
    op.drop_index("ix_ops_jobs_site_user_created", table_name="ops_jobs")
    op.drop_index("ix_ops_jobs_site_created", table_name="ops_jobs")
    op.drop_table("ops_jobs")

