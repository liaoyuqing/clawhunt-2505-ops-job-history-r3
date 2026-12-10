"""S2-IAM 接口桩：解析令牌为操作人，并提供角色与站点数据范围。

本文件是 S2-IAM 的**替换点**，不实现鉴权。模块内的演示令牌是**非机密字面量**
（仅本地演示、默认关闭且生产强制关闭），不是密钥、不来自环境变量、不落库、
不可用于任何非 demo 装配；生产装配必须注入实现签名校验的 IAM。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from ..errors import ApiError

ROLE_EMPLOYEE = "employee"
ROLE_OPS_SUPERVISOR = "ops_supervisor"
ROLE_LABELS = {ROLE_EMPLOYEE: "普通员工", ROLE_OPS_SUPERVISOR: "运营主管"}


@dataclass(frozen=True)
class Principal:
    """当前操作人：身份、组织、站点与角色。数据范围由站点 + 角色共同决定。"""

    user_id: uuid.UUID
    org_id: uuid.UUID
    site_id: uuid.UUID
    role: str
    display_name: str

    @property
    def is_ops_supervisor(self) -> bool:
        return self.role == ROLE_OPS_SUPERVISOR

    @property
    def role_label(self) -> str:
        return ROLE_LABELS.get(self.role, self.role)


DEMO_DISABLED_MESSAGE = (
    "演示身份未启用：本地演示需显式设置 OPS_DEMO_AUTH=1 且 APP_ENV 非 production，"
    "生产环境必须接入真实 IAM"
)


class IamStub:
    """令牌到操作人的映射。真实对接点：换成本服务内调用 S2-IAM 的自省接口。

    默认 fail-closed：未显式打开演示身份时，任何令牌（含演示令牌）一律 401，
    避免演示用的静态令牌在配置遗漏时被当成可用的登录凭据。
    """

    def __init__(
        self,
        principals: dict[str, Principal] | None = None,
        *,
        demo_enabled: bool = False,
    ) -> None:
        self._principals = dict(principals or {})
        self.demo_enabled = demo_enabled

    def register(self, token: str, principal: Principal) -> None:
        self._principals[token] = principal

    def resolve(self, token: str) -> Principal:
        if not self.demo_enabled:
            raise ApiError(401, "DEMO_AUTH_DISABLED", DEMO_DISABLED_MESSAGE)
        principal = self._principals.get(token)
        if principal is None:
            raise ApiError(401, "UNAUTHENTICATED", "身份令牌无效或已过期，请重新登录")
        return principal

    def __len__(self) -> int:
        return len(self._principals)


class ProductionIamRequired(RuntimeError):
    """生产装配必须注入真实 IAM；本仓库不提供可用实现。"""


def build_production_iam() -> IamStub:
    """生产入口：故意失败，防止把演示用的静态令牌表当成鉴权上线。"""
    raise ProductionIamRequired(
        "生产必须注入实现签名校验的 IAM：create_app(iam=...)"
    )


SITE_ALPHA = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_BETA = uuid.UUID("22222222-2222-4222-8222-222222222222")
ORG_ALPHA = uuid.UUID("33333333-3333-4333-8333-333333333333")
ORG_BETA = uuid.UUID("44444444-4444-4444-8444-444444444444")


def build_demo_directory() -> IamStub:
    """本地演示身份（全部虚构）。仅在 OPS_DEMO_AUTH=1 且非 production 时装配。"""
    staff = Principal(
        user_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa1"),
        org_id=ORG_ALPHA,
        site_id=SITE_ALPHA,
        role=ROLE_EMPLOYEE,
        display_name="演示员工甲",
    )
    supervisor = Principal(
        user_id=uuid.UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaa2"),
        org_id=ORG_ALPHA,
        site_id=SITE_ALPHA,
        role=ROLE_OPS_SUPERVISOR,
        display_name="演示主管甲",
    )
    other_site = Principal(
        user_id=uuid.UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1"),
        org_id=ORG_BETA,
        site_id=SITE_BETA,
        role=ROLE_OPS_SUPERVISOR,
        display_name="演示主管乙",
    )
    return IamStub(
        {
            "demo-staff": staff,
            "demo-supervisor": supervisor,
            "demo-other-site": other_site,
        },
        demo_enabled=True,
    )

