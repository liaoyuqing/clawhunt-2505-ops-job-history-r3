"""生成 docs/openapi.json：不连接数据库，不读取任何口令。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402


def main() -> int:
    app = create_app(Settings(database_url="sqlite+pysqlite:///:memory:"))
    document = app.openapi()
    target = ROOT / "docs" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    print("wrote " + str(target))
    print("paths: " + ", ".join(sorted(document["paths"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

