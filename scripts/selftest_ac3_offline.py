"""AC3 离线自检：只用标准库 sqlite3 复刻原子认领 SQL，不 import 项目模块。"""
import shutil
import sqlite3
import sys
import tempfile
import threading
from pathlib import Path

CLAIM = (
    "UPDATE jobs SET status='running', gateway_calls=gateway_calls+1 "
    "WHERE id=? AND deleted_at IS NULL AND status IN ('queued','running') "
    "AND cancel_requested_at IS NULL RETURNING gateway_calls"
)
FIRST_CLAIM = (
    "UPDATE jobs SET status='running', gateway_calls=gateway_calls+1 "
    "WHERE id=? AND deleted_at IS NULL AND status='queued' "
    "AND cancel_requested_at IS NULL RETURNING gateway_calls"
)


def connect(path):
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def claim(conn, job_id, sql=CLAIM):
    row = conn.execute(sql, (job_id,)).fetchone()
    conn.commit()
    return None if row is None else int(row[0])


def main():
    tmp = Path(tempfile.mkdtemp(prefix="ac3-offline-"))
    path = str(tmp / "ac3.sqlite3")
    conn = connect(path)
    conn.execute(
        "CREATE TABLE jobs(id TEXT PRIMARY KEY, status TEXT, gateway_calls INT,"
        " cancel_requested_at TEXT, deleted_at TEXT)"
    )
    conn.execute("INSERT INTO jobs VALUES('job-1','queued',0,NULL,NULL)")
    conn.commit()
    checks = 0

    first = claim(conn, "job-1")
    status, calls = conn.execute(
        "SELECT status, gateway_calls FROM jobs WHERE id='job-1'"
    ).fetchone()
    print(f"AC3_CLAIM1 status={status} gateway_calls={calls}")
    assert first == 1 and status == "running" and calls == 1
    checks += 1

    conn.execute(
        "UPDATE jobs SET status='cancelled', cancel_requested_at=?"
        " WHERE id='job-1'",
        ("2026-12-10T02:00:00Z",),
    )
    conn.commit()
    after = [claim(conn, "job-1") for _ in range(4)]
    calls = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='job-1'"
    ).fetchone()[0]
    print(f"AC3_AFTER_CANCEL claims={after} gateway_calls={calls}")
    assert after == [None, None, None, None] and calls == 1
    checks += 2

    conn.execute("INSERT INTO jobs VALUES('job-2','queued',0,NULL,NULL)")
    conn.commit()
    growth = [claim(conn, "job-2") for _ in range(5)]
    print(f"AC3_CONTROL gateway_calls={growth}")
    assert growth == [1, 2, 3, 4, 5]
    checks += 1

    # 首次认领并发：生产 SQL 允许 running 续步，这里收紧为 queued 以隔离首认领互斥
    conn.execute("INSERT INTO jobs VALUES('job-3','queued',0,NULL,NULL)")
    conn.commit()
    results, barrier = [], threading.Barrier(2)

    def racer():
        own = connect(path)
        try:
            barrier.wait()
            results.append(claim(own, "job-3", FIRST_CLAIM))
        finally:
            own.close()

    threads = [threading.Thread(target=racer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    ordered = sorted(results, key=lambda item: (item is None, item))
    print(f"AC3_RACE results={ordered} success={sum(x is not None for x in results)}")
    assert len(results) == 2 and sum(x is not None for x in results) == 1
    finals = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='job-3'"
    ).fetchone()[0]
    assert finals == 1
    checks += 2

    conn.close()
    shutil.rmtree(tmp)
    print(f"RESULT: AC3 OFFLINE SELFTEST PASSED (checks={checks})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
