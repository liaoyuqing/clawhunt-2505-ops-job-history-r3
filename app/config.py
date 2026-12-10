"""应用配置：只从环境变量读取，口令与连接串不落盘。"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


def _int(env: Mapping[str, str], key: str, default: int) -> int:
    raw = env.get(key)
    if raw is None or raw.strip() == "":
        return default
    return int(raw)


def _bool(env: Mapping[str, str], key: str, default: bool) -> bool:
    raw = env.get(key)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    database_url: str = ""
    page_size_default: int = 20
    page_size_max: int = 50
    review_batch_limit: int = 100
    app_env: str = "local"
    demo_auth: bool = False
    gateway_steps_per_job: int = 4


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    """从环境变量装载配置；缺省值只用于本地自测。"""
    env = os.environ if env is None else env
    settings = Settings(
        database_url=env.get("DATABASE_URL", ""),
        page_size_default=_int(env, "OPS_PAGE_SIZE_DEFAULT", Settings.page_size_default),
        page_size_max=_int(env, "OPS_PAGE_SIZE_MAX", Settings.page_size_max),
        review_batch_limit=_int(env, "OPS_REVIEW_BATCH_LIMIT", Settings.review_batch_limit),
        app_env=(env.get("APP_ENV") or "local").strip().lower(),
        demo_auth=_bool(env, "OPS_DEMO_AUTH", Settings.demo_auth),
        gateway_steps_per_job=_int(env, "OPS_GATEWAY_STEPS", Settings.gateway_steps_per_job),
    )
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL 未配置：请提供 PostgreSQL 连接串（postgresql+psycopg://...）"
        )
    return settings

