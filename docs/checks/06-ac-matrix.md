# AC × 产物 × 证据

日期：2026-12-10。所有输出均为本机真实执行结果，日志在 `docs/checks/`。

## 可复现前置检查（评审复核第 1 轮补正）

| 步骤 | 命令（仓库根目录） | 真实输出 | 退出码 | 日志 |
| --- | --- | --- | --- | --- |
| 依赖安装（全新 venv） | `.venv\Scripts\python.exe -m pip install -r requirements.txt` | `Successfully installed ... uvicorn-0.34.0` / `EXIT=0` | 0 | `docs/checks/00-pip-install.txt` |
| AC 证据脚本（不设 PYTHONPATH） | `.venv\Scripts\python.exe scripts/ac_evidence.py` | `RESULT: ALL EVIDENCE CHECKS PASSED` | 0 | `docs/checks/05-ac-evidence.txt` |

两处修复：`requirements.txt` 全文件改为纯 ASCII（首行注释 `# runtime and test dependencies (versions verified locally on Python 3.11)`）；`scripts/ac_evidence.py` 在任何 `app.*` 导入前执行 `sys.path.insert(0, str(Path(__file__).resolve().parents[1]))`。

## AC 对照

| AC | 实现位置 | 用例 | 真实输出（逐字） |
| --- | --- | --- | --- |
| AC1 一页 50 条只 1 次批量查询 | `app/services/job_history.py:144-152`（`merge_draft_statuses`），调用点 `:209-211` | `tests/test_ac1_batch_query.py:35` `test_one_page_50_jobs_uses_exactly_one_batch_call` | `AC1 batch_calls 1 batch_sizes [50] single_calls 0`；`AC1 header batch 1` |
| AC1 异构页：30 独立 + 10 共用 + 5 无草稿 + 5 未知 | `app/services/job_history.py:144-152`（`dict.fromkeys` 只折叠重复值） | `tests/test_ac1_batch_query.py:148` `test_batch_query_covers_every_distinct_draft_on_page` | `batch_calls == 1`、`batch_sizes == [36]`、单次请求含 36 个不同 id（30+1+5）、逐条状态 known 40 / none 5 / unknown 5，无一条丢状态 |
| AC1 50 个互不相同 id 全部发出 | 同上 | `tests/test_ac1_batch_query.py:217` `test_batch_query_sends_all_fifty_when_ids_distinct` | `batch_sizes == [50]`、`len(set(sent_ids)) == 50`、每条 `draft_status` 非空 |
| AC1 反面对照（证明断言会变红） | 用例内 monkeypatch 为逐条实现 | `tests/test_ac1_batch_query.py:59` | `AC1_NEGATIVE status 200 batch_calls 50 batch_sizes [1, 1, ...]`（50 个 1） |
| AC2 普通员工 scope=site → 403 | `app/services/job_history.py:122-130` | `tests/test_ac2_scope.py:32` | `AC2 other_jobs_in_site 3`；`AC2 staff_site status 403 code SITE_SCOPE_FORBIDDEN`；`AC2 staff_site message 普通员工只能查看本人任务（scope=mine），仅运营主管可按站点查看` |
| AC2 主管 scope=site → 200 且仅本站点 | 同上 + 站点过滤 `:181-184` | `tests/test_ac2_scope.py:50`、`:88` | `AC2 supervisor_site status 200 total 57`；`AC2 beta_site status 200 contains_own_beta True contains_alpha False` |
| AC3 取消 running 后不再调用网关 | `app/services/job_worker.py` `_claim_step`（原子 UPDATE…RETURNING）+ `step()` | `tests/test_ac3_cancel_worker.py:28` | `AC3 status 200 calls_before 2 calls_after_cancel 2 calls_after_4_steps 2` |
| AC3 在途调用中取消（竞态边界） | 同上：取消先提交则认领 0 行、不再调用；在途调用允许完成 | `tests/test_ac3_cancel_worker.py:124` `test_cancel_during_in_flight_call_stops_subsequent_steps` | `worker.step` 首次 True / `gateway.calls == 1`；再次 False / `gateway.calls == 1` |
| AC3 不取消对照 | 同上 | `tests/test_ac3_cancel_worker.py:66` | `AC3_CONTROL calls_growth [1, 2, 3, 4, 5]` |
| AC4 取消他人 → 403 | `app/services/job_cancel.py:36-39` | `tests/test_ac4_cancel_rules.py:28` | `AC4 other status 403 code NOT_JOB_OWNER message 只能取消本人创建的任务` |
| AC4 取消 drafted → 409 | `app/services/job_cancel.py:40-46` | `tests/test_ac4_cancel_rules.py:52` | `AC4 drafted status 409 code JOB_NOT_CANCELLABLE message 任务当前状态为已入队草稿，只有排队中或生成中的任务可以取消` |
| AC4 他人 running（同站、可取消）→ 403 而非 409 | `app/services/job_cancel.py:36-39`（归属判断先于状态判断） | `tests/test_ac4_cancel_rules.py:57` `test_cancel_other_person_running_job_returns_403_not_409` | `3 passed in 1.00s`（含本用例）；断言 `status_code == 403`、`!= 409`、`code == NOT_JOB_OWNER`、库内仍 `running` 且 `cancel_requested_at is None` |
| 取消跨站点 | `app/services/job_cancel.py:36-37` | `tests/test_ac4_cancel_rules.py:115`、`scripts/ac_evidence.py` | `AC4 cross_site status 403 code CROSS_SITE_FORBIDDEN` |
| 鉴权 fail-closed（默认关闭） | `app/stubs/iam.py:58-64`（`resolve` 先判 `demo_enabled`）、`app/main.py:33-40` | `tests/test_auth_fail_closed.py:22` | `DEMO default status 401 code DEMO_AUTH_DISABLED` |
| 鉴权 fail-closed（生产即使打开也拒） | 同上 | `tests/test_auth_fail_closed.py:34`（production / prod 两参数） | `DEMO production status 401 code DEMO_AUTH_DISABLED` |
| 鉴权本地显式打开可用（防空断言） | 同上 | `tests/test_auth_fail_closed.py:45` | `DEMO local-enabled status 200 code -` |
| 生产工厂不可用（防误用桩上线） | `app/stubs/iam.py:75-83`（`ProductionIamRequired` + `build_production_iam` 直接抛） | `tests/test_auth_fail_closed.py:52` `test_production_iam_must_be_injected` | `pytest.raises(ProductionIamRequired)` 通过；`3 passed in 1.00s` 中的一条 |
| 三个演示令牌默认全部 401 | `app/stubs/iam.py:63-65`（`resolve` 首行判 `demo_enabled`） | `tests/test_auth_fail_closed.py:58` `test_demo_tokens_cannot_authenticate_when_disabled` | 逐个断言 `status_code == 401`、`code == DEMO_AUTH_DISABLED`；`3 passed in 1.00s` 中的一条 |

## 执行命令

```powershell
# 全新 venv，仓库根目录
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe scripts/ac_evidence.py
```

## 汇总

- 依赖安装（干净副本 + 全新 venv）：`Successfully installed ...`、`EXIT=0`（`00-pip-install.txt`）。
- 仓库根目录（全新 venv、未设 PYTHONPATH）`pytest -q`：`46 passed in 2.48s`、`PYTEST_EXIT=0`（`01-pytest-sqlite.txt`）。
- PostgreSQL 16.16：`46 passed in 28.28s`（`03-pytest-pg16.txt` 末行）；迁移 `Running upgrade  -> 0001_ops_job`、`revision 0001_ops_job`。
- AC 证据脚本（仓库根目录、不设 PYTHONPATH）：`RESULT: ALL EVIDENCE CHECKS PASSED`、exit 0（`05-ac-evidence.txt`）。
- 卫生扫描：`scanned files: 49`、`hits: 0`、`RESULT: CLEAN`（`07-hygiene.txt`）。
