# clawhunt-2505-ops-job-history

运营辅助生成任务的**历史查询**与**取消**接口。只读历史 + 取消，不提供任何发送、审核或生成能力。

订单：S5-OPS-042。技术栈：Python 3.11、FastAPI、SQLAlchemy 2、Alembic、pytest、httpx；数据库兼容 PostgreSQL 16，测试可用 SQLite。

## 目录

```text
app/
  api/ops_jobs.py          两个路由（GET 列表、POST 取消）
  services/job_history.py  过滤、分页、scope 校验、草稿状态一次批量合并
  services/job_cancel.py   取消规则（本人、queued/running、站点隔离）
  services/job_worker.py   可驱动 worker，每次网关调用前重读取消标记
  models/ops_job.py        ops_jobs 表模型与状态机常量
  stubs/review_queue.py    复核队列接口桩 + 调用计数器
  stubs/iam.py             身份与角色接口桩
migrations/versions/0001_ops_job.py
tests/                     AC1–AC4、权限、分页、中文错误、迁移、OpenAPI
docs/openapi.json          提交到仓库的 OpenAPI 3.1 快照
docs/checks/               真实执行日志（pytest、迁移、表结构、AC 实测）
```

## 运行

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
$env:DATABASE_URL='postgresql+psycopg://<user>:<password>@<db-host>:5432/<database>'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.asgi:app --port 8000
```

服务默认监听 8000 端口，可用 `--port` 调整；不写死监听地址，部署时由网关或进程管理器决定。
演示身份**默认禁用**（fail-closed）：未设置 `OPS_DEMO_AUTH=1` 时任何令牌都返回 401 `DEMO_AUTH_DISABLED`；即使设置了 `OPS_DEMO_AUTH=1`，只要 `APP_ENV=production`（或 `prod`）仍然 401。仅本地演示时才同时设置 `OPS_DEMO_AUTH=1` 与 `APP_ENV=local`，此时请求头 `X-Stub-Token` 取 `demo-staff` / `demo-supervisor` / `demo-other-site`。

运行测试（在仓库根目录执行，不需要设置 `PYTHONPATH`；`tests/conftest.py` 会把仓库根放进 `sys.path`）：

```powershell
.\.venv\Scripts\python.exe -m pytest -q
# 对 PostgreSQL 16 跑同一套用例：
$env:DATABASE_URL='postgresql+psycopg://<user>:<password>@<db-host>:5432/<database>'
.\.venv\Scripts\python.exe -m pytest -q
```

AC 实测脚本同样在仓库根目录直接运行（脚本自身把仓库根写入 `sys.path`，无需 `PYTHONPATH`）：

```powershell
.\.venv\Scripts\python.exe scripts/ac_evidence.py
```

`requirements.txt` 为纯 ASCII 文本，避免 Windows GBK 区域设置下 pip 解码失败。

离线 AC3 自检（只用标准库，可脱离仓库单独复制运行）：

```powershell
python scripts/selftest_ac3_offline.py
# 预期末行：RESULT: AC3 OFFLINE SELFTEST PASSED (checks=6)
```

## 接口

### GET /api/ops/jobs

查询参数：`function_code`、`status`、`scope=mine|site`（默认 mine）、`from`、`to`（ISO 8601）、`page`（默认 1）、`page_size`（默认 20，最大 50）。

响应：`items[]` 含 `job_id`、`function_code`、`title`、`status`、`draft_id`、`draft_status`、`created_at`、`duration_ms`、`error_message`；分页字段 `page`、`page_size`、`total`、`has_next`、`scope`、`role`、`role_label`。
`title` 依次取输入快照的 `activity_title`、`meeting_title`，都缺失时返回「未命名任务」。
本页所有非空 `draft_id` 合并成一次复核队列批量查询；响应头 `X-Draft-Query-Mode: batch`、`X-Draft-Query-Calls` 给出实际调用次数。

### POST /api/ops/jobs/{job_id}/cancel

只允许取消**本人**创建且状态为 `queued` / `running` 的任务，成功后置 `cancelled` 并返回 `job_id`、`status`、`cancelled_at`、`message`。
已 `drafted` 的任务返回 **409**（本项目在 403 与 409 中选定 409）：`JOB_NOT_CANCELLABLE`，提示「已入队草稿」，`draft_id` 原样保留。
他人任务返回 403 `NOT_JOB_OWNER`；跨站点返回 403 `CROSS_SITE_FORBIDDEN`；不存在或已软删返回 404 `JOB_NOT_FOUND`。

### 错误格式

统一为 `{"code": "...", "message": "中文提示", "details": {...}}`；参数错误 422，未登录 401，越权 403，不存在 404，状态冲突 409。

## 关键实现

批量合并（`app/services/job_history.py`）：

```python
def merge_draft_statuses(review_queue, draft_ids):
    unique = list(dict.fromkeys(str(item) for item in draft_ids if item is not None))
    if not unique:
        return {}, 0
    mapping = review_queue.batch_get_draft_status(unique)
    return {str(key): value for key, value in mapping.items()}, 1
