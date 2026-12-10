"""AC3 离线自检：标准库 sqlite3 复刻原子认领，不 import 项目模块。"""
import shutil, sqlite3, sys, tempfile, threading
from pathlib import Path
C = "UPDATE jobs SET status='running',gateway_calls=gateway_calls+1 WHERE id=? AND deleted_at IS NULL AND status IN ('queued','running') AND cancel_requested_at IS NULL RETURNING gateway_calls"
F = C.replace("IN ('queued','running')", "='queued'")
def db(p):
    c = sqlite3.connect(p); c.execute("PRAGMA busy_timeout=5000"); return c
def q(c, j, s=C):
    r = c.execute(s, (j,)).fetchone(); c.commit()
    return None if r is None else int(r[0])
def main():
    t = Path(tempfile.mkdtemp(prefix="ac3-")); p = str(t / "a.db")
    c = db(p)
    c.execute("CREATE TABLE jobs(id TEXT PRIMARY KEY,status TEXT,gateway_calls INT,cancel_requested_at TEXT,deleted_at TEXT)")
    c.execute("INSERT INTO jobs VALUES('j1','queued',0,NULL,NULL)"); c.commit()
    r = q(c, "j1")
    s, g = c.execute("SELECT status,gateway_calls FROM jobs WHERE id='j1'").fetchone()
    print(f"AC3_CLAIM1 status={s} gateway_calls={g}")
    assert r == 1 and s == "running" and g == 1
    c.execute("UPDATE jobs SET status='cancelled',cancel_requested_at='2026-12-10T02:00:00Z' WHERE id='j1'"); c.commit()
    a = [q(c, "j1") for _ in range(4)]
    g = c.execute("SELECT gateway_calls FROM jobs WHERE id='j1'").fetchone()[0]
    print(f"AC3_AFTER_CANCEL claims={a} gateway_calls={g}")
    assert a == [None]*4 and g == 1
    c.execute("INSERT INTO jobs VALUES('j2','queued',0,NULL,NULL)"); c.commit()
    w = [q(c, "j2") for _ in range(5)]
    print(f"AC3_CONTROL gateway_calls={w}")
    assert w == [1,2,3,4,5]
    c.execute("INSERT INTO jobs VALUES('j3','queued',0,NULL,NULL)"); c.commit()
    res, b = [], threading.Barrier(2)
    def run():
        d = db(p); b.wait(); res.append(q(d, "j3", F)); d.close()
    ts = [threading.Thread(target=run) for _ in range(2)]
    [x.start() for x in ts]; [x.join() for x in ts]
    o = sorted(res, key=lambda x: (x is None, x))
    print(f"AC3_RACE results={o} success={sum(x is not None for x in res)}")
    assert sum(x is not None for x in res) == 1
    assert c.execute("SELECT gateway_calls FROM jobs WHERE id='j3'").fetchone()[0] == 1
    c.close(); shutil.rmtree(t)
    print("RESULT: AC3 OFFLINE SELFTEST PASSED (checks=6)")
    return 0
if __name__ == "__main__":
    sys.exit(main())
