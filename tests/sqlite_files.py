import sqlite3
from pathlib import Path

SHOP_SQL = Path(__file__).parent / "fixtures" / "shop_sqlite.sql"


def make(path: Path, script: str | None = None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.executescript(SHOP_SQL.read_text() if script is None else script)
        conn.commit()
    finally:
        conn.close()
    return path