```

取消规则（`app/services/job_cancel.py`）：先判 404、再判站点、再判归属，最后判状态；状态不在 `CANCELLABLE_STATUSES=(queued, running)` 时返回 409，且不修改 `draft_id`。

worker 的取消检查（`app/services/job_worker.py`）：每次 `step()` 用一条 `UPDATE ... RETURNING` 原子认领一步，`WHERE` 同时要求「未软删、状态为 queued/running、取消标记为空」，并顺手把 `gateway_calls` 加一；0 行即已取消，直接返回 False，不碰网关。取消与认领在行级互斥，谁先提交谁生效；已发出的在途调用允许完成，但不会再有下一次认领。

```python
statement = (
    update(OpsJob)
    .where(
        OpsJob.id == job_id,
        OpsJob.deleted_at.is_(None),
        OpsJob.status.in_((STATUS_QUEUED, STATUS_RUNNING)),
        OpsJob.cancel_requested_at.is_(None),
    )
    .values(status=STATUS_RUNNING, gateway_calls=OpsJob.gateway_calls + 1)
    .returning(OpsJob.gateway_calls)
)
step_index = self._claim_step(job_id)   # None -> 已取消/已结束，直接 return False
if step_index is None:
    return False
segment = self.gateway.generate(job_id, step_index, prompt)
```

## 四条 AC 与用例

| AC | 用例 | 断言要点 |
| --- | --- | --- |
| AC1 一页 50 条 1 次批量查询 | `test_one_page_50_jobs_uses_exactly_one_batch_call` | `batch_calls == 1`、`batch_sizes == [50]`、`single_calls == 0`、`batch_calls != 50` |
| AC1 异构页（30 独立 + 10 共用 + 5 无草稿 + 5 未知） | `test_batch_query_covers_every_distinct_draft_on_page` | `batch_calls == 1`、`batch_sizes == [36]`、请求含 36 个不同 id、逐条状态 known 40 / none 5 / unknown 5 |
| AC1 50 个互不相同 id | `test_batch_query_sends_all_fifty_when_ids_distinct` | `batch_sizes == [50]`、`len(set(sent_ids)) == 50`、每条 `draft_status` 非空 |
| AC1 反面对照 | `test_ac1_assertion_turns_red_under_per_item_implementation` | 临时替换成逐条实现后 `batch_calls == 50` 且 `!= 1`，证明断言会变红 |
| AC2 普通员工 scope=site | `test_staff_site_scope_forbidden_and_target_site_really_has_other_jobs` | 先断言本站点他人任务 ≥2，再断言 403、`SITE_SCOPE_FORBIDDEN`、中文提示 |
| AC2 主管对照 | `test_supervisor_site_scope_sees_whole_site_only` | 200，返回集合与库内本站点集合完全相等，排除其他站点与软删 |
| AC3 取消后停止调用 | `test_cancel_running_job_stops_further_gateway_calls` | 取消前 2 次，取消后 4 次 `step()` 全 False，`gateway.calls` 仍为 2 |
| AC3 不取消对照 | `test_without_cancel_gateway_calls_keep_growing` | 连续 5 次调用，计数逐次增长到 5 |
| AC4 取消他人 | `test_cancel_other_persons_job_forbidden_and_unchanged` | 403 `NOT_JOB_OWNER`，任务状态与取消标记不变 |
| AC4 取消 drafted | `test_cancel_drafted_job_conflicts_and_keeps_draft` | 409 `JOB_NOT_CANCELLABLE`，提示含「已入队草稿」，`draft_id` 保留 |
| AC4 他人 running（最易误读的场景） | `test_cancel_other_person_running_job_returns_403_not_409` | 同站、可取消状态、归属他人 → 403 `NOT_JOB_OWNER` 且显式断言 `!= 409`；库内仍 running、取消标记为空 |

此外覆盖：主管也不能取消他人任务、跨站点脏数据 403、重复取消 409、failed 409、不存在/软删 404、无令牌 401、分页边界、时间过滤、`page_size=51` → 422、OpenAPI 快照一致。

鉴权 fail-closed（`tests/test_auth_fail_closed.py`）：`test_demo_auth_disabled_by_default`（不设 `OPS_DEMO_AUTH` → 401 `DEMO_AUTH_DISABLED`）、`test_demo_auth_rejected_in_production[production|prod]`（打开演示但在生产 → 仍 401）、`test_demo_auth_enabled_locally_works`（本地显式打开 → 200，证明前两条不是恒真）、`test_production_iam_must_be_injected`（`build_production_iam()` 直接抛 `ProductionIamRequired`）、`test_demo_tokens_cannot_authenticate_when_disabled`（三个演示字面量逐个 401 `DEMO_AUTH_DISABLED`）。判定顺序固定：404 → 站点 403 → 归属 403 → 状态 409，归属先于状态，他人任务无论什么状态都是 403。

## 接口桩与对接点

`app/stubs/review_queue.py`：`batch_get_draft_status(draft_ids) -> dict[id, status]` 是唯一生产对接口，返回缺失的草稿按 `unknown` 处理。对接真实复核队列时替换该方法实现即可，保持「一次调用返回整页」的契约；`single_calls` 仅用于反面对照。

`app/stubs/iam.py`：`resolve(token) -> Principal(role, site_id, user_id)`，角色 `employee` / `ops_supervisor`。**默认 fail-closed**：`IamStub(demo_enabled=False)` 时 `resolve` 一律 401 `DEMO_AUTH_DISABLED`，演示目录只在 `OPS_DEMO_AUTH=1` 且 `APP_ENV` 非 production 时装配。对接真实 IAM 时替换 `resolve`，保持 `Principal` 三个字段语义，且**必须校验签名令牌（签名、签发方、有效期、受众）并回填站点范围**，不得信任客户端传入的角色或站点；`scope=site` 的权限判断只认服务端返回的 `ops_supervisor`。本仓库**不包含任何鉴权实现**：`build_production_iam()` 直接抛 `ProductionIamRequired`，生产装配必须 `create_app(iam=...)` 注入真实实现。

`GenerationGatewayStub`：真实网关只需保持 `generate(job_id, step, prompt)` 签名并返回片段文本；取消语义由 worker 在调用前检查，不依赖网关自身。

## 数据库与迁移

`ops_jobs` 表 18 列：`id`、`org_id`、`site_id`、`function_code`、`input_snapshot`(JSON)、`status`、`draft_id`、`duration_ms`、`gateway_calls`、`error_code`、`error_message`、`created_by`、`created_at`、`updated_at`、`started_at`、`finished_at`、`cancel_requested_at`、`deleted_at`。
状态约束 `queued/running/drafted/failed/cancelled`；索引 `ix_ops_jobs_site_created`、`ix_ops_jobs_site_status`、`ix_ops_jobs_site_user_created`。迁移使用 `sa.Uuid`、`sa.JSON`、`sa.DateTime(timezone=True)`，在 PostgreSQL 16 上实测通过。

## 安全与边界

- 所有查询强制附带 `site_id = 当前身份站点`，跨站点不可见；取消接口先校验站点再校验归属。
- `scope=site` 仅运营主管可用，普通员工请求返回 403，不依赖前端隐藏。
- 不提供发送、审核、重试、删除接口；OpenAPI 中 ops 路由恰好两条。
- 演示身份默认关闭（`OPS_DEMO_AUTH` 未设即 401 `DEMO_AUTH_DISABLED`），生产环境（`APP_ENV=production`）即使误开也仍 401；`X-Stub-Token` 与虚构任务数据仅用于本地/测试，不代表生产鉴权方案，生产必须校验签名令牌与站点范围。
- 样例标题、站点、人名均为虚构；仓库不含任何真实凭据。

## 证据

`docs/checks/00-pip-install.txt`（全新 venv 安装 exit 0）、`docs/checks/01-pytest-sqlite.txt`（46 passed in 2.48s）、`03-pytest-pg16.txt`（46 passed in 28.28s）、`02-alembic-pg16.log`、`04-schema-pg16.log`、`05-ac-evidence.txt`（AC 实测计数）、`06-ac-matrix.md`、`07-hygiene.txt`（卫生扫描）。
