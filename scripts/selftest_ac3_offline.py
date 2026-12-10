"""AC3 离线自检：只用标准库 sqlite3 复刻原子认领，不 import 项目模块。"""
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


def claim(conn, job_id, sql=CLAIM_SQL):
    if sqlite3.sqlite_version_info >= (3, 35, 0):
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


def main():
    version = sqlite3.sqlite_version_info
    supported = version >= (3, 35, 0)
    print(
        f"AC3_SQLITE version={sqlite3.sqlite_version} "
        f"returning={supported} fallback={not supported}"
    )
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

    first = claim(conn, "j1")
    status, calls = conn.execute(
        "SELECT status, gateway_calls FROM jobs WHERE id='j1'"
    ).fetchone()
    print(f"AC3_CLAIM1 status={status} gateway_calls={calls}")
    assert first == 1 and status == "running" and calls == 1

    conn.execute(
        "UPDATE jobs SET status='cancelled', "
        "cancel_requested_at='2026-12-10T02:00:00Z' WHERE id='j1'"
    )
    conn.commit()
    after = [claim(conn, "j1") for _ in range(4)]
    calls = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='j1'"
    ).fetchone()[0]
    print(f"AC3_AFTER_CANCEL claims={after} gateway_calls={calls}")
    assert after == [None, None, None, None] and calls == 1

    conn.execute("INSERT INTO jobs VALUES('j2', 'queued', 0, NULL, NULL)")
    conn.commit()
    growth = [claim(conn, "j2") for _ in range(5)]
    print(f"AC3_CONTROL gateway_calls={growth}")
    assert growth == [1, 2, 3, 4, 5]

    conn.execute("INSERT INTO jobs VALUES('j3', 'queued', 0, NULL, NULL)")
    conn.commit()
    results = []
    barrier = threading.Barrier(2)

    def racer():
        own = connect(path)
        try:
            barrier.wait()
            results.append(claim(own, "j3", CLAIM_SQL_FIRST))
        finally:
            own.close()

    threads = [threading.Thread(target=racer) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    ordered = sorted(results, key=lambda item: (item is None, item))
    success = sum(item is not None for item in results)
    print(f"AC3_RACE results={ordered} success={success}")
    assert success == 1
    finals = conn.execute(
        "SELECT gateway_calls FROM jobs WHERE id='j3'"
    ).fetchone()[0]
    assert finals == 1

    conn.close()
    shutil.rmtree(tmp)
    print("RESULT: AC3 OFFLINE SELFTEST PASSED (checks=6)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
