"""uvicorn 入口：先导出 app，再由 create_app 读取环境变量。"""
from __future__ import annotations

from .main import create_app

app = create_app()

