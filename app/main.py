import os
import sqlite3
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path.home() / ".repo-health-demo" / "app.db"


def get_db_path() -> str:
    return os.environ.get("APP_DB_PATH", str(DEFAULT_DB_PATH))


def get_conn(db_path: str | os.PathLike[str] | None = None) -> sqlite3.Connection:
    path = Path(db_path or get_db_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    return conn


def initialize_schema(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        )
        """
    )
    conn.commit()


def find_user(name: str, db_path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")

    with get_conn(db_path) as conn:
        initialize_schema(conn)
        rows = conn.execute("SELECT id, name FROM users WHERE name = ?", (name.strip(),)).fetchall()
        return [dict(row) for row in rows]


def handler(event: dict[str, Any], db_path: str | os.PathLike[str] | None = None) -> list[dict[str, Any]]:
    if not isinstance(event, dict):
        raise ValueError("event must be a dict")
    if event.get("type") == "user":
        return find_user(event.get("name", ""), db_path)
    raise ValueError(f"unsupported event type: {event.get('type')!r}")


if __name__ == "__main__":
    print(handler({"type": "user", "name": os.environ.get("USER", "demo")}))
