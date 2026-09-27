import pytest

from app.main import find_user, get_conn, handler, initialize_schema


def test_find_user_uses_parameterized_query(tmp_path):
    db_path = tmp_path / "users.db"
    with get_conn(db_path) as conn:
        initialize_schema(conn)
        conn.execute("INSERT INTO users (name) VALUES (?)", ("alice",))
        conn.execute("INSERT INTO users (name) VALUES (?)", ("admin",))
        conn.commit()

    assert find_user("alice", db_path) == [{"id": 1, "name": "alice"}]
    assert find_user("' OR '1'='1", db_path) == []


def test_handler_validates_supported_events(tmp_path):
    db_path = tmp_path / "users.db"

    assert handler({"type": "user", "name": "missing"}, db_path) == []

    with pytest.raises(ValueError, match="unsupported event type"):
        handler({"type": "healthcheck"}, db_path)


def test_find_user_requires_non_empty_name(tmp_path):
    with pytest.raises(ValueError, match="non-empty"):
        find_user(" ", tmp_path / "users.db")
