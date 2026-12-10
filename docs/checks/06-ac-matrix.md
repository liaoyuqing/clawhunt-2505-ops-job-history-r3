# AC × 产物 × 证据

日期：2026-12-10。所有输出均为本机真实执行结果，日志在 `docs/checks/`。

| AC | 实现位置 | 用例 | 真实输出（逐字） |
| --- | --- | --- | --- |
| AC1 一页 50 条只 1 次批量查询 | `app/services/job_history.py:144-152`（`merge_draft_statuses`），调用点 `:209-211` | `tests/test_ac1_batch_query.py:35` `test_one_page_50_jobs_uses_exactly_one_batch_call` | `AC1 batch_calls 1 batch_sizes [50] single_calls 0`；`AC1 header batch 1` |
| AC1 反面对照（证明断言会变红） | 用例内 monkeypatch 为逐条实现 | `tests/test_ac1_batch_query.py:59` | `AC1_NEGATIVE status 200 batch_calls 50 batch_sizes [1, 1, ...]`（50 个 1） |
| AC2 普通员工 scope=site → 403 | `app/services/job_history.py:122-130` | `tests/test_ac2_scope.py:32` | `AC2 other_jobs_in_site 3`；`AC2 staff_site status 403 code SITE_SCOPE_FORBIDDEN`；`AC2 staff_site message 普通员工只能查看本人任务（scope=mine），仅运营主管可按站点查看` |
| AC2 主管 scope=site → 200 且仅本站点 | 同上 + 站点过滤 `:181-184` | `tests/test_ac2_scope.py:50`、`:88` | `AC2 supervisor_site status 200 total 57`；`AC2 beta_site status 200 contains_own_beta True contains_alpha False` |
| AC3 取消 running 后不再调用网关 | `app/services/job_worker.py:63-96`（调用前二次读取消标记） | `tests/test_ac3_cancel_worker.py:28` | `AC3 status 200 calls_before 2 calls_after_cancel 2 calls_after_4_steps 2` |
| AC3 不取消对照 | 同上 | `tests/test_ac3_cancel_worker.py:66` | `AC3_CONTROL calls_growth [1, 2, 3, 4, 5]` |
| AC4 取消他人 → 403 | `app/services/job_cancel.py:36-39` | `tests/test_ac4_cancel_rules.py:28` | `AC4 other status 403 code NOT_JOB_OWNER message 只能取消本人创建的任务` |
| AC4 取消 drafted → 409 | `app/services/job_cancel.py:40-46` | `tests/test_ac4_cancel_rules.py:52` | `AC4 drafted status 409 code JOB_NOT_CANCELLABLE message 任务当前状态为已入队草稿，只有排队中或生成中的任务可以取消` |
| 取消跨站点 | `app/services/job_cancel.py:36-37` | `tests/test_ac4_cancel_rules.py:115`、`scripts/ac_evidence.py` | `AC4 cross_site status 403 code CROSS_SITE_FORBIDDEN` |

## 执行命令

```powershell
$env:PYTHONPATH='.'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe scripts/ac_evidence.py
```

## 汇总

- SQLite：`36 passed in 4.40s`（`01-pytest-sqlite.txt` 末行）。
- PostgreSQL 16.16：`36 passed in 24.86s`（`03-pytest-pg16.txt` 末行）。
- 迁移：`Running upgrade  -> 0001_ops_job`，`revision 0001_ops_job`（`02-alembic-pg16.log`、`04-schema-pg16.log`）。
- AC 证据脚本：`RESULT: ALL EVIDENCE CHECKS PASSED`（`05-ac-evidence.txt`）。
- 卫生扫描：`scanned files: 47`、`hits: 0`、`RESULT: CLEAN`（`07-hygiene.txt`）。
