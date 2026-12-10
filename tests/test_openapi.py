"""OpenAPI 文档：与运行中的应用一致，且只暴露两个接口。"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_committed_openapi_matches_app(app) -> None:
    path = ROOT / "docs" / "openapi.json"
    assert path.exists(), "docs/openapi.json 缺失，请运行 scripts/generate_openapi.py"
    committed = json.loads(path.read_text(encoding="utf-8"))
    assert committed == json.loads(json.dumps(app.openapi(), ensure_ascii=False))

    paths = committed["paths"]
    assert set(paths) == {"/api/ops/jobs", "/api/ops/jobs/{job_id}/cancel", "/healthz"}
    list_params = {
        parameter["name"] for parameter in paths["/api/ops/jobs"]["get"]["parameters"]
    }
    assert {
        "function_code",
        "status",
        "scope",
        "from",
        "to",
        "page",
        "page_size",
    } <= list_params
    assert "send" not in json.dumps(committed["paths"]).lower()

