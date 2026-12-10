"""AC3 离线自检：只用标准库 sqlite3 复刻原子认领，不 import 项目模块。

两条路径都跑：RETURNING（SQLite 3.35+）与「UPDATE 看 rowcount + 回读」降级路径，
同一次运行里各跑一遍同样的六项检查，保证不支持 RETURNING 的环境走的是已验证分支。
"""
import shutil
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

CLAIM_SQL = (
    "UPDATE jobs SET status='running', "
    "gateway_calls=gateway_calls+1 "
    "WHERE id=? AND deleted_at IS NULL "
    "AND status IN ('queued','running') "
    "AND cancel_requested_at IS NULL "
    "RETURNING gateway_calls"
)
CLAIM_SQL_FIRST = (
    "UPDATE jobs SET status='running', "
    "gateway_calls=gateway_calls+1 "
    "WHERE id=? AND deleted_at IS NULL "
    "AND status='queued' "
    "AND cancel_requested_at IS NULL "
    "RETURNING gateway_calls"
)


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def claim(conn, job_id, sql=CLAIM_SQL, force_fallback=False):
    """单条 UPDATE 认领：成功返回新的 gateway_calls，失败返回 None。"""
    if not force_fallback and sqlite3.sqlite_version_info >= (3, 35, 0):
        row = conn.execute(sql, (job_id,)).fetchone()
        conn.commit()
        return None if row is None else int(row[0])
    plain = sql.replace(" RETURNING gateway_calls", "")
    cursor = conn.execute(plain, (job_id,))
    won = cursor.rowcount == 1
    conn.commit()
    if not won:
        return None
    row = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id=?", (job_id,)
    ).fetchone()
    return int(row[0])


def run_checks(force_fallback):
    """建临时库跑六项检查，返回各检查的实测值。"""
    tmp = Path(tempfile.mkdtemp(prefix="ac3-"))
    path = str(tmp / "ac3.db")
    conn = connect(path)
    conn.execute(
        "CREATE TABLE jobs("
        "id TEXT PRIMARY KEY, status TEXT, gateway_calls INT, "
        "cancel_requested_at TEXT, deleted_at TEXT)"
    )
    conn.execute("INSERT INTO jobs VALUES('j1', 'queued', 0, NULL, NULL)")
    conn.commit()

    def take(job_id, sql=CLAIM_SQL, target=conn):
        return claim(target, job_id, sql, force_fallback=force_fallback)

    first = take("j1")
    status, calls = conn.execute(
        "SELECT status, gateway_calls FROM jobs WHERE id='j1'"
    ).fetchone()
    assert first == 1 and status == "running" and calls == 1

    conn.execute(
        "UPDATE jobs SET status='cancelled', "
        "cancel_requested_at='2026-12-10T02:00:00Z' WHERE id='j1'"
    )
    conn.commit()
    after = [take("j1") for _ in range(4)]
    cancelled_calls = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='j1'"
    ).fetchone()[0]
    assert after == [None, None, None, None] and cancelled_calls == 1

    conn.execute("INSERT INTO jobs VALUES('j2', 'queued', 0, NULL, NULL)")
    conn.commit()
    growth = [take("j2") for _ in range(5)]
    assert growth == [1, 2, 3, 4, 5]

    conn.execute("INSERT INTO jobs VALUES('j3', 'queued', 0, NULL, NULL)")
    conn.commit()
    results = []
    barrier = threading.Barrier(2)

    def racer():
        own = connect(path)
        try:
            barrier.wait()
            results.append(take("j3", CLAIM_SQL_FIRST, own))
        finally:
            own.close()

    threads = [threading.Thread(target=racer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ordered = sorted(results, key=lambda item: (item is None, item))
    success = sum(item is not None for item in results)
    race_calls = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='j3'"
    ).fetchone()[0]
    assert success == 1 and race_calls == 1

    conn.close()
    shutil.rmtree(tmp)
    return {
        "claim1": first,
        "after_cancel": after,
        "calls": cancelled_calls,
        "control": growth,
        "race": ordered,
        "success": success,
    }


def main():
    version = sqlite3.sqlite_version_info
    supported = version >= (3, 35, 0)
    print(f"AC3_SQLITE version={sqlite3.sqlite_version} returning={supported}")
    checks = 0
    for mode, force in (("returning", False), ("fallback", True)):
        seen = run_checks(force)
        checks += 6
        print(
            f"AC3_{mode.upper()} claim1={seen['claim1']} "
            f"after_cancel={seen['after_cancel']} calls={seen['calls']} "
            f"control={seen['control']} race={seen['race']} "
            f"success={seen['success']}"
        )
    print(f"RESULT: AC3 OFFLINE SELFTEST PASSED (checks={checks}, paths=2)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
