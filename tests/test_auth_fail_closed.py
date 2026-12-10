"""演示身份 fail-closed：默认关闭，生产环境即使打开也仍然拒绝。"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import ApiError
from app.main import create_app
from app.stubs.iam import IamStub, ProductionIamRequired, build_production_iam

LIST_URL = "/api/ops/jobs"
DEMO_TOKEN = "demo-staff"
DEMO_TOKENS = ("demo-staff", "demo-supervisor", "demo-other-site")


def _client(settings: Settings, engine, clean_database) -> TestClient:
    # 不注入 iam：走 create_app 内部的装配逻辑，验证默认与生产环境两种取值。
    app = create_app(settings, engine=engine)
    return TestClient(app)


def test_demo_auth_disabled_by_default(database_url: str, engine, clean_database) -> None:
    """不设 OPS_DEMO_AUTH 时，演示令牌也必须 401，不能凭静态令牌进入。"""
    settings = Settings(database_url=database_url, demo_auth=False, app_env="local")
    with _client(settings, engine, clean_database) as client:
        response = client.get(LIST_URL, headers={"X-Stub-Token": DEMO_TOKEN})
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "DEMO_AUTH_DISABLED"
    assert "OPS_DEMO_AUTH" in body["message"]


@pytest.mark.parametrize("app_env", ["production", "prod"])
def test_demo_auth_rejected_in_production(app_env: str, database_url: str, engine, clean_database) -> None:
    """即使显式打开演示身份，生产环境仍然 fail-closed。"""
    settings = Settings(database_url=database_url, demo_auth=True, app_env=app_env)
    with _client(settings, engine, clean_database) as client:
        response = client.get(LIST_URL, headers={"X-Stub-Token": DEMO_TOKEN})
    assert response.status_code == 401
    assert response.json()["code"] == "DEMO_AUTH_DISABLED"


def test_demo_auth_enabled_locally_works(database_url: str, engine, clean_database) -> None:
    """本地显式打开时演示令牌可用，证明上两条断言不是恒为 401 的空断言。"""
    settings = Settings(database_url=database_url, demo_auth=True, app_env="local")
    with _client(settings, engine, clean_database) as client:
        response = client.get(LIST_URL, headers={"X-Stub-Token": DEMO_TOKEN})
    assert response.status_code == 200


def test_production_iam_must_be_injected() -> None:
    """生产工厂在本仓库里直接失败，避免任何人误把桩当鉴权上线。"""
    with pytest.raises(ProductionIamRequired):
        build_production_iam()


def test_demo_tokens_cannot_authenticate_when_disabled() -> None:
    """默认未启用演示身份时，三个演示字面量全部 401，没有一个能通过。"""
    stub = IamStub()
    for token in DEMO_TOKENS:
        with pytest.raises(ApiError) as caught:
            stub.resolve(token)
        assert caught.value.status_code == 401
        assert caught.value.code == "DEMO_AUTH_DISABLED"
